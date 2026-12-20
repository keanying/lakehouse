# [INPUT]: 两版发布字典、StarRocks SQL 与指标样本。
# [OUTPUT]: 跨版本编码冲突统计及查询映射断言。
# [POS]: 实施验收入口，只读仓库内构建产物。
# [PROTOCOL]: Update this header on change, then check AGENTS.md
from collections import Counter
import csv
import json
from pathlib import Path
import re
import sqlite3

ROOT = Path(__file__).resolve().parents[1]


def dictionary(version):
    html = (ROOT / version / 'dist/index.html').read_text(encoding='utf-8')
    def read(name):
        offset = html.index(f'const {name}=') + len(f'const {name}=')
        return json.JSONDecoder().raw_decode(html, offset)[0]

    raw, model = read('RAW'), read('ADS')
    combos = {}
    for item in model['fields']:
        for period in item['pers']:
            key = (item['m'], period, item['d'])
            assert key not in combos, (version, key)
            combos[key] = item['nm']
    print(version, '周期组合', len(combos))
    return raw, combos


def check_snapshot(fragment, name):
    # 原样执行生成的关联片段。三日快照仅第二日满足最新就绪条件。
    with sqlite3.connect(':memory:') as conn:
        conn.execute("ATTACH ':memory:' AS dim")
        conn.execute("CREATE TABLE dim.dim_opr_data_ready_f(table_name, biz_date, ready_status)")
        conn.execute(f"CREATE TABLE dim.{name}(travel_date, end_date)")
        for day in ('20261217', '20261218', '20261219'):
            status = 'STALE' if day == '20261219' else 'READY'
            conn.execute("INSERT INTO dim.dim_opr_data_ready_f VALUES (?,?,?)", ('dim.'+name,day,status))
            conn.execute(f"INSERT INTO dim.{name} VALUES (?, '9999-12-31')", (day,))
        conn.execute(f"INSERT INTO dim.{name} VALUES ('20261218', '2026-12-18')")
        query = 'SELECT travel_date ' + fragment
        assert conn.execute(query).fetchall() == [('20261218',)]
        conn.execute("UPDATE dim.dim_opr_data_ready_f SET ready_status='STALE'")
        assert not conn.execute(query).fetchall()


def views():
    folder = ROOT / '3.0/sql/starrocks'
    files = list(folder.glob('ads_view_*.sql'))
    joins = 0
    affected = 0
    for path in files:
        sql = path.read_text(encoding='utf-8')
        tables = re.findall(r'FROM dim\.(dim_\w+_zip)\b', sql)
        if tables:
            affected += 1
        for name in tables:
            pattern = (rf"FROM dim\.{name}\s+JOIN \(\s+SELECT MAX\(biz_date\) AS ready_day"
                       rf"\s+FROM dim.dim_opr_data_ready_f\s+WHERE table_name = 'dim\.{name}'"
                       r" AND ready_status = 'READY'\s+\) snap ON travel_date = snap.ready_day"
                       r"\s+WHERE end_date = '9999-12-31'")
            match = re.search(pattern, sql)
            assert match, path
            check_snapshot(match.group(), name)
            joins += 1
    assert (len(files), affected, joins) == (15, 7, 8)
    print('就绪分区检查通过', affected, '个视图', joins, '处关联')


def main():
    old, legacy = dictionary('2.0')
    new, current = dictionary('3.0')
    shared = legacy.keys() & current.keys()
    changed = sum(legacy[k] != current[k] for k in shared)
    print('同码', len(shared), '异名', changed)
    assert (len(legacy), len(current), len(shared), changed) == (17552, 26523, 14963, 14855)
    assert Counter(r[1] for r in old['表清单']['rows']) == dict(ODS=170, DIM=26, DWD=30, DWS=17, ADS=22)
    with (ROOT / '2.0/dist/audit/E1.csv').open(encoding='utf-8-sig') as file:
        missing = list(csv.DictReader(file))
    assert (len(missing), len({row['节点'] for row in missing})) == (282, 127)
    assert [len(new[key]['rows']) for key in ['表清单','字段清单','DWS口径','ADS业务指标']] == [286,4709,234,1951]
    assert Counter(r[3] for r in new['DWS口径']['rows']) == {'原子指标':167, '计算指标':58, '派生指标':9}
    cols = {(r[1].split('.')[-1], r[4]) for r in new['字段清单']['rows']}
    dws = {r[0]:r[1] for r in new['DWS口径']['rows']}
    for code, field in dict(A005='pay_order_qty', A007='pay_amt', A008='pay_buyer_qty',
                            A016='verify_ticket_qty', A018='verify_person_qty',
                            A021='verify_amt', A025='refund_amt').items():
        assert dws[code] == field, code
    base = 'ads_ord_tenant_trade_overview_di'
    live = 'ads_view_ord_tenant_trade_overview_r_di'
    assert {(base,'pay_amt'), (base,'pay_buyer_bitmap'), (live,'pay_today_amt'),
            (live,'pay_buyer_today_qty')} <= cols
    assert (live,'pay_buyer_bitmap') not in cols
    channels = 'ads_ord_channel_sales_structure_di'
    assert all((channels, f'{key}_pay_amt') in cols for key in ['mp','h5','pc','offline','api'])
    assert (channels, 'channel_type') not in cols
    views()


if __name__ == '__main__':
    main()
