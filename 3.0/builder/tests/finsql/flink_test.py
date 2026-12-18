"""订单资金明细 · 今日实时 Flink 作业（sql/flink/dwd_fin_merchant_order_fund_r_di.sql）与离线日常 SQL 的对数测试。

做法：同一批业务事实（下单、支付、退款、核销），同时造出两份输入——
  · 离线：按变更日分区的 DWD 增量（dwd_fin_payment_di 等），在 DuckDB 上逐日（前天、昨天、今天）真跑离线日常 SQL
  · 实时：今天的 binlog 流（ods.*_r_di，含早于今天的变更作为干扰）、业务库最终状态（查找表）、维表「最新就绪版本」、
          已记账视图（= 离线前天 / 昨天的产出，StarRocks 视图对服务表的同一个聚合）
然后在 Flink 1.20 MiniCluster 上流模式真跑作业（values 测试连接器模拟各表，见 flink/），
把作业写出的服务表与离线今天分区逐列比对（加载时间除外）。今天 = 本机当前日期（Asia/Shanghai），作业里处理日取的是处理时间。

场景（今天 = D0，昨天 = D1，前天 = D2）：
  A  直售：今天先创建后支付（binlog 两条），记收
  A2 前天支付的票今天核销；同一张票两级冻结同时释放 → 只记一次，来源单号取较小的冻结单号
  B  昨天聚合单级支付按单价分摊 33.33 / 33.33 / 33.34，今天退一张票；退款明细当天更新两次（回填流水号）只记一次，
     原支付今天变为部分退款（支付时间在昨天 → 不再记收）
  B2 昨天已记账的退款今天回填流水号再次出现 → 不重复冲减（查已记账视图）
  C  分销两侧：分销商 N 收游客（线下，支付即结算）并向上级 S 采购（余额，S 核销即结算）；今天核销，两级冻结
  D  组合支付（微信 60 + 余额 40，同一时刻，聚合单级）+ 今天核销：两笔各自结转，票数只记首笔
  E  组合支付（线下 30 + 70，票级）+ 支付即结算
  H  聚合单折扣：100 元摊到 40 / 40 / 40 三张票，累计取整，合计无损
  I  跨天组合支付：昨天微信 30、今天余额 70 → 今天只记余额那笔，非首笔，卖出单价 = 两笔合计 100
  J  昨天支付的记录今天被更新（仍为已支付）→ 不记
  K  昨天已核销记账的票，今天另一级冻结才释放 → 不重复结转
用法：python3 flink_test.py [作业 SQL 路径]（默认读生成的 sql/flink/dwd_fin_merchant_order_fund_r_di.sql；成功打印 flink ok）
首次运行会用 Maven 构建 flink/ 下的测试工程（需要 JDK 11+ 与 Maven，依赖从 Maven 中央仓库下载）
"""
import datetime as dt
import json, os, re, subprocess, sys, tempfile
from decimal import Decimal
from zoneinfo import ZoneInfo

import duckdb

H = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(H, '../..'))
from supplement.fin_report import RULES, T   # noqa: E402

JOB = sys.argv[1] if len(sys.argv) > 1 else os.path.join(H, '../../../sql/flink/dwd_fin_merchant_order_fund_r_di.sql')
FL = os.path.join(H, 'flink')
MVN = os.environ.get('MVN', 'mvn')

# ---------------------------------------------------------------- 日期：今天取本机当前日期（作业按处理时间取处理日）
now = dt.datetime.now(ZoneInfo('Asia/Shanghai'))
if now.strftime('%H%M') < '0010' or now.strftime('%H%M') >= '2355':
    print('flink skip：零点前后 10 分钟内处理日会跨天（作业含昨日收尾窗口），请稍后再跑')
    sys.exit(0)
day = lambda n: (now - dt.timedelta(days=n)).strftime('%Y%m%d')
D0, D1, D2 = day(0), day(1), day(2)
ts = lambda d, hm: f'{d[:4]}-{d[4:6]}-{d[6:]} {hm}:00'   # 'yyyy-MM-dd HH:mm:ss'

# ---------------------------------------------------------------- 业务事实（一份），两侧输入都从这里派生
S, M, N = 1001, 2001, 2002                       # 上级供应商、本方商户（直售）、分销商
ACCT = {'AS': S, 'AM': M, 'AN': N}               # 账户 → 主体
SETTLE = [(M, 'WECHAT', 'VERIFY'), (M, 'ALIPAY', 'VERIFY'), (M, 'BALANCE', 'VERIFY'), (M, 'OFFLINE', 'PAY'),
          (N, 'OFFLINE', 'PAY'), (N, 'WECHAT', 'VERIFY'), (S, 'BALANCE', 'VERIFY')]
CHANNEL = {'C1': 'MP'}                           # 渠道 ID → 渠道类型
SKU_SPU = {}
# 子单：(子单号, 聚合单, sku, 单价元, 票号列表)
ORDERS = [('O1', 'G1', 111, 100, ['T1']), ('O2', 'G2', 121, 50, ['T2']),
          ('O31', 'G3', 131, 33.33, ['T31']), ('O32', 'G3', 131, 33.33, ['T32']), ('O33', 'G3', 132, 33.34, ['T33']),
          ('O4', 'G4', 141, 100, ['T4']), ('O5', 'G5', 151, 100, ['T5']), ('O6', 'G6', 161, 100, ['T6']),
          ('O8', 'G8', 181, 40, ['T81', 'T82', 'T83']), ('O9', 'G9', 191, 100, ['T9']), ('O10', 'G10', 201, 20, ['T10']),
          ('O11', 'G11', 211, 30, ['T11'])]
for o in ORDERS:
    SKU_SPU[o[2]] = o[2] // 10
GROUPS = {o[1] for o in ORDERS}
# 支付记录的每次变更：(支付单号, 聚合单, 票号, 方向, 方式, 金额元, 支付时间, 状态, 收款账户, 付款账户, 变更时间)
PAY = [
    ('PA1', 'G1', 'T1', 'INBOUND', 'WECHAT', 100, None, 'CREATED', 'AM', None, ts(D0, '08:00')),
    ('PA1', 'G1', 'T1', 'INBOUND', 'WECHAT', 100, ts(D0, '08:01'), 'PAID', 'AM', None, ts(D0, '08:01')),
    ('PA2', 'G2', 'T2', 'INBOUND', 'WECHAT', 50, ts(D2, '10:00'), 'PAID', 'AM', None, ts(D2, '10:00')),
    ('PB1', 'G3', '', 'INBOUND', 'ALIPAY', 100, ts(D1, '10:00'), 'PAID', 'AM', None, ts(D1, '10:00')),
    ('PB1', 'G3', '', 'INBOUND', 'ALIPAY', 100, ts(D1, '10:00'), 'PARTIAL_REFUNDED', 'AM', None, ts(D0, '10:00')),
    ('PC1', 'G4', 'T4', 'OUTBOUND', 'BALANCE', 80, ts(D0, '09:00'), 'PAID', 'AS', 'AN', ts(D0, '09:00')),
    ('PC2', 'G4', 'T4', 'INBOUND', 'OFFLINE', 100, ts(D0, '09:00'), 'PAID', 'AN', None, ts(D0, '09:00')),
    ('PD1', 'G5', '', 'INBOUND', 'WECHAT', 60, ts(D0, '10:00'), 'PAID', 'AM', None, ts(D0, '10:00')),
    ('PD2', 'G5', '', 'INBOUND', 'BALANCE', 40, ts(D0, '10:00'), 'PAID', 'AM', None, ts(D0, '10:00')),
    ('PE1', 'G6', 'T6', 'INBOUND', 'OFFLINE', 30, ts(D0, '11:00'), 'PAID', 'AM', None, ts(D0, '11:00')),
    ('PE2', 'G6', 'T6', 'INBOUND', 'OFFLINE', 70, ts(D0, '11:00'), 'PAID', 'AM', None, ts(D0, '11:00')),
    ('PH1', 'G8', '', 'INBOUND', 'ALIPAY', 100, ts(D0, '12:00'), 'PAID', 'AM', None, ts(D0, '12:00')),
    ('PI1', 'G9', 'T9', 'INBOUND', 'WECHAT', 30, ts(D1, '20:00'), 'PAID', 'AM', None, ts(D1, '20:00')),
    ('PI2', 'G9', 'T9', 'INBOUND', 'BALANCE', 70, ts(D0, '09:30'), 'PAID', 'AM', None, ts(D0, '09:30')),
    ('PJ1', 'G10', 'T10', 'INBOUND', 'WECHAT', 20, ts(D1, '23:00'), 'PAID', 'AM', None, ts(D1, '23:00')),
    ('PJ1', 'G10', 'T10', 'INBOUND', 'WECHAT', 20, ts(D1, '23:00'), 'PAID', 'AM', None, ts(D0, '08:00')),
    ('PK1', 'G11', 'T11', 'INBOUND', 'WECHAT', 30, ts(D2, '09:00'), 'PAID', 'AM', None, ts(D2, '09:00')),
]
# 退款单：(退款单号, 聚合单, 类型, [(子单, 金额元, [票号])])
REFUND_ORDER = [('RB1', 'G3', 'ORDER_REFUND', [('O32', 33.33, ['T32'])]),
                ('RB2', 'G3', 'ORDER_REFUND', [('O31', 33.33, ['T31'])])]
# 退款明细的每次变更：(明细号, 退款单号, 支付单号, 金额元, 状态, 变更时间)；离线 finish_time = 首次变为 SUCCESS 的时间
REFUND = [('RBD1', 'RB1', 'PB1', 33.33, 'PROCESSING', ts(D0, '09:50')),
          ('RBD1', 'RB1', 'PB1', 33.33, 'SUCCESS', ts(D0, '10:00')),
          ('RBD1', 'RB1', 'PB1', 33.33, 'SUCCESS', ts(D0, '10:05')),    # 回填退款流水号
          ('RBD2', 'RB2', 'PB1', 33.33, 'SUCCESS', ts(D1, '15:00')),
          ('RBD2', 'RB2', 'PB1', 33.33, 'SUCCESS', ts(D0, '11:00'))]    # 昨天已记账，今天回填流水号再出现
# 冻结记录的解冻：(冻结单号, 票号, 状态, 事件, 变更时间)
FROZEN = [('F2', 'T2', 'RELEASED', 'VERIFY', ts(D0, '09:00')), ('F2B', 'T2', 'RELEASED', 'VERIFY', ts(D0, '09:00')),
          ('F4A', 'T4', 'RELEASED', 'VERIFY', ts(D0, '15:00')), ('F4B', 'T4', 'RELEASED', 'VERIFY', ts(D0, '15:00')),
          ('F5', 'T5', 'RELEASED', 'VERIFY', ts(D0, '16:00')),
          ('FK1', 'T11', 'RELEASED', 'VERIFY', ts(D1, '10:00')), ('FK2', 'T11', 'RELEASED', 'VERIFY', ts(D0, '07:00'))]
OG_DAY = {o[1]: (D2 if o[1] in ('G2', 'G11') else D1 if o[1] in ('G3', 'G9', 'G10') else D0) for o in ORDERS}   # 聚合单创建日
TICKETS = [(tk, o[0], o[1], SKU_SPU[o[2]], o[2], o[3], OG_DAY[o[1]]) for o in ORDERS for tk in o[4]]

# ---------------------------------------------------------------- 离线：变更日分区的 DWD 增量（一天一版 = 当天最后一次变更），逐日跑日常 SQL
SQL = open(os.path.join(H, '../../../sql/dwd/dwd_fin_merchant_order_fund_di.sql'), encoding='utf-8').read()
DAILY = SQL[:SQL.index('-- ② 重述')]
DAILY = re.sub(r'INSERT OVERWRITE TABLE [^\n]*\n', '', DAILY)
for a, b in (("'yyyyMMdd'", "'%Y%m%d'"), ("'yyyy-MM-dd HH:mm:ss'", "'%Y-%m-%d %H:%M:%S'"), ('AS STRING)', 'AS VARCHAR)'),
             ('CURRENT_TIMESTAMP()', 'CURRENT_TIMESTAMP')):
    DAILY = DAILY.replace(a, b)
DAILY = DAILY.rstrip().rstrip(';')
FACT = next(x for x in T if x['name'] == 'dwd.dwd_fin_merchant_order_fund_di')['fields']
RULE_COLS = [f[0] for f in next(x for x in T if x['name'] == 'dim.dim_fin_report_rule_f')['fields']]

con = duckdb.connect()
for m in ("CREATE MACRO DATE_FORMAT(d, f) AS strftime(CAST(d AS TIMESTAMP), f)",
          "CREATE MACRO TO_DATE(s, f) AS CAST(strptime(s, f) AS DATE)",
          "CREATE MACRO DATE_SUB(d, i) AS CAST(d AS DATE) - CAST(i AS INTEGER)"):
    con.execute(m)
for s in ('dwd', 'dim'):
    con.execute(f'CREATE SCHEMA {s}')
TABLES = {
    'dwd.dwd_ord_ticket_di': 'ticket_no, order_no, order_group_no, spu_id, sku_id, unit_price_amt, travel_date',
    'dwd.dwd_fin_payment_di': 'payment_no, order_group_no, ticket_no, pay_direction_type, pay_method_type, pay_amt, pay_time, pay_status, payee_tenant_id, payer_tenant_id, travel_date',
    'dwd.dwd_ord_order_group_di': 'order_group_no, channel_type, operator_type, operator_id, travel_date',
    'dim.dim_fin_settle_timing_df': 'tenant_id, pay_method_type, settle_timing_type, travel_date',
    'dwd.dwd_fin_refund_payment_di': 'refund_detail_no, refund_no, payment_no, order_group_no, refund_amt, finish_time, refund_detail_status, travel_date',
    'dwd.dwd_ord_refund_ticket_di': 'refund_no, order_group_no, ticket_no, refund_type, refund_amt, travel_date',
    'dwd.dwd_fin_frozen_di': 'frozen_no, ticket_no, release_time, frozen_status, release_event_type, travel_date',
}
NUM = {'payee_tenant_id', 'payer_tenant_id', 'tenant_id', 'spu_id', 'sku_id', 'operator_id'}
for t, cols in TABLES.items():
    con.execute(f"CREATE TABLE {t} ({', '.join(c + (' DECIMAL(18,6)' if c.endswith('_amt') else ' BIGINT' if c in NUM else ' VARCHAR') for c in cols.split(', '))})")
duck_t = lambda ty: {'STRING': 'VARCHAR'}.get(ty, ty)
con.execute('CREATE TABLE dwd.dwd_fin_merchant_order_fund_di (' + ', '.join(f'{f[0]} {duck_t(f[1])}' for f in FACT) + ')')
con.execute(f"CREATE TABLE dim.dim_fin_report_rule_f ({', '.join(c + (' INTEGER' if c == 'sign_qty' else ' VARCHAR') for c in RULE_COLS)})")
for r in RULES:
    con.execute(f"INSERT INTO dim.dim_fin_report_rule_f VALUES ({', '.join('?' * len(RULE_COLS))})", list(r) + ['now'])


def ins(t, rows):
    cols = TABLES[t].split(', ')
    for r in rows:
        con.execute(f"INSERT INTO {t} ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})", list(r))


def last_of_day(rows, key, tcol):
    """变更日增量：同一单据同一天只留当天最后一次变更（离线增量表一天一版）"""
    out = {}
    for r in rows:
        out[(r[key], r[tcol][:10].replace('-', ''))] = r
    return out


ins('dwd.dwd_ord_ticket_di', TICKETS)
ins('dwd.dwd_fin_payment_di', [(p[0], p[1], p[2], p[3], p[4], p[5], p[6], p[7], ACCT[p[8]], ACCT.get(p[9]), d)
                               for (_, d), p in last_of_day(PAY, 0, 10).items()])
ins('dwd.dwd_ord_order_group_di', [(g, CHANNEL['C1'], 'TENANT_STAFF', 9, OG_DAY[g]) for g in sorted(GROUPS)])
ins('dim.dim_fin_settle_timing_df', [(t, m, s, d) for d in (D2, D1, D0) for t, m, s in SETTLE])
first_ok = {}
for r in REFUND:
    if r[4] == 'SUCCESS':
        first_ok.setdefault(r[0], r[5])
ins('dwd.dwd_fin_refund_payment_di', [(r[0], r[1], r[2], 'G3', r[3], first_ok.get(r[0]), r[4], d) for (_, d), r in last_of_day(REFUND, 0, 5).items()])
ins('dwd.dwd_ord_refund_ticket_di', [(ro[0], ro[1], tk, ro[2], amt, D0 if ro[0] == 'RB1' else D1) for ro in REFUND_ORDER for o, amt, tks in ro[3] for tk in tks])
ins('dwd.dwd_fin_frozen_di', [(f[0], f[1], f[4], f[2], f[3], f[4][:10].replace('-', '')) for f in FROZEN])

for d in (D2, D1, D0):
    out = con.execute(DAILY.replace('${bizdate}', d)).fetchdf()
    out['travel_date'], out['adjust_batch_no'] = d, 'NONE'
    con.register('o', out)
    con.execute('INSERT INTO dwd.dwd_fin_merchant_order_fund_di BY NAME SELECT * FROM o')
    con.unregister('o')

COLS = [f[0] for f in FACT if f[0] != 'etl_time']


def norm(v):
    if v is None:
        return None
    if isinstance(v, (Decimal, float)):
        return f'{Decimal(str(v)):.6f}'
    return str(v)


expect = sorted(tuple(norm(v) for v in r) for r in con.execute(
    f"SELECT {', '.join(COLS)} FROM dwd.dwd_fin_merchant_order_fund_di WHERE travel_date = ?", [D0]).fetchall())
booked = con.execute("""
    SELECT 'REFUND', source_no, MIN(orig_travel_date) FROM dwd.dwd_fin_merchant_order_fund_di
    WHERE source_type = 'REFUND' AND travel_date < ? GROUP BY source_no HAVING SUM(adjust_row_qty) > 0
    UNION ALL
    SELECT 'VERIFY', ticket_no, MIN(orig_travel_date) FROM dwd.dwd_fin_merchant_order_fund_di
    WHERE source_type = 'VERIFY' AND travel_date < ? GROUP BY ticket_no HAVING SUM(adjust_row_qty) > 0""", [D0, D0]).fetchall()

# ---------------------------------------------------------------- 实时：今天的 binlog + 业务库最终状态 + 维表最新就绪版本 + 已记账视图
cents = lambda y: int(round(Decimal(str(y)) * 100))
final = lambda rows, key: list({r[key]: r for r in rows}.values())   # 业务库 = 每单据最后一次变更
TS = 'TIMESTAMP(3)'
fx = {'tables': {
    'ods.ods_fin_payment_record_r_di': {'proc': True, 'cols': [
        ['binlog_op_type', 'STRING'], ['binlog_time', TS], ['payment_no', 'STRING'], ['order_group_no', 'STRING'], ['ticket_no', 'STRING'],
        ['pay_direction', 'STRING'], ['pay_method', 'STRING'], ['amount', 'BIGINT'], ['pay_time', TS], ['pay_status', 'STRING'],
        ['payer_account_no', 'STRING'], ['payee_account_no', 'STRING']],
        # binlog 里也放一条早于今天的变更：源表从检查点恢复会重放，作业必须靠时间条件过滤
        'rows': [['U', p[10], p[0], p[1], p[2], p[3], p[4], cents(p[5]), p[6], p[7], p[9], p[8]] for p in PAY if p[10][:10].replace('-', '') >= D1]},
    'ods.ods_ord_refund_detail_r_di': {'proc': True, 'cols': [
        ['binlog_op_type', 'STRING'], ['binlog_time', TS], ['refund_detail_no', 'STRING'], ['refund_no', 'STRING'], ['payment_no', 'STRING'],
        ['refund_amount', 'BIGINT'], ['refund_detail_status', 'STRING']],
        'rows': [['U', r[5], r[0], r[1], r[2], cents(r[3]), r[4]] for r in REFUND]},
    'ods.ods_fin_frozen_record_r_di': {'proc': True, 'cols': [
        ['binlog_op_type', 'STRING'], ['binlog_time', TS], ['frozen_no', 'STRING'], ['ticket_no', 'STRING'], ['frozen_status', 'STRING'],
        ['frozen_event', 'STRING']],
        'rows': [['U', f[4], f[0], f[1], f[2], f[3]] for f in FROZEN]},
    'pft_payment.t_payment_record': {'cols': [
        ['payment_no', 'STRING'], ['order_group_no', 'STRING'], ['ticket_no', 'STRING'], ['pay_direction', 'STRING'], ['pay_method', 'STRING'],
        ['amount', 'BIGINT'], ['pay_time', TS], ['pay_status', 'STRING'], ['payer_account_no', 'STRING'], ['payee_account_no', 'STRING']],
        'rows': [[p[0], p[1], p[2], p[3], p[4], cents(p[5]), p[6], p[7], p[9], p[8]] for p in final(PAY, 0)]},
    'pft_order.t_order': {'cols': [['order_no', 'STRING'], ['order_group_no', 'STRING'], ['sku_id', 'BIGINT'], ['unit_price', 'BIGINT']],
                          'rows': [[o[0], o[1], o[2], cents(o[3])] for o in ORDERS]},
    'pft_order.t_ticket': {'cols': [['ticket_no', 'STRING'], ['order_no', 'STRING']],
                           'rows': [[tk, o[0]] for o in ORDERS for tk in o[4]]},
    'pft_order.t_order_group': {'cols': [['order_group_no', 'STRING'], ['channel_id', 'STRING'], ['operator_type', 'STRING'], ['operator_id', 'BIGINT']],
                                'rows': [[g, 'C1', 'TENANT_STAFF', 9] for g in sorted(GROUPS)]},
    'pft_order.t_refund_order': {'cols': [['refund_no', 'STRING'], ['refund_type', 'STRING'], ['refund_items', 'STRING']],
                                 'rows': [[ro[0], ro[2], json.dumps([{'orderNo': o, 'amount': cents(a), 'ticketNos': tks} for o, a, tks in ro[3]])]
                                          for ro in REFUND_ORDER]},
    'dim.dim_view_fin_account_cur_df': {'cols': [['account_no', 'STRING'], ['subject_id', 'BIGINT']], 'rows': [[a, s] for a, s in ACCT.items()]},
    'dim.dim_fin_settle_timing_df': {'cols': [['travel_date', 'STRING'], ['tenant_id', 'BIGINT'], ['pay_method_type', 'STRING'], ['settle_timing_type', 'STRING']],
                                     'rows': [[d, t, m, s] for d in (D2, D1) for t, m, s in SETTLE]},   # 今天的配置快照要 T+1 才有
    'dim.dim_view_fin_settle_timing_cur_df': {'cols': [['tenant_id', 'BIGINT'], ['pay_method_type', 'STRING'], ['settle_timing_type', 'STRING']],
                                        'rows': [[t, m, s] for t, m, s in SETTLE]},
    'dim.dim_view_prd_sku_cur_df': {'cols': [['sku_id', 'BIGINT'], ['spu_id', 'BIGINT']], 'rows': [[k, v] for k, v in SKU_SPU.items()]},
    'dim.dim_view_trf_channel_cur_df': {'cols': [['channel_id', 'STRING'], ['channel_type', 'STRING']], 'rows': [[k, v] for k, v in CHANNEL.items()]},
    'dim.dim_fin_report_rule_f': {'cols': [['source_type', 'STRING'], ['direction_type', 'STRING'], ['report_code', 'STRING'], ['measure_code', 'STRING'],
                                           ['fee_type_name', 'STRING'], ['sign_qty', 'INT']],
                                  'rows': [[r[1], r[4], r[6], r[7], r[8], r[9]] for r in RULES if r[1] in ('PAYMENT', 'REFUND', 'VERIFY', 'PAY_SETTLE')]},
    'dwd.dwd_view_fin_merchant_order_fund_booked_r_di': {'cols': [['source_type', 'STRING'], ['booked_key', 'STRING'], ['first_travel_date', 'STRING']],
                                                 'rows': [list(b) for b in booked]},
}, 'sink': {'name': 'dwd.dwd_fin_merchant_order_fund_r_di',
            'cols': [[f[0], 'DECIMAL(18, 6)' if f[1].startswith('DECIMAL') else f[1]] for f in FACT],
            'pk': ['merchant_tenant_id', 'fund_event_id', 'travel_date', 'adjust_batch_no']}}

# ---------------------------------------------------------------- 构建并运行 Flink 测试工程
jar = os.path.join(FL, 'target', 'flink-job-test-1.jar')
cp_file = os.path.join(FL, 'cp.txt')
if not (os.path.exists(jar) and os.path.exists(cp_file)):
    subprocess.run([MVN, '-q', '-DskipTests', 'package', 'dependency:build-classpath', '-Dmdep.outputFile=cp.txt'], cwd=FL, check=True)
with tempfile.TemporaryDirectory() as tmp:
    fx_path, out_path = os.path.join(tmp, 'fixtures.json'), os.path.join(tmp, 'out.json')
    json.dump(fx, open(fx_path, 'w'), ensure_ascii=False)
    if os.environ.get('FLINK_FX'):   # 调试：另存一份输入，便于直接用 java 跑并打印中间视图
        json.dump(fx, open(os.environ['FLINK_FX'], 'w'), ensure_ascii=False)
    cp = jar + os.pathsep + open(cp_file).read().strip()
    r = subprocess.run(['java', '-cp', cp, 'finsql.RunJob', JOB, fx_path, out_path], capture_output=True, text=True)
    if r.returncode != 0:
        print(r.stdout[-3000:], r.stderr[-6000:])
        sys.exit(1)
    rows = json.load(open(out_path))
sink_cols = [c[0] for c in fx['sink']['cols']]
got = sorted(tuple(norm(Decimal(v) if v is not None and sink_cols[i] in {f[0] for f in FACT if f[1].startswith('DECIMAL')} else v)
                   for i, v in enumerate(r) if sink_cols[i] != 'etl_time') for r in rows)
got = [g for g in got if g[COLS.index('travel_date')] == D0]

if now.astimezone(ZoneInfo('Asia/Shanghai')).strftime('%Y%m%d') != dt.datetime.now(ZoneInfo('Asia/Shanghai')).strftime('%Y%m%d'):
    print('flink skip：运行期间跨天，请重跑')
    sys.exit(0)
key = lambda x: (x[COLS.index('fund_event_id')],)
ek, gk = {key(x): x for x in expect}, {key(x): x for x in got}
bad = []
for k in sorted(set(ek) | set(gk)):
    a, b = ek.get(k), gk.get(k)
    if a is None:
        bad.append(f'实时多出 {k[0]}')
    elif b is None:
        bad.append(f'实时缺少 {k[0]}')
    elif a != b:
        bad.append(f'{k[0]} 不一致：' + '；'.join(f'{c} 离线 {x} / 实时 {y}' for c, x, y in zip(COLS, a, b) if x != y))
# 场景覆盖：离线今天应有 29 行（A 1、A2 2、B 1、C 9、D 6、E 6、H 3、I 1；B2 / J / K 不出行），少了说明场景没跑到、对数失去意义
if len(expect) != 29:
    bad.append(f'离线今天有 {len(expect)} 行，期望 29 行：场景数据或离线 SQL 变了，先核对场景')
if bad:
    print('\n'.join(bad))
    sys.exit(1)
print('flink ok', len(got), '行（今天分区与离线逐列一致）')
