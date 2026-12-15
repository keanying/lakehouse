"""用原型的原始数据建 ADS / DWD / DWS 样例表（DuckDB），按原型每个交互拼 SQL（templates/finsql.js）真跑，与原型结果对数。"""
import json, subprocess, sys, os, datetime, collections, re
import duckdb

H = os.path.dirname(os.path.abspath(__file__))
P = json.load(open(os.path.join(H, 'proto_expected.json')))     # 原型（3.0/docs/3.0财务报表原型包）逐个交互抓下来的结果
sys.path.insert(0, os.path.abspath(os.path.join(H, '../..')))
from supplement.fin_page import REPORTS, meta as _meta
META = {r['k']: _meta(r) for _, rs in REPORTS for r in rs}
OUT = os.environ.get('FINSQL_OUT', '/tmp/finsql_verify')     # 中间文件（请求、SQL、结果）
os.makedirs(OUT, exist_ok=True)
MID, FIXED = 1, '20261122'          # 离线定版到 11-22，之后走实时表：两段都会被用到
OLDER, NEWER = '20261120', '20261123'   # 维表服务副本的其它分区（旧的就绪分区 / 新的 STALE 分区）
REP = {'yushou': 'receipt', 'yufu': 'payment', 'shishou': 'revenue', 'shifu': 'cost', 'yue': 'balance'}
LAB = {'产品': ('spu_id', 'p'), '票种': ('sku_id', 'sku'), '渠道': ('channel_type', 'ch'), '售票员': ('seller_staff_id', 'seller'),
       '售票站点': ('sale_point_code', 'site'), '分销商': ('payer_tenant_id', 'dist'), '供应商': ('payee_tenant_id', 'sup'),
       '卖出单价': ('sale_unit_price_amt', 'sprice'), '买入单价': ('buy_unit_price_amt', 'bprice'),
       '收款支付方式': ('receive_pay_method_type', 'pw'), '付款支付方式': ('pay_pay_method_type', 'bpw'), '账本': ('account_no', 'acc')}
PK = {v[1]: v[0] for v in LAB.values()}
COLS = {'receipt': {'open': 'adv_receipt_open_amt', 'in': 'adv_receipt_receive_amt', 'out': 'adv_receipt_refund_amt', 'trans': 'adv_receipt_to_revenue_amt', 'close': 'adv_receipt_close_amt'},
        'payment': {'open': 'adv_payment_open_amt', 'in': 'adv_payment_pay_amt', 'out': 'adv_payment_return_amt', 'trans': 'adv_payment_to_cost_amt', 'close': 'adv_payment_close_amt'},
        'revenue': {'amt': 'revenue_confirm_amt'}, 'cost': {'amt': 'cost_confirm_amt'},
        'balance': {'open': 'balance_open_amt', 'in': 'balance_in_amt', 'out': 'balance_out_amt', 'close': 'balance_close_amt'}}
DIMS = ['spu_id', 'sku_id', 'channel_type', 'seller_staff_id', 'sale_point_code', 'payer_tenant_id', 'sale_unit_price_amt',
        'receive_pay_method_type', 'payee_tenant_id', 'buy_unit_price_amt', 'pay_pay_method_type']

# ---------- 名称 → ID（维表） ----------
ids = collections.defaultdict(dict)
def gid(kind, name):
    if name in (None, '—'):
        return None
    if kind == 'tenant' and name == '散客':
        return 0
    d = ids[kind]
    if name not in d:
        d[name] = len(d) + 101
    return d[name]
NULLS = lambda v: None if v in (None, '—') else v

def dims_of(r):
    return dict(spu_id=gid('spu', r['p']), sku_id=gid('sku', r['sku']), channel_type=NULLS(r['ch']), seller_staff_id=gid('staff', r['seller']),
                sale_point_code=NULLS(r['site']), payer_tenant_id=gid('tenant', r['dist']), sale_unit_price_amt=r.get('sprice'),
                receive_pay_method_type=NULLS(r['pw']), payee_tenant_id=gid('tenant', r['sup']), buy_unit_price_amt=r.get('bprice'),
                pay_pay_method_type=NULLS(r['bpw']))

MAPEV = {'yushou': {'init': ('ADV_RECEIPT', 'RECEIVE', '付款'), 'pay': ('ADV_RECEIPT', 'RECEIVE', '付款'), 'refund': ('ADV_RECEIPT', 'REFUND', '退款'), 'trans': ('ADV_RECEIPT', 'TO_REVENUE', '结算')},
         'yufu': {'init': ('ADV_PAYMENT', 'PAY', '付款'), 'pay': ('ADV_PAYMENT', 'PAY', '付款'), 'refund': ('ADV_PAYMENT', 'RETURN', '退款'), 'trans': ('ADV_PAYMENT', 'TO_COST', '结算')},
         'shishou': {'pay': ('REVENUE', 'CONFIRM', '结算')}, 'shifu': {'cost': ('COST', 'CONFIRM', '结算')}}
day = lambda s: s[:10].replace('-', '')
dwd = []
for pk, evs in MAPEV.items():
    for r in P['raw'][pk]:
        rc, mc, fee = evs[r['ev']]
        q = r['qty']
        dwd.append(dict(event_time=r['date'], merchant_tenant_id=MID, report_code=rc, measure_code=mc, fee_type_name=fee, source_no=r['bizFlowNo'],
                        order_group_no=NULLS(r['bizOrderNo']), order_no=NULLS(r['ord']), ticket_no=r['ord'] if r['ord'] != '—' else r['bizFlowNo'],
                        **dims_of(r), event_amt=abs(r['amt']), balance_effect_amt=r['amt'],
                        ticket_net_qty=q if mc in ('RECEIVE', 'PAY') else -q if mc in ('REFUND', 'RETURN') else 0,
                        confirm_ticket_qty=q if mc == 'CONFIRM' else 0, travel_date=day(r['date'])))
D0, D9 = datetime.date(2026, 10, 1), datetime.date(2026, 11, 24)
DAYS = [(D0 + datetime.timedelta(i)).strftime('%Y%m%d') for i in range((D9 - D0).days + 1)]

# DWS 在途快照：某天日终余额 ≠ 0 的票
uns = []
tk = collections.defaultdict(list)
for x in dwd:
    if x['report_code'] in ('ADV_RECEIPT', 'ADV_PAYMENT'):
        tk[(x['report_code'], x['ticket_no'])].append(x)
for (rc, t), xs in tk.items():
    first = min(x['travel_date'] for x in xs)
    for dd in DAYS:
        b = sum(x['balance_effect_amt'] for x in xs if x['travel_date'] <= dd)
        if dd >= first and abs(b) > 1e-9:
            uns.append(dict(travel_date=dd, merchant_tenant_id=MID, report_code=rc, ticket_no=t, first_event_date=first, **{d: xs[0][d] for d in DIMS}, unsettled_amt=b))

# 资金流水 + 余额 / 费用 ADS
FT = {'充值/扣款': 'RECHARGE', '提现': 'WITHDRAW', '结算': 'SETTLE', '应用套餐购买': 'APP_PACKAGE'}
def cp(n):
    return {'银行': ('BANK', None), '散客': ('CUSTOMER', 0), '平台': ('PLATFORM', None)}.get(n, ('DISTRIBUTOR', gid('tenant', n)))
def FM(ft, amt):   # 归属列编码：与归属规则 FR33~FR39 一致（同一流水类型按方向分编码）
    return {'RECHARGE': 'RECHARGE' if amt > 0 else 'DEDUCT', 'WITHDRAW': 'WITHDRAW', 'SETTLE': 'SETTLE', 'APP_PACKAGE': 'INCOME' if amt > 0 else 'EXPENSE'}[ft]
flow = []
for r in P['raw']['yue']:
    ct, cid = cp(r['cp'])
    flow.append(dict(flow_time=r['date'], merchant_tenant_id=MID, account_no=r['acc'], flow_type=FT[r['feeType']], fee_item_code=None, fee_type_name=r['feeType'],
                     report_code='EXPENSE' if r['feeType'] == '应用套餐购买' else 'BALANCE', measure_code=FM(FT[r['feeType']], r['amt']), counterparty_tenant_id=cid, counterparty_type=ct,
                     related_no=NULLS(r['ord']), biz_order_no=NULLS(r['bizOrderNo']), flow_no=r['bizFlowNo'], change_amt=r['amt'], balance_after_amt=r['bal'], frozen_event_type=None,
                     travel_date=day(r['date'])))
for x in dwd:   # 关账：正常资金动作 = NONE 分区、原业务日期 = 发生日、行存在数 1
    x.update(adjust_batch_no='NONE', orig_travel_date=x['travel_date'], adjust_row_qty=1)
bal = []
for acc in sorted({f['account_no'] for f in flow}):
    fs = [f for f in flow if f['account_no'] == acc]
    first, b = min(f['travel_date'] for f in fs), 0
    for dd in DAYS:
        if dd < first:
            continue
        t = [f for f in fs if f['travel_date'] == dd]
        o = b
        b += sum(f['change_amt'] for f in t)
        bal.append(dict(travel_date=dd, merchant_tenant_id=MID, account_no=acc, balance_open_amt=o, balance_in_amt=sum(f['change_amt'] for f in t if f['change_amt'] > 0),
                        balance_out_amt=-sum(f['change_amt'] for f in t if f['change_amt'] < 0), balance_close_amt=b,
                        recharge_amt=sum(f['change_amt'] for f in t if f['flow_type'] == 'RECHARGE' and f['change_amt'] > 0),
                        withdraw_amt=-sum(f['change_amt'] for f in t if f['flow_type'] == 'WITHDRAW')))
# 账户余额日快照（期初起点）：每个账本每天的日终余额
asnap = [dict(travel_date=r['travel_date'], account_no=r['account_no'], closing_balance_amt=r['balance_close_amt']) for r in bal]
acct = [dict(account_no=a, subject_id=MID, account_type='MERCHANT', travel_date=FIXED) for a in sorted({f['account_no'] for f in flow})]
exp = collections.defaultdict(lambda: [0, 0])
for f in flow:
    if f['report_code'] == 'EXPENSE':
        e = exp[(f['travel_date'], f['flow_type'], f['fee_type_name'])]
        e[0 if f['change_amt'] > 0 else 1] += abs(f['change_amt'])
expr = [dict(travel_date=k[0], merchant_tenant_id=MID, fee_item_type=k[1], fee_item_name=k[2], expense_income_amt=v[0], expense_out_amt=v[1], expense_flow_qty=1) for k, v in exp.items()]

# ---------- DuckDB ----------
con = duckdb.connect()
for m in ("CREATE MACRO STR_TO_DATE(s, f) AS strptime(s, f)", "CREATE MACRO DATE_FORMAT(d, f) AS strftime(d, f)",
          "CREATE MACRO DATE_ADD(d, i) AS d + i", "CREATE MACRO DATE_SUB(d, i) AS d - i"):
    con.execute(m)
# 不建 hive_catalog：报表 SQL 只能读 StarRocks 内表（服务表 / 快照 / 维表服务副本），引用外表即报错
for s in ('dwd', 'dws'):
    con.execute(f'CREATE SCHEMA {s}')
con.execute('CREATE SCHEMA dim')   # StarRocks 内表 dim 库：数据就绪登记表、关账表、维表服务副本（报表不读 Hive 外表）
import pandas as pd
def load(name, rows, both=True):
    df = pd.DataFrame(rows)
    for c in ('sale_unit_price_amt', 'buy_unit_price_amt'):
        if c in df:
            df[c] = df[c].astype('float64')
    con.register('tmp_df', df)
    con.execute(f'CREATE TABLE {name} AS SELECT * FROM tmp_df')
    con.unregister('tmp_df')
# 报表只查 OLAP 明细服务表 + 日终快照（不建定制 ADS）；bal / expr 只用作期望值与快照来源
for nm, rows in (('dwd.dwd_fin_merchant_order_fund', dwd), ('dwd.dwd_fin_fund_flow', flow)):
    load(nm + '_di', rows)
    con.execute(f'CREATE TABLE {nm}_r_di AS SELECT * FROM {nm}_di')   # 服务表 = 离线同结构、历史已覆盖；报表 SQL 只查 _r_di
load('dws.dws_fin_merchant_unsettled_df', uns)
load('dws.dws_fin_account_balance_df', asnap)
load('dim.dim_fin_account_df', acct)
# 日期维度：与线上同结构的用到的列（date_no / month_start_date），覆盖样例周期所在年份；枚举码表：样例里码值就是中文原值，建空表（查不到原样显示）
import datetime as _dt
_d0 = _dt.date(2025, 1, 1)
load('dim.dim_opr_date_f', [dict(date_no=(_d0 + _dt.timedelta(i)).strftime('%Y%m%d'), month_start_date=(_d0 + _dt.timedelta(i)).replace(day=1).isoformat())
                                         for i in range(365 * 3)])
con.execute("CREATE TABLE dim.dim_opr_dict_f (dict_type_code VARCHAR, dict_code VARCHAR, dict_name VARCHAR, scope_type VARCHAR, dict_status VARCHAR)")
for t, k, n, kind in (('dim_prd_spu_zip', 'spu_id', 'spu_name', 'spu'), ('dim_prd_sku_zip', 'sku_id', 'sku_name', 'sku'),
                      ('dim_sup_staff_zip', 'staff_id', 'staff_name', 'staff'), ('dim_sup_tenant_zip', 'tenant_id', 'tenant_name', 'tenant')):
    rows = [dict(**{k: i, n: nmv}, travel_date=FIXED, end_date='9999-12-31') for nmv, i in ids[kind].items()]
    # 维表服务副本：每张维表各自最近就绪分区不同（产品在 FIXED 之后还有一个 STALE 分区，名称全是错的）——前置查询必须按表取自己的 READY 分区
    rows += [dict(**{k: i, n: '错误名称'}, travel_date=NEWER, end_date='9999-12-31') for nmv, i in ids[kind].items()] if t == 'dim_prd_spu_zip' else []
    rows += [dict(**{k: i, n: '旧名称'}, travel_date=OLDER, end_date='9999-12-31') for nmv, i in ids[kind].items()] if t == 'dim_sup_tenant_zip' else []
    load('dim.' + t, rows)
# 数据就绪登记表：模拟调度登记 —— 服务表 / 快照离线定版到 FIXED，维表就绪到 FIXED；
# 快照 11-21 标 STALE（重跑中）：前置查询必须跳过它、改用更早的就绪分区 + 回放明细，结果不变
ready = [dict(table_name=t, biz_date=dd, ready_status='STALE' if t.startswith('dws.') and dd == '20261121' else 'READY')
         for t in ('dwd.dwd_fin_merchant_order_fund_r_di', 'dwd.dwd_fin_fund_flow_r_di', 'dws.dws_fin_merchant_unsettled_df', 'dws.dws_fin_account_balance_df')
         for dd in DAYS if dd <= FIXED]
ready += [dict(table_name='dim.' + t, biz_date=FIXED, ready_status='READY')
          for t in ('dim_fin_account_df', 'dim_prd_spu_zip', 'dim_prd_sku_zip', 'dim_sup_staff_zip', 'dim_sup_tenant_zip')]
ready += [dict(table_name='dim.dim_prd_spu_zip', biz_date=NEWER, ready_status='STALE'),        # 同步后发现有误、已标 STALE：不能用
          dict(table_name='dim.dim_sup_tenant_zip', biz_date=OLDER, ready_status='READY')]     # 更早的就绪分区：不能用（取最近的）
load('dim.dim_opr_data_ready_f', ready)
# 会计期间关账：样例数据在 11 月，10 月及以前已关
load('dim.dim_fin_period_close_f', [dict(period_code='202610', table_name=t, period_start_date='20261001', period_end_date='20261031', close_status='CLOSED')
                                     for t in ('dwd.dwd_fin_merchant_order_fund_r_di', 'dwd.dwd_fin_fund_flow_r_di', 'dws.dws_fin_merchant_unsettled_df', 'dws.dws_fin_account_balance_df')])
print('样例表：DWD 订单资金', len(dwd), '· 在途快照', len(uns), '· 资金流水', len(flow), '· 账户余额快照', len(asnap), file=sys.stderr)

# ---------- 原型交互 → 界面状态 ----------
ymd = lambda s: s.replace('-', '')
def st_of(c, rk):
    dims = []
    for l in c['dims']:
        dims.append('date' if l == '日期' else LAB[l][0])
    return dict(mid=MID, d1=ymd(c['d1']), d2=ymd(c['d2']), grain=c['g'], dims=dims)

def row_vals(c, prow):
    """原型行 → 下钻条件（维度 ID）"""
    out = {}
    for l in c['dims']:
        if l == '日期':
            d = prow['date']
            out['date'] = ymd(d) if len(d) == 10 else ymd(d) + '01'
        else:
            col, pk = LAB[l]
            v = prow[pk]
            kind = {'spu_id': 'spu', 'sku_id': 'sku', 'seller_staff_id': 'staff', 'payer_tenant_id': 'tenant', 'payee_tenant_id': 'tenant'}.get(col)
            out[col] = gid(kind, v) if kind else (None if v in ('—', None) else v)
    return out

reqs, ctx = [], {}
def add(meta, st, info):
    i = len(reqs)
    reqs.append(dict(id=i, meta=meta, st=st))
    ctx[i] = info
SKIP_PRICE = []
for ci, c in enumerate(P['cases']):
    if 'detail' in c:
        rk = REP[c['k']]; meta = META[rk]
        for di, d in enumerate(c['detail']):
            F = {}
            for fk, fv in d['F'].items():
                if fk == 'kw':
                    F['kw'] = fv
                elif fk == 'ev':
                    if rk == 'balance':
                        F['dir'] = 'in' if fv in ('in', '流入') else 'out'
                    else:
                        F['fee_type'] = P['cfg'][c['k']]['evn'].get(fv, fv)
                elif rk == 'balance':
                    if fk == 'acc': F['account_no'] = fv
                    elif fk == 'feeType': F['fee_type'] = fv
                    elif fk == 'cp':
                        t, i2 = cp(fv); F['cp_type'] = t; F['cp_id'] = i2
                else:
                    col = PK[fk]
                    if fk == 'pw' and rk in ('payment', 'cost'):
                        col = 'pay_pay_method_type'      # 原型 yufu / shifu 的「付款方式」筛的是收款方式字段（原型 bug），我们按付款方式
                    kind = {'spu_id': 'spu', 'sku_id': 'sku', 'seller_staff_id': 'staff', 'payer_tenant_id': 'tenant', 'payee_tenant_id': 'tenant'}.get(col)
                    F[col] = gid(kind, fv) if kind else fv
            add(meta, dict(mid=MID, d1='20261120', d2='20261124', view='detail', filters=F, dims=[]), ('detail', ci, di))
        continue
    if any(l in ('卖出单价', '买入单价') for l in c['dims']):
        SKIP_PRICE.append(ci)          # 单价已移出汇总维度（只在明细展示，防 ROLLUP 分组爆炸），原型这类交互不再对数
        continue
    rk = REP[c['k']]; meta = META[rk]
    st = st_of(c, rk)
    add(meta, dict(st, view='sum'), ('sum', ci, None))
    add(meta, dict(st, view='count'), ('count', ci, None))
    for di, d in enumerate(c['drills']):
        col = COLS[rk][d['k']]
        row = None if d['ri'] < 0 else row_vals(c, c['rows'][d['ri']])
        view = 'snap' if d['k'] in ('open', 'close') else 'drill'
        add(meta, dict(st, view=view, drill=dict(col=col, row=row)), ('drill', ci, di))

def run(sql):
    cur = con.execute(sql)
    cols = [d[0] for d in cur.description]
    return [dict(zip(cols, r)) for r in cur.fetchall()]

PREP_N = collections.Counter()
def node(mode, items, tag):
    fi, fo = os.path.join(OUT, f'{tag}.in.json'), os.path.join(OUT, f'{tag}.out.json')
    json.dump(items, open(fi, 'w'), ensure_ascii=False, default=str)
    subprocess.run(['node', os.path.join(H, 'gen.js'), mode, fi, fo], check=True)
    return json.load(open(fo))
def resolve(reqs, tag):
    """报表服务流程：拼装 → 按顺序执行前置查询（结果并入参数）→ 代入主 SQL；返回 [{id, sql, total} | {id, err}]"""
    done, pend, last, step = {}, {}, {}, 0
    for o in node('build', reqs, f'{tag}.build'):
        (done if o.get('err') else pend)[o['id']] = o
    while pend:
        items = []
        for i, o in pend.items():
            it = dict(id=i, params=o['params'], apply=last.get(i))
            if step < len(o['prep']):
                it['sql'] = o['prep'][step]['sql']
            else:
                it.update(sql=o['sql'], total=o['total'], final=True)
            items.append(it)
        fin = {it['id'] for it in items if it.get('final')}
        last = {}
        for r in node('bind', items, f'{tag}.s{step}'):
            i = r['id']
            if r.get('err'):
                done[i] = r; pend.pop(i); continue
            if i in fin:
                done[i] = dict(id=i, sql=r['sql'], total=r['total']); pend.pop(i); continue
            x = pend[i]['prep'][step]
            rows = run(r['sql'])
            PREP_N[','.join(x['out'])] += 1
            pend[i]['params'] = r['params']
            last[i] = dict(x=x, row=rows[0] if rows else None)
        step += 1
    json.dump(list(done.values()), open(os.path.join(OUT, f'{tag}.json'), 'w'), ensure_ascii=False)
    return list(done.values())

# 报表列定义：与线上同一张表 dim.dim_fin_report_column_f（维护源 fin_report.REPORT_COLS）。元数据里的列定义行换成「按 finsql.colQuery 查这张表」的结果，
# 与报表服务同一条取数路径（查表 → colsFrom 转列）；另放一行停用的列，必须被过滤掉
from supplement.fin_report import REPORT_COLS
load('dim.dim_fin_report_column_f', [dict(report_code=r[0], column_code=r[1], measure_code=r[4], column_name=r[2], column_type=r[3], direction_type=r[7], sort_no=r[5], column_desc=r[6],
                                          column_status='ACTIVE') for r in REPORT_COLS]
     + [dict(report_code='ADV_RECEIPT', column_code='adv_receipt_old_amt', measure_code='RECEIVE', column_name='已停用的列', column_type='PERIOD', direction_type='', sort_no=9,
             column_desc='停用', column_status='INACTIVE')])
_FQ = os.path.join(H, '../../templates/finsql.js')
COLROWS = 0
for _m in META.values():
    if 'colRows' in _m:
        _q = subprocess.run(['node', '-e', 'process.stdout.write(require(process.argv[1]).colQuery(JSON.parse(process.argv[2])))', _FQ,
                             json.dumps(sorted({x['report_code'] for x in _m['colRows']}))], capture_output=True, text=True, check=True).stdout
        _rows = run(_q)
        assert [(x['report_code'], x['column_code'], x['measure_code']) for x in _rows] == [(x['report_code'], x['column_code'], x['measure_code']) for x in sorted(_m['colRows'], key=lambda y: (y['report_code'], y['sort_no'], y['column_code'], y['measure_code']))], _m['k']
        _m['colRows'] = _rows
        COLROWS += len(_rows)
SQ = {x['id']: x for x in resolve(reqs, 'sqls')}
num = lambda v: round(float(v or 0), 2)
def nm(v):
    try:
        return str(round(float(v), 2))
    except (TypeError, ValueError):
        return '—' if v is None else str(v)

import decimal
def jsonable(rows):
    return [{k: float(v) if isinstance(v, decimal.Decimal) else v for k, v in o.items()} for o in rows]
def aggregate(batch, tag):
    """汇总明细 → 前端汇总（finsql.js subtotals）后的行：明细行 lvl = 0，后跟各层小计、最后合计"""
    if not batch:
        return {}
    fi, fo = os.path.join(OUT, f'agg_in_{tag}.json'), os.path.join(OUT, f'agg_out_{tag}.json')
    json.dump(batch, open(fi, 'w'), ensure_ascii=False)
    subprocess.run(['node', os.path.join(H, 'agg.js'), fi, fo], check=True)
    return {int(k): v for k, v in json.load(open(fo)).items()}

res = collections.defaultdict(list)     # 类别 → 说明
stat = collections.Counter()
sums = {}
counts = {}
AGG_IN = []
for i, r in sorted(SQ.items()):         # 汇总页：先跑汇总明细，再按前端规则补小计 / 合计
    if ctx[i][0] == 'sum' and not r.get('err'):
        try:
            AGG_IN.append(dict(id=i, meta=reqs[i]['meta'], st=reqs[i]['st'], rows=jsonable(run(r['sql']))))
        except Exception:
            pass
AGG = aggregate(AGG_IN, 1)
for i, r in sorted(SQ.items()):
    kind, ci, di = ctx[i]
    c = P['cases'][ci]
    rk = REP[c['k']]
    tag = f"{c['k']} {c.get('d1','')}~{c.get('d2','')} {c.get('g','')} {'+'.join(c.get('dims', []))}"
    if r.get('err'):
        res['拼装报错'].append(f'{tag}：{r["err"]}'); stat['err'] += 1; continue
    try:
        out = run(r['sql'])
        tot = run(r['total']) if r.get('total') else None
    except Exception as e:
        res['执行报错'].append(f'{tag} [{kind}]：{str(e)[:300]}'); stat['exec_err'] += 1
        if stat['exec_err'] <= 2:
            open(os.path.join(OUT, f'fail_{i}.sql'), 'w').write(r['sql'])
        continue
    stat['ok'] += 1
    if kind == 'count':
        counts[ci] = out[0]['est_rows']
        continue
    if kind == 'sum':
        stat['sum_rows_max'] = max(stat['sum_rows_max'], len(out))
        out = AGG[i]
        sums[ci] = out
        M = COLS[rk]
        single = c['d1'] == c['d2']
        def key_p(pr):
            k = [] if single or '日期' not in c['dims'] else [pr['date']]
            return tuple(k + [nm(pr[LAB[l][1]]) for l in c['dims'] if l != '日期'])
        def key_o(o):
            k = []
            if '日期' in c['dims'] and not single:
                b = o['stat_date']
                k = [f'{b[:4]}-{b[4:6]}-{b[6:]}' if c['g'] == 'day' else f'{b[:4]}-{b[4:6]}']
            return tuple(k + [nm(o.get(LAB[l][0] + '_name', o.get(LAB[l][0]))) for l in c['dims'] if l != '日期'])
        sign = {'out': -1} if rk == 'balance' else {}
        ours = {key_o(o): o for o in out if o['lvl'] == 0}
        for pr in c['rows']:
            o = ours.pop(key_p(pr), None)
            if o is None:
                res['原型有、我们没有的行'].append(f'{tag} {key_p(pr)}'); continue
            for mk, col in M.items():
                if abs(num(o[col]) * sign.get(mk, 1) - num(pr[mk])) > 0.005:
                    res['明细行金额不一致'].append(f'{tag} {key_p(pr)} {mk}: 原型 {pr[mk]} / 我们 {num(o[col]) * sign.get(mk, 1)}')
        for k, o in ours.items():   # 我们多出的行：应只是「当天无发生、期初 = 期末 ≠ 0」的维度
            per = [mk for mk in M if mk not in ('open', 'close') and abs(num(o[M[mk]])) > 0.005]
            if per:
                res['我们多出且有发生额的行'].append(f'{tag} {k}')
            else:
                stat['extra_static_rows'] += 1
                res['_我们多出的行（当天无发生、余额不为 0）'].append(f'{tag} {k}')
        tot_o = [o for o in out if o['lvl'] == max(x['lvl'] for x in out)] if out else []
        if not tot_o:
            res['合计缺失'].append(tag); continue
        t = tot_o[0]
        # 原型「合计」只在仅选日期时正确；带其它维度时把时点值跨天相加（原型 bug），拿同周期「仅日期」那条的合计作对照
        ref = c['total']
        if c['dims'] != ['日期']:
            base = next((x for x in P['cases'] if x.get('k') == c['k'] and x.get('d1') == c['d1'] and x.get('d2') == c['d2'] and x.get('g') == c['g'] and x.get('dims') == ['日期']), None)
            for mk in M:
                if abs(num(c['total'][mk]) - num(base['total'][mk])) > 0.005:
                    res['_原型合计随维度变化（时点值跨天相加）'].append(f"{tag} {mk}: {c['total'][mk]} vs 仅日期 {base['total'][mk]}")
            ref = base['total']
        for mk, col in M.items():
            if abs(num(t[col]) * sign.get(mk, 1) - num(ref[mk])) > 0.005:
                res['合计不一致'].append(f'{tag} {mk}: 应为 {ref[mk]} / 我们 {num(t[col]) * sign.get(mk, 1)}')
        # 小计：每层小计 = 其下明细行之和（期间值）
        stat['subtotal_rows'] += sum(1 for o in out if 0 < o['lvl'] < max(x['lvl'] for x in out))
    elif kind == 'drill':
        d = c['drills'][di]
        s = num(tot[0]['amt'])
        exp_ = num(d['sum'])
        if rk == 'balance' and d['k'] in ('open', 'close'):
            pass
        if abs(s - exp_) > 0.005:
            res['下钻合计 ≠ 被点的数'].append(f"{tag} 行{d['ri']} {d['k']}: 原型 {d['sum']} / 我们 {s}（{tot[0]['row_cnt']} 行）")
        else:
            stat['drill_ok'] += 1
            if tot[0]['row_cnt'] != d['n']:
                stat['drill_rowcnt_diff'] += 1
                res['_下钻金额一致、行数不同'].append(f"{tag} 行{d['ri']} {d['k']}: 原型 {d['n']} 行 / 我们 {tot[0]['row_cnt']} 行")
    elif kind == 'detail':
        d = c['detail'][di]
        t = tot[0]
        bad = []
        if t['row_cnt'] != d['n']: bad.append(f"行数 原型 {d['n']} / 我们 {t['row_cnt']}")
        if abs(num(t['amt']) - num(d['sum'])) > 0.005: bad.append(f"金额 原型 {d['sum']} / 我们 {num(t['amt'])}")
        if 'ticket_qty' in t and int(t['ticket_qty'] or 0) != d['qty']: bad.append(f"票数 原型 {d['qty']} / 我们 {t['ticket_qty']}")
        if bad:
            res['明细页不一致'].append(f"{c['k']} 筛选 {d['F']}：{'；'.join(bad)}")
        else:
            stat['detail_ok'] += 1

# ================= 第二轮：原型没有、需求要求的交互 =================
rev = {k: {v: n for n, v in d.items()} for k, d in ids.items()}
KIND = {'spu_id': 'spu', 'sku_id': 'sku', 'seller_staff_id': 'staff', 'payer_tenant_id': 'tenant', 'payee_tenant_id': 'tenant'}
def back(col, v):
    """结果里的名称 → 维度 ID（下钻条件）"""
    if v in (None, '—'):
        return None
    if col in KIND:
        if col in ('payer_tenant_id',) and v == '散客':
            return 0
        return ids[KIND[col]][v]
    if col.endswith('_amt'):
        return float(v)
    return v
reqs2, ctx2 = [], {}
for ci, out in sums.items():
    c = P['cases'][ci]; rk = REP[c['k']]; meta = META[rk]
    st = st_of(c, rk)
    # ① 行数预估 = 明细行数
    n0 = sum(1 for o in out if o['lvl'] == 0)      # 行数预估 = 汇总明细行数（SQL 实际回传的行数）
    if counts.get(ci) != n0:
        res['行数预估 ≠ 实际行数'].append(f"{c['k']} {c['d1']}~{c['d2']} {c['g']} {'+'.join(c['dims'])}: 预估 {counts.get(ci)} / 实际 {n0}")
    # ② 每一行（含小计、合计）期初 + 发生 = 期末
    M = COLS[rk]
    for o in out:
        if rk in ('receipt', 'payment'):
            lhs = num(o[M['open']]) + num(o[M['in']]) + num(o[M['out']]) + num(o[M['trans']])
        elif rk == 'balance':
            lhs = num(o[M['open']]) + num(o[M['in']]) - num(o[M['out']])
        else:
            continue
        stat['identity_rows'] += 1
        if abs(lhs - num(o[M['close']])) > 0.005:
            res['期初 + 发生 ≠ 期末'].append(f"{c['k']} {c['d1']}~{c['d2']} {c['g']} {'+'.join(c['dims'])} lvl{o['lvl']} {lhs} vs {o[M['close']]}")
    # ③ 小计行 / 合计行下钻：抽屉合计 = 被点的数
    if not (c['g'] == 'day' or c['g'] == 'month'):
        continue
    U = '日期' in c['dims'] and c['d1'] != c['d2']
    keys = [d for d in st['dims'] if d != 'date' or U]
    mx = max(o['lvl'] for o in out)
    for o in out:
        if o['lvl'] == 0:
            continue
        row = {}
        for j, k in enumerate(keys):
            if (o['lvl'] >> (len(keys) - 1 - j)) & 1:
                continue
            if k == 'date':
                row['date'] = o['stat_date']
            else:
                row[k] = back(k, o.get(k + '_name', o.get(k)))
        for mk, col in M.items():
            view = 'snap' if mk in ('open', 'close') else 'drill'
            i2 = len(reqs2)
            reqs2.append(dict(id=i2, meta=meta, st=dict(st, view=view, drill=dict(col=col, row=None if o['lvl'] == mx else row))))
            ctx2[i2] = (ci, o['lvl'], mk, num(o[col]) * (-1 if rk == 'balance' and mk == 'out' else 1), row)
# ④ 原型没有的报表：未结转差额 / 毛利与净利 / 费用收支 / 待归类，各种维度组合与顺序
X = [('diff', []), ('diff', ['date']), ('diff', ['date', 'spu_id']), ('diff', ['payer_tenant_id', 'date', 'sku_id']),
     ('profit', []), ('profit', ['date']), ('profit', ['date', 'spu_id']), ('profit', ['spu_id', 'date']), ('profit', ['channel_type', 'payee_tenant_id']),
     ('expense', ['date']), ('expense', ['date', 'fee_item_type']), ('expense', ['fee_item_type', 'date']), ('expense', []),
     ('balance', []), ('balance', ['account_no']), ('receipt', []), ('receipt', ['spu_id']), ('receipt', ['spu_id', 'sku_id', 'date']),
     ('unclassified', [])]
for rk, dims in X:
    for d1, d2, g in (('20261120', '20261124', 'day'), ('20261120', '20261124', 'month'), ('20261122', '20261122', 'day')):
        for view in ('sum', 'count'):
            i2 = len(reqs2)
            reqs2.append(dict(id=i2, meta=META[rk], st=dict(mid=MID, d1=d1, d2=d2, grain=g, dims=dims, view=view)))
            ctx2[i2] = ('X', rk, dims, (d1, d2, g), view)
for rk, F in (('expense', {}), ('expense', {'fee_item_type': 'APP_PACKAGE'}), ('balance', {'cp_type': 'CUSTOMER', 'cp_id': 0}), ('receipt', {'kw': 'OG26112'})):
    i2 = len(reqs2)
    reqs2.append(dict(id=i2, meta=META[rk], st=dict(mid=MID, d1='20261120', d2='20261124', view='detail', filters=F, dims=[], page=2, size=5)))
    ctx2[i2] = ('D', rk, F)
json.dump(reqs2, open(os.path.join(OUT, 'requests2.json'), 'w'), ensure_ascii=False)
X_OUT, X_ID = {}, {}
for r in resolve(reqs2, 'sqls2'):
    cx = ctx2[r['id']]
    if r.get('err'):
        res['拼装报错'].append(f'{cx}: {r["err"]}'); continue
    try:
        out = run(r['sql']); tot = run(r['total']) if r.get('total') else None
    except Exception as e:
        res['执行报错'].append(f'{cx}: {str(e)[:300]}')
        open(os.path.join(OUT, f'fail2_{r["id"]}.sql'), 'w').write(r['sql']); continue
    stat['ok2'] += 1
    if cx[0] == 'X':
        X_OUT[(cx[1], tuple(cx[2]), cx[3], cx[4])] = out
        X_ID[r['id']] = (cx[1], tuple(cx[2]), cx[3], cx[4])
        continue
    if cx[0] == 'D':
        stat['detail_page_ok'] += len(out) <= 5
        continue
    ci, lvl, mk, want, row = cx
    got = num(tot[0]['amt'])
    if abs(got - want) > 0.005:
        c = P['cases'][ci]
        res['小计 / 合计下钻 ≠ 被点的数'].append(f"{c['k']} {c['d1']}~{c['d2']} {c['g']} {'+'.join(c['dims'])} lvl{lvl} {row} {mk}: 格子 {want} / 抽屉 {got}")
    else:
        stat['subtotal_drill_ok'] += 1
AGG2 = aggregate([dict(id=k2, meta=reqs2[k2]['meta'], st=reqs2[k2]['st'], rows=jsonable(X_OUT[key])) for k2, key in X_ID.items() if key[3] == 'sum'], 2)
for k2, key in X_ID.items():
    if key[3] == 'sum':
        X_OUT[key] = AGG2[k2]
# ⑤ 派生报表与基础报表勾稽
R = ('20261120', '20261124', 'day')
top = lambda rows: [o for o in rows if o['lvl'] == max(x['lvl'] for x in rows)][0]
rec_close = top(sums[next(i for i, c in enumerate(P['cases']) if c.get('k') == 'yushou' and c.get('dims') == ['日期'] and (ymd(c['d1']), ymd(c['d2']), c['g']) == R)])['adv_receipt_close_amt']
pay_close = top(sums[next(i for i, c in enumerate(P['cases']) if c.get('k') == 'yufu' and c.get('dims') == ['日期'] and (ymd(c['d1']), ymd(c['d2']), c['g']) == R)])['adv_payment_close_amt']
rev_tot = top(sums[next(i for i, c in enumerate(P['cases']) if c.get('k') == 'shishou' and c.get('dims') == ['日期'] and (ymd(c['d1']), ymd(c['d2']), c['g']) == R)])['revenue_confirm_amt']
cost_tot = top(sums[next(i for i, c in enumerate(P['cases']) if c.get('k') == 'shifu' and c.get('dims') == ['日期'] and (ymd(c['d1']), ymd(c['d2']), c['g']) == R)])['cost_confirm_amt']
exp_net = sum(e['expense_income_amt'] - e['expense_out_amt'] for e in expr if '20261120' <= e['travel_date'] <= '20261124')
for dims in ([], ['date'], ['date', 'spu_id'], ['payer_tenant_id', 'date', 'sku_id']):
    t = top(X_OUT[('diff', tuple(dims), R, 'sum')])
    ok = abs(num(t['adv_receipt_close_amt']) - num(rec_close)) < .01 and abs(num(t['adv_payment_close_amt']) - num(pay_close)) < .01
    stat['diff_ok' if ok else 'diff_bad'] += 1
    if not ok: res['未结转差额 ≠ 预收期末 − 预付期末'].append(f'{dims}: {t}')
for dims in ([], ['date'], ['date', 'spu_id'], ['spu_id', 'date'], ['channel_type', 'payee_tenant_id']):
    t = top(X_OUT[('profit', tuple(dims), R, 'sum')])
    ok = abs(num(t['revenue_confirm_amt']) - num(rev_tot)) < .01 and abs(num(t['cost_confirm_amt']) - num(cost_tot)) < .01 and abs(num(t['expense_net_amt']) - exp_net) < .01
    stat['profit_ok' if ok else 'profit_bad'] += 1
    if not ok: res['毛利与净利合计 ≠ 基础报表'].append(f'{dims}: {t} vs 收入 {rev_tot} 成本 {cost_tot} 费用净额 {exp_net}')
    # 净利只在订单维度都汇总的行有值
    for o in X_OUT[('profit', tuple(dims), R, 'sum')]:
        has_dim = any(o.get(d + '_name') not in (None,) and (o['lvl'] >> (len([k for k in dims]) - 1 - j)) & 1 == 0 for j, d in enumerate(dims) if d != 'date')
        if has_dim and o['expense_net_amt'] is not None:
            res['净利在带订单维度的行上有值'].append(f'{dims} {o}'); break
for (rk, dims, rg, view), out in X_OUT.items():
    if view == 'count':
        continue
    n0 = sum(1 for o in out if o.get('lvl', 0) == 0)
    cn = X_OUT.get((rk, dims, rg, 'count'))
    if rk != 'unclassified' and cn and cn[0]['est_rows'] != n0:
        res['行数预估 ≠ 实际行数'].append(f'{rk} {dims} {rg}: {cn[0]["est_rows"]} / {n0}')
# 报表视图（ads.ads_view_*，对外入口）：执行建视图语句里的查询（与线上同一份 SQL 文件），核对
#   ① 不放大行数（列定义 / 维表关联都是一对一）② 订单视图按 report_column_name 汇总 = 明细按列定义归列；余额视图流入 / 流出 = 按方向汇总
#   ③ 名称取最近一个 READY 分区（STALE、更早的分区都不取）④ 列与字典一致
import glob as _glob
from supplement.fin_report import REPORT_COLS as _RC, T as _T
_col = {(r[0], r[4]): r[2] for r in _RC if r[3] == 'PERIOD'}
# 样例明细来自原型数据，只带报表用到的列；字典里有、样例没有的列（如 payee_type）补成空列，让视图能按线上结构执行（只影响该列取值，不影响行数与金额核对）
for _tb, _dn in (('dwd.dwd_fin_merchant_order_fund_r_di', 'dwd.dwd_fin_merchant_order_fund_di'), ('dwd.dwd_fin_fund_flow_r_di', 'dwd.dwd_fin_balance_detail_di')):
    _have = {r[0] for r in con.execute(f'DESCRIBE {_tb}').fetchall()}
    for _f in next(x['fields'] for x in _T if x['name'] == _dn):
        if _f[0] not in _have:
            _ty = 'DOUBLE' if _f[1].startswith('DECIMAL') else 'BIGINT' if _f[1] in ('BIGINT', 'INT') else 'VARCHAR'
            con.execute(f'ALTER TABLE {_tb} ADD COLUMN {_f[0]} {_ty}')
            stat['view_fixture_null_cols'] += 1
for _vf in sorted(_glob.glob(os.path.join(H, '../../../sql/starrocks/ads_view_fin_*.sql'))):
    _v = os.path.basename(_vf)[:-4]
    _body = re.search(r'\nAS\n(.*?);', open(_vf, encoding='utf-8').read(), re.S).group(1)
    _rows = run(f'SELECT * FROM (\n{_body}\n) v WHERE merchant_tenant_id = {MID}')
    _want = [f[0] for f in next(x['fields'] for x in _T if x['name'] == f'ads.{_v}')]
    _bad = []
    if list(_rows[0].keys()) != _want:
        _bad.append(f'列与字典不一致：{list(_rows[0].keys())}')
    if _v == 'ads_view_fin_balance_detail_r_di':
        _src = [f for f in flow if f['report_code'] is not None]
        if len(_rows) != len(_src):
            _bad.append(f'行数 {len(_rows)} ≠ 资金流水 {len(_src)}')
        for _k, _sg in (('balance_in_amt', 1), ('balance_out_amt', -1)):
            _a, _b = sum(num(r[_k]) for r in _rows), sum(_sg * f['change_amt'] for f in _src if _sg * f['change_amt'] > 0)
            if abs(_a - _b) > .01:
                _bad.append(f'{_k} {_a} ≠ {_b}')
    else:
        _rc = re.search(r"f\.report_code = '(\w+)'", _body).group(1)
        _src = [x for x in dwd if x['report_code'] == _rc]
        if len(_rows) != len(_src):
            _bad.append(f'行数 {len(_rows)} ≠ 明细 {len(_src)}')
        _g1, _g2 = collections.Counter(), collections.Counter()
        for r in _rows:
            _g1[r['report_column_name']] += num(r['balance_effect_amt'])
        for x in _src:
            _g2[_col[(_rc, x['measure_code'])]] += num(x['balance_effect_amt'])
        if any(abs(_g1[k] - _g2[k]) > .01 for k in set(_g1) | set(_g2)):
            _bad.append(f'按列汇总 {dict(_g1)} ≠ {dict(_g2)}')
        if any(r.get('spu_name') == '错误名称' for r in _rows) or any(str(r.get('payer_tenant_name') or r.get('payee_tenant_name') or '') == '旧名称' for r in _rows):
            _bad.append('名称没取最近就绪分区')
    stat['view_ok' if not _bad else 'view_bad'] += 1
    if _bad:
        res['报表视图'].append(f'{_v}: ' + '；'.join(_bad))
stat['x_reports'] = len(X_OUT)
stat['col_rows'] = COLROWS   # 从列定义表查到的列定义行（各报表元数据合计）
stat['skip_price_dim_cases'] = len(SKIP_PRICE)
for k, v in sorted(PREP_N.items()):
    stat['prep_' + k.replace(',', '_')] = v   # 前置查询实际执行次数
json.dump(res, open(os.path.join(OUT, 'result.json'), 'w'), ensure_ascii=False, indent=1)
print(dict(stat))
for k, v in res.items():
    print(f'== {k}：{len(v)}')
    for x in v[:6]:
        print('   ', x)
