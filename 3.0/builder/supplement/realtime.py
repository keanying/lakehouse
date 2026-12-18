"""实时只算今日（2026-11-30 确认；2026-12 调整为「服务表 + 离线覆盖」）：
- 服务层只有报表直接查的两张明细服务表（资金事实、资金流水；2026-12 起不再为报表定制 ADS / 日汇总），与离线同一逻辑、同一表结构（字段、类型、顺序一致）；
  实时只处理今日分区，T+1 离线加工完成后把该日分区同步过来整体覆盖。报表服务只查服务表 + 日终快照，汇总在查询时现场算。

实时按需建设，不要求离线与实时逐表对齐（2026-11-30 确认）：
- 需求内：《3.0 通用财务报表 · 需求说明》的今日段（订单报表 / 余额报表 / 商户总览）用到实时，
  两张财务明细服务表沿上游追到的实时表（含实时 ODS 流）标「需求内」，随财务报表一期上线；
- 扩展：客户字典里其余实时表（实时大屏、风控预警、库存、运营监控…）当前需求未用到，定义与加工逻辑先保留，标「扩展 · 按需启用」，
  有需求时再接入调度；不为它们补离线对齐。

- 中间层实时表（DWD / DWS · 实时，非服务表）：StarRocks 按 travel_date 日分区，只保留今日 + 昨日（跨零点的退款 / 核销要回找昨日支付），
  不直接对外查询。
- 每张实时表登记对应的离线定版表（昨日及以前查它）；没有离线对应的（实时大屏、预警）注明只看今日。
- StarRocks 异步物化视图：按日分区的加 partition_ttl_number = 2（与源表同样只留两天）；不分区的视图本身只取今日（WHERE 今日）。
"""
import re
from supplement import rtname

PART = 'StarRocks 按 travel_date 日分区，只保留今日 + 昨日（昨日在离线 T+1 定版前兜底查询，之后自动过期）'
# 实时表 → 离线定版表（名字不能直接对上的）
OFFLINE = {
    'dws_ord_tenant_sku_trade_r_min': 'dws_ord_tenant_sku_channel_trade_di',
    'dws_ord_verify_point_flow_r_min': 'dws_ord_verify_point_flow_hrs',
    'dwd_trf_distribution_credit_r_di': 'dim_trf_distribution_relation_zip',
    'dwd_opr_code_pool_r_di': 'dim_opr_code_pool_df',
    'ads_view_ord_realtime_sales_r_min': 'ads_ord_tenant_trade_overview_di',
    'ads_view_ord_channel_sales_r_di': 'ads_ord_channel_sales_structure_di',
    'ads_view_ord_realtime_flow_r_min': 'ads_ord_verify_flow_hrs',
    'ads_view_inv_realtime_stock_r_df': 'ads_inv_stock_sellout_df',
    'ads_view_opr_risk_alert_r_min': 'ads_opr_risk_monitor_di',
    'ads_view_trf_credit_alert_r_df': 'dws_trf_distributor_credit_df',
}
NOTE_MARK = '只算今日'
SERVE = {'dwd_fin_merchant_order_fund_r_di', 'dwd_fin_fund_flow_r_di'}   # 服务表（报表服务直接查的明细，不落定制 ADS）：今日实时 + 历史由离线 T+1 同步覆盖


def offline_of(name, names):
    if name in OFFLINE and OFFLINE[name] in names:
        return OFFLINE[name]
    if rtname.offline(name) in names:                     # 相同业务：离线同名表（只差 _r 标识）
        return rtname.offline(name)
    base = re.sub(r'_r(_\w+)?$', '', name)               # 没有同粒度离线表（如 1 分钟窗口）：取同实体的离线表
    return next((base + s for s in ('_di', '_df', '_hrs', '_f', '_zip', '_mo') if base + s in names), None)


FIN_ROOTS = ('dwd_fin_merchant_order_fund_r_di', 'dwd_fin_fund_flow_r_di')
NEED = '【需求内 · 3.0 财务报表今日段】'
EXT = '【扩展 · 按需启用】当前需求未用到：表定义与加工逻辑先保留，需要时再接入调度（不要求与离线逐表对齐）'
USED = set()


def apply(data2):
    T = data2['表清单']
    ti = {c: i for i, c in enumerate(T['cols'])}
    short = lambda s: str(s).split('.', 1)[-1]
    names = {short(r[ti['表名（库.表）']]) for r in T['rows']}
    rt = {short(r[ti['表名（库.表）']]): r for r in T['rows'] if '实时' in str(r[ti['分层']])}
    up = {k: [x.strip() for x in re.split('[、,，]', str(r[ti['上游表']] or '')) if x.strip()] for k, r in rt.items()}
    st = [x for x in FIN_ROOTS if x in rt]
    while st:                                             # 财务实时报表沿上游追到的实时表 = 需求内
        t = st.pop()
        if t not in USED:
            USED.add(t)
            st += [u for u in up.get(t, []) if u in rt]
    for name, r in rt.items():
        note = str(r[ti['备注']] or '')
        if NEED in note or EXT in note:
            continue
        ods = 'ODS' in str(r[ti['分层']])
        if name in SERVE:
            off = offline_of(name, names)
            r[ti['备注']] = NEED + f'服务表：与离线 {off} 同一逻辑、同一表结构；实时只处理今日分区，T+1 离线跑完后同步覆盖该日分区；报表服务只查本表' + ('；' + note if note else '')
            continue
        if not ods:
            r[ti['分区']] = PART
        if name in USED:
            off = None if ods else offline_of(name, names)
            add = NEED + ('中间层：实时只算今日（分区留昨日 + 今日供跨零点回找），不对外查询；对应离线 ' + off if off else '实时只算今日')
        else:
            add = EXT + ('' if ods else '；实时只算今日')
        r[ti['备注']] = add + ('；' + note if note else '')
    return len(USED)


def mv_ttl(etl):
    """StarRocks 异步物化视图：分区只留两天（与源表一致）"""
    for e in etl.values():
        s = e.get('sql') or ''
        if 'CREATE MATERIALIZED VIEW' in s and re.search(r'^PARTITION BY travel_date', s, re.M) and 'partition_ttl_number' not in s:
            e['sql'] = re.sub(r'^(REFRESH ASYNC[^\n]*)$',
                              r'\1\nPROPERTIES ("partition_ttl_number" = "2")                         -- 只保留今日 + 昨日分区（实时只算今日）',
                              s, count=1, flags=re.M)


def align(data2, etl):
    """服务表与离线逐字段一致（同名、同类型、同序）：字典里的实时服务表字段 = 离线表字段（离线表经过合并 / 改名后的最终版）；
    加工逻辑里的 @@COLS:离线表@@ 占位换成最终字段列表（外层按离线顺序取列）。返回 {服务表: 字段数}"""
    F = data2['字段清单']
    fi = {c: i for i, c in enumerate(F['cols'])}
    T = data2['表清单']
    ti = {c: i for i, c in enumerate(T['cols'])}
    short = lambda s: str(s).split('.', 1)[-1]
    names = {short(r[ti['表名（库.表）']]) for r in T['rows']}
    rows_of = {}
    for r in F['rows']:
        rows_of.setdefault(short(r[fi['表名（库.表）']]), []).append(r)
    out = {}
    for rt in sorted(SERVE):
        off = offline_of(rt, names)
        if not off or rt not in rows_of:
            continue
        keep = rows_of[rt][0]
        new = []
        for k, r in enumerate(rows_of[off], 1):
            x = list(r)
            for c in ('分层', '表名（库.表）', '表中文名'):
                x[fi[c]] = keep[fi[c]]
            x[fi['序号']] = k
            x[fi['加工 / 来源']] = f'同 {off}.{r[fi["字段名"]]}（今日实时重算，T+1 离线同步覆盖）'
            if '上游字段' in fi:
                x[fi['上游字段']] = f'{str(r[fi["表名（库.表）"]])}.{r[fi["字段名"]]}'
            new.append(x)
        F['rows'] = [r for r in F['rows'] if short(r[fi['表名（库.表）']]) != rt]
        F['rows'].extend(new)
        out[rt] = len(new)
    for t, e in etl.items():
        s = e.get('sql') or ''
        for m in set(re.findall(r'@@COLS:(\w+)@@', s)):
            cols = [r[fi['字段名']] for r in F['rows'] if short(r[fi['表名（库.表）']]) == m]
            s = s.replace(f'@@COLS:{m}@@', ',\n'.join('    q.' + c for c in cols))
        e['sql'] = s
    return out
