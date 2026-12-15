"""3.0 财务报表补齐（依据《3.0 通用财务报表 · 需求说明》v1.0、《口径说明》2026-11-24 版与业务原型）。

客户交付字典（data/*.xlsx）不改动；本模块在生成时把下列内容追加进字典，页面与改造版 Excel 一并展示。

对照需求的取舍（第几章见需求说明）：
- 一期 5 张基础表：预收、预付、确认收入、确认成本、余额；二期：费用收支、未结转差额、毛利与净利（派生，查询时计算）
- 授信是支付方式的一种，授信订单同样在下单时计入预收 / 预付，不单列应收、应付（3.1、5.9）
- 售后补偿本期不纳入（第十章 4）
- 维度来自订单；任意维度组合、可排序、出小计（第四章）→ 汇总层与应用层按「全部订单维度」落粒度，查询时按所选维度再聚合
- 期初 / 期末是时点值、可按任意维度拆分（5.7）→ 应用层每个维度组合每天落日终余额，期初取区间首日前一天、期末取末日
- 明细：交易时间、各维度、费用类型（付款 / 退款 / 结算）、业务流水号、业务订单号、关联订单号、票数、金额（原型明细列）；
  余额明细：交易时间、费用类型、所属账本、对方商户、业务流水号、业务订单号、关联订单号、变动金额、快照余额
- 时效（2026-12 调整）：同一逻辑的离线 / 实时表结构完全一致（字段、类型、顺序）；应用层实时只处理今日，
  T+1 离线加工完成后把该日分区同步到实时服务表、整体覆盖。报表服务只查一张服务表（*_rt），不再按水位分段拼接
- 未定义费用项进「待归类异常清单」（5.5）
"""
import re

DOM = 'fin'
NOW = "DATE_FORMAT(CURRENT_TIMESTAMP(), 'yyyy-MM-dd HH:mm:ss')"
SRC_DOC = '《3.0 通用财务报表 · 需求说明》v1.0（2026-11-24）'

REPORT = "ADV_RECEIPT-预收，ADV_PAYMENT-预付，REVENUE-确认收入，COST-确认成本，EXPENSE-费用收支，BALANCE-仅余额，NONE-不进表"
FLOW_MEASURE = ("RECHARGE-充值，DEDUCT-扣款，WITHDRAW-提现，SETTLE-结算（核销解冻），INCOME-费用收入，EXPENSE-费用支出，"
                "FREEZE-冻结，UNFREEZE-退款解冻，PAYMENT-下单收款，REFUND-订单退款，TRANSFER_OUT / TRANSFER_IN-采购划付 / 划入")
ORDER_MEASURE = ("RECEIVE-本期收，REFUND-本期退，TO_REVENUE-转实收（转确认收入），PAY-本期付，RETURN-本期退回，TO_COST-转实付（转确认成本），"
                 "CONFIRM-履约收入 / 成本结算")
MEASURE = '订单：' + ORDER_MEASURE + '；资金流水：' + FLOW_MEASURE
FEE_TYPE = '费用类型（界面显示，原型「费用类型」列）：付款、退款、结算（核销解冻，界面不出现「解冻」二字）、充值/扣款、提现、应用套餐购买、手续费'

# ---------------------------------------------------------------- 表定义
# (分层, 表名, 中文名, 粒度, 后缀含义, 分区, 来源, 关键字段说明, 上游表, 下游表, 备注, 字段[(名, 类型, 类别, 注释, 加工/来源, 上游字段)])
T = []


def t(layer, name, cn, grain, suffix, part, src, keys, up, down, note, fields):
    T.append(dict(layer=layer, name=name, cn=cn, grain=grain, suffix=suffix, part=part, src=src, keys=keys, up=up, down=down, note=note, fields=fields))


RT_NOTE = '实时表后缀 _rt 待确认'
F_ = 'dwd_fin_merchant_order_fund_di'
# 订单维度（需求 4.1：日期之外的 12 个订单维度；「渠道」取下单渠道类型 小程序 / 窗口 / H5 / OTA）
DIM_FIELDS = [
    ('spu_id', 'BIGINT', '外键', '产品(SPU)ID，关联 dim_prd_spu_zip（维度：产品）', 'dwd_ord_ticket_di.spu_id', 'dwd.dwd_ord_ticket_di.spu_id'),
    ('sku_id', 'BIGINT', '外键', 'SKU ID，关联 dim_prd_sku_zip（维度：票种）', 'dwd_ord_ticket_di.sku_id', 'dwd.dwd_ord_ticket_di.sku_id'),
    ('channel_type', 'STRING', '维度属性', '下单渠道（维度）：MP-小程序，OFFLINE-窗口，H5，API-OTA，PC-后台代下；界面按「小程序 / 窗口 / H5 / OTA」显示', 'dwd_ord_order_group_di.channel_type', 'dwd.dwd_ord_order_group_di.channel_type'),
    ('seller_staff_id', 'BIGINT', '外键', '售票员（维度：订单操作人，operator_type=TENANT_STAFF 时为员工ID；游客自助下单为空，界面显示「—」），关联 dim_sup_staff_zip', "dwd_ord_order_group_di：IF(operator_type='TENANT_STAFF', operator_id, NULL)", 'dwd.dwd_ord_order_group_di.operator_id'),
    ('sale_point_code', 'STRING', '外键', '售票站点（维度）。待确认：业务库订单上暂无站点字段，补齐前统一记 UNSET（界面显示「未区分站点」）', '待业务库补字段；暂为常量 UNSET', ''),
    ('payer_tenant_id', 'BIGINT', '外键', '付款方（收侧维度：把钱付给本方的一方）：下级分销商为其租户ID，散客为 0', '支付记录：本方为收款方时的付款方；游客直付为 0', 'dwd.dwd_fin_payment_di.payer_tenant_id'),
    ('payer_type', 'STRING', '状态类型', '付款方类型：DISTRIBUTOR-分销商，CUSTOMER-散客（「没有分销商、自己直接买」，不是空值）', 'OUTBOUND→DISTRIBUTOR，INBOUND→CUSTOMER', 'dwd.dwd_fin_payment_di.pay_direction_type'),
    ('payee_tenant_id', 'BIGINT', '外键', '收款方（付侧维度：本方把钱付给的一方，即上级供应商）；自营票为 0', '支付记录：本方为采购付款方时的收款方；无采购付款为 0', 'dwd.dwd_fin_payment_di.payee_tenant_id'),
    ('payee_type', 'STRING', '状态类型', '收款方类型：SUPPLIER-供应商，SELF-自营（自营票没有外部收款方）', '有采购付款→SUPPLIER，否则 SELF', 'dwd.dwd_fin_payment_di.payee_tenant_id'),
    ('sale_unit_price_amt', 'DECIMAL(18,6)', '维度属性', '卖出单价（收侧维度，元）：本方这张票实际收到的金额（收侧各笔支付记录分到这张票的合计，组合支付不只取一笔）', '本方为收款方的各笔支付份额合计', 'dwd.dwd_fin_payment_di.pay_amt'),
    ('buy_unit_price_amt', 'DECIMAL(18,6)', '维度属性', '买入单价（付侧维度，元）：本方这张票付给上级的金额（各笔采购付款分到这张票的合计）', '本方为采购付款方的各笔支付份额合计', 'dwd.dwd_fin_payment_di.pay_amt'),
    ('receive_pay_method_type', 'STRING', '状态类型', '收款支付方式（收侧维度：下级付给本方的方式）：BALANCE-余额，WECHAT-微信，ALIPAY-支付宝，CREDIT-授信，OFFLINE-线下，ZERO_FEE-0 元单；收侧行取本行那一笔，付侧行取本方首笔收款', '支付记录（本方为收款方）pay_method_type', 'dwd.dwd_fin_payment_di.pay_method_type'),
    ('pay_pay_method_type', 'STRING', '状态类型', '付款支付方式（付侧维度：本方付给上级的方式）；付侧行取本行那一笔，收侧行取本方首笔采购付款', '支付记录（本方为采购付款方）pay_method_type', 'dwd.dwd_fin_payment_di.pay_method_type'),
]
DIMS = [x[0] for x in DIM_FIELDS]
DIMSTR = ' × '.join(DIMS)
FACT_FIELDS = [
    ('fund_event_id', 'STRING', '主键', '资金动作ID = 来源单号:支付记录号:票号:本方商户:报表:列（组合支付的核销 / 结转每笔一行，所以带支付记录号）', 'CONCAT_WS(:, source_no, payment_no, ticket_no, merchant_tenant_id, report_code, measure_code)', 'dwd.dwd_fin_payment_di.payment_no、dwd.dwd_fin_refund_payment_di.refund_detail_no、dwd.dwd_fin_frozen_di.frozen_no'),
    ('event_time', 'STRING', '时间', '交易时间（明细「交易时间」列）：收 / 付 = 支付时间，退 / 退回 = 退款到账时间，结算 = 核销解冻时间（支付即结算为支付时间）', '见加工逻辑', 'dwd.dwd_fin_payment_di.pay_time、dwd.dwd_fin_refund_payment_di.finish_time、dwd.dwd_fin_frozen_di.release_time'),
    ('merchant_tenant_id', 'BIGINT', '外键', '本方商户租户ID（报表归属方），关联 dim_sup_tenant_zip', '支付记录收款方 / 采购付款方', 'dwd.dwd_fin_payment_di.payee_tenant_id、dwd.dwd_fin_payment_di.payer_tenant_id'),
    ('report_code', 'STRING', '状态类型', f'报表：{REPORT}', 'dim_fin_report_rule_f', 'dim.dim_fin_report_rule_f.report_code'),
    ('measure_code', 'STRING', '状态类型', f'报表列：{ORDER_MEASURE}', 'dim_fin_report_rule_f', 'dim.dim_fin_report_rule_f.measure_code'),
    ('fee_type_name', 'STRING', '维度属性', FEE_TYPE + '；订单报表只出现 付款 / 退款 / 结算', 'dim_fin_report_rule_f.fee_type_name', 'dim.dim_fin_report_rule_f.fee_type_name'),
    ('event_amt', 'DECIMAL(18,6)', '度量', '金额（元，正数）：收 / 付 = 支付记录 amount 按票分摊；退 / 退回 = 退款明细按票分摊；结转 = 本行这一笔收 / 付份额（组合支付每笔一行）', '见加工逻辑', 'dwd.dwd_fin_payment_di.pay_amt、dwd.dwd_fin_refund_payment_di.refund_amt'),
    ('balance_effect_amt', 'DECIMAL(18,6)', '度量', '对本报表余额的影响（元，带符号）：收 / 付 +，退 / 退回 / 转实收 / 转实付 −；履约收入 / 成本结算 +', 'event_amt × dim_fin_report_rule_f.sign_qty', 'dim.dim_fin_report_rule_f.sign_qty'),
    ('ticket_net_qty', 'INT', '度量', '票数（预收 / 预付口径）：售票记正、退款记负、核销不改变票数（需求 3.4、口径说明 7）；组合支付只记在首笔那一行', '首笔：收 / 付 = 1，退 / 退回 = −1，其余 0', 'dwd.dwd_fin_payment_di.ticket_no'),
    ('confirm_ticket_qty', 'INT', '度量', '票数（确认收入 / 确认成本口径）：本次履约确认的票数（核销数量）；组合支付只记在首笔那一行', '首笔的确认收入 / 成本行 = 1，其余 0', 'dwd.dwd_fin_frozen_di.ticket_no'),
    ('source_type', 'STRING', '状态类型', '来源：PAYMENT-支付记录，REFUND-退款明细，VERIFY-核销解冻，PAY_SETTLE-支付即结算', '见加工逻辑', 'dim.dim_fin_report_rule_f.source_type'),
    ('source_no', 'STRING', '退化维度', '业务流水号（明细列，可复制）：支付流水号 / 退款明细号 / 冻结记录号', '见加工逻辑', 'dwd.dwd_fin_payment_di.payment_no、dwd.dwd_fin_refund_payment_di.refund_detail_no、dwd.dwd_fin_frozen_di.frozen_no'),
    ('payment_no', 'STRING', '退化维度', '本行这一笔支付记录号（本方这一侧；组合支付各笔不同；退款行为被退的原支付）', 'dwd_fin_payment_di.payment_no', 'dwd.dwd_fin_payment_di.payment_no'),
    ('order_group_no', 'STRING', '退化维度', '业务订单号（明细列，可复制）：聚合单号', 'dwd_fin_payment_di.order_group_no', 'dwd.dwd_fin_payment_di.order_group_no'),
    ('order_no', 'STRING', '退化维度', '关联订单号（明细列，可复制）：子单号。支付挂聚合单、退款挂子单，统一按票落到子单（需求第十章 3）', 'dwd_ord_ticket_di.order_no', 'dwd.dwd_ord_ticket_di.order_no'),
    ('ticket_no', 'STRING', '退化维度', '票号', 'dwd_fin_payment_di.ticket_no', 'dwd.dwd_fin_payment_di.ticket_no'),
] + DIM_FIELDS + [
    ('settle_timing_type', 'STRING', '状态类型', '结算时点：PAY-支付即结算，VERIFY-核销即结算（取本方首笔收款当天、按其支付方式的配置，之后改配置不影响这张票；缺省 VERIFY）。待确认：组合支付各笔支付方式的结算时点不同（如微信核销即结算 + 线下支付即结算）时，现按首笔那一笔的配置整票处理，需业务确认是否改为按笔各自结算', 'dim_fin_settle_timing_df', 'dim.dim_fin_settle_timing_df.settle_timing_type'),
]
# 关账：已关账日期的分区只读；之后对它的更正以「调整行」过账到当前未关账日期（同一张表，二级分区 adjust_batch_no 区分）
ADJ_FIELDS = [
    ('orig_travel_date', 'STRING', '时间', '原业务日期 YYYYMMDD：正常行 = 发生日（= travel_date）；调整行 = 被更正的已关账日期', "正常行 '${bizdate}'；调整行 = 被重述的日期", ''),
    ('adjust_row_qty', 'INT', '度量', '行存在数：正常行 = 1；调整行 +1 = 补记、−1 = 冲回、0 = 只改金额。按（来源单号, 类型）求和 > 0 = 已记账（去重回查用）', '正常行常量 1；调整行 = 重算 − 定版', ''),
]
ADJ_PART = ('adjust_batch_no', 'STRING', '分区', "二级分区 · 调整批次号：'NONE' = 正常资金动作（日常任务只覆盖这个分区）；'<重述单号>-<原业务日期>' = 以前期间调整（关账后更正，过账到 travel_date 当日）", "日常 'NONE'；重述 '${restate_no}-${bizdate}'", '')
TD = [('travel_date', 'STRING', '分区', '数据日期，格式 YYYYMMDD（分区字段）', '${bizdate}', ''),
      ('etl_time', 'STRING', 'ETL', 'ETL 加载时间，格式 yyyy-MM-dd HH:mm:ss', '调度写入', '')]

# ---- DIM
t('DIM', 'dim.dim_fin_report_rule_f', '财务报表归属规则', '1行=1条归属规则（来源 × 流水类型 × 费用项 × 方向 × 冻结事件）', '码表', '无分区（人工维护，变更即生效）',
  f'人工维护：{SRC_DOC} 5.2 归属表、5.4 费用项映射 + 3.0 流水类型枚举', '归属到哪张表、哪一列、正负号、界面费用类型；未命中规则的流水进「待归类」',
  '', 'dwd_fin_merchant_order_fund_di、dwd_fin_balance_detail_di、dwd_fin_merchant_order_fund_rt、dwd_fin_balance_detail_rt',
  '需求 5.5：未定义的费用项不得默认归类，进待归类异常清单；7.4：归属规则配置化（产品侧配置，不发版）；5.6：金额符号与收支方向只允许一种参与计算，本表以 sign_qty 为准', [
      ('rule_code', 'STRING', '主键', '规则编码', '人工维护', ''),
      ('source_type', 'STRING', '状态类型', '来源：PAYMENT-支付记录，REFUND-退款明细，VERIFY-核销解冻，PAY_SETTLE-支付即结算，FUND_FLOW-资金流水', '人工维护', ''),
      ('flow_type', 'STRING', '状态类型', '资金流水类型（source_type=FUND_FLOW 时）：RECHARGE / PAYMENT / REFUND / FREEZE / UNFREEZE / WITHDRAW / FEE / RESOURCE / TRANSFER_OUT / TRANSFER_IN；空=不限', '人工维护', ''),
      ('fee_item_code', 'STRING', '状态类型', '费用项（资金流水 fee_item）；空=不限', '人工维护', ''),
      ('direction_type', 'STRING', '状态类型', '方向（相对本方商户）：IN-收 / 流入，OUT-付 / 支出；空=不限', '人工维护', ''),
      ('frozen_event_type', 'STRING', '状态类型', '冻结事件（解冻时）：VERIFY-核销触发（界面叫「结算」），REFUND-退款释放；空=不限', '人工维护', ''),
      ('report_code', 'STRING', '状态类型', f'归属报表：{REPORT}', '人工维护', ''),
      ('measure_code', 'STRING', '状态类型', f'归属列：{MEASURE}', '人工维护', ''),
      ('fee_type_name', 'STRING', '维度属性', FEE_TYPE, '人工维护', ''),
      ('sign_qty', 'INT', '维度属性', '对归属报表余额的方向：1-增加，−1-减少，0-不影响', '人工维护', ''),
      ('rule_desc', 'STRING', '维度属性', '规则说明（对应需求条目）', '人工维护', ''),
      ('confirm_status', 'STRING', '状态类型', '确认状态：CONFIRMED-已确认，PENDING-待研发 / 产品确认', '人工维护', ''),
      TD[1]])
# ---- 报表列定义：五张报表每一列汇总哪些归属列编码（measure_code）。报表服务按本表现场拼列，代码里不写「哪列 = 哪些编码」
# (报表, 列编码 = 返回字段名, 界面列名, 列类型, 归属列编码, 顺序, 说明, 方向)
#   订单报表（读订单资金明细）：列值 = 所含编码的 balance_effect_amt 合计，符号只由归属规则 sign_qty 决定，方向留空
#   资金报表（读资金流水明细）：列值 = 所含编码的 change_amt 按方向取：IN = 只取流入（change_amt > 0），OUT = 只取流出并取正；
#     归属列编码 * = 报表范围内的全部流水（余额报表的范围 = 本方账本的全部流水，含不进其他报表的冻结 / 下单收款等，余额才能连续）
#   列类型：OPEN 期初 / CLOSE 期末（时点值）、PERIOD 期间值（期初 + 各期间列 = 期末）、ITEM 其中项（某期间列的组成部分，不参与勾稽）
REPORT_COLS = [
    ('ADV_RECEIPT', 'adv_receipt_open_amt', '期初预收', 'OPEN', '', 1, '时点值：桶首日前一天日终的在途预收', ''),
    ('ADV_RECEIPT', 'adv_receipt_receive_amt', '本期收', 'PERIOD', 'RECEIVE', 2, '订单卖出收款（含授信）', ''),
    ('ADV_RECEIPT', 'adv_receipt_refund_amt', '本期退', 'PERIOD', 'REFUND', 3, '履约前退给下级（界面带负号：规则 sign_qty = −1）', ''),
    ('ADV_RECEIPT', 'adv_receipt_to_revenue_amt', '转实收', 'PERIOD', 'TO_REVENUE', 4, '核销 / 支付即结算转确认收入（界面带负号，原型 −240.00 标红）', ''),
    ('ADV_RECEIPT', 'adv_receipt_close_amt', '期末预收', 'CLOSE', '', 5, '时点值：桶末日日终在途预收 = 期初 + 各期间列', ''),
    ('ADV_PAYMENT', 'adv_payment_open_amt', '期初预付', 'OPEN', '', 1, '时点值：桶首日前一天日终的在途预付', ''),
    ('ADV_PAYMENT', 'adv_payment_pay_amt', '本期付', 'PERIOD', 'PAY', 2, '采购付给上级', ''),
    ('ADV_PAYMENT', 'adv_payment_return_amt', '本期退回', 'PERIOD', 'RETURN', 3, '上级退回（界面带负号）', ''),
    ('ADV_PAYMENT', 'adv_payment_to_cost_amt', '转实付', 'PERIOD', 'TO_COST', 4, '核销 / 支付即结算转确认成本（界面带负号）', ''),
    ('ADV_PAYMENT', 'adv_payment_close_amt', '期末预付', 'CLOSE', '', 5, '时点值：桶末日日终在途预付 = 期初 + 各期间列', ''),
    ('REVENUE', 'revenue_confirm_amt', '履约收入', 'PERIOD', 'CONFIRM', 1, '总额法，按实收单价 × 核销数量', ''),
    ('COST', 'cost_confirm_amt', '成本结算', 'PERIOD', 'CONFIRM', 1, '按买入单价', ''),
    ('BALANCE', 'balance_open_amt', '期初余额', 'OPEN', '', 1, '时点值：桶首日前一天日终的账户可用余额（账户余额快照 + 之后的流水）', ''),
    ('BALANCE', 'balance_in_amt', '资金流入', 'PERIOD', '*', 2, '本方账本全部流水中的流入（change_amt > 0）', 'IN'),
    ('BALANCE', 'balance_out_amt', '资金流出', 'PERIOD', '*', 3, '本方账本全部流水中的流出（取正数）', 'OUT'),
    ('BALANCE', 'balance_close_amt', '期末余额', 'CLOSE', '', 4, '时点值：桶末日日终余额 = 期初 + 流入 − 流出', ''),
    ('BALANCE', 'recharge_amt', '其中充值', 'ITEM', 'RECHARGE', 5, '资金流入中的充值', 'IN'),
    ('BALANCE', 'withdraw_amt', '其中提现', 'ITEM', 'WITHDRAW', 6, '资金流出中的提现（取正数）', 'OUT'),
    ('EXPENSE', 'expense_income_amt', '费用收入', 'PERIOD', 'INCOME', 1, '归属费用收支的流入（如手续费退回）', 'IN'),
    ('EXPENSE', 'expense_out_amt', '费用支出', 'PERIOD', 'EXPENSE', 2, '归属费用收支的流出（手续费、应用套餐购买，取正数）', 'OUT'),
]
REPORT_COL_CODES = sorted({x[0] for x in REPORT_COLS})


def report_col_rows(code):
    """某张报表的列定义行（= 报表服务查 dim.dim_fin_report_column_f 的结果，按顺序）；页面与对数测试用同一份"""
    return [dict(report_code=r[0], column_code=r[1], column_name=r[2], column_type=r[3], measure_code=r[4], sort_no=r[5], direction_type=r[7])
            for r in sorted((r for r in REPORT_COLS if r[0] == code), key=lambda r: (r[5], r[4]))]


t('DIM', 'dim.dim_fin_report_column_f', '财务报表列定义', '1行=1张报表 × 1个报表列 × 1个归属列编码（时点列编码为空）', '码表', '无分区（人工维护，变更即生效）',
  f'人工维护：{SRC_DOC} 4.3 报表列、5.2 归属表', '报表有哪些列、列名、顺序、每列汇总哪些归属列编码（measure_code）',
  '', '报表服务（拼汇总 / 下钻 SQL 前先取列定义，按版本缓存）',
  '需求 7.4：归属与列配置化，不发版——新增一种资金动作 = 归属规则加一行（归到哪个 measure_code）+ 本表把该编码挂到某一列；'
  '订单报表：列值 = 所含编码的 balance_effect_amt 合计，符号由归属规则 sign_qty 唯一决定；资金报表（余额 / 费用收支）：列值 = 所含编码的 change_amt 按方向取。'
  '「期初 + 各期间列 = 期末」由构造保证（质检校验每个编码恰好挂在一个期间列；其中项不参与）', [
      ('report_code', 'STRING', '主键', f'报表：{REPORT}（与归属规则同一值域）', '人工维护', ''),
      ('column_code', 'STRING', '主键', '列编码 = 报表服务返回的字段名（小写字母 / 数字 / 下划线，会拼进 SQL，服务端按白名单格式校验）', '人工维护', ''),
      ('measure_code', 'STRING', '主键', f'该列汇总的归属列编码：{MEASURE}；* = 报表范围内的全部流水（只用于资金报表）；期初 / 期末（时点列）为空', '人工维护', ''),
      ('column_name', 'STRING', '维度属性', '界面列名（同一列各行相同）', '人工维护', ''),
      ('column_type', 'STRING', '状态类型', '列类型：OPEN-期初（时点值），PERIOD-期间值（期初 + 各期间列 = 期末），CLOSE-期末（时点值），ITEM-其中项（某期间列的组成部分，不参与勾稽）', '人工维护', ''),
      ('direction_type', 'STRING', '状态类型', '取数方向（只用于资金报表，读资金流水 change_amt）：IN-只取流入，OUT-只取流出并取正数；订单报表与时点列为空串', '人工维护', ''),
      ('sort_no', 'INT', '维度属性', '列顺序（同一列各行相同）', '人工维护', ''),
      ('column_desc', 'STRING', '维度属性', '口径说明（页面列头提示）', '人工维护', ''),
      ('column_status', 'STRING', '状态类型', '状态：ACTIVE-启用，INACTIVE-停用（停用即从报表撤下，不删行，留痕）', '人工维护', ''),
      TD[1]])
t('DIM', 'dim.dim_fin_settle_timing_df', '结算时点配置', '1行=1个商户 × 1种支付方式', '天级全量', 'travel_date（YYYYMMDD）',
  '待业务库补字段：结算时点配在支付方式上（需求 5.8），3.0 业务库暂无该字段', '商户 × 支付方式 → 支付即结算 / 核销即结算',
  'ods_fin_merchant_payment_config_df', 'dwd_fin_merchant_order_fund_di、dwd_fin_merchant_order_fund_rt',
  '源端缺口：t_merchant_payment_config 只有收款模式（collection_mode），没有结算时点；字段补齐前全部按「核销即结算」处理；变更只影响变更之后的订单', [
      ('tenant_id', 'BIGINT', '主键', '商户租户ID', 'ods_fin_merchant_payment_config_df.tenant_id', 'ods.ods_fin_merchant_payment_config_df.tenant_id'),
      ('pay_method_type', 'STRING', '主键', '支付方式：BALANCE / WECHAT / ALIPAY / CREDIT / OFFLINE / ZERO_FEE', '待业务库补字段', ''),
      ('settle_timing_type', 'STRING', '状态类型', '结算时点：PAY-支付即结算，VERIFY-核销即结算；缺省 VERIFY', '待业务库补字段；缺省 VERIFY', ''),
      ('valid_start_time', 'STRING', '时间', '配置生效时间：只影响生效之后的订单，历史订单按原时点（需求 5.8）。待确认：业务库无该字段，暂取收款配置最早创建时间', 'ods_fin_merchant_payment_config_df.create_time（MIN）', 'ods.ods_fin_merchant_payment_config_df.create_time'),
      TD[0], TD[1]])

# ---- 数据就绪登记（报表服务读数据之前先查它：哪张表的哪一天已经可用）
# 登记对象：报表服务查的 StarRocks 内表（服务表 / 日终快照 / 分区维表的服务副本）；不分区全量表（日期维度、码表、归属规则）整表原子替换，不登记
READY_TABLES = [('dwd.dwd_fin_merchant_order_fund_rt', 'hive_catalog.dwd.dwd_fin_merchant_order_fund_di', 'dwd_fin_merchant_order_fund_di'),
                ('dwd.dwd_fin_balance_detail_rt', 'hive_catalog.dwd.dwd_fin_balance_detail_di', 'dwd_fin_balance_detail_di'),
                ('dws.dws_fin_merchant_unsettled_df', 'hive_catalog.dws.dws_fin_merchant_unsettled_df', 'dws_fin_merchant_unsettled_df'),
                ('dws.dws_fin_account_balance_df', 'hive_catalog.dws.dws_fin_account_balance_df', 'dws_fin_account_balance_df')]
# ---- 维表服务副本：报表服务查询、StarRocks 侧加工读的维表，同步成 StarRocks 同名内表（不再经 hive_catalog 读 Hive 外表）
# 为什么：外表每次查询都要访问 HMS + HDFS，延迟和稳定性跟着 Hive 走、不进 StarRocks 缓存，统计信息缺失导致关联顺序不稳；
#        报表服务是交互查询，维表又小，放内表后关联走本地、可广播。Hive 仍是唯一加工源，StarRocks 只是同步出的只读副本。
# (表, 类型, 排序键, 保留就绪分区数, 用途)：zip = 拉链表只同步当前版本；df = 天级全量；f = 不分区全量（整表原子替换，不登记）
SR_DIMS = [('dim_prd_spu_zip', 'zip', ['spu_id'], 3, '报表维度「产品」ID → 名称'),
           ('dim_prd_sku_zip', 'zip', ['sku_id'], 3, '报表维度「票种」ID → 名称'),
           ('dim_sup_staff_zip', 'zip', ['staff_id'], 3, '报表维度「售票员」ID → 名称'),
           ('dim_sup_tenant_zip', 'zip', ['tenant_id'], 3, '报表维度「付款方 / 收款方」、余额明细「对方商户」ID → 名称'),
           ('dim_fin_account_df', 'df', ['subject_id', 'account_no'], 3, '余额报表：本方商户（subject_id）→ 账本'),
           ('dim_fin_settle_timing_df', 'df', ['tenant_id', 'pay_method_type'], 401, '实时订单资金：按收款当天的结算时点配置（历史支付回看近 400 天，保留 401 个分区）'),
           ('dim_opr_date_f', 'f', ['date_no'], 0, '报表时间桶、按月下钻的月份首末日、关账期间首末日'),
           ('dim_opr_dict_f', 'f', ['dict_type_code', 'dict_code'], 0, '报表枚举编码 → 中文名称（渠道 / 支付方式 / 售票站点）'),
           ('dim_fin_report_rule_f', 'f', ['rule_code'], 0, '实时订单资金：归属规则（与离线同一张规则表）'),
           ('dim_fin_report_column_f', 'f', ['report_code', 'column_code'], 0, '报表服务：五张报表的列定义（拼汇总 / 下钻 SQL 前取一次，按版本缓存）')]
SR_DIM_DROP = {'phone_no': '售票员手机号', 'contact_phone_no': '商户联系电话'}   # 个人信息不进报表服务库（报表不用，最小可用）
READY_DIMS = [d for d, k, *_ in SR_DIMS if k != 'f']   # 分区维表：同步完成后登记，报表服务按登记取各自的分区
t('DIM', 'dim.dim_opr_data_ready_f', '数据就绪登记', '1行=1张表 × 1个业务日期', '不分区全量（_f）', '无分区（StarRocks 主键表：table_name + biz_date；行数 = 表数 × 保留天数，几千行）',
  '调度系统：每张报表依赖表「质检通过 → 同步完成」后登记；重跑前标 STALE；快照到期清理时先删登记',
  'ready_status = READY 的（表, 日期）才可被报表服务使用；报表服务的前置查询从这里取 维表分区 / 期初快照日 / 下钻快照日 / 离线定版至',
  '', '报表服务（前置查询，不被加工任务读取）',
  '解决三件事：① 报表 SQL 不再用子查询现找快照日 / 维表分区，前置查询取到常量后主 SQL 分区裁剪静态生效；② 重跑、补数、保留策略都只改登记，'
  '报表服务自动退回最近一个可用日期（快照 + 回放明细），不读半成品分区；③ 页面「数据截至」= 服务表最近 READY 日期（离线定版至），之后为今日实时', [
      ('table_name', 'STRING', '主键', '登记的表（库.表）：StarRocks 内表（服务表 / 快照 / 维表服务副本）', '调度传入 ${table_name}', ''),
      ('biz_date', 'STRING', '主键', '业务日期，格式 YYYYMMDD（= 该表的 travel_date 分区）', '调度传入 ${bizdate}', ''),
      ('ready_status', 'STRING', '状态类型', '就绪状态：READY-可用；STALE-重跑中 / 待重算（报表服务跳过，退回更早的 READY 日期）', '登记写 READY；重跑前批量改 STALE', ''),
      ('row_qty', 'BIGINT', '度量', '该分区同步后的行数（同步任务回传；质量规则每日与实际分区行数核对）', '调度传入 ${row_qty}', ''),
      ('dq_rule_qty', 'INT', '度量', '本次通过的阻断级质检规则数', '调度传入 ${dq_rule_qty}', ''),
      ('version_no', 'INT', '维度属性', '登记版本：同一（表, 日期）每登记一次 +1；> 1 说明重跑过', '已有版本 + 1', ''),
      ('batch_no', 'STRING', '退化维度', '调度批次号（调度实例 ID），回查是哪次运行发布的', '调度传入 ${batch_no}', ''),
      ('source_table_name', 'STRING', '维度属性', '来源离线表（库.表）：同步类为 Hive 离线表；维表为自身', '调度传入 ${source_table_name}', ''),
      ('publish_time', 'STRING', '时间', '最近一次登记（发布）或标记时间，格式 yyyy-MM-dd HH:mm:ss', '登记 / 标记时写入', ''),
      TD[1]])

# ---- 会计期间关账：报表依赖表按自然月关账；关账后该月分区只读，更正走重述（调整行过账到当期）
# 受控表 = 报表服务查的服务表 + 日终快照；控制数 = 关账时点的行数 / 金额合计，之后每天核对，变了即告警
CLOSE_CTRL = [('dwd.dwd_fin_merchant_order_fund_rt', 'SUM(balance_effect_amt)', '期间内各日'),
              ('dwd.dwd_fin_balance_detail_rt', 'SUM(change_amt)', '期间内各日'),
              ('dws.dws_fin_merchant_unsettled_df', 'SUM(unsettled_amt)', '期末日'),
              ('dws.dws_fin_account_balance_df', 'SUM(closing_balance_amt)', '期末日')]
t('DIM', 'dim.dim_fin_period_close_f', '会计期间关账', '1行=1个会计期间（自然月）× 1张受控表', '不分区全量（_f）', '无分区（StarRocks 主键表：period_code + table_name；每月 4 行）',
  '月度关账工作流：关账检查通过后写 CLOSED 与控制数；反关账须审批后人工触发',
  'close_status = CLOSED 的期间：受控表该月分区只读（补数守卫拒绝、同步不覆盖）；报表服务前置查询取「已关账至」；控制数每天核对',
  'dim_opr_date_f', '报表服务（前置查询「已关账至」）、补数 / 重述守卫、关账审计',
  '期间 = 日期维度表的自然月；顺序关账（上月未关不能关本月），只允许反关最近一个已关期间。关账后发现的错误：不改历史分区，'
  '用重述把差额作为「以前期间调整」过账到当前未关账日期（订单资金明细 adjust_batch_no 分区），期末余额随调整进入当期，已出的历史报表不变', [
      ('period_code', 'STRING', '主键', '会计期间，格式 yyyyMM（自然月）', '日期维度表 month_start_date', 'dim.dim_opr_date_f.month_start_date'),
      ('table_name', 'STRING', '主键', '受控表（库.表）：订单资金明细服务表、资金流水服务表、在途快照、账户余额快照', '调度传入', ''),
      ('period_start_date', 'STRING', '时间', '期间首日 yyyyMMdd', '日期维度表：该月最小 date_no', 'dim.dim_opr_date_f.date_no'),
      ('period_end_date', 'STRING', '时间', '期间末日 yyyyMMdd', '日期维度表：该月最大 date_no', 'dim.dim_opr_date_f.date_no'),
      ('close_status', 'STRING', '状态类型', '关账状态：OPEN-未关账，CLOSED-已关账（只读），REOPENED-已反关账（审批后，可补数，须重新关账）', '开期写 OPEN；关账 / 反关账更新', ''),
      ('row_qty', 'BIGINT', '度量', '控制数 · 行数：关账时点该表本期分区行数（快照取期末日分区）；未关账为 0', '关账检查节点回传 ${row_qty}', ''),
      ('control_amt', 'DECIMAL(18,6)', '度量', '控制数 · 金额：关账时点合计（订单资金 = 余额影响合计；资金流水 = 变动合计；快照 = 期末日余额合计）；未关账为 0', '关账检查节点回传 ${control_amt}', ''),
      ('close_time', 'STRING', '时间', '最近一次关账时间 yyyy-MM-dd HH:mm:ss；未关账为空', '关账时写入', ''),
      ('close_batch_no', 'STRING', '退化维度', '关账批次号（调度实例 ID）；未关账为空', '调度传入 ${batch_no}', ''),
      ('reopen_reason_desc', 'STRING', '维度属性', '反关账原因（审批单号 + 说明）；未反关账为空', '调度传入 ${reopen_reason}', ''),
      ('version_no', 'INT', '维度属性', '关账次数：每关账一次 +1；> 1 说明反关账后重新关过', '关账时 +1', ''),
      TD[1]])

# ---- DWD
t('DWD', 'dwd.dwd_fin_merchant_order_fund_di', '商户订单资金明细（订单报表事实）', '1行=1个本方商户 × 1张票 × 1个资金动作（收 / 退 / 付 / 退回 / 结算）', '天级增量', 'travel_date（YYYYMMDD，= 动作发生日；调整行 = 过账日）+ adjust_batch_no（NONE = 正常；重述单号-原日期 = 以前期间调整）',
  'dwd_fin_payment_di（收 / 付，← ods_fin_payment_record_di）+ dwd_fin_refund_payment_di / dwd_ord_refund_ticket_di（退 / 退回，← ods_ord_refund_detail_di、ods_ord_refund_order_di）'
  '+ dwd_fin_frozen_di（核销解冻 → 结算，← ods_fin_frozen_record_di）+ dwd_ord_ticket_di / dwd_ord_order_group_di（订单维度）',
  '度量：event_amt、balance_effect_amt、ticket_net_qty、confirm_ticket_qty\n报表 / 列 / 费用类型：report_code、measure_code、fee_type_name\n维度：' + '、'.join(DIMS),
  'dwd_fin_payment_di、dwd_fin_refund_payment_di、dwd_ord_refund_ticket_di、dwd_fin_frozen_di、dwd_ord_ticket_di、dwd_ord_order_group_di、dim_fin_report_rule_f、dim_fin_settle_timing_df',
  'dws_fin_merchant_unsettled_df、dwd_fin_merchant_order_fund_rt',
  '预收 / 预付 / 确认收入 / 确认成本四张订单报表的汇总、下钻、明细页都由报表服务直接查本表的服务表（不落定制 ADS）（7.3：明细与汇总共用一套归属规则）；'
  '一笔支付在收款方、采购付款方各记一行（买卖两个方向分别记，不是重复）；只取本方商户侧，避免双式记账重复（第十章 2）；已关账日期只读，更正走「重述」过账为调整行（关账机制）', FACT_FIELDS + ADJ_FIELDS + [TD[0], ADJ_PART, TD[1]])
t('DWD', 'dwd.dwd_fin_balance_detail_di', '商户余额明细（余额报表事实）', '1行=1个本方账户的 1 条资金流水', '天级增量', 'travel_date（YYYYMMDD，= 流水发生日）',
  'dwd_fin_fund_flow_di（← ods_fin_fund_flow_di）+ dim_fin_account_df（只取商户 / 分销商账户）+ dwd_fin_frozen_di（解冻的冻结事件）+ dwd_fin_payment_di（对方商户、业务订单号）+ dim_fin_report_rule_f',
  '度量：change_amt（带符号）、balance_after_amt（快照余额）\n归属：report_code、measure_code（报表列由列定义表决定）、fee_type_name、direction_name\n维度：account_no（账本）、counterparty_tenant_id（对方商户）',
  'dwd_fin_fund_flow_di、dim_fin_account_df、dwd_fin_frozen_di、dwd_fin_payment_di、dim_fin_report_rule_f', 'dwd_fin_balance_detail_rt',
  '余额报表、费用收支报表、待归类流水的汇总、下钻、明细页都由报表服务直接查本表的服务表（不落定制 ADS）；余额列取快照余额（每笔之后的账户余额），不由前几笔累加（5.7）；'
  '核销即结算的订单，下单时的收款、采购划付、冻结在可用余额上相抵，归 NONE 不进余额，解冻（核销）时属于本方的份额以「结算」流入', [
      ('flow_no', 'STRING', '主键', '业务流水号（明细列，可复制）：资金流水号', 'dwd_fin_fund_flow_di.flow_no', 'dwd.dwd_fin_fund_flow_di.flow_no'),
      ('flow_time', 'STRING', '时间', '交易时间', 'dwd_fin_fund_flow_di.flow_time', 'dwd.dwd_fin_fund_flow_di.flow_time'),
      ('merchant_tenant_id', 'BIGINT', '外键', '本方商户租户ID（账户主体），关联 dim_sup_tenant_zip', 'dim_fin_account_df.subject_id', 'dim.dim_fin_account_df.subject_id'),
      ('account_no', 'STRING', '外键', '所属账本（维度：账本），关联 dim_fin_account_df', 'dwd_fin_fund_flow_di.account_no', 'dwd.dwd_fin_fund_flow_di.account_no'),
      ('account_type', 'STRING', '状态类型', '账户类型：MERCHANT-商户，DISTRIBUTOR-分销商', 'dim_fin_account_df.account_type', 'dim.dim_fin_account_df.account_type'),
      ('flow_type', 'STRING', '状态类型', '流水类型（业务库枚举）', 'dwd_fin_fund_flow_di.flow_type', 'dwd.dwd_fin_fund_flow_di.flow_type'),
      ('fee_item_code', 'STRING', '状态类型', '费用项（维度：费用项，费用收支报表用）', 'dwd_fin_fund_flow_di.fee_item_code', 'dwd.dwd_fin_fund_flow_di.fee_item_code'),
      ('frozen_event_type', 'STRING', '状态类型', '冻结事件（解冻流水）：VERIFY-核销触发，REFUND-退款释放', 'dwd_fin_frozen_di.release_event_type', 'dwd.dwd_fin_frozen_di.release_event_type'),
      ('report_code', 'STRING', '状态类型', '归属：BALANCE-仅余额，EXPENSE-费用收支，NONE-不进余额，UNCLASSIFIED-待归类（进异常清单）', 'dim_fin_report_rule_f.report_code', 'dim.dim_fin_report_rule_f.report_code'),
      ('measure_code', 'STRING', '状态类型', '归属列编码（余额 / 费用收支报表按列定义表取列）：' + FLOW_MEASURE + '；未命中规则 = UNCLASSIFIED', 'dim_fin_report_rule_f.measure_code', 'dim.dim_fin_report_rule_f.measure_code'),
      ('fee_type_name', 'STRING', '维度属性', FEE_TYPE, 'dim_fin_report_rule_f.fee_type_name', 'dim.dim_fin_report_rule_f.fee_type_name'),
      ('direction_name', 'STRING', '维度属性', '收支方向（明细筛选）：流入 / 支出；期初建账不计入方向', '变动金额正负', 'dwd.dwd_fin_fund_flow_di.change_amt'),
      ('change_amt', 'DECIMAL(18,6)', '度量', '变动金额（元，带符号：正=流入，负=支出；与收支方向只取一种参与计算，以本字段为准）', 'dwd_fin_fund_flow_di.change_amt', 'dwd.dwd_fin_fund_flow_di.change_amt'),
      ('balance_before_amt', 'DECIMAL(18,6)', '度量', '变动前可用余额（元）', 'dwd_fin_fund_flow_di.balance_before_amt', 'dwd.dwd_fin_fund_flow_di.balance_before_amt'),
      ('balance_after_amt', 'DECIMAL(18,6)', '度量', '余额（明细「余额」列，快照值）：本笔之后的账户可用余额（元）', 'dwd_fin_fund_flow_di.balance_after_amt', 'dwd.dwd_fin_fund_flow_di.balance_after_amt'),
      ('counterparty_tenant_id', 'BIGINT', '外键', '对方商户（明细筛选）：订单类为支付记录另一侧的租户（散客 0）；充值 / 提现为银行；费用为平台', '按支付批次号关联支付记录', 'dwd.dwd_fin_payment_di.payer_tenant_id、dwd.dwd_fin_payment_di.payee_tenant_id'),
      ('counterparty_type', 'STRING', '状态类型', '对方类型：DISTRIBUTOR-分销商，SUPPLIER-供应商，CUSTOMER-散客，BANK-银行，PLATFORM-平台，SELF-本方（冻结 / 解冻）', '见加工逻辑', 'dwd.dwd_fin_fund_flow_di.flow_type'),
      ('biz_order_no', 'STRING', '退化维度', '业务订单号（明细列，可复制）：订单类流水对应的聚合单号', '支付记录 order_group_no（按支付批次号）', 'dwd.dwd_fin_payment_di.order_group_no'),
      ('related_no', 'STRING', '退化维度', '关联订单号（明细列，可复制）：流水关联业务号（订单号 / 退款号 / 提现号）', 'dwd_fin_fund_flow_di.related_no', 'dwd.dwd_fin_fund_flow_di.related_no'),
      ('payment_batch_no', 'STRING', '退化维度', '关联支付批次号', 'dwd_fin_fund_flow_di.payment_batch_no', 'dwd.dwd_fin_fund_flow_di.payment_batch_no')] + TD)

# ---- DWS
t('DWS', 'dws.dws_fin_merchant_unsettled_df', '预收预付在途快照', 'travel_date × merchant_tenant_id × report_code × ticket_no', '天级全量', 'travel_date（YYYYMMDD）',
  'dws_fin_merchant_unsettled_df（T-1）+ dwd_fin_merchant_order_fund_di（T）', '时点值：unsettled_amt（日终在途金额）、unsettled_ticket_qty；按票保留全部订单维度',
  'dwd_fin_merchant_order_fund_di', '报表服务（期初起点、点期初 / 期末下钻）',
  'T+1 同步到 StarRocks 同名表（保留近 62 天日快照 + 每月末）；报表期初 / 期末 = 本快照（:snap_dt 日终）+ 明细服务表之后的余额影响累计。期初 / 期末的来源（5.7：时点值由累计得出，不独立维护；按维度拆分时每个维度组合各自累计）；在途归零的票不再保留', [
      ('merchant_tenant_id', 'BIGINT', '粒度键', '本方商户租户ID', f'{F_}.merchant_tenant_id', f'dwd.{F_}.merchant_tenant_id'),
      ('report_code', 'STRING', '粒度键', '报表：ADV_RECEIPT-预收，ADV_PAYMENT-预付', f'{F_}.report_code', f'dwd.{F_}.report_code'),
      ('ticket_no', 'STRING', '粒度键', '票号', f'{F_}.ticket_no', f'dwd.{F_}.ticket_no'),
      ('order_no', 'STRING', '退化维度', '子单号', f'{F_}.order_no', f'dwd.{F_}.order_no')]
  + [(n, ty, cat, cm, f'{F_}.{n}', f'dwd.{F_}.{n}') for n, ty, cat, cm, _, _ in DIM_FIELDS]
  + [('unsettled_amt', 'DECIMAL(18,6)', '指标', '在途金额（期末预收 / 期末预付）：截至统计日日终已卖出（已采购）、尚未核销且未退款的金额，单位：元', 'T-1 快照 + 当日 SUM(balance_effect_amt)', f'dwd.{F_}.balance_effect_amt'),
     ('unsettled_ticket_qty', 'BIGINT', '指标', '在途票数：截至统计日日终在途的净票数，单位：张', 'T-1 快照 + 当日 SUM(ticket_net_qty)', f'dwd.{F_}.ticket_net_qty'),
     ('first_event_date', 'STRING', '时间', '首次进入在途的日期（收 / 付日期）', 'MIN(travel_date)', f'dwd.{F_}.travel_date')] + TD)
MEAS = [('adv_receipt_receive', 'ADV_RECEIPT', 'RECEIVE', '本期收', '订单卖出金额（不论款项是否到账，含授信；不含渠道手续费）'), ('adv_receipt_refund', 'ADV_RECEIPT', 'REFUND', '本期退', '退给下级的金额（履约前退款）'),
        ('adv_receipt_to_revenue', 'ADV_RECEIPT', 'TO_REVENUE', '转实收', '因履约（核销；支付即结算为收款时）转入确认收入的金额'),
        ('adv_payment_pay', 'ADV_PAYMENT', 'PAY', '本期付', '向上级采购付款金额'), ('adv_payment_return', 'ADV_PAYMENT', 'RETURN', '本期退回', '上级退回金额'),
        ('adv_payment_to_cost', 'ADV_PAYMENT', 'TO_COST', '转实付', '因履约转入成本确认的金额'),
        ('revenue_confirm', 'REVENUE', 'CONFIRM', '履约收入', '因核销确认的收入，按订单实收金额（实收单价 × 核销数量）计量，总额法'),
        ('cost_confirm', 'COST', 'CONFIRM', '成本结算', '因核销确认的成本，按订单买入金额（当前级采购成本）计量')]
QTYS = [('sale_ticket_qty', '售票数', '本方收侧售出票数', "measure_code='RECEIVE'", 'ticket_net_qty'),
        ('refund_ticket_qty', '退款票数', '本方收侧退款票数（正数）', "measure_code='REFUND'", '-ticket_net_qty'),
        ('buy_ticket_qty', '采购票数', '本方付侧采购票数', "measure_code='PAY'", 'ticket_net_qty'),
        ('return_ticket_qty', '退回票数', '本方付侧退回票数（正数）', "measure_code='RETURN'", '-ticket_net_qty'),
        ('revenue_ticket_qty', '确认收入票数', '本期履约确认收入的票数', "report_code='REVENUE'", 'confirm_ticket_qty'),
        ('cost_ticket_qty', '确认成本票数', '本期履约确认成本的票数', "report_code='COST'", 'confirm_ticket_qty')]

# ---- 实时（应用层只处理今日；T+1 离线同步覆盖历史分区；服务表与离线表结构完全一致）
t('ODS（实时）', 'ods.ods_fin_fund_flow_rt', '资金流水 binlog 流', '同源表，1行=1条源记录（CDC 变更流）', '实时（后缀待定）', '不落地：Flink CDC 源表，作业内直读 binlog',
  'pft-finance.t_fund_flow（Flink CDC 读 binlog）', '', '', 'dwd_fin_balance_detail_rt', RT_NOTE, '@copy:ods.ods_fin_fund_flow_di')
t('ODS（实时）', 'ods.ods_ord_refund_detail_rt', '退款明细 binlog 流', '同源表，1行=1条源记录（CDC 变更流）', '实时（后缀待定）', '不落地：Flink CDC 源表，作业内直读 binlog',
  'pft-order.t_refund_detail（Flink CDC 读 binlog）', '', '', 'dwd_fin_refund_payment_rt', RT_NOTE + '；补齐：今天段的本期退 / 本期退回依赖此流', '@copy:ods.ods_ord_refund_detail_di')
t('ODS（实时）', 'ods.ods_ord_ticket_rt', '票 binlog 流', '同源表，1行=1条源记录（CDC 变更流）', '实时（后缀待定）', '不落地：Flink CDC 源表，作业内直读 binlog',
  'pft-order.t_ticket（Flink CDC 读 binlog）', '', '', 'dwd_ord_ticket_rt', RT_NOTE + '；补齐：今天新出的票离线 T+1 才有，今天段的按票分摊与订单维度依赖此流', '@copy:ods.ods_ord_ticket_di')
TK_RT = [('ticket_no', 'STRING', '主键', '票号', 'ods_ord_ticket_rt.ticket_no', 'ods.ods_ord_ticket_rt.ticket_no'),
         ('order_no', 'STRING', '外键', '所属子单号', 'ods_ord_ticket_rt.order_no', 'ods.ods_ord_ticket_rt.order_no'),
         ('order_group_no', 'STRING', '外键', '所属聚合单号', '业务库子单 lookup：t_order.order_group_no', 'pft-order.t_order.order_group_no'),
         ('seller_tenant_id', 'BIGINT', '外键', '卖家租户ID', '业务库子单 lookup：t_order.seller_tenant_id', 'pft-order.t_order.seller_tenant_id'),
         ('sku_id', 'BIGINT', '外键', 'SKU ID，关联 dim_prd_sku_zip', '业务库子单 lookup：t_order.sku_id', 'pft-order.t_order.sku_id'),
         ('spu_id', 'BIGINT', '外键', '产品(SPU)ID，关联 dim_prd_spu_zip', 'dim_prd_sku_zip lookup', 'dim.dim_prd_sku_zip.spu_id'),
         ('unit_price_amt', 'DECIMAL(18,6)', '度量', '票分摊单价（元）', 't_order.unit_price / 100', 'pft-order.t_order.unit_price'),
         ('ticket_status', 'STRING', '状态类型', '票状态', 'ods_ord_ticket_rt.ticket_status', 'ods.ods_ord_ticket_rt.ticket_status'),
         ('issue_time', 'STRING', '时间', '出票时间', 'ods_ord_ticket_rt.create_time', 'ods.ods_ord_ticket_rt.create_time'),
         ('travel_date', 'STRING', '分区', '变更日，格式 YYYYMMDD（分区字段）：当天有变更的票都在当天分区', 'DATE_FORMAT(update_time)', 'ods.ods_ord_ticket_rt.update_time'),
         ('event_time', 'STRING', 'ETL', '处理时间', 'PROCTIME()', '')]
t('DWD（实时）', 'dwd.dwd_ord_ticket_rt', '实时票明细（今日出票 / 变更）', '1行=1张票（ticket_no）× 变更日', '实时（后缀待定）', 'StarRocks 按 travel_date 日分区，只保留今日 + 昨日',
  'ods_ord_ticket_rt + lookup 业务库 t_order / dim_prd_sku_zip', '按票分摊权重、产品 / 票种维度',
  'ods_ord_ticket_rt、dim_prd_sku_zip', 'dwd_fin_merchant_order_fund_rt',
  RT_NOTE + '；只服务财务报表今日段：离线 dwd_ord_ticket_di 是 T+1，今天新出的票只能从这里拿；字段与离线票明细同名', TK_RT)
t('DWD（实时）', 'dwd.dwd_fin_refund_payment_rt', '实时退款明细（按支付记录）', '1行=1条退款明细', '实时（后缀待定）', 'StarRocks 按 travel_date 分区',
  'ods_ord_refund_detail_rt + lookup dwd_fin_payment_rt / dwd_ord_refund_rt', '度量：refund_amt', 'ods_ord_refund_detail_rt、dwd_fin_payment_rt、dwd_ord_refund_rt', 'dwd_fin_merchant_order_fund_rt',
  RT_NOTE + '；字段与离线 dwd_fin_refund_payment_di 一致', '@copy:dwd.dwd_fin_refund_payment_di')
t('DWD（实时）', 'dwd.dwd_fin_merchant_order_fund_rt', '商户订单资金明细（服务表：今日实时 + 历史 T+1 覆盖）', '1行=1个本方商户 × 1张票 × 1个资金动作', '实时（后缀待定）', 'StarRocks 按 travel_date 日分区：今日分区实时每分钟重算覆盖；历史分区由离线 T+1 同步覆盖（与离线同样长期保留）',
  'dwd_fin_payment_rt + dwd_fin_refund_payment_rt + dwd_fin_frozen_rt + dwd_ord_ticket_rt / dwd_ord_order_rt / dwd_ord_refund_ticket_rt（源表留昨日 + 今日）+ 实时回找表 dwd_fin_payment_hist_f / dwd_ord_ticket_hist_f / dwd_ord_order_group_hist_f / dwd_ord_refund_ticket_hist_f（截至 T-1 的历史，StarRocks 内表）', '同离线 dwd_fin_merchant_order_fund_di',
  'dwd_fin_payment_rt、dwd_fin_refund_payment_rt、dwd_fin_frozen_rt、dwd_ord_order_rt、dwd_ord_ticket_rt、dwd_ord_refund_ticket_rt、dwd_fin_payment_hist_f、dwd_ord_ticket_hist_f、dwd_ord_order_group_hist_f、dwd_ord_refund_ticket_hist_f、dim_fin_report_rule_f、dim_fin_settle_timing_df',
  '报表服务（预收 / 预付 / 确认收入 / 确认成本：汇总、下钻、明细页直接查本表）',
  RT_NOTE + '；与离线同一套 SQL 逻辑、同一表结构（7.3 明细与汇总同规则）：StarRocks 定时任务每分钟只重算今日并覆盖今日分区；T+1 离线 dwd_fin_merchant_order_fund_di 跑完后同步覆盖该日分区。明细页与下钻只查本表', '@copy:dwd.dwd_fin_merchant_order_fund_di')
t('DWD（实时）', 'dwd.dwd_fin_balance_detail_rt', '商户余额明细（服务表：今日实时 + 历史 T+1 覆盖）', '1行=1个本方账户的 1 条资金流水', '实时（后缀待定）', 'StarRocks 按 travel_date 日分区：今日分区实时每分钟重算覆盖；历史分区由离线 T+1 同步覆盖（与离线同样长期保留）',
  'ods_fin_fund_flow_rt + lookup dim_fin_account_df / dim_fin_report_rule_f / dwd_fin_frozen_rt / dwd_fin_payment_rt', '同离线 dwd_fin_balance_detail_di',
  'ods_fin_fund_flow_rt、dim_fin_account_df、dim_fin_report_rule_f、dwd_fin_frozen_rt、dwd_fin_payment_rt', '报表服务（余额 / 费用收支 / 待归类：汇总、下钻、明细页直接查本表）',
  RT_NOTE + '；实时只写今日新增流水；T+1 离线 dwd_fin_balance_detail_di 跑完后同步覆盖该日分区。余额 / 费用收支报表的汇总、明细页与下钻都只查本表', '@copy:dwd.dwd_fin_balance_detail_di')

RFT_RT = [('refund_no', 'STRING', '主键', '退款单号', 'ods_ord_refund_order_rt.refund_no', 'ods.ods_ord_refund_order_rt.refund_no'),
          ('ticket_no', 'STRING', '主键', '被退的票号：refund_items[*].ticketNos[*] 展开，一行一张票', 'ods_ord_refund_order_rt.refund_items', 'ods.ods_ord_refund_order_rt.refund_items'),
          ('order_group_no', 'STRING', '外键', '归属聚合单号', 'ods_ord_refund_order_rt.order_group_no', 'ods.ods_ord_refund_order_rt.order_group_no'),
          ('order_no', 'STRING', '外键', '子单号：refund_items[*].orderNo', 'ods_ord_refund_order_rt.refund_items', 'ods.ods_ord_refund_order_rt.refund_items'),
          ('refund_type', 'STRING', '状态类型', '退款类型：ORDER_REFUND-订单退款（进报表），其余（售后补偿等）本期不纳入', 'ods_ord_refund_order_rt.refund_type', 'ods.ods_ord_refund_order_rt.refund_type'),
          ('refund_status', 'STRING', '状态类型', '退款单状态', 'ods_ord_refund_order_rt.refund_status', 'ods.ods_ord_refund_order_rt.refund_status'),
          ('refund_amt', 'DECIMAL(18,6)', '度量', '本票分摊退款金额（元）= 该子单退款金额（分）÷ 票数 ÷ 100（与离线同口径）', 'refund_items[*].amount / SIZE(ticketNos) / 100', 'ods.ods_ord_refund_order_rt.refund_items'),
          ('apply_time', 'STRING', '时间', '退款申请时间', 'ods_ord_refund_order_rt.create_time', 'ods.ods_ord_refund_order_rt.create_time'),
          ('tenant_id', 'BIGINT', '外键', '租户ID（分库维度）', 'ods_ord_refund_order_rt.tenant_id', 'ods.ods_ord_refund_order_rt.tenant_id'),
          ('travel_date', 'STRING', '分区', '变更日，格式 YYYYMMDD（分区字段）：当天有变更的退款单都在当天分区', 'DATE_FORMAT(update_time)', 'ods.ods_ord_refund_order_rt.update_time'),
          ('event_time', 'STRING', 'ETL', '处理时间', 'PROCTIME()', '')]
t('DWD（实时）', 'dwd.dwd_ord_refund_ticket_rt', '实时退款票明细（今日发起 / 变更的退款单拆票）', '1行=1个退款单里的1张票 × 变更日', '实时（后缀待定）', 'StarRocks 按 travel_date 日分区，只保留今日 + 昨日',
  'ods_ord_refund_order_rt（refund_items 展开到票）', '度量：refund_amt',
  'ods_ord_refund_order_rt', 'dwd_fin_merchant_order_fund_rt',
  RT_NOTE + '；只服务财务报表今日段：离线 dwd_ord_refund_ticket_di 是 T+1，今天发起、今天退完的退款单只能从这里找到被退的票；字段与离线退款票明细同名同口径', RFT_RT)

# ---- 实时回找表：实时订单资金每分钟要回找的历史（支付 / 票 / 聚合单 / 退款票），T+1 从离线同步成 StarRocks 内表，每个单号只留一行
# 为什么：实时任务原来每分钟经 hive_catalog 扫 Hive 近 400 天分区——每次都访问 HMS + HDFS、不进 StarRocks 缓存、没有统计信息，
#        延迟和稳定性跟着 Hive 走，Hive 抖动实时就断。实时只需要「这个单号最新长什么样」：按主键 upsert 后每键一行，比整段历史分区小一个量级，全在本地。
# 衔接：回找表截至 T-1（离线跑完才同步），实时源表保留昨日 + 今日，两者合起来覆盖到此刻；同步晚一天也不丢数（昨日仍在实时源表里）
# (表, 中文名, 来源离线表, 主键, 列, 合并方式, 用途)；LATEST = 按分区日期取最新一版（与离线「按单号取最新一版」一致），MAX = 各列取最大（与离线 GROUP BY + MAX 一致）
RT_HIST = [('dwd_fin_payment_hist_f', '实时回找 · 历史支付（每单最新一版）', 'dwd_fin_payment_di', ['payment_no'],
            ['order_group_no', 'ticket_no', 'pay_direction_type', 'pay_method_type', 'pay_amt', 'pay_time', 'pay_status', 'payee_tenant_id', 'payer_tenant_id'], 'LATEST',
            '今日退款回找原支付；今日核销 / 支付即结算回找两侧支付（卖出 / 买入单价、支付方式、付款方 / 收款方）'),
           ('dwd_ord_ticket_hist_f', '实时回找 · 历史票（每票最新一版）', 'dwd_ord_ticket_di', ['ticket_no'],
            ['order_no', 'order_group_no', 'spu_id', 'sku_id', 'unit_price_amt'], 'LATEST', '按票分摊权重（聚合单内单价占比）；产品 / 票种 / 关联订单号'),
           ('dwd_ord_order_group_hist_f', '实时回找 · 历史聚合单（每单最新一版）', 'dwd_ord_order_group_di', ['order_group_no'],
            ['channel_type', 'operator_type', 'operator_id'], 'LATEST', '下单渠道、售票员'),
           ('dwd_ord_refund_ticket_hist_f', '实时回找 · 历史退款票', 'dwd_ord_refund_ticket_di', ['refund_no', 'ticket_no'],
            ['refund_type'], 'MAX', '今日完成的退款回找被退的票（退款单可能几天前发起）；金额取退款明细，这里只要票清单')]
HIST_KEEP = 400   # 与离线回看窗口一致（票有效期上限）
for _h, _cn, _src, _k, _c, _m, _use in RT_HIST:
    t('DWD', f'dwd.{_h}', _cn, f"1行=1个{'、'.join(_k)}（{'最新一版' if _m == 'LATEST' else '各列取最大'}）", '不分区全量（_f）· StarRocks 主键表',
      f'无分区（主键 {" + ".join(_k)}；每日按主键 upsert，删掉最新一版早于 {HIST_KEEP} 天的键）',
      f'{_src}（Hive 离线，T+1 质检通过后按当日分区 upsert）', '、'.join(_k) + ' → ' + '、'.join(_c),
      _src, 'dwd_fin_merchant_order_fund_rt',
      f'只给实时订单资金明细每分钟回找历史用（{_use}），报表服务不查；不是离线明细的副本：只留实时用到的列、每个单号一行。'
      f'实时任务因此不再经 hive_catalog 读 Hive 外表', f'@hist:dwd.{_src}|' + ','.join(_k + _c))

# ---- 报表视图（对外入口）：每张报表一个只读视图，分析 / BI 只授视图权限，不直接碰 DWD 服务表
# 视图不落数据、不进调度；口径与报表服务同一份：订单报表固定 report_code，列名取列定义表；余额取本方账本全部流水。
# (视图, 中文名, 报表, 侧, 票数列)；侧决定带哪些订单维度（收侧：付款方 / 卖出单价 / 收款支付方式；付侧：收款方 / 买入单价 / 付款支付方式）
VIEW_SIDE = {'收侧': ['spu_id', 'sku_id', 'channel_type', 'seller_staff_id', 'sale_point_code', 'payer_tenant_id', 'payer_type', 'sale_unit_price_amt', 'receive_pay_method_type'],
             '付侧': ['spu_id', 'sku_id', 'channel_type', 'seller_staff_id', 'sale_point_code', 'payee_tenant_id', 'payee_type', 'buy_unit_price_amt', 'pay_pay_method_type']}
ORDER_VIEWS = [('ads_fin_adv_receipt_detail_v', '预收报表明细视图', 'ADV_RECEIPT', '收侧', 'ticket_net_qty'),
               ('ads_fin_adv_payment_detail_v', '预付报表明细视图', 'ADV_PAYMENT', '付侧', 'ticket_net_qty'),
               ('ads_fin_revenue_detail_v', '确认收入报表明细视图', 'REVENUE', '收侧', 'confirm_ticket_qty'),
               ('ads_fin_cost_detail_v', '确认成本报表明细视图', 'COST', '付侧', 'confirm_ticket_qty')]
VIEW_NAMES = {'spu_id': ('spu_name', '产品名称', 'dim.dim_prd_spu_zip', 'spu_id', 'spu_name'),
              'sku_id': ('sku_name', '票种名称', 'dim.dim_prd_sku_zip', 'sku_id', 'sku_name'),
              'seller_staff_id': ('seller_staff_name', '售票员姓名', 'dim.dim_sup_staff_zip', 'staff_id', 'staff_name'),
              'payer_tenant_id': ('payer_tenant_name', '付款方名称（散客为空）', 'dim.dim_sup_tenant_zip', 'tenant_id', 'tenant_name'),
              'payee_tenant_id': ('payee_tenant_name', '收款方名称（自营为空）', 'dim.dim_sup_tenant_zip', 'tenant_id', 'tenant_name'),
              'merchant_tenant_id': ('merchant_tenant_name', '本方商户名称', 'dim.dim_sup_tenant_zip', 'tenant_id', 'tenant_name'),
              'counterparty_tenant_id': ('counterparty_tenant_name', '对方商户名称（银行 / 平台 / 散客为空）', 'dim.dim_sup_tenant_zip', 'tenant_id', 'tenant_name')}
_FF = {f[0]: f for f in FACT_FIELDS + DIM_FIELDS + ADJ_FIELDS + [ADJ_PART] + TD}


def _vf(name, src, cn=None, cat=None):
    """视图字段：取服务表同名字段的类型 / 注释，上游字段 = 服务表.字段"""
    f = _FF[name]
    return (name, f[1], cat or f[2], cn or f[3], f'{src}.{name}', f'{src}.{name}')


def _vn(idcol):
    """名称列：ID 列对应维表服务副本的名称（取最近就绪分区的当前版本）"""
    k = VIEW_NAMES[idcol]
    return (k[0], 'STRING', '维度属性', f'{k[1]}：{k[2]} 最近就绪分区的当前版本', f'LEFT JOIN {k[2]} 取 {k[4]}', f'{k[2]}.{k[4]}')


for _v, _cn, _rc, _side, _q in ORDER_VIEWS:
    _src = 'dwd.dwd_fin_merchant_order_fund_rt'
    _fs = [_vf('travel_date', _src, cat='时间', cn='数据日期 yyyyMMdd（= 资金动作发生日；调整行 = 过账日）'), _vf('event_time', _src),
           _vf('merchant_tenant_id', _src), _vn('merchant_tenant_id'),
           ('report_column_name', 'STRING', '维度属性', '报表列（界面列名）：本行金额落在报表的哪一列，取自报表列定义表（期间列）',
            'dim_fin_report_column_f.column_name（按 report_code + measure_code）', 'dim.dim_fin_report_column_f.column_name'),
           _vf('measure_code', _src), _vf('fee_type_name', _src),
           _vf('balance_effect_amt', _src, cn='金额（元，带符号）：本行对本报表的影响，按报表列汇总即报表数（本期退 / 转实收为负）'),
           _vf(_q, _src), _vf('source_no', _src), _vf('order_group_no', _src), _vf('order_no', _src), _vf('ticket_no', _src)]
    for _d in VIEW_SIDE[_side]:
        _fs += [_vf(_d, _src)] + ([_vn(_d)] if _d in VIEW_NAMES else [])
    _fs += [_vf('settle_timing_type', _src),
            _vf('adjust_batch_no', _src, cat='退化维度', cn="调整批次号：'NONE' = 正常资金动作；其余 = 关账后重述过账的以前期间调整（按 travel_date 汇总已含调整）"),
            _vf('orig_travel_date', _src)]
    t('ADS', f'ads.{_v}', _cn, '1行=1个本方商户 × 1张票 × 1个资金动作（同订单资金明细服务表，固定 report_code = ' + _rc + '）', '视图（不落数据）', '无（视图；过滤 travel_date 走服务表分区裁剪）',
      _src + ' + dim_fin_report_column_f（列名）+ 维表服务副本（名称）', f'报表 {_rc} 的明细；按 report_column_name 汇总 = 报表各期间列',
      'dwd_fin_merchant_order_fund_rt、dim_fin_report_column_f、dim_opr_data_ready_f、dim_sup_tenant_zip、dim_prd_spu_zip、dim_prd_sku_zip、dim_sup_staff_zip', '分析 / BI（只授本视图）',
      '对外入口：分析只授视图、不授 DWD 服务表；与报表服务同一份数据、同一归属规则与列定义，查询时按 travel_date 过滤即走分区裁剪。'
      '期初 / 期末（时点值）不在明细视图里：取报表服务，或在途快照 + 本视图累计', _fs)
_src = 'dwd.dwd_fin_balance_detail_rt'
t('ADS', 'ads.ads_fin_balance_detail_v', '余额报表明细视图', '1行=1个本方账户的 1 条资金流水（同资金流水明细服务表，只取商户 / 分销商账本）', '视图（不落数据）', '无（视图；过滤 travel_date 走服务表分区裁剪）',
  _src + ' + 维表服务副本（名称）', '余额报表的明细：资金流入 / 流出按列定义（全部流水按方向）；费用收支、待归类流水也在其中（report_code 区分）',
  'dwd_fin_balance_detail_rt、dim_opr_data_ready_f、dim_sup_tenant_zip', '分析 / BI（只授本视图）',
  '对外入口：余额报表范围 = 本方账本全部流水（含冻结 / 下单收款等不进其他报表的流水，余额才能连续）；费用收支报表 = report_code = EXPENSE 的行；待归类 = UNCLASSIFIED。期初 / 期末取报表服务或账户余额快照 + 本视图累计', [
      ('travel_date', 'STRING', '时间', '数据日期 yyyyMMdd（= 流水发生日）', f'{_src}.travel_date', f'{_src}.travel_date'),
      ('flow_time', 'STRING', '时间', '交易时间', f'{_src}.flow_time', f'{_src}.flow_time'),
      ('merchant_tenant_id', 'BIGINT', '外键', '本方商户租户ID', f'{_src}.merchant_tenant_id', f'{_src}.merchant_tenant_id'),
      ('merchant_tenant_name', 'STRING', '维度属性', '本方商户名称：dim.dim_sup_tenant_zip 最近就绪分区的当前版本', 'LEFT JOIN dim.dim_sup_tenant_zip.tenant_name', 'dim.dim_sup_tenant_zip.tenant_name'),
      ('account_no', 'STRING', '外键', '所属账本', f'{_src}.account_no', f'{_src}.account_no'),
      ('flow_type', 'STRING', '状态类型', '流水类型：RECHARGE / WITHDRAW / FEE / RESOURCE / FREEZE / UNFREEZE / PAYMENT / REFUND / TRANSFER_OUT / TRANSFER_IN（业务库枚举；费用收支报表的「费用项」）', f'{_src}.flow_type', f'{_src}.flow_type'),
      ('report_code', 'STRING', '状态类型', '归属：BALANCE-仅余额，EXPENSE-费用收支，NONE-不进其他报表（只影响余额），UNCLASSIFIED-待归类', f'{_src}.report_code', f'{_src}.report_code'),
      ('measure_code', 'STRING', '状态类型', '归属列编码：RECHARGE-充值，DEDUCT-扣款，WITHDRAW-提现，SETTLE-结算，INCOME / EXPENSE-费用收入 / 支出，其余见归属规则', f'{_src}.measure_code', f'{_src}.measure_code'),
      ('fee_type_name', 'STRING', '维度属性', '费用类型（界面显示）', f'{_src}.fee_type_name', f'{_src}.fee_type_name'),
      ('direction_name', 'STRING', '维度属性', '收支方向：流入 / 支出', f'{_src}.direction_name', f'{_src}.direction_name'),
      ('change_amt', 'DECIMAL(18,6)', '度量', '变动金额（元，带符号：正 = 流入，负 = 流出）', f'{_src}.change_amt', f'{_src}.change_amt'),
      ('balance_in_amt', 'DECIMAL(18,6)', '度量', '资金流入（元）：change_amt > 0 的部分（= 余额报表「资金流入」列定义：全部流水只取流入）', 'IF(change_amt > 0, change_amt, 0)', f'{_src}.change_amt'),
      ('balance_out_amt', 'DECIMAL(18,6)', '度量', '资金流出（元，正数）：change_amt < 0 的部分取正（= 余额报表「资金流出」列定义）', 'IF(change_amt < 0, −change_amt, 0)', f'{_src}.change_amt'),
      ('balance_after_amt', 'DECIMAL(18,6)', '度量', '余额（快照值）：本笔之后的账户可用余额（元）', f'{_src}.balance_after_amt', f'{_src}.balance_after_amt'),
      ('counterparty_tenant_id', 'BIGINT', '外键', '对方商户（银行 / 平台 / 本方 / 散客为 0）', f'{_src}.counterparty_tenant_id', f'{_src}.counterparty_tenant_id'),
      ('counterparty_type', 'STRING', '状态类型', '对方类型：DISTRIBUTOR / SUPPLIER / CUSTOMER / BANK / PLATFORM / SELF', f'{_src}.counterparty_type', f'{_src}.counterparty_type'),
      ('counterparty_tenant_name', 'STRING', '维度属性', '对方商户名称：dim.dim_sup_tenant_zip 最近就绪分区的当前版本（银行 / 平台 / 散客为空）', 'LEFT JOIN dim.dim_sup_tenant_zip.tenant_name', 'dim.dim_sup_tenant_zip.tenant_name'),
      ('flow_no', 'STRING', '主键', '业务流水号', f'{_src}.flow_no', f'{_src}.flow_no'),
      ('biz_order_no', 'STRING', '退化维度', '业务订单号', f'{_src}.biz_order_no', f'{_src}.biz_order_no'),
      ('related_no', 'STRING', '退化维度', '关联订单号', f'{_src}.related_no', f'{_src}.related_no')])

# ---------------------------------------------------------------- 归属规则（5.2 归属表、5.4 费用项映射）
# (编码, 来源, 流水类型, 费用项, 方向, 冻结事件, 报表, 列, 费用类型, 符号, 说明, 确认状态)
RULES = [
    ('FR01', 'PAYMENT', '', '', 'IN', '', 'ADV_RECEIPT', 'RECEIVE', '付款', 1, '下级下单支付（本方为收款方）→ 预收 +（5.2-1）；含授信，授信是支付方式的一种（3.1）', 'CONFIRMED'),
    ('FR02', 'PAYMENT', '', '', 'OUT', '', 'ADV_PAYMENT', 'PAY', '付款', 1, '向上级采购付款 → 预付 +（5.2-4）', 'CONFIRMED'),
    ('FR03', 'REFUND', '', '', 'IN', '', 'ADV_RECEIPT', 'REFUND', '退款', -1, '履约前退款，本方退给下级 → 预收 −（5.2-3）', 'CONFIRMED'),
    ('FR04', 'REFUND', '', '', 'OUT', '', 'ADV_PAYMENT', 'RETURN', '退款', -1, '上级退回 → 预付 −（5.2-6），与 FR03 成对', 'CONFIRMED'),
    ('FR05', 'VERIFY', '', '', 'IN', 'VERIFY', 'ADV_RECEIPT', 'TO_REVENUE', '结算', -1, '核销（收侧）→ 预收 −（5.2-2）', 'CONFIRMED'),
    ('FR06', 'VERIFY', '', '', 'IN', 'VERIFY', 'REVENUE', 'CONFIRM', '结算', 1, '核销（收侧）→ 确认收入 +（5.2-2）', 'CONFIRMED'),
    ('FR07', 'VERIFY', '', '', 'OUT', 'VERIFY', 'ADV_PAYMENT', 'TO_COST', '结算', -1, '核销（付侧）→ 预付 −（5.2-5）', 'CONFIRMED'),
    ('FR08', 'VERIFY', '', '', 'OUT', 'VERIFY', 'COST', 'CONFIRM', '结算', 1, '核销（付侧）→ 确认成本 +（5.2-5）', 'CONFIRMED'),
    ('FR09', 'PAY_SETTLE', '', '', 'IN', '', 'ADV_RECEIPT', 'TO_REVENUE', '结算', -1, '支付即结算：收款同时转实收，同一行收 +、转 −（5.8）', 'PENDING'),
    ('FR10', 'PAY_SETTLE', '', '', 'IN', '', 'REVENUE', 'CONFIRM', '结算', 1, '支付即结算：下单时确认收入（5.8）', 'PENDING'),
    ('FR11', 'PAY_SETTLE', '', '', 'OUT', '', 'ADV_PAYMENT', 'TO_COST', '结算', -1, '支付即结算：成本随收入同时确认（配比）', 'PENDING'),
    ('FR12', 'PAY_SETTLE', '', '', 'OUT', '', 'COST', 'CONFIRM', '结算', 1, '支付即结算：成本随收入同时确认（配比）', 'PENDING'),
    ('FR31', 'FUND_FLOW', 'FREEZE', '', '', '', 'NONE', 'FREEZE', '冻结', 0, '冻结：不进表（5.2-11）', 'CONFIRMED'),
    ('FR32', 'FUND_FLOW', 'UNFREEZE', '', '', 'REFUND', 'NONE', 'UNFREEZE', '解冻', 0, '解冻（退款释放）：不进表（5.2-12）', 'CONFIRMED'),
    ('FR33', 'FUND_FLOW', 'UNFREEZE', '', 'IN', 'VERIFY', 'BALANCE', 'SETTLE', '结算', 1, '解冻（核销触发，界面叫「结算」）：本方份额转入可用余额 → 余额流入（3.6、5.8）', 'CONFIRMED'),
    ('FR44', 'FUND_FLOW', 'UNFREEZE', '', 'OUT', 'VERIFY', 'BALANCE', 'SETTLE', '结算', -1, '解冻（核销触发，付侧）：付给上级的结算从可用余额流出（5.4「解冻（核销触发）· 付」；原型余额明细「结算 · 支出」，对方为供应商）', 'CONFIRMED'),
    ('FR34', 'FUND_FLOW', 'RECHARGE', '', 'IN', '', 'BALANCE', 'RECHARGE', '充值/扣款', 1, '充值：仅余额 +（5.2-9）', 'CONFIRMED'),
    ('FR35', 'FUND_FLOW', 'RECHARGE', '', 'OUT', '', 'BALANCE', 'DEDUCT', '充值/扣款', -1, '扣款：仅余额 −（5.4）', 'CONFIRMED'),
    ('FR36', 'FUND_FLOW', 'WITHDRAW', '', 'OUT', '', 'BALANCE', 'WITHDRAW', '提现', -1, '提现：仅余额 −（5.2-10）', 'CONFIRMED'),
    ('FR37', 'FUND_FLOW', 'FEE', '', 'OUT', '', 'EXPENSE', 'EXPENSE', '手续费', -1, '平台服务费 / 手续费：费用收支 · 支出（5.2-8）', 'CONFIRMED'),
    ('FR38', 'FUND_FLOW', 'FEE', '', 'IN', '', 'EXPENSE', 'INCOME', '手续费', 1, '手续费退回：费用收支 · 收入', 'PENDING'),
    ('FR39', 'FUND_FLOW', 'RESOURCE', '', 'OUT', '', 'EXPENSE', 'EXPENSE', '应用套餐购买', -1, '应用套餐购买：费用收支 · 支出，同时计入余额流出（5.2-7、5.4）', 'CONFIRMED'),
    ('FR40', 'FUND_FLOW', 'PAYMENT', '', '', '', 'NONE', 'PAYMENT', '付款', 0, '下单收款：订单报表取支付记录；核销即结算订单的收款与冻结 / 采购划付在可用余额上相抵，不进余额（支付即结算订单待结算时点字段补齐后改 BALANCE）', 'PENDING'),
    ('FR41', 'FUND_FLOW', 'REFUND', '', '', '', 'NONE', 'REFUND', '退款', 0, '订单退款：与退款释放、上级退回在可用余额上相抵，不进余额', 'PENDING'),
    ('FR42', 'FUND_FLOW', 'TRANSFER_OUT', '', '', '', 'NONE', 'TRANSFER_OUT', '付款', 0, '采购划付（下单时从本单收款中划出）：与收款相抵，不进余额；需求未定义此流水类型', 'PENDING'),
    ('FR43', 'FUND_FLOW', 'TRANSFER_IN', '', '', '', 'NONE', 'TRANSFER_IN', '付款', 0, '采购划入：同上；业务库注释未列此值，以实际数据为准', 'PENDING'),
]


SERVE = {'dwd.dwd_fin_merchant_order_fund_rt', 'dwd.dwd_fin_balance_detail_rt'}   # 报表服务直接查的明细服务表（与离线同结构）


def rule_rows():
    return ',\n        '.join("('" + "', '".join(str(x) for x in r[:9]) + f"', {r[9]}, '{r[10]}', '{r[11]}')" for r in RULES)


# ---------------------------------------------------------------- 加工逻辑
P = "travel_date = '${bizdate}'"
RT_D1 = "DATE_FORMAT(DATE_SUB(CURDATE(), INTERVAL 1 DAY), '%Y%m%d')"   # 实时源表（DWD 明细流）留昨日 + 今日：跨零点退款 / 核销要回找昨日支付
# 应用层（服务表）只处理今日：平时窗口 = 今日；零点后 10 分钟内窗口含昨日，把昨日最后一两分钟收尾（之后由离线 T+1 覆盖）
RT_START = "DATE_FORMAT(DATE_SUB(NOW(), INTERVAL 10 MINUTE), '%Y%m%d')"
RT_TODAY = "DATE_FORMAT(NOW(), '%Y%m%d')"
RT_PREV = "DATE_FORMAT(DATE_SUB(DATE_SUB(NOW(), INTERVAL 10 MINUTE), INTERVAL 1 DAY), '%Y%m%d')"   # 窗口首日前一天：余额起点
RT_NOW = "DATE_FORMAT(NOW(), '%Y-%m-%d %H:%i:%s')"                         # 与离线 etl_time 同格式


def cols_of(name):
    """离线表字段（含分区 travel_date、etl_time），实时服务表逐字段一致"""
    return next([f[0] for f in x['fields']] for x in T if x['name'] == name)


def rt_task(rt, di, body, last_select, why):
    """实时服务表：（① 建表由 sr_serve 按最终字典补在最前）② StarRocks 定时任务每分钟重算处理窗口、动态覆盖对应日分区；③ 离线 T+1 跑完后同步覆盖该日分区。
    body = WITH 子句（可空），last_select = 产出各列的最后一个 SELECT（列名与离线一致，顺序不限，外层按离线顺序取）"""
    cols = cols_of(di)
    sel = ',\n       '.join(cols)
    cte = (body.rstrip() + ',\n') if body.strip() else 'WITH '
    ind = '\n'.join('    ' + l if l else l for l in last_select.strip().rstrip(';').split('\n'))
    t1 = rt.split('.', 1)[1]
    return f"""-- ② 实时：每分钟重算处理窗口（今日；零点后 10 分钟内含昨日收尾），只覆盖结果里出现的 travel_date 分区
--    {why}
SUBMIT TASK {t1}_task
SCHEDULE EVERY (INTERVAL 1 MINUTE)
PROPERTIES ("session.dynamic_overwrite" = "true")   -- 动态覆盖：只替换本次结果涉及的日分区，历史分区不动（StarRocks ≥ 3.4；低版本改为按分区名覆盖）
AS
INSERT OVERWRITE {rt} (
       {sel}
)
{cte}res AS (   -- 结果列与离线 {di.split('.', 1)[1]} 同名同义
{ind}
)
SELECT {sel}   -- 按离线表字段顺序输出（两表结构完全一致）
FROM res;

-- ③ 离线 T+1 同步覆盖：离线 {di} 当日分区跑完且质检通过后执行（离线调度的下游节点）
--    覆盖前先做实时 / 离线对账（差异记日志告警，以离线为准），再整体替换该日分区；今日之后的实时重算从覆盖后的结果起算
SET dynamic_overwrite = true;
INSERT OVERWRITE {rt} (
       {sel}
)
SELECT {sel}
FROM hive_catalog.{di}
WHERE travel_date = '${{bizdate}}';
"""

Y = "DATE_FORMAT(DATE_SUB(TO_DATE('${bizdate}', 'yyyyMMdd'), 1), 'yyyyMMdd')"
W0 = "DATE_FORMAT(DATE_SUB(TO_DATE('${bizdate}', 'yyyyMMdd'), 400), 'yyyyMMdd')"
WIN = f"travel_date BETWEEN {W0} AND '${{bizdate}}'"   # 近 400 天且不晚于跑批日：重跑历史日期时不读到之后的版本，结果可复现


def hdr(name, cn, why, perf):
    L = ['-- ' + '=' * 96, f'-- {name}  {cn}', f'-- 依据：{SRC_DOC}', '-- 业务规则：'] + [f'--   · {x}' for x in why] + ['-- 性能：'] + [f'--   · {x}' for x in perf] + ['-- ' + '=' * 96]
    return '\n'.join(L) + '\n'


ETL = {}
# 逐行手写注释的加工逻辑：构建时不再自动补字段名注释、不拆行、不补结构注释（自动注释只会写「过滤条件」这类空话，甚至写错）
HAND = {'dwd_fin_merchant_order_fund_di', 'dwd_fin_merchant_order_fund_rt'}
ETL['dim_fin_report_rule_f'] = ('hive', hdr('dim.dim_fin_report_rule_f', '财务报表归属规则',
    ['规则表人工维护，改归属只改这里，不发版（7.4）', '资金流水未命中规则的进「待归类」，不得默认归类（5.5）', '同一费用项在不同方向下归入不同的表，方向是判定的必要条件（5.4）',
     'confirm_status=PENDING 的规则依赖研发确认：结算时点字段、采购划付（TRANSFER_OUT/IN）'], ['码表，几十行，下游 BROADCAST']) + f"""
INSERT OVERWRITE TABLE dim.dim_fin_report_rule_f
SELECT rule_code, source_type, flow_type, fee_item_code, direction_type, frozen_event_type, report_code, measure_code, fee_type_name, sign_qty, rule_desc, confirm_status,
       {NOW} AS etl_time
FROM VALUES
        {rule_rows()}
    AS v(rule_code, source_type, flow_type, fee_item_code, direction_type, frozen_event_type, report_code, measure_code, fee_type_name, sign_qty, rule_desc, confirm_status);
""")
_COLV = ',\n        '.join(f"('{r[0]}', '{r[1]}', '{r[4]}', '{r[2]}', '{r[3]}', '{r[7]}', {r[5]}, '{r[6]}')" for r in REPORT_COLS)
ETL['dim_fin_report_column_f'] = ('hive', hdr('dim.dim_fin_report_column_f', '财务报表列定义',
    ['人工维护，改列名 / 列顺序 / 某个归属列编码归哪一列只改这里，不发版（7.4）',
     '订单报表：列值 = 所含 measure_code 的 balance_effect_amt 合计，符号由归属规则 sign_qty 决定，本表不另设正负号（避免两处口径打架）',
     '资金报表：列值 = 所含 measure_code 的资金流水 change_amt，按 direction_type 只取流入 / 只取流出（取正）；* = 报表范围内全部流水',
     '每个订单报表的每个归属列编码必须恰好挂在一个启用的期间列上（质检阻断）：漏挂则「期初 + 各列 ≠ 期末」，重复挂则重复计数'],
    ['码表，几十行；报表服务按报表取一次、按版本缓存']) + f"""
INSERT OVERWRITE TABLE dim.dim_fin_report_column_f
SELECT report_code, column_code, measure_code, column_name, column_type, direction_type, sort_no, column_desc,
       'ACTIVE' AS column_status,
       {NOW} AS etl_time
FROM VALUES
        {_COLV}
    AS v(report_code, column_code, measure_code, column_name, column_type, direction_type, sort_no, column_desc);
""")
ETL['dim_fin_settle_timing_df'] = ('hive', hdr('dim.dim_fin_settle_timing_df', '结算时点配置',
    ['结算时点配在支付方式上，由商户配置决定，不预设映射（5.8）', '业务库暂无该字段：补齐前全部取 VERIFY（核销即结算）'], ['全量小表']) + f"""
INSERT OVERWRITE TABLE dim.dim_fin_settle_timing_df PARTITION (travel_date = '${{bizdate}}')
SELECT
    c.tenant_id,
    m.pay_method_type,
    'VERIFY'                                                         AS settle_timing_type,     -- 待确认：业务库补 settle_timing 后改为 COALESCE(c.settle_timing, 'VERIFY')
    CAST(c.create_time AS STRING)                                    AS valid_start_time,       -- 待确认：业务库无「生效时间」字段，暂取该商户收款配置的最早创建时间；补 settle_timing 后改为该字段的变更时间
    {NOW} AS etl_time
FROM (SELECT tenant_id, MIN(create_time) AS create_time FROM ods.ods_fin_merchant_payment_config_df WHERE {P} GROUP BY tenant_id) c
CROSS JOIN (SELECT pay_method_type FROM VALUES ('BALANCE'), ('WECHAT'), ('ALIPAY'), ('CREDIT'), ('OFFLINE'), ('ZERO_FEE') AS v(pay_method_type)) m;
""")

_RT = ', '.join(f"'{x[0]}'" for x in READY_TABLES)
_DIM_TB = ', '.join(f"'dim.{d}'" for d in READY_DIMS)
_KEEP_TB = ", ".join(["'dws.dws_fin_merchant_unsettled_df'", "'dws.dws_fin_account_balance_df'"] + [f"'dim.{d}'" for d in READY_DIMS])
_KEEP_N = '\n        UNION ALL\n        '.join(f"SELECT 'dim.{d}' AS table_name, {n} AS keep_qty" for d, k, _, n, _ in SR_DIMS if k != 'f')
ETL['dim_opr_data_ready_f'] = ('starrocks', hdr('dim.dim_opr_data_ready_f', '数据就绪登记',
    ['一张表的一天只有「质检通过 + 同步完成」才登记 READY；报表服务只用 READY 的日期，不读半成品分区',
     '重跑 / 补数：先把该表（及自依赖的下游快照）从重跑起始日起标 STALE，重跑完逐日重新登记 READY；期间报表自动退回更早的 READY 快照并回放明细，结果不缺不错',
     '快照保留（近 62 天日快照 + 每月末）、维表服务副本保留（最近 N 个就绪分区）：先摘登记，次日再删分区——删分区时已没有查询会选到它',
     '登记不读业务表：行数、质检规则数、批次号都由调度从上游节点回传'],
    ['主键表，按（表, 日期）点查 / 取 MAX，几千行；报表服务每次查询 1～4 条前置查询，均走主键前缀']) + f"""
-- ① 登记：每张表每天一次（节点 ready.<表>），上游 = 该表的同步节点 sync.<表>（服务表 / 快照 / 维表服务副本）；主键表，同主键再登记即覆盖
INSERT INTO dim.dim_opr_data_ready_f (table_name, biz_date, ready_status, row_qty, dq_rule_qty, version_no, batch_no, source_table_name, publish_time, etl_time)
SELECT '${{table_name}}'                    AS table_name,
       '${{bizdate}}'                       AS biz_date,
       'READY'                            AS ready_status,
       ${{row_qty}}                         AS row_qty,             -- 同步任务回传的写入行数
       ${{dq_rule_qty}}                     AS dq_rule_qty,         -- 质检节点回传的通过规则数
       COALESCE(MAX(r.version_no), 0) + 1 AS version_no,          -- 重跑过则 > 1
       '${{batch_no}}'                      AS batch_no,
       '${{source_table_name}}'             AS source_table_name,
       DATE_FORMAT(NOW(), '%Y-%m-%d %H:%i:%s') AS publish_time,
       DATE_FORMAT(NOW(), '%Y-%m-%d %H:%i:%s') AS etl_time
FROM (SELECT 1 AS one) d
LEFT JOIN dim.dim_opr_data_ready_f r
       ON r.table_name = '${{table_name}}' AND r.biz_date = '${{bizdate}}';

-- ② 重跑 / 补数前：该表及其自依赖下游（在途快照、账户余额快照按 T-1 递推）从重跑起始日起全部标 STALE；重跑完成后由 ① 逐日改回 READY
UPDATE dim.dim_opr_data_ready_f
SET ready_status = 'STALE',
    publish_time = DATE_FORMAT(NOW(), '%Y-%m-%d %H:%i:%s'),
    etl_time = DATE_FORMAT(NOW(), '%Y-%m-%d %H:%i:%s')
WHERE table_name IN (${{rerun_tables}})   -- 调度传入：重跑的表 + 下游快照，如 'dwd.dwd_fin_merchant_order_fund_rt', 'dws.dws_fin_merchant_unsettled_df'
  AND biz_date >= '${{rerun_from}}';

-- ③ 删分区（保留任务第一步，先于 ④ ⑤ 执行）：列出「已没有登记、且早于该表最近登记日」的分区，调度逐行执行 ALTER TABLE <表> DROP PARTITION <分区>
--    摘登记（④ ⑤）与删分区错开一天：今天摘掉登记的分区明天才删，此前已取到该日期的查询仍能读完
--    不删：仍有登记的（READY / STALE 重跑中）；晚于最近登记日的（今天刚同步、还没登记）
SELECT p.DB_NAME, p.TABLE_NAME, p.PARTITION_NAME                       -- StarRocks 自动分区命名：p + travel_date
FROM information_schema.partitions_meta p                              -- 分区元数据（StarRocks ≥ 3.1）
JOIN (
    SELECT table_name, MAX(biz_date) AS last_date                      -- 该表最近登记日
    FROM dim.dim_opr_data_ready_f
    WHERE table_name IN ({_KEEP_TB})
    GROUP BY table_name
) k
  ON k.table_name = CONCAT(p.DB_NAME, '.', p.TABLE_NAME)
LEFT JOIN dim.dim_opr_data_ready_f r
       ON r.table_name = k.table_name AND CONCAT('p', r.biz_date) = p.PARTITION_NAME
WHERE r.biz_date IS NULL                                               -- 已没有登记
  AND p.PARTITION_NAME < CONCAT('p', k.last_date);

-- ④ 快照保留：近 62 天日快照 + 每月末日快照（月末取日期维度表），其余摘登记；分区由次日 ③ 删除
DELETE FROM dim.dim_opr_data_ready_f   -- 摘登记：到期的日快照
WHERE table_name IN ('dws.dws_fin_merchant_unsettled_df', 'dws.dws_fin_account_balance_df')
  AND biz_date < DATE_FORMAT(DATE_SUB(STR_TO_DATE('${{bizdate}}', '%Y%m%d'), INTERVAL 62 DAY), '%Y%m%d')
  AND biz_date NOT IN (
      SELECT MAX(date_no)                  -- 每月最后一天
      FROM dim.dim_opr_date_f
      GROUP BY month_start_date
  );

-- ⑤ 维表服务副本保留：每张表只留最近 N 个 READY 分区（按就绪个数，不按日历天数：维表断更几天，最后一个可用分区也不会被删），更早的登记（含 STALE）摘掉；分区由次日 ③ 删除
--    N：名称类 3 个（当日同步有误时标 STALE，报表自动退回上一个分区）；结算时点 401 个（实时订单资金按收款当天的配置回看近 400 天）
DELETE FROM dim.dim_opr_data_ready_f   -- 摘登记：超出保留个数的维表分区
USING (   -- 每张维表的保留起点
    SELECT r.table_name, MIN(r.biz_date) AS keep_from                  -- 第 N 个最近就绪日：早于它的登记摘掉
    FROM (
        SELECT table_name, biz_date, ROW_NUMBER() OVER (PARTITION BY table_name ORDER BY biz_date DESC) AS rn
        FROM dim.dim_opr_data_ready_f
        WHERE table_name IN ({_DIM_TB}) AND ready_status = 'READY'
    ) r
    JOIN (
        {_KEEP_N}
    ) n
      ON n.table_name = r.table_name
    WHERE r.rn <= n.keep_qty
    GROUP BY r.table_name
) k
WHERE dim_opr_data_ready_f.table_name = k.table_name
  AND dim_opr_data_ready_f.biz_date < k.keep_from;
""")


ETL['dim_fin_period_close_f'] = ('starrocks', hdr('dim.dim_fin_period_close_f', '会计期间关账',
    ['期间 = 日期维度表的自然月；顺序关账：上月未关不能关本月（关账检查）',
     '关账检查（gate 节点，阻断）：期间内每天受控表都已登记 READY、待归类流水清零、上期已关；通过后回传控制数',
     '关账后：补数守卫拒绝起始日落在已关期间的重跑；同步不覆盖已关日期；更正只能走重述（调整行过账到当期）',
     '反关账：只能反关最近一个已关期间，须审批（原因写 reopen_reason_desc），处理完重新关账（version_no + 1）'],
    ['主键表，每月 4 行；报表服务前置查询按 close_status 取 MAX(period_end_date)']) + f"""
-- ① 开期（月度关账工作流第一步）：为待关期间登记受控表；已登记的不动（主键表 INSERT 会覆盖，所以只插缺的）
INSERT INTO dim.dim_fin_period_close_f (period_code, table_name, period_start_date, period_end_date, close_status, row_qty, control_amt,
                                        close_time, close_batch_no, reopen_reason_desc, version_no, etl_time)
SELECT p.period_code,
       t.table_name,
       p.period_start_date,
       p.period_end_date,
       'OPEN'                                    AS close_status,
       0                                         AS row_qty,
       0                                         AS control_amt,
       NULL                                      AS close_time,           -- 未关账为空
       NULL                                      AS close_batch_no,       -- 未关账为空
       NULL                                      AS reopen_reason_desc,   -- 未反关账为空
       0                                         AS version_no,
       DATE_FORMAT(NOW(), '%Y-%m-%d %H:%i:%s')   AS etl_time
FROM (
    SELECT '${{period_code}}' AS period_code, MIN(date_no) AS period_start_date, MAX(date_no) AS period_end_date   -- 期间首末日取日期维度表
    FROM dim.dim_opr_date_f
    WHERE REPLACE(LEFT(month_start_date, 7), '-', '') = '${{period_code}}'
) p
CROSS JOIN (
    {(chr(10) + '    UNION ALL' + chr(10) + '    ').join(f"SELECT '{x[0]}' AS table_name" for x in CLOSE_CTRL)}
) t
LEFT JOIN dim.dim_fin_period_close_f e
       ON e.period_code = p.period_code AND e.table_name = t.table_name
WHERE e.period_code IS NULL;

-- ② 关账（关账检查全部通过后，按受控表逐张执行）：写控制数，状态 → CLOSED
UPDATE dim.dim_fin_period_close_f
SET close_status = 'CLOSED',
    row_qty = ${{row_qty}},                 -- 关账检查节点回传
    control_amt = ${{control_amt}},         -- 关账检查节点回传
    close_time = DATE_FORMAT(NOW(), '%Y-%m-%d %H:%i:%s'),
    close_batch_no = '${{batch_no}}',
    version_no = version_no + 1,
    etl_time = DATE_FORMAT(NOW(), '%Y-%m-%d %H:%i:%s')
WHERE period_code = '${{period_code}}'
  AND table_name = '${{table_name}}'
  AND close_status IN ('OPEN', 'REOPENED');

-- ③ 反关账（审批后人工触发，不在调度里）：只能反关最近一个已关期间；之后允许补数，处理完重新走 ①②
UPDATE dim.dim_fin_period_close_f
SET close_status = 'REOPENED',
    reopen_reason_desc = '${{reopen_reason}}',   -- 审批单号 + 原因
    etl_time = DATE_FORMAT(NOW(), '%Y-%m-%d %H:%i:%s')
WHERE period_code = '${{period_code}}'
  AND close_status = 'CLOSED'
  AND period_code = (SELECT MAX(period_code) FROM dim.dim_fin_period_close_f WHERE close_status = 'CLOSED');
""")


def ADJ_SEL(hive):
    """正常资金动作的三列：原业务日期 = 发生日、行存在数 = 1；实时服务表另带调整批次号（离线是静态分区，不在 SELECT 里）"""
    if hive:
        return "'${bizdate}'                                                     AS orig_travel_date,\n    1                                                                AS adjust_row_qty,\n    "
    return ("DATE_FORMAT(r.event_time, '%Y%m%d')                              AS orig_travel_date,\n    1                                                                AS adjust_row_qty,\n"
            "    'NONE'                                                           AS adjust_batch_no,\n    ")


ADJ_MEAS = ('event_amt', 'balance_effect_amt', 'ticket_net_qty', 'confirm_ticket_qty')


def restate_sql(body, sel):
    """② 重述（关账后更正）：对一个已关账日期按现行口径重算，与「定版」（原明细 + 以前批次对该日的调整）逐行相减，差额作为调整行过账到当前未关账日期。
    同一份 CTE（同一套口径，生成器同源）；${bizdate} = 被更正的已关账日期，按日期从早到晚逐日执行（去重回查依赖前一日的结果）"""
    names = [f[0] for f in FACT_FIELDS]
    cols = ', '.join(names)
    keys = [n for n in names if n not in ADJ_MEAS]
    # 以前批次的调整行主键是 ADJ:重述单号:原主键:A/R/C，还原成原主键才能与重算逐行相抵
    fz_cols = cols.replace('fund_event_id', "IF(adjust_batch_no = 'NONE', fund_event_id, REGEXP_EXTRACT(fund_event_id, '^ADJ:[^:]+:(.*):[ARC]$', 1)) AS fund_event_id", 1)
    rc = sel.rstrip().rstrip(';').replace(f",\n    {NOW} AS etl_time", '')
    out = []
    for n in names:
        if n == 'fund_event_id':
            out.append(("CONCAT_WS(':', 'ADJ', '${restate_no}', u.fund_event_id, IF(SUM(u.s * u.n) > 0, 'A', IF(SUM(u.s * u.n) < 0, 'R', 'C'))) AS fund_event_id", '调整行主键：ADJ:重述单号:原主键:补记 A / 冲回 R / 改额 C'))
        elif n in ADJ_MEAS:
            out.append((f'SUM(u.s * u.{n}) AS {n}', '重算 − 定版（冲回为负）'))
        else:
            out.append((f'u.{n}', ''))
    out += [("'${bizdate}' AS orig_travel_date", '被更正的已关账日期'), ('SUM(u.s * u.n) AS adjust_row_qty', '+1 补记 / −1 冲回 / 0 改额'), (f'{NOW} AS etl_time', '')]
    out = [e + (',' if i < len(out) - 1 else '') + (f'   -- {c}' if c else '') for i, (e, c) in enumerate(out)]
    nz = ' OR '.join([f'SUM(u.s * u.{m}) <> 0' for m in ADJ_MEAS] + ['SUM(u.s * u.n) <> 0'])
    return f"""

-- ② 重述（关账后更正，按需触发，不在日调度里）：已关账日期的分区只读，口径 / 规则修正后对它的影响以调整行过账到当前未关账日期
--    参数：${{bizdate}} = 被更正的已关账日期（同一重述单按日期从早到晚逐日执行）；${{post_date}} = 过账日（当前未关账、尚未跑日调度的日期，一般 = 今天）；${{restate_no}} = 重述单号
--    前置校验（调度 guard 节点）：${{bizdate}} 已关账、${{post_date}} 未关账且未登记就绪；结果在过账日的日调度后随快照 / 服务表生效（次日可见）
{body.rstrip()},
rc AS (   -- 重算：现行口径下该日应有的资金动作
    SELECT /*+ BROADCAST(rl) */{rc}
),
fz AS (   -- 定版：该日原明细 + 以前批次对该日的调整（本批次本日的结果除外，可重跑）
    SELECT {fz_cols},
           adjust_row_qty AS n   -- 行存在数
    FROM dwd.dwd_fin_merchant_order_fund_di
    WHERE orig_travel_date = '${{bizdate}}'   -- 原业务日期 = 被更正日期
      AND (travel_date = '${{bizdate}}' OR adjust_batch_no <> 'NONE')   -- 该日分区 + 各过账日的调整分区
      AND adjust_batch_no <> '${{restate_no}}-${{bizdate}}'   -- 本批次本日的结果除外（可重跑）
)
INSERT OVERWRITE TABLE dwd.dwd_fin_merchant_order_fund_di PARTITION (travel_date = '${{post_date}}', adjust_batch_no = '${{restate_no}}-${{bizdate}}')   -- 写到过账日的本批次分区
SELECT {(chr(10)+'       ').join(out)}
FROM (
    SELECT 1 AS s,   -- 符号：重算记正
           1 AS n,   -- 行存在数：重算的每行 = 1
           {cols}
    FROM rc
    UNION ALL
    SELECT -1 AS s,   -- 符号：定版记负
           n,   -- 行存在数：原明细 1、以前调整按其值
           {cols}
    FROM fz
) u
GROUP BY {', '.join('u.' + k for k in keys)}
HAVING {nz};   -- 重算与定版完全相同的行相互抵消，不产生调整
"""


PAID_ST = "('PAID', 'PARTIAL_REFUNDED', 'REFUNDED')"   # 已支付（含之后部分 / 全部退款的：退款另有退款明细冲减，原支付照常算收）


def fact_sql(dialect):
    """订单资金事实：离线（Spark，dialect='hive'）与实时（StarRocks，dialect='starrocks'）同一套逻辑、同一段 SQL 生成。
    三步：① 驱动集——今天出现的支付 / 退款 / 核销，只读 1～2 个分区，圈出涉及的聚合单；
          ② 回查——只对这些聚合单回查近 400 天的票 / 支付 / 聚合单（窗口函数只在小集合上做）；
          ③ 出行——支付份额按本方视角展开一次，四类资金动作都从这一份展开，按归属规则落到报表列。
    实时差异只在取数：源表换成实时明细（昨日 + 今日）+ 回找表（截至 T-1 每单最新一版），已记账反查服务表自己的历史。"""
    hive = dialect == 'hive'
    win = WIN if hive else "travel_date >= DATE_FORMAT(DATE_SUB(CURDATE(), INTERVAL 400 DAY), '%Y%m%d')"
    win2 = "travel_date >= " + RT_D1   # 实时明细分区：昨日 + 今日
    day = (lambda c: f"DATE_FORMAT({c}, 'yyyyMMdd')") if hive else (lambda c: f"DATE_FORMAT({c}, '%Y%m%d')")
    in_win = (lambda c: f"{day(c)} BETWEEN {W0} AND '${{bizdate}}'") if hive else (lambda c: f"{day(c)} >= {RT_START}")
    # 离线 / 实时支付表列序不同：UNION 必须显式列名，不能 SELECT *（按位置拼接会整体错一列）
    pay_cols = ('payment_no, order_group_no, ticket_no, pay_direction_type, pay_method_type, pay_amt, pay_time, pay_status, '
                'payee_tenant_id, payer_tenant_id, travel_date')
    pay_src = (f"(SELECT {pay_cols} FROM dwd.dwd_fin_payment_di WHERE {WIN})" if hive else
               f"(SELECT {pay_cols} FROM dwd.dwd_fin_payment_hist_f   -- 回找表：截至 T-1，每单最新一版\n"
               f"           UNION ALL SELECT {pay_cols} FROM dwd.dwd_fin_payment_rt WHERE {win2})")
    pay_new_src = (f"dwd.dwd_fin_payment_di\n    WHERE travel_date BETWEEN {Y} AND '${{bizdate}}'   -- 今日 + 昨日两个分区（昨日分区兜住支付时间在今天、分区落在昨天的少数情况）"
                   if hive else f"dwd.dwd_fin_payment_rt\n    WHERE {win2}   -- 实时明细：昨日 + 今日")
    refund_src = (f"dwd.dwd_fin_refund_payment_di\n    WHERE travel_date = '${{bizdate}}'   -- 只读今日分区" if hive else
                  f"dwd.dwd_fin_refund_payment_rt\n    WHERE {win2}")
    frozen_src = (f"dwd.dwd_fin_frozen_di\n    WHERE travel_date = '${{bizdate}}'   -- 只读今日分区" if hive else
                  f"dwd.dwd_fin_frozen_rt\n    WHERE {win2}")
    in_win_note = ('近 400 天到今天：迟到多少天都在首次出现日补记' if hive else '今天（零点后 10 分钟内含昨天收尾）')
    # 已记账反查：离线查离线事实表；实时查服务表自己的历史分区（离线 T+1 同步过来的定版，含调整行）
    fact_hist = 'dwd.dwd_fin_merchant_order_fund_di' if hive else 'dwd.dwd_fin_merchant_order_fund_rt'
    before = "'${bizdate}'" if hive else RT_START
    # 支付当天入账：支付时间 = 今天；或支付时间 = 昨天但今天才首次以已支付出现（跨零点迟到）
    pay_day = (f"(({day('pay_time')} = '${{bizdate}}' AND paid_dt <= '${{bizdate}}')\n"
               f"           OR ({day('pay_time')} = {Y} AND paid_dt = '${{bizdate}}'))" if hive else f"{day('pay_time')} >= {RT_START}")
    settle_hist = f"dim.dim_fin_settle_timing_df WHERE {win}"
    settle_now = (f"dim.dim_fin_settle_timing_df WHERE travel_date = '${{bizdate}}'" if hive else
                  "dim.dim_fin_settle_timing_df WHERE travel_date = (SELECT MAX(biz_date) FROM dim.dim_opr_data_ready_f\n"
                  "                     WHERE table_name = 'dim.dim_fin_settle_timing_df' AND ready_status = 'READY')")
    tk_cols = 'ticket_no, order_no, order_group_no, spu_id, sku_id, unit_price_amt, travel_date'
    tk_src = (f"(SELECT {tk_cols} FROM dwd.dwd_ord_ticket_di WHERE {WIN})" if hive else
              f"(SELECT {tk_cols} FROM dwd.dwd_ord_ticket_hist_f   -- 回找表：截至 T-1，每票最新一版\n"
              f"            UNION ALL SELECT {tk_cols} FROM dwd.dwd_ord_ticket_rt WHERE {win2})")
    og_cols = 'order_group_no, channel_type, operator_type, operator_id, travel_date'
    og_src = (f"(SELECT {og_cols} FROM dwd.dwd_ord_order_group_di WHERE {WIN})" if hive else
              f"(SELECT {og_cols} FROM dwd.dwd_ord_order_group_hist_f   -- 回找表：截至 T-1，每单最新一版\n"
              f"            UNION ALL SELECT {og_cols} FROM dwd.dwd_ord_order_rt WHERE {win2})")
    rft_cols = 'refund_no, ticket_no, refund_type'
    rft_src = (f"(SELECT {rft_cols} FROM dwd.dwd_ord_refund_ticket_di WHERE {WIN})" if hive else
               f"(SELECT {rft_cols} FROM dwd.dwd_ord_refund_ticket_hist_f   -- 回找表：截至 T-1\n"
               f"            UNION ALL SELECT {rft_cols} FROM dwd.dwd_ord_refund_ticket_rt WHERE {win2})")
    ver_note = '近 400 天到今天' if hive else '今天'
    body = f"""WITH
-- ============ 第 1 步 · 驱动集：今天要处理哪些单据（只读 1～2 个分区），圈出涉及的聚合单 ============
pay_new AS (   -- 今天以已支付状态出现的支付记录 → 所属聚合单
    SELECT DISTINCT order_group_no
    FROM {pay_new_src}
      AND pay_status IN {PAID_ST}
      AND order_group_no IS NOT NULL
),
ref_cand AS (   -- 今天出现的成功退款明细（完成时间在{in_win_note}）
    SELECT DISTINCT refund_detail_no, refund_no, payment_no, order_group_no, refund_amt, finish_time
    FROM {refund_src}
      AND refund_detail_status = 'SUCCESS'
      AND refund_detail_no IS NOT NULL
      AND {in_win('finish_time')}
),
ref_booked AS (   -- 候选里以前已记过账的：退款明细被更新（如回填流水号）会在新分区再出现一次，不能重复冲减
    SELECT source_no
    FROM {fact_hist}
    WHERE ({win} OR adjust_batch_no <> 'NONE')   -- 近 400 天的正常分区 + 各调整批次分区
      AND orig_travel_date < {before}   -- 原业务日期早于本次计算日 = 以前记的
      AND source_type = 'REFUND'
      AND source_no IN (SELECT refund_detail_no FROM ref_cand)   -- 只查今天的候选（小表半关联），不把历史退款全读出来
    GROUP BY source_no
    HAVING SUM(adjust_row_qty) > 0   -- 行存在数：正常行 +1，关账后重述冲回 −1；合计 > 0 才算已记
),
ref_new AS (   -- 今天要记的退款明细 = 候选 − 已记过的
    SELECT c.*
    FROM ref_cand c
    WHERE NOT EXISTS (SELECT 1 FROM ref_booked b WHERE b.source_no = c.refund_detail_no)
),
ver_cand AS (   -- 今天出现的核销解冻（解冻时间在{ver_note}）：同一张票各级账户各有一条冻结，按票取最早一条
    SELECT ticket_no, MIN(release_time) AS release_time, MIN(frozen_no) AS frozen_no
    FROM {frozen_src}
      AND frozen_status = 'RELEASED'
      AND release_event_type = 'VERIFY'   -- 只认核销触发的解冻；退款释放不是结转
      AND ticket_no IS NOT NULL
      AND {in_win('release_time')}
    GROUP BY ticket_no
),
ver_booked AS (   -- 候选里以前已核销记过账的票（同 ref_booked）
    SELECT ticket_no
    FROM {fact_hist}
    WHERE ({win} OR adjust_batch_no <> 'NONE')
      AND orig_travel_date < {before}
      AND source_type = 'VERIFY'
      AND ticket_no IN (SELECT ticket_no FROM ver_cand)
    GROUP BY ticket_no
    HAVING SUM(adjust_row_qty) > 0
),
ver_new AS (   -- 今天要记的核销票
    SELECT c.*
    FROM ver_cand c
    WHERE NOT EXISTS (SELECT 1 FROM ver_booked b WHERE b.ticket_no = c.ticket_no)
),
kg AS (   -- 今天涉及的聚合单：第 2 步的近 400 天回查都只查这些单
    SELECT order_group_no FROM pay_new
    UNION
    SELECT order_group_no FROM ref_new   -- 退款明细自带聚合单号
    UNION
    SELECT order_group_no FROM {tk_src} t
    WHERE ticket_no IN (SELECT ticket_no FROM ver_new)   -- 冻结记录上没有聚合单号，按票反查
),
-- ============ 第 2 步 · 回查：只查涉及聚合单的票 / 支付 / 聚合单（近 400 天 = 票有效期上限），每单取最新一版 ============
tk AS (   -- 票：增量表里一张票每变更一次就在变更日分区再出现一次，按票号取最新一版
    SELECT ticket_no, order_no, order_group_no, spu_id, sku_id, COALESCE(unit_price_amt, 0) AS price_amt
    FROM (
        SELECT t.*, ROW_NUMBER() OVER (PARTITION BY ticket_no ORDER BY travel_date DESC) AS rn
        FROM {tk_src} t
        WHERE order_group_no IN (SELECT order_group_no FROM kg)
    ) x
    WHERE rn = 1
),
tk_w AS (   -- 聚合单内的分摊区间：票按票号排队，本票占 (累计到上一张, 累计到本张] 这一段；按单价，整单 0 元时按张数
    SELECT ticket_no, order_group_no,
           IF(grp_price > 0, cum_price - price_amt, seq - 1) AS lo_qty,   -- 区间起点
           IF(grp_price > 0, cum_price, seq)                 AS hi_qty,   -- 区间终点
           IF(grp_price > 0, grp_price, grp_cnt)             AS den_qty   -- 分母：整单单价合计（或张数）
    FROM (
        SELECT ticket_no, order_group_no, price_amt,
               SUM(price_amt) OVER (PARTITION BY order_group_no ORDER BY ticket_no
                                    ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW) AS cum_price,
               SUM(price_amt) OVER (PARTITION BY order_group_no)                      AS grp_price,
               ROW_NUMBER()   OVER (PARTITION BY order_group_no ORDER BY ticket_no)   AS seq,
               COUNT(*)       OVER (PARTITION BY order_group_no)                      AS grp_cnt
        FROM tk
    ) x
),
pay0 AS (   -- 支付记录：每笔取最新一版，并记下首次以已支付出现的分区（判断迟到、排「首笔」用）
    SELECT payment_no, order_group_no, ticket_no, pay_direction_type, pay_method_type, pay_amt, pay_time, pay_status,
           payee_tenant_id, payer_tenant_id,
           ROW_NUMBER() OVER (PARTITION BY payment_no ORDER BY travel_date DESC)                 AS rn,
           MIN(IF(pay_status IN {PAID_ST}, travel_date, NULL)) OVER (PARTITION BY payment_no)    AS paid_dt
    FROM {pay_src} p
    WHERE order_group_no IN (SELECT order_group_no FROM kg)
),
pay AS (   -- 支付落到票：票级支付整笔落该票；聚合单级支付（票号为空）按区间累计取整到 6 位小数——
           -- 本票 = ROUND(支付额 × 区间终点 / 分母, 6) − ROUND(支付额 × 区间起点 / 分母, 6)；各票相加首尾抵消，合计正好 = 支付额，不用另补尾差
    SELECT p.payment_no, p.order_group_no,
           IF(p.ticket_no > '', p.ticket_no, w.ticket_no) AS ticket_no,   -- 票号为空串或 NULL 都按聚合单级处理
           p.pay_direction_type, p.pay_method_type, p.pay_time, p.paid_dt, p.payee_tenant_id, p.payer_tenant_id,
           CAST(IF(p.ticket_no > '', p.pay_amt,
                   ROUND(p.pay_amt * w.hi_qty / w.den_qty, 6) - ROUND(p.pay_amt * w.lo_qty / w.den_qty, 6)) AS DECIMAL(18,6)) AS amt
    FROM pay0 p
    LEFT JOIN tk_w w
           ON w.order_group_no = p.order_group_no
          AND COALESCE(p.ticket_no, '') = ''   -- 只有聚合单级支付才展开到票；找不到票的保留为空，由质检「按票分摊无损」报出
    WHERE p.rn = 1
      AND p.pay_status IN {PAID_ST}
),
og AS (   -- 聚合单：下单渠道、操作人（每单取最新一版）
    SELECT order_group_no, channel_type, operator_type, operator_id
    FROM (
        SELECT g.*, ROW_NUMBER() OVER (PARTITION BY order_group_no ORDER BY travel_date DESC) AS rn
        FROM {og_src} g
        WHERE order_group_no IN (SELECT order_group_no FROM kg)
    ) x
    WHERE rn = 1
),
-- ============ 第 3 步 · 本方视角：一笔支付份额从两方各看一次，后面四类资金动作都从这里展开 ============
pv AS (   -- 一行 = 本方商户 × 票 × 一笔支付份额；收款方记「收」(IN)，采购付款（OUTBOUND）时付款方另记「付」(OUT)
    SELECT v.*,
           -- 首笔：本方这张票这一侧最早入账的一笔（先比首次已支付分区，迟到的排后，已记过的首笔不会被后到的改掉）。
           -- 组合支付（微信 + 余额 + 现金）一张票有多笔收款，票数只记在首笔那一行，不重复计票
           IF(ROW_NUMBER() OVER (PARTITION BY merchant_tenant_id, ticket_no, side ORDER BY paid_dt, pay_time, payment_no) = 1, 1, 0) AS main_flag
    FROM (
        SELECT IF(s.side = 'IN', p.payee_tenant_id, p.payer_tenant_id) AS merchant_tenant_id,
               s.side, p.payment_no, p.order_group_no, p.ticket_no, p.amt, p.pay_method_type, p.pay_time, p.paid_dt,
               CASE WHEN s.side = 'OUT'                    THEN p.payee_tenant_id   -- 付：对方 = 上级供应商
                    WHEN p.pay_direction_type = 'OUTBOUND' THEN p.payer_tenant_id   -- 收：下级分销商采购付款，对方 = 分销商
                    ELSE 0 END                                                  AS counterparty_id,   -- 收：游客直接付款，对方记 0（散客）
               CASE WHEN s.side = 'OUT'                    THEN 'SUPPLIER'
                    WHEN p.pay_direction_type = 'OUTBOUND' THEN 'DISTRIBUTOR'
                    ELSE 'CUSTOMER' END                                         AS counterparty_type
        FROM pay p
        JOIN (SELECT 'IN' AS side UNION ALL SELECT 'OUT' AS side) s
          ON s.side = 'IN' OR p.pay_direction_type = 'OUTBOUND'   -- 每笔都有收方；只有采购付款才有付方
    ) v
),
dims AS (   -- 本方 × 票 一行：订单维度、两侧单价（各笔合计）、首笔收 / 首笔付的属性、结算时点
    SELECT v.*,
           t.order_no, t.spu_id, t.sku_id, g.channel_type,
           IF(g.operator_type = 'TENANT_STAFF', g.operator_id, NULL)        AS seller_staff_id,   -- 员工代下单才有售票员，游客自助下单为空
           'UNSET'                                                          AS sale_point_code,   -- 待确认：业务库订单上没有售票站点，补齐前记 UNSET（界面「未区分站点」）
           IF(v.out_payment_no IS NULL, 'SELF', 'SUPPLIER')                 AS payee_type,        -- 本方对这张票有采购付款 = 从上级进货，否则自营
           -- 结算时点：本方首笔收款当天、按其支付方式的配置（之后改配置不影响这张票，5.8）；当天没有配置快照取最新；都没有按核销即结算
           COALESCE(st.settle_timing_type, sn.settle_timing_type, 'VERIFY') AS settle_timing_type
    FROM (
        SELECT merchant_tenant_id, ticket_no,
               MAX(order_group_no)                                              AS order_group_no,
               SUM(IF(side = 'IN', amt, NULL))                                  AS sale_unit_price_amt,      -- 卖出单价 = 本方这张票各笔收款合计
               SUM(IF(side = 'OUT', amt, NULL))                                 AS buy_unit_price_amt,       -- 买入单价 = 各笔采购付款合计
               MAX(IF(side = 'IN' AND main_flag = 1, payment_no, NULL))         AS in_payment_no,
               MAX(IF(side = 'IN' AND main_flag = 1, pay_method_type, NULL))    AS receive_pay_method_type,
               MAX(IF(side = 'IN' AND main_flag = 1, pay_time, NULL))           AS in_pay_time,
               MAX(IF(side = 'IN' AND main_flag = 1, counterparty_id, NULL))    AS payer_tenant_id,
               MAX(IF(side = 'IN' AND main_flag = 1, counterparty_type, NULL))  AS payer_type,
               MAX(IF(side = 'OUT' AND main_flag = 1, payment_no, NULL))        AS out_payment_no,
               MAX(IF(side = 'OUT' AND main_flag = 1, pay_method_type, NULL))   AS pay_pay_method_type,
               MAX(IF(side = 'OUT' AND main_flag = 1, counterparty_id, NULL))   AS payee_tenant_id
        FROM pv
        GROUP BY merchant_tenant_id, ticket_no
    ) v
    LEFT JOIN tk t ON t.ticket_no = v.ticket_no
    LEFT JOIN og g ON g.order_group_no = v.order_group_no
    LEFT JOIN (SELECT travel_date, tenant_id, pay_method_type, settle_timing_type FROM {settle_hist}) st
           ON st.tenant_id = v.merchant_tenant_id
          AND st.pay_method_type = v.receive_pay_method_type
          AND st.travel_date = {day('v.in_pay_time')}
    LEFT JOIN (SELECT tenant_id, pay_method_type, settle_timing_type FROM {settle_now}) sn
           ON sn.tenant_id = v.merchant_tenant_id
          AND sn.pay_method_type = v.receive_pay_method_type
),
rtk AS (   -- 今天要记的退款单退了哪些票；只认订单退款，售后补偿本期不纳入（需求第十章 4）
    SELECT DISTINCT refund_no, ticket_no
    FROM {rft_src} r
    WHERE refund_type = 'ORDER_REFUND'
      AND refund_no IN (SELECT refund_no FROM ref_new)
),
ref AS (   -- 退款明细落到被退的票：按原支付当初分到这些票上的金额占比，同样累计取整（整单全退时每票冲减 = 当初收到的额，在途正好归零）
    SELECT refund_detail_no, finish_time, payment_no, ticket_no,
           CAST(IF(tot_amt > 0,
                   ROUND(refund_amt * cum_amt / tot_amt, 6) - ROUND(refund_amt * (cum_amt - pay_amt) / tot_amt, 6),
                   ROUND(refund_amt * seq / cnt, 6) - ROUND(refund_amt * (seq - 1) / cnt, 6)) AS DECIMAL(18,6)) AS amt
    FROM (
        SELECT r.refund_detail_no, r.finish_time, r.refund_amt, p.payment_no, p.ticket_no, p.amt AS pay_amt,
               SUM(p.amt)   OVER (PARTITION BY r.refund_detail_no ORDER BY p.ticket_no
                                  ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW) AS cum_amt,
               SUM(p.amt)   OVER (PARTITION BY r.refund_detail_no)                    AS tot_amt,
               ROW_NUMBER() OVER (PARTITION BY r.refund_detail_no ORDER BY p.ticket_no) AS seq,
               COUNT(*)     OVER (PARTITION BY r.refund_detail_no)                    AS cnt
        FROM ref_new r
        JOIN rtk k ON k.refund_no = r.refund_no
        JOIN pay p ON p.payment_no = r.payment_no AND p.ticket_no = k.ticket_no   -- 原支付在被退票上的份额
    ) x
),
ev AS (   -- 今天的收 / 付 / 退 / 退回（一行 = 本方 × 票 × 一笔支付份额 × 一个动作）
    -- 收 / 付：支付当天入账（跨零点迟到的按首次出现日）
    SELECT 'PAYMENT' AS source_type, payment_no AS source_no, merchant_tenant_id, ticket_no, side, amt, pay_time AS event_time,
           payment_no, pay_method_type, counterparty_id, counterparty_type, main_flag
    FROM pv
    WHERE {pay_day}
    UNION ALL
    -- 退 / 退回：退款上下游成对冲减（5.2 退款联动）——本方退给下级记收侧，上级退回本方记付侧
    SELECT 'REFUND', r.refund_detail_no, v.merchant_tenant_id, v.ticket_no, v.side, r.amt, r.finish_time,
           v.payment_no, v.pay_method_type, v.counterparty_id, v.counterparty_type, v.main_flag
    FROM ref r
    JOIN pv v ON v.payment_no = r.payment_no AND v.ticket_no = r.ticket_no
),
act AS (   -- 今天的全部资金动作 = 收付退 + 结转（转实收 / 转实付，同时确认收入 / 成本）
    SELECT * FROM ev
    UNION ALL
    -- 核销即结算：票今天核销，本方这张票的每一笔收 / 付份额各自结转（组合支付按各笔合计结转，不只结最大一笔）
    SELECT 'VERIFY', c.frozen_no, v.merchant_tenant_id, v.ticket_no, v.side, v.amt, c.release_time,
           v.payment_no, v.pay_method_type, v.counterparty_id, v.counterparty_type, v.main_flag
    FROM ver_new c
    JOIN pv v ON v.ticket_no = c.ticket_no
    JOIN dims d
      ON d.merchant_tenant_id = v.merchant_tenant_id AND d.ticket_no = v.ticket_no
     AND d.settle_timing_type = 'VERIFY'
    UNION ALL
    -- 支付即结算 · 收侧：每笔收款入账当时结转它自己（组合支付每笔各结各的，不重复）
    SELECT 'PAY_SETTLE', e.source_no, e.merchant_tenant_id, e.ticket_no, 'IN', e.amt, e.event_time,
           e.payment_no, e.pay_method_type, e.counterparty_id, e.counterparty_type, e.main_flag
    FROM ev e
    JOIN dims d
      ON d.merchant_tenant_id = e.merchant_tenant_id AND d.ticket_no = e.ticket_no
     AND d.settle_timing_type = 'PAY'
    WHERE e.source_type = 'PAYMENT' AND e.side = 'IN'
    UNION ALL
    -- 支付即结算 · 付侧：成本随收入同时确认（配比，FR11 / FR12）——本方首笔收款入账时，这张票的各笔采购付款一起结转
    SELECT 'PAY_SETTLE', e.source_no, e.merchant_tenant_id, e.ticket_no, 'OUT', o.amt, e.event_time,
           o.payment_no, o.pay_method_type, o.counterparty_id, o.counterparty_type, o.main_flag
    FROM ev e
    JOIN dims d
      ON d.merchant_tenant_id = e.merchant_tenant_id AND d.ticket_no = e.ticket_no
     AND d.settle_timing_type = 'PAY'
    JOIN pv o
      ON o.merchant_tenant_id = e.merchant_tenant_id AND o.ticket_no = e.ticket_no AND o.side = 'OUT'
    WHERE e.source_type = 'PAYMENT' AND e.side = 'IN' AND e.main_flag = 1
)"""
    tail = ("    '${bizdate}'                                                   AS orig_travel_date,   -- 原业务日期 = 本次计算日\n"
            "    1                                                              AS adjust_row_qty,     -- 正常行行存在数 = 1（关账后重述的调整行另算）\n"
            f"    {NOW} AS etl_time" if hive else
            f"    DATE_FORMAT(r.event_time, '%Y%m%d')                            AS orig_travel_date,   -- 原业务日期 = 发生日（今日）\n"
            "    1                                                              AS adjust_row_qty,\n"
            "    'NONE'                                                         AS adjust_batch_no,    -- 实时只有正常行\n"
            f"    DATE_FORMAT(r.event_time, '%Y%m%d')                            AS travel_date,        -- 按资金动作发生日（今日）\n"
            f"    {RT_NOW} AS etl_time")
    sel = f"""
    -- 主键：来源单号 + 支付记录号 + 票 + 本方 + 报表 + 列（组合支付的核销 / 结算每笔一行，所以带支付记录号）
    CONCAT_WS(':', r.source_no, r.payment_no, r.ticket_no, CAST(r.merchant_tenant_id AS STRING), rl.report_code, rl.measure_code) AS fund_event_id,
    r.event_time,                                                     -- 交易时间：收付 = 支付时间，退 = 退款到账时间，结算 = 解冻 / 支付时间
    r.merchant_tenant_id,
    rl.report_code,                                                   -- 报表、列、费用类型都由归属规则给出，不在 SQL 里写死
    rl.measure_code,
    rl.fee_type_name,
    r.amt                                                          AS event_amt,            -- 金额（正数）
    r.amt * rl.sign_qty                                            AS balance_effect_amt,   -- 对本报表余额的影响（带符号）
    -- 票数只记在首笔那一行：收 / 付 +1，退 / 退回 −1，结转不改票数（需求 3.4）；确认票数 = 确认收入 / 成本那一行 +1
    IF(r.main_flag = 1, CASE WHEN rl.measure_code IN ('RECEIVE', 'PAY') THEN 1
                             WHEN rl.measure_code IN ('REFUND', 'RETURN') THEN -1 ELSE 0 END, 0) AS ticket_net_qty,
    IF(r.main_flag = 1 AND rl.measure_code = 'CONFIRM', 1, 0)      AS confirm_ticket_qty,
    r.source_type,
    r.source_no,
    r.payment_no,                                                     -- 本行这一笔支付记录号（组合支付各笔不同）
    d.order_group_no,
    d.order_no,
    r.ticket_no,
    d.spu_id,
    d.sku_id,
    d.channel_type,
    d.seller_staff_id,
    d.sale_point_code,
    -- 收侧维度：收侧行取本行那一笔；付侧行取本方首笔收款（没有收款时为空，界面「—」）
    IF(r.side = 'IN', r.counterparty_id, d.payer_tenant_id)        AS payer_tenant_id,
    IF(r.side = 'IN', r.counterparty_type, d.payer_type)           AS payer_type,
    -- 付侧维度：付侧行取本行那一笔；收侧行取本方首笔采购付款（自营票没有，记 0）
    COALESCE(IF(r.side = 'OUT', r.counterparty_id, d.payee_tenant_id), 0) AS payee_tenant_id,
    d.payee_type,
    d.sale_unit_price_amt,
    d.buy_unit_price_amt,
    IF(r.side = 'IN', r.pay_method_type, d.receive_pay_method_type) AS receive_pay_method_type,
    IF(r.side = 'OUT', r.pay_method_type, d.pay_pay_method_type)   AS pay_pay_method_type,
    d.settle_timing_type,
{tail}
FROM act r
JOIN dims d ON d.merchant_tenant_id = r.merchant_tenant_id AND d.ticket_no = r.ticket_no
JOIN (SELECT source_type, direction_type, report_code, measure_code, fee_type_name, sign_qty
      FROM dim.dim_fin_report_rule_f
      WHERE source_type IN ('PAYMENT', 'REFUND', 'VERIFY', 'PAY_SETTLE')) rl   -- 归属规则（小表，广播）：一个动作可落多张报表（如核销 = 预收转实收 + 确认收入）
  ON rl.source_type = r.source_type AND rl.direction_type = r.side;
"""
    if hive:
        head = ("INSERT OVERWRITE TABLE dwd.dwd_fin_merchant_order_fund_di PARTITION (travel_date = '${bizdate}', adjust_batch_no = 'NONE')"
                "   -- 只覆盖正常行分区，已过账的调整行分区不动\nSELECT /*+ BROADCAST(rl) */")
        return ('-- ① 日常（每天一次，${bizdate} = 跑批日）：资金动作落发生日（迟到的按首次出现日），写 adjust_batch_no = NONE 分区\n'
                + body + '\n' + head + sel + restate_sql(body, sel))
    return rt_task('dwd.dwd_fin_merchant_order_fund_rt', 'dwd.dwd_fin_merchant_order_fund_di', body, 'SELECT' + sel,
                   '与离线同一段 SQL（生成器同源）：资金动作按发生日落分区；跨零点迟到的退款 / 核销按完成时间落今日')


ETL['dwd_fin_merchant_order_fund_di'] = ('hive', hdr('dwd.dwd_fin_merchant_order_fund_di', '商户订单资金明细（订单报表事实）',
    ['取数来源：支付记录（收 / 付）、退款明细（退 / 退回）、冻结记录核销解冻（结转）——授信订单不产生资金流水，按需求 3.1「下单即计入预收」须以支付记录为准；维度来自订单（原则 3）',
     '一行 = 本方商户 × 票 × 一笔支付份额 × 一个资金动作 × 一个报表列；一笔支付记录拆两侧：收款方记「收」，采购付款方记「付」，只取本方商户侧（第十章 2）',
     '金额 = 支付记录 amount（这笔记录实际转移的钱）；挂聚合单的支付按票单价占比分摊到票，6 位小数累计取整，各票合计 = 支付额（第十章 3）',
     '组合支付（一张票多笔收款，如微信 + 余额 + 现金）：每笔各出一行、各自结转；卖出 / 买入单价 = 各笔合计；票数只记在首笔那一行',
     '退款：只取订单退款（售后补偿本期不纳入），上下游成对冲减；核销：转实收 / 转实付并确认收入 / 成本；支付即结算：收款当时结转，成本随收入同时确认（配比）',
     '同一条退款明细 / 同一张票的核销只记一次：被更新后在新分区再出现时，按本表历史「行存在数合计 > 0」认定已记',
     '费用类型、报表、列都由归属规则表给出；票数：售票记正、退款记负、核销不改变票数，核销票数单列（确认票数）'],
    ['先定驱动集再回查：今天的支付 / 退款 / 核销只读 1～2 个分区，圈出涉及的聚合单；近 400 天的票 / 支付 / 聚合单只回查这些单（小表半关联裁剪），去重窗口只在小集合上做',
     '已记账判断只查今天候选的单号（半关联 + NOT EXISTS 反关联），不再整段读 400 天事实表做 NOT IN（NOT IN 遇空值语义复杂，Spark 只能走广播嵌套循环）',
     '分摊用累计取整：一次窗口算出每票区间，不再二次窗口补尾差；支付份额本方视角只展开一次（pv），四类动作都从它取',
     '归属规则为小表 BROADCAST']) + fact_sql('hive'))
ETL['dwd_fin_merchant_order_fund_rt'] = ('starrocks', hdr('dwd.dwd_fin_merchant_order_fund_rt', '实时商户订单资金明细',
    ['与离线 dwd_fin_merchant_order_fund_di 同一套逻辑、同一表结构（7.3：明细与汇总同规则），只处理今日的支付 / 退款 / 核销；昨日及以前由离线 T+1 同步覆盖',
     '只读 StarRocks 内表，不读 Hive 外表：历史支付 / 票 / 聚合单 / 退款票读实时回找表（*_hist_f，离线 T+1 按主键 upsert，截至 T-1）；昨日 + 今日读实时源表；归属规则、结算时点读维表服务副本（按登记取分区）',
     '已记账反查（同一笔退款 / 同一张票的核销只记一次）读本表自己的历史分区：历史分区就是离线同步过来的定版（含重述调整行），与离线反查同一份数据',
     '今天发起、今天退完的退款：被退的票取实时退款票明细（dwd_ord_refund_ticket_rt，refund_items 展开），不再等离线 T+1',
     '离线与实时重叠的票 / 支付按单号取最新一版；退款按完成时间、核销按解冻时间落日期，不按记录所在分区'],
    ['StarRocks 定时任务 1 分钟一次，只重算今日分区（动态覆盖）；实时源表只读昨日 + 今日两个分区',
     '历史回找读回找表（每个单号一行的主键表，本地、有统计信息），不再每分钟扫 Hive 近 400 天分区；Hive / HMS 抖动不影响实时']) + fact_sql('starrocks'))

# ---- 资金流水明细（含商户报表归属）：资金流水 + 商户余额明细同粒度合并后的最终加工逻辑（手写，替换 grain.merge 的机械拼接）
FLOW_COLS = ['flow_id', 'flow_no', 'account_no', 'flow_type', 'change_amt', 'balance_before_amt', 'balance_after_amt', 'related_no', 'payment_batch_no',
             'fee_item_code', 'remark_desc', 'tenant_id', 'create_time', 'update_time', 'account_type', 'subject_id', 'flow_direction_type', 'flow_time',
             'merchant_tenant_id', 'frozen_event_type', 'report_code', 'measure_code', 'fee_type_name', 'direction_name', 'counterparty_tenant_id',
             'counterparty_type', 'biz_order_no', 'etl_time']
FLOW_SQL = hdr('dwd.dwd_fin_fund_flow_di', '资金流水明细（含商户报表归属）',
    ['粒度：1 行 = 1 条资金流水（全部账户）；商户 / 分销商账户的行另带报表归属列（report_code 非空），余额报表按 report_code IS NOT NULL 取数',
     '只取商户 / 分销商账户做归属（平台账户不算），双式记账只算本方这一条（第十章 2）',
     '归属按规则表：命中多条取最具体（带冻结事件 > 带方向 > 带费用项）；都不命中 = UNCLASSIFIED（5.5），进「待归类流水」清单',
     '解冻流水分核销 / 退款：关联同账户的冻结记录，先按冻结单号、再按票号（关联键待研发确认）',
     '对方商户：订单类按支付批次号找支付记录的另一侧（流入取付款方、支出取收款方，散客为 0）；充值 / 提现为银行；费用为平台；冻结 / 解冻为本方',
     '金额：源表单位为分，入仓按十进制精确换算为元（不走浮点除法）'],
    ['ODS 当日分区去重后一条流水只过一遍：账户、冻结事件、归属规则、对方都在同一条链路上关联，不再把归属结果和流水本身自关联',
     '对方商户只回查今天流水涉及的支付批次（小表半关联），不再每天把近 400 天支付记录按批次全量汇总',
     '账户维度、归属规则为小表 BROADCAST']) + """WITH
flow AS (   -- 当日资金流水：ODS 同一条流水可能有多条 binlog（插入后又被更新），按主键取最新一版，剔除源库已删除的
    SELECT id, flow_no, account_no, flow_type, amount, balance_before, balance_after, related_no, payment_batch_no,
           fee_item, remark, tenant_id, create_time, update_time
    FROM (
        SELECT f.*, ROW_NUMBER() OVER (PARTITION BY id ORDER BY binlog_time DESC) AS rn
        FROM ods.ods_fin_fund_flow_di f
        WHERE travel_date = '${bizdate}'   -- 只读当日分区
    ) x
    WHERE rn = 1
      AND binlog_op_type <> 'D'
),
m AS (   -- 流水 + 账户（全部账户都保留）；金额分 → 元；方向相对本方账户
    SELECT /*+ BROADCAST(a) */
           f.*,
           CAST(CAST(f.amount AS DECIMAL(20,0)) / 100 AS DECIMAL(18,6))         AS change_amt,
           CAST(CAST(f.balance_before AS DECIMAL(20,0)) / 100 AS DECIMAL(18,6)) AS balance_before_amt,
           CAST(CAST(f.balance_after AS DECIMAL(20,0)) / 100 AS DECIMAL(18,6))  AS balance_after_amt,
           IF(f.amount >= 0, 'IN', 'OUT')                                        AS direction_type,
           a.account_type, a.subject_id,
           IF(a.account_type IN ('MERCHANT', 'DISTRIBUTOR'), 1, 0)              AS biz_flag   -- 1 = 商户 / 分销商账户：要做报表归属
    FROM flow f
    LEFT JOIN (SELECT account_no, account_type, subject_id FROM dim.dim_fin_account_df WHERE travel_date = '${bizdate}') a
           ON a.account_no = f.account_no
),
fe AS (   -- 当日释放的冻结记录：给解冻流水认核销 / 退款
    SELECT account_no, frozen_no, ticket_no, release_event_type
    FROM dwd.dwd_fin_frozen_di
    WHERE travel_date = '${bizdate}'
      AND frozen_status = 'RELEASED'
),
mf AS (   -- 商户 / 分销商账户的流水 + 冻结事件（解冻流水先按冻结单号对上，对不上再按票号）
    SELECT m.flow_no, m.flow_type, m.fee_item, m.direction_type, m.account_no, m.payment_batch_no,
           COALESCE(e1.release_event_type, e2.release_event_type) AS frozen_event_type
    FROM m
    LEFT JOIN fe e1
           ON m.flow_type = 'UNFREEZE' AND e1.account_no = m.account_no AND e1.frozen_no = m.related_no
    LEFT JOIN fe e2
           ON m.flow_type = 'UNFREEZE' AND e1.frozen_no IS NULL AND e2.account_no = m.account_no AND e2.ticket_no = m.related_no
    WHERE m.biz_flag = 1
),
hit AS (   -- 归属规则：同一条流水命中多条时取最具体的一条（带冻结事件 > 带方向 > 带费用项；规则里空串 = 不限）
    SELECT flow_no, report_code, measure_code, fee_type_name
    FROM (
        SELECT /*+ BROADCAST(r) */
               mf.flow_no, r.report_code, r.measure_code, r.fee_type_name,
               ROW_NUMBER() OVER (PARTITION BY mf.flow_no
                                  ORDER BY (r.frozen_event_type <> '') DESC, (r.direction_type <> '') DESC, (r.fee_item_code <> '') DESC) AS rn
        FROM mf
        JOIN (SELECT * FROM dim.dim_fin_report_rule_f WHERE source_type = 'FUND_FLOW') r
          ON r.flow_type = mf.flow_type
         AND (r.fee_item_code = '' OR r.fee_item_code = mf.fee_item)
         AND (r.direction_type = '' OR r.direction_type = mf.direction_type)
         AND (r.frozen_event_type = '' OR r.frozen_event_type = COALESCE(mf.frozen_event_type, ''))
    ) x
    WHERE rn = 1
),
pp AS (   -- 今天流水涉及的支付批次下的支付记录（近 400 天：退款 / 核销的流水要找几天前的支付）
    SELECT batch_no, payee_account_no, payer_account_no, payee_tenant_id, payer_tenant_id, pay_direction_type, order_group_no
    FROM dwd.dwd_fin_payment_di
    WHERE """ + WIN + """
      AND batch_no IN (SELECT payment_batch_no FROM mf WHERE payment_batch_no > '')   -- 只查今天用到的批次
),
cp AS (   -- （批次, 本方账户）→ 对方：本方是收款方时对方 = 付款方（游客直付记 0，分销商采购记分销商）；本方是付款方时对方 = 收款方（上级供应商）
    SELECT batch_no, payee_account_no AS account_no, 'IN' AS direction_type,
           MAX(IF(pay_direction_type = 'INBOUND', 0, payer_tenant_id))                AS cp_id,
           MAX(IF(pay_direction_type = 'INBOUND', 'CUSTOMER', 'DISTRIBUTOR'))         AS cp_type,
           MAX(order_group_no)                                                       AS order_group_no
    FROM pp
    GROUP BY batch_no, payee_account_no
    UNION ALL
    SELECT batch_no, payer_account_no, 'OUT', MAX(payee_tenant_id), 'SUPPLIER', MAX(order_group_no)
    FROM pp
    GROUP BY batch_no, payer_account_no
)
INSERT OVERWRITE TABLE dwd.dwd_fin_fund_flow_di PARTITION (travel_date = '${bizdate}')
SELECT m.id                                  AS flow_id,
       m.flow_no,
       m.account_no,
       m.flow_type,
       m.change_amt,                                                     -- 变动金额（元，带符号：入账 +、出账 −）
       m.balance_before_amt,
       m.balance_after_amt,
       m.related_no,                                                     -- 关联业务号：订单号 / 退款号 / 提现号 / 冻结单号 / 票号
       m.payment_batch_no,
       m.fee_item                            AS fee_item_code,
       m.remark                              AS remark_desc,
       m.tenant_id,
       m.create_time,
       m.update_time,
       m.account_type,
       m.subject_id,
       IF(m.amount >= 0, 1, 2)               AS flow_direction_type,     -- 1 入账、2 出账
       m.create_time                         AS flow_time,
       -- 以下报表归属列只在商户 / 分销商账户行有值；平台等其他账户为空
       IF(m.biz_flag = 1, m.subject_id, NULL)                                AS merchant_tenant_id,
       mf.frozen_event_type,
       IF(m.biz_flag = 1, COALESCE(h.report_code, 'UNCLASSIFIED'), NULL)     AS report_code,    -- 没命中规则 = 待归类，不默认归到任何报表
       IF(m.biz_flag = 1, COALESCE(h.measure_code, 'UNCLASSIFIED'), NULL)    AS measure_code,
       IF(m.biz_flag = 1, COALESCE(h.fee_type_name, m.flow_type), NULL)      AS fee_type_name,
       IF(m.biz_flag = 1, IF(m.amount >= 0, '流入', '支出'), NULL)            AS direction_name,
       CASE WHEN m.biz_flag = 0 THEN NULL
            WHEN m.flow_type IN ('RECHARGE', 'WITHDRAW', 'FEE', 'RESOURCE', 'FREEZE', 'UNFREEZE') THEN 0   -- 银行 / 平台 / 本方，不是商户
            ELSE COALESCE(c.cp_id, 0) END                                    AS counterparty_tenant_id,
       CASE WHEN m.biz_flag = 0 THEN NULL
            WHEN m.flow_type IN ('RECHARGE', 'WITHDRAW') THEN 'BANK'
            WHEN m.flow_type IN ('FEE', 'RESOURCE') THEN 'PLATFORM'
            WHEN m.flow_type IN ('FREEZE', 'UNFREEZE') THEN 'SELF'
            WHEN m.direction_type = 'IN' THEN COALESCE(c.cp_type, 'DISTRIBUTOR')
            ELSE 'SUPPLIER' END                                              AS counterparty_type,
       IF(m.biz_flag = 1, c.order_group_no, NULL)                            AS biz_order_no,   -- 业务订单号（聚合单号）
       DATE_FORMAT(CURRENT_TIMESTAMP(), 'yyyy-MM-dd HH:mm:ss')              AS etl_time
FROM m
LEFT JOIN mf  ON mf.flow_no = m.flow_no
LEFT JOIN hit h ON h.flow_no = m.flow_no
LEFT JOIN cp c
       ON c.batch_no = m.payment_batch_no AND c.account_no = m.account_no AND c.direction_type = m.direction_type;
"""


BAL_SQL = hdr('dws.dws_fin_account_balance_df', '账户余额日快照',
    ['粒度：1 行 = 1 个账户 × 1 日；可用 / 冻结余额取账户表日终值，期初 / 期末余额取资金流水上的余额（5.7）',
     '期初 = 当日第一笔流水的变动前余额，期末 = 当日最后一笔流水的变动后余额；先后按流水主键 flow_id（源库自增 = 记账顺序）',
     '当日没有流水的账户：期初 = 期末 = 昨日期末（余额没动）；从没有过流水的账户期初 / 期末为空（报表按 0 汇总）',
     '上线首日先执行一次 ⓪ 初始化，写出上线前一天的期末作为起点；之后每天只做 ① 增量'],
    ['日常只读：今日流水一个分区 + 今日账户表一个分区 + 昨日快照一个分区；不再每天把资金流水全部历史分区按账户汇总一遍',
     '流水按账户一次聚合（MIN_BY / MAX_BY），三份数据都是一账户一行，直接按账户关联']) + """
-- ⓪ 上线初始化（只执行一次，${init_date} = 上线前一天）：用流水全部历史算出当天的日终余额，作为 ① 的「昨日快照」起点
--    初始化分区只当起点用，期初列同期末
INSERT OVERWRITE TABLE dws.dws_fin_account_balance_df PARTITION (travel_date = '${init_date}')
SELECT COALESCE(b.account_no, f.account_no)                    AS account_no,
       b.available_balance_amt,
       b.frozen_balance_amt,
       f.last_after_amt                                         AS opening_balance_amt,
       f.last_after_amt                                         AS closing_balance_amt,
       DATE_FORMAT(CURRENT_TIMESTAMP(), 'yyyy-MM-dd HH:mm:ss')  AS etl_time
FROM (SELECT account_no, available_balance_amt, frozen_balance_amt
      FROM dwd.dwd_fin_account_balance_df WHERE travel_date = '${init_date}') b
FULL OUTER JOIN (SELECT account_no, MAX_BY(balance_after_amt, flow_id) AS last_after_amt   -- 截至当天最后一笔流水的变动后余额
                 FROM dwd.dwd_fin_fund_flow_di WHERE travel_date <= '${init_date}'
                 GROUP BY account_no) f
  ON f.account_no = b.account_no;

-- ① 日常（每天一次）：昨日快照 + 今日流水
WITH f AS (   -- 今日流水：每个账户首笔的变动前余额、末笔的变动后余额
    SELECT account_no,
           MIN_BY(balance_before_amt, flow_id) AS first_before_amt,
           MAX_BY(balance_after_amt, flow_id)  AS last_after_amt
    FROM dwd.dwd_fin_fund_flow_di
    WHERE travel_date = '${bizdate}'
    GROUP BY account_no
),
b AS (   -- 今日账户表日终余额（全量账户）
    SELECT account_no, available_balance_amt, frozen_balance_amt
    FROM dwd.dwd_fin_account_balance_df
    WHERE travel_date = '${bizdate}'
),
p AS (   -- 昨日快照：只要期末
    SELECT account_no, closing_balance_amt
    FROM dws.dws_fin_account_balance_df
    WHERE travel_date = """ + Y + """
)
INSERT OVERWRITE TABLE dws.dws_fin_account_balance_df PARTITION (travel_date = '${bizdate}')
SELECT
    COALESCE(b.account_no, f.account_no, p.account_no)          AS account_no,   -- 三份任一有即保留（销户但昨日还有余额的账户不丢）
    b.available_balance_amt,                                     -- 可用余额（账户表日终值）
    b.frozen_balance_amt,                                        -- 冻结余额（账户表日终值）
    COALESCE(f.first_before_amt, p.closing_balance_amt)          AS opening_balance_amt,   -- 期初：今日首笔变动前；无流水 = 昨日期末
    COALESCE(f.last_after_amt, p.closing_balance_amt)            AS closing_balance_amt,   -- 期末：今日末笔变动后；无流水 = 昨日期末
    """ + NOW + """ AS etl_time
FROM b
FULL OUTER JOIN f ON f.account_no = b.account_no
FULL OUTER JOIN p ON p.account_no = COALESCE(b.account_no, f.account_no);
"""


ACC_FUND_COLS = ['account_no', 'available_balance_amt', 'frozen_balance_amt', 'credit_limit_amt', 'credit_used_amt', 'withdraw_apply_amt',
                 'withdraw_success_amt', 'withdraw_fail_qty', 'etl_time']
ACC_FUND_SQL = hdr('ads.ads_fin_account_fund_df', '账户资金看板',
    ['粒度：1 行 = 1 个账户 × 1 日；余额取账户余额日快照，提现取当日的账户资金日汇总（列名带「日」的都是当天发生，不是累计）',
     '当日没有提现的账户，提现金额 / 笔数记 0',
     '待确认：授信额度 / 已用授信的来源（分销关系授信快照）按分销关系记，没有账户编号，无法落到账户粒度；'
     '研发确认「授信对应哪个账户」之前两列留空，不再像旧版那样把全部授信汇成一行账户编号为空的数据'],
    ['只读两张日表的当日分区（旧版把账户资金日汇总的全部历史分区按账户汇总，既慢又把「日」指标算成了累计）']) + """
WITH w AS (   -- 当日提现：账户资金日汇总按账户合并各流水类型
    SELECT account_no,
           SUM(withdraw_apply_amt)   AS withdraw_apply_amt,
           SUM(withdraw_success_amt) AS withdraw_success_amt,
           SUM(withdraw_fail_qty)    AS withdraw_fail_qty
    FROM dws.dws_fin_account_flow_di
    WHERE travel_date = '${bizdate}'
    GROUP BY account_no
),
b AS (   -- 当日账户余额快照（全部账户，一账户一行）
    SELECT account_no, available_balance_amt, frozen_balance_amt
    FROM dws.dws_fin_account_balance_df
    WHERE travel_date = '${bizdate}'
)
INSERT OVERWRITE TABLE ads.ads_fin_account_fund_df PARTITION (travel_date = '${bizdate}')
SELECT
    COALESCE(b.account_no, w.account_no)          AS account_no,
    b.available_balance_amt,                      -- 可用余额（日终）
    b.frozen_balance_amt,                         -- 冻结余额（日终）
    CAST(NULL AS DECIMAL(18,6))                   AS credit_limit_amt,       -- 待确认：授信按分销关系记，缺账户映射
    CAST(NULL AS DECIMAL(18,6))                   AS credit_used_amt,        -- 待确认：同上
    COALESCE(w.withdraw_apply_amt, 0)             AS withdraw_apply_amt,     -- 当日提现申请金额
    COALESCE(w.withdraw_success_amt, 0)           AS withdraw_success_amt,   -- 当日提现成功金额
    COALESCE(w.withdraw_fail_qty, 0)              AS withdraw_fail_qty,      -- 当日提现失败笔数
    """ + NOW + """ AS etl_time
FROM b
FULL OUTER JOIN w ON w.account_no = b.account_no;
"""


def override(etl, D):
    """同粒度合并之后的最终加工逻辑：资金流水明细、账户余额快照、账户资金看板换成手写版本（列与字典逐一核对，字典改了这里没跟上会直接报错）"""
    have = [x['n'] for x in D.f['dwd_fin_fund_flow_di'] if x['n'] != 'travel_date']
    assert have == FLOW_COLS, ('资金流水明细列与字典不一致', have)
    etl['dwd_fin_fund_flow_di'] = {**etl['dwd_fin_fund_flow_di'], 'sql': FLOW_SQL}
    have = [x['n'] for x in D.f['dws_fin_account_balance_df'] if x['n'] != 'travel_date']
    assert have == ['account_no', 'available_balance_amt', 'frozen_balance_amt', 'opening_balance_amt', 'closing_balance_amt', 'etl_time'], ('账户余额快照列与字典不一致', have)
    etl['dws_fin_account_balance_df'] = {**etl['dws_fin_account_balance_df'], 'sql': BAL_SQL}
    have = [x['n'] for x in D.f['ads_fin_account_fund_df'] if x['n'] != 'travel_date']
    assert have == ACC_FUND_COLS, ('账户资金看板列与字典不一致', have)
    etl['ads_fin_account_fund_df'] = {**etl['ads_fin_account_fund_df'], 'sql': ACC_FUND_SQL}
    HAND.update({'dwd_fin_fund_flow_di', 'dws_fin_account_balance_df', 'ads_fin_account_fund_df'})


ETL['dwd_fin_balance_detail_di'] = ('hive', hdr('dwd.dwd_fin_balance_detail_di', '商户余额明细（余额报表事实）',
    ['只取商户 / 分销商账户（平台账户不算），双式记账只算本方这一条（第十章 2）',
     '归属按规则表：命中多条取最具体（带冻结事件 > 带方向 > 带费用项）；都不命中 = UNCLASSIFIED（5.5）',
     '解冻流水分核销 / 退款：关联同账户同票（或同冻结单）的冻结记录（关联键待研发确认）',
     '对方商户：订单类按支付批次号关联支付记录的另一侧（流入取付款方、支出取收款方，散客为 0）；充值 / 提现为银行；费用为平台',
     '余额列取流水本身的变动后余额（快照值），不由前几笔累加（5.7）'],
    ['规则表 BROADCAST；支付记录只取近 400 天、按（批次, 账户）预聚合']) + f"""
WITH f AS (
    SELECT /*+ BROADCAST(a) */ f.flow_no, f.flow_time, f.account_no, a.subject_id AS merchant_tenant_id, a.account_type, f.flow_type, f.fee_item_code,
           f.change_amt, f.balance_before_amt, f.balance_after_amt, f.related_no, f.payment_batch_no,
           IF(f.change_amt >= 0, 'IN', 'OUT') AS direction_type
    FROM dwd.dwd_fin_fund_flow_di f
    JOIN (SELECT account_no, subject_id, account_type FROM dim.dim_fin_account_df WHERE {P} AND account_type IN ('MERCHANT', 'DISTRIBUTOR')) a ON a.account_no = f.account_no
    WHERE f.{P}
),
fe AS (   -- 当日释放的冻结记录：解冻流水的冻结事件
    SELECT account_no, frozen_no, ticket_no, release_event_type FROM dwd.dwd_fin_frozen_di WHERE {P} AND frozen_status = 'RELEASED'
),
m AS (
    SELECT f.*, COALESCE(e1.release_event_type, e2.release_event_type) AS frozen_event_type
    FROM f
    LEFT JOIN fe e1 ON f.flow_type = 'UNFREEZE' AND e1.account_no = f.account_no AND e1.frozen_no = f.related_no
    LEFT JOIN fe e2 ON f.flow_type = 'UNFREEZE' AND e1.frozen_no IS NULL AND e2.account_no = f.account_no AND e2.ticket_no = f.related_no
),
hit AS (   -- 规则匹配：取最具体的一条
    SELECT * FROM (
        SELECT m.flow_no, r.report_code, r.measure_code, r.fee_type_name,
               ROW_NUMBER() OVER (PARTITION BY m.flow_no ORDER BY (r.frozen_event_type <> '') DESC, (r.direction_type <> '') DESC, (r.fee_item_code <> '') DESC) AS rn
        FROM m
        JOIN (SELECT * FROM dim.dim_fin_report_rule_f WHERE source_type = 'FUND_FLOW') r
          ON r.flow_type = m.flow_type AND (r.fee_item_code = '' OR r.fee_item_code = m.fee_item_code)
         AND (r.direction_type = '' OR r.direction_type = m.direction_type) AND (r.frozen_event_type = '' OR r.frozen_event_type = COALESCE(m.frozen_event_type, ''))
    ) z WHERE rn = 1
),
pin AS (   -- 流入：本方为收款方的支付记录 → 对方 = 付款方
    SELECT batch_no, payee_account_no AS account_no, MAX(payer_tenant_id) AS cp_id, MAX(pay_direction_type) AS dir, MAX(order_group_no) AS order_group_no
    FROM dwd.dwd_fin_payment_di WHERE {WIN} GROUP BY batch_no, payee_account_no
),
pout AS (  -- 支出：本方为付款方的支付记录 → 对方 = 收款方
    SELECT batch_no, payer_account_no AS account_no, MAX(payee_tenant_id) AS cp_id, MAX(order_group_no) AS order_group_no
    FROM dwd.dwd_fin_payment_di WHERE {WIN} GROUP BY batch_no, payer_account_no
)
INSERT OVERWRITE TABLE dwd.dwd_fin_balance_detail_di PARTITION (travel_date = '${{bizdate}}')
SELECT /*+ BROADCAST(h) */
    m.flow_no,
    m.flow_time,
    m.merchant_tenant_id,
    m.account_no,
    m.account_type,
    m.flow_type,
    COALESCE(m.fee_item_code, '')                                    AS fee_item_code,
    m.frozen_event_type,
    COALESCE(h.report_code, 'UNCLASSIFIED')                          AS report_code,
    COALESCE(h.measure_code, 'UNCLASSIFIED')                         AS measure_code,
    COALESCE(h.fee_type_name, m.flow_type)                           AS fee_type_name,
    IF(m.change_amt >= 0, '流入', '支出')                             AS direction_name,
    m.change_amt,
    m.balance_before_amt,
    m.balance_after_amt,
    CASE WHEN m.flow_type IN ('RECHARGE', 'WITHDRAW', 'FEE', 'RESOURCE', 'FREEZE', 'UNFREEZE') THEN 0
         WHEN m.direction_type = 'IN' THEN COALESCE(pi.cp_id, 0) ELSE COALESCE(po.cp_id, 0) END              AS counterparty_tenant_id,
    CASE WHEN m.flow_type IN ('RECHARGE', 'WITHDRAW') THEN 'BANK'
         WHEN m.flow_type IN ('FEE', 'RESOURCE') THEN 'PLATFORM'
         WHEN m.flow_type IN ('FREEZE', 'UNFREEZE') THEN 'SELF'
         WHEN m.direction_type = 'IN' THEN IF(pi.dir = 'INBOUND', 'CUSTOMER', 'DISTRIBUTOR')
         ELSE 'SUPPLIER' END                                                                                    AS counterparty_type,
    COALESCE(pi.order_group_no, po.order_group_no)                   AS biz_order_no,
    m.related_no,
    m.payment_batch_no,
    {NOW} AS etl_time
FROM m
LEFT JOIN hit h ON h.flow_no = m.flow_no
LEFT JOIN pin pi ON m.direction_type = 'IN' AND pi.batch_no = m.payment_batch_no AND pi.account_no = m.account_no
LEFT JOIN pout po ON m.direction_type = 'OUT' AND po.batch_no = m.payment_batch_no AND po.account_no = m.account_no;
""")
ETL['dwd_fin_balance_detail_rt'] = ('flink', hdr('dwd.dwd_fin_balance_detail_rt', '资金流水明细（服务表：今日实时 + 历史 T+1 覆盖）',
    ['与离线 dwd_fin_balance_detail_di 同一逻辑、同一表结构：全部账户的流水都写，商户 / 分销商账户行另带报表归属列（其余账户这些列为空，同离线）',
     '只处理新增流水（流水不可变）；归属规则、账户、冻结记录、支付记录 lookup（缓存 10 分钟）；规则命中多条时按具体程度取第一条'],
    ['lookup join，写 StarRocks 主键模型服务表（主键 flow_no + travel_date，重放幂等）：实时只写今日新增流水；'
     'T+1 离线跑完后整日分区同步覆盖；建表与同步语句见 sql/starrocks/ 下同名文件（页面「建表 DDL」）']) + """
INSERT INTO sr_dwd_fin_balance_detail_rt   -- 服务表列与离线 dwd_fin_balance_detail_di 完全一致（同名、同序）
SELECT
@@COLS:dwd_fin_balance_detail_di@@
FROM (
SELECT
    DATE_FORMAT(f.create_time, 'yyyyMMdd')                           AS travel_date,   -- 数据日期 = 流水发生日
    f.id                                                             AS flow_id,   -- 资金流水ID（源表主键）
    f.flow_no,   -- 流水号
    CAST(f.create_time AS STRING)                                    AS flow_time,   -- 流水发生时间
    f.account_no,   -- 归属账户编号
    a.account_type,   -- 账户类型
    a.subject_id,   -- 账户主体ID
    f.flow_type,   -- 流水类型
    COALESCE(f.fee_item, '')                                         AS fee_item_code,   -- 费用项（无费用项记空串）
    f.remark                                                         AS remark_desc,   -- 备注
    f.tenant_id,   -- 租户ID（分库维度）
    CAST(f.create_time AS STRING)                                    AS create_time,   -- 创建时间
    CAST(f.update_time AS STRING)                                    AS update_time,   -- 更新时间
    CASE WHEN f.amount >= 0 THEN 1 ELSE 2 END                        AS flow_direction_type,   -- 资金方向：1 入账 / 2 出账（同离线）
    CAST(f.amount AS DECIMAL(18,6)) / 100                            AS change_amt,   -- 变动金额（元）
    CAST(f.balance_before AS DECIMAL(18,6)) / 100                    AS balance_before_amt,   -- 变动前余额（元）
    CAST(f.balance_after AS DECIMAL(18,6)) / 100                     AS balance_after_amt,   -- 变动后余额（元）
    f.related_no,   -- 关联业务号
    f.payment_batch_no,   -- 关联支付批次号
    -- 以下为报表归属列：只有商户 / 分销商账户行有值，平台等其他账户为空（与离线合并表一致，余额报表按 report_code IS NOT NULL 取数）
    IF(@@M@@, a.subject_id, NULL)                                    AS merchant_tenant_id,   -- 本方商户租户ID
    IF(@@M@@, COALESCE(fz.release_event_type, fz2.release_event_type), NULL) AS frozen_event_type,   -- 冻结事件（解冻流水：核销 / 退款）
    IF(@@M@@, COALESCE(IF(COALESCE(r1.spec_qty, -1) >= COALESCE(r0.spec_qty, -1), r1.report_code, r0.report_code), 'UNCLASSIFIED'), NULL)         AS report_code,   -- 归属报表；未命中规则 = 待归类
    IF(@@M@@, COALESCE(IF(COALESCE(r1.spec_qty, -1) >= COALESCE(r0.spec_qty, -1), r1.measure_code, r0.measure_code), 'UNCLASSIFIED'), NULL)        AS measure_code,   -- 归属列编码（同离线）；未命中规则 = 待归类
    IF(@@M@@, COALESCE(IF(COALESCE(r1.spec_qty, -1) >= COALESCE(r0.spec_qty, -1), r1.fee_type_name, r0.fee_type_name), f.flow_type), NULL)          AS fee_type_name,   -- 费用类型；未命中规则显示流水类型
    IF(@@M@@, IF(f.amount >= 0, '流入', '支出'), NULL)                AS direction_name,   -- 收支方向（明细筛选）
    IF(@@M@@, CASE WHEN f.flow_type IN ('RECHARGE', 'WITHDRAW', 'FEE', 'RESOURCE', 'FREEZE', 'UNFREEZE') THEN 0
         WHEN f.amount >= 0 THEN IF(pi.pay_direction_type = 'INBOUND', 0, COALESCE(pi.payer_tenant_id, 0)) ELSE COALESCE(po.payee_tenant_id, 0) END, NULL) AS counterparty_tenant_id,   -- 对方商户；银行 / 平台 / 本方 / 散客（游客直付）为 0，同离线
    IF(@@M@@, CASE WHEN f.flow_type IN ('RECHARGE', 'WITHDRAW') THEN 'BANK' WHEN f.flow_type IN ('FEE', 'RESOURCE') THEN 'PLATFORM'
         WHEN f.flow_type IN ('FREEZE', 'UNFREEZE') THEN 'SELF'
         WHEN f.amount >= 0 THEN IF(pi.pay_direction_type = 'INBOUND', 'CUSTOMER', 'DISTRIBUTOR') ELSE 'SUPPLIER' END, NULL) AS counterparty_type,   -- 对方类型
    IF(@@M@@, COALESCE(pi.order_group_no, po.order_group_no), NULL)  AS biz_order_no,   -- 业务订单号
    DATE_FORMAT(CURRENT_TIMESTAMP, 'yyyy-MM-dd HH:mm:ss')            AS etl_time   -- 写入时间（与离线 etl_time 同格式）
FROM ods_fin_fund_flow_rt f
LEFT JOIN dim_fin_account_lookup FOR SYSTEM_TIME AS OF f.proc_time AS a   -- 关联账户维度（维表查找）：全部账户都保留，同离线
  ON a.account_no = f.account_no
LEFT JOIN dwd_fin_frozen_rt_lookup FOR SYSTEM_TIME AS OF f.proc_time AS fz   -- 解冻流水关联冻结记录，取冻结原因（核销 / 退款）；同离线只认已释放的冻结
  ON f.flow_type = 'UNFREEZE' AND fz.account_no = f.account_no AND fz.frozen_no = f.related_no AND fz.frozen_status = 'RELEASED'
LEFT JOIN dwd_fin_frozen_rt_lookup FOR SYSTEM_TIME AS OF f.proc_time AS fz2   -- 同离线的兜底：related_no 填的是票号时按（账户, 票号）找冻结记录
  ON f.flow_type = 'UNFREEZE' AND fz2.account_no = f.account_no AND fz2.ticket_no = f.related_no AND fz2.frozen_status = 'RELEASED'
-- 规则视图 dim_fin_report_rule_first（建在规则表所在库，JDBC lookup 表指向它）：把离线「命中多条取最具体」预先算好，
-- 每个（流水类型, 费用项, 方向, 冻结事件）组合只留一条，方向 / 冻结事件展开成具体值：
--   CREATE VIEW dim_fin_report_rule_first AS
--   SELECT flow_type, fee_item_code, direction_type, frozen_event_type, report_code, measure_code, fee_type_name, spec_qty FROM (
--     SELECT r.flow_type, r.fee_item_code, d.v AS direction_type, e.v AS frozen_event_type, r.report_code, r.measure_code, r.fee_type_name,
--            IF(r.frozen_event_type <> '', 4, 0) + IF(r.direction_type <> '', 2, 0) + IF(r.fee_item_code <> '', 1, 0) AS spec_qty,   -- 具体程度，同离线排序
--            ROW_NUMBER() OVER (PARTITION BY r.flow_type, r.fee_item_code, d.v, e.v
--                               ORDER BY (r.frozen_event_type <> '') DESC, (r.direction_type <> '') DESC) AS rn
--     FROM dim_fin_report_rule_f r
--     JOIN (SELECT 'IN' AS v UNION ALL SELECT 'OUT') d ON r.direction_type IN ('', d.v)
--     JOIN (SELECT '' AS v UNION ALL SELECT 'VERIFY' UNION ALL SELECT 'REFUND') e ON r.frozen_event_type IN ('', e.v)
--     WHERE r.source_type = 'FUND_FLOW'
--   ) z WHERE rn = 1;
-- 按具体费用项查一条（r1）、按费用项 = '' 的通用规则查一条（r0），取 spec_qty 大的：与离线「带冻结事件 > 带方向 > 带费用项」完全一致
LEFT JOIN dim_fin_report_rule_first_lookup FOR SYSTEM_TIME AS OF f.proc_time AS r1
  ON r1.flow_type = f.flow_type AND r1.fee_item_code = COALESCE(f.fee_item, '') AND r1.direction_type = IF(f.amount >= 0, 'IN', 'OUT')
 AND r1.frozen_event_type = COALESCE(fz.release_event_type, fz2.release_event_type, '')
LEFT JOIN dim_fin_report_rule_first_lookup FOR SYSTEM_TIME AS OF f.proc_time AS r0
  ON r0.flow_type = f.flow_type AND r0.fee_item_code = '' AND r0.direction_type = IF(f.amount >= 0, 'IN', 'OUT')
 AND r0.frozen_event_type = COALESCE(fz.release_event_type, fz2.release_event_type, '')
LEFT JOIN dwd_fin_payment_rt_lookup FOR SYSTEM_TIME AS OF f.proc_time AS pi   -- 入账流水关联支付单，取付款方（交易对手）
  ON f.amount >= 0 AND pi.batch_no = f.payment_batch_no AND pi.payee_account_no = f.account_no
LEFT JOIN dwd_fin_payment_rt_lookup FOR SYSTEM_TIME AS OF f.proc_time AS po   -- 出账流水关联支付单，取收款方（交易对手）
  ON f.amount < 0 AND po.batch_no = f.payment_batch_no AND po.payer_account_no = f.account_no
WHERE f.op_type = 'I'   -- 流水只增不改，只取新增
) q;
""".replace('@@M@@', "a.account_type IN ('MERCHANT', 'DISTRIBUTOR')"))
ETL['dwd_ord_ticket_rt'] = ('flink', hdr('dwd.dwd_ord_ticket_rt', '实时票明细（今日出票 / 变更）',
    ['今天新出的票离线 T+1 才有：实时订单资金明细的按票分摊、产品 / 票种维度从这里取今天的票', '子单属性查业务库只读从库（JDBC 维表），刚下的单主从延迟查不到时重试；SPU 查 SKU 维表',
     'travel_date = 变更日（update_time）：当天有变更的票都在当天分区，取数方按票号取最新一版'],
    ['CDC 变更流，按（票号, travel_date）upsert；只保留今日 + 昨日分区']) + """
INSERT INTO sr_dwd_ord_ticket_rt
SELECT /*+ LOOKUP('table'='o', 'retry-predicate'='lookup_miss', 'retry-strategy'='fixed_delay', 'fixed-delay'='2s', 'max-attempts'='3') */
    DATE_FORMAT(t.update_time, 'yyyyMMdd')                           AS travel_date,
    t.ticket_no,
    t.order_no,
    o.order_group_no,
    o.seller_tenant_id,
    o.sku_id,
    s.spu_id,
    CAST(o.unit_price AS DECIMAL(18,6)) / 100                        AS unit_price_amt,
    t.ticket_status,
    CAST(t.create_time AS STRING)                                    AS issue_time,
    t.proc_time                                                      AS event_time
FROM ods_ord_ticket_rt t
LEFT JOIN pft_order.t_order FOR SYSTEM_TIME AS OF t.proc_time AS o   -- 子单：聚合单号、卖家、SKU、单价（业务库只读从库 JDBC 维表）
  ON o.order_no = t.order_no
LEFT JOIN dim_prd_sku_lookup FOR SYSTEM_TIME AS OF t.proc_time AS s  -- SKU 维表取 SPU
  ON s.sku_id = o.sku_id
WHERE t.op_type <> 'D';
""")
ETL['dwd_fin_refund_payment_rt'] = ('flink', hdr('dwd.dwd_fin_refund_payment_rt', '实时退款明细（按支付记录）',
    ['与离线 dwd_fin_refund_payment_di 同字段；finish_time = 明细状态变为 SUCCESS 的 binlog 时间', '聚合单号 / 支付方式 / 方向按支付记录号查业务库（原支付可能早于实时表保留期）',
     'travel_date = 变更日（update_time），取数按 finish_time 过滤'], ['CDC 变更流，按（退款明细号, travel_date）upsert；业务库 JDBC 维表缓存 10 分钟']) + """
INSERT INTO sr_dwd_fin_refund_payment_rt
SELECT
    DATE_FORMAT(d.update_time, 'yyyyMMdd')                           AS travel_date,   -- 变更日：今天成功的退款都在今天分区（发起可能在几天前）
    d.id                                                             AS refund_detail_id,
    d.refund_detail_no, d.refund_no, d.payment_no,
    CAST(d.refund_amount AS DECIMAL(18,6)) / 100                     AS refund_amt,
    d.refund_channel                                                 AS refund_channel_type,
    d.refund_transaction_no,
    d.refund_detail_status,
    d.tenant_id,
    CAST(d.create_time AS STRING)                                    AS create_time,
    CAST(d.update_time AS STRING)                                    AS update_time,
    p.order_group_no,
    p.pay_method                                                     AS pay_method_type,
    p.pay_direction                                                  AS pay_direction_type,
    IF(d.refund_detail_status = 'SUCCESS', CAST(d.binlog_time AS STRING), CAST(NULL AS STRING)) AS finish_time,   -- 退款到账时间：只有明细状态为 SUCCESS 才有值；处理中 / 失败的退款没有到账时间，置 NULL 属正常（下游只取 SUCCESS）
    d.proc_time                                                      AS event_time
FROM ods_ord_refund_detail_rt d
LEFT JOIN pft_payment.t_payment_record FOR SYSTEM_TIME AS OF d.proc_time AS p   -- 原支付可能在两天前（实时支付表已过期），查业务库只读从库
  ON p.payment_no = d.payment_no;
""")

ETL['dwd_ord_refund_ticket_rt'] = ('flink', hdr('dwd.dwd_ord_refund_ticket_rt', '实时退款票明细（今日发起 / 变更的退款单拆票）',
    ['今天发起、今天退完的退款单离线 T+1 才有：实时订单资金明细的「本期退 / 本期退回」要按票冲减，被退的票从这里取',
     '与离线 dwd_ord_refund_ticket_di 同口径：refund_items 是 JSON 数组 [{orderNo, ticketNos[], amount}]，先展开子单、再展开票号，一行一张票；本票退款金额 = 子单退款金额（分）÷ 票数 ÷ 100',
     'travel_date = 变更日（update_time）：当天有变更的退款单都在当天分区，取数方按（退款单, 票）取最大金额（与离线一致）'],
    ['CDC 变更流，按（退款单号, 票号, travel_date）upsert；只保留今日 + 昨日分区', 'JSON 只在流上解析一次，StarRocks 侧每分钟的重算直接读展开后的行']) + """
INSERT INTO sr_dwd_ord_refund_ticket_rt
SELECT
    DATE_FORMAT(r.update_time, 'yyyyMMdd')                           AS travel_date,   -- 变更日
    r.refund_no,
    k.ticket_no,                                                                       -- refund_items[*].ticketNos[*]
    r.order_group_no,
    JSON_VALUE(i.item, '$.orderNo')                                  AS order_no,      -- 子单号
    r.refund_type,
    r.refund_status,
    CAST(CAST(JSON_VALUE(i.item, '$.amount' RETURNING BIGINT) AS DECIMAL(18,6))
         / NULLIF(CARDINALITY(JSON_QUERY(i.item, '$.ticketNos' RETURNING ARRAY<STRING>)), 0) / 100 AS DECIMAL(18,6)) AS refund_amt,   -- 子单退款金额（分）÷ 票数 ÷ 100，与离线同口径
    CAST(r.create_time AS STRING)                                    AS apply_time,
    r.tenant_id,
    r.proc_time                                                      AS event_time
FROM ods_ord_refund_order_rt r
CROSS JOIN UNNEST(JSON_QUERY(r.refund_items, '$' RETURNING ARRAY<STRING>)) AS i (item)                -- 展开子单：一行 = refund_items 里的一个元素
CROSS JOIN UNNEST(JSON_QUERY(i.item, '$.ticketNos' RETURNING ARRAY<STRING>)) AS k (ticket_no)         -- 再展开票号：一行 = 一张被退的票
WHERE r.binlog_op_type <> 'D';   -- 剔除源库已删除的记录（与离线一致）
""")

ETL['dws_fin_merchant_unsettled_df'] = ('hive', hdr('dws.dws_fin_merchant_unsettled_df', '预收预付在途快照',
    ['粒度：1 行 = 1 本方商户 × 1 报表（预收 / 预付）× 1 张票，只保留在途金额不为 0 的票（归零即出快照）',
     '今日在途 = 昨日快照 + 今日预收 / 预付明细的余额影响（收 / 付 +，退 / 退回 / 转实收 / 转实付 −，含当日入账的调整行）',
     '期初 = 区间首日前一天的快照，期末 = 区间末日的快照（5.7）；按票保留全部订单维度，所以按任意维度拆分期初 / 期末都成立',
     '订单维度以首次进入快照时为准（昨日有就用昨日的）；当日首次出现的票取「首笔收 / 付」那一行的维度（票数记在那一行），'
     '组合支付不会因为各笔支付方式不同而取到任意一笔'],
    ['只读昨日快照一个分区 + 今日明细一个分区，不回扫历史',
     '今日明细按票一次开窗（金额 / 票数求和 + 取首笔），不对十几个维度逐列 MAX']) + f"""
WITH n AS (   -- 今日变动：每张票一行
    SELECT *
    FROM (SELECT merchant_tenant_id, report_code, ticket_no, order_no,
                 {(','+chr(10)+'                 ').join(', '.join(DIMS[i:i+5]) for i in range(0, len(DIMS), 5))},
                 SUM(balance_effect_amt) OVER w AS chg_amt,   -- 今日余额影响合计（带符号）
                 SUM(ticket_net_qty) OVER w     AS chg_qty,   -- 今日票数变动（收 / 付 +1，退 / 退回 −1，结转 0）
                 -- 首笔收 / 付那一行排第一（只有它的 ticket_net_qty = 1）；当天只有退 / 结转的票按时间取第一行
                 ROW_NUMBER() OVER (PARTITION BY merchant_tenant_id, report_code, ticket_no
                                    ORDER BY ticket_net_qty DESC, event_time, fund_event_id) AS rn
          FROM dwd.dwd_fin_merchant_order_fund_di
          WHERE travel_date = '${{bizdate}}'                              -- 今日分区（正常行 + 当日入账的调整行）
            AND report_code IN ('ADV_RECEIPT', 'ADV_PAYMENT')
          WINDOW w AS (PARTITION BY merchant_tenant_id, report_code, ticket_no)) t
    WHERE rn = 1
),
p AS (   -- 昨日在途快照（全列）
    SELECT * FROM dws.dws_fin_merchant_unsettled_df WHERE travel_date = {Y}
)
INSERT OVERWRITE TABLE dws.dws_fin_merchant_unsettled_df PARTITION (travel_date = '${{bizdate}}')
SELECT
    COALESCE(p.merchant_tenant_id, n.merchant_tenant_id)            AS merchant_tenant_id,
    COALESCE(p.report_code, n.report_code)                          AS report_code,
    COALESCE(p.ticket_no, n.ticket_no)                              AS ticket_no,
    -- 维度整行取一边：昨日快照里有这张票就全部沿用（首次进入时的值），否则全部取今日首笔；不逐列 COALESCE，避免两边拼出一行
    {"IF(p.ticket_no IS NULL, n.order_no, p.order_no)".ljust(80)} AS order_no,
    {(','+chr(10)+'    ').join(f"IF(p.ticket_no IS NULL, n.{d}, p.{d})".ljust(80) + f' AS {d}' for d in DIMS)},
    COALESCE(p.unsettled_amt, 0) + COALESCE(n.chg_amt, 0)           AS unsettled_amt,          -- 日终在途金额（期末预收 / 期末预付）
    COALESCE(p.unsettled_ticket_qty, 0) + COALESCE(n.chg_qty, 0)    AS unsettled_ticket_qty,   -- 日终在途票数
    COALESCE(p.first_event_date, '${{bizdate}}')                     AS first_event_date,       -- 首次进入在途的日期
    {NOW} AS etl_time
FROM n
FULL OUTER JOIN p
  ON p.merchant_tenant_id = n.merchant_tenant_id AND p.report_code = n.report_code AND p.ticket_no = n.ticket_no
WHERE COALESCE(p.unsettled_amt, 0) + COALESCE(n.chg_amt, 0) <> 0;   -- 金额是 DECIMAL，归零即精确为 0，不用 ROUND
""")
HAND.add('dws_fin_merchant_unsettled_df')

# ---- 报表视图：建视图 + 授权（视图不落数据、不进调度）
VIEW_ROLE = 'fin_report_reader'
_VA = {'merchant_tenant_id': 'mt', 'spu_id': 'spu', 'sku_id': 'sku', 'seller_staff_id': 'st', 'payer_tenant_id': 'pr', 'payee_tenant_id': 'pe', 'counterparty_tenant_id': 'cp'}


def view_sql(name, cn, src, fields, where, why, colname=False):
    nm = {VIEW_NAMES[k][0]: k for k in VIEW_NAMES}
    ids = [nm[f[0]] for f in fields if f[0] in nm]
    dims = list(dict.fromkeys(VIEW_NAMES[k][2] for k in ids))
    ex = {'report_column_name': 'c.column_name', 'balance_in_amt': 'IF(f.change_amt > 0, f.change_amt, 0)', 'balance_out_amt': 'IF(f.change_amt < 0, -f.change_amt, 0)'}
    def expr(f):
        if f[0] in nm:
            k = nm[f[0]]
            return f'{_VA[k]}.{VIEW_NAMES[k][4]}'
        return ex.get(f[0], f'f.{f[0]}')
    def short(x):   # 字段注释取第一句（冒号前）；截断处留下未闭合的括号时截到括号前
        x = x.split('；')[0].split('：')[0]
        return x[:x.rindex('（')].rstrip('，, ') if x.count('（') > x.count('）') else x
    sel = [expr(f) + ('' if expr(f).endswith('.' + f[0]) else f' AS {f[0]}') + (',' if i < len(fields) - 1 else '') + f'   -- {short(f[3])}' for i, f in enumerate(fields)]
    rd = ('WITH rd AS (   -- 各维表服务副本最近一个就绪分区（数据就绪登记表；维表副本只同步当前版本）\n    SELECT ' +
          ',\n           '.join(f"MAX(IF(table_name = '{d}', biz_date, NULL)) AS dt_{d.split('.')[1]}" for d in dims) +
          f"\n    FROM dim.dim_opr_data_ready_f\n    WHERE ready_status = 'READY' AND table_name IN ({', '.join(repr(d) for d in dims)})\n)\n")
    joins = (['CROSS JOIN rd'] + (["LEFT JOIN dim.dim_fin_report_column_f c   -- 报表列名：每个（报表, 归属列编码）恰好落在一个启用的期间列（质检保证，不会放大行数）\n"
                                    "       ON c.report_code = f.report_code AND c.measure_code = f.measure_code AND c.column_type = 'PERIOD' AND c.column_status = 'ACTIVE'"] if colname else [])
             + [f"LEFT JOIN {VIEW_NAMES[k][2]} {_VA[k]}   -- {VIEW_NAMES[k][1]}\n       ON {_VA[k]}.{VIEW_NAMES[k][3]} = f.{k} AND {_VA[k]}.travel_date = rd.dt_{VIEW_NAMES[k][2].split('.')[1]} AND {_VA[k]}.end_date = '9999-12-31'" for k in ids])
    return (hdr(f'ads.{name}', cn, why, ['不落数据：查询时按视图定义读服务表，按 travel_date / merchant_tenant_id 过滤会下推到服务表（分区裁剪 + 排序键前缀）',
                                          '维表服务副本只有几千到几十万行，关联走广播；就绪分区一行 CROSS JOIN，不逐行子查询'])
            + f"\n-- ① 建视图（上线前执行；可重复执行）。改口径改服务表加工 / 归属规则 / 列定义，视图不用动\nCREATE OR REPLACE VIEW ads.{name}\nCOMMENT '{cn}'\nAS\n{rd}SELECT "
            + '\n       '.join(sel) + f"\nFROM {src} f   -- 明细服务表：今日实时 + 历史 T+1 覆盖\n" + '\n'.join(joins) + f"\nWHERE {where[0]};   -- {where[1]}\n\n"
            f"-- ② 授权：分析 / BI 角色只授视图，不授 dwd / dim 底表（StarRocks 查视图只校验视图本身的 SELECT 权限）\n"
            f"--    视图含全部商户：只开给平台内部财务 / 分析；商户侧（租户）只能经报表服务查（服务端按 :mid 隔离），不直接开放视图\n"
            f"CREATE ROLE IF NOT EXISTS {VIEW_ROLE};\nGRANT SELECT ON VIEW ads.{name} TO ROLE {VIEW_ROLE};\n")


_VWHY = ['对外入口：分析 / BI 只授本视图；口径与报表服务同一份（同一服务表、同一归属规则与列定义），不另写一套',
         '今日数据实时、历史由离线 T+1 覆盖（以离线为准）；关账后的更正以调整行出现（adjust_batch_no ≠ NONE），按 travel_date 汇总即当期口径']
for _v, _cn, _rc, _side, _q in ORDER_VIEWS:
    _fs = next(x['fields'] for x in T if x['name'] == f'ads.{_v}')
    ETL[_v] = ('starrocks', view_sql(_v, _cn, 'dwd.dwd_fin_merchant_order_fund_rt', _fs, (f"f.report_code = '{_rc}'", '固定报表'), _VWHY + [f'按 report_column_name 分组求和 balance_effect_amt = 报表各期间列（{_rc}）；期初 / 期末是时点值，不在明细视图里'], colname=True))
ETL['ads_fin_balance_detail_v'] = ('starrocks', view_sql('ads_fin_balance_detail_v', '余额报表明细视图', 'dwd.dwd_fin_balance_detail_rt',
    next(x['fields'] for x in T if x['name'] == 'ads.ads_fin_balance_detail_v'), ('f.report_code IS NOT NULL', '本方账本（商户 / 分销商账户）的全部流水'),
    _VWHY[:1] + ['余额报表范围 = 本方账本全部流水：SUM(balance_in_amt) / SUM(balance_out_amt) = 资金流入 / 流出；费用收支报表 = report_code = EXPENSE 的行；待归类 = UNCLASSIFIED']))


# ---------------------------------------------------------------- 质量规则（第八章勾稽 + 通用）
# 报表服务直接查明细服务表 + 日终快照（不落定制 ADS），勾稽在明细 / 快照上做
_Y = "DATE_FORMAT(DATE_SUB(TO_DATE('${bizdate}', 'yyyyMMdd'), 1), 'yyyyMMdd')"
DQ = [
    ('dws_fin_merchant_unsettled_df', '一致性', '勾稽 1 / 2 · 预收 / 预付结转：昨日在途 + 今日余额影响（收 / 付 +，退 / 退回 / 转实收 / 转实付 −）= 今日在途（按商户 × 报表）', '强', '阻断下游', 'bad_cnt = 0', '第八章 1、2；报表期初 / 期末都由快照 + 明细累计得出，这条不过则所有时点值不可信',
     "SELECT COUNT(*) AS bad_cnt FROM (\n  SELECT merchant_tenant_id, report_code, SUM(amt) AS diff FROM (\n"
     "    SELECT merchant_tenant_id, report_code, unsettled_amt AS amt FROM dws.dws_fin_merchant_unsettled_df WHERE travel_date = '${bizdate}'\n"
     "    UNION ALL SELECT merchant_tenant_id, report_code, -unsettled_amt FROM dws.dws_fin_merchant_unsettled_df WHERE travel_date = " + _Y + "\n"
     "    UNION ALL SELECT merchant_tenant_id, report_code, -balance_effect_amt FROM dwd.dwd_fin_merchant_order_fund_di\n"
     "      WHERE travel_date = '${bizdate}' AND report_code IN ('ADV_RECEIPT', 'ADV_PAYMENT')\n"
     "  ) t GROUP BY merchant_tenant_id, report_code HAVING ABS(SUM(amt)) > 0.01\n) x;"),
    ('dwd_fin_balance_detail_di', '一致性', '勾稽 3 · 余额闭合（按账本）：昨日日终余额 + 今日变动合计 = 今日日终余额（账户余额快照）', '强', '阻断下游', 'bad_cnt = 0', '第八章 3；余额报表期初 / 期末 = 账户快照 + 流水累计',
     "SELECT COUNT(*) AS bad_cnt FROM (\n  SELECT account_no, SUM(amt) AS diff FROM (\n"
     "    SELECT account_no, closing_balance_amt AS amt FROM dws.dws_fin_account_balance_df WHERE travel_date = '${bizdate}'\n"
     "    UNION ALL SELECT account_no, -closing_balance_amt FROM dws.dws_fin_account_balance_df WHERE travel_date = " + _Y + "\n"
     "    UNION ALL SELECT account_no, -change_amt FROM dwd.dwd_fin_balance_detail_di WHERE travel_date = '${bizdate}'   -- 快照含全部账户，变动也取全部账户\n"
     "  ) t GROUP BY account_no HAVING ABS(SUM(amt)) > 0.01\n) x;"),
    ('dwd_fin_balance_detail_di', '有效性', '待归类流水为 0（未定义费用项不得默认归类）', '弱', '告警', 'cnt = 0', '5.5；有则进「待归类流水」清单，补规则后重跑当日',
     "SELECT COUNT(*) AS cnt FROM dwd.dwd_fin_balance_detail_di WHERE travel_date = '${bizdate}' AND report_code = 'UNCLASSIFIED';"),
    ('dwd_fin_merchant_order_fund_di', '一致性', '退款联动：下游预收冲减时，有上游的票本方预付也须冲减', '强', '告警', 'bad_cnt = 0', '5.2：只冲预收不冲预付会让预付挂死账',
     "SELECT COUNT(*) AS bad_cnt FROM (\n  SELECT merchant_tenant_id, ticket_no, SUM(IF(measure_code = 'REFUND', 1, 0)) AS r_in, SUM(IF(measure_code = 'RETURN', 1, 0)) AS r_out,\n"
     "         MAX(IF(payee_type = 'SUPPLIER', 1, 0)) AS has_up\n  FROM dwd.dwd_fin_merchant_order_fund_di WHERE travel_date = '${bizdate}' AND adjust_batch_no = 'NONE' AND measure_code IN ('REFUND', 'RETURN')\n"
     "  GROUP BY merchant_tenant_id, ticket_no\n) x WHERE has_up = 1 AND r_in > 0 AND r_out = 0;"),
    ('dwd_fin_merchant_order_fund_di', '一致性', '支付全部入账且按票分摊无损：今天支付的每笔记录，收侧 RECEIVE、付侧（采购付款）PAY 落到票上的合计都 = 支付金额', '强', '告警', 'bad_cnt = 0',
     '聚合单支付按票单价分摊；左关联：找不到票（出票晚于支付、票不在回看窗口内）导致整笔没入账的也会报出来，内关联会把它漏掉',
     "SELECT COUNT(*) AS bad_cnt FROM (\n"
     "  SELECT p.payment_no, s.measure_code, p.pay_amt, COALESCE(f.amt, 0) AS booked_amt\n"
     "  FROM (SELECT payment_no, MAX(pay_amt) AS pay_amt, MAX(pay_direction_type) AS pay_direction_type FROM dwd.dwd_fin_payment_di\n"
     "        WHERE travel_date = '${bizdate}' AND DATE_FORMAT(pay_time, 'yyyyMMdd') = '${bizdate}'   -- 今天支付、今天入仓的（迟到的次日核）\n"
     "          AND pay_status IN ('PAID', 'PARTIAL_REFUNDED', 'REFUNDED') GROUP BY payment_no) p\n"
     "  JOIN (SELECT 'RECEIVE' AS measure_code UNION ALL SELECT 'PAY') s ON s.measure_code = 'RECEIVE' OR p.pay_direction_type = 'OUTBOUND'   -- 每笔都有收侧；采购付款另有付侧\n"
     "  LEFT JOIN (SELECT source_no, measure_code, SUM(event_amt) AS amt FROM dwd.dwd_fin_merchant_order_fund_di\n"
     "             WHERE travel_date = '${bizdate}' AND adjust_batch_no = 'NONE' AND source_type = 'PAYMENT' GROUP BY source_no, measure_code) f\n"
     "    ON f.source_no = p.payment_no AND f.measure_code = s.measure_code\n"
     ") x WHERE ABS(pay_amt - booked_amt) > 0.000001;"),
    ('dwd_fin_merchant_order_fund_di', '唯一性', '主键唯一（fund_event_id）', '强', '阻断下游', 'dup_cnt = 0', '重复会让报表翻倍',
     "SELECT COUNT(*) AS dup_cnt FROM (\n  SELECT fund_event_id, COUNT(*) AS c FROM dwd.dwd_fin_merchant_order_fund_di WHERE travel_date = '${bizdate}' GROUP BY fund_event_id HAVING c > 1\n) t;"),
    ('dwd_fin_merchant_order_fund_di', '完整性', '本方商户、报表、列、费用类型非空', '强', '阻断下游', 'null_cnt = 0', '',
     "SELECT COUNT(*) AS null_cnt FROM dwd.dwd_fin_merchant_order_fund_di WHERE travel_date = '${bizdate}'\n  AND (merchant_tenant_id IS NULL OR report_code IS NULL OR measure_code IS NULL OR fee_type_name IS NULL);"),
    ('dwd_fin_balance_detail_di', '唯一性', '主键唯一（flow_no）', '强', '阻断下游', 'dup_cnt = 0', '双式记账只取本方账户，一条流水只出现一次',
     "SELECT COUNT(*) AS dup_cnt FROM (\n  SELECT flow_no, COUNT(*) AS c FROM dwd.dwd_fin_balance_detail_di WHERE travel_date = '${bizdate}' GROUP BY flow_no HAVING c > 1\n) t;"),
    ('dwd_fin_balance_detail_di', '一致性', '快照余额连续：同一账本相邻两笔，后一笔变动前余额 = 前一笔变动后余额', '弱', '告警', 'bad_cnt = 0', '5.7：余额列是快照值；不连续说明流水缺失或 balance 口径不是可用余额',
     "SELECT COUNT(*) AS bad_cnt FROM (\n  SELECT balance_before_amt, LAG(balance_after_amt) OVER (PARTITION BY account_no ORDER BY flow_time, flow_no) AS prev_after\n"
     "  FROM dwd.dwd_fin_balance_detail_di WHERE travel_date = '${bizdate}'\n) x WHERE prev_after IS NOT NULL AND ABS(balance_before_amt - prev_after) > 0.01;"),
    ('dws_fin_merchant_unsettled_df', '有效性', '在途金额不为负', '弱', '告警', 'neg_cnt = 0', '为负说明退款 / 核销先于收付入仓（迟到）或分摊误差',
     "SELECT COUNT(*) AS neg_cnt FROM dws.dws_fin_merchant_unsettled_df WHERE travel_date = '${bizdate}' AND unsettled_amt < -0.01;"),
    ('dws_fin_merchant_unsettled_df', '一致性', '全量回算（每周一）：明细从头累计的余额影响 = 当日快照（按商户 × 报表）', '强', '阻断下游', 'bad_cnt = 0',
     '快照每天只读 T-1 快照 + 当日明细（自依赖递推），某天补数 / 重跑漏了会一直带下去；每周用全量明细回算一次兜底，不过则从出错日起按天重跑快照',
     "SELECT COUNT(*) AS bad_cnt FROM (\n  SELECT merchant_tenant_id, report_code, SUM(balance_effect_amt) AS v FROM dwd.dwd_fin_merchant_order_fund_di\n"
     "  WHERE travel_date <= '${bizdate}' AND report_code IN ('ADV_RECEIPT', 'ADV_PAYMENT') GROUP BY 1, 2\n) h\n"
     "FULL OUTER JOIN (\n  SELECT merchant_tenant_id, report_code, SUM(unsettled_amt) AS v FROM dws.dws_fin_merchant_unsettled_df WHERE travel_date = '${bizdate}' GROUP BY 1, 2\n) s\n"
     "  ON s.merchant_tenant_id = h.merchant_tenant_id AND s.report_code = h.report_code\n"
     "WHERE DAYOFWEEK(TO_DATE(FROM_UNIXTIME(UNIX_TIMESTAMP('${bizdate}', 'yyyyMMdd')))) = 2   -- 只在周一跑（全量回扫成本高）\n"
     "  AND ABS(COALESCE(h.v, 0) - COALESCE(s.v, 0)) > 0.01;"),
    ('dws_fin_merchant_unsettled_df', '唯一性', '粒度唯一（merchant_tenant_id + report_code + ticket_no）', '强', '阻断下游', 'dup_cnt = 0', '',
     "SELECT COUNT(*) AS dup_cnt FROM (\n  SELECT merchant_tenant_id, report_code, ticket_no, COUNT(*) AS c FROM dws.dws_fin_merchant_unsettled_df WHERE travel_date = '${bizdate}' GROUP BY 1, 2, 3 HAVING c > 1\n) t;"),
]
_COLRPT = "report_code IN (SELECT report_code FROM dim.dim_fin_report_column_f WHERE column_status = 'ACTIVE')"   # 有列定义的报表
DQ += [
    ('dim_fin_report_column_f', '完整性', '列定义覆盖归属规则：有列定义的报表，归属规则里出现的每个（归属列编码, 方向）都恰好落在一个启用的期间列上（* 列按方向覆盖全部编码）', '强', '阻断下游', '0 行',
     '漏挂：该动作的金额进了期初 / 期末却不在任何列里（期初 + 各列 ≠ 期末）；重复挂：一笔钱算进两列。新增归属规则时须同步挂列；其中项（ITEM）不参与',
     "SELECT r.report_code, r.measure_code, r.direction_type, COUNT(DISTINCT c.column_code) AS column_cnt\n"
     "FROM (SELECT DISTINCT report_code, measure_code, direction_type FROM dim.dim_fin_report_rule_f WHERE " + _COLRPT + ") r\n"
     "LEFT JOIN dim.dim_fin_report_column_f c\n"
     "       ON c.report_code = r.report_code AND c.column_type = 'PERIOD' AND c.column_status = 'ACTIVE'\n"
     "      AND (c.measure_code = r.measure_code OR c.measure_code = '*')   -- * = 报表范围内的全部流水\n"
     "      AND (c.direction_type = '' OR r.direction_type = '' OR c.direction_type = r.direction_type)   -- 方向列只收同方向的动作\n"
     "GROUP BY r.report_code, r.measure_code, r.direction_type\nHAVING COUNT(DISTINCT c.column_code) <> 1;"),
    ('dim_fin_report_column_f', '有效性', '列定义里的归属列编码（期间列 / 其中项）在归属规则里存在且方向相符；时点列不带编码、不带方向', '强', '阻断下游', '0 行',
     '期间列挂了规则里没有的编码，或方向与规则相反，多半是录入错，该列会恒为 0；* 不对照规则（报表范围内全部流水）',
     "SELECT c.report_code, c.column_code, c.column_type, c.measure_code, c.direction_type\nFROM dim.dim_fin_report_column_f c\n"
     "LEFT JOIN (SELECT DISTINCT report_code, measure_code, direction_type FROM dim.dim_fin_report_rule_f) r\n"
     "       ON r.report_code = c.report_code AND r.measure_code = c.measure_code AND (c.direction_type = '' OR r.direction_type = '' OR r.direction_type = c.direction_type)\n"
     "WHERE c.column_status = 'ACTIVE'\n"
     "  AND ((c.column_type IN ('PERIOD', 'ITEM') AND c.measure_code <> '*' AND r.report_code IS NULL)\n"
     "       OR (c.column_type IN ('PERIOD', 'ITEM') AND c.measure_code = '')\n"
     "       OR (c.column_type IN ('OPEN', 'CLOSE') AND (c.measure_code <> '' OR c.direction_type <> '')));"),
    ('dim_fin_report_column_f', '有效性', '列定义格式：列编码只含小写字母 / 数字 / 下划线；列类型、方向、状态在枚举内；同一列的列名 / 类型 / 方向 / 顺序一致', '强', '阻断下游', '0 行',
     '列编码会作为字段名拼进报表 SQL，格式不对报表服务直接拒绝（白名单校验）；同一列多行定义不一致时界面无法确定列头',
     "SELECT report_code, column_code\nFROM dim.dim_fin_report_column_f\nGROUP BY report_code, column_code\n"
     "HAVING SUM(IF(column_code RLIKE '^[a-z][a-z0-9_]{0,62}$', 0, 1)) > 0\n"
     "    OR SUM(IF(column_type IN ('OPEN', 'PERIOD', 'CLOSE', 'ITEM') AND direction_type IN ('', 'IN', 'OUT') AND column_status IN ('ACTIVE', 'INACTIVE'), 0, 1)) > 0\n"
     "    OR COUNT(DISTINCT column_name) > 1 OR COUNT(DISTINCT column_type) > 1 OR COUNT(DISTINCT direction_type) > 1 OR COUNT(DISTINCT sort_no) > 1;"),
]
_RL = ', '.join(f"'{x[0]}'" for x in READY_TABLES) + ', ' + ', '.join(f"'dim.{d}'" for d in READY_DIMS)
_RC = [x[0] for x in READY_TABLES] + [f'dim.{d}' for d in READY_DIMS]   # 登记的 StarRocks 分区表
_RF = [d for d, k, *_ in SR_DIMS if k == 'f']                               # 不登记的全量维表副本
DQ += [
    ('dim_opr_data_ready_f', '及时性', '数据就绪 SLA：报表依赖的每张表，最近 READY 日期 = 昨日（日调度结束时检查）', '强', '告警', '0 行',
     '某张表没登记到昨日：报表仍可查（退回更早日期 + 回放明细 / 维表用旧分区），但页面「数据截至」会停在更早，需人工跟进',
     "SELECT t.table_name, MAX(r.biz_date) AS last_ready_date\nFROM (\n" + "\n    UNION ALL\n".join(f"    SELECT {x} AS table_name" for x in _RL.split(', ')) + "\n) t\n"
     "LEFT JOIN dim.dim_opr_data_ready_f r ON r.table_name = t.table_name AND r.ready_status = 'READY'\n"
     "GROUP BY t.table_name\nHAVING COALESCE(MAX(r.biz_date), '00000000') < '${bizdate}';"),
    ('dim_opr_data_ready_f', '一致性', '登记与实际一致：近 7 天登记为 READY 的分区，登记行数 = 实际行数（服务表 / 快照 / 维表服务副本）', '强', '告警', '0 行',
     '不一致说明同步后分区又被改写（如漏标 STALE 的重跑）或同步写入不完整：查 batch_no 对应的调度实例',
     "SELECT r.table_name, r.biz_date, r.row_qty, COALESCE(c.row_cnt, 0) AS actual_qty\nFROM dim.dim_opr_data_ready_f r\nLEFT JOIN (\n"
     + "\n    UNION ALL\n".join(f"    SELECT '{x}' AS table_name, travel_date AS biz_date, COUNT(*) AS row_cnt FROM {x}\n    WHERE travel_date >= DATE_FORMAT(DATE_SUB(CURDATE(), INTERVAL 7 DAY), '%Y%m%d') GROUP BY travel_date" for x in _RC)
     + "\n) c ON c.table_name = r.table_name AND c.biz_date = r.biz_date\nWHERE r.ready_status = 'READY'\n  AND r.biz_date >= DATE_FORMAT(DATE_SUB(CURDATE(), INTERVAL 7 DAY), '%Y%m%d')\n"
     "  AND r.table_name IN (" + ', '.join(f"'{x}'" for x in _RC) + ")\n  AND r.row_qty <> COALESCE(c.row_cnt, 0);"),
    ('dim_opr_data_ready_f', '一致性', '维表服务副本与 Hive 一致：不分区全量表（日期维度 / 枚举码表 / 归属规则）StarRocks 行数 = Hive 行数', '强', '告警', '0 行',
     '这三张表不登记（整表原子替换），靠本规则发现同步漏跑 / 失败；不一致时重跑对应 sync 节点',
     "SELECT s.table_name, s.sr_qty, h.hive_qty\nFROM (\n"
     + "\n    UNION ALL\n".join(f"    SELECT 'dim.{d}' AS table_name, COUNT(*) AS sr_qty FROM dim.{d}" for d in _RF)
     + "\n) s\nJOIN (\n"
     + "\n    UNION ALL\n".join(f"    SELECT 'dim.{d}' AS table_name, COUNT(*) AS hive_qty FROM hive_catalog.dim.{d}" for d in _RF)
     + "\n) h ON h.table_name = s.table_name\nWHERE s.sr_qty <> h.hive_qty;"),
]
_PR = "BETWEEN '${period_code}01' AND '${period_code}31'"   # 期间内日分区（字符串比较，分区裁剪）
_CT = ', '.join(f"'{x[0]}'" for x in CLOSE_CTRL)
# 实时回找表：当日离线分区的键都已同步（同步漏跑 / 只跑一半会让实时回找不到昨天以前的单子）；保留期执行到位
for _h, _cn, _src, _k, _c, _m, _use in RT_HIST:
    _on = ' AND '.join(f'o.{k} = n.{k}' for k in _k)
    DQ += [(_h, '完整性', f'离线 {_src} 当日分区的单号都已同步进回找表（且版本不旧于当日）', '强', '告警', 'miss_qty = 0',
            '同步之后执行（StarRocks 侧）；实时源表还留着昨日，告警后当天补同步不丢数，隔天未补则昨日以前的退款 / 核销回找不到原支付',
            f"SELECT COUNT(*) AS miss_qty\nFROM (SELECT DISTINCT {', '.join(_k)} FROM hive_catalog.dwd.{_src} WHERE travel_date = '${{bizdate}}') n\n"
            f"LEFT JOIN dwd.{_h} o ON {_on}\nWHERE o.{_k[0]} IS NULL OR o.travel_date < '${{bizdate}}';"),
           (_h, '时效性', f'保留期执行到位：没有最新一版早于 {HIST_KEEP} 天的键', '弱', '告警', 'stale_qty = 0', '保留步骤漏跑只多占空间、不影响结果；连续多天不为 0 说明保留步骤失效',
            f"SELECT COUNT(*) AS stale_qty FROM dwd.{_h}\nWHERE travel_date < DATE_FORMAT(DATE_SUB(STR_TO_DATE('${{bizdate}}', '%Y%m%d'), INTERVAL {HIST_KEEP} DAY), '%Y%m%d');")]

CLOSE_DQ = [
    ('月度关账', 'gate.dim_fin_period_close_f', 'dim_fin_period_close_f', '一致性', '关账检查 1 · 顺序关账：更早的期间都已关账', '强', '阻断', 'bad_cnt = 0',
     '跳月关账会让「已关账至」之前出现未关期间',
     "SELECT COUNT(*) AS bad_cnt FROM dim.dim_fin_period_close_f WHERE period_code < '${period_code}' AND close_status <> 'CLOSED';"),
    ('月度关账', 'gate.dim_fin_period_close_f', 'dim_fin_period_close_f', '完整性', '关账检查 2 · 期间内每一天，受控表都已登记 READY（无缺日、无 STALE）', '强', '阻断', '0 行',
     '数据未定版不能关账；天数取日期维度表',
     "SELECT t.table_name, COUNT(r.biz_date) AS ready_days, MAX(d.day_qty) AS period_days\nFROM (\n" + "\n    UNION ALL\n".join(f"    SELECT '{x[0]}' AS table_name" for x in CLOSE_CTRL) + "\n) t\n"
     "CROSS JOIN (SELECT COUNT(*) AS day_qty, MIN(date_no) AS d1, MAX(date_no) AS d2 FROM dim.dim_opr_date_f\n"
     "            WHERE REPLACE(LEFT(month_start_date, 7), '-', '') = '${period_code}') d\n"
     "LEFT JOIN dim.dim_opr_data_ready_f r ON r.table_name = t.table_name AND r.ready_status = 'READY' AND r.biz_date BETWEEN d.d1 AND d.d2\n"
     "GROUP BY t.table_name\nHAVING COUNT(r.biz_date) < MAX(d.day_qty);"),
    ('月度关账', 'gate.dim_fin_period_close_f', 'dim_fin_period_close_f', '有效性', '关账检查 3 · 待归类流水清零（未定义费用项须在关账前补规则、重跑归类）', '强', '阻断', 'cnt = 0',
     '5.5；挂账科目必须在关账前清零，关账后不能再重跑归类',
     f"SELECT COUNT(*) AS cnt FROM dwd.dwd_fin_balance_detail_rt WHERE travel_date {_PR} AND report_code = 'UNCLASSIFIED';"),
    ('月度关账', 'gate.dim_fin_period_close_f', 'dim_fin_period_close_f', '完整性', '关账检查 4 · 控制数（输出给关账节点，不判定）', '强', '阻断', '输出 4 行',
     '期间类表取期间内合计，快照取期末日；关账后每天按这组数核对',
     "\nUNION ALL\n".join(f"SELECT '{x[0]}' AS table_name, COUNT(*) AS row_qty, {x[1]} AS control_amt FROM {x[0]}\nWHERE travel_date "
                         + (_PR if x[2] == '期间内各日' else "= (SELECT MAX(date_no) FROM dim.dim_opr_date_f WHERE REPLACE(LEFT(month_start_date, 7), '-', '') = '${period_code}')")
                         for x in CLOSE_CTRL) + ';'),
    ('月度关账', 'dq.dim_fin_period_close_f', 'dim_fin_period_close_f', '完整性', '关账结果：本期受控表全部 CLOSED', '强', '阻断', 'cnt = 0', '有表没关上则不发布「已关账至」',
     f"SELECT COUNT(*) AS cnt FROM dim.dim_fin_period_close_f WHERE period_code = '${{period_code}}' AND close_status <> 'CLOSED';"),
    ('日调度', 'audit.dim_fin_period_close_f', 'dim_fin_period_close_f', '一致性', '已关账期间未被改动：近 3 个已关期间，受控表当前行数 / 金额 = 关账控制数', '强', '告警', '0 行',
     '变了说明有绕过守卫的写入（手工改数、漏校验的补数）：按 close_batch_no 回查，恢复定版分区或走反关账',
     "SELECT c.period_code, c.table_name, c.row_qty, COALESCE(a.row_qty, 0) AS now_qty, c.control_amt, COALESCE(a.amt, 0) AS now_amt\n"
     "FROM dim.dim_fin_period_close_f c\nLEFT JOIN (\n"
     + "\n    UNION ALL\n".join(
         f"    SELECT '{x[0]}' AS table_name, LEFT(travel_date, 6) AS period_code, COUNT(*) AS row_qty, {x[1]} AS amt FROM {x[0]}\n"
         + ("    WHERE travel_date >= DATE_FORMAT(DATE_SUB(CURDATE(), INTERVAL 4 MONTH), '%Y%m01') GROUP BY LEFT(travel_date, 6)" if x[2] == '期间内各日' else
            f"    WHERE travel_date IN (SELECT period_end_date FROM dim.dim_fin_period_close_f WHERE table_name = '{x[0]}' AND close_status = 'CLOSED') GROUP BY LEFT(travel_date, 6)")
         for x in CLOSE_CTRL)
     + "\n) a ON a.table_name = c.table_name AND a.period_code = c.period_code\n"
     "WHERE c.close_status = 'CLOSED'\n  AND c.period_code >= DATE_FORMAT(DATE_SUB(CURDATE(), INTERVAL 4 MONTH), '%Y%m')\n"
     "  AND (COALESCE(a.row_qty, 0) <> c.row_qty OR ABS(COALESCE(a.amt, 0) - c.control_amt) > 0.000001);"),
    ('补数 / 重述', 'guard.rerun', 'dim_fin_period_close_f', '有效性', '补数守卫：重跑起始日不得落在已关账期间（同时拒绝标 STALE、拒绝同步覆盖）', '强', '阻断', 'cnt = 0',
     '已关账期间只能走重述；确需改历史须先反关账（审批）',
     f"SELECT COUNT(*) AS cnt FROM dim.dim_fin_period_close_f WHERE close_status = 'CLOSED' AND period_end_date >= '${{rerun_from}}' AND table_name IN ({_CT});"),
    ('补数 / 重述', 'guard.restate', 'dim_fin_period_close_f', '有效性', '重述守卫：被更正日期已关账；过账日未关账且尚未登记就绪（过账日的日调度会带上调整行）', '强', '阻断',
     'closed_cnt = 4 且 post_closed = 0 且 post_ready = 0', '过账日已就绪会让调整行进不了当日快照（快照要从过账日起全部重跑）',
     "SELECT (SELECT COUNT(*) FROM dim.dim_fin_period_close_f WHERE close_status = 'CLOSED' AND '${bizdate}' BETWEEN period_start_date AND period_end_date) AS closed_cnt,\n"
     "       (SELECT COUNT(*) FROM dim.dim_fin_period_close_f WHERE close_status = 'CLOSED' AND period_end_date >= '${post_date}') AS post_closed,\n"
     "       (SELECT COUNT(*) FROM dim.dim_opr_data_ready_f WHERE table_name = 'dwd.dwd_fin_merchant_order_fund_rt' AND biz_date >= '${post_date}' AND ready_status = 'READY') AS post_ready;"),
]

RT_DQ = [('dwd_fin_merchant_order_fund_rt', '及时性', '数据新鲜度 ≤ 5 分钟', '强', '告警', 'lag_s ≤ 300（营业时间 08:00–22:00）', 'StarRocks 侧每分钟巡检；按业务时间 event_time 算（etl_time 只说明作业在写，源端断流时也会停，但重放旧数据时会误报新鲜）',
          "SELECT TIMESTAMPDIFF(SECOND, MAX(event_time), NOW()) AS lag_s FROM dwd.dwd_fin_merchant_order_fund_rt WHERE travel_date = DATE_FORMAT(CURDATE(), '%Y%m%d');"),
         ('dwd_fin_merchant_order_fund_rt', '一致性', '实时 / 离线对账：昨日实时余额影响合计 = 离线定版（按商户 × 报表）', '弱', '告警', '|实时 − 离线| ≤ 0.01', 'T+1 离线同步覆盖之前执行（覆盖后两者相同）；差异来自 CDC 丢数或迟到，以离线为准',
          "SELECT COALESCE(r.merchant_tenant_id, d.merchant_tenant_id) AS merchant_tenant_id, COALESCE(r.report_code, d.report_code) AS report_code, r.v AS rt_v, d.v AS di_v\nFROM (SELECT merchant_tenant_id, report_code, SUM(balance_effect_amt) AS v FROM dwd.dwd_fin_merchant_order_fund_rt WHERE travel_date = '${bizdate}' GROUP BY 1, 2) r\n"
          "FULL OUTER JOIN (SELECT merchant_tenant_id, report_code, SUM(balance_effect_amt) AS v FROM hive_catalog.dwd.dwd_fin_merchant_order_fund_di WHERE travel_date = '${bizdate}' AND adjust_batch_no = 'NONE' GROUP BY 1, 2) d\n"
          "  ON d.merchant_tenant_id = r.merchant_tenant_id AND d.report_code = r.report_code\nWHERE ABS(COALESCE(r.v, 0) - COALESCE(d.v, 0)) > 0.01;   -- 全外连接：只在一侧出现的商户 / 报表也报出来"),
         ('dwd_fin_balance_detail_rt', '一致性', '实时 / 离线对账：昨日实时流水变动合计 = 离线定版（按账本）', '弱', '告警', '|实时 − 离线| ≤ 0.01', 'T+1 离线同步覆盖之前执行；以离线为准',
          "SELECT COALESCE(r.account_no, d.account_no) AS account_no, r.v AS rt_v, d.v AS di_v\nFROM (SELECT account_no, SUM(change_amt) AS v FROM dwd.dwd_fin_balance_detail_rt WHERE travel_date = '${bizdate}' GROUP BY 1) r\n"
          "FULL OUTER JOIN (SELECT account_no, SUM(change_amt) AS v FROM hive_catalog.dwd.dwd_fin_balance_detail_di WHERE travel_date = '${bizdate}' GROUP BY 1) d ON d.account_no = r.account_no\nWHERE ABS(COALESCE(r.v, 0) - COALESCE(d.v, 0)) > 0.01;")]

# ---------------------------------------------------------------- 待确认事项（源端缺口 / 与需求不一致处，需研发 / 产品确认）
TODO = [
    ('财务报表 · 维表副本', 'StarRocks 版本：维表服务副本用到列表达式自动分区、information_schema.partitions_meta（≥ 3.1）、动态覆盖 dynamic_overwrite（≥ 3.4）、主键表 DELETE … USING（≥ 3.0）',
     '按 ≥ 3.4 编写；低于 3.4 时改为按日 RANGE 动态分区 + INSERT OVERWRITE … PARTITION (p日期)；分桶数自动、副本数 3，按集群规模复核', '维表同步、保留任务'),
    ('财务报表 · 维表副本', '维表服务副本不同步个人信息列（售票员手机号、商户联系电话）：报表服务库是否还有其他场景需要',
     '当前不同步（报表不用，最小可用）；如确需，单独评审脱敏方式后再加列', '无'),
    ('财务报表 · 关账', '关账粒度与时点：按平台统一自然月关账（每月 3 日关上月），还是允许商户自行关账 / 按商户结算周期关账',
     '当前按平台统一自然月、每月 3 日 06:00 关上月（日期取日期维度表）；商户自关需加商户维度与审批流', '已关期间报表只读；关账后的更正以「以前期间调整」进当期'),
    ('财务报表 · 关账', '以前期间调整在页面怎么展示：明细里单列标记，还是汇总里另起一行「以前期间调整」',
     '当前：汇总按过账日计入当期各列；明细行「费用类型」后标「（以前期间调整 原日期）」，与正常行分开显示', '预收 / 预付 / 确认收入 / 确认成本'),
    ('财务报表 · 关账', '反关账审批：谁能发起、谁审批、反关后商户已导出的报表如何告知',
     '当前只允许反关最近一个已关期间，原因写 reopen_reason_desc；审批流程待产品 / 财务确定', '已关期间数据可能变化'),
    ('财务报表', '结算时点无字段：需求 5.8 要求配在支付方式上，3.0 业务库 t_merchant_payment_config 只有 collection_mode',
     '业务库补 settle_timing（+ 生效时间）；补齐前全部按「核销即结算」，支付即结算商户的预收会偏大、余额入账时点偏晚', '预收转实收时点、余额流入时点'),
    ('财务报表', '资金流水类型与需求「费用项」对不上：需求列 购买产品 / 退款 / 解冻 / 冻结 / 应用套餐购买 / 充值扣款 / 提现；业务库 flow_type 为 RECHARGE / PAYMENT / REFUND / FREEZE / UNFREEZE / WITHDRAW / FEE / RESOURCE / TRANSFER_OUT / TRANSFER_IN',
     '归属规则表已按 3.0 枚举建好，界面费用类型单列；PENDING 规则（采购划付 TRANSFER_OUT/IN、下单收付在可用余额上相抵）请逐条确认', '余额流入 / 流出'),
    ('财务报表', '解冻流水分不出「核销触发 / 退款释放」：frozen_event 在冻结记录上，资金流水 related_no 对解冻填什么未定义',
     '请研发确认解冻流水 related_no = 冻结单号（或票号）；当前两种都尝试关联', '余额报表「结算」流入'),
    ('财务报表', '需求 7.1「明细来源为同一份资金流水」：授信订单不产生资金流水，按 3.1 又须下单即计入预收',
     '订单四张表以支付记录 / 退款明细 / 核销解冻为来源（同一份规则，7.3 成立），资金流水只用于余额与费用收支', '订单报表明细的「业务流水号」为支付流水号 / 退款明细号 / 冻结记录号'),
    ('财务报表', '订单上没有「售票站点」；需求「卖出单价 = receipt_price」在 3.0 子单表中不存在（只有 unit_price），评审口头提出订单表没有买入价快照',
     '售票站点请研发补字段；卖出 / 买入单价取本方两侧支付记录金额（按票分摊），能区分分销链每一级的价格', '维度「售票站点」暂统一记 UNSET（界面显示「未区分站点」）'),
    ('财务报表', '余额报表要求「可用余额」，资金流水 balance_before / after 只有一个余额，是否为可用余额未定义',
     '请研发确认；质量规则「快照余额连续」「余额闭合」会暴露此问题', '期初 / 期末余额'),
    ('财务报表', '支付记录 settle_amount 注释「INBOUND = 售价」与架构文档「利润 = amount − settle_amount」矛盾',
     '报表一律用 amount（这笔记录实际转移的钱）计量；settle_amount 不参与', '分销商的确认收入'),
    ('财务报表', '支付记录 ticket_no 默认空串（按聚合单支付），退款明细按支付记录而不是按票（第十章 3）',
     '支付按票单价占比分摊到票，退款按退款单 refund_items 的票金额占比分摊；尾差 ≤ 每票 1 分（质量规则校验）', '按产品 / 票种下钻的分厘尾差'),
    ('财务报表', '余额明细「对方商户」：资金流水没有对方字段',
     '按支付批次号关联支付记录的另一侧；充值 / 提现记银行、费用记平台；请研发确认流水 payment_batch_no 与支付记录 batch_no 一致', '余额明细「对方商户」筛选'),
    ('财务报表', '实时链路：今天段需要支付记录、退款明细、冻结记录、退款单的实时流；历史回找改读 StarRocks 回找表（*_hist_f），实时任务不读 Hive 外表',
     '已新增 ods_ord_refund_detail_rt / dwd_fin_refund_payment_rt / dwd_ord_refund_ticket_rt 与 4 张回找表；hive_catalog 只用于 T+1 批量同步（服务表 / 维表副本 / 回找表）与对账质检；一期若数据管道未就绪按需求 6.4 全部实时查询', '今天段口径与离线一致'),
    ('财务报表 · 实时', '实时退款票明细用 Flink JSON_QUERY … RETURNING ARRAY<STRING> + CROSS JOIN UNNEST 展开 refund_items（Flink ≥ 1.19）',
     '按 ≥ 1.19 编写；低版本改为注册一个 JSON 数组展开 UDTF（LATERAL TABLE），口径不变', '今天发起、今天退完的退款能否实时出现在预收 / 预付报表'),
]


# ---------------------------------------------------------------- 写入字典
def _rows(S, sheet, vals):
    c = {x: i for i, x in enumerate(S[sheet]['cols'])}
    r = [''] * len(c)
    for k, v in vals:
        if k in c:
            r[c[k]] = v
    S[sheet]['rows'].append(r)


def hist_sql(spec, fs):
    """实时回找表（StarRocks 主键表）：① 建表 ② 初始化 ③ 日同步（按主键 upsert，只让更新的分区覆盖）④ 保留"""
    h, cn, src, key, cols, mode, use = spec
    full, hv = f'dwd.{h}', f'hive_catalog.dwd.{src}'
    names = [f[0] for f in fs]
    assert names == key + cols + ['travel_date', 'etl_time'], (h, names)
    typ = lambda f: 'VARCHAR(64)' if f[0] in key else 'VARCHAR(8)' if f[0] == 'travel_date' else 'VARCHAR(32)' if f[0] == 'etl_time' else f[1]
    cmt = lambda x: x.replace("'", "''").split('；')[0][:80]
    w = max(len(n) for n in names) + 2
    ddl = ',\n'.join(f"    {f[0]:<{w}}{typ(f):<16}{'NOT NULL ' if f[0] in key else ''}COMMENT '{cmt(f[2])}'" for f in fs)
    kc, cc = ', '.join(key), ', '.join(cols)
    on = ' AND '.join(f'o.{k} = n.{k}' for k in key)
    cut = f"DATE_FORMAT(DATE_SUB(STR_TO_DATE('${{bizdate}}', '%Y%m%d'), INTERVAL {HIST_KEEP} DAY), '%Y%m%d')"
    if mode == 'LATEST':
        init = (f"SELECT {kc}, {cc}, travel_date, {RT_NOW} AS etl_time\n"
                f"FROM (SELECT {kc}, {cc}, travel_date,\n"
                f"             ROW_NUMBER() OVER (PARTITION BY {kc} ORDER BY travel_date DESC) AS rn   -- 同一单号每次变更都会在变更日分区再出现一次：取最新一版\n"
                f"      FROM {hv}\n      WHERE travel_date BETWEEN {cut} AND '${{bizdate}}'   -- 近 {HIST_KEEP} 天且不晚于同步日（= 离线回看窗口）\n     ) t\nWHERE rn = 1;")
        n_src = f"(SELECT {kc}, {cc}, travel_date FROM {hv} WHERE travel_date = '${{bizdate}}')"
        sel = ', '.join(f'n.{c}' for c in key + cols)
        merge = f"{sel}, n.travel_date"
        guard = (f"\nWHERE o.{key[0]} IS NULL OR o.travel_date <= n.travel_date;   -- 只让同日或更新的分区覆盖：补跑历史日期不会把更新的版本冲掉")
        why_mode = '离线「按单号取最新一版」：每个单号只留最近一次出现的那一版'
    else:
        init = (f"SELECT {kc}, {', '.join(f'MAX({c}) AS {c}' for c in cols)}, MAX(travel_date) AS travel_date, {RT_NOW} AS etl_time\n"
                f"FROM {hv}\nWHERE travel_date BETWEEN {cut} AND '${{bizdate}}'   -- 近 {HIST_KEEP} 天且不晚于同步日（= 离线回看窗口）\nGROUP BY {kc};")
        n_src = f"(SELECT {kc}, {', '.join(f'MAX({c}) AS {c}' for c in cols)}, MAX(travel_date) AS travel_date FROM {hv} WHERE travel_date = '${{bizdate}}' GROUP BY {kc})"
        merge = ', '.join([f'n.{k}' for k in key] + [f'GREATEST(COALESCE(n.{c}, o.{c}), COALESCE(o.{c}, n.{c})) AS {c}' for c in cols]
                          + ['GREATEST(n.travel_date, COALESCE(o.travel_date, n.travel_date)) AS travel_date'])
        guard = ';'
        why_mode = '离线「按单号 GROUP BY 各列取 MAX」：新分区与已有行逐列取较大值，结果与离线整段重算一致'
    why = [f'用途：只给实时订单资金明细（dwd_fin_merchant_order_fund_rt）每分钟回找历史用——{use}；报表服务不查',
           f'来源：离线 {src}，每天在它质检通过后把当日分区 upsert 进来；合并口径同 {why_mode}',
           f'保留：删掉最新一版早于 {HIST_KEEP} 天的键（= 离线回看窗口）；截至 T-1，今日 / 昨日由实时源表补上，同步晚一天不丢数',
           '已知限制：离线重跑时若某单号在该日分区里消失（源库物理删除），本表不会删它——源库只做逻辑删除，删除状态随新版本覆盖']
    perf = [f'主键表（{kc}）：同主键写入即覆盖，日同步只写当日分区的几万～几十万行，不扫历史',
            '实时任务读本表 + 实时源表两天分区，不再每分钟扫 Hive 近 400 天分区；表小、在本地、有统计信息，关联走本地 / 广播']
    return hdr(full, cn, why, perf) + f"""
-- ① 建表（一次性，上线前执行）：主键表，同主键写入即覆盖；不分区（每个单号一行，按 travel_date 清理）
CREATE TABLE IF NOT EXISTS {full} (
{ddl}
)
PRIMARY KEY ({kc})
COMMENT '{cn}'
DISTRIBUTED BY HASH ({key[0]})   -- 分桶数不写：按数据量自动定
PROPERTIES ("replication_num" = "3", "enable_persistent_index" = "true");

-- ② 初始化（一次性，上线当天执行；${{bizdate}} = 昨天）：近 {HIST_KEEP} 天离线分区一次装入
INSERT OVERWRITE {full} (   -- 全量装入：覆盖整表
       {kc}, {cc}, travel_date, etl_time
)
{init}

-- ③ 日同步（节点 {h}，等 dq.{src}）：离线当日分区按主键 upsert
INSERT INTO {full} (   -- 按主键 upsert：已有单号覆盖、新单号新增
       {kc}, {cc}, travel_date, etl_time
)
SELECT {merge}, {RT_NOW} AS etl_time
FROM {n_src} n
LEFT JOIN {full} o ON {on}{guard}

-- ④ 保留（同一节点，③ 之后）：最新一版早于 {HIST_KEEP} 天的键不再会被实时回找
DELETE FROM {full} WHERE travel_date < {cut};   -- 清理：最新一版早于保留期的键
"""


def apply(S):
    """把补齐内容追加进字典 sheets（原地修改），返回 (ETL 覆盖, 新增表名集合)"""
    T_, F_s, L_ = S['表清单'], S['字段清单'], S['分层汇总']
    ti = {c: i for i, c in enumerate(T_['cols'])}
    fi = {c: i for i, c in enumerate(F_s['cols'])}
    have = {str(r[ti['表名（库.表）']]) for r in T_['rows']}
    fields_of = {}
    for r in F_s['rows']:
        fields_of.setdefault(str(r[fi['表名（库.表）']]), []).append(r)
    no = max(int(r[ti['序号']]) for r in T_['rows'] if str(r[ti['序号']]).isdigit())
    added = set()
    for x in T:
        if x['name'] in have:
            continue
        no += 1
        _rows(S, '表清单', (('序号', no), ('分层', x['layer']), ('业务域', DOM), ('表名（库.表）', x['name']), ('表中文名', x['cn']), ('粒度', x['grain']),
                            ('后缀含义', x['suffix']), ('分区', x['part']), ('来源', x['src']), ('度量 / 口径 / 关键字段', x['keys']), ('上游表', x['up']),
                            ('下游表', x['down']), ('备注', ('【新增 · 3.0 财务报表】' + x['note']).strip())))
        added.add(x['name'].split('.', 1)[1])
        fl = x['fields']
        if isinstance(fl, str) and fl.startswith('@copy:'):
            src = fl[6:]
            base = fields_of.get(src, [])
            fl = [(r[fi['字段名']], r[fi['类型']], r[fi['字段类别']], r[fi['字段注释']], f"同 {src.split('.', 1)[1]}.{r[fi['字段名']]}", f"{src}.{r[fi['字段名']]}") for r in base
                  if r[fi['字段类别']] != '分区' and r[fi['字段名']] != 'etl_time']
            if x['name'].startswith('ods.'):
                tbl = re.match(r'^([\w-]+\.\w+)', x['src']).group(1)
                fl = [(n, ty, c, cm, f'{tbl}.{n}，Flink CDC 读 binlog', '') for n, ty, c, cm, _, _ in fl if c != 'ETL' or n.startswith('binlog')]
            elif x['name'].startswith('ads.') or x['name'] in SERVE:   # 服务表：与离线逐字段一致（含分区、etl_time，同序）
                fl = [(r[fi['字段名']], r[fi['类型']], r[fi['字段类别']], r[fi['字段注释']] + ('；今日实时重算，T+1 离线同步覆盖' if r[fi['字段类别']] == '分区' else '；实时为本次重算时间，离线覆盖后为离线加工时间' if r[fi['字段名']] == 'etl_time' else ''),
                       f"同 {src.split('.', 1)[1]}.{r[fi['字段名']]}", f"{src}.{r[fi['字段名']]}") for r in base]
            else:
                fl = [('travel_date', 'STRING', '分区', '数据日期，格式 YYYYMMDD；取事件时间日期', '事件时间', '')] + fl
                if not any(f[0] == 'event_time' for f in fl):
                    fl.append(('event_time', 'STRING', 'ETL', '事件时间（binlog 时间），用于乱序处理', 'binlog', ''))
        elif isinstance(fl, str) and fl.startswith('@hist:'):   # 实时回找表：取离线表的主键 + 用到的列（同名同类型），加「最新一版所在分区」与 ETL 时间
            src, cols = fl[6:].split('|')
            cols = cols.split(',')
            by = {r[fi['字段名']]: r for r in fields_of.get(src, [])}
            assert all(c in by for c in cols), (x['name'], [c for c in cols if c not in by])
            nk = len(x['keys'].split(' → ')[0].split('、'))
            fl = [(c, by[c][fi['类型']], '主键' if i < nk else by[c][fi['字段类别']], by[c][fi['字段注释']], f"同 {src.split('.', 1)[1]}.{c}", f'{src}.{c}') for i, c in enumerate(cols)]
            fl += [('travel_date', 'STRING', '时间', '这一行取自离线哪天的分区（YYYYMMDD）：同步时只让更新的分区覆盖，保留期按它清理', f"{src.split('.', 1)[1]}.travel_date", f'{src}.travel_date'),
                   ('etl_time', 'STRING', 'ETL', '本行最近一次同步时间', '同步时写入', '')]
        new_rows = []
        for i, f in enumerate(fl, 1):
            r = [''] * len(F_s['cols'])
            for k, v in (('分层', x['layer']), ('表名（库.表）', x['name']), ('表中文名', x['cn']), ('序号', i), ('字段名', f[0]), ('类型', f[1]), ('字段类别', f[2]),
                         ('字段注释', f[3]), ('加工 / 来源', f[4]), ('上游字段', f[5])):
                r[fi[k]] = v
            new_rows.append(r)
        F_s['rows'].extend(new_rows)
        fields_of[x['name']] = new_rows
    cn = {x['name'].split('.', 1)[1]: x['cn'] for x in T}
    nq = {}
    for r in DQ + RT_DQ:
        nq[r[0]] = nq.get(r[0], 0) + 1
    for r in CLOSE_DQ:
        nq[r[1]] = nq.get(r[1], 0) + 1
    # 调度
    plan = [('dim_fin_report_rule_f', 'DIM', 4, 'start.daily'), ('dim_fin_report_column_f', 'DIM', 4, 'dq.dim_fin_report_rule_f'), ('dim_fin_settle_timing_df', 'DIM', 4, 'dq.ods_fin_merchant_payment_config_df'),
            ('dwd_fin_merchant_order_fund_di', 'DWD', 18, 'dq.dwd_fin_payment_di、dq.dwd_fin_refund_payment_di、dq.dwd_ord_refund_ticket_di、dq.dwd_fin_frozen_di、dq.dwd_ord_ticket_di、dq.dwd_ord_order_group_di、dq.dim_fin_report_rule_f、dq.dim_fin_settle_timing_df'),
            ('dwd_fin_balance_detail_di', 'DWD', 18, 'dq.dwd_fin_fund_flow_di、dq.dim_fin_account_df、dq.dwd_fin_frozen_di、dq.dwd_fin_payment_di、dq.dim_fin_report_rule_f'),
            ('dws_fin_merchant_unsettled_df', 'DWS', 20, 'dq.dwd_fin_merchant_order_fund_di、dws_fin_merchant_unsettled_df（T-1，自依赖）'),
]
    for tb, layer, step, wait in plan:
        _rows(S, '调度工作流', (('工作流', '日调度'), ('步骤', step), ('节点', tb), ('类型', '任务'), ('说明', cn[tb]), ('分层', layer), ('规则数', 0),
                              ('等待（上游）', wait), ('执行 / 说明', f'sql/{layer.lower()}/{tb}.sql' + ('；质检通过后由 sync / ready 节点同步 StarRocks 同名服务表并登记就绪（报表汇总 / 明细 / 下钻都查它）' if tb in ('dwd_fin_merchant_order_fund_di', 'dwd_fin_balance_detail_di')
                                                         else '；自依赖 T-1 分区：补数 / 重跑须从出错日起按天串行，重跑前先把登记标 STALE；质检通过后由 sync / ready 节点同步并登记（期初起点；保留近 62 天日快照 + 每月末，见 dim_opr_data_ready_f 节点）' if tb == 'dws_fin_merchant_unsettled_df' else ''))))
        _rows(S, '调度工作流', (('工作流', '日调度'), ('步骤', step + 1), ('节点', f'dq.{tb}'), ('类型', '质检'), ('说明', cn[tb] + ' 质检'), ('分层', layer),
                              ('失败处理', '阻断'), ('规则数', nq.get(tb, 2)), ('等待（上游）', tb)))
    for h, cn_h, src, *_ in RT_HIST:   # 实时回找表：离线当日分区质检通过 → 按主键 upsert 进 StarRocks（实时任务只读它，不读 Hive 外表）
        _rows(S, '调度工作流', (('工作流', '日调度'), ('步骤', 0), ('节点', h), ('类型', '任务'), ('说明', cn_h), ('分层', 'DWD'), ('规则数', 0), ('等待（上游）', f'dq.{src}'),
                              ('执行 / 说明', f'sql/starrocks/{h}.sql ③ 日同步 → ④ 保留（① 建表、② 初始化只在上线时执行一次）；不登记就绪：只给实时回找用，截至 T-1')))
        _rows(S, '调度工作流', (('工作流', '日调度'), ('步骤', 0), ('节点', f'dq.{h}'), ('类型', '质检'), ('说明', cn_h + ' 质检'), ('分层', 'DWD'),
                              ('失败处理', '告警'), ('规则数', nq.get(h, 0)), ('等待（上游）', h)))
    # 同步 + 登记：离线质检通过 → 同步到 StarRocks（回传行数）→ 登记 READY；维表同样同步成 StarRocks 服务副本后登记（报表服务不读 Hive 外表）
    ready_nodes = []
    for sr, hv, off in READY_TABLES:
        tb = sr.split('.', 1)[1]
        _rows(S, '调度工作流', (('工作流', '日调度'), ('步骤', 0), ('节点', f'sync.{tb}'), ('类型', '同步'), ('说明', f'{cn.get(tb, tb)} 同步 StarRocks'), ('分层', sr.split('.')[0].upper()),
                              ('失败处理', '阻断'), ('规则数', 0), ('等待（上游）', f'dq.{off}'),
                              ('执行 / 说明', f"sql/starrocks/{tb}.sql ③ 离线 T+1 同步覆盖：动态覆盖 travel_date = ${{bizdate}} 的全部分区（含该日过账的调整行）；回传写入行数 row_qty；${{bizdate}} 落在已关账期间时拒绝执行（关账守卫）")))
        _rows(S, '调度工作流', (('工作流', '日调度'), ('步骤', 0), ('节点', f'ready.{tb}'), ('类型', '登记'), ('说明', f'{cn.get(tb, tb)} 登记就绪'), ('分层', 'DIM'),
                              ('失败处理', '告警'), ('规则数', 0), ('等待（上游）', f'sync.{tb}'),
                              ('执行 / 说明', f'sql/starrocks/dim_opr_data_ready_f.sql ①：table_name = {sr}，source_table_name = {hv.replace("hive_catalog.", "")}')))
        ready_nodes.append(f'ready.{tb}')
    wc = {c: i for i, c in enumerate(S['调度工作流']['cols'])}
    wf_of = {r[wc['节点']]: r[wc['工作流']] for r in S['调度工作流']['rows']}   # 维表质检节点所在工作流（日期维度在年调度）
    tc = {c: i for i, c in enumerate(T_['cols'])}
    cn_all = {str(r[tc['表名（库.表）']]).split('.', 1)[-1]: r[tc['表中文名']] for r in T_['rows']}
    for d, kind, key, keep, use in SR_DIMS:   # 维表服务副本：离线维表质检通过 → 同步 StarRocks 同名内表 →（分区维表）登记 READY
        how = {'zip': '当日分区，只取当前版本（end_date = 9999-12-31）', 'df': '当日分区', 'f': '整表原子替换'}[kind]
        _rows(S, '调度工作流', (('工作流', wf_of.get(f'dq.{d}', '日调度')), ('步骤', 0), ('节点', f'sync.{d}'), ('类型', '同步'), ('说明', f'{cn_all.get(d, d)} 同步 StarRocks 服务副本（{use}）'), ('分层', 'DIM'),
                              ('失败处理', '阻断'), ('规则数', 0), ('等待（上游）', f'dq.{d}'),
                              ('执行 / 说明', f'sql/starrocks/{d}.sql ②：{how}' + ('；回传写入行数 row_qty' if kind != 'f' else '；不登记（不分区，报表 / 加工直接读整表）'))))
        if kind == 'f':
            continue
        _rows(S, '调度工作流', (('工作流', '日调度'), ('步骤', 0), ('节点', f'ready.{d}'), ('类型', '登记'), ('说明', f'{cn_all.get(d, d)} 登记就绪（报表服务 / 实时加工按登记取该维表分区）'), ('分层', 'DIM'),
                              ('失败处理', '告警'), ('规则数', 0), ('等待（上游）', f'sync.{d}'),
                              ('执行 / 说明', f'sql/starrocks/dim_opr_data_ready_f.sql ①：table_name = dim.{d}，source_table_name = dim.{d}（Hive），row_qty = 同步节点回传')))
        ready_nodes.append(f'ready.{d}')
    _rows(S, '调度工作流', (('工作流', '日调度'), ('步骤', 0), ('节点', 'dim_opr_data_ready_f'), ('类型', '任务'), ('说明', '数据就绪登记 · 保留：到期快照 / 超出个数的维表分区先摘登记，次日删分区'), ('分层', 'DIM'),
                          ('失败处理', '告警'), ('规则数', 0), ('等待（上游）', '、'.join(['ready.dws_fin_merchant_unsettled_df', 'ready.dws_fin_account_balance_df'] + [f'ready.{d}' for d in READY_DIMS])),
                          ('执行 / 说明', 'sql/starrocks/dim_opr_data_ready_f.sql ③ 删前一天已摘登记的分区（逐行 ALTER TABLE … DROP PARTITION）→ ④ 快照摘登记 → ⑤ 维表副本摘登记')))
    _rows(S, '调度工作流', (('工作流', '日调度'), ('步骤', 0), ('节点', 'dq.dim_opr_data_ready_f'), ('类型', '质检'), ('说明', '数据就绪登记 质检（SLA / 登记与实际一致）'), ('分层', 'DIM'),
                          ('失败处理', '告警'), ('规则数', nq.get('dim_opr_data_ready_f', 0)), ('等待（上游）', '、'.join(ready_nodes + ['dim_opr_data_ready_f'] + [f'sync.{d}' for d in _RF if wf_of.get(f'dq.{d}', '日调度') == '日调度']))))
    W = lambda wf, node, typ, desc, wait, exe, fail='', layer='DIM', **kw: _rows(S, '调度工作流', tuple((k, v) for k, v in (
        ('工作流', wf), ('步骤', 0), ('节点', node), ('类型', typ), ('说明', desc), ('分层', layer if typ not in ('开始', '结束') else ''), ('失败处理', fail),
        ('规则数', nq.get(node, 0)), ('等待（上游）', wait), ('执行 / 说明', exe)) if v != '') + tuple(kw.items()))
    W('月度关账', 'start.close', '开始', '每月 3 日 06:00 关上月（留 2 天处理月末迟到与补数）', '', '依赖日调度 dq.dim_opr_data_ready_f 在上月末后第 2 天通过；${period_code} = 上月 yyyyMM')
    W('月度关账', 'open.dim_fin_period_close_f', '任务', '开期：登记待关期间的受控表', 'start.close', 'sql/starrocks/dim_fin_period_close_f.sql ①')
    W('月度关账', 'gate.dim_fin_period_close_f', '质检', '关账检查（顺序关账 / 每天就绪 / 待归类清零 / 控制数）', 'open.dim_fin_period_close_f', '任一不过则不关账、电话告警；通过后把控制数传给下一节点', '阻断')
    W('月度关账', 'dim_fin_period_close_f', '任务', '关账：写控制数，状态 → CLOSED', 'gate.dim_fin_period_close_f', 'sql/starrocks/dim_fin_period_close_f.sql ②（4 张受控表逐张）')
    W('月度关账', 'dq.dim_fin_period_close_f', '质检', '关账结果核对', 'dim_fin_period_close_f', '本期受控表全部 CLOSED', '阻断')
    W('月度关账', 'end.close', '结束', '发布「已关账至」', 'dq.dim_fin_period_close_f', '报表服务前置查询读取 close_status，下一次查询即生效')
    W('日调度', 'audit.dim_fin_period_close_f', '质检', '关账审计：已关期间未被改动', 'dq.dim_opr_data_ready_f', '近 3 个已关期间的控制数核对', '告警')
    W('补数 / 重述', 'start.rerun', '开始', '人工发起：补数（未关期间）或重述（已关期间）', '', '补数：${rerun_from} 起按天串行；重述：${restate_no}、${post_date}、被更正日期清单')
    W('补数 / 重述', 'guard.rerun', '质检', '补数守卫：不进已关账期间', 'start.rerun', '通过后才标 STALE、重跑、同步（dim_opr_data_ready_f.sql ②）', '阻断')
    W('补数 / 重述', 'guard.restate', '质检', '重述守卫：只改已关期间、过账日未关未就绪', 'start.rerun', '', '阻断')
    W('补数 / 重述', 'restate.dwd_fin_merchant_order_fund_di', '任务', '重述：已关日期按现行口径重算，差额过账为调整行', 'guard.restate',
      'sql/dwd/dwd_fin_merchant_order_fund_di.sql ②（被更正日期从早到晚逐日执行）；过账日的日调度照常跑，调整行随快照 / 服务表同步生效', '', 'DWD')
    W('补数 / 重述', 'end.rerun', '结束', '完成', 'guard.rerun、restate.dwd_fin_merchant_order_fund_di', '补数：从起始日起逐日重新登记 READY；重述：次日可见')
    rt_plan = [('ods_fin_fund_flow_rt', 'ODS', 'Flink CDC 源表：pft-finance.t_fund_flow'), ('ods_ord_refund_detail_rt', 'ODS', 'Flink CDC 源表：pft-order.t_refund_detail'),
               ('ods_ord_ticket_rt', 'ODS', 'Flink CDC 源表：pft-order.t_ticket'), ('dwd_ord_ticket_rt', 'DWD', 'Flink 作业 flink_job_fin_report 写 StarRocks'),
               ('dwd_fin_refund_payment_rt', 'DWD', 'Flink 作业 flink_job_fin_report 写 StarRocks'), ('dwd_ord_refund_ticket_rt', 'DWD', 'Flink 作业 flink_job_fin_report 写 StarRocks'), ('dwd_fin_balance_detail_rt', 'DWD', 'Flink 作业 flink_job_fin_report 写 StarRocks'),
               ('dwd_fin_merchant_order_fund_rt', 'DWD', 'StarRocks 定时任务 1 分钟一次，只重算今日分区（报表服务直接查本表）')]
    for k, (tb, layer, exe) in enumerate(rt_plan):
        _rows(S, '调度工作流', (('工作流', '实时作业'), ('步骤', 1 + 2 * k), ('节点', tb), ('类型', '任务'), ('说明', cn[tb]), ('分层', layer), ('规则数', 0), ('执行 / 说明', exe)))
        if layer != 'ODS':
            _rows(S, '调度工作流', (('工作流', '实时作业'), ('步骤', 2 + 2 * k), ('节点', f'dq.{tb}'), ('类型', '监控'), ('说明', cn[tb] + ' 监控'), ('分层', layer),
                                  ('失败处理', '告警'), ('规则数', nq.get(tb, 1)), ('等待（上游）', tb)))
    # 质量规则
    qi = {c: i for i, c in enumerate(S['质量规则']['cols'])}
    nid = 1 + max(int(re.sub(r'\D', '', str(r[qi['规则编号']])) or 0) for r in S['质量规则']['rows'])
    for flow, rules in (('日调度', DQ), ('实时作业', RT_DQ)):
        for tb, dim_, text, lvl, fail, expect, note, sql in rules:
            _rows(S, '质量规则', (('规则编号', f'R{nid:04d}'), ('工作流', flow), ('质检节点', f'dq.{tb}'), ('表', tb), ('质量维度', dim_), ('规则', text), ('级别', lvl),
                                ('失败处理', fail), ('期望', expect), ('说明', note), ('检测 SQL', sql)))
            nid += 1
    for flow, node, tb, dim_, text, lvl, fail, expect, note, sql in CLOSE_DQ:
        _rows(S, '质量规则', (('规则编号', f'R{nid:04d}'), ('工作流', flow), ('质检节点', node), ('表', tb), ('质量维度', dim_), ('规则', text), ('级别', lvl),
                            ('失败处理', fail), ('期望', expect), ('说明', note), ('检测 SQL', sql)))
        nid += 1
    # DWS 口径
    D_ = S['DWS口径']
    di = {c: i for i, c in enumerate(D_['cols'])}
    na = 1 + max(int(str(r[di['口径编码']])[1:]) for r in D_['rows'] if str(r[di['口径编码']]).startswith('A') and str(r[di['口径编码']])[1:].isdigit())
    code_of = {}

    def kou(en, cn_, k, fx, unit, tcal, src, dws, ads):
        nonlocal na
        _rows(S, 'DWS口径', (('口径编码', f'A{na:03d}'), ('英文名', en), ('中文名', cn_), ('口径类型', '原子指标'), ('业务域', DOM), ('业务口径', k), ('计算公式', fx),
                            ('单位', unit), ('时间口径', tcal), ('数据类型', 'BIGINT' if unit in ('张', '笔') else 'DECIMAL(18,6)'),
                            ('精度/展示', f'整数，单位：{unit}' if unit in ('张', '笔') else '元，保留 2 位小数'), ('来源明细表', src), ('落地 DWS 表', dws), ('被哪些 ADS 表使用', ads)))
        code_of[en] = f'A{na:03d}'
        na += 1
    ADSU = '报表服务现场汇总（查 dwd_fin_merchant_order_fund_rt，不落 ADS）'
    SVC_D = 'dwd_fin_merchant_order_fund_di（明细；报表服务按所选维度现场汇总）'
    for m, r_, c_, cn_, k in MEAS:
        kou(f'{m}_amt', cn_, k, f'{cn_} = SUM(金额)；条件：报表={r_}，列={c_}；本方商户视角', '元', '动作发生时间（收 / 付 = 支付，退 = 退款到账，结算 = 核销解冻）',
            F_, SVC_D, ADSU)
    for q, cn_, k, w, e in QTYS:
        kou(q, cn_, k, f'{cn_} = SUM({e})；条件：{w}', '张', '动作发生时间', F_, SVC_D, ADSU)
    kou('unsettled_amt', '在途金额（期末预收 / 期末预付）', '截至统计日日终已卖出（已采购）、尚未核销且未退款的金额',
        '在途 = 上日在途 + SUM(当日余额影响)；时点值，取日终快照，不跨期相加；报表期初 / 期末 = 快照 + 明细累计', '元', '统计日日终快照', F_, 'dws_fin_merchant_unsettled_df', ADSU)
    kou('fund_in_amt', '资金流入', '本期实际进入可用余额的金额（含结算解冻、充值）', '资金流入 = SUM(变动金额 > 0)；余额报表只取归属 仅余额 / 费用收支', '元', '流水发生时间',
        'dwd_fin_balance_detail_di', 'dwd_fin_balance_detail_di（明细；报表服务现场汇总）', '报表服务现场汇总（查 dwd_fin_balance_detail_rt，不落 ADS）')
    kou('fund_out_amt', '资金流出', '本期实际离开可用余额的金额（含提现、应用套餐、手续费）', '资金流出 = −SUM(变动金额 < 0)；余额报表只取归属 仅余额 / 费用收支', '元', '流水发生时间',
        'dwd_fin_balance_detail_di', 'dwd_fin_balance_detail_di（明细；报表服务现场汇总）', '报表服务现场汇总（查 dwd_fin_balance_detail_rt，不落 ADS）')
    # ADS 业务指标：多维汇总（离线 / 实时）× 报表列、余额报表、总览、派生
    A_ = S['ADS业务指标']
    ai = {c: i for i, c in enumerate(A_['cols'])}
    nb = 1 + max(int(re.sub(r'\D', '', str(r[ai['指标编码']])) or 0) for r in A_['rows'])

    def met(name, field, k, fx, unit, rt, base, ads, adscn, grain, src, typ='原子指标', snap=False, freq=None, mode=None):
        nonlocal nb
        _rows(S, 'ADS业务指标', (('指标编码', f'B{nb:04d}'), ('业务指标名', name), ('字段名', field), ('业务口径', k), ('计算公式', fx), ('单位', unit),
                                 ('统计周期', '今日' if rt else '当日'), ('修饰词', '—'), ('时间口径', '统计日日终快照' if snap else '动作发生时间'),
                                 ('数据类型', 'BIGINT' if unit in ('张', '笔') else 'DECIMAL(20,6)' if unit == '%' else 'DECIMAL(18,6)'),
                                 ('精度/展示', f'整数，单位：{unit}' if unit in ('张', '笔') else '百分比，保留 2 位' if unit == '%' else '元，保留 2 位小数'),
                                 ('更新频率', freq or ('实时（分钟级刷新）' if rt else '每日 T+1')), ('离线/实时', mode or ('实时' if rt else '离线')),
                                 ('基础口径', f'{code_of[base]} {base}' if base in code_of else '—'), ('口径类型', typ), ('ADS表', ads), ('ADS表中文名', adscn),
                                 ('分析粒度', grain), ('来源 DWS', src), ('使用端', '商户后台 · 财务 · 报表中心')))
        nb += 1
    REP = [('预收报表', 'ADV_RECEIPT', [('期初预收', 'close_amt', '区间首日前一天的 close_amt 之和（时点值）', 'unsettled_amt', True), ('本期收', 'in_amt', '订单卖出金额（含授信）', 'adv_receipt_receive_amt', False),
                                       ('本期退', 'out_amt', '退给下级的金额', 'adv_receipt_refund_amt', False), ('转实收', 'trans_amt', '因履约转入确认收入的金额', 'adv_receipt_to_revenue_amt', False),
                                       ('期末预收', 'close_amt', '区间末日的 close_amt 之和（时点值）', 'unsettled_amt', True), ('预收净票数', 'net_ticket_qty', '售票记正、退款记负', 'sale_ticket_qty', False)]),
           ('预付报表', 'ADV_PAYMENT', [('期初预付', 'close_amt', '区间首日前一天的 close_amt 之和（时点值）', 'unsettled_amt', True), ('本期付', 'in_amt', '向上级采购付款金额', 'adv_payment_pay_amt', False),
                                       ('本期退回', 'out_amt', '上级退回金额', 'adv_payment_return_amt', False), ('转实付', 'trans_amt', '因履约转入成本确认的金额', 'adv_payment_to_cost_amt', False),
                                       ('期末预付', 'close_amt', '区间末日的 close_amt 之和（时点值）', 'unsettled_amt', True), ('预付净票数', 'net_ticket_qty', '采购记正、退回记负', 'buy_ticket_qty', False)]),
           ('确认收入报表', 'REVENUE', [('履约收入', 'confirm_amt', '因核销确认的收入，按订单实收金额（实收单价 × 核销数量）', 'revenue_confirm_amt', False),
                                       ('确认收入票数', 'confirm_ticket_qty', '核销确认的票数', 'revenue_ticket_qty', False)]),
           ('确认成本报表', 'COST', [('成本结算', 'confirm_amt', '因核销确认的成本，按订单买入金额', 'cost_confirm_amt', False), ('确认成本票数', 'confirm_ticket_qty', '核销确认的票数', 'cost_ticket_qty', False)])]
    # 报表指标不落 ADS：报表服务按所选维度从明细服务表现场汇总（今日实时 + 历史 T+1 覆盖），时点值 = 日终快照 + 明细累计
    FQ, MD = '今日分钟级 + 历史 T+1 覆盖', '实时 + 离线（同一张服务表）'
    for rep, code, ms in REP:
        for nm, fld, k, base, snap in ms:
            unit = '张' if fld.endswith('_qty') else '元'
            met(nm, fld, f'{rep}：{k}。', f"{nm} = {'快照（:snap_dt 日终）+ 截至时点的 balance_effect_amt 累计（时点值）' if snap else 'SUM(明细)'}；条件 report_code = '{code}'；按所选维度现场汇总",
                unit, False, base, 'dwd_fin_merchant_order_fund_rt', '订单资金明细服务表（报表服务现场汇总，不落 ADS）', '所选维度 × 日 / 月（查询时决定）',
                'dws_fin_merchant_unsettled_df（期初起点）、dwd_fin_merchant_order_fund_rt' if snap else 'dwd_fin_merchant_order_fund_rt', snap=snap, freq=FQ, mode=MD)
    for nm, fld, k, base, snap in (('期初余额', 'balance_open_amt', '区间首日之前的日终可用余额（时点值）', '—', True), ('资金流入', 'balance_in_amt', '本期实际进入可用余额的金额', 'fund_in_amt', False),
                                   ('资金流出', 'balance_out_amt', '本期实际离开可用余额的金额', 'fund_out_amt', False), ('期末余额', 'balance_close_amt', '区间末日日终可用余额（时点值）', '—', True)):
        met(nm, fld, f'余额报表：{k}。', f"{nm} = {'账户余额快照（:snap_dt 日终）+ 截至时点的 change_amt 累计（时点值）' if snap else 'SUM(change_amt 按方向)'}；按日期 × 账本现场汇总", '元', False, base,
            'dwd_fin_balance_detail_rt', '资金流水明细服务表（报表服务现场汇总，不落 ADS）', '日 / 月 × 账本（查询时决定）',
            'dws_fin_account_balance_df（期初起点）、dwd_fin_balance_detail_rt' if snap else 'dwd_fin_balance_detail_rt', snap=snap, freq=FQ, mode=MD)
    for nm, fx, unit in (('未结转差额', '期末预收 − 期末预付（正：钱先到、服务未履约；负：先付采购款、存在垫资）', '元'), ('订单毛利', '履约收入 − 成本结算', '元'),
                         ('毛利率', '订单毛利 ÷ 履约收入 × 100', '%'), ('费用收支净额', '费用收入 − 费用支出（二期）', '元'),
                         ('净利', '订单毛利 + 费用收支净额（即 毛利 − 费用净支出）', '元'), ('净利率', '净利 ÷ 履约收入 × 100', '%')):
        met(nm, '—', f'派生指标（3.7 / 3.8），不独立取数、不落表，查询时由明细现场汇总得出（原则 5）。', nm + ' = ' + fx, unit, False, '—',
            'dwd_fin_merchant_order_fund_rt', '订单资金明细服务表（报表服务现场汇总）', '所选维度 × 日 / 月', 'dwd_fin_merchant_order_fund_rt、dwd_fin_balance_detail_rt', typ='派生指标', freq=FQ, mode=MD)
    # 总线矩阵
    B_ = S['总线矩阵']
    bi = {c: i for i, c in enumerate(B_['cols'])}
    for layer, tb, cn_ in (('DWS', 'dws.dws_fin_merchant_unsettled_df', '预收预付在途快照'),):
        r = [''] * len(bi)
        r[bi['分层']], r[bi['表名']], r[bi['中文名']] = layer, tb, cn_
        for d in ('日期', '租户（商户/供应商/分销商）') + (('SKU', '渠道/接入端', '员工', '支付渠道', '产品(SPU)', '分销关系') if ('order' in tb or 'unsettled' in tb) else ('账户',) if 'balance' in tb else ()):
            if d in bi:
                r[bi[d]] = '●'
        B_['rows'].append(r)
    # 分层汇总表数
    li = {c: i for i, c in enumerate(L_['cols'])}
    cnt = {}
    for x in T:
        cnt[x['layer']] = cnt.get(x['layer'], 0) + 1
    for r in L_['rows']:
        if r[li['分层']] in cnt and str(r[li['表数']]).isdigit():
            r[li['表数']] = int(r[li['表数']]) + cnt[r[li['分层']]]
        if r[li['分层']] == '实时链路' and str(r[li['表数']]).isdigit():
            r[li['表数']] = int(r[li['表数']]) + sum(v for k, v in cnt.items() if '实时' in k)
            for lay in ('ODS', 'DWD', 'DWS', 'ADS'):
                k = cnt.get(f'{lay}（实时）', 0)
                if k:
                    r[li['说明']] = re.sub(rf'{lay} (\d+)', lambda m: f'{lay} {int(m.group(1)) + k}', str(r[li['说明']]))
    # 待确认事项
    tdi = {c: i for i, c in enumerate(S['待确认事项']['cols'])}
    n0 = max(int(r[tdi['序号']]) for r in S['待确认事项']['rows'] if str(r[tdi['序号']]).isdigit())
    for k, (cat, q, how, imp) in enumerate(TODO, 1):
        _rows(S, '待确认事项', (('序号', n0 + k), ('类别', cat), ('问题', q), ('当前处理 / 建议', how), ('影响', imp)))
    for spec in RT_HIST:   # 实时回找表：建表 + 初始化 + 日同步 + 保留（列类型取字典里离线表的定义）
        ETL[spec[0]] = ('starrocks', hist_sql(spec, [(r[fi['字段名']], str(r[fi['类型']]).upper(), str(r[fi['字段注释']] or '')) for r in fields_of[f'dwd.{spec[0]}']]))
    etl = {}
    layer_of = {x['name'].split('.', 1)[1]: x['layer'] for x in T}
    for name, (kind, sql) in ETL.items():
        L = layer_of[name].replace('（实时）', '')
        path = {'hive': f'sql/{L.lower()}/{name}.sql', 'flink': f'sql/flink/{name}.sql', 'starrocks': f'sql/starrocks/{name}.sql'}[kind]
        review = len(re.findall(r'待确认：', sql))
        nf = sum(1 for r in F_s['rows'] if str(r[fi['表名（库.表）']]).endswith('.' + name))
        etl[name] = {'sql': sql.strip('\n'), 'kind': kind, 'path': path, 'stats': {'auto': 0, 'rule': max(nf - review, 0), 'review': review}}
    return etl, added


# ---------------------------------------------------------------- 维表服务副本（StarRocks）：建表 + 同步，每张维表一个文件 sql/starrocks/<表>.sql
def sr_dims(S):
    """按最终字典（改名 / 精度统一之后）生成维表服务副本：列与 Hive 同名同类型（排序键提前、去掉个人信息列）。返回 {表: {sql, path, kind}}"""
    F_ = S['字段清单']
    fc = {c: i for i, c in enumerate(F_['cols'])}
    tc = {c: i for i, c in enumerate(S['表清单']['cols'])}
    cn_all = {str(r[tc['表名（库.表）']]): r[tc['表中文名']] for r in S['表清单']['rows']}
    out = {}
    for d, kind, key, keep, use in SR_DIMS:
        full = f'dim.{d}'
        fs = [(r[fc['字段名']], str(r[fc['类型']]).upper(), str(r[fc['字段注释']] or '')) for r in F_['rows'] if r[fc['表名（库.表）']] == full]
        names = [f[0] for f in fs]
        assert all(k in names for k in key), (d, key)
        assert kind == 'f' or 'travel_date' in names, d
        drop = [f for f in fs if f[0] in SR_DIM_DROP]
        fs = [f for f in fs if f[0] not in SR_DIM_DROP]
        fs = sorted(fs, key=lambda f: (key.index(f[0]) if f[0] in key else len(key), f[0] == 'travel_date'))   # 排序键在前，分区列在末
        def typ(f):
            if f[0] == 'travel_date':
                return 'VARCHAR(8)'
            if f[1] == 'STRING' and f[0] in key:
                return 'VARCHAR(64)'          # 排序键用定长上限的 VARCHAR（前缀索引）
            return f[1]
        cmt = lambda x: x.replace("'", "''").split('；')[0][:80]
        w = max(len(f[0]) for f in fs) + 2
        cols_ddl = ',\n'.join(f"    {f[0]:<{w}}{typ(f):<16}{'NOT NULL ' if f[0] == 'travel_date' else ''}COMMENT '{cmt(f[2]) if f[0] != 'travel_date' else '分区日期 yyyyMMdd（= Hive 分区；报表服务按登记表取）'}'" for f in fs)
        cl = ',\n       '.join(f[0] for f in fs)
        cn = cn_all.get(full, d)
        keep_txt = {'zip': f'只同步当前版本；按 travel_date 日分区，保留最近 {keep} 个就绪分区', 'df': f'按 travel_date 日分区，保留最近 {keep} 个就绪分区', 'f': '不分区，整表原子替换'}[kind]
        why = [f'用途：{use}',
               'Hive 维表仍是唯一加工源；本表是同步出的只读副本，列与 Hive 同名同义，报表服务 / StarRocks 加工只读本表，不再经 hive_catalog 读外表',
               keep_txt + ('；同步完成后登记 dim_opr_data_ready_f，报表服务按登记取本表分区（参数 :dt_' + d + '），当日同步有误标 STALE 即自动退回上一个分区' if kind != 'f' else
                           '；不登记：日期维度 / 码表 / 规则表没有「哪一天的版本」之分，读到的总是最近一次完整同步的结果'),
               ('超出保留个数的分区：先摘登记，次日删分区（dim_opr_data_ready_f.sql ③ ⑤）' if kind != 'f' else '同步漏跑由质检「维表服务副本与 Hive 一致」发现')]
        if drop:
            why.append('不同步个人信息列：' + '、'.join(f'{f[0]}（{SR_DIM_DROP[f[0]]}）' for f in drop) + '——报表不用，最小可用')
        perf = [f'排序键 {", ".join(key)} = 报表 / 加工的关联键，按键取值走前缀索引；维表小，查询侧可广播',
                '同步只读 Hive 当日一个分区（_f 读整表），INSERT OVERWRITE 先写临时分区再原子交换：同步中、同步失败都不影响正在跑的查询']
        ddl = (f"-- ① 建表（一次性，上线前执行）：列与 Hive 同名同类型，排序键放最前{'，分区列放最后' if kind != 'f' else ''}\n"
               f"CREATE TABLE IF NOT EXISTS {full} (\n{cols_ddl}\n)\n"
               f"DUPLICATE KEY ({', '.join(key)})   -- 排序键 = 关联键\n"
               f"COMMENT '{cn} · 服务副本（{keep_txt}）'\n"
               + ("PARTITION BY (travel_date)   -- 列表达式分区：写入新日期自动建分区，分区名 p + 日期（StarRocks ≥ 3.1）\n" if kind != 'f' else '')
               + f"DISTRIBUTED BY HASH ({key[0]})   -- 分桶数不写：按数据量自动定\n"
               'PROPERTIES ("replication_num" = "3");\n')
        if kind == 'f':
            sync = (f"-- ② 同步（节点 sync.{d}，等 dq.{d}）：整表替换；INSERT OVERWRITE 原子生效，读的查询看到的要么全旧要么全新\n"
                    f"INSERT OVERWRITE {full} (\n       {cl}\n)\nSELECT {cl}\nFROM hive_catalog.{full};\n")
        else:
            sync = (f"-- ② 同步（节点 sync.{d}，等 dq.{d}）：只替换当日分区，写入行数回传登记节点 ready.{d}\n"
                    "SET dynamic_overwrite = true;   -- 动态覆盖：只替换结果涉及的分区，其余分区不动（StarRocks ≥ 3.4）\n"
                    f"INSERT OVERWRITE {full} (\n       {cl}\n)\nSELECT {cl}\nFROM hive_catalog.{full}\n"
                    "WHERE travel_date = '${bizdate}'"
                    + ("\n  AND end_date = '9999-12-31';   -- 只要当前版本：报表名称按当前版本显示，历史版本留在 Hive\n" if kind == 'zip' else ';\n'))
        out[d] = {'sql': hdr(full + '（StarRocks 服务副本）', cn, why, perf) + '\n' + ddl + '\n' + sync, 'path': f'sql/starrocks/{d}.sql', 'kind': 'starrocks'}
    return out


# ---------------------------------------------------------------- 明细服务表（StarRocks）物理设计：建表语句按最终字典生成（改名 / 精度统一之后）
# 两类写入共用一张表：实时只写今日（订单资金 = 定时任务覆盖今日分区；资金流水 = Flink 追加今日新流水），离线 T+1 整日分区覆盖（以离线为准）。
# (表, 模型, 主键, 排序键, 分区列, 分桶列, 布隆过滤列, 设计说明)
SR_SERVE = [
    ('dwd_fin_merchant_order_fund_rt', 'DUPLICATE', [], ['merchant_tenant_id', 'report_code', 'measure_code', 'event_time'], ['travel_date', 'adjust_batch_no'],
     ['merchant_tenant_id'], ['source_no', 'order_group_no', 'order_no', 'ticket_no'],
     ['明细模型（不去重）：两个写入方都是「整分区覆盖」（实时 INSERT OVERWRITE 今日、离线 T+1 INSERT OVERWRITE 当日），不存在按行更新，明细模型扫描最快、写入最省',
      '分区 = (travel_date, adjust_batch_no) 两级列表分区，与 Hive 分区一一对应：日常只覆盖 (日, NONE)；重述调整行落 (过账日, 重述批次) 自己的分区，T+1 同步随过账日一起带过来，已关账日期的分区永不改写',
      '排序键 = 报表服务每条查询的固定过滤（本方商户 → 报表 → 列）+ 交易时间（明细页按时间排序、翻页）；列顺序不动，与离线逐列一致',
      '分桶 = 本方商户：每条查询都带 merchant_tenant_id = :mid，只扫一个桶；单个商户一天超过全表一成时（大商户倾斜）改 HASH(merchant_tenant_id, fund_event_id)，代价是查询扫全部桶',
      '布隆过滤：明细页按业务流水号 / 业务订单号 / 关联订单号 / 票号精确查找时跳过不含该值的数据块']),
    ('dwd_fin_fund_flow_rt', 'PRIMARY', ['flow_no', 'travel_date'], ['merchant_tenant_id', 'report_code', 'account_no', 'flow_time'], ['travel_date'],
     ['flow_no'], ['related_no', 'biz_order_no'],
     ['主键模型（flow_no + travel_date）：实时由 Flink 逐条追加，作业从检查点恢复、重放 binlog 时同一流水再写一次只会覆盖同一行，不会重复记账；分区列必须在主键里',
      '主键模型要求主键列排在最前：flow_no、travel_date 提到前面，其余列与离线同序；同步 / 写入一律按列名写，不依赖列序',
      '分区 = travel_date 日分区，与 Hive 一一对应：实时只写今日分区；离线 T+1 整日覆盖（离线是全部账户的流水，与实时口径相同）',
      '排序键（ORDER BY，与主键分开）= 本方商户 → 报表归属 → 账本 → 流水时间：余额 / 费用收支 / 待归类都按 merchant_tenant_id + report_code 过滤，账本维度再按 account_no，明细按时间排序',
      '分桶 = 流水号（主键模型的分桶列必须取自主键）：查询按排序键前缀在每个桶内跳块；数据按流水号均匀分布，不会因大商户倾斜',
      '布隆过滤：明细页按关联业务号 / 业务订单号精确查找']),
    ('dws_fin_merchant_unsettled_df', 'SNAP', [], ['merchant_tenant_id', 'report_code', 'ticket_no'], ['travel_date'],
     ['merchant_tenant_id'], [],
     ['日终快照的服务副本：Hive 是唯一加工源，本表只由 T+1 同步写（无实时写入）；报表服务只读登记为 READY 的一个日分区（:snap_dt）作期初起点',
      '明细模型：整日分区覆盖，不按行更新',
      '分区 = travel_date 日分区；保留近 62 天日快照 + 每月末，到期先摘登记、次日删分区（dim_opr_data_ready_f.sql ④ ⑤）',
      '排序键 / 分桶 = 本方商户 → 报表：期初查询固定条件 travel_date = :snap_dt AND merchant_tenant_id = :mid AND report_code = …，只扫一个分区的一个桶']),
    ('dws_fin_account_balance_df', 'SNAP', [], ['account_no'], ['travel_date'],
     ['account_no'], [],
     ['日终快照的服务副本：Hive 是唯一加工源，本表只由 T+1 同步写（无实时写入）；报表服务只读登记为 READY 的一个日分区（:snap_dt）作期初起点',
      '明细模型：整日分区覆盖，不按行更新',
      '分区 = travel_date 日分区；保留近 62 天日快照 + 每月末，到期先摘登记、次日删分区（dim_opr_data_ready_f.sql ④ ⑤）',
      '排序键 / 分桶 = 账户编号：期初查询按本方商户的账本清单（account_no IN …）取，按键走前缀索引']),
]


def sr_serve(S):
    """明细服务表建表语句（StarRocks）。返回 {表: (建表 SQL, T+1 同步 SQL 或 None)}；订单资金明细的同步已在其加工逻辑里，只回建表"""
    F_ = S['字段清单']
    fc = {c: i for i, c in enumerate(F_['cols'])}
    tc = {c: i for i, c in enumerate(S['表清单']['cols'])}
    cn_all = {str(r[tc['表名（库.表）']]): r[tc['表中文名']] for r in S['表清单']['rows']}
    out = {}
    for tb, model, key, order, part, bkt, bf, why in SR_SERVE:
        full = f"{tb.split('_')[0]}.{tb}"
        di = full if model == 'SNAP' else full[:-3] + '_di'   # 离线源表：快照同名，服务表 _rt ← _di
        fs = [(r[fc['字段名']], str(r[fc['类型']]).upper(), str(r[fc['字段注释']] or '')) for r in F_['rows'] if r[fc['表名（库.表）']] == full]
        fd = [r[fc['字段名']] for r in F_['rows'] if r[fc['表名（库.表）']] == di]
        names = [f[0] for f in fs]
        assert names == fd, (tb, '实时服务表与离线表列不一致')
        assert all(k in names for k in key + order + part + bkt + bf), tb
        assert model != 'PRIMARY' or (set(part) <= set(key) and set(bkt) <= set(key)), tb   # 主键模型：分区列、分桶列都须在主键里
        if model == 'PRIMARY':
            fs = sorted(fs, key=lambda f: key.index(f[0]) if f[0] in key else len(key))
        idx = set(key + order + part)
        def typ(f):
            if f[0] == 'travel_date':
                return 'VARCHAR(8)'
            if f[1] == 'STRING' and f[0] in idx:
                return 'VARCHAR(64)'      # 排序 / 分区 / 主键列用有上限的 VARCHAR
            return f[1]
        nn = set(part) | (set(key) if model == 'PRIMARY' else set())
        def cmt(x):   # 字段注释取第一句；截断处若留下未闭合的括号，截到括号前
            x = x.replace("'", "''").split('；')[0][:80]
            return x[:x.rindex('（')].rstrip('，, ') if x.count('（') > x.count('）') else x
        w = max(len(f[0]) for f in fs) + 2
        cols_ddl = ',\n'.join(f"    {f[0]:<{w}}{typ(f):<16}{'NOT NULL ' if f[0] in nn else ''}COMMENT '{cmt(f[2])}'" for f in fs)
        cn = cn_all.get(full, tb)
        head = (f"-- ① 建表（一次性，上线前执行；StarRocks ≥ 3.3：{'主键模型' if model == 'PRIMARY' else '明细模型'}可单独指定排序键 ORDER BY；列表达式分区写入新值时自动建分区）\n"
                + ''.join(f'--    · {x}\n' for x in why))
        ddl = (head + f"CREATE TABLE IF NOT EXISTS {full} (\n{cols_ddl}\n)\n"
               + (f"PRIMARY KEY ({', '.join(key)})   -- 主键：同一流水重复写入只保留一行（幂等）\n" if model == 'PRIMARY' else '')
               + f"COMMENT '{cn}'\n"
               + f"PARTITION BY ({', '.join(part)})   -- 列表达式分区：与 Hive 分区一一对应，写入新值自动建分区\n"
               + f"DISTRIBUTED BY HASH ({', '.join(bkt)})   -- 分桶数不写：按数据量自动定\n"
               + f"ORDER BY ({', '.join(order)})   -- 排序键：报表服务的固定过滤在前\n"
               + 'PROPERTIES (\n    "replication_num" = "3"'
               + (f',\n    "bloom_filter_columns" = "{", ".join(bf)}"' if bf else '')
               + (',\n    "enable_persistent_index" = "true"   -- 主键索引落盘，内存只放热数据' if model == 'PRIMARY' else '')
               + '\n);\n')
        sync = None
        if model != 'DUPLICATE':
            cl = ',\n       '.join(names)
            sync = (f"-- {'③' if model == 'PRIMARY' else '②'} 离线 T+1 同步覆盖（节点 sync.{tb}，等离线 {di.split('.')[1]} 质检通过；同步后 ready.{tb} 登记就绪）：整日分区替换，以离线为准；"
                    "${bizdate} 落在已关账期间时拒绝执行（关账守卫）\n"
                    + ("--    覆盖前先跑实时 / 离线对账质检（差异告警，不阻断）；INSERT OVERWRITE 先写临时分区再原子交换，同步中报表查询看到的要么全旧要么全新\n"
                       "--    昨日分区此时已无实时写入（Flink 只写流水发生日 = 今日）；零点前后的迟到流水落在发生日分区，T+1 覆盖时以离线为准\n" if model == 'PRIMARY' else
                       "--    INSERT OVERWRITE 先写临时分区再原子交换：同步中、同步失败都不影响正在跑的查询（它们读的是已登记的旧分区）\n")
                    + "SET dynamic_overwrite = true;   -- 动态覆盖：只替换结果涉及的日分区（StarRocks ≥ 3.4）\n"
                    f"INSERT OVERWRITE {full} (\n       {cl}\n)\nSELECT {cl}\nFROM hive_catalog.{di}{'   -- 全部账户的流水（与实时口径相同）' if model == 'PRIMARY' else ''}\n"
                    "WHERE travel_date = '${bizdate}';\n")
        out[tb] = (ddl, sync, cn)
    return out
