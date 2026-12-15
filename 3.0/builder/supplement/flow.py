"""数据流收敛（生成后统一处理）。

三条规则（checks 里同样校验）：
  1. 无环：任何表不能经由别的表再读回自己（同表读昨日分区做累计不算）。
  2. 只读下层：ODS → DIM → DWD → DWS → ADS，不回读上层。
  3. 同层最多一跳：同层只能读本层的「基础表」（基础表 = 不读同层任何表，只读 ODS / DIM / 下层）。
     实时表读离线表（离线 T+1 定版、维表查询）不算同层跳。

改法：被同层多张表引用的「枢纽表」（票、支付、冻结、权益、退款票、退款支付）改为直接从 ODS 取它需要的子单 / 聚合单属性，
自己成为基础表；其余表读它们只算一跳。DIM 里商户名、SKU 属性直接取 ODS；DWS 累计表、商户日汇总直接读基础 DWS / DWD。
"""
import re
from supplement import rtname

W = "travel_date >= DATE_FORMAT(DATE_SUB(TO_DATE('${bizdate}', 'yyyyMMdd'), 400), 'yyyyMMdd')"
B = "'${bizdate}'"


def _span(s, name):
    """CTE「name AS (...)」的起止位置（跳过注释与字符串里的括号）"""
    m = re.search(r'(?m)(?:^|WITH\s+)\s*' + re.escape(name) + r' AS \(', s)
    if not m:
        return None
    i = s.index('(', m.end() - 1)
    d, j = 0, i
    while True:
        c = s[j]
        if s.startswith('--', j):
            j = s.index('\n', j)
            continue
        if c == "'":
            j = s.index("'", j + 1) + 1
            continue
        if c == '(':
            d += 1
        elif c == ')':
            d -= 1
            if d == 0:
                return i, j
        j += 1


TOUCHED = set()


def cte(etl, t, name, body, why):
    TOUCHED.add(t)
    s = etl[t]['sql']
    sp = _span(s, name)
    assert sp, (t, name)
    i, j = sp
    ln = s.rfind('\n', 0, i) + 1
    head = s[ln:i + 1].split('--')[0].rstrip()
    etl[t]['sql'] = s[:ln] + f'{head}   -- {why}\n' + body.strip('\n') + '\n' + s[j:]


def sub(etl, t, a, b, n=1):
    TOUCHED.add(t)
    s = etl[t]['sql']
    assert s.count(a) == n, (t, a[:60], s.count(a))
    etl[t]['sql'] = s.replace(a, b)


def latest(tbl, cols, where=W, extra=''):
    """业务库增量表：按主键取最新一条（剔除已删除）"""
    return (f"SELECT {', '.join(cols)}, binlog_op_type, ROW_NUMBER() OVER (PARTITION BY id ORDER BY binlog_time DESC) AS rn\n"
            f"        FROM ods.{tbl} WHERE {where}{extra}")


def tk_ods(cols, main, key='ticket_no'):
    """票 → 子单属性：直接取 ODS 票 + 子单（近 400 天、按主键取最新），只查当日用到的票"""
    exp = {'ticket_no': 't.ticket_no', 'order_no': 't.order_no', 'order_group_no': 'o.order_group_no',
           'seller_tenant_id': 'o.seller_tenant_id', 'sku_id': 'o.sku_id',
           'play_date': "GET_JSON_OBJECT(o.sale_dims, '$.date') AS play_date"}
    sel = ', '.join(exp[c] for c in cols)
    return f"""  SELECT {sel}
  FROM (
        {latest('ods_ord_ticket_di', ['ticket_no', 'order_no'], extra=f' AND ticket_no IN (SELECT {key} FROM {main})')}
  ) t
  JOIN (
        {latest('ods_ord_order_di', ['order_no'] + [c if c != 'play_date' else 'sale_dims' for c in cols if c in ('order_group_no', 'seller_tenant_id', 'sku_id', 'play_date')])}
  ) o ON o.order_no = t.order_no AND o.rn = 1 AND o.binlog_op_type <> 'D'
  WHERE t.rn = 1 AND t.binlog_op_type <> 'D'"""


TK_WHY = '票 → 子单属性直接取 ODS（近 400 天按主键取最新），不再经由 DWD 票明细'


def apply(etl):
    msgs = []
    # ---------------- DWD 枢纽表改为基础表 ----------------
    # 票明细：子单属性直接取 ODS 子单 / 聚合单；首次核销时间直接取 ODS 核销记录（断开 票 ⇄ 核销 的循环）
    cte(etl, 'dwd_ord_ticket_di', 'order_dtl', f"""  SELECT o.order_no, o.order_group_no, o.seller_tenant_id, o.sku_id, s.spu_id,
         ROUND(o.unit_price / 100, 6) AS unit_price_amt,
         GET_JSON_OBJECT(o.sale_dims, '$.date') AS play_date,
         g.channel_id, g.buyer_customer_id
  FROM (
        {latest('ods_ord_order_di', ['order_no', 'order_group_no', 'seller_tenant_id', 'sku_id', 'unit_price', 'sale_dims'], extra=' AND order_no IN (SELECT order_no FROM ticket_latest)')}
  ) o
  LEFT JOIN (
        {latest('ods_ord_order_group_di', ['order_group_no', 'channel_id', 'buyer_customer_id'])}
  ) g ON g.order_group_no = o.order_group_no AND g.rn = 1 AND g.binlog_op_type <> 'D'
  LEFT JOIN (SELECT sku_id, spu_id FROM dim.dim_prd_sku_zip WHERE travel_date = {B} AND end_date = '9999-12-31') s
    ON s.sku_id = o.sku_id
  WHERE o.rn = 1 AND o.binlog_op_type <> 'D'""", '子单属性直接取 ODS 子单 + 聚合单（近 400 天按主键取最新），不再经由 DWD 子单明细')
    cte(etl, 'dwd_ord_ticket_di', 'verify_dtl', f"""  SELECT ticket_no, MIN(create_time) AS first_verify_time
  FROM ods.ods_ord_verify_record_di
  WHERE {W}
    AND verify_result = 'SUCCESS' AND binlog_op_type <> 'D'
  GROUP BY ticket_no""", '首次核销时间直接取 ODS 核销记录（断开 票 → 核销 → 票 的循环）')

    # 支付明细：卖家取 ODS 聚合单，SKU 取 ODS 票 + 子单；顺手修正本级利润的运算优先级
    cte(etl, 'dwd_fin_payment_di', 'order_group_dtl', f"""  SELECT order_group_no, MAX(seller_tenant_id) AS seller_tenant_id
  FROM ods.ods_ord_order_group_di
  WHERE {W}
    AND binlog_op_type <> 'D' AND order_group_no IN (SELECT order_group_no FROM payment_record_latest)
  GROUP BY order_group_no""", '卖家直接取 ODS 聚合单（近 400 天），不再经由 DWD 聚合单')
    cte(etl, 'dwd_fin_payment_di', 'ticket_dtl', tk_ods(['ticket_no', 'sku_id'], 'payment_record_latest'), TK_WHY)
    sub(etl, 'dwd_fin_payment_di', 'ROUND(payment_record_latest.amount - payment_record_latest.settle_amount /100, 6)',
        'ROUND((payment_record_latest.amount - payment_record_latest.settle_amount) / 100, 6)')
    sub(etl, 'dwd_fin_payment_r_di', 'ROUND(a.amount - a.settle_amount /100, 6)', 'ROUND((a.amount - a.settle_amount) / 100, 6)')
    # 冻结明细、权益明细：票属性直接取 ODS
    cte(etl, 'dwd_fin_frozen_di', 'ticket_dtl', tk_ods(['ticket_no', 'sku_id'], 'frozen_record_latest'), TK_WHY)
    cte(etl, 'dwd_ord_entitlement_di', 'ticket_dtl', tk_ods(['ticket_no', 'order_no', 'seller_tenant_id', 'sku_id'], 'entitlement_latest'), TK_WHY)
    # 退款支付：原支付的聚合单 / 方向 / 方式直接取 ODS 支付记录
    cte(etl, 'dwd_fin_refund_payment_di', 'payment_dtl', f"""  SELECT payment_no, MAX(order_group_no) AS order_group_no,
         MAX(pay_direction) AS pay_direction_type, MAX(pay_method) AS pay_method_type
  FROM ods.ods_fin_payment_record_di
  WHERE {W}
    AND binlog_op_type <> 'D' AND payment_no IN (SELECT payment_no FROM refund_detail_latest)
  GROUP BY payment_no""", '原支付记录直接取 ODS（近 400 天），不再经由 DWD 支付明细')
    # 退款票：票属性、退款前票状态、退款完成时间都直接取 ODS
    cte(etl, 'dwd_ord_refund_ticket_di', 'ticket', tk_ods(['ticket_no', 'seller_tenant_id', 'sku_id', 'play_date'], 'it'), TK_WHY)
    cte(etl, 'dwd_ord_refund_ticket_di', 'st', f"""    SELECT it.refund_no, it.ticket_no, MAX_BY(l.ticket_status, l.binlog_time) AS before_status
    FROM it
    JOIN (SELECT ticket_no, ticket_status, binlog_time FROM ods.ods_ord_ticket_di
          WHERE {W} AND binlog_op_type <> 'D') l
      ON l.ticket_no = it.ticket_no AND l.binlog_time < it.create_time
    GROUP BY it.refund_no, it.ticket_no""", '退款申请前最后一次票状态：直接取 ODS 票的变更记录')
    cte(etl, 'dwd_ord_refund_ticket_di', 'fin', f"""    SELECT refund_no, MAX(binlog_time) AS finish_time
    FROM ods.ods_ord_refund_order_di
    WHERE travel_date = {B} AND refund_status = 'COMPLETED' AND binlog_op_type <> 'D'
    GROUP BY refund_no""", '退款完成时间：直接取 ODS 退款单变为 COMPLETED 的时间')

    # ---------------- DWD 一跳：读枢纽表以外的同层表改读 ODS ----------------
    cte(etl, 'dwd_ord_verify_di', 'binding_cnt', f"""  SELECT ticket_no AS b_ticket_no, entitlement_no AS b_ent_no,
         MAX(IF(binding_type = 'OPEN' OR COALESCE(CAST(person_id AS STRING), '') = '', 1, 0)) AS b_open,
         COUNT(DISTINCT IF(COALESCE(CAST(person_id AS STRING), '') <> '', person_id, NULL)) AS b_person_qty
  FROM (
        {latest('ods_ord_person_entitlement_binding_di', ['ticket_no', 'entitlement_no', 'binding_type', 'person_id'])}
  ) b
  WHERE rn = 1 AND binlog_op_type <> 'D'
  GROUP BY ticket_no, entitlement_no""", '每张票每个权益的绑定人数：直接取 ODS 人-权益绑定')
    cte(etl, 'dwd_fin_resource_batch_di', 'purchase_flow', f"""  SELECT flow_no, MAX(related_no) AS related_no
  FROM ods.ods_fin_fund_flow_di
  WHERE {W}
    AND flow_type = 'RESOURCE' AND binlog_op_type <> 'D'
  GROUP BY flow_no""", '购买流水 → 订购单号：直接取 ODS 资金流水')

    # ---------------- DIM：只读 ODS 与码表 ----------------
    for t in ('dim_prd_spu_zip', 'dim_prd_sku_zip', 'dim_fin_account_df'):
        cte(etl, t, 'tenant_cur', f"""  SELECT id AS tenant_id, tenant_name
  FROM ods.ods_sup_tenant_df
  WHERE travel_date = {B}""", '商户名称直接取 ODS 租户快照')
    for n, code in (('sku_attr_max', 'REAL_NAME'), ('sku_attr_max_2', 'REFUND_POLICY')):
        cte(etl, 'dim_prd_sku_zip', n, f"""  SELECT sku_id, MAX(attribute_value) AS v
  FROM ods.ods_prd_sku_meta_value_df
  WHERE travel_date = {B} AND attribute_code = '{code}'
  GROUP BY sku_id""", f'SKU 属性 {code} 直接取 ODS 票属性值')

    # ---------------- DWS：累计表、商户日汇总只读基础表 ----------------
    # 子单明细按变更日分区：同一子单在每个有变化的日分区各一行。按支付日期筛选，多分区时按子单取最新一行再汇总（否则金额重复累加）
    pay = lambda where, pday, q, a: f"""    SELECT buyer_customer_id, seller_tenant_id,
           COUNT(order_no) AS {q},
           SUM(unit_price_amt * buy_ticket_qty) AS {a}
    FROM (SELECT order_no, buyer_customer_id, seller_tenant_id, unit_price_amt, buy_ticket_qty,
                 ROW_NUMBER() OVER (PARTITION BY order_no ORDER BY travel_date DESC) AS rn   -- 同一子单取最新分区
          FROM dwd.dwd_ord_order_di
          WHERE {where} AND {pday} AND buyer_customer_id IS NOT NULL) o
    WHERE rn = 1
    GROUP BY buyer_customer_id, seller_tenant_id"""
    cte(etl, 'dws_cus_customer_lifetime_df', 'today',
        pay(f'travel_date = {B}', f"DATE_FORMAT(pay_time, 'yyyyMMdd') = {B}", 'pay_order_qty', 'pay_amt'),
        '今日支付：支付时间在今日的子单（当日分区里还有今天只改了别的字段的旧单，按支付日期过滤）')
    d30 = f"DATE_FORMAT(DATE_SUB(TO_DATE('${{bizdate}}', 'yyyyMMdd'), 29), 'yyyyMMdd')"
    cte(etl, 'dws_cus_customer_lifetime_df', 'd30',
        pay(f"travel_date BETWEEN {d30} AND {B}", f"DATE_FORMAT(pay_time, 'yyyyMMdd') BETWEEN {d30} AND {B}", 'pay_order_30d_qty', 'pay_30d_amt'),
        '近 30 天（含今日）支付的子单：支付日一定有变更，扫近 30 个分区即可覆盖；按子单去重')
    sub(etl, 'dws_sup_tenant_trade_di', 'SUM(pay_order_group_qty) AS pay_order_group_qty', 'MAX(g.pay_order_group_qty) AS pay_order_group_qty')
    s = etl['dws_sup_tenant_trade_di']['sql']
    i = s.index('FROM dws.dws_ord_tenant_sku_channel_trade_di s')
    j = s.index('\n', i)
    etl['dws_sup_tenant_trade_di']['sql'] = s[:i] + (
        f"FROM dws.dws_ord_tenant_order_di s   -- 直接读基础汇总「商户×订单」，不再经由「商户×SKU×渠道」\n"
        f"  LEFT JOIN (SELECT seller_tenant_id AS g_tenant_id, COUNT(DISTINCT CASE WHEN pay_status = 'PAID' THEN order_group_no END) AS pay_order_group_qty\n"
        f"             FROM dwd.dwd_ord_order_group_di WHERE travel_date = {B} GROUP BY seller_tenant_id) g ON g.g_tenant_id = s.seller_tenant_id") + s[j:]
    cte(etl, 'dws_sup_tenant_lifetime_df', 'today', f"""    SELECT seller_tenant_id, SUM(pay_amt) AS pay_amt
    FROM dws.dws_ord_tenant_order_di WHERE travel_date = {B}
    GROUP BY seller_tenant_id HAVING SUM(pay_amt) > 0""", '今日支付：直接读基础汇总「商户×订单」')
    cte(etl, 'dws_sup_tenant_lifetime_df', 'd30', f"""    SELECT seller_tenant_id, SUM(pay_amt) AS pay_30d_amt,
           COUNT(DISTINCT IF(pay_amt > 0, travel_date, NULL)) AS active_day_30d_qty
    FROM dws.dws_ord_tenant_order_di
    WHERE travel_date BETWEEN DATE_FORMAT(DATE_SUB(TO_DATE('${{bizdate}}', 'yyyyMMdd'), 29), 'yyyyMMdd') AND {B}
    GROUP BY seller_tenant_id""", '近 30 天：直接读基础汇总「商户×订单」')
    msgs.append('数据流收敛：票 / 支付 / 冻结 / 权益 / 退款票 / 退款支付改为基础表，核销、资源批次、3 张 DIM、3 张 DWS 改读基础表')
    return msgs


# ---------------------------------------------------------------- 血缘以 SQL 为准 + 规则校验
FIELD_UP = {('dwd_ord_refund_ticket_di', 'before_ticket_status'): 'ods.ods_ord_ticket_di.ticket_status'}
ORD = {'ODS': 0, 'DIM': 1, 'DWD': 2, 'DWS': 3, 'ADS': 4}


def is_view(t):
    """视图（逻辑视图 / 物化视图）：表名在层前缀后带 view_，如 ads_view_ord_realtime_flow_r_min"""
    return bool(re.match(r'^(?:\w+\.)?(?:ods|dwd|dws|dim|ads)_view_', t))


def refs(sql, names):
    s = re.sub(r'--[^\n]*|/\*.*?\*/', '', sql or '', flags=re.S)
    out = set()
    for m in re.findall(r'(?:FROM|JOIN|\bTABLE)\s+([\w.]+)', s, re.I):   # TABLE：Flink 窗口 TABLE(TUMBLE(TABLE dwd.x, …))
        m = m.split('.')[-1]
        v = re.fullmatch(r'dim_view_(\w+)_cur_df', m)   # StarRocks「最新就绪版本」视图（Flink lookup 用）= 读它的底表（_df 或拉链 _zip）
        if v:
            m = next((f'dim_{v.group(1)}_{x}' for x in ('df', 'zip') if f'dim_{v.group(1)}_{x}' in names), m)
        out.add(m)
    return out & names


def lineage(data, etl, field_up=None):
    """表清单「上游表 / 下游表」按加工逻辑实际读的表重算；字段「上游字段」里已不再读的表沿原链路追到现在读的表；校验三条规则"""
    T, F = data['表清单'], data['字段清单']
    ti = {c: i for i, c in enumerate(T['cols'])}
    fi = {c: i for i, c in enumerate(F['cols'])}
    sn = lambda x: str(x).split('.', 1)[-1]
    lay = {sn(r[ti['表名（库.表）']]): str(r[ti['分层']]) for r in T['rows']}
    base = lambda t: lay[t].replace('（实时）', '')
    names = set(lay)
    field_up = FIELD_UP if field_up is None else field_up
    # 只认 SQL 实际读的表（同步配置 di 不算加工逻辑，ODS 的上游保留字典里的业务库表）
    up = {t: sorted(refs(e['sql'], names) - {t}) for t, e in etl.items() if e.get('sql') and e.get('kind') != 'di' and t in names}
    key = lambda x: (ORD.get(base(x), 9), rtname.is_rt(x), x)
    down = {t: set() for t in names}
    for t, us in up.items():
        for u in us:
            down[u].add(t)
    for r in T['rows']:
        t = sn(r[ti['表名（库.表）']])
        if t in up:
            r[ti['上游表']] = '、'.join(sorted(up[t], key=key))
        st = [x.strip() for x in re.split(r'[+、，,]', str(r[ti['来源']] or '')) if x.strip()]
        stale = st and all(sn(x) in names for x in st) and not all(sn(x) in up.get(t, ()) for x in st)   # 来源写的是表名，但有表 SQL 已不读
        if (t in TOUCHED or stale) and up.get(t):
            src = ' + '.join(sorted(up[t], key=key))
            if re.fullmatch(r'[\w\s+、，,（）()]*', str(r[ti['来源']] or '')):
                r[ti['来源']] = src
            etl[t]['sql'] = re.sub(r'(?m)^-- 来源：.*$', '-- 来源：' + src, etl[t]['sql'], count=1)
        if up.get(t):                                    # 脚本生成的表（不读表）保留原注释
            etl[t]['sql'] = re.sub(r'(?m)^-- 上游：.*$', '-- 上游：' + '、'.join(sorted(up[t], key=key)), etl[t]['sql'], count=1)
        if base(t) in ORD:                                   # 业务库表的下游（ODS 同步）不在 SQL 里，保留
            r[ti['下游表']] = '、'.join(sorted(down[t], key=key))
    # 字段级：上游字段指向的表若已不读，沿那张表同名字段的上游继续追，直到追到本表现在读的表
    rows = collections.defaultdict(dict)
    for r in F['rows']:
        rows[sn(r[fi['表名（库.表）']])][r[fi['字段名']]] = r
    tok = re.compile(r'\b(?:(ods|dim|dwd|dws|ads)\.)?((?:ods|dim|dwd|dws|ads)_\w+)\.(\w+)')
    nfix = 0
    for t, us in up.items():
        ok = set(us) | {t}
        for f, r in rows[t].items():
            u = str(r[fi['上游字段']] or '')
            if not u or all(m.group(2) in ok or m.group(2) not in names for m in tok.finditer(u)):
                continue
            def trace(tb, col, d=0):
                # 实时表优先追到同名实时表（x_di → x_r_di），不落到离线底数上
                sib = rtname.realtime(tb) if re.search(r'_d[if]$', tb) else tb
                if rtname.is_rt(t) and sib not in (tb, t) and sib in ok and col in rows.get(sib, {}):
                    return [(sib, col)]
                if tb in ok or d > 5:
                    return [(tb, col)] if tb in ok else []
                src = rows.get(tb, {}).get(col)
                out = []
                for m in tok.finditer(str(src[fi['上游字段']] or '')) if src else []:
                    out += trace(m.group(2), m.group(3), d + 1)
                return out
            new = []
            for m in tok.finditer(u):
                new += [(m.group(2), m.group(3))] if m.group(2) in ok or m.group(2) not in names else trace(m.group(2), m.group(3))
            new = list(dict.fromkeys(new))
            if new:
                r[fi['上游字段']] = '、'.join(f'{x.split("_", 1)[0]}.{x}.{c}' for x, c in new)
                p = str(r[fi['加工 / 来源']] or '')
                for m in ([] if p.startswith('同 ') else list(tok.finditer(p))):   # 「同 离线表.字段」是口径说明，不改写
                    if m.group(2) in names and m.group(2) not in ok and len(new) == 1:
                        p = p.replace(m.group(0), f'{new[0][0]}.{new[0][1]}')
                r[fi['加工 / 来源']] = p
                nfix += 1
    for (t, f), u in field_up.items():
        rows[t][f][fi['上游字段']] = u
    # 调度：等待（上游）= 加工逻辑实际读的表的质检节点；步骤按依赖重排
    W = data.get('调度工作流')
    added = []
    if W:
        wi = {c: i for i, c in enumerate(W['cols'])}
        tokens = lambda v: [x for x in re.split(r'[、,，\s]+', str(v or '')) if x]
        # 有加工逻辑却没排进调度的离线表（如粒度阶梯新增的「商户×订单」）：补任务 + 质检节点
        have = {r[wi['节点']] for r in W['rows']}
        cn = {sn(r[ti['表名（库.表）']]): r[ti['表中文名']] for r in T['rows']}
        for t in sorted(up, key=key):
            if t in have or rtname.is_rt(t) or is_view(t) or base(t) == 'ODS':   # 实时作业另排；视图不落数据、不调度
                continue
            new = [''] * len(W['cols'])
            for k, v in (('工作流', '日调度'), ('步骤', 0), ('节点', t), ('类型', '任务'), ('说明', cn.get(t, '')), ('分层', base(t)),
                         ('规则数', 0), ('执行 / 说明', etl[t].get('path', ''))):
                new[wi[k]] = v
            dq = [''] * len(W['cols'])
            for k, v in (('工作流', '日调度'), ('步骤', 0), ('节点', 'dq.' + t), ('类型', '质检'), ('说明', f"{cn.get(t, '')} 质检"),
                         ('分层', base(t)), ('失败处理', '阻断'), ('规则数', 0), ('等待（上游）', t)):
                dq[wi[k]] = v
            W['rows'] += [new, dq]
            added.append(t)
        for wf in dict.fromkeys(r[wi['工作流']] for r in W['rows']):
            if wf == '实时作业':
                continue
            R = [r for r in W['rows'] if r[wi['工作流']] == wf]
            nodes = {r[wi['节点']] for r in R}
            for r in R:
                t = r[wi['节点']]
                if r[wi['类型']] == '任务' and t in up and up[t]:
                    w = ['dq.' + u for u in sorted(up[t], key=key) if 'dq.' + u in nodes]
                    old = [x for x in tokens(r[wi['等待（上游）']]) if not x.startswith('dq.')]
                    r[wi['等待（上游）']] = '、'.join(old + w) or ''
                    p1 = [x for x in tokens(r[wi['依赖上一周期（T-1）']]) if x.split('.')[-1] in set(up[t]) | {t}]
                    r[wi['依赖上一周期（T-1）']] = '、'.join(p1) or ''
            end = next((r for r in R if r[wi['类型']] == '结束'), None)
            if end:
                waited = {x for r in R if r is not end for x in tokens(r[wi['等待（上游）']])}
                end[wi['等待（上游）']] = '、'.join(sorted(r[wi['节点']] for r in R if r is not end and r[wi['节点']] not in waited and r[wi['类型']] != '开始')) or ''
            step = {}
            for _ in range(len(R) + 1):
                for r in R:
                    ws = [step.get(x, 0) for x in tokens(r[wi['等待（上游）']]) if x in nodes]
                    step[r[wi['节点']]] = (max(ws) if ws else 0) + 1
            for r in R:
                r[wi['步骤']] = step[r[wi['节点']]]
        order = {wf: i for i, wf in enumerate(dict.fromkeys(r[wi['工作流']] for r in W['rows']))}
        W['rows'].sort(key=lambda r: (order[r[wi['工作流']]], r[wi['步骤']] if r[wi['工作流']] != '实时作业' else 0))
    # 规则校验
    same = lambda t: [b for b in up.get(t, []) if base(b) == base(t) and not (rtname.is_rt(t) and not rtname.is_rt(b))]
    back = [(b, t) for t in up for b in up[t] if ORD.get(base(b), 9) > ORD.get(base(t), 9)]
    hop2 = [(b, t) for t in up for b in same(t) if same(b)]
    idx, low, st, on, cyc, c = {}, {}, [], set(), [], [0]

    def scc(v):
        idx[v] = low[v] = c[0]; c[0] += 1; st.append(v); on.add(v)
        for w in up.get(v, []):
            if w not in idx:
                scc(w); low[v] = min(low[v], low[w])
            elif w in on:
                low[v] = min(low[v], idx[w])
        if low[v] == idx[v]:
            comp = []
            while True:
                w = st.pop(); on.discard(w); comp.append(w)
                if w == v:
                    break
            if len(comp) > 1:
                cyc.append(comp)
    for v in up:
        if v not in idx:
            scc(v)
    memo = {}

    def dep(t):
        if t not in memo:
            memo[t] = max([dep(u) + 1 for u in up.get(t, [])] + [0])
        return memo[t]
    depth = max(dep(t) for t in up) if not cyc else -1
    rep = {'sched_added': added, 'cycles': cyc, 'backward': back, 'hop2': hop2, 'depth': depth, 'fields': nfix,
           'same': sum(len(same(t)) for t in up)}
    assert not cyc and not back and not hop2, rep
    return rep


import collections  # noqa: E402
