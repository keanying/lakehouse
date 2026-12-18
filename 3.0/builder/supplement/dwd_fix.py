"""明细层逻辑修正（3.0）：变更日增量明细的关联与时间字段。

DWD *_di 按变更日分区：同一主键在每个有变化的分区各有一行。自动生成的 SQL 有两类问题：
1. 子单关联聚合单只关联「当日增量」：聚合单今天没变（多数情况：只是子单状态在变），买家、渠道、对接端等 8 个字段全是空；
2. 支付 / 取消时间取「最新一条状态 = PAID / CANCELLED 的 binlog 时间」：核销 / 退款后状态不再是 PAID，支付时间丢失；
   当天只改了别的字段，支付时间又被记成当天。
另外字典要求个人敏感信息（姓名、手机号、证件号）不进 DWD：明细里只留哈希（关联去重用）和掩码姓名。
"""
import re

B = "'${bizdate}'"
W400 = "travel_date >= DATE_FORMAT(DATE_SUB(TO_DATE('${bizdate}', 'yyyyMMdd'), 400), 'yyyyMMdd')"
PAID_SET = "('PAID', 'PARTIALLY_VERIFIED', 'FULLY_VERIFIED', 'REFUNDED')"


def _sub(s, old, new, name):
    assert old in s, f'dwd_fix: {name} 找不到待替换片段：{old[:60]}'
    return s.replace(old, new, 1)


def _order(etl):
    e = etl['dwd_ord_order_di']
    s = e['sql']
    i, j = s.index('order_group_rn AS ('), s.index('channel_dim AS (')
    s = s[:i] + f"""order_evt AS (                                                                    -- 子单当日状态事件：当日第一次变为已支付 / 已取消的时间
  SELECT id,
         MIN(CASE WHEN order_status = 'PAID' THEN binlog_time END)      AS paid_time,
         MIN(CASE WHEN order_status = 'CANCELLED' THEN binlog_time END) AS cancelled_time
  FROM order_rn
  GROUP BY id
),
order_group_latest AS (                                                           -- 聚合单最新版本：读聚合单明细近 400 天、每单取最新分区
  -- 聚合单今天没变时也要带出买家 / 渠道 / 对接端（原来只关联聚合单当日增量，这些字段大多为空）；只取今天有变化的子单所属聚合单
  SELECT order_group_no, channel_id, app_code AS app_id, app_ref_code AS app_ref, operator_type, operator_id,
         buyer_type, buyer_customer_id, currency_code AS currency, first_pay_time
  FROM (SELECT g.*, ROW_NUMBER() OVER (PARTITION BY order_group_no ORDER BY travel_date DESC) AS rn
        FROM dwd.dwd_ord_order_group_di g
        WHERE {W400}
          AND order_group_no IN (SELECT order_group_no FROM order_latest)) x
  WHERE rn = 1
),
""" + s[j:]
    s = re.sub(r"CASE WHEN order_latest\.order_status = 'PAID' THEN order_latest\.binlog_time END AS pay_time,[^\n]*",
               f"CASE WHEN order_latest.order_status IN {PAID_SET}                      -- 支付成功时间：已支付过（含核销、退款后）才有值\n"
               "       THEN COALESCE(order_evt.paid_time, order_group_latest.first_pay_time) END AS pay_time,  -- 当日变为已支付取当日时间，否则取聚合单首次支付时间",
               s, count=1)
    s = re.sub(r"CASE WHEN order_latest\.order_status = 'CANCELLED' THEN order_latest\.binlog_time END AS cancel_time,[^\n]*",
               "CASE WHEN order_latest.order_status = 'CANCELLED'\n"
               "       THEN COALESCE(order_evt.cancelled_time, order_latest.update_time) END AS cancel_time,  -- 取消时间：当日取消取当日事件时间，否则沿用最近更新时间（取消是终态）",
               s, count=1)
    assert 'order_evt.paid_time' in s and 'order_evt.cancelled_time' in s, 'dwd_fix: 支付 / 取消时间未替换'
    s = _sub(s, "FROM order_latest\nLEFT JOIN order_group_latest",
             "FROM order_latest\nLEFT JOIN order_evt ON order_evt.id = order_latest.id                          -- 当日状态事件\nLEFT JOIN order_group_latest",
             'dwd_ord_order_di')
    e['sql'] = s


# 敏感字段：(表, 原字段, 新字段, 表达式模板, 注释)
PII = [
    ('dwd_ord_ticket_person_di', 'person_name', 'person_name_mask', "CONCAT(SUBSTR({x}, 1, 1), '**')", '姓名掩码（只留姓，其余 **；明文不入仓）'),
    ('dwd_ord_ticket_person_di', 'cert_no', 'cert_hash', "SHA2(UPPER(TRIM({x})), 256)", '证件号哈希（SHA-256，同一证件同一值，用于游客去重；明文不入仓，客源地 / 年龄 / 性别已在本表解析）'),
    ('dwd_ord_ticket_person_di', 'phone_no', 'phone_hash', "SHA2(TRIM({x}), 256)", '手机号哈希（SHA-256；明文不入仓）'),
    ('dwd_ord_order_group_di', 'contact_name', 'contact_name_mask', "CONCAT(SUBSTR({x}, 1, 1), '**')", '联系人姓名掩码（只留姓；明文不入仓）'),
    ('dwd_ord_order_group_di', 'contact_phone_no', 'contact_phone_hash', "SHA2(TRIM({x}), 256)", '联系人手机号哈希（SHA-256；明文不入仓）'),
    ('dwd_ord_order_group_di', 'contact_cert_no', 'contact_cert_hash', "SHA2(UPPER(TRIM({x})), 256)", '联系人证件号哈希（SHA-256；明文不入仓）'),
]


def _pii(etl):
    done = []
    for t, old, new, tpl, cm in PII:
        if t not in etl:
            continue
        s = etl[t]['sql']
        m = re.search(r'^(\s*)(\w+\.\w+)(\s+)AS ' + old + r'\b,?([^\n]*)$', s, re.M)
        assert m, f'dwd_fix: {t}.{old} 未找到'
        comma = ',' if m.group(0).rstrip().split('--')[0].rstrip().endswith(',') else ''
        line = f"{m.group(1)}{tpl.format(x=m.group(2))} AS {new}{comma}  -- {cm}"
        s = s[:m.start()] + line + s[m.end():]
        etl[t]['sql'] = s
        done.append(f'{t}.{old}→{new}')
    return done


# 会变状态的明细（变更日增量）：累计口径读全部分区时，同一主键只能取最新一行
MUTABLE = {'dwd_ord_order_di': 'order_id', 'dwd_ord_ticket_di': 'ticket_id', 'dwd_ord_ticket_person_di': 'person_id',
           'dwd_ord_verify_di': 'verify_id', 'dwd_opr_package_subscription_di': 'subscription_id',
           'dwd_ord_ticket_credential_di': 'credential_id'}


def _cumulative(etl):
    """FROM dwd.X s ... WHERE s.travel_date <= bizdate（累计口径）→ 先按主键取最新分区，否则改过 N 次的单据被算 N 次、旧状态也被计入"""
    fixed = []
    pat = re.compile(r"FROM dwd\.(" + '|'.join(MUTABLE) + r") s\b([^\n]*)\n(\s*)WHERE s\.travel_date <= '\$\{bizdate\}'")
    for k, e in etl.items():
        if not k.startswith(('dws_', 'ads_')):
            continue
        s = e['sql']

        def rep(m):
            t, pk, ind = m.group(1), MUTABLE[m.group(1)], m.group(3)
            return (f"FROM (SELECT * FROM (SELECT d.*, ROW_NUMBER() OVER (PARTITION BY {pk} ORDER BY travel_date DESC) AS rn_latest\n"
                    f"{ind}              FROM dwd.{t} d WHERE travel_date <= {B}) d0\n"
                    f"{ind}      WHERE rn_latest = 1) s{m.group(2)}｜按主键取最新分区（变更日增量，同一单据多次变更只算一次）\n"
                    f"{ind}WHERE s.travel_date <= {B}")
        s2, n = pat.subn(rep, s)
        if n:
            e['sql'] = s2
            fixed.append(k)
    return fixed


def _paid_today(etl):
    """读子单明细当日分区算「当日支付」：当日分区里还有今天只发生核销 / 改签等变化的旧单，支付条件改为支付日期 = 统计日"""
    fixed = []
    for k, e in etl.items():
        if not k.startswith('dws_'):
            continue
        s = e['sql']
        out, pos = [], 0
        for m in re.finditer(r'FROM dwd\.dwd_ord_order_di\b', s):
            a = s.rfind(' AS (', 0, m.start())
            a = 0 if a < pos else a
            b = s.find('\n)', m.end())
            b = len(s) if b < 0 else b
            blk = s[a:b]
            tail = s[m.end():m.end() + 300]
            if re.search(r"travel_date = '\$\{bizdate\}'", tail) and 'pay_time IS NOT NULL' in blk:
                blk = re.sub(r'\b((?:\w+\.)?)pay_time IS NOT NULL', lambda x: f"DATE_FORMAT({x.group(1)}pay_time, 'yyyyMMdd') = {B}", blk)
                out.append(s[pos:a] + blk)
                pos = b
        if out:
            e['sql'] = ''.join(out) + s[pos:]
            fixed.append(k)
    return fixed


def apply(etl):
    _order(etl)
    return (['子单明细：聚合单字段读聚合单明细最新版本、支付 / 取消时间按状态事件']
            + ['累计口径按主键取最新：' + '、'.join(_cumulative(etl))]
            + ['当日支付按支付日期：' + '、'.join(_paid_today(etl))] + _pii(etl))


def apply_dict(data):
    """字典同步：敏感字段改名 / 改注释；子单支付时间口径"""
    F = data['字段清单']
    fi = {c: i for i, c in enumerate(F['cols'])}
    ren = {(t, o): (n, tpl, cm) for t, o, n, tpl, cm in PII}
    for r in F['rows']:
        t = str(r[fi['表名（库.表）']]).split('.', 1)[-1]
        f = r[fi['字段名']]
        if (t, f) in ren:
            n, tpl, cm = ren[(t, f)]
            r[fi['字段名']] = n
            r[fi['字段注释']] = cm
            r[fi['加工 / 来源']] = tpl.format(x=str(r[fi['加工 / 来源']]).split('，')[0].split(' ')[0])
            if '类型' in fi:
                r[fi['类型']] = 'STRING'
        elif t == 'dwd_ord_order_di' and f == 'pay_time':
            r[fi['加工 / 来源']] = ('状态为 PAID / PARTIALLY_VERIFIED / FULLY_VERIFIED / REFUNDED 时：当日首次变为 PAID 的 binlog_time，'
                                   '否则取聚合单首次支付时间 dwd_ord_order_group_di.first_pay_time')
            if '上游字段' in fi:
                r[fi['上游字段']] = 'ods.ods_ord_order_di.order_status、ods.ods_ord_order_di.binlog_time、dwd.dwd_ord_order_group_di.first_pay_time'
        elif t == 'dwd_ord_order_di' and f in ('channel_id', 'app_code', 'app_ref_code', 'operator_type', 'operator_id', 'buyer_type', 'buyer_customer_id', 'currency_code'):
            src = {'app_code': 'app_code', 'app_ref_code': 'app_ref_code', 'currency_code': 'currency_code'}.get(f, f)
            r[fi['加工 / 来源']] = f'dwd_ord_order_group_di.{src}（聚合单近 400 天最新版本）'
            if '上游字段' in fi:
                r[fi['上游字段']] = f'dwd.dwd_ord_order_group_di.{src}'
