"""页面「财务报表」：需求原型 → 交互 → 表怎么出 → 报表服务查 ADS 的 SQL。

依据《3.0 通用财务报表 · 需求说明》v1.0、《口径说明》2026-11-24 版与业务原型（商户后台 · 财务 · 报表中心）。
SQL 为 StarRocks 方言，参数用 :name 占位，由报表服务按白名单拼装（维度列名只能取下表 DIM_UI 里的，不接受前端传任意列名）。
"""
from supplement.fin_report import DIMS

DOC = '《3.0 通用财务报表 · 需求说明》v1.0（2026-11-24）· 业务原型 v1.0 · 2026-11-30 确认：今天实时、历史 T+1，按日期分段拼接'

# 订单报表的维度（原型「统计维度」芯片）：列, 界面名, 适用侧, 名称翻译
DIM_UI = [
    ('spu_id', '产品', '共用', ('hive_catalog.dim.dim_prd_spu_zip', 'spu_id', 'spu_name')),
    ('sku_id', '票种', '共用', ('hive_catalog.dim.dim_prd_sku_zip', 'sku_id', 'sku_name')),
    ('channel_type', '下单渠道', '共用', None),
    ('seller_staff_id', '售票员', '共用', ('hive_catalog.dim.dim_sup_staff_zip', 'staff_id', 'staff_name')),
    ('sale_point_code', '售票站点', '共用', None),
    ('payer_tenant_id', '付款方（分销商）', '收侧', ('hive_catalog.dim.dim_sup_tenant_zip', 'tenant_id', 'tenant_name')),
    ('sale_unit_price_amt', '卖出单价', '收侧', None),
    ('receive_pay_method_type', '收款支付方式', '收侧', None),
    ('payee_tenant_id', '收款方（供应商）', '付侧', ('hive_catalog.dim.dim_sup_tenant_zip', 'tenant_id', 'tenant_name')),
    ('buy_unit_price_amt', '买入单价', '付侧', None),
    ('pay_pay_method_type', '付款支付方式', '付侧', None),
]
assert {d[0] for d in DIM_UI} <= set(DIMS)
DUI = {d[0]: d for d in DIM_UI}
SIDE_DIMS = {s: [d[0] for d in DIM_UI if d[2] in ('共用', s)] for s in ('收侧', '付侧')}

ORD_OFF, ORD_RT = 'ads.ads_fin_order_report_dim_di', 'ads.ads_fin_order_report_dim_rt'
DET_OFF, DET_RT = 'dwd.dwd_fin_merchant_order_fund_di', 'dwd.dwd_fin_merchant_order_fund_rt'
BAL_OFF, BAL_RT = 'ads.ads_fin_balance_report_di', 'ads.ads_fin_balance_report_rt'
EXP_OFF, EXP_RT = 'ads.ads_fin_expense_report_di', 'ads.ads_fin_expense_report_rt'
DIMLAB = {'account_no': '账本', 'fee_item_type': '费用项'}   # 资金类报表的固定维度
BDET_OFF, BDET_RT = 'dwd.dwd_fin_fund_flow_di', 'dwd.dwd_fin_fund_flow_rt'   # 余额明细已并入资金流水明细（本方商户行 report_code 有值）
MER_OFF, MER_RT = 'ads.ads_fin_merchant_report_di', 'ads.ads_fin_merchant_report_rt'

D0 = "DATE_FORMAT(DATE_SUB(STR_TO_DATE(:d1, '%Y%m%d'), INTERVAL 1 DAY), '%Y%m%d')"     # 统计周期首日前一天（期初）
BKT = "GREATEST(DATE_FORMAT(DATE_TRUNC(:grain, STR_TO_DATE({x}, '%Y%m%d')), '%Y%m%d'), :d1)"   # 时间桶：按日 / 按月（需求 7.6），与周期取交集
NXT = "DATE_FORMAT(DATE_ADD(STR_TO_DATE(travel_date, '%Y%m%d'), INTERVAL 1 DAY), '%Y%m%d')"
LAST = BKT.format(x=':d2')

PARAMS = [(':mid', '本方商户租户ID（登录商户，服务端注入，不接受前端传）'),
          (':d1 / :d2', '统计周期首日 / 末日，yyyyMMdd'),
          (':grain', "时间粒度：'day' 按日 / 'month' 按月（需求 7.6：只有这两档，切换不改变查询区间）"),
          (':fixed', '离线定版水位 = 离线 ADS 已同步到 StarRocks 的最大日期（正常为昨天；凌晨离线未跑完时为前天）。≤ 水位查离线 T+1，之后查实时'),
          (':page_size / :offset', '明细分页（原型 20 条 / 页）')]


def seg(off, rt, cols, where):
    """分段拼接：定版水位及以前查离线、之后查实时（字段一致）"""
    return (f"    SELECT {cols}\n    FROM {off}\n    WHERE {where} AND travel_date <= :fixed\n"
            f"    UNION ALL   -- 水位之后（昨日兜底 + 今日）查实时\n"
            f"    SELECT {cols}\n    FROM {rt}\n    WHERE {where} AND travel_date > :fixed")


def names(dims, src='r'):
    """维度 ID → 名称（当前版本）；ROLLUP 后再关联，避免名称参与分组"""
    sel, js = [], []
    for i, d in enumerate(dims):
        nm = DUI[d][3]
        if nm:
            t, k, c = nm
            al = f'n{i}'
            js.append(f"LEFT JOIN (SELECT {k}, {c} FROM {t} WHERE travel_date = :fixed AND end_date = '9999-12-31') {al} ON {al}.{k} = {src}.{d}")
            z = {'payer_tenant_id': '散客', 'payee_tenant_id': '自营'}.get(d)
            zz = f"IF({src}.{d} = 0, '{z}', NULL), " if z else ''
            sel.append(f"COALESCE({zz}{al}.{c}, IF({src}.{d} IS NULL, '—', CAST({src}.{d} AS STRING))) AS {d}_name")
        else:
            sel.append(f"COALESCE(CAST({src}.{d} AS STRING), '—') AS {d}_name")
    return sel, js


def order_sum_sql(rep):
    code, dims, cols = rep['code'], rep['dims'], rep['cols']
    snap = any(c[1] in ('open', 'close') for c in cols)
    dl = ', '.join(dims)
    meas = sorted({m for c in cols for m in c[2].replace('-', '').split('+') if m})
    base_cols = 'travel_date, ' + dl + ', ' + ', '.join(meas + (['close_amt'] if snap else []))
    x = [f"    SELECT {BKT.format(x='travel_date')} AS bkt, {dl}, {', '.join(meas)}" + (", 0 AS open_amt, 0 AS close_amt" if snap else '') +
         "\n    FROM base WHERE travel_date BETWEEN :d1 AND :d2"]
    if snap:
        x.append(f"    UNION ALL   -- 期初：每个时间桶首日的前一天日终余额，记到该桶\n"
                 f"    SELECT {NXT}, {dl}, {', '.join('0' for _ in meas)}, close_amt, 0\n"
                 f"    FROM base WHERE {NXT} BETWEEN :d1 AND :d2 AND {BKT.format(x=NXT)} = {NXT}")
        x.append(f"    UNION ALL   -- 期末：每个时间桶末日（周期末日，或次日开始新桶）的日终余额\n"
                 f"    SELECT {BKT.format(x='travel_date')}, {dl}, {', '.join('0' for _ in meas)}, 0, close_amt\n"
                 f"    FROM base WHERE travel_date BETWEEN :d1 AND :d2 AND (travel_date = :d2 OR {BKT.format(x=NXT)} = {NXT})")
    out = []
    for nm, kind, expr, note in cols:
        if kind == 'open':
            out.append(f"IF(GROUPING(bkt) = 1, SUM(IF(bkt = :d1, open_amt, 0)), SUM(open_amt)) AS {nm}   -- {note}")
        elif kind == 'close':
            out.append(f"IF(GROUPING(bkt) = 1, SUM(IF(bkt = {LAST}, close_amt, 0)), SUM(close_amt)) AS {nm}   -- {note}")
        else:
            e = ' + '.join(('-' if t.startswith('-') else '') + f"SUM({t.lstrip('-')})" for t in expr.split('+'))
            out.append(f"{e} AS {nm}   -- {note}")
    sel, js = names(dims)
    sql = f"""-- {rep['name']} · 汇总页（原型默认维度：日期 + {'、'.join(DUI[d][1] for d in dims)}；维度可增删、拖动排序）
WITH base AS (   -- ① 取数：本方商户 × 本报表；期初要多取周期首日前一天；分段拼接离线 T+1 与实时
{seg(ORD_OFF, ORD_RT, base_cols, f"merchant_tenant_id = :mid AND report_code = '{code}' AND travel_date BETWEEN {D0} AND :d2")}
),
x AS (   -- ② 落时间桶：期间值取周期内每天{'；时点值只取每个桶的「首日前一天」（期初）和「末日」（期末），不跨天相加' if snap else ''}
{chr(10).join(x)}
),
r AS (   -- ③ 按所选维度汇总并出每层小计（ROLLUP 顺序 = 界面维度顺序）
    SELECT bkt, {dl},
           {(','+chr(10)+'           ').join(out)},
           GROUPING_ID(bkt, {dl}) AS lvl   -- 0 = 明细行；越大越上层；全为 1 = 合计
    FROM x
    GROUP BY ROLLUP(bkt, {dl})
)
SELECT r.lvl, r.bkt AS stat_date,
       {(','+chr(10)+'       ').join(sel)},
       {', '.join('r.' + c[0] for c in cols)}
FROM r
{chr(10).join(js)}
ORDER BY r.bkt, {', '.join('r.' + d for d in dims)}, r.lvl;   -- 点列头排序时改为该列，小计行跟在组后（服务端排）"""
    return sql


def det_cols(dims):
    return ('event_time, merchant_tenant_id, report_code, measure_code, fee_type_name, source_no, order_group_no, order_no, ticket_no, '
            + ', '.join(dims) + ', event_amt, balance_effect_amt, ticket_net_qty, confirm_ticket_qty, travel_date')


def det_select(rep):
    """明细列：明细页、点金额下钻、点期初 / 期末下钻三处完全一致（原型抽屉标注 4：同一笔流水在明细页和抽屉里必须长得一样）"""
    sel, js = names(rep['dims'], 'f')
    qty = 'confirm_ticket_qty' if rep['code'] in ('REVENUE', 'COST') else 'ticket_net_qty'
    return f"""SELECT f.event_time                                   AS trade_time,     -- 交易时间
       {(','+chr(10)+'       ').join(sel)},
       f.fee_type_name                                AS fee_type,       -- 费用类型：付款 / 退款 / 结算
       f.source_no                                    AS biz_flow_no,    -- 业务流水号（可复制）
       f.order_group_no                               AS biz_order_no,   -- 业务订单号
       f.order_no                                     AS rel_order_no,   -- 关联订单号
       f.{qty}                                        AS ticket_qty,     -- 票数
       f.balance_effect_amt                           AS amt             -- 金额（带符号：收 / 付 +，退 / 转 −）""", js


def order_det_sql(rep):
    code, dims = rep['code'], rep['dims']
    sel, js = det_select(rep)
    return f"""-- {rep['name']} · 明细页 / 点金额下钻（明细与汇总同一套归属规则，明细加总 = 汇总，7.3）
-- 下钻参数：:measures = 点的那一列对应的报表列（{rep['drill']}；点行合计 = 全部）；
--          该行每个维度值（小计行只带上层维度，空值「—」用 <=> NULL 匹配）；时间桶 → 该桶起止日
{sel}
FROM (
{seg(DET_OFF, DET_RT, det_cols(dims), f"merchant_tenant_id = :mid AND report_code = '{code}' AND travel_date BETWEEN :d1 AND :d2")}
) f
{chr(10).join(js)}
WHERE f.measure_code IN (:measures)
  AND f.{dims[0]} <=> :{dims[0]}   -- …其余维度同理，只带用户已选的维度
ORDER BY f.event_time DESC, f.source_no
LIMIT :page_size OFFSET :offset;"""


def snap_det_sql(rep):
    code, dims = rep['code'], rep['dims']
    sel, js = det_select(rep)
    return f"""-- {rep['name']} · 点「期初 / 期末」下钻：列与明细页完全一致，合计 = 被点的那个数（7.3、7.6 #3）
-- 取数：:snap_date 日终仍在途的票（在途快照）→ 这些票截至 :snap_date 的全部资金动作；已核销 / 已退完的票正负相抵为 0，不列出
-- :snap_date = 期初格子取桶首日前一天，期末格子取桶末日；今天的期末：在途票 = 昨日在途 ∪ 今日新增（实时段），服务端合并
WITH t AS (
    SELECT DISTINCT ticket_no, first_event_date
    FROM dws.dws_fin_merchant_unsettled_df
    WHERE travel_date = :snap_date AND merchant_tenant_id = :mid AND report_code = '{code}'
      AND {dims[0]} <=> :{dims[0]}   -- …该行其余维度（不带日期）
)
{sel}
FROM (
{seg(DET_OFF, DET_RT, det_cols(dims), f"merchant_tenant_id = :mid AND report_code = '{code}' AND travel_date BETWEEN (SELECT MIN(first_event_date) FROM t) AND :snap_date")}
) f
JOIN t ON t.ticket_no = f.ticket_no
{chr(10).join(js)}
ORDER BY f.event_time DESC, f.source_no
LIMIT :page_size OFFSET :offset;   -- 抽屉合计另跑 SUM(f.balance_effect_amt)，不随分页"""


def bal_sum_sql():
    c = ('travel_date, account_no, balance_open_amt, balance_in_amt, balance_out_amt, balance_close_amt, recharge_amt, withdraw_amt')
    return f"""-- 余额报表 · 汇总页（维度：日期、账本，4.3）
WITH base AS (
{seg(BAL_OFF, BAL_RT, c, 'merchant_tenant_id = :mid AND travel_date BETWEEN :d1 AND :d2')}
),
x AS (   -- 今天某账本没有流水时实时表不出行：期末取桶内最后一个有数的日子，等于把最近一天日终余额顺延（2026-11-30 确认）
    SELECT {BKT.format(x='travel_date')} AS bkt, account_no, travel_date,
           balance_open_amt, balance_in_amt, balance_out_amt, balance_close_amt, recharge_amt, withdraw_amt,
           ROW_NUMBER() OVER (PARTITION BY {BKT.format(x='travel_date')}, account_no ORDER BY travel_date)      AS rn_first,
           ROW_NUMBER() OVER (PARTITION BY {BKT.format(x='travel_date')}, account_no ORDER BY travel_date DESC) AS rn_last,
           ROW_NUMBER() OVER (PARTITION BY account_no ORDER BY travel_date)                                       AS rn_p_first,
           ROW_NUMBER() OVER (PARTITION BY account_no ORDER BY travel_date DESC)                                  AS rn_p_last
    FROM base
)
SELECT bkt AS stat_date, account_no,
       IF(GROUPING(bkt) = 1, SUM(IF(rn_p_first = 1, balance_open_amt, 0)), SUM(IF(rn_first = 1, balance_open_amt, 0)))  AS balance_open_amt,   -- 期初：桶内第一天的期初（时点值）
       SUM(balance_in_amt)                                                                                            AS balance_in_amt,     -- 资金流入
       SUM(balance_out_amt)                                                                                           AS balance_out_amt,    -- 资金流出
       IF(GROUPING(bkt) = 1, SUM(IF(rn_p_last = 1, balance_close_amt, 0)), SUM(IF(rn_last = 1, balance_close_amt, 0))) AS balance_close_amt,  -- 期末：桶内最后一天的期末
       SUM(recharge_amt) AS recharge_amt, SUM(withdraw_amt) AS withdraw_amt,                                                                  -- 其中充值 / 提现（下钻构成）
       GROUPING_ID(bkt, account_no) AS lvl
FROM x
GROUP BY ROLLUP(bkt, account_no)
ORDER BY bkt, account_no, lvl;
-- 勾稽：每行 期初 + 流入 − 流出 = 期末（质量规则「勾稽 3」在 ADS 已按天校验）"""


def bal_det_sql(expense=False):
    c = ('flow_time, merchant_tenant_id, account_no, flow_type, fee_item_code, fee_type_name, report_code, counterparty_tenant_id, counterparty_type, '
         'related_no, biz_order_no, flow_no, change_amt, balance_after_amt, travel_date')
    rc = "('EXPENSE')" if expense else "('BALANCE', 'EXPENSE')"
    which = ("-- :measure：费用收入 → change_amt > 0；费用支出 → change_amt < 0；净额 / 行合计 → 不加方向" if expense else
             "-- :measure：资金流入 → change_amt > 0；资金流出 → change_amt < 0；其中充值 → flow_type = 'RECHARGE' AND change_amt > 0；其中提现 → flow_type = 'WITHDRAW'")
    return f"""-- {'费用收支' if expense else '余额'}报表 · 明细页 / 点金额下钻（交易时间、费用类型、所属账本、对方商户、业务流水号、业务订单号、关联订单号、变动金额、快照余额）
-- 下钻按被点的列加方向，抽屉合计 = 被点的数（7.6 #3）
{which}
SELECT f.flow_time AS trade_time, f.fee_type_name AS fee_type, f.account_no, f.counterparty_tenant_id, f.counterparty_type,
       f.flow_no AS biz_flow_no, f.biz_order_no, f.related_no AS rel_order_no,
       f.change_amt AS amt,                 -- 变动金额（带符号）
       f.balance_after_amt AS snap_balance  -- 快照余额：这笔之后的账户余额，不由前几笔累加（5.7）
FROM (
{seg(BDET_OFF, BDET_RT, c, 'merchant_tenant_id = :mid AND travel_date BETWEEN :d1 AND :d2')}
) f
WHERE f.report_code IN {rc}
  AND {"f.flow_type <=> :fee_item_type   -- 费用项" if expense else "f.account_no <=> :account_no"}
  AND (:measure IS NULL OR (:measure = 'in' AND f.change_amt > 0) OR (:measure = 'out' AND f.change_amt < 0)
       {"" if expense else "OR (:measure = 'recharge' AND f.flow_type = 'RECHARGE' AND f.change_amt > 0) OR (:measure = 'withdraw' AND f.flow_type = 'WITHDRAW')"})
ORDER BY f.flow_time DESC, f.flow_no
LIMIT :page_size OFFSET :offset;   -- 抽屉合计另跑 SUM(f.change_amt)，不随分页"""


def bal_snap_sql():
    c = 'flow_time, merchant_tenant_id, account_no, fee_type_name, report_code, counterparty_tenant_id, counterparty_type, related_no, biz_order_no, flow_no, change_amt, balance_after_amt, travel_date'
    return f"""-- 余额报表 · 点「期初 / 期末」下钻：列同明细页；该账本截至 :snap_date 的全部余额流水（原型：期初 = 首日前累计、期末 = 截至末日累计）
-- :snap_date = 期初格子取桶首日前一天，期末格子取桶末日；第一行（最近一笔）的快照余额 = 被点的数，合计 = 期初建账 + 全部流入 − 流出
SELECT f.flow_time AS trade_time, f.fee_type_name AS fee_type, f.account_no, f.counterparty_tenant_id, f.counterparty_type,
       f.flow_no AS biz_flow_no, f.biz_order_no, f.related_no AS rel_order_no,
       f.change_amt AS amt, f.balance_after_amt AS snap_balance
FROM (
{seg(BDET_OFF, BDET_RT, c, 'merchant_tenant_id = :mid AND account_no = :account_no AND travel_date <= :snap_date')}
) f
WHERE f.report_code IN ('BALANCE', 'EXPENSE')
ORDER BY f.flow_time DESC, f.flow_no
LIMIT :page_size OFFSET :offset;"""


def exp_sum_sql():
    c = 'travel_date, fee_item_type, fee_item_name, expense_income_amt, expense_out_amt'
    b = BKT.format(x='travel_date')
    return f"""-- 费用收支报表 · 汇总页（二期；维度：日期、费用项，4.3 费用项为固定维度）
WITH base AS (
{seg(EXP_OFF, EXP_RT, c, 'merchant_tenant_id = :mid AND travel_date BETWEEN :d1 AND :d2')}
),
x AS (SELECT {b} AS bkt, fee_item_type, fee_item_name, expense_income_amt, expense_out_amt FROM base)
SELECT bkt AS stat_date, fee_item_type,
       IF(GROUPING(fee_item_type) = 1, NULL, MAX(fee_item_name)) AS fee_item_name,   -- 费用项名称（小计行为空）
       SUM(expense_income_amt) AS expense_income_amt,                        -- 费用收入
       SUM(expense_out_amt)    AS expense_out_amt,                           -- 费用支出（应用套餐、平台服务费、手续费）
       SUM(expense_income_amt) - SUM(expense_out_amt) AS expense_net_amt,    -- 费用收支净额 = 收 − 支（派生，查询时算）
       GROUPING_ID(bkt, fee_item_type) AS lvl
FROM x
GROUP BY ROLLUP(bkt, fee_item_type)
ORDER BY stat_date, fee_item_type, lvl;"""


def mer_sql(kind, dims):
    """汇总分析（二期，派生）：不落表，查询时由基础表现取现算（原则 5）。维度按 4.3：未结转 = 日期 / 产品 / 票种 / 付款方 / 收款方；毛利 = 订单维度收付两侧全开"""
    dl = ', '.join(dims)
    b = BKT.format(x='travel_date')
    sel, js = names(dims, 'y' if kind == 'profit' else 'r')
    allg = 2 ** len(dims) - 1
    if kind == 'diff':
        return f"""-- 未结转差额（二期）= 期末预收 − 期末预付（时点值，不跨天相加）；正数：客户的钱先到、服务未履约；负数：先付了采购款、存在垫资（3.7，页面需明示）
WITH base AS (
{seg(ORD_OFF, ORD_RT, 'travel_date, report_code, ' + dl + ', close_amt', "merchant_tenant_id = :mid AND report_code IN ('ADV_RECEIPT', 'ADV_PAYMENT') AND travel_date BETWEEN :d1 AND :d2")}
),
x AS (   -- 只取每个时间桶末日（周期末日，或次日开始新桶）的日终余额
    SELECT {b} AS bkt, report_code, {dl}, close_amt
    FROM base WHERE travel_date = :d2 OR {BKT.format(x=NXT)} = {NXT}
),
r AS (
    SELECT bkt, {dl},
           IF(GROUPING(bkt) = 1, SUM(IF(bkt = {LAST} AND report_code = 'ADV_RECEIPT', close_amt, 0)), SUM(IF(report_code = 'ADV_RECEIPT', close_amt, 0))) AS adv_receipt_close_amt,   -- 期末预收
           IF(GROUPING(bkt) = 1, SUM(IF(bkt = {LAST} AND report_code = 'ADV_PAYMENT', close_amt, 0)), SUM(IF(report_code = 'ADV_PAYMENT', close_amt, 0))) AS adv_payment_close_amt,   -- 期末预付
           GROUPING_ID(bkt, {dl}) AS lvl
    FROM x
    GROUP BY ROLLUP(bkt, {dl})
)
SELECT r.lvl, r.bkt AS stat_date,
       {(','+chr(10)+'       ').join(sel)},
       r.adv_receipt_close_amt, r.adv_payment_close_amt,
       r.adv_receipt_close_amt - r.adv_payment_close_amt AS unsettled_diff_amt   -- 未结转差额（勾稽 4）
FROM r
{chr(10).join(js)}
ORDER BY r.bkt, {', '.join('r.' + d for d in dims)}, r.lvl;"""
    return f"""-- 毛利与净利（二期）：派生，查询时由确认收入 / 确认成本相减，不落表（原则 5）；订单毛利只看订单，净利含订单之外的费用收支（3.8）
-- 费用收支净额取自费用收支报表（3.8）；费用收支没有订单维度（4.3 费用列只有日期）：净利 / 净利率只在「各订单维度都汇总」的行（每个时间桶的小计、合计）有值，其余行显示「—」
WITH base AS (
{seg(ORD_OFF, ORD_RT, 'travel_date, report_code, ' + dl + ', confirm_amt', "merchant_tenant_id = :mid AND report_code IN ('REVENUE', 'COST') AND travel_date BETWEEN :d1 AND :d2")}
),
fee AS (
{seg(EXP_OFF, EXP_RT, 'travel_date, expense_income_amt, expense_out_amt', 'merchant_tenant_id = :mid AND travel_date BETWEEN :d1 AND :d2')}
),
fb AS (SELECT {b} AS bkt, SUM(expense_income_amt) - SUM(expense_out_amt) AS expense_net_amt FROM fee GROUP BY 1),
x AS (SELECT {b} AS bkt, report_code, {dl}, confirm_amt FROM base),
r AS (   -- 用户只选了部分维度时，ROLLUP 里只放选中的那几个（按选择顺序）
    SELECT bkt, {dl},
           SUM(IF(report_code = 'REVENUE', confirm_amt, 0)) AS revenue_confirm_amt,   -- 确认收入
           SUM(IF(report_code = 'COST', confirm_amt, 0))    AS cost_confirm_amt,      -- 确认成本
           GROUPING(bkt) AS g_bkt, GROUPING_ID({dl}) = {allg} AS g_all,
           GROUPING_ID(bkt, {dl}) AS lvl
    FROM x
    GROUP BY ROLLUP(bkt, {dl})
),
y AS (
    SELECT r.*, IF(r.g_all, COALESCE(IF(r.g_bkt = 1, (SELECT SUM(expense_net_amt) FROM fb), fb.expense_net_amt), 0), NULL) AS expense_net_amt   -- 费用收支净额（收 − 支）；当期没有费用流水 = 0
    FROM r LEFT JOIN fb ON fb.bkt = r.bkt
)
SELECT y.lvl, y.bkt AS stat_date,
       {(','+chr(10)+'       ').join(sel)},
       y.revenue_confirm_amt, y.cost_confirm_amt,
       y.revenue_confirm_amt - y.cost_confirm_amt                                         AS gross_profit_amt,   -- 订单毛利（勾稽 5）
       (y.revenue_confirm_amt - y.cost_confirm_amt) / NULLIF(y.revenue_confirm_amt, 0)    AS gross_margin_rate,  -- 毛利率
       y.expense_net_amt,
       y.revenue_confirm_amt - y.cost_confirm_amt + y.expense_net_amt                     AS net_profit_amt,     -- 净利 = 订单毛利 + 费用收支净额（收 − 支）
       (y.revenue_confirm_amt - y.cost_confirm_amt + y.expense_net_amt) / NULLIF(y.revenue_confirm_amt, 0) AS net_margin_rate
FROM y
{chr(10).join(js)}
ORDER BY y.bkt, {', '.join('y.' + d for d in dims)}, y.lvl;"""


def unc_sql():
    return """-- 待归类资金流水异常清单（5.5）：只有 T+1，补规则后重跑当日即回归正常报表
SELECT flow_time AS trade_time, flow_no, account_no, flow_type, fee_item_code, frozen_event_type, change_amt, related_no
FROM ads.ads_fin_unclassified_flow_di
WHERE merchant_tenant_id = :mid AND travel_date BETWEEN :d1 AND :d2
ORDER BY flow_time DESC
LIMIT :page_size OFFSET :offset;"""


DIFF_DIMS = ['spu_id', 'sku_id', 'payer_tenant_id', 'payee_tenant_id']   # 4.3「未结转」列：日期、产品、票种、付款方、收款方
PROFIT_DIMS = [d[0] for d in DIM_UI]                                  # 4.3「毛利」列：订单维度收付两侧全开
R_IN = SIDE_DIMS['收侧']
R_OUT = SIDE_DIMS['付侧']
# 列：(界面列名, 类型 open/close/sum, 表达式, 说明)
REPORTS = [
    ('订单报表', [
        dict(k='receipt', name='预收报表', phase='一期', code='ADV_RECEIPT', side='收侧', dims=R_IN, ads=('ads_fin_order_report_dim_di', 'ads_fin_order_report_dim_rt'),
             det=('dwd_fin_merchant_order_fund_di', 'dwd_fin_merchant_order_fund_rt'), drill="本期收 = 'RECEIVE'，本期退 = 'REFUND'，转实收 = 'TO_REVENUE'",
             cols=[('adv_receipt_open_amt', 'open', '', '期初预收（时点值）'), ('adv_receipt_receive_amt', 'sum', 'in_amt', '本期收'),
                   ('adv_receipt_refund_amt', 'sum', '-out_amt', '本期退（界面带负号）'), ('adv_receipt_to_revenue_amt', 'sum', '-trans_amt', '转实收（界面带负号，原型 −240.00 标红）'),
                   ('adv_receipt_close_amt', 'close', '', '期末预收（时点值）= 期初 + 收 − 退 − 转实收'), ('net_ticket_qty', 'sum', 'net_ticket_qty', '净票数')],
             ui=['期初预收', '本期收', '本期退', '转实收', '期末预收']),
        dict(k='payment', name='预付报表', phase='一期', code='ADV_PAYMENT', side='付侧', dims=R_OUT, ads=('ads_fin_order_report_dim_di', 'ads_fin_order_report_dim_rt'),
             det=('dwd_fin_merchant_order_fund_di', 'dwd_fin_merchant_order_fund_rt'), drill="本期付 = 'PAY'，本期退回 = 'RETURN'，转实付 = 'TO_COST'",
             cols=[('adv_payment_open_amt', 'open', '', '期初预付（时点值）'), ('adv_payment_pay_amt', 'sum', 'in_amt', '本期付'),
                   ('adv_payment_return_amt', 'sum', '-out_amt', '本期退回（界面带负号）'), ('adv_payment_to_cost_amt', 'sum', '-trans_amt', '转实付（界面带负号）'),
                   ('adv_payment_close_amt', 'close', '', '期末预付（时点值）'), ('net_ticket_qty', 'sum', 'net_ticket_qty', '净票数')],
             ui=['期初预付', '本期付', '本期退回', '转实付', '期末预付']),
        dict(k='revenue', name='确认收入报表', phase='一期', code='REVENUE', side='收侧', dims=R_IN, ads=('ads_fin_order_report_dim_di', 'ads_fin_order_report_dim_rt'),
             det=('dwd_fin_merchant_order_fund_di', 'dwd_fin_merchant_order_fund_rt'), drill="履约收入 = 'CONFIRM'",
             cols=[('revenue_confirm_amt', 'sum', 'confirm_amt', '履约收入（总额法，按实收单价 × 核销数量）'), ('revenue_ticket_qty', 'sum', 'confirm_ticket_qty', '核销票数')],
             ui=['履约收入']),
        dict(k='cost', name='确认成本报表', phase='一期', code='COST', side='付侧', dims=R_OUT, ads=('ads_fin_order_report_dim_di', 'ads_fin_order_report_dim_rt'),
             det=('dwd_fin_merchant_order_fund_di', 'dwd_fin_merchant_order_fund_rt'), drill="成本结算 = 'CONFIRM'",
             cols=[('cost_confirm_amt', 'sum', 'confirm_amt', '成本结算（按买入单价）'), ('cost_ticket_qty', 'sum', 'confirm_ticket_qty', '核销票数')],
             ui=['成本结算']),
    ]),
    ('资金报表', [
        dict(k='balance', name='余额报表', phase='一期', dims=['account_no'], ads=('ads_fin_balance_report_di', 'ads_fin_balance_report_rt'),
             det=('dwd_fin_fund_flow_di', 'dwd_fin_fund_flow_rt'), ui=['期初余额', '资金流入', '资金流出', '期末余额']),
        dict(k='expense', name='费用收支报表', phase='二期', dims=['fee_item_type'], ads=('ads_fin_expense_report_di', 'ads_fin_expense_report_rt'),
             det=('dwd_fin_fund_flow_di', 'dwd_fin_fund_flow_rt'), ui=['费用收入', '费用支出', '费用收支净额']),
    ]),
    ('汇总分析', [
        dict(k='diff', name='未结转差额', phase='二期', dims=DIFF_DIMS, ads=('ads_fin_order_report_dim_di', 'ads_fin_order_report_dim_rt'), det=None,
             ui=['期末预收', '期末预付', '未结转差额']),
        dict(k='profit', name='毛利与净利', phase='二期', dims=PROFIT_DIMS, ads=('ads_fin_order_report_dim_di', 'ads_fin_order_report_dim_rt', 'ads_fin_expense_report_di', 'ads_fin_expense_report_rt'), det=None,
             ui=['确认收入', '确认成本', '订单毛利', '毛利率', '费用收支净额', '净利', '净利率']),
    ]),
    ('异常', [
        dict(k='unclassified', name='待归类流水', phase='一期', dims=[], ads=('ads_fin_unclassified_flow_di', None), det=None,
             ui=['交易时间', '流水号', '账本', '流水类型', '费用项', '变动金额']),
    ]),
]

# 交互 → 取数（订单报表通用；余额等在各自说明里补差异）
INTERACT = [
    ('统计周期', '日期区间（原型 2026-11-20 ~ 2026-11-24）',
     '分段拼接：≤ 定版水位 :fixed 查离线 T+1 表，之后查实时表（字段一致）；期初要多取周期首日前一天。今天的数据随实时刷新（1 分钟）',
     'travel_date BETWEEN :d1 - 1 AND :d2；离线段 travel_date <= :fixed，实时段 travel_date > :fixed'),
    ('时间粒度', '按日 / 按月',
     '把每天落到时间桶（与周期取交集）：期间值桶内相加；期初 = 桶首日前一天日终，期末 = 桶末日日终——时点值不跨天相加（5.7）',
     "bkt = GREATEST(DATE_TRUNC(:grain, 日期), :d1)"),
    ('统计维度', '芯片增删、拖动排序、「+ 添加维度」',
     '所选维度与顺序 = SELECT 列与 ROLLUP 顺序；预收 / 确认收入只开放收侧维度（付款方、卖出单价、收款支付方式），预付 / 确认成本只开放付侧（收款方、买入单价、付款支付方式）（4.3、4.4）。列名按白名单拼，不接受前端传任意列名',
     'GROUP BY ROLLUP(bkt, 维度1, 维度2, …)'),
    ('不选「日期」', '去掉日期芯片',
     '整个统计周期一行：期初 = 周期首日前一天、期末 = 周期末日（与合计行同一取法）', 'bkt 不进 SELECT / ROLLUP'),
    ('小计 / 合计', '每层维度出小计（4.5）',
     'ROLLUP 每层一行，GROUPING_ID 标层级（0 = 明细行）；去掉日期的小计 / 合计行，期初取首桶、期末取末桶', 'GROUPING(bkt) = 1 时取 bkt = :d1 / 末桶'),
    ('维度无值', '界面显示「—」',
     '保持为空，不归入「其他」（4.5）；名称按维表当前版本翻译；下钻用 <=> 匹配空值', "COALESCE(名称, '—')"),
    ('点列头排序', '金额 / 维度列可排序', '服务端在同一层级内排序，小计行跟在组后；分页在排序后做（原型 20 条 / 页）', 'ORDER BY 列, lvl'),
    ('汇总 / 明细', '页签切换', '汇总查 ADS 多维汇总；明细查 DWD 资金明细（同一套归属规则，明细加总 = 汇总，7.3）', '见下方两段 SQL'),
    ('点金额下钻', '点任一金额格子打开明细',
     '带上该行全部维度值（小计行只带上层）+ 该列对应的报表列 measure_code + 该时间桶起止日；点期初 / 期末格子 → 在途清单（某天日终还挂着的票）',
     'measure_code IN (:measures) AND 维度 <=> 值'),
    ('今天实时 · 历史 T+1', '右上角标注；底部「数据截至 HH:MM，当日仍在变动」（6.2）',
     '截至时间 = 实时表 MAX(update_time)；离线未跑完的凌晨，昨日也由实时兜底，页面照常显示', 'SELECT MAX(update_time) FROM ads.ads_fin_order_report_dim_rt'),
    ('导出', '右上角「导出」', '与当前查询同一条 SQL、不分页；异步生成文件，单次上限按产品约定', '去掉 LIMIT'),
]

PROD = [
    ('离线 T+1', '每天凌晨日调度（Spark）：ODS 增量 → DWD 资金事实（按归属规则拆成 收 / 退 / 付 / 退回 / 结算）→ DWS 日汇总 + 在途快照 → ADS 多维汇总 / 余额 / 商户总览 → 同步 StarRocks；'
                 '每层跑完质检，勾稽不平阻断下游。ADS 与两张明细 DWD 同步 StarRocks 后，报表服务的定版水位推进到该日'),
    ('实时 T+0', 'Flink 读业务库 binlog 写 StarRocks 明细（支付 / 退款 / 冻结 / 票 / 子单 / 余额流水，只留昨日 + 今日）→ StarRocks 物化视图每分钟刷新资金事实与 ADS；'
                 '实时算昨日 + 今日，日终余额从前天离线定版起算——凌晨离线未跑完时昨日由实时兜底，跑完后报表服务自动切到离线'),
]


# 界面上的派生列：查询时现场计算，不落表
DERIVED = {'订单毛利': ('确认收入 − 确认成本', ['确认收入', '确认成本']), '毛利率': ('订单毛利 ÷ 确认收入', ['确认收入', '确认成本']),
           '费用收支净额': ('费用收入 − 费用支出', ['费用收入', '费用支出']), '净利': ('订单毛利 + 费用收支净额（收 − 支）', ['确认收入', '确认成本', '费用收入', '费用支出']),
           '净利率': ('净利 ÷ 确认收入', ['确认收入', '确认成本', '费用收入', '费用支出']), '未结转差额': ('期末预收 − 期末预付', ['期末预收', '期末预付'])}
# 汇总分析的原子列：从订单多维汇总按 report_code 取（维度才能按 4.3 拆）
ORDM = {'确认收入': ('REVENUE', 'confirm_amt', '收侧'), '确认成本': ('COST', 'confirm_amt', '付侧'),
        '期末预收': ('ADV_RECEIPT', 'close_amt', '收侧'), '期末预付': ('ADV_PAYMENT', 'close_amt', '付侧')}


SIDE_PFX = {'收侧': ('adv_receipt_', 'revenue_', 'sale_', 'refund_'), '付侧': ('adv_payment_', 'cost_', 'buy_', 'return_')}
_side = lambda f: next((k for k, v in SIDE_PFX.items() if f.startswith(v)), '')


# 产品读得懂的一句话（维度与注释偏技术的列）
PLAIN = {('expense', '费用项'): '这笔费用是什么：应用套餐购买、平台服务费 / 手续费等，显示费用项名称', '产品': '订单买的是哪个产品（景区 / 项目），显示产品名称', '票种': '订单买的是哪种票（成人票、儿童票等），显示票种名称',
         '下单渠道': '游客从哪里下的单：小程序 / 窗口 / H5 / OTA / 后台代下', '售票员': '是哪位员工在窗口或后台下的单；游客自己下单时为空',
         '售票站点': '在哪个站点售出；业务库暂未记录，目前为空', '付款方（分销商）': '把钱付给我们的下级分销商；散客显示「散客」',
         '卖出单价': '这张票我们实际卖了多少钱（单张）', '收款支付方式': '下级用什么方式付给我们：余额 / 微信 / 支付宝 / 授信 / 线下',
         '收款方（供应商）': '我们把钱付给的上级供应商', '买入单价': '这张票我们实际买入花了多少钱（单张）',
         '付款支付方式': '我们用什么方式付给上级：余额 / 微信 / 支付宝 / 授信 / 线下', '账本': '商户的资金账户（一个商户可以有多个账本）',
         '其中充值': '资金流入里，商户充值进来的金额', '其中提现': '资金流出里，商户提现出去的金额',
         '交易时间': '这笔资金流水发生的时间', '流水号': '资金流水的唯一编号，可拿去对账', '流水类型': '流水的业务类型（如支付、退款、结算）',
         '费用项': '流水对应的费用项；出现在这里说明没命中任何报表的归属规则', '变动金额': '这笔流水让余额变了多少（元，正为进、负为出）',
         '确认收入': '游客已核销（履约）的订单，对应的卖出金额', '确认成本': '已核销（履约）的订单，对应的买入金额',
         '期末预收': '周期最后一天结束时，已收游客 / 下级的钱里还没核销、没退的部分', '期末预付': '周期最后一天结束时，已付给上级的钱里还没核销、没退回的部分',
         '订单毛利': '确认收入减去确认成本，即卖票赚了多少（只看订单）', '毛利率': '订单毛利占确认收入的比例',
         '费用收支净额': '订单之外的费用收入减去费用支出（如平台服务费、手续费）', '净利': '订单毛利再加上订单之外的费用收支净额，即最终赚了多少；费用没有订单维度，只在各维度汇总的行有值',
         '净利率': '净利占确认收入的比例', '未结转差额': '已收还没核销的钱（期末预收），比已付还没核销的钱（期末预付）多出多少'}


def field_paths(data2, rep):
    """原型里每个可点的字段（汇总列 / 维度）→ 逐跳取数路径 ADS → DWS → DWD → ODS / 业务库（按字段级血缘）"""
    import re
    fc = {c: i for i, c in enumerate(data2['字段清单']['cols'])}
    short = lambda s: str(s).split('.', 1)[-1]
    F, lay = {}, {}
    for r in data2['字段清单']['rows']:
        t = short(r[fc['表名（库.表）']])
        lay[t] = str(r[fc['分层']]).split()[0].split('（')[0]
        F[(t, r[fc['字段名']])] = r
    for r in data2['表清单']['rows']:   # 业务库表不在字段清单里也要有分层
        ti = data2['表清单']['cols']
        lay.setdefault(short(r[ti.index('表名（库.表）')]), str(r[ti.index('分层')]))
    base = lambda t: next((l for l in ('SRC', 'ODS', 'DIM', 'DWD', 'DWS', 'ADS') if l in lay.get(t, '')), 'SRC' if 'pft-' in t else '')

    def ups(t, f, side=''):
        r = F.get((t, f))
        if not r:
            return []
        out = []
        for x in re.split(r'[、,，;；\s]+', str(r[fc['上游字段']] or '')):
            m = re.match(r'^(?:[\w-]+\.)?([\w.:-]+)\.(\w+)$', x.strip())
            if m and m.group(2) not in ('etl_time', 'travel_date'):
                out.append((m.group(1), m.group(2)))
        proc = str(r[fc['加工 / 来源']] or '')
        if not out and base(t) == 'ODS':
            out = [(m[0], m[1]) for m in re.findall(r'(pft-[\w-]+\.t_\w+)\.(\w+)', proc)]
        if base(t) != 'ODS':        # 同表引用（如 balance_effect_amt = event_amt × 符号）
            out = [(t, w) for w in dict.fromkeys(re.findall(r'(?<![\w.])([a-z]\w*)(?![\w.])', proc)) if w != f and (t, w) in F] + out
        if side and t == 'ads_fin_order_report_dim_di':   # 通用列按收 / 付侧展开
            keep = [u for u in out if u[1].startswith(SIDE_PFX[side])]
            out = keep or out
        return out

    def trace(start, notes=None, side=''):
        hops, seen = [], set()
        cur = list(dict.fromkeys((x[0], x[1], (x[2] if len(x) > 2 else '') or side or _side(x[1])) for x in start))   # 每个字段带着自己的收 / 付侧往上追
        while cur and len(hops) < 9:
            by = {}
            for t, f, _ in cur:
                seen.add((t, f))
                by.setdefault(t, [])
                if f not in by[t]:
                    by[t].append(f)
            hop = []
            for t, fs in by.items():
                r = F.get((t, fs[0]))
                proc = str(r[fc['加工 / 来源']] or '') if r and base(t) != 'SRC' else ''
                hop.append(dict(l=base(t), t=t, f=fs[:6], more=max(0, len(fs) - 6),
                                p=(notes or {}).get(t) or (proc[:160] + ('…' if len(proc) > 160 else ''))))
            hops.append(hop)
            cur = list(dict.fromkeys((a, b, sd or _side(b)) for t, f, sd in cur if base(t) not in ('ODS', 'SRC')   # 每支各自追到 ODS 为止
                                     for a, b in ups(t, f, sd) if (a, b) not in seen))
        return hops

    def cmt_hit(t, label):
        for (tt, f), r in F.items():
            if tt == t:
                head = re.split(r'[（(：:，,]', str(r[fc['字段注释']] or ''))[0].strip()
                if head == label:
                    return f
        for (tt, f), r in F.items():          # 「流水号」↔「资金流水号」
            if tt == t and re.split(r'[（(：:，,]', str(r[fc['字段注释']] or ''))[0].strip().endswith(label):
                return f
    ads = rep['ads'][0]
    fl = {}

    def atom(x):          # 派生列的组成项 → 起点（表, 列, 侧）+ 该项的取数说明
        if x in ORDM and rep['k'] in ('diff', 'profit'):
            code, col, sd = ORDM[x]
            return (ORD_OFF.split('.')[-1], col, sd), f"report_code = '{code}'"
        for t in rep['ads'][::2]:
            c = cmt_hit(t, x)
            if c:
                return (t, c), ''
        return None, ''
    cols = {c[3].split('（')[0]: c for c in rep.get('cols', [])}
    drill = dict(re.findall(r"(\S+?) = '(\w+)'", rep.get('drill', '')))
    for lab in rep['ui']:
        if lab in cols:                                          # 订单报表：ADS 通用列按 report_code 展开到 DWS 原子列
            n, kind, ads_col, _ = cols[lab]
            w = f"report_code = '{rep['code']}'"
            if kind in ('open', 'close'):
                note = ('期初 = 桶首日前一天日终 ' if kind == 'open' else '期末 = 桶末日日终 ') + 'close_amt（时点值，不跨天相加）'
                hops = [[dict(l='ADS', t=ads, f=['close_amt'], more=0, p=w + '；' + note)]] + trace([('dws_fin_merchant_unsettled_df', 'unsettled_amt')])
            else:
                hops = [[dict(l='ADS', t=ads, f=[ads_col.lstrip('-')], more=0, p=w + ('；界面取负号' if ads_col.startswith('-') else ''))]] + trace([('dws_fin_merchant_order_fund_di', n)])
            fl[lab] = dict(k='m', hops=hops, drill=(f"点金额下钻 → 明细 {rep['det'][0]}，measure_code = '{drill[lab]}'" if lab in drill else
                                                     '点期初 / 期末 → 在途清单（某天日终还挂着的票）' if kind in ('open', 'close') else ''))
        elif lab in ORDM and rep['k'] in ('diff', 'profit'):
            code, col, sd = ORDM[lab]
            st, w = atom(lab)
            up0 = [('dws_fin_merchant_unsettled_df', 'unsettled_amt')] if col == 'close_amt' else [st]
            hh = trace(up0, side=sd)
            fl[lab] = dict(k='m', hops=[[dict(l='ADS', t=ads, f=[col], more=0, p=w + ('；取桶末日日终（时点值）' if col == 'close_amt' else ''))]] + (hh if col == 'close_amt' else hh[1:]), drill='')
        elif lab in DERIVED:
            calc, parts = DERIVED[lab]
            at = [atom(x) for x in parts]
            st = [a for a, _ in at if a]
            by, cd = {}, {}
            for a, w in at:
                if a:
                    by.setdefault(a[0], []).append(a[1])
                    if w:
                        cd.setdefault(a[0], []).append(w.split("'")[1])
            fl[lab] = dict(k='c', calc=calc, hops=[[dict(l='ADS', t=t, f=list(dict.fromkeys(fs)), more=0, codes=cd.get(t, []), p='报表服务查询时现场计算：' + calc + '（不落表）') for t, fs in by.items()]]
                           + trace(st)[1:], drill='')
        else:
            f = cmt_hit(ads, lab) or cmt_hit(ads, lab.replace('其中', ''))
            fl[lab] = dict(k='m', hops=trace([(ads, f)]) if f else [], drill='')
    for c in rep.get('dims', []):                                # 维度：ADS 维度列 → 上游；带维表翻译
        d = DUI.get(c)
        lab = d[1] if d else DIMLAB[c]
        hops = trace([(ads, c)])
        if d and d[3]:
            hops.append([dict(l='DIM', t=d[3][0].split('.')[-1], f=[d[3][2]], more=0, p=f'名称翻译：按 {d[3][1]} 关联维表当前版本取 {d[3][2]}，无值显示「—」')])
        fl[lab] = dict(k='d', hops=hops, drill='')
    fl['日期'] = dict(k='d', hops=[[dict(l='ADS', t=ads, f=['travel_date'], more=0, p='时间桶 bkt = GREATEST(DATE_TRUNC(:grain, 日期), :d1)；≤ :fixed 查离线，之后查实时')]], drill='')
    # —— 给三类读者的简版：产品看含义、开发看查询、数据看来源 ——
    tc = data2['表清单']['cols']
    tcn = {short(r[tc.index('表名（库.表）')]): str(r[tc.index('表中文名')] or '') for r in data2['表清单']['rows']}

    def plain(t, f):
        r = F.get((t, f))
        c = str(r[fc['字段注释']] or '') if r else ''
        m = re.match(r'^[^：:，,]{1,24}[：:](.+)$', c)
        c = m.group(1) if m else c
        return re.sub(r'[，,]\s*单位[：:].*$', '', c).strip()
    side_cn = '预收' if rep.get('side') == '收侧' else '预付'
    for lab, v in fl.items():
        hops = v['hops']
        tr = hops[-1][0] if v['k'] == 'd' and len(hops) > 1 and hops[-1][0]['l'] == 'DIM' and '名称翻译' in hops[-1][0]['p'] else None
        body = hops[:-1] if tr else hops
        # 产品：一句话含义
        if lab == '日期':
            desc = '按所选统计周期和时间粒度（按日 / 按月）分组'
        elif (rep['k'], lab) in PLAIN or lab in PLAIN:
            desc = PLAIN.get((rep['k'], lab)) or PLAIN[lab]
        elif v['k'] == 'c':
            desc = f"{lab} = {v['calc']}，查询时现场算"
        elif lab in cols and cols[lab][1] in ('open', 'close'):
            what = '已卖出、还没核销也没退款的金额' if side_cn == '预收' else '已采购付款、还没核销也没退回的金额'
            desc = ('统计周期开始前一天结束时' if cols[lab][1] == 'open' else '统计周期最后一天结束时') + '，' + what + '（时点值，不能跨天相加）'
        elif lab in cols:
            desc = plain('dws_fin_merchant_order_fund_di', cols[lab][0]) or plain(body[0][0]['t'], body[0][0]['f'][0])
            if cols[lab][2].startswith('-'):
                desc += '；报表上显示为负数'
        else:
            dwd = next((x for hp in body for x in hp if x['l'] == 'DWD'), None)
            desc = plain(dwd['t'], dwd['f'][0]) if (v['k'] == 'd' and dwd) else (plain(body[0][0]['t'], body[0][0]['f'][0]) if body else '')
        # 开发：查哪张表、哪个字段、什么条件
        h0 = body[0][0] if body else None
        if h0:
            cond = re.search(r"report_code = '\w+'", h0['p'] or '') if (lab in cols or lab in ORDM) else None
            q = f"SELECT {', '.join(h0['f'])} FROM {h0['t']}" + (f" WHERE {cond.group(0)}" if cond else '')
            if v['k'] == 'c' and (len(body[0]) > 1 or h0.get('codes')):
                q = '\n'.join(f"SELECT report_code, SUM({x['f'][0]}) FROM {x['t']} WHERE report_code IN ({', '.join(repr(c) for c in x['codes'])}) GROUP BY report_code"
                               if x.get('codes') else f"SELECT {', '.join(x['f'])} FROM {x['t']}" for x in body[0])
            if v['k'] == 'c':
                q += f"  -- {lab} = {v['calc']}"
            elif '取负号' in (h0['p'] or ''):
                q += '  -- 界面取负号'
        else:
            q = ''
        # 数据：从源头到报表的一条链（每层一个节点，中文名）
        chain, seen_t = [], set()
        for hp in reversed(body):
            ts = [x['t'] for x in hp if x['t'] not in seen_t]
            if not ts:
                continue
            seen_t.update(ts)
            lt = {x['t']: x['l'] for x in hp}
            for l in ('SRC', 'ODS', 'DIM', 'DWD', 'DWS', 'ADS'):     # 同一跳混了几层的，按层拆开、上游在前
                g = [t for t in ts if lt[t] == l]
                if g:
                    chain.append(dict(l=l, t=g, n=[tcn.get(t) or t for t in g]))
        if tr:
            q += f"\n-- 名称：LEFT JOIN {tr['t']} 取 {tr['f'][0]}，无值显示「—」"
        dm = re.search(r"measure_code = '(\w+)'", v.get('drill') or '')
        dq = (f"{rep['det'][0]} WHERE measure_code = '{dm.group(1)}'" if dm else
              '在途清单：见「查询 SQL → 期初 / 期末下钻」' if lab in cols and cols[lab][1] in ('open', 'close') else '')
        dp = ('在报表上点这个金额，能看到组成它的每一笔明细' if dm else
              '在报表上点这个金额，能看到当时还没核销的每一张票' if dq else '')
        mg = []
        for c in chain:                       # 相邻同层合并成一个节点
            if mg and mg[-1]['l'] == c['l'] and c['l'] in ('ODS', 'SRC'):
                mg[-1]['t'] += c['t']; mg[-1]['n'] += c['n']
            else:
                mg.append(c)
        chain = mg
        if v['k'] == 'c':
            dp = f"计算：{lab} = {v['calc']}（报表服务查询时现场算，不落表）"
        v.update(desc=desc, q=q, chain=chain, dq=dq, dp=dp)
    return fl


def build(data2, etl):
    """页面数据：报表 → 交互 → 生产链路（按血缘取上游闭包）→ SQL"""
    ti = {c: i for i, c in enumerate(data2['表清单']['cols'])}
    short = lambda s: str(s).split('.', 1)[-1]
    up = {short(r[ti['表名（库.表）']]): [x.strip() for x in str(r[ti['上游表']] or '').replace(',', '、').replace('，', '、').split('、') if x.strip()]
          for r in data2['表清单']['rows']}
    import re
    for r in data2['表清单']['rows']:   # ODS 的上游是业务库表（写在「来源」里）
        if 'ODS' in str(r[ti['分层']]):
            up[short(r[ti['表名（库.表）']])] += re.findall(r'pft-[\w-]+\.t_\w+', str(r[ti['来源']] or ''))

    def closure(roots):
        seen, st = set(), [r for r in roots if r]
        while st:
            t = st.pop()
            if t in seen:
                continue
            seen.add(t)            # 业务库表（SRC）也收进来，只是不再往上追
            st += up.get(t, [])
        return seen
    out, allt = [], set()
    for grp, reps in REPORTS:
        items = []
        for rep in reps:
            k = rep['k']
            if 'code' in rep:
                sqls = [('汇总页', order_sum_sql(rep)), ('明细页 / 金额下钻', order_det_sql(rep))]
                if any(c[1] == 'open' for c in rep['cols']):
                    sqls.append(('期初 / 期末下钻（列同明细页）', snap_det_sql(rep)))
            elif k == 'balance':
                sqls = [('汇总页', bal_sum_sql()), ('明细页 / 金额下钻', bal_det_sql()), ('期初 / 期末下钻（列同明细页）', bal_snap_sql())]
            elif k == 'expense':
                sqls = [('汇总页', exp_sum_sql()), ('明细页 / 金额下钻', bal_det_sql(True))]
            elif k in ('diff', 'profit'):
                sqls = [('汇总页', mer_sql(k, rep['dims']))]
            else:
                sqls = [('清单', unc_sql())]
            roots_off = list(rep['ads'][::2]) + ([rep['det'][0]] if rep.get('det') else [])
            roots_rt = list(rep['ads'][1::2]) + ([rep['det'][1]] if rep.get('det') else [])
            off, rt = closure(roots_off), closure([r for r in roots_rt if r])
            allt |= off | rt
            items.append(dict(k=k, name=rep['name'], phase=rep['phase'], code=rep.get('code', ''), side=rep.get('side', ''),
                              dims=[DUI[d][1] if d in DUI else DIMLAB[d] for d in rep['dims']], ui=rep['ui'],
                              ads=[x for x in rep['ads'] if x], det=[x for x in (rep.get('det') or ()) if x],
                              off=sorted(off), rt=sorted(rt - off), sql=sqls, fl=field_paths(data2, rep)))
        out.append(dict(g=grp, items=items))
    return dict(doc=DOC, params=PARAMS, interact=INTERACT, prod=PROD, reports=out,
                dims=[dict(c=d[0], n=d[1], side=d[2]) for d in DIM_UI], tables=sorted(allt))
