"""页面「财务报表」：需求原型 → 交互 → 表怎么出 → 报表服务直接查 OLAP 明细的 SQL（不为报表定制 ADS）。

依据《3.0 通用财务报表 · 需求说明》v1.0、《口径说明》2026-11-24 版与业务原型（商户后台 · 财务 · 报表中心）。
SQL 由 templates/finsql.js 按界面状态动态拼装（StarRocks 方言，参数 :name 占位；维度列名只能取下表 DIM_UI 里的白名单）。本文件只产出报表元数据（meta）。
"""
from supplement.fin_report import DIMS, MEAS, RULES, report_col_rows
SIGN = {(r[6], r[7]): r[9] for r in RULES}   # (报表, 归属列编码) → 余额方向（归属规则 sign_qty）
PLAIN_COL = {m[0] + '_amt': m[4] for m in MEAS}   # 报表列 → 一句话口径（MEAS：列前缀, 报表, 列, 中文名, 口径）

DOC = '《3.0 通用财务报表 · 需求说明》v1.0（2026-11-24）· 业务原型 v1.0 · 今日实时、T+1 离线同步覆盖；报表服务直接查 StarRocks 明细服务表 + 日终快照，汇总 / 明细都现场算，不为报表定制 ADS；维表查 StarRocks 维表服务副本，不读 Hive 外表'

# 订单报表的维度（原型「统计维度」芯片）：列, 界面名, 适用侧, 名称翻译
DIM_UI = [
    ('spu_id', '产品', '共用', ('dim.dim_prd_spu_zip', 'spu_id', 'spu_name')),
    ('sku_id', '票种', '共用', ('dim.dim_prd_sku_zip', 'sku_id', 'sku_name')),
    ('channel_type', '下单渠道', '共用', None),
    ('seller_staff_id', '售票员', '共用', ('dim.dim_sup_staff_zip', 'staff_id', 'staff_name')),
    ('sale_point_code', '售票站点', '共用', None),
    ('payer_tenant_id', '付款方（分销商）', '收侧', ('dim.dim_sup_tenant_zip', 'tenant_id', 'tenant_name')),
    ('sale_unit_price_amt', '卖出单价', '收侧', None),
    ('receive_pay_method_type', '收款支付方式', '收侧', None),
    ('payee_tenant_id', '收款方（供应商）', '付侧', ('dim.dim_sup_tenant_zip', 'tenant_id', 'tenant_name')),
    ('buy_unit_price_amt', '买入单价', '付侧', None),
    ('pay_pay_method_type', '付款支付方式', '付侧', None),
]
assert {d[0] for d in DIM_UI} <= set(DIMS)
DUI = {d[0]: d for d in DIM_UI}
SIDE_DIMS = {s: [d[0] for d in DIM_UI if d[2] in ('共用', s)] for s in ('收侧', '付侧')}

# 报表服务只查 OLAP（StarRocks）里通用的明细服务表 + 日终快照，汇总 / 明细都现场算，不为报表定制 ADS：(离线表, 实时服务表)
FACT = ('dwd_fin_merchant_order_fund_di', 'dwd_fin_merchant_order_fund_r_di')   # 订单资金明细
FLOW = ('dwd_fin_fund_flow_di', 'dwd_fin_fund_flow_r_di')                       # 资金流水明细
SNAP = ('dws_fin_merchant_unsettled_df', None)                                # 在途快照（按票）：期初起点、点期初 / 期末下钻
ASNAP = ('dws_fin_account_balance_df', None)                                  # 账户余额日快照：余额期初起点
ADIM = ('dim_fin_account_df', None)                                           # 账户维度：账本 → 商户
ORD_OFF, ORD_RT = 'dwd.dwd_fin_merchant_order_fund_di', 'dwd.dwd_fin_merchant_order_fund_r_di'
DET_OFF, DET_RT = 'dwd.dwd_fin_merchant_order_fund_di', 'dwd.dwd_fin_merchant_order_fund_r_di'
DIMLAB = {'account_no': '账本', 'fee_item_type': '费用项'}   # 资金类报表的固定维度
BDET_OFF, BDET_RT = 'dwd.dwd_fin_fund_flow_di', 'dwd.dwd_fin_fund_flow_r_di'   # 余额明细已并入资金流水明细（本方商户行 report_code 有值）


PARAMS = [(':mid', '本方商户租户ID（登录商户，服务端注入，不接受前端传）'),
          (':d1 / :d2', '统计周期首日 / 末日，yyyyMMdd'),
          (':grain', "时间粒度：'day' 按日 / 'month' 按月（需求 7.6：只有这两档，切换不改变查询区间）"),
          (':dt_<维表>', '维表分区（前置查询，如 :dt_dim_prd_spu_zip）：本次用到的每张分区维表，在数据就绪登记表 dim.dim_opr_data_ready_f 里各自最近 READY 的日期（维表服务副本只保留最近 3 个就绪分区，不取共同日期）；任一维表从未登记则报错'),
          (':snap_dt', '期初起点快照日（前置查询）：快照表在登记表里早于 :d1 的最近 READY 日期；重跑中（STALE）/ 已过保留期的日期不在登记里，自动退回更早的并回放明细'),
          (':b1 / :b2', '下钻桶首日 / 末日：按日 = 该日；不按日期 / 合计行 = :d1 / :d2；按月 = 前置查询从日期维度表取 :r_date 所在自然月在周期内的首末日（取不到即报错）'),
          (':ds_dt', '下钻起点快照日（前置查询）：期初 = 早于 :b1、期末 = 不晚于 :b2 的最近 READY 快照日'),
          (':final_dt', '离线定版至（前置查询，只展示）：服务表最近 READY 日期，页面「数据截至」；之后的日期为今日实时'),
          (':closed_to', '已关账至（前置查询，只展示）：会计期间关账表 dim.dim_fin_period_close_f 里已关期间的最大末日；该日及以前只读，页面标「已关账」'),
          (':page_size / :offset', '明细分页（原型 20 条 / 页）')]


# 单价只进明细、不进汇总维度：近乎连续值（按聚合单分摊后的卖出单价尤甚），做维度会让汇总明细行数成倍膨胀
NO_SUM = {'sale_unit_price_amt', 'buy_unit_price_amt'}
DIFF_DIMS = ['spu_id', 'sku_id', 'payer_tenant_id', 'payee_tenant_id']   # 4.3「未结转」列：日期、产品、票种、付款方、收款方
PROFIT_DIMS = [d[0] for d in DIM_UI if d[0] not in NO_SUM]                                # 4.3「毛利」列：订单维度收付两侧全开
R_IN = [d for d in SIDE_DIMS['收侧'] if d not in NO_SUM]      # 汇总可选维度
R_OUT = [d for d in SIDE_DIMS['付侧'] if d not in NO_SUM]
R_IN_DET, R_OUT_DET = SIDE_DIMS['收侧'], SIDE_DIMS['付侧']     # 明细固定列（含单价）
# 订单报表的列不在这里写：来自报表列定义表 dim_fin_report_column_f（fin_report.REPORT_COLS 是它的维护源），报表服务运行时查同一张表
REPORTS = [
    ('订单报表', [
        dict(k='receipt', name='预收报表', phase='一期', code='ADV_RECEIPT', side='收侧', dims=R_IN, det_dims=R_IN_DET, src=[FACT, SNAP],
             det=FACT),
        dict(k='payment', name='预付报表', phase='一期', code='ADV_PAYMENT', side='付侧', dims=R_OUT, det_dims=R_OUT_DET, src=[FACT, SNAP],
             det=FACT),
        dict(k='revenue', name='确认收入报表', phase='一期', code='REVENUE', side='收侧', dims=R_IN, det_dims=R_IN_DET, src=[FACT],
             det=FACT),
        dict(k='cost', name='确认成本报表', phase='一期', code='COST', side='付侧', dims=R_OUT, det_dims=R_OUT_DET, src=[FACT],
             det=FACT),
    ]),
    ('资金报表', [
        dict(k='balance', name='余额报表', phase='一期', cols='BALANCE', dims=['account_no'], src=[FLOW, ASNAP, ADIM],
             det=FLOW, ui=['期初余额', '资金流入', '资金流出', '期末余额']),
        dict(k='expense', name='费用收支报表', phase='二期', cols='EXPENSE', dims=['fee_item_type'], src=[FLOW],
             det=FLOW, ui=['费用收入', '费用支出', '费用收支净额']),
    ]),
    ('汇总分析', [
        dict(k='diff', name='未结转差额', phase='二期', dims=DIFF_DIMS, src=[FACT, SNAP], det=None,
             ui=['期末预收', '期末预付', '未结转差额']),
        dict(k='profit', name='毛利与净利', phase='二期', dims=PROFIT_DIMS, src=[FACT, FLOW], det=None,
             ui=['确认收入', '确认成本', '订单毛利', '毛利率', '费用收支净额', '净利', '净利率']),
    ]),
    ('异常', [
        dict(k='unclassified', name='待归类流水', phase='一期', dims=[], src=[FLOW], det=None,
             ui=['交易时间', '流水号', '账本', '流水类型', '费用项', '变动金额']),
    ]),
]
for _g, _rs in REPORTS:          # 订单报表的界面列 = 列定义表里的列（按顺序）
    for _r in _rs:
        if 'code' in _r:
            _r['ui'] = list(dict.fromkeys(x['column_name'] for x in report_col_rows(_r['code'])))

# 交互 → 取数（订单报表通用；余额等在各自说明里补差异）
INTERACT = [
    ('统计周期', '日期区间（原型 2026-11-20 ~ 2026-11-24）',
     '只查服务表（*_r_di）：今日分区实时每分钟重算，昨日及以前由离线 T+1 同步覆盖（两表结构一致），一张表查到底；期初 / 期末从「数据就绪登记表」里早于首日的最近一个 READY 快照日起算（保留策略、重跑都体现在登记里，代码不推算），明细从快照次日取到末日',
     '前置查询 :snap_dt = 登记表里该快照早于 :d1 的最近 READY 日期；主 SQL 明细 travel_date > :snap_dt AND <= :d2（常量，分区裁剪静态生效）'),
    ('时间粒度', '按日 / 按月',
     '把每天落到时间桶（与周期取交集）：期间值桶内相加；期初 = 桶首日前一天日终，期末 = 桶末日日终——时点值不跨天相加（5.7）',
     "日期维度表 cal：bkt = 按日 date_no / 按月 GREATEST(month_start_date, :d1)"),
    ('报表列', '各报表的列名、列顺序（4.3）',
     '列定义取自报表列定义表 dim_fin_report_column_f（人工维护，改列不发版，7.4）：每列 = 若干归属列编码，列值 = 这些编码的余额影响 balance_effect_amt 合计，'
     '正负号只由归属规则 sign_qty 决定，所以「期初 + 各期间列 = 期末」天然成立；质检保证每个编码恰好挂在一列（漏挂 / 重复挂都阻断）。'
     '报表服务按报表取一次列定义，按该表 MAX(etl_time) 缓存（sync 节点完成后刷新）；列编码作为字段名拼进 SQL，服务端按白名单格式校验，不合法则整张报表拒绝出数',
     'finsql.js colQuery(报表) → 查列定义表 → colsFrom(行) → 拼汇总 / 下钻；期间列 = SUM(IF(measure_code IN (列的编码), balance_effect_amt, 0))'),
    ('统计维度', '芯片增删、拖动排序、「+ 添加维度」',
     '所选维度 = 汇总明细的分组键，顺序 = 前端出小计的层次；预收 / 确认收入只开放收侧维度（付款方、收款支付方式），预付 / 确认成本只开放付侧（收款方、付款支付方式）（4.3、4.4）；卖出 / 买入单价近乎连续值，不做汇总维度（防分组爆炸），只在明细页展示。列名按白名单拼，不接受前端传任意列名',
     'GROUP BY 时间桶, 维度1, 维度2, …（不做 ROLLUP，日期也是一个维度、位置随界面）'),
    ('不选「日期」', '去掉日期芯片',
     '整个统计周期一行：期初 = 周期首日前一天、期末 = 周期末日（与合计行同一取法）', 'bkt 不进 SELECT'),
    ('小计 / 合计', '每层维度出小计（4.5）',
     'SQL 不算小计 / 合计，只回汇总明细；前端按维度顺序逐层汇总：期间值相加；期初 / 期末是时点值，汇总掉日期的层只取首桶期初、末桶期末（不跨天相加；首 / 末桶取 SQL 回传的 first_bkt / last_bkt，来自日期维度表）；毛利率等比率用汇总后的值重算；超过 5000 行不回传（截断后小计会错），提示减少维度',
     'finsql.js subtotals()：前端汇总参考实现（对数测试同一份）'),
    ('维度无值', '界面显示「—」',
     '保持为空，不归入「其他」（4.5）；名称按维表当前版本翻译（查 StarRocks 维表服务副本，每张维表取自己在登记表里最近 READY 的分区 :dt_<维表>，不读 Hive 外表）；下钻用 <=> 匹配空值', "COALESCE(名称, '—')"),
    ('单日查询', '开始日 = 结束日', '日期降为筛选条件、不占维度层（4.5 日期特例）：期初 = 前一天日终，期末 = 当天日终', 'bkt 不进 SELECT'),
    ('行数预警', '选维度时预估行数，> 1000 行提示减少维度（4.5）', '同一套取数，只数去重后的维度组合', 'SELECT COUNT(*) FROM (SELECT DISTINCT 维度…)'),
    ('点列头排序', '金额 / 维度列可排序', '汇总明细全量回传（≤ 5000 行），排序、分页都在前端做：同一层级内排序，小计行跟在组后（原型 20 条 / 页）', 'ORDER BY g_维度1, 维度1, g_维度2, 维度2 …'),
    ('明细一行', '明细页 / 下钻抽屉', 'DWD 是「票 × 资金动作」粒度，查询时按业务流水 × 子单汇成一行（票数、金额相加），与原型一行一笔一致', 'GROUP BY source_no, measure_code, order_no, 维度…'),
    ('汇总 / 明细', '页签切换', '都查同一张资金明细服务表（StarRocks）：汇总明细 = 明细现场 GROUP BY 所选维度（小计 / 合计前端算），明细 = 同表按条件取行，天然「明细加总 = 汇总」（7.3）；不为报表另建汇总表', '见下方两段 SQL'),
    ('期初 / 期末', '时点值列', '日终快照（:snap_dt：登记表里早于周期首日的最近 READY 快照日）+ 快照次日起到各桶末日的明细变动累加；时间桶清单与日期归属取日期维度表 dim_opr_date_f：期末 = 快照 + 累计变动，期初 = 期末 − 本桶变动；快照只是通用的「某天日终在途 / 余额」表，不随报表维度定制',
     'SUM(chg) OVER (PARTITION BY 维度 ORDER BY bkt)'),
    ('点金额下钻', '点任一金额格子打开明细',
     '带上该行全部维度值（小计行只带上层）+ 该列对应的报表列 measure_code + 该时间桶起止日（:b1 / :b2，按月由日期维度表取）；点期初 / 期末格子 → 在途清单（某天日终还挂着的票，起点快照日 :ds_dt 取登记表）',
     'measure_code IN (:measures) AND 维度 <=> 值'),
    ('今天实时 · 历史 T+1', '右上角标注；底部「数据截至 HH:MM，当日仍在变动」（6.2）',
     '离线定版至 = 前置查询 :final_dt（服务表在登记表里最近 READY 日期），之后为实时；实时截至时间 = 服务表今日分区 MAX(etl_time)。离线未同步 / 重跑中的日期不在登记里，页面显示「定版至 X，之后为实时」',
     "SELECT MAX(biz_date) FROM dim.dim_opr_data_ready_f WHERE table_name = 服务表 AND ready_status = 'READY'"),
    ('关账', '已关账期间标「已关账」；明细里的更正行标「以前期间调整 原日期」',
     '按自然月关账（每月 3 日关上月，待确认）：关账后该月分区只读（补数守卫、同步守卫），控制数每天核对；之后发现的错误由「重述」算出差额，作为调整行过账到当期——'
     '已出的历史报表不变，差额进入当期本期收 / 退 / 转与期末余额（期初不变）',
     "前置查询 :closed_to = MAX(period_end_date) WHERE close_status = 'CLOSED'；明细 adjust_batch_no <> 'NONE' 的行 = 以前期间调整"),
    ('导出', '右上角「导出」', '与当前查询同一条 SQL、不分页；异步生成文件，单次上限按产品约定', '去掉 LIMIT'),
]

PROD = [
    ('离线 T+1', '每天凌晨日调度（Spark）：ODS 增量 → DWD 资金事实（按归属规则拆成 收 / 退 / 付 / 退回 / 结算）+ 资金流水（带报表归属）→ DWS 日终在途快照 / 账户余额快照；'
                 '每层跑完质检，勾稽不平阻断下游。两张明细 DWD 跑完后先与服务表该日分区对账，再同步覆盖该日分区（离线与服务表结构完全一致）；快照同步到 StarRocks（保留近 62 天 + 月末）。不再产出报表专用的 DWS 日汇总 / ADS'),
    ('实时 T+0（只算今日）', 'Flink 作业（按需求 6.1–6.4 今天取实时）：资金流水服务表逐条写入今日新流水；订单资金服务表由今天的支付 / 退款 / 核销 binlog 触发，'
                 '回查业务库只读从库重算这一单、按主键写今日分区（与离线同一套口径、同一表结构）。报表服务直接查这两张明细服务表，汇总、期初期末都在查询时现场算，实时侧不维护任何汇总表或中间明细。'
                 '零点后 10 分钟内含昨日收尾；昨日及以前的分区只由离线 T+1 覆盖，实时永不改写'),
]


# 界面上的派生列：查询时现场计算，不落表
DERIVED = {'订单毛利': ('确认收入 − 确认成本', ['确认收入', '确认成本']), '毛利率': ('订单毛利 ÷ 确认收入', ['确认收入', '确认成本']),
           '费用收支净额': ('费用收入 − 费用支出', ['费用收入', '费用支出']), '净利': ('订单毛利 + 费用收支净额（收 − 支）', ['确认收入', '确认成本', '费用收入', '费用支出']),
           '净利率': ('净利 ÷ 确认收入', ['确认收入', '确认成本', '费用收入', '费用支出']), '未结转差额': ('期末预收 − 期末预付', ['期末预收', '期末预付'])}
# 汇总分析的原子列：从订单多维汇总按 report_code 取（维度才能按 4.3 拆）
ORDM = {'确认收入': ('REVENUE', 'balance_effect_amt', '收侧'), '确认成本': ('COST', 'balance_effect_amt', '付侧'),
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
    """原型里每个可点的字段（汇总列 / 维度）→ 逐跳取数路径 服务明细 / 快照 → DWD → ODS / 业务库（按字段级血缘）"""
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
    FD, SN, FL, AS = FACT[0], SNAP[0], FLOW[0], ASNAP[0]
    fl = {}
    # 资金类报表的列 → 资金流水明细的列 + 取数条件
    FLOWM = {'期初余额': (AS, 'closing_balance_amt', '期初 = 账户余额快照（:snap_dt 日终）+ 之后到桶首日前的 change_amt 累计（时点值）'),
             '资金流入': (FL, 'change_amt', '列定义 BALANCE.balance_in_amt：本方账本全部流水（*）只取流入 = SUM(change_amt > 0)'), '资金流出': (FL, 'change_amt', '列定义 BALANCE.balance_out_amt：全部流水只取流出 = −SUM(change_amt < 0)'),
             '期末余额': (FL, 'change_amt', '期末 = 快照 + 截至桶末日的 change_amt 累计（时点值）'),
             '其中充值': (FL, 'change_amt', "列定义（其中项）：measure_code = 'RECHARGE' 且 change_amt > 0"), '其中提现': (FL, 'change_amt', "列定义（其中项）：measure_code = 'WITHDRAW' 且 change_amt < 0，取正"),
             '费用收入': (FL, 'change_amt', "列定义：report_code = 'EXPENSE'，measure_code = 'INCOME' 且 change_amt > 0"), '费用支出': (FL, 'change_amt', "列定义：report_code = 'EXPENSE'，measure_code = 'EXPENSE' 且 change_amt < 0，取正"),
             '交易时间': (FL, 'flow_time', ''), '流水号': (FL, 'flow_no', ''), '账本': (FL, 'account_no', ''), '流水类型': (FL, 'flow_type', ''),
             '费用项': (FL, 'flow_type' if rep['k'] == 'expense' else 'fee_item_code', ''), '变动金额': (FL, 'change_amt', "report_code = 'UNCLASSIFIED'")}

    def atom(x):          # 派生列的组成项 → 起点（表, 列, 侧）+ 该项的取数说明
        if x in ORDM and rep['k'] in ('diff', 'profit'):
            code, col, sd = ORDM[x]
            return ((SN, 'unsettled_amt', sd) if col == 'close_amt' else (FD, 'balance_effect_amt', sd)), f"report_code = '{code}'"
        if x in FLOWM:
            t, c, w = FLOWM[x]
            return (t, c), w
        return None, ''
    cols = {}
    for x in (report_col_rows(rep['code']) if 'code' in rep else []):   # 列名 → (列编码, 类型, 归属列编码…)：取自报表列定义表
        c = cols.setdefault(x['column_name'], [x['column_code'], x['column_type'], []])
        if x['measure_code']:
            c[2].append(x['measure_code'])
    for lab in rep['ui']:
        if lab in cols:                                          # 订单报表：明细按 report_code + 列定义里的 measure_code 取 balance_effect_amt；时点值 = 快照 + 累计变动
            n, kind, mcs = cols[lab]
            w = f"report_code = '{rep['code']}'"
            inl = ', '.join(f"'{m}'" for m in mcs)
            if kind in ('OPEN', 'CLOSE'):
                note = w + '；' + ('期初 = 在途快照（:snap_dt 日终）+ 之后到桶首日前的 balance_effect_amt 累计' if kind == 'OPEN' else '期末 = 在途快照 + 截至桶末日的 balance_effect_amt 累计') + '（时点值，不跨天相加）'
                hops = trace([(SN, 'unsettled_amt')], notes={SN: note})
            else:
                hops = trace([(FD, 'balance_effect_amt')], notes={FD: w + f"，measure_code IN ({inl})（列定义表），SUM(balance_effect_amt)；正负号 = 归属规则 sign_qty"})
            fl[lab] = dict(k='m', hops=hops, drill=(f"点金额下钻 → 明细 {rep['det'][0]}，measure_code IN ({inl})" if kind == 'PERIOD' else
                                                     '点期初 / 期末 → 在途清单（某天日终还挂着的票）'))
        elif lab in ORDM and rep['k'] in ('diff', 'profit'):
            a, w = atom(lab)
            fl[lab] = dict(k='m', hops=trace([a], notes={a[0]: w + ('；期末 = 快照 + 截至桶末日的 balance_effect_amt 累计（时点值）' if a[0] == SN else "，measure_code 取列定义表里该报表的期间列编码，SUM(balance_effect_amt)")}, side=a[2]), drill='')
        elif lab in DERIVED:
            calc, parts = DERIVED[lab]
            at = [atom(x) for x in parts]
            st = list(dict.fromkeys(a for a, _ in at if a))
            by, cd = {}, {}
            for a, w in at:
                if a:
                    by.setdefault(a[0], []).append(a[1])
                    if "report_code = '" in w:
                        cd.setdefault(a[0], []).append(w.split("'")[1])
            fl[lab] = dict(k='c', calc=calc, hops=[[dict(l=base(t), t=t, f=list(dict.fromkeys(fs)), more=0, codes=cd.get(t, []), p='报表服务查询时现场计算：' + calc + '（不落表）') for t, fs in by.items()]]
                           + trace(st)[1:], drill='')
        elif lab in FLOWM:
            t, c, w = FLOWM[lab]
            fl[lab] = dict(k='m', hops=trace([(t, c)], notes={t: w} if w else None), drill='')
        else:
            fl[lab] = dict(k='m', hops=[], drill='')
    for c in rep.get('dims', []):                                # 维度：明细维度列 → 上游；带维表翻译
        d = DUI.get(c)
        lab = d[1] if d else DIMLAB[c]
        src = (FL, 'flow_type' if c == 'fee_item_type' else c) if c in DIMLAB else (FD, c)
        hops = trace([src])
        if d and d[3]:
            hops.append([dict(l='DIM', t=d[3][0].split('.')[-1], f=[d[3][2]], more=0, p=f'名称翻译：按 {d[3][1]} 关联维表当前版本取 {d[3][2]}，无值显示「—」')])
        fl[lab] = dict(k='d', hops=hops, drill='')
    t0 = FL if rep['k'] in ('balance', 'expense', 'unclassified') else FD
    fl['日期'] = dict(k='d', hops=[[dict(l='DWD', t=t0, f=['travel_date'], more=0, p='时间桶 bkt = GREATEST(DATE_TRUNC(:grain, 日期), :d1)；查明细服务表（今日实时 + 历史 T+1 覆盖）')]], drill='')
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
        elif lab in cols and cols[lab][1] in ('OPEN', 'CLOSE'):
            what = '已卖出、还没核销也没退款的金额' if side_cn == '预收' else '已采购付款、还没核销也没退回的金额'
            desc = ('统计周期开始前一天结束时' if cols[lab][1] == 'OPEN' else '统计周期最后一天结束时') + '，' + what + '（时点值，不能跨天相加）'
        elif lab in cols:
            desc = PLAIN_COL.get(cols[lab][0]) or plain(body[0][0]['t'], body[0][0]['f'][0])
            if all(SIGN.get((rep['code'], m), 1) < 0 for m in cols[lab][2]):
                desc += '；报表上显示为负数（归属规则方向为减少）'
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
              '在途清单：见「查询 SQL → 期初 / 期末下钻」' if lab in cols and cols[lab][1] in ('OPEN', 'CLOSE') else '')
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


ZERO = {'payer_tenant_id': '散客', 'payee_tenant_id': '自营'}


def meta(rep):
    """给动态拼装器（templates/finsql.js）的报表元数据：维度白名单、列、表"""
    k = rep['k']
    typ = 'order' if 'code' in rep else {'balance': 'balance', 'expense': 'expense', 'diff': 'diff', 'profit': 'profit'}.get(k, 'unclassified')
    di = {}
    for d in dict.fromkeys(list(rep['dims']) + list(rep.get('det_dims', []))):
        if d in DUI:
            di[d] = dict(n=DUI[d][1], nm=list(DUI[d][3]) if DUI[d][3] else None, zero=ZERO.get(d))
        else:
            di[d] = dict(n=DIMLAB[d], nm=None, zero=None)
    m = dict(k=k, name=rep['name'], type=typ, code=rep.get('code', rep.get('cols', '')), dims=list(rep['dims']), detDims=list(rep.get('det_dims') or rep['dims']), dimInfo=di,
             det=list(rep.get('det') or []))
    # 列定义行（= 报表服务查 dim.dim_fin_report_column_f 的结果）：finsql.js colsFrom() 转成列，页面与线上同一套转换
    if typ == 'order':
        m['colRows'] = report_col_rows(rep['code'])
    elif typ in ('balance', 'expense'):   # 资金报表：列定义表里 BALANCE / EXPENSE 的列（按方向取资金流水 change_amt）
        m['colRows'] = report_col_rows(rep['cols'])
    elif typ == 'profit':          # 毛利：确认收入 / 确认成本 = 两张报表各自期间列的合计
        m['colRows'] = report_col_rows('REVENUE') + report_col_rows('COST')
    return m


# 分析 / BI 的对外入口：每张报表一个只读视图（ads.ads_view_*，不落数据），只授视图权限；费用收支、待归类是余额视图里按 report_code 区分的行
VIEWS = {'receipt': ('ads_view_fin_adv_receipt_detail_r_di', ''), 'payment': ('ads_view_fin_adv_payment_detail_r_di', ''), 'revenue': ('ads_view_fin_revenue_detail_r_di', ''),
         'cost': ('ads_view_fin_cost_detail_r_di', ''), 'balance': ('ads_view_fin_balance_detail_r_di', ''), 'expense': ('ads_view_fin_balance_detail_r_di', "report_code = 'EXPENSE' 的行"),
         'unclassified': ('ads_view_fin_balance_detail_r_di', "report_code = 'UNCLASSIFIED' 的行")}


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
            roots_off = [x[0] for x in rep['src']]
            roots_rt = [x[1] for x in rep['src'] if x[1]]
            off, rt = closure(roots_off), closure([r for r in roots_rt if r])
            allt |= off | rt
            items.append(dict(k=k, name=rep['name'], phase=rep['phase'], code=rep.get('code', ''), side=rep.get('side', ''),
                              dims=[DUI[d][1] if d in DUI else DIMLAB[d] for d in rep['dims']], ui=rep['ui'],
                              ads=[y for x in rep['src'] for y in x if y], det=[x for x in (rep.get('det') or ()) if x],
                              off=sorted(off), rt=sorted(rt - off), fl=field_paths(data2, rep), meta=meta(rep), view=VIEWS.get(k, ('', ''))))
        out.append(dict(g=grp, items=items))
    return dict(doc=DOC, params=PARAMS, interact=INTERACT, prod=PROD, reports=out,
                dims=[dict(c=d[0], n=d[1] + ('（仅明细）' if d[0] in NO_SUM else ''), side=d[2]) for d in DIM_UI], tables=sorted(allt))
