"""实时只算今日（2026-11-30 确认）：Flink 实现，实时链路只产出今日；昨日及以前一律取离线 T+1 定版表，报表服务按日期分段拼接。

- 实时表（DWD / DWS / ADS · 实时）统一：StarRocks 按 travel_date 日分区，只保留今日 + 昨日；
  昨日分区只在离线定版产出前兜底（早上离线任务完成前，昨日仍查实时），之后自动过期。
- 每张实时表登记对应的离线定版表（昨日及以前查它）；没有离线对应的（实时大屏、预警）注明只看今日。
- StarRocks 异步物化视图：按日分区的加 partition_ttl_number = 2（与源表同样只留两天）；不分区的视图本身只取今日（WHERE 今日）。
"""
import re

PART = 'StarRocks 按 travel_date 日分区，只保留今日 + 昨日（昨日在离线 T+1 定版前兜底查询，之后自动过期）'
# 实时表 → 离线定版表（名字不能直接对上的）
OFFLINE = {
    'dws_ord_tenant_sku_trade_rt': 'dws_ord_tenant_sku_channel_trade_di',
    'dws_ord_verify_point_flow_rt': 'dws_ord_verify_point_flow_hrs',
    'dws_fin_account_fund_rt': 'dws_fin_account_balance_df',
    'ads_fin_account_fund_rt': 'ads_fin_account_fund_df',
    'dwd_trf_distribution_credit_rt': 'dim_trf_distribution_relation_zip',
    'dwd_fin_account_balance_rt': 'dwd_fin_account_balance_df',
    'dwd_opr_code_pool_rt': 'dim_opr_code_pool_df',
    'ads_ord_realtime_sales_rt': 'ads_ord_tenant_trade_overview_di',
    'ads_ord_channel_sales_rt': 'ads_ord_channel_sales_structure_di',
    'ads_ord_realtime_flow_rt': 'ads_ord_verify_flow_hrs',
    'ads_inv_realtime_stock_rt': 'ads_inv_stock_sellout_df',
    'ads_opr_risk_alert_rt': 'ads_opr_risk_monitor_di',
    'ads_trf_credit_alert_rt': 'dws_trf_distributor_credit_df',
}
NOTE_MARK = '只算今日'


def offline_of(name, names):
    if name in OFFLINE and OFFLINE[name] in names:
        return OFFLINE[name]
    base = name[:-3]
    return next((base + s for s in ('_di', '_df', '_hrs', '_f', '_zip', '_mo') if base + s in names), None)


def apply(data2):
    T = data2['表清单']
    ti = {c: i for i, c in enumerate(T['cols'])}
    short = lambda s: str(s).split('.', 1)[-1]
    names = {short(r[ti['表名（库.表）']]) for r in T['rows']}
    n = 0
    for r in T['rows']:
        lay = str(r[ti['分层']])
        if '实时' not in lay or 'ODS' in lay:
            continue
        name = short(r[ti['表名（库.表）']])
        r[ti['分区']] = PART
        note = str(r[ti['备注']] or '')
        if NOTE_MARK not in note:
            off = offline_of(name, names)
            add = (f'实时只算今日；昨日及以前查离线定版 {off}（T+1），报表服务按日期分段拼接' if off
                   else '实时只算今日（运营实时监控，汇总多个主题；历史查各主题的离线汇总）')
            r[ti['备注']] = add + ('；' + note if note else '')
        n += 1
    return n


def mv_ttl(etl):
    """StarRocks 异步物化视图：分区只留两天（与源表一致）"""
    for e in etl.values():
        s = e.get('sql') or ''
        if 'CREATE MATERIALIZED VIEW' in s and re.search(r'^PARTITION BY travel_date', s, re.M) and 'partition_ttl_number' not in s:
            e['sql'] = re.sub(r'^(REFRESH ASYNC[^\n]*)$',
                              r'\1\nPROPERTIES ("partition_ttl_number" = "2")                         -- 只保留今日 + 昨日分区（实时只算今日）',
                              s, count=1, flags=re.M)
