"""字段级血缘：按加工 SQL 解析每个输出字段读了哪些上游表字段（sqlglot），写入字段清单「上游字段」。

2.0 的字段清单原本没有上游字段，这里从 SQL 推导：取写入本表的最终 SELECT（先落 tmp 再 SELECT * 写回的，取建 tmp 的查询），
逐列求叶子来源列；读本表昨日结果（累计）不算上游。常量、COUNT(1)、etl_time 等没有来源列的字段留空。
结果按 SQL + 表结构缓存（builder/cache/collin.json），SQL 不变时不重复解析。
"""
import collections
import hashlib
import json
import logging
import pathlib
import re

CACHE = pathlib.Path(__file__).resolve().parent / 'cache' / 'collin.json'


def _strip(sql):
    sql = re.sub(r'/\*\+.*?\*/', '', sql, flags=re.S)
    sql = re.sub(r'--[^\n]*', '', sql)
    return sql.replace('${bizdate}', '20250101').replace('${', '__').replace('}', '__')


def _final_select(sql, t):
    import sqlglot
    from sqlglot import exp
    stmts = [s for s in sqlglot.parse(sql, read='spark') if s is not None]
    ins = [s for s in stmts if isinstance(s, exp.Insert) and s.this is not None and t in s.this.sql()]
    if not ins:
        return None
    q = ins[-1].expression
    src = q.find(exp.Table)
    if isinstance(q, exp.Select) and q.is_star and src is not None and src.db == 'tmp':
        for s in stmts:
            if isinstance(s, exp.Create) and s.this is not None and src.name in s.this.sql():
                return s.expression
    return q


def _one(sql, t, schema, cols):
    from sqlglot import exp
    from sqlglot.lineage import lineage
    from sqlglot.optimizer.qualify import qualify
    q = _final_select(_strip(sql), t)
    if q is None:
        return {}
    try:
        q = qualify(q.copy(), schema=schema, dialect='spark', validate_qualify_columns=False, identify=False)
    except Exception:
        pass
    names = {s.alias_or_name for s in getattr(q, 'selects', [])}
    res = {}
    for col in cols[t]:
        if col not in names:
            continue
        try:
            node = lineage(col, q, schema=schema, dialect='spark')
        except Exception:
            continue
        leaves = set()
        for n in node.walk():
            if n.downstream:
                continue
            tb = n.source if isinstance(n.source, exp.Table) else (n.source.find(exp.Table) if n.source is not None else None)
            if tb is not None and tb.name and n.name:
                leaves.add((tb.db or '', tb.name, n.name.split('.')[-1]))
        leaves = sorted(x for x in leaves if x[1] != t and x[2] in schema.get(x[0], {}).get(x[1], {}))
        if leaves:
            res[col] = ['.'.join(x) for x in leaves]
    return res


def apply(sh_, etl):
    """填字段清单「上游字段」；返回 (有上游的字段数, 解析的表数)"""
    logging.getLogger('sqlglot').setLevel(logging.ERROR)
    try:
        import sqlglot  # noqa: F401
        have = True
    except ImportError:                                  # 没装 sqlglot 时只用缓存（缓存随仓库提交）
        have = False
    F = sh_['字段清单']
    fi = {c: i for i, c in enumerate(F['cols'])}
    schema, cols = collections.defaultdict(dict), collections.defaultdict(list)
    for r in F['rows']:
        if '.' not in str(r[fi['表名（库.表）']]):
            continue
        db, t = str(r[fi['表名（库.表）']]).split('.', 1)
        schema[db].setdefault(t, {})[r[fi['字段名']]] = str(r[fi['类型']] or 'STRING').split('(')[0]
        cols[t].append(r[fi['字段名']])
    schema = {k: dict(v) for k, v in schema.items()}
    skey = hashlib.sha1(json.dumps(schema, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    cache = {}
    if CACHE.exists():
        try:
            cache = json.loads(CACHE.read_text(encoding='utf-8'))
        except Exception:
            cache = {}
    new, out = {}, {}
    for t, e in etl.items():
        if e.get('kind') == 'di' or not e.get('sql') or t not in cols:
            continue
        k = hashlib.sha1((skey + e['sql']).encode()).hexdigest()
        if k in cache:
            out[t] = cache[k]
        elif have:
            out[t] = _one(e['sql'], t, schema, cols)
        else:
            continue
        new[k] = out[t]
    if have:
        CACHE.parent.mkdir(exist_ok=True)
        CACHE.write_text(json.dumps(new, ensure_ascii=False, sort_keys=True, indent=0), encoding='utf-8')
    n = 0
    for r in F['rows']:
        t = str(r[fi['表名（库.表）']]).split('.', 1)[-1]
        u = out.get(t, {}).get(r[fi['字段名']])
        if u:
            r[fi['上游字段']] = '、'.join(u)
            n += 1
    return n, len(out)
