"""关账后重述（sql/dwd/dwd_fin_merchant_order_fund_di.sql ②）的差额逻辑回归测试：
取生成的 fz（定版）CTE 与最终差额 SELECT，在 DuckDB 上用造的数据跑，校验
  1. 定版 + 调整 = 重算（改金额 / 改维度 / 删除 / 新增四种情况）；2. 同批次重跑幂等；
  3. 口径未变再重述不产生调整；4. 再次更正只产生新的差额；5. 行存在数（去重回查用）正确。
重算部分（rc）是日常口径同一段 CTE，由 verify.py 之外的离线回归覆盖，这里直接给定重算结果。"""
import os, re, sys, duckdb
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '../..'))
from supplement.fin_report import FACT_FIELDS   # noqa: E402

SQL = open(os.path.join(os.path.dirname(__file__), '../../../sql/dwd/dwd_fin_merchant_order_fund_di.sql')).read()
i = SQL.index('fz AS (')
FZ = SQL[i:SQL.index('INSERT OVERWRITE', i)].rstrip().rstrip(')')
FZ = FZ[FZ.index('(') + 1:]
SEL = SQL[SQL.index('\n', SQL.index("PARTITION (travel_date = '${post_date}'")) + 1:].split('-- 重算与')[0].rstrip().rstrip(';')
SEL = SEL.replace("DATE_FORMAT(CURRENT_TIMESTAMP(), 'yyyy-MM-dd HH:mm:ss')", "'now'")
MEAS = ('event_amt', 'balance_effect_amt', 'ticket_net_qty', 'confirm_ticket_qty')
NAMES = [f[0] for f in FACT_FIELDS]   # 定版 / 调整行的列 = 事实表业务列（不含原业务日期、行存在数、分区）
D = '20261015'

con = duckdb.connect()
cols = ', '.join(f'{n} DOUBLE' if n in MEAS else f'{n} VARCHAR' for n in NAMES)
con.execute(f'CREATE SCHEMA dwd; CREATE TABLE dwd.dwd_fin_merchant_order_fund_di ({cols}, orig_travel_date VARCHAR, adjust_row_qty INT, etl_time VARCHAR, travel_date VARCHAR, adjust_batch_no VARCHAR)')
con.execute(f'CREATE TABLE rc ({cols})')


def row(eid, amt, spu='1'):
    v = {n: None for n in NAMES}
    v.update(fund_event_id=eid, source_no=eid, event_amt=amt, balance_effect_amt=amt, ticket_net_qty=1, confirm_ticket_qty=0, spu_id=spu,
             measure_code='RECEIVE', report_code='ADV_RECEIPT')
    return v


def ins(t, rows, extra=None):
    for r in rows:
        r = dict(r, **(extra or {}))
        con.execute(f"INSERT INTO {t} ({', '.join(r)}) VALUES ({', '.join('?' * len(r))})", list(r.values()))


def restate(no, post, recalc):
    con.execute('DELETE FROM rc')
    ins('rc', recalc)
    con.execute(f"DELETE FROM dwd.dwd_fin_merchant_order_fund_di WHERE travel_date = '{post}' AND adjust_batch_no = '{no}-{D}'")   # INSERT OVERWRITE 该批次分区
    out = con.execute(f"WITH fz AS ({FZ.replace('${restate_no}', no).replace('${bizdate}', D)}) {SEL.replace('${restate_no}', no).replace('${bizdate}', D)}").fetchdf()
    out['travel_date'], out['adjust_batch_no'] = post, f'{no}-{D}'
    if len(out):
        con.register('o', out)
        con.execute('INSERT INTO dwd.dwd_fin_merchant_order_fund_di BY NAME SELECT * FROM o')
        con.unregister('o')
    return len(out)


def effective():
    return dict(con.execute(f"SELECT source_no || '/' || spu_id, SUM(event_amt) FROM dwd.dwd_fin_merchant_order_fund_di WHERE orig_travel_date = '{D}' "
                            "GROUP BY 1 HAVING SUM(event_amt) <> 0").fetchall())


ins('dwd.dwd_fin_merchant_order_fund_di', [row('A', 100), row('B', 50), row('C', 30)], dict(travel_date=D, adjust_batch_no='NONE', orig_travel_date=D, adjust_row_qty=1))
rc1 = [row('A', 120), row('B', 50, spu='2'), row('E', 10)]   # A 改金额、B 改维度、C 删除、E 新增
assert restate('RS1', '20261201', rc1) == 5
assert effective() == {'A/1': 120, 'B/2': 50, 'E/1': 10}, effective()
assert dict(con.execute(f"SELECT source_no, SUM(adjust_row_qty) FROM dwd.dwd_fin_merchant_order_fund_di WHERE orig_travel_date = '{D}' GROUP BY 1").fetchall()) == {'A': 1, 'B': 1, 'C': 0, 'E': 1}
assert restate('RS1', '20261201', rc1) == 5 and effective() == {'A/1': 120, 'B/2': 50, 'E/1': 10}   # 同批次重跑幂等
assert restate('RS2', '20261202', rc1) == 0                                                          # 口径未变：无调整
assert restate('RS3', '20261203', [row('A', 90), row('B', 50, spu='2'), row('E', 10)]) == 1        # 再更正：只有新差额
assert effective() == {'A/1': 90, 'B/2': 50, 'E/1': 10}
print('restate ok')
