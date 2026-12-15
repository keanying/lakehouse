"""Flink SQL 方言修正（只改 kind = flink 的作业，Hive / StarRocks 不动）。

1. 分转元：Flink 里 BIGINT / INT 是整数除法（ROUND(150 / 100, 6) = 1），先 CAST 成 DECIMAL(18,6) 再除。
2. Hive 函数：GET_JSON_OBJECT → JSON_VALUE（参数顺序相同）；DATEDIFF(a, b) → TIMESTAMPDIFF(DAY, b, a)。
3. 拉链维表 lookup：dim.*_zip 每个主键有多版，按主键查会一行变多行；只取当前版本（end_date = '9999-12-31'）。
"""
import re

FEN = re.compile(r'ROUND\(((?:[^()]|\([^()]*\))*?)\s*/\s*100,\s*6\)')


def _args(s, i):
    """s[i] == '('：返回 (参数列表, 右括号后的下标)，按顶层逗号切分。"""
    d, cur, out, j = 0, '', [], i
    while j < len(s):
        c = s[j]
        if c == "'":
            k = s.index("'", j + 1)
            cur += s[j:k + 1]; j = k + 1; continue
        if c == '(':
            d += 1
            if d == 1:
                j += 1; continue
        elif c == ')':
            d -= 1
            if d == 0:
                out.append(cur.strip())
                return out, j + 1
        elif c == ',' and d == 1:
            out.append(cur.strip()); cur = ''; j += 1; continue
        cur += c; j += 1
    raise ValueError('unbalanced')


def _datediff(sql):
    n = 0
    while True:
        m = re.search(r'\bDATEDIFF\(', sql)
        if not m:
            return sql, n
        args, end = _args(sql, m.end() - 1)
        a, b = args
        sql = sql[:m.start()] + f'TIMESTAMPDIFF(DAY, CAST({b} AS TIMESTAMP(3)), CAST({a} AS TIMESTAMP(3)))' + sql[end:]
        n += 1


def _zip(sql):
    out, al, n = [], None, 0
    for ln in sql.split('\n'):
        if al and ln.lstrip().startswith('ON '):
            code, sep, cmt = ln.partition('--')
            semi = code.rstrip().endswith(';')
            code = code.rstrip().rstrip(';')
            ln = f"{code} AND {al}.end_date = '9999-12-31'{';' if semi else ''}" + (f'   {sep}{cmt}' if sep else '')
            n += 1
        m = re.search(r'JOIN\s+dim\.\w+_zip\s+FOR SYSTEM_TIME AS OF \S+\s+AS\s+(\w+)', ln)
        al = m.group(1) if m else None
        out.append(ln)
    return '\n'.join(out), n


def apply(etl):
    st = {'分转元': 0, 'JSON_VALUE': 0, 'DATEDIFF': 0, '拉链当前版本': 0}
    for t, e in etl.items():
        if e.get('kind') != 'flink' or not e.get('sql'):
            continue
        q = e['sql']
        q, k = FEN.subn(lambda m: f'ROUND(CAST({m.group(1).strip()} AS DECIMAL(18,6)) / 100, 6)', q); st['分转元'] += k
        q, k = re.subn(r'\bGET_JSON_OBJECT\(', 'JSON_VALUE(', q); st['JSON_VALUE'] += k
        q, k = _datediff(q); st['DATEDIFF'] += k
        q, k = _zip(q); st['拉链当前版本'] += k
        e['sql'] = q
    return st
