"""订单资金明细（dwd_fin_merchant_order_fund_di）日常加工 SQL 回归测试。

直接执行生成的 sql/dwd/dwd_fin_merchant_order_fund_di.sql 第 ① 段（日常），在 DuckDB 上逐日跑（Spark 方言用宏 / 文本替换对齐），
用造的源表覆盖各业务场景，逐行核对产出：
  A 直售（票级支付）+ 核销          B 聚合单支付按单价分摊 + 单票退款 + 状态变更 / 退款明细次日重现（不重复记）
  C 分销两侧（上级收、本方收付）+ 本方支付即结算、上级核销即结算
  D 组合支付（微信 60 + 余额 40）+ 核销：转实收按两笔合计、票数只记一次、各行支付方式 / 支付单号取本行那一笔
  E 组合支付 + 支付即结算：每笔各自结转，不重复
  F 跨零点迟到支付（首次出现在次日分区）    G 先创建后支付（状态从 CREATED 变 PAID）
  H 聚合单折扣（单价合计 ≠ 支付金额）：按单价占比分摊，6 位小数，合计无损
  I 找不到票的聚合单支付：不入账，但质检「支付全部入账且按票分摊无损」必须报出来（质检与生成的质检 SQL 同一份）
每天跑完明细接着跑预收预付在途快照（sql/dws/dws_fin_merchant_unsettled_df.sql），核对每日在途、维度取首笔、快照质检全过
用法：python3 fact_test.py  （成功打印 fact ok）
"""
import os, re, sys, duckdb

H = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(H, '../..'))
from supplement.fin_report import RULES, T, DQ   # noqa: E402

SQL = open(os.path.join(H, '../../../sql/dwd/dwd_fin_merchant_order_fund_di.sql'), encoding='utf-8').read()
DAILY = SQL[:SQL.index('-- ② 重述')]
DAILY = re.sub(r'INSERT OVERWRITE TABLE [^\n]*\n', '', DAILY)           # 只取 SELECT 结果，分区列由测试补
for a, b in (("'yyyyMMdd'", "'%Y%m%d'"), ("'yyyy-MM-dd HH:mm:ss'", "'%Y-%m-%d %H:%M:%S'"), ('AS STRING)', 'AS VARCHAR)'),
             ('CURRENT_TIMESTAMP()', 'CURRENT_TIMESTAMP')):
    DAILY = DAILY.replace(a, b)
DAILY = DAILY.rstrip().rstrip(';')


def spark2duck(q):
    for a, b in (("'yyyyMMdd'", "'%Y%m%d'"), ("'yyyy-MM-dd HH:mm:ss'", "'%Y-%m-%d %H:%M:%S'"), ('AS STRING)', 'AS VARCHAR)'), ('CURRENT_TIMESTAMP()', 'CURRENT_TIMESTAMP')):
        q = q.replace(a, b)
    return q


DQ_SQL = {d[2][:6]: spark2duck(d[-1]) for d in DQ if d[0] == 'dwd_fin_merchant_order_fund_di'}
SNAP_DQ = {d[2][:10]: spark2duck(d[-1]) for d in DQ if d[0] == 'dws_fin_merchant_unsettled_df' and '每周一' not in d[2]}
SNAP = open(os.path.join(H, '../../../sql/dws/dws_fin_merchant_unsettled_df.sql'), encoding='utf-8').read()
SNAP = spark2duck(re.sub(r'INSERT OVERWRITE TABLE [^\n]*\n', '', SNAP)).rstrip().rstrip(';')
SNAP_COLS = [f[0] for f in next(x for x in T if x['name'] == 'dws.dws_fin_merchant_unsettled_df')['fields']]

FACT = [f[0] for f in next(x for x in T if x['name'] == 'dwd.dwd_fin_merchant_order_fund_di')['fields']]
RULE_COLS = [f[0] for f in next(x for x in T if x['name'] == 'dim.dim_fin_report_rule_f')['fields']]

con = duckdb.connect()
for m in ("CREATE MACRO DATE_FORMAT(d, f) AS strftime(CAST(d AS TIMESTAMP), f)",
          "CREATE MACRO TO_DATE(s, f) AS CAST(strptime(s, f) AS DATE)",
          "CREATE MACRO DATE_SUB(d, i) AS CAST(d AS DATE) - CAST(i AS INTEGER)"):
    con.execute(m)
for s in ('dwd', 'dim', 'dws'):
    con.execute(f'CREATE SCHEMA {s}')

D1, D2, D3 = '20261101', '20261102', '20261103'
DAYS = [D1, D2, D3]
TABLES = {
    'dwd.dwd_ord_ticket_di': 'ticket_no, order_no, order_group_no, spu_id, sku_id, unit_price_amt, travel_date',
    'dwd.dwd_fin_payment_di': 'payment_no, order_group_no, ticket_no, pay_direction_type, pay_method_type, pay_amt, pay_time, pay_status, payee_tenant_id, payer_tenant_id, travel_date',
    'dwd.dwd_ord_order_group_di': 'order_group_no, channel_type, operator_type, operator_id, travel_date',
    'dim.dim_fin_settle_timing_df': 'tenant_id, pay_method_type, settle_timing_type, travel_date',
    'dwd.dwd_fin_refund_payment_di': 'refund_detail_no, refund_no, payment_no, order_group_no, refund_amt, finish_time, refund_detail_status, travel_date',
    'dwd.dwd_ord_refund_ticket_di': 'refund_no, order_group_no, ticket_no, refund_type, refund_amt, travel_date',
    'dwd.dwd_fin_frozen_di': 'frozen_no, ticket_no, release_time, frozen_status, release_event_type, travel_date',
}
NUM = {'unit_price_amt', 'pay_amt', 'refund_amt', 'payee_tenant_id', 'payer_tenant_id', 'tenant_id', 'spu_id', 'sku_id', 'operator_id'}
for t, cols in TABLES.items():
    con.execute(f"CREATE TABLE {t} ({', '.join(c + (' DECIMAL(18,6)' if c.endswith('_amt') else ' BIGINT' if c in NUM else ' VARCHAR') for c in cols.split(', '))})")
DEC = {'event_amt', 'balance_effect_amt', 'sale_unit_price_amt', 'buy_unit_price_amt'}
INT = {'merchant_tenant_id', 'ticket_net_qty', 'confirm_ticket_qty', 'spu_id', 'sku_id', 'seller_staff_id', 'payer_tenant_id', 'payee_tenant_id', 'adjust_row_qty'}
con.execute('CREATE TABLE dwd.dwd_fin_merchant_order_fund_di (' + ', '.join(
    c + (' DECIMAL(18,6)' if c in DEC else ' BIGINT' if c in INT else ' VARCHAR') for c in FACT) + ')')
con.execute('CREATE TABLE dws.dws_fin_merchant_unsettled_df (' + ', '.join(
    c + (' DECIMAL(18,6)' if c.endswith('_amt') else ' BIGINT' if c.endswith(('_qty', '_id')) else ' VARCHAR') for c in SNAP_COLS) + ')')
con.execute(f"CREATE TABLE dim.dim_fin_report_rule_f ({', '.join(c + (' INTEGER' if c == 'sign_qty' else ' VARCHAR') for c in RULE_COLS)})")
for r in RULES:
    con.execute(f"INSERT INTO dim.dim_fin_report_rule_f VALUES ({', '.join('?' * len(RULE_COLS))})", list(r) + ['now'])


def ins(t, *rows):
    cols = TABLES[t].split(', ')
    for r in rows:
        con.execute(f"INSERT INTO {t} ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})", list(r))


S, M, N = 1001, 2001, 2002   # 上级供应商、本方商户（直售）、分销商
# 票：(票号, 子单, 聚合单, spu, sku, 单价, 分区)
ins('dwd.dwd_ord_ticket_di',
    ('T1', 'O1', 'G1', 11, 111, 100, D1),
    ('T21', 'O2', 'G2', 12, 121, 33.33, D1), ('T22', 'O2', 'G2', 12, 121, 33.33, D1), ('T23', 'O2', 'G2', 12, 121, 33.34, D1),
    ('T3', 'O3', 'G3', 13, 131, 100, D1), ('T4', 'O4', 'G4', 14, 141, 100, D1), ('T5', 'O5', 'G5', 15, 151, 100, D1),
    ('T6', 'O6', 'G6', 16, 161, 50, D1), ('T7', 'O7', 'G7', 17, 171, 20, D2),
    ('T81', 'O8', 'G8', 18, 181, 40, D1), ('T82', 'O8', 'G8', 18, 181, 40, D1), ('T83', 'O8', 'G8', 18, 181, 40, D1),
    ('T22', 'O2', 'G2', 12, 121, 33.33, D2))   # T22 退款后票状态变更：次日分区再出现一次（取最新一版，不摊薄权重）
P = 'PAID'
ins('dwd.dwd_fin_payment_di',
    ('PA1', 'G1', 'T1', 'INBOUND', 'WECHAT', 100, '2026-11-01 10:00:00', P, M, 0, D1),
    ('PB1', 'G2', '', 'INBOUND', 'ALIPAY', 100, '2026-11-01 10:00:00', P, M, 0, D1),
    ('PB1', 'G2', '', 'INBOUND', 'ALIPAY', 100, '2026-11-01 10:00:00', 'PARTIAL_REFUNDED', M, 0, D2),   # 退款后状态变更重现
    ('PC1', 'G3', 'T3', 'OUTBOUND', 'BALANCE', 80, '2026-11-01 09:00:00', P, S, N, D1),                # 分销商向上级采购
    ('PC2', 'G3', 'T3', 'INBOUND', 'OFFLINE', 100, '2026-11-01 09:00:00', P, N, 0, D1),                # 分销商向游客收款
    ('PD1', 'G4', '', 'INBOUND', 'WECHAT', 60, '2026-11-01 10:00:00', P, M, 0, D1),                    # 组合支付
    ('PD2', 'G4', '', 'INBOUND', 'BALANCE', 40, '2026-11-01 10:00:00', P, M, 0, D1),
    ('PE1', 'G5', 'T5', 'INBOUND', 'OFFLINE', 30, '2026-11-01 11:00:00', P, M, 0, D1),                 # 组合支付 + 支付即结算
    ('PE2', 'G5', 'T5', 'INBOUND', 'OFFLINE', 70, '2026-11-01 11:00:00', P, M, 0, D1),
    ('PF1', 'G6', 'T6', 'INBOUND', 'ALIPAY', 50, '2026-11-01 23:59:30', P, M, 0, D2),                  # 迟到：次日分区首次出现
    ('PG1', 'G7', 'T7', 'INBOUND', 'WECHAT', 20, None, 'CREATED', M, 0, D1),                           # 先创建
    ('PG1', 'G7', 'T7', 'INBOUND', 'WECHAT', 20, '2026-11-02 08:00:00', P, M, 0, D2),                  # 次日支付
    ('PH1', 'G8', '', 'INBOUND', 'ALIPAY', 100, '2026-11-01 12:00:00', P, M, 0, D1),                   # 聚合单折扣：单价合计 120
    ('PI1', 'G9', '', 'INBOUND', 'ALIPAY', 10, '2026-11-01 13:00:00', P, M, 0, D1))                    # 聚合单下找不到票
ins('dwd.dwd_ord_order_group_di', *[(f'G{i}', 'MP', 'TENANT_STAFF', 9, D1) for i in range(1, 9)])
for d in DAYS:
    ins('dim.dim_fin_settle_timing_df', *[(t, m, s, d) for t, m, s in (
        (M, 'WECHAT', 'VERIFY'), (M, 'ALIPAY', 'VERIFY'), (M, 'BALANCE', 'VERIFY'), (M, 'OFFLINE', 'PAY'),
        (N, 'OFFLINE', 'PAY'), (S, 'BALANCE', 'VERIFY'))])
ins('dwd.dwd_fin_refund_payment_di',
    ('RBD1', 'RB1', 'PB1', 'G2', 33.33, '2026-11-02 11:00:00', 'SUCCESS', D2),
    ('RBD1', 'RB1', 'PB1', 'G2', 33.33, '2026-11-02 11:00:00', 'SUCCESS', D3))   # 次日回填流水号再出现：不重复记
ins('dwd.dwd_ord_refund_ticket_di', ('RB1', 'G2', 'T22', 'ORDER_REFUND', 33.33, D2))
ins('dwd.dwd_fin_frozen_di',
    ('F1', 'T1', '2026-11-03 09:00:00', 'RELEASED', 'VERIFY', D3),
    ('F3', 'T3', '2026-11-03 09:00:00', 'RELEASED', 'VERIFY', D3),
    ('F4', 'T4', '2026-11-03 09:00:00', 'RELEASED', 'VERIFY', D3))

dq = {}
for d in DAYS:
    q = DAILY.replace('${bizdate}', d)
    out = con.execute(q).fetchdf()
    out['travel_date'], out['adjust_batch_no'] = d, 'NONE'
    con.register('o', out)
    con.execute('INSERT INTO dwd.dwd_fin_merchant_order_fund_di BY NAME SELECT * FROM o')
    con.unregister('o')
    for k in ('支付全部入账', '主键唯一（f'):
        dq[(d, k)] = con.execute(DQ_SQL[k].replace('${bizdate}', d)).fetchone()[0]
    out = con.execute(SNAP.replace('${bizdate}', d)).fetchdf()            # 在途快照：昨日快照 + 今日明细
    out['travel_date'] = d
    con.register('o', out)
    con.execute('INSERT INTO dws.dws_fin_merchant_unsettled_df BY NAME SELECT * FROM o')
    con.unregister('o')
    for k, q in SNAP_DQ.items():
        dq[(d, k)] = con.execute(q.replace('${bizdate}', d)).fetchone()[0]

rows = con.execute("""SELECT travel_date, source_type, source_no, merchant_tenant_id, ticket_no, report_code, measure_code,
                             CAST(balance_effect_amt AS DOUBLE), payment_no, ticket_net_qty, confirm_ticket_qty
                      FROM dwd.dwd_fin_merchant_order_fund_di""").fetchall()
got = sorted((r[0], r[1], r[2], r[3], r[4], r[5], r[6], round(r[7], 6), r[8], r[9], r[10]) for r in rows)

R, C = 'ADV_RECEIPT', 'REVENUE'
exp = []
def e(day, st, sno, mid, tk, rep, mea, amt, pno, tq=0, cq=0):
    exp.append((day, st, sno, mid, tk, rep, mea, round(amt, 6), pno, tq, cq))
# A 直售 + 核销
e(D1, 'PAYMENT', 'PA1', M, 'T1', R, 'RECEIVE', 100, 'PA1', 1)
e(D3, 'VERIFY', 'F1', M, 'T1', R, 'TO_REVENUE', -100, 'PA1'); e(D3, 'VERIFY', 'F1', M, 'T1', C, 'CONFIRM', 100, 'PA1', 0, 1)
# B 聚合单分摊（单价合计 = 支付额，按单价分到分）+ 单票退款；PB1 状态变更、RBD1 次日重现都不重复记
for tk, a in (('T21', 33.33), ('T22', 33.33), ('T23', 33.34)):
    e(D1, 'PAYMENT', 'PB1', M, tk, R, 'RECEIVE', a, 'PB1', 1)
e(D2, 'REFUND', 'RBD1', M, 'T22', R, 'REFUND', -33.33, 'PB1', -1)
# C 分销：分销商 N 收 100（线下，支付即结算）付 80；上级 S 收 80（核销即结算）
e(D1, 'PAYMENT', 'PC2', N, 'T3', R, 'RECEIVE', 100, 'PC2', 1)
e(D1, 'PAYMENT', 'PC1', N, 'T3', 'ADV_PAYMENT', 'PAY', 80, 'PC1', 1)
e(D1, 'PAYMENT', 'PC1', S, 'T3', R, 'RECEIVE', 80, 'PC1', 1)
e(D1, 'PAY_SETTLE', 'PC2', N, 'T3', R, 'TO_REVENUE', -100, 'PC2'); e(D1, 'PAY_SETTLE', 'PC2', N, 'T3', C, 'CONFIRM', 100, 'PC2', 0, 1)
e(D1, 'PAY_SETTLE', 'PC2', N, 'T3', 'ADV_PAYMENT', 'TO_COST', -80, 'PC1'); e(D1, 'PAY_SETTLE', 'PC2', N, 'T3', 'COST', 'CONFIRM', 80, 'PC1', 0, 1)
e(D3, 'VERIFY', 'F3', S, 'T3', R, 'TO_REVENUE', -80, 'PC1'); e(D3, 'VERIFY', 'F3', S, 'T3', C, 'CONFIRM', 80, 'PC1', 0, 1)
# D 组合支付 + 核销：两笔各自收、各自转实收，票数 / 确认票数只记在首笔（同时支付按支付单号）
e(D1, 'PAYMENT', 'PD1', M, 'T4', R, 'RECEIVE', 60, 'PD1', 1); e(D1, 'PAYMENT', 'PD2', M, 'T4', R, 'RECEIVE', 40, 'PD2', 0)
e(D3, 'VERIFY', 'F4', M, 'T4', R, 'TO_REVENUE', -60, 'PD1'); e(D3, 'VERIFY', 'F4', M, 'T4', C, 'CONFIRM', 60, 'PD1', 0, 1)
e(D3, 'VERIFY', 'F4', M, 'T4', R, 'TO_REVENUE', -40, 'PD2'); e(D3, 'VERIFY', 'F4', M, 'T4', C, 'CONFIRM', 40, 'PD2', 0, 0)
# E 组合支付 + 支付即结算：每笔收款当时结转自己那一笔
e(D1, 'PAYMENT', 'PE1', M, 'T5', R, 'RECEIVE', 30, 'PE1', 1); e(D1, 'PAYMENT', 'PE2', M, 'T5', R, 'RECEIVE', 70, 'PE2', 0)
e(D1, 'PAY_SETTLE', 'PE1', M, 'T5', R, 'TO_REVENUE', -30, 'PE1'); e(D1, 'PAY_SETTLE', 'PE1', M, 'T5', C, 'CONFIRM', 30, 'PE1', 0, 1)
e(D1, 'PAY_SETTLE', 'PE2', M, 'T5', R, 'TO_REVENUE', -70, 'PE2'); e(D1, 'PAY_SETTLE', 'PE2', M, 'T5', C, 'CONFIRM', 70, 'PE2', 0, 0)
# F 迟到支付记在首次出现日；G 先创建后支付记在支付日
e(D2, 'PAYMENT', 'PF1', M, 'T6', R, 'RECEIVE', 50, 'PF1', 1)
e(D2, 'PAYMENT', 'PG1', M, 'T7', R, 'RECEIVE', 20, 'PG1', 1)
# H 折扣：100 按 40:40:40 分，累计取整（各票 = 累计应分 − 上一张累计应分），合计正好 100
for tk, a in (('T81', 33.333333), ('T82', 33.333334), ('T83', 33.333333)):
    e(D1, 'PAYMENT', 'PH1', M, tk, R, 'RECEIVE', a, 'PH1', 1)
exp.sort()

missing, extra = [x for x in exp if x not in got], [x for x in got if x not in exp]
dup = con.execute('SELECT fund_event_id, COUNT(*) FROM dwd.dwd_fin_merchant_order_fund_di GROUP BY 1 HAVING COUNT(*) > 1').fetchall()
attr = {r[0]: r[1:] for r in con.execute("""SELECT payment_no || ':' || measure_code, receive_pay_method_type, pay_pay_method_type, payer_tenant_id, payer_type,
                                                   payee_tenant_id, payee_type, CAST(sale_unit_price_amt AS DOUBLE), CAST(buy_unit_price_amt AS DOUBLE), settle_timing_type,
                                                   spu_id, order_no, channel_type, seller_staff_id
                                            FROM dwd.dwd_fin_merchant_order_fund_di WHERE source_type = 'PAYMENT' AND ticket_no IN ('T3', 'T4')""").fetchall()}
bad = [f'质检 {k} 结果 {v} ≠ 期望 {w}' for k, v in dq.items() for w in [1 if k == (D1, '支付全部入账') else 0] if v != w]
want = {'PD1:RECEIVE': ('WECHAT', None, 0, 'CUSTOMER', 0, 'SELF', 100.0, None, 'VERIFY', 14, 'O4', 'MP', 9),
        'PD2:RECEIVE': ('BALANCE', None, 0, 'CUSTOMER', 0, 'SELF', 100.0, None, 'VERIFY', 14, 'O4', 'MP', 9),
        'PC1:PAY': ('OFFLINE', 'BALANCE', 0, 'CUSTOMER', S, 'SUPPLIER', 100.0, 80.0, 'PAY', 13, 'O3', 'MP', 9)}
for k, v in want.items():
    if attr.get(k) != v:
        bad.append(f'{k} 维度 {attr.get(k)} ≠ {v}')
# 在途快照：D2 日终、D3 日终（核销 / 退款 / 当日收当日结转的票不在快照里）
snap = {d: sorted((r[0], r[1], r[2], round(r[3], 6), r[4], r[5], r[6], r[7]) for r in con.execute(
    "SELECT merchant_tenant_id, report_code, ticket_no, CAST(unsettled_amt AS DOUBLE), unsettled_ticket_qty, receive_pay_method_type, payer_tenant_id, first_event_date "
    "FROM dws.dws_fin_merchant_unsettled_df WHERE travel_date = ?", [d]).fetchall()) for d in (D2, D3)}
s3 = [(M, R, 'T21', 33.33, 1, 'ALIPAY', 0, D1), (M, R, 'T23', 33.34, 1, 'ALIPAY', 0, D1),
      (M, R, 'T6', 50.0, 1, 'ALIPAY', 0, D2), (M, R, 'T7', 20.0, 1, 'WECHAT', 0, D2),
      (M, R, 'T81', 33.333333, 1, 'ALIPAY', 0, D1), (M, R, 'T82', 33.333334, 1, 'ALIPAY', 0, D1), (M, R, 'T83', 33.333333, 1, 'ALIPAY', 0, D1)]
s2 = sorted(s3 + [(M, R, 'T1', 100.0, 1, 'WECHAT', 0, D1), (S, R, 'T3', 80.0, 1, 'BALANCE', N, D1),   # T1 / T3 / T4 在 D3 核销后出快照
                  (M, R, 'T4', 100.0, 1, 'WECHAT', 0, D1)])   # T4 组合支付：两笔合计、一张票、维度取首笔微信
for d, w in ((D2, s2), (D3, sorted(s3))):
    if snap[d] != w:
        bad.append(f'在途快照 {d}：{snap[d]} ≠ {w}')
if missing or extra or dup or bad:
    for x in missing:
        print('缺', x)
    for x in extra:
        print('多', x)
    for x in dup:
        print('主键重复', x)
    for x in bad:
        print(x)
    sys.exit(1)
print('fact ok', len(got), '行；在途快照 ok')
