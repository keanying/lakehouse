"""资金流水明细（dwd_fin_fund_flow_di）加工 SQL 回归测试：直接执行生成的 sql/dwd/dwd_fin_fund_flow_di.sql，在 DuckDB 上用造的数据核对每条流水的
报表归属（最具体规则优先、解冻按冻结事件分核销 / 退款、未命中 = 待归类）、对方商户 / 类型、业务订单号、金额分转元、去重 / 删除、非商户账户不带归属。
用法：python3 flow_test.py [SQL 文件]  （成功打印 flow ok）
"""
import os, re, sys, duckdb

H = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(H, '../..'))
from supplement.fin_report import RULES, T   # noqa: E402

PATH = sys.argv[1] if len(sys.argv) > 1 else os.path.join(H, '../../../sql/dwd/dwd_fin_fund_flow_di.sql')
SQL = open(PATH, encoding='utf-8').read()
SQL = SQL[SQL.index('WITH'):]
SQL = re.sub(r'INSERT OVERWRITE TABLE [^\n]*\n', '', SQL)
for a, b in (("'yyyyMMdd'", "'%Y%m%d'"), ("'yyyy-MM-dd HH:mm:ss'", "'%Y-%m-%d %H:%M:%S'"), ('CURRENT_TIMESTAMP()', 'CURRENT_TIMESTAMP')):
    SQL = SQL.replace(a, b)
D = '20261101'
SQL = SQL.replace('${bizdate}', D).rstrip().rstrip(';')

con = duckdb.connect()
for m in ("CREATE MACRO DATE_FORMAT(d, f) AS strftime(CAST(d AS TIMESTAMP), f)",
          "CREATE MACRO TO_DATE(s, f) AS CAST(strptime(s, f) AS DATE)",
          "CREATE MACRO DATE_SUB(d, i) AS CAST(d AS DATE) - CAST(i AS INTEGER)"):
    con.execute(m)
for s in ('ods', 'dwd', 'dim'):
    con.execute(f'CREATE SCHEMA {s}')
RULE_COLS = [f[0] for f in next(x for x in T if x['name'] == 'dim.dim_fin_report_rule_f')['fields']]
con.execute(f"CREATE TABLE dim.dim_fin_report_rule_f ({', '.join(c + (' INTEGER' if c == 'sign_qty' else ' VARCHAR') for c in RULE_COLS)})")
for r in RULES:
    con.execute(f"INSERT INTO dim.dim_fin_report_rule_f VALUES ({', '.join('?' * len(RULE_COLS))})", list(r) + ['now'])
con.execute("""CREATE TABLE ods.ods_fin_fund_flow_di (id BIGINT, flow_no VARCHAR, account_no VARCHAR, flow_type VARCHAR, amount BIGINT, balance_before BIGINT,
               balance_after BIGINT, related_no VARCHAR, payment_batch_no VARCHAR, fee_item VARCHAR, remark VARCHAR, tenant_id BIGINT, create_time VARCHAR,
               update_time VARCHAR, binlog_op_type VARCHAR, binlog_time VARCHAR, travel_date VARCHAR)""")
con.execute("CREATE TABLE dim.dim_fin_account_df (account_no VARCHAR, account_type VARCHAR, subject_id BIGINT, travel_date VARCHAR)")
con.execute("CREATE TABLE dwd.dwd_fin_frozen_di (account_no VARCHAR, frozen_no VARCHAR, ticket_no VARCHAR, release_event_type VARCHAR, frozen_status VARCHAR, travel_date VARCHAR)")
con.execute("""CREATE TABLE dwd.dwd_fin_payment_di (batch_no VARCHAR, payee_account_no VARCHAR, payer_account_no VARCHAR, payee_tenant_id BIGINT, payer_tenant_id BIGINT,
               pay_direction_type VARCHAR, order_group_no VARCHAR, travel_date VARCHAR)""")
for a in (('A1', 'MERCHANT', 2001), ('A2', 'DISTRIBUTOR', 2002), ('A3', 'MERCHANT', 1001), ('AP', 'PLATFORM', 0)):
    con.execute('INSERT INTO dim.dim_fin_account_df VALUES (?, ?, ?, ?)', list(a) + [D])
con.execute("INSERT INTO dwd.dwd_fin_frozen_di VALUES ('A1', 'FZ1', 'TK1', 'VERIFY', 'RELEASED', ?), ('A1', 'FZ2', 'TK9', 'REFUND', 'RELEASED', ?)", [D, D])
con.execute("""INSERT INTO dwd.dwd_fin_payment_di VALUES
    ('B1', 'A1', NULL, 2001, 0, 'INBOUND', 'G1', '20261031'),       -- 游客付给本方（批次 B1）
    ('B2', 'A3', 'A2', 1001, 2002, 'OUTBOUND', 'G2', ?)""", [D])   # 分销商 A2 向上级 A3 采购（批次 B2）
fl = [  # (id, 流水号, 账户, 类型, 金额分, 关联号, 批次, 费用项, op, binlog 时间)
    (1, 'F1', 'A1', 'RECHARGE', 9999, '', '', None, 'I', '08:00'), (1, 'F1', 'A1', 'RECHARGE', 10000, '', '', None, 'U', '08:01'),   # 同一条流水两条 binlog：取最新
    (2, 'F2', 'A1', 'WITHDRAW', -5000, 'W1', '', None, 'I', '09:00'),
    (3, 'F3', 'A1', 'UNFREEZE', 8000, 'FZ1', '', None, 'I', '10:00'),        # 关联号 = 冻结单号，核销解冻 → 余额 · 结算
    (4, 'F4', 'A1', 'UNFREEZE', 3000, 'TK9', '', None, 'I', '10:00'),        # 关联号 = 票号，退款释放 → 不进表
    (5, 'F5', 'A1', 'PAYMENT', 10000, 'G1', 'B1', None, 'I', '11:00'),       # 收款：对方 = 散客 0
    (6, 'F6', 'A2', 'TRANSFER_OUT', -8000, 'G2', 'B2', None, 'I', '11:00'),  # 采购划付：对方 = 上级 1001
    (7, 'F7', 'A3', 'TRANSFER_IN', 8000, 'G2', 'B2', None, 'I', '11:00'),    # 采购划入：对方 = 分销商 2002
    (8, 'F8', 'AP', 'FEE', 100, '', '', 'SMS', 'I', '12:00'),                # 平台账户：不带报表归属
    (9, 'F9', 'A1', 'FEE', -200, '', '', 'SMS', 'I', '12:00'),
    (10, 'F10', 'A1', 'MYSTERY', -1, '', '', None, 'I', '13:00'),            # 未定义类型 → 待归类
    (11, 'F11', 'A1', 'RECHARGE', 1, '', '', None, 'D', '14:00')]            # 源库已删除
for i, no, acc, ty, amt, rel, bat, fee, op, tm in fl:
    con.execute('INSERT INTO ods.ods_fin_fund_flow_di VALUES (?, ?, ?, ?, ?, 0, ?, ?, ?, ?, NULL, 1, ?, ?, ?, ?, ?)',
                [i, no, acc, ty, amt, amt, rel, bat, fee, f'2026-11-01 {tm}:00', f'2026-11-01 {tm}:00', op, f'2026-11-01 {tm}:00', D])

cur = con.execute(SQL)
names = [d[0] for d in cur.description]
rows = [dict(zip(names, r)) for r in cur.fetchall()]
got = {r['flow_no']: (float(r['change_amt']), r['merchant_tenant_id'], r['report_code'], r['measure_code'], r['fee_type_name'], r['frozen_event_type'],
                      r['counterparty_tenant_id'], r['counterparty_type'], r['biz_order_no'], int(r['flow_direction_type']))
       for r in rows}
want = {
    'F1': (100.0, 2001, 'BALANCE', 'RECHARGE', '充值/扣款', None, 0, 'BANK', None, 1),
    'F2': (-50.0, 2001, 'BALANCE', 'WITHDRAW', '提现', None, 0, 'BANK', None, 2),
    'F3': (80.0, 2001, 'BALANCE', 'SETTLE', '结算', 'VERIFY', 0, 'SELF', None, 1),
    'F4': (30.0, 2001, 'NONE', 'UNFREEZE', '解冻', 'REFUND', 0, 'SELF', None, 1),
    'F5': (100.0, 2001, 'NONE', 'PAYMENT', '付款', None, 0, 'CUSTOMER', 'G1', 1),
    'F6': (-80.0, 2002, 'NONE', 'TRANSFER_OUT', '付款', None, 1001, 'SUPPLIER', 'G2', 2),
    'F7': (80.0, 1001, 'NONE', 'TRANSFER_IN', '付款', None, 2002, 'DISTRIBUTOR', 'G2', 1),
    'F8': (1.0, None, None, None, None, None, None, None, None, 1),
    'F9': (-2.0, 2001, 'EXPENSE', 'EXPENSE', '手续费', None, 0, 'PLATFORM', None, 2),
    'F10': (-0.01, 2001, 'UNCLASSIFIED', 'UNCLASSIFIED', 'MYSTERY', None, 0, 'SUPPLIER', None, 2),
}
bad = [f'{k}: {got.get(k)} ≠ {v}' for k, v in want.items() if got.get(k) != v] + [f'多出 {k}' for k in got if k not in want]
etl = rows[0]['etl_time']
if not (isinstance(etl, str) and len(etl) == 19):
    bad.append(f'etl_time 格式 {etl!r}')
if bad:
    print('\n'.join(bad))
    sys.exit(1)
print('flow ok', len(got), '条')
