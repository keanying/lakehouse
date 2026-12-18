"""模型检测（2.0 / 3.0 共用）：循环依赖、链路过长、模型冗余、指标冗余。

在上游表 / 字段上游按 SQL 重算之后运行（flow.lineage、2.0 的 collin 之后），结果并入核对报告（标准化自检）。
- 循环依赖：表级血缘有环（含自引用）
- 链路过长：从 ODS 到这张表最长要经过几张表。标准链路 ODS → DWD → DWS → ADS 是 4 张；
  允许 DWD、DWS 各多一跳同层基础表（数据流规范第 3 条），上限 6 张，超过的列出完整路径
- 模型冗余：同层、同时效、同粒度的表，字段重合度 ≥ 70%（候选合并）
- 指标冗余：同层同粒度的两张表用同一套上游字段、同一个算法各算了一遍同一个指标（只该算一次，另一张引用；直接引用上游字段不算）；
  同一张表里两列取同一个上游、同一个算法（表内重复列）；
  同一指标名在汇总层 / 应用层口径不同（同名不同义）
"""
import collections
import re
from supplement import rtname

LIMIT = 6                      # 从 ODS 起事实链路最长经过的表数
DIM_LIMIT = 3                  # 维表自身深度（ODS → DIM → DIM）
LAYERS = ('ODS', 'DIM', 'DWD', 'DWS', 'ADS')


def _toks(s):
    return [x.strip() for x in re.split(r'[、,，;\s]+', str(s or '')) if x.strip()]


def _short(s):
    s = str(s)
    return s if s.startswith('pft-') else s.split('.', 1)[-1]


def _base(layer):
    return re.sub(r'（.*?）|\(.*?\)', '', str(layer)).strip()


def _grain(g):
    g = re.sub(r'^1\s*行\s*=\s*', '', str(g or ''))
    g = re.sub(r'[（(].*?[)）]', '', g)
    return re.sub(r'[\s×x*,，、]+', '×', g).strip('×').lower()


def _expr(s):
    s = str(s or '').lower()
    s = re.sub(r'\b[a-z_]+\.(?=[a-z_]+)', '', s)        # 去掉表名 / 别名前缀
    return re.sub(r'\s+', '', s)


def _passthru(proc):
    return bool(re.match(r'^\s*[\w.]+\s*[：:]\s*(当日值|统计日日终快照|当日位图|日终值)(（[^）]*）)*\s*$', str(proc or '')))


def run(S, metric_cats=('指标', '度量')):
    T, F = S['表清单'], S['字段清单']
    ti = {c: i for i, c in enumerate(T['cols'])}
    fi = {c: i for i, c in enumerate(F['cols'])}
    tb = {}
    for r in T['rows']:
        n = _short(r[ti['表名（库.表）']])
        tb[n] = dict(layer=_base(r[ti['分层']]), rt='实时' in str(r[ti['分层']]) or rtname.is_rt(n), grain=_grain(r[ti['粒度']]) if '粒度' in ti else '',
                     up=[_short(x) for x in _toks(r[ti['上游表']])], cn=str(r[ti['表中文名']] or '') if '表中文名' in ti else '')
    flds = collections.defaultdict(dict)
    for r in F['rows']:
        flds[_short(r[fi['表名（库.表）']])][str(r[fi['字段名']])] = r
    up = {k: [u for u in v['up'] if u in tb and u != k] for k, v in tb.items()}
    out = []

    # ---- 1. 循环依赖（Tarjan 强连通分量）
    idx, low, st, on, comps, c = {}, {}, [], set(), [], [0]

    def scc(v):
        idx[v] = low[v] = c[0]; c[0] += 1; st.append(v); on.add(v)
        for w in up[v]:
            if w not in idx:
                scc(w); low[v] = min(low[v], low[w])
            elif w in on:
                low[v] = min(low[v], idx[w])
        if low[v] == idx[v]:
            comp = []
            while True:
                w = st.pop(); on.discard(w); comp.append(w)
                if w == v:
                    break
            if len(comp) > 1:
                comps.append(sorted(comp))
    import sys
    sys.setrecursionlimit(10000)
    for v in tb:
        if v not in idx:
            scc(v)
    selfloop = [k for k, v in tb.items() if k in v['up']]
    cyc = [['、'.join(x), len(x)] for x in comps] + [[k, 1] for k in selfloop]
    out.append(('中' if cyc else '提示', '模型检测', '循环依赖' + ('' if cyc else '：无'),
                f'表级血缘（按加工 SQL 实际读的表）共 {len(tb)} 张表，' + (f'发现 {len(cyc)} 个环' if cyc else '没有环，调度可以拓扑排序'),
                '环内任选一张改读更下层的基础表（数据流规范第 1 条）', ['环内的表', '表数'], cyc, 'M01'))

    # ---- 2. 链路过长
    # 事实链路：ODS → DWD → DWS → ADS，维表是查找支路，不计入事实链路（单独查维表自身深度）；
    # 实时表读同名离线表（x_r_di 读 x_di、x_r_df 读 x_df 当底数）是同一个模型的两种时效，这一跳不计
    def sib(a, b):
        return re.sub(r'_(r(?:_[a-z]+(?:_f)?)?|di|df|f)$', '', a) == re.sub(r'_(r(?:_[a-z]+(?:_f)?)?|di|df|f)$', '', b) and a != b

    memo = {}

    def longest(v, fact, seen=()):
        """返回 (计数长度, 路径)；fact=True 时跳过维表上游"""
        k = (v, fact)
        if k in memo:
            return memo[k]
        if v in seen:
            return (1, [v])
        best = (0, [])
        for u in up[v]:
            ly = tb[u]['layer']
            if ly not in LAYERS or (fact and ly == 'DIM'):
                continue
            n, p = longest(u, fact, seen + (v,))
            if sib(u, v):
                n -= 1
            if n > best[0]:
                best = (n, p)
        memo[k] = (best[0] + 1, best[1] + [v])
        return memo[k]
    dist = collections.Counter()
    long_rows = []
    for k, v in tb.items():
        if v['layer'] not in ('DWD', 'DWS', 'ADS'):
            continue
        n, p = longest(k, True)
        if v['layer'] == 'ADS':
            dist[n] += 1
        if n > LIMIT:
            long_rows.append([k, v['layer'] + ('（实时）' if v['rt'] else ''), n, ' → '.join(p)])
    dim_rows = []
    for k, v in tb.items():
        if v['layer'] == 'DIM':
            n, p = longest(k, False)
            if n > DIM_LIMIT:
                dim_rows.append([k, 'DIM', n, ' → '.join(p)])
    # 应用层读应用层（实时读同名离线底数除外）：口径二次加工，最容易拉长链路
    aa = sorted([k, '、'.join(u for u in up[k] if tb[u]['layer'] == 'ADS' and not sib(u, k))] for k, v in tb.items()
                if v['layer'] == 'ADS' and any(tb[u]['layer'] == 'ADS' and not sib(u, k) for u in up[k]))
    long_rows.sort(key=lambda r: (-r[2], r[0]))
    rows2 = long_rows + sorted(dim_rows, key=lambda r: (-r[2], r[0]))
    mx = max([longest(k, True)[0] for k, v in tb.items() if v['layer'] in ('DWD', 'DWS', 'ADS')] or [0])
    out.append(('中' if rows2 else '提示', '模型检测', f'链路过长（事实链路超过 {LIMIT} 张表）' + ('' if rows2 else '：无'),
                f'从 ODS 到表的事实链路最长经过的表数（含两端，维表是查找支路不计入，实时读同名离线底数不计一跳）。'
                f'标准 ODS → DWD → DWS → ADS 为 4 张，允许 DWD、DWS 各一跳同层基础表，上限 {LIMIT}；当前最长 {mx} 张；'
                f'ADS 分布 ' + '、'.join(f'{d} 张：{n}' for d, n in sorted(dist.items())) +
                f'。维表自身深度上限 {DIM_LIMIT}（ODS → DIM → DIM）' + (f'；应用层读应用层 {len(aa)} 张：' + '；'.join(f'{a} ← {b}' for a, b in aa) if aa else '；无应用层读应用层'),
                '把中间的同层汇总改为直接读基础表，或把只被一张表用的中间表并入下游', ['表', '分层', '链路表数', '最长路径'], rows2, 'M02'))

    # ---- 3. 模型冗余：同层、同时效、同粒度，字段重合 ≥ 70%
    grp = collections.defaultdict(list)
    for k, v in tb.items():
        if v['layer'] in ('DWD', 'DWS', 'ADS') and v['grain']:
            grp[(v['layer'], v['rt'], v['grain'])].append(k)
    red = []
    for (ly, rt, g), ks in grp.items():
        ks.sort()
        for i in range(len(ks)):
            for j in range(i + 1, len(ks)):
                a, b = ks[i], ks[j]
                fa = {f for f in flds[a] if f not in ('travel_date', 'etl_time', 'update_time')}
                fb = {f for f in flds[b] if f not in ('travel_date', 'etl_time', 'update_time')}
                if not fa or not fb:
                    continue
                jac = len(fa & fb) / len(fa | fb)
                if jac >= 0.7:
                    red.append([a, b, ly + ('（实时）' if rt else ''), tb[a]['grain'], f'{jac:.0%}', len(fa & fb)])
    red.sort(key=lambda r: (r[2], r[4]), reverse=True)
    out.append(('中' if red else '提示', '模型检测', '模型冗余（同层同粒度、字段重合 ≥ 70%）' + ('' if red else '：无'),
                '同一层、同一时效、粒度相同且字段大部分相同的两张表，通常是同一个模型建了两遍',
                '合并为一张（不同取值用类型字段区分），下游改读合并后的表', ['表 A', '表 B', '分层', '粒度', '字段重合', '相同字段数'], red, 'M03'))

    # ---- 4. 指标冗余：同层同粒度、同上游字段、同算法，在不同表里各算一遍
    key = collections.defaultdict(list)
    intra = collections.defaultdict(lambda: collections.defaultdict(list))
    names = collections.defaultdict(lambda: collections.defaultdict(set))
    for t, fs in flds.items():
        v = tb.get(t)
        if not v or v['layer'] not in ('DWS', 'ADS'):
            continue
        for n, r in fs.items():
            if str(r[fi['字段类别']]) not in metric_cats:
                continue
            ups = tuple(sorted(_toks(r[fi['上游字段']]))) if '上游字段' in fi else ()
            ex = _expr(r[fi['加工 / 来源']])
            # 直接引用上游一个字段（当日值 / 日终快照 / 位图透传）是「引用」不是「重复计算」，不算冗余
            if ups and ex and not (len(ups) == 1 and _passthru(r[fi['加工 / 来源']])):
                key[(v['layer'], v['rt'], v['grain'], ups, ex)].append((t, n))
            if ups and ex:
                intra[t][(ups, re.sub(r'（口径[^）]*）', '', ex), str(r[fi['类型']]).upper())].append(n)
            cm = re.sub(r'^其中', '', re.split(r'[：:（(，,]', str(r[fi['字段注释']] or ''))[0].strip())
            names[(v['layer'], n)][cm].add(t)
    dup = []
    for (ly, rt, g, ups, ex), lst in key.items():
        ts = sorted({t for t, _ in lst})
        if len(ts) > 1:
            dup.append([ly + ('（实时）' if rt else ''), '、'.join(sorted({n for _, n in lst})), '、'.join(ts), g, '、'.join(ups)[:120]])
    dup.sort()
    out.append(('中' if dup else '提示', '模型检测', '指标冗余（同口径在同粒度多张表重复计算）' + ('' if dup else '：无'),
                '同一层、同一粒度，两张及以上的表用同一组上游字段、同一个算法各算了一遍同一个指标',
                '只在一张表里算，其他表引用（或合并表）；口径以算的那张为准', ['分层', '指标字段', '表', '粒度', '上游字段'], dup, 'M04'))
    same = []
    for t, g in intra.items():
        for (ups, ex, _ty), ns in g.items():
            if len(ns) > 1:
                same.append([t, tb[t]['layer'] + ('（实时）' if tb[t]['rt'] else ''), '、'.join(sorted(ns)), '、'.join(ups)[:120]])
    same.sort()
    out.append(('中' if same else '提示', '模型检测', '表内重复列（同一张表两列取同一个上游、同一个算法）' + ('' if same else '：无'),
                '比率分子 / 分母与同表基础列是同一个值时，只应存一列（比率引用基础列）',
                '删掉重复列，比率公式改引用基础列', ['表', '分层', '重复的列', '上游字段'], same, 'M06'))
    syn = []
    for (ly, n), cms in names.items():
        cms = {k: v for k, v in cms.items() if k}
        if len(cms) > 1:
            syn.append([ly, n, ' ｜ '.join(f'{k}（{"、".join(sorted(v))}）' for k, v in sorted(cms.items()))])
    syn.sort()
    out.append(('低' if syn else '提示', '模型检测', '同名不同义（同一指标名口径描述不同）' + ('' if syn else '：无'),
                '汇总层 / 应用层同一个字段名在不同表里的中文口径不同，取数方容易拿错', '统一口径（改名或改注释），一个名字只对应一个口径',
                ['分层', '字段名', '各口径（表）'], syn, 'M05'))
    return [dict(id=k, level=lv, cat=cat, title=ti_, detail=d, suggest=sg, cols=cols, rows=rows[:300], n=len(rows))
            for lv, cat, ti_, d, sg, cols, rows, k in out]


def attach(res, found):
    """单独挂在核对结果的 model 下（不混进客户原版字典的核对项），页面「核对报告 / 标准化自检」顶部展示"""
    res['model'] = found
    return '；'.join(f"{f['id']} {f['title'].split('（')[0].split('：')[0]} {f['n']}" for f in found)
