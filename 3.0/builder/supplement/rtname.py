"""实时表命名：离线同粒度表名插入 _r 标识（docs/standards/数仓命名规范.md「实时表」）

规则：相同的表、相同的业务，实时和离线只差 _r 标识。
  离线 *_di  ↔ 实时 *_r_di      离线 *_df  ↔ 实时 *_r_df      离线 *_zip ↔ 实时 *_r_zip
  离线 *_hrs ↔ 实时 *_r_hrs     离线 *_f   ↔ 实时 *_r（非分区全量）
  没有离线同名表的实时表按自身粒度取后缀（1 分钟窗口 _r_min，今日增量 _r_di）。

客户字典里实时表统一写成 *_rt（后缀待定），这里按每张表的实际粒度给出新名字（显式列出、不靠推算），
字典加载后第一步改名（fin_report.apply 里、追加财务表之前），之后的生成、校验、页面都只认新名字。
"""
import re

# 旧名（客户字典 *_rt）→ 新名。按层、按粒度分组；每组注明依据
MAP = {
    # ODS：Flink CDC 源表（binlog 变更流，不落地），1行=1条源记录变更 → 当日增量
    **{f'ods_{t}_rt': f'ods_{t}_r_di' for t in (
        'ord_order_group', 'ord_order', 'ord_entitlement', 'ord_verify_record', 'ord_refund_order', 'ord_refund_detail',
        'fin_payment_record', 'fin_frozen_record', 'fin_fund_flow', 'inv_inventory_pool', 'inv_inventory_unit',
        'opr_risk_event', 'opr_notify_record', 'opr_complaint', 'opr_code_pool', 'opr_device',
        'trf_distribution_relation', 'cus_customer')},
    # DWD：按 travel_date 日分区、只算今日的明细 / 变更记录 → 与离线 *_di 同名只差 _r
    **{f'dwd_{t}_rt': f'dwd_{t}_r_di' for t in (
        'ord_order', 'ord_verify', 'ord_refund', 'fin_payment', 'fin_frozen', 'fin_merchant_order_fund', 'fin_balance_detail',
        'fin_fund_flow', 'inv_pool_change', 'inv_stock_change', 'opr_risk_event', 'opr_device_status_log', 'opr_notify',
        'opr_complaint', 'opr_code_pool', 'cus_customer_register', 'trf_distribution_credit')},
    # DWS：1 分钟滚动窗口汇总（TUMBLE 1 MINUTE）→ 分钟级增量
    **{f'dws_{t}_rt': f'dws_{t}_r_min' for t in (
        'ord_tenant_sku_trade', 'ord_tenant_sku_verify', 'ord_verify_point_flow', 'opr_risk_rule_hit', 'opr_notify', 'cus_tenant_growth')},
    # DWS：持续聚合（按主键更新）的今日状态，离线同粒度表是 *_di → *_r_di
    'dws_opr_device_rt': 'dws_opr_device_r_di', 'dws_opr_complaint_rt': 'dws_opr_complaint_r_di',
    # DWS：持续聚合的今日全量快照，离线同粒度表是 *_df → *_r_df
    'dws_inv_sku_stock_rt': 'dws_inv_sku_stock_r_df', 'dws_opr_code_pool_rt': 'dws_opr_code_pool_r_df',
    'dws_trf_distributor_credit_rt': 'dws_trf_distributor_credit_r_df',
    # ADS 物化视图（改名时另加 view_ 标识，见 grain.MV_RT）：× 1 分钟窗口 → _r_min；× 今日 → _r_di；× 当前（全量快照）→ _r_df
    'ads_ord_realtime_sales_rt': 'ads_ord_realtime_sales_r_min', 'ads_ord_realtime_flow_rt': 'ads_ord_realtime_flow_r_min',
    'ads_opr_risk_alert_rt': 'ads_opr_risk_alert_r_min',
    'ads_ord_tenant_trade_overview_rt': 'ads_ord_tenant_trade_overview_r_di', 'ads_ord_sku_sales_rank_rt': 'ads_ord_sku_sales_rank_r_di',
    'ads_ord_channel_sales_rt': 'ads_ord_channel_sales_r_di', 'ads_sup_platform_overview_rt': 'ads_sup_platform_overview_r_di',
    'ads_opr_operation_monitor_rt': 'ads_opr_operation_monitor_r_di',
    'ads_inv_realtime_stock_rt': 'ads_inv_realtime_stock_r_df', 'ads_trf_credit_alert_rt': 'ads_trf_credit_alert_r_df',
}

# 实时表：后缀是 _r 或 _r_<离线时间粒度后缀>（含视图，如 ads_view_ord_realtime_flow_r_min）
_RT = re.compile(r'_r(?:_(?:hrs|di|df|wk|mo|q|yr|zip|min|ti|tf)(?:_f)?)?$')
_PAT = re.compile(r'(?<![A-Za-z0-9])(' + '|'.join(sorted(map(re.escape, MAP), key=len, reverse=True)) + r')\b')


def is_rt(t):
    """表名（可带库名）是否实时表"""
    return bool(_RT.search(str(t)))


def offline(t):
    """实时表 → 离线同名表（_r_di → _di，_r → _f）；不是实时表原样返回"""
    return re.sub(r'_r(_\w+)?$', lambda m: m.group(1) or '_f', t) if is_rt(t) else t


def realtime(t):
    """离线表 → 实时同名表（_di → _r_di，_f → _r）；已是实时表原样返回"""
    if is_rt(t):
        return t
    return re.sub(r'_f$', '_r', t) if t.endswith('_f') and not re.search(r'_(hrs|wk|mo|q|yr|min)_f$', t) \
        else re.sub(r'_([a-z]+(?:_f)?)$', r'_r_\1', t)


def rename(o):
    """字符串 / 列表 / 字典里的旧实时表名统一换成新名"""
    if isinstance(o, str):
        return _PAT.sub(lambda m: MAP[m.group(1)], o)
    if isinstance(o, list):
        return [rename(x) for x in o]
    if isinstance(o, dict):
        return {rename(k): rename(v) for k, v in o.items()}
    return o


RULE = '离线同名表插入 _r 标识（_r_di / _r_min / _r_df 等，见命名规范「实时表」）'
# 客户字典里写着「_rt 待定」的单元格 → 定稿后的说法（原文逐字匹配，找不到即报错，避免客户改版后静默漏改）
TEXT = {
    '实时（后缀待定）': '实时（_r 标识 + 时间粒度后缀）',                                   # 表清单「后缀含义」
    '实时表后缀 _rt 待确认': '实时表：' + RULE,                                              # 表清单「备注」
    '后缀 _rt 待确认': '后缀：' + RULE,                                                      # 分层汇总「实时链路」
    '54 张用 _rt': '54 张原用 _rt，已改为 _r 标识',                                           # 质量体检
    '规范最细到 _hrs，_rt 需规范补充': '规范原只到 _hrs；已补：' + RULE,
    '规范最细到 _hrs，建议新增 _rt': '已定：' + RULE,                                         # 待确认事项 #5
}


def apply(S):
    """客户字典全部 sheet：实时表改名，「_rt 待定」的说明改成定稿规则"""
    hit = set()
    for v in S.values():
        v['rows'] = rename(v['rows'])
        for r in v['rows']:
            for i, x in enumerate(r):
                for old, new in TEXT.items():
                    if isinstance(x, str) and old in x:
                        x = r[i] = x.replace(old, new)
                        hit.add(old)
        if v is S.get('质量体检'):
            for r in v['rows']:
                if r[1:3] == ['实时表粒度后缀', TEXT['54 张用 _rt']] and r[3] == '待定':
                    r[3] = '通过'      # 质量体检状态只有 待定 / 提示 / 通过
    miss = set(TEXT) - hit
    if miss:
        raise ValueError(f'rtname: 客户字典里找不到 {sorted(miss)}')
