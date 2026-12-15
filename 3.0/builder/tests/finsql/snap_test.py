"""账户余额日快照（dws_fin_account_balance_df）加工 SQL 回归测试。

直接执行生成的 sql/dws/dws_fin_account_balance_df.sql：先跑 ⓪ 上线初始化（D0），再逐日跑 ① 日常增量（D1、D2），
在 DuckDB 上核对每个账户的期初 / 期末 / 可用 / 冻结，并跑质检「余额闭合」（与生成的质检 SQL 同一份）。
  A1 上线前有流水、D1 两笔、D2 无流水：D2 期初 = 期末 = D1 期末
  A2 开户后从没有流水：期初 / 期末为空
  A3 只在 D2 有流水，且流水主键乱序入仓：按 flow_id 取首末笔
  A4 D1 起账户表里没有了（销户）：昨日快照有余额就继续保留
用法：python3 snap_test.py  （成功打印 snap ok）
"""
import os, re, sys, duckdb

H = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(H, '../..'))
from supplement.fin_report import DQ   # noqa: E402
from supplement.grain import rename   # noqa: E402


def spark2duck(q):
    for a, b in (("'yyyyMMdd'", "'%Y%m%d'"), ("'yyyy-MM-dd HH:mm:ss'", "'%Y-%m-%d %H:%M:%S'"), ('CURRENT_TIMESTAMP()', 'CURRENT_TIMESTAMP')):
        q = q.replace(a, b)
    return q


SQL = open(os.path.join(H, '../../../sql/dws/dws_fin_account_balance_df.sql'), encoding='utf-8').read()
INIT, DAILY = SQL.split('-- ① 日常')
INIT, DAILY = (spark2duck(re.sub(r'INSERT OVERWRITE TABLE [^\n]*\n', '', x)).rstrip().rstrip(';') for x in (INIT, DAILY))
DAILY = DAILY[DAILY.index('WITH'):]
CLOSE = spark2duck(rename(next(d[-1] for d in DQ if '余额闭合' in d[2])))

con = duckdb.connect()
for m in ("CREATE MACRO DATE_FORMAT(d, f) AS strftime(CAST(d AS TIMESTAMP), f)",
          "CREATE MACRO TO_DATE(s, f) AS CAST(strptime(s, f) AS DATE)",
          "CREATE MACRO DATE_SUB(d, i) AS CAST(d AS DATE) - CAST(i AS INTEGER)",
          "CREATE MACRO MIN_BY(x, k) AS arg_min(x, k)", "CREATE MACRO MAX_BY(x, k) AS arg_max(x, k)"):
    con.execute(m)
for s in ('dwd', 'dws'):
    con.execute(f'CREATE SCHEMA {s}')
con.execute('CREATE TABLE dwd.dwd_fin_fund_flow_di (flow_id BIGINT, account_no VARCHAR, change_amt DECIMAL(18,6), balance_before_amt DECIMAL(18,6), '
            'balance_after_amt DECIMAL(18,6), travel_date VARCHAR)')
con.execute('CREATE TABLE dwd.dwd_fin_account_balance_df (account_no VARCHAR, available_balance_amt DECIMAL(18,6), frozen_balance_amt DECIMAL(18,6), travel_date VARCHAR)')
con.execute('CREATE TABLE dws.dws_fin_account_balance_df (account_no VARCHAR, available_balance_amt DECIMAL(18,6), frozen_balance_amt DECIMAL(18,6), '
            'opening_balance_amt DECIMAL(18,6), closing_balance_amt DECIMAL(18,6), etl_time VARCHAR, travel_date VARCHAR)')

D0, D1, D2 = '20261031', '20261101', '20261102'
for r in ((1, 'A1', 100, 0, 100, D0), (2, 'A4', 30, 0, 30, D0),
          (3, 'A1', 50, 100, 150, D1), (4, 'A1', -30, 150, 120, D1),
          (7, 'A3', 20, 10, 30, D2), (5, 'A3', 10, 0, 10, D2)):            # A3 主键 7 先入仓，首笔仍是主键 5
    con.execute('INSERT INTO dwd.dwd_fin_fund_flow_di VALUES (?, ?, ?, ?, ?, ?)', r)
for d in (D0, D1, D2):
    for a in ('A1', 'A2', 'A3') + (('A4',) if d == D0 else ()):
        con.execute('INSERT INTO dwd.dwd_fin_account_balance_df VALUES (?, ?, ?, ?)', (a, 1, 2, d))


def run(q, d):
    con.execute(f"INSERT INTO dws.dws_fin_account_balance_df SELECT *, '{d}' FROM ({q})")


run(INIT.replace('${init_date}', D0), D0)
bad = []
for d in (D1, D2):
    run(DAILY.replace('${bizdate}', d), d)
    n = con.execute(CLOSE.replace('${bizdate}', d)).fetchone()[0]
    if n:
        bad.append(f'质检 余额闭合 {d} = {n}')

got = sorted(con.execute('SELECT travel_date, account_no, CAST(opening_balance_amt AS DOUBLE), CAST(closing_balance_amt AS DOUBLE), '
                         'CAST(available_balance_amt AS DOUBLE) FROM dws.dws_fin_account_balance_df').fetchall())
exp = sorted([(D0, 'A1', 100.0, 100.0, 1.0), (D0, 'A2', None, None, 1.0), (D0, 'A3', None, None, 1.0), (D0, 'A4', 30.0, 30.0, 1.0),
              (D1, 'A1', 100.0, 120.0, 1.0), (D1, 'A2', None, None, 1.0), (D1, 'A3', None, None, 1.0), (D1, 'A4', 30.0, 30.0, None),
              (D2, 'A1', 120.0, 120.0, 1.0), (D2, 'A2', None, None, 1.0), (D2, 'A3', 0.0, 30.0, 1.0), (D2, 'A4', 30.0, 30.0, None)],
             key=lambda x: (x[0], x[1]))
if got != exp:
    bad += [f'得到 {g}  期望 {e}' for g, e in zip(got, exp) if g != e] or [f'行数 {len(got)} ≠ {len(exp)}']
if bad:
    print('\n'.join(bad))
    sys.exit(1)
print('snap ok', len(got), '行')
