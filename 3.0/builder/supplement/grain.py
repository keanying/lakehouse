"""PFT3.0 分层调整（客户 Excel 不改，生成时调整；页面「改造说明」可见每张表的改动）。

1. 汇总粒度阶梯（字典层，生成器按血缘出 SQL）：
   新增 dws_ord_tenant_order_di（商户 × 子单 × 日）：唯一扫子单 / 子单状态明细的交易汇总；
   dws_ord_tenant_sku_channel_trade_di（商户 × SKU × 渠道 × 日）的子单类指标改由它上卷，聚合单类指标仍读聚合单明细；
   dws_sup_tenant_trade_di（商户 × 日）原本就由 SKU 级上卷，不变。
2. 同粒度明细合并（生成后组装 SQL，读它的表加类型过滤，全部产物统一改名）：
   子单状态 + 票状态 → dwd_ord_status_log_di（status_object）；
   库存池变动 + UNIT 资源变动 → dwd_inv_stock_change_di（change_object）；
   资金流水 + 商户余额明细（同一条流水的报表归属）→ dwd_fin_fund_flow_di（商户 / 分销商账户行带报表归属列）。
   实时侧同名：dwd_fin_balance_detail_r_di → dwd_fin_fund_flow_r_di，dwd_inv_pool_change_r_di → dwd_inv_stock_change_r_di。
订单「聚合单 → 子单 → 票」「退款单 → 退款票」层级保留（客户确认）。
"""
import re

ORDER = 'dws_ord_tenant_order_di'
SKU = 'dws_ord_tenant_sku_channel_trade_di'
GROUP_ONLY = {'order_group_qty', 'pay_order_group_qty'}       # 聚合单粒度指标：留在 SKU 级、读聚合单明细

# 同粒度合并：新表 → (旧表…, 类型列, 类型列注释, 各旧表的类型值, 读旧表时的过滤, 中文名, 粒度, 说明)
MERGE = {
    'dwd_ord_status_log_di': (('dwd_ord_order_status_log_di', 'dwd_ord_ticket_status_log_di'), 'status_object',
                              '变更对象：ORDER-子单 / TICKET-票（与对象号、变更时间联合唯一）', ('ORDER', 'TICKET'),
                              ("status_object = 'ORDER'", "status_object = 'TICKET'"), '订单状态流转明细（子单 / 票）',
                              '1行=1次子单或票的状态变更',
                              '子单与票的状态变更是同一个「状态流转」过程，列完全一致（票多一个票号），合成一张；status_object 区分对象，汇总时按它过滤'),
    'dwd_inv_stock_change_di': (('dwd_inv_pool_change_di', 'dwd_inv_unit_change_di'), 'change_object',
                                '变动对象：POOL-库存池数量 / UNIT-UNIT 资源（座位 / 房间 / 舱位）状态', ('POOL', 'UNIT'),
                                ("change_object = 'POOL'", "change_object = 'UNIT'"), '库存变动明细（库存池 / UNIT 资源）',
                                '1行=1次库存变动（库存池数量变化，或 UNIT 资源状态变化）',
                                '库存池数量变化与 UNIT 资源状态变化都是「库存变动」：库存池、SKU、子单、场次 / 房型、变动时间等列一致，合成一张；change_object 区分对象'),
}
ENRICH = ('dwd_fin_fund_flow_di', 'dwd_fin_balance_detail_di', 'report_code IS NOT NULL', '资金流水明细（含商户报表归属）',
          '资金流水与商户余额明细是同一条流水（余额明细 = 商户 / 分销商账户的流水 + 报表归属、对方商户、业务订单号），合成一张：'
          '全部账户的流水都在，商户 / 分销商账户行另带报表归属列（report_code 非空），余额报表按 report_code IS NOT NULL 取数')
RENAME = {'dwd_ord_order_status_log_di': 'dwd_ord_status_log_di', 'dwd_ord_ticket_status_log_di': 'dwd_ord_status_log_di',
          'dwd_inv_pool_change_di': 'dwd_inv_stock_change_di', 'dwd_inv_unit_change_di': 'dwd_inv_stock_change_di',
          'dwd_fin_balance_detail_di': 'dwd_fin_fund_flow_di',
          'dwd_fin_balance_detail_r_di': 'dwd_fin_fund_flow_r_di', 'dwd_inv_pool_change_r_di': 'dwd_inv_stock_change_r_di'}
# 视图在层前缀后带 view_（命名规范「视图」）：ADS 实时表都是 StarRocks 异步物化视图（etl_gen ADS 实时 = mode 'mv'）
MV_RT = ['ads_inv_realtime_stock_r_df', 'ads_opr_operation_monitor_r_di', 'ads_opr_risk_alert_r_min', 'ads_ord_channel_sales_r_di', 'ads_ord_realtime_flow_r_min', 'ads_ord_realtime_sales_r_min', 'ads_ord_sku_sales_rank_r_di', 'ads_ord_tenant_trade_overview_r_di', 'ads_sup_platform_overview_r_di', 'ads_trf_credit_alert_r_df']
RENAME.update({t: 'ads_view_' + t[4:] for t in MV_RT})
FILTER = {o: f for new, (olds, _, _, _, fs, *_) in MERGE.items() for o, f in zip(olds, fs)}
FILTER[ENRICH[1]] = ENRICH[2]
KW = {'WHERE', 'ON', 'LEFT', 'RIGHT', 'JOIN', 'INNER', 'GROUP', 'ORDER', 'UNION', 'LIMIT', 'FULL', 'CROSS', 'LATERAL', 'HAVING', 'AND', 'OR', 'WINDOW', 'SELECT'}
CHANGED = {}
PENDING = []      # 字典合并待办（生成后执行）


def _idx(sheet):
    return {c: i for i, c in enumerate(sheet['cols'])}


# ============================================================================ 1. 汇总粒度阶梯（字典层）
def add_ladder(data):
    T, F = data['表清单'], data['字段清单']
    ti, fi = _idx(T), _idx(F)
    sku_row = next(r for r in T['rows'] if str(r[ti['表名（库.表）']]).endswith(SKU))
    row = list(sku_row)
    row[ti['表名（库.表）']] = f'dws.{ORDER}'
    row[ti['表中文名']] = '商户×子单 交易日汇总'
    row[ti['粒度']] = 'travel_date × seller_tenant_id × order_no × sku_id × channel_id × app_ref_code × operator_type'
    row[ti['上游表']] = 'dwd_ord_order_di、dwd_ord_order_status_log_di、dwd_ord_order_group_di'   # 聚合单：超时取消的支付超时时间
    row[ti['下游表']] = SKU
    row[ti['备注']] = ('交易汇总的最细一级：每个子单每天一行（子单的 SKU / 渠道 / 对接端 / 操作人类型随子单唯一）；唯一扫子单与子单状态明细的汇总表，'
                     'SKU 级由本表上卷（子单数按子单行求和即去重数，买家数用位图合并）；状态流转行按子单号补齐渠道 / 对接端 / 操作人类型')
    if '度量 / 口径 / 关键字段' in ti:
        row[ti['度量 / 口径 / 关键字段']] = '子单类交易指标（下单 / 支付 / 取消 / 成本 / 提前预订 …）的最细汇总'
    if '序号' in ti:
        row[ti['序号']] = ''
    T['rows'].insert(T['rows'].index(sku_row), row)
    sku_row[ti['上游表']] = f'{ORDER}、dwd_ord_order_group_di'
    sku_row[ti['备注']] = (str(sku_row[ti['备注']] or '') + '；子单类指标由 dws_ord_tenant_order_di 上卷，聚合单类指标读聚合单明细').lstrip('；')

    rows = [r for r in F['rows'] if str(r[fi['表名（库.表）']]).endswith(SKU)]
    new = []
    for r in rows:
        n = r[fi['字段名']]
        if n in GROUP_ONLY:
            continue
        x = list(r)
        x[fi['表名（库.表）']] = f'dws.{ORDER}'
        x[fi['表中文名']] = '商户×子单 交易日汇总'
        if n in ('channel_id', 'app_ref_code', 'operator_type'):            # 子单属性：状态流转行按子单号从子单明细补
            x[fi['加工 / 来源']] = f'dwd_ord_order_di.{n}（状态流转行按 order_no 从子单明细补齐）'
            x[fi['上游字段']] = f'dwd.dwd_ord_order_di.{n}'
        new.append(x)
        if n == 'pay_buyer_qty':                                          # 买家数在子单级是 0 / 1，上卷要按位图合并：同时存位图
            b = list(x)
            b[fi['字段名']], b[fi['类型']] = 'pay_buyer_bitmap', 'BITMAP'
            b[fi['字段注释']] = '支付买家数去重位图：有支付的真实买家数，剔除 ANONYMOUS 与 TENANT_DEFAULT 占位买家；上卷与任意周期用 BITMAP_UNION 去重，单位：人'
            b[fi['加工 / 来源']] = "dwd_ord_order_di：BITMAP_UNION(TO_BITMAP(buyer_customer_id)) where buyer_customer_id>0 and kind='REAL'"
            new.append(b)
        if n == 'seller_tenant_id':
            o = list(x)
            o[fi['字段名']], o[fi['类型']], o[fi['字段注释']] = 'order_no', 'STRING', '子单号'
            o[fi['加工 / 来源']] = 'dwd_ord_order_di.order_no、dwd_ord_order_status_log_di.order_no'
            o[fi['上游字段']] = 'dwd.dwd_ord_order_di.order_no、dwd.dwd_ord_order_status_log_di.order_no'
            new.append(o)
    if not any(x[fi['字段名']] == 'travel_date' for x in new):          # 分区字段（日分区）登记进字段清单，DDL 生成分区表
        pt = list(new[-1])
        pt[fi['字段名']], pt[fi['类型']], pt[fi['字段类别']] = 'travel_date', 'STRING', '分区'
        pt[fi['字段注释']], pt[fi['加工 / 来源']], pt[fi['上游字段']] = '数据日期，格式 YYYYMMDD（分区字段）', '${bizdate}', ''
        k = next((i for i, x in enumerate(new) if x[fi['字段名']] == 'etl_time'), len(new))
        new.insert(k, pt)
    for k, x in enumerate(new, 1):
        x[fi['序号']] = k
    F['rows'][F['rows'].index(rows[0]):F['rows'].index(rows[0])] = new
    for r in rows:                                                        # SKU 级：子单类指标改由订单级上卷
        n, cat = r[fi['字段名']], r[fi['字段类别']]
        if cat == '粒度键':
            src = [f'{ORDER}.{n}'] + ([f'dwd_ord_order_group_di.{n}'] if 'dwd_ord_order_group_di' in str(r[fi['加工 / 来源']]) else [])
            r[fi['加工 / 来源']] = '、'.join(src)
            r[fi['上游字段']] = '、'.join('dws.' + s if s.startswith('dws_') else 'dwd.' + s for s in src)
        elif cat == '指标' and n not in GROUP_ONLY:
            r[fi['加工 / 来源']] = f'{ORDER}.{n} 汇总'
            r[fi['上游字段']] = f'dws.{ORDER}.{n}'
    from supplement import etl_fix                                       # 子单级口径修正（真人买家、超时取消…）随明细计算移到订单级
    for d in (etl_fix.LINE, etl_fix.SUB):
        if SKU in d:
            d[ORDER] = d.pop(SKU)
    CHANGED[ORDER] = '新增表：交易汇总粒度阶梯的最细一级（商户×子单×日）'
    CHANGED[SKU] = '子单类指标改由 dws_ord_tenant_order_di 上卷（不再直接扫子单 / 状态明细）'


def patch_ladder(etl):
    """订单级：状态流转来源按子单号补齐渠道 / 对接端 / 操作人类型，使同一子单只落一个分组"""
    e = etl.get(ORDER)
    if not e:
        return
    s = e['sql']
    m = re.search(r'(src_\w*status_log\w* AS \(.*?\n\),)', s, re.S)
    if not m:
        return
    blk = m.group(1)
    nb = blk
    for c, ty in (('channel_id', 'BIGINT'), ('app_ref_code', 'STRING'), ('operator_type', 'STRING')):
        nb = re.sub(rf'CAST\(NULL AS {ty}\) AS {c},[^\n]*', f'oa.{c} AS {c},  -- 状态流转行：按子单号从子单明细补齐', nb)
    nb = re.sub(r'(FROM dwd\.dwd_ord_order_status_log_di s[^\n]*\n)',
                r"\1  LEFT JOIN (SELECT order_no AS oa_no, MAX(channel_id) AS channel_id, MAX(app_ref_code) AS app_ref_code, MAX(operator_type) AS operator_type\n"
                r"             FROM dwd.dwd_ord_order_di WHERE travel_date >= DATE_FORMAT(DATE_SUB(TO_DATE('${bizdate}', 'yyyyMMdd'), 400), 'yyyyMMdd')\n"
                r"             GROUP BY order_no) oa ON oa.oa_no = s.order_no            -- 子单属性（近 400 天下单）\n", nb, count=1)
    nb = re.sub(r'GROUP BY (seller_tenant_id, order_no, sku_id)\b', r'GROUP BY \1, oa.channel_id, oa.app_ref_code, oa.operator_type', nb)
    e['sql'] = s.replace(blk, nb)


# ============================================================================ 2. 同粒度明细合并（生成后组装）
def _split(sql):
    """生成的 SQL → (CTE 文本, 主查询文本)；去掉头部注释与 INSERT 行"""
    sql = re.sub(r';(\s*--[^\n]*)?\s*$', r'\1', sql.strip())          # 语句末尾的分号（可能后跟行尾注释）
    lines = sql.split('\n')
    k = next(i for i, l in enumerate(lines) if l.startswith('INSERT OVERWRITE TABLE'))
    head = [l for l in lines[:k] if not l.startswith('-- ')]
    while head and not head[0].strip():
        head.pop(0)
    ctes = '\n'.join(head)
    ctes = re.sub(r'^WITH\s*', '', ctes.strip()).rstrip().rstrip(',')
    body = '\n'.join(lines[k + 1:]).rstrip().rstrip(';')
    return ctes, body


def _ind(txt, n=4):
    return '\n'.join((' ' * n + l) if l.strip() else l for l in txt.split('\n'))


def _fields(D, t):
    return [(x['n'], x['type']) for x in D.f.get(t, []) if x['cat'] not in ('分区', 'ETL') and x['n'] not in ('travel_date', 'etl_time')]


def merge(etl, D):
    for new, (olds, kcol, kcmt, kvals, _, cn, grain, note) in MERGE.items():
        if not all(o in etl for o in olds):
            continue
        cols, typ = [], {}
        for o in olds:
            for n, ty in _fields(D, o):
                if n not in typ:
                    cols.append(n)
                    typ[n] = ty
        parts, sels = [], []
        for o, kv in zip(olds, kvals):
            ctes, body = _split(etl[o]['sql'])
            have = {n for n, _ in _fields(D, o)}
            rn = f'{o.split("_", 2)[2].rsplit("_", 1)[0]}_rows'
            parts.append(ctes)
            parts.append(f'{rn} AS (                                          -- 原「{D.t[o]["cn"]}」的加工结果\n{_ind(body)}\n)')
            sels.append(f"SELECT '{kv}' AS {kcol},\n       " + ',\n       '.join(
                n if n in have else f'CAST(NULL AS {typ[n]}) AS {n}' for n in cols) + f',\n       CURRENT_TIMESTAMP() AS etl_time\nFROM {rn}')
        sql = (f'-- dwd.{new}  {cn}\n-- 粒度：{grain}\n-- {note}\n-- 合并：' + '、'.join(f'「{D.t[o]["cn"]}」' for o in olds) + '（各自加工逻辑原样保留为 CTE，按统一列 UNION ALL）\n'
               'WITH\n' + ',\n'.join(parts) + f"\nINSERT OVERWRITE TABLE dwd.{new} PARTITION (travel_date = '${{bizdate}}')\n" + '\nUNION ALL\n'.join(sels) + ';')
        first = etl[olds[0]]
        etl[new] = {**first, 'sql': sql, 'path': first['path'].replace(olds[0], new)}
        for o in olds:
            etl.pop(o)
        _merge_dict(D, new, olds, kcol, kcmt, cn, grain, note, cols, typ)
        CHANGED[new] = '同粒度合并：' + '、'.join(f'「{D.t[o]["cn"]}」' for o in olds)
    base, ext = ENRICH[0], ENRICH[1]
    if base in etl and ext in etl:
        bc, bb = _split(etl[base]['sql'])
        ec, eb = _split(etl[ext]['sql'])
        ec = re.sub(r'FROM dwd\.dwd_fin_fund_flow_di f\b', 'FROM ff f', ec)
        ec = re.sub(r"\n\s*WHERE f\.travel_date = '\$\{bizdate\}'[^\n]*", '', ec)
        bcols = [n for n, _ in _fields(D, base)]
        ecols = [(n, t) for n, t in _fields(D, ext) if n not in bcols]
        sql = (f'-- dwd.{base}  {ENRICH[3]}\n-- 粒度：1行=1条资金流水（全部账户）\n-- {ENRICH[4]}\n'
               f'-- 合并：「{D.t[base]["cn"]}」（流水本身）+「{D.t[ext]["cn"]}」（商户 / 分销商账户的报表归属），后者的加工逻辑原样保留为 CTE，按流水号左关联\n'
               'WITH\n' + bc + ',\n' + f'ff AS (                                                  -- 资金流水（全部账户）\n{_ind(bb)}\n),\n' + ec
               + f',\nbd AS (                                                  -- 商户 / 分销商账户流水的报表归属（原「{D.t[ext]["cn"]}」）\n{_ind(eb)}\n)\n'
               f"INSERT OVERWRITE TABLE dwd.{base} PARTITION (travel_date = '${{bizdate}}')\nSELECT /*+ BROADCAST(bd) */\n    "
               + ',\n    '.join(f'ff.{n}' for n in bcols) + ',\n    ' + ',\n    '.join(f'bd.{n}' for n, _ in ecols)
               + ',\n    CURRENT_TIMESTAMP() AS etl_time\nFROM ff\nLEFT JOIN bd ON bd.flow_no = ff.flow_no;')
        etl[base] = {**etl[base], 'sql': sql}
        etl.pop(ext)
        _enrich_dict(D, base, ext, ecols)
        CHANGED[base] = f'同粒度合并：「{D.t[ext]["cn"]}」（商户报表归属列并入，商户 / 分销商账户行有值）'


def patch_readers(etl):
    """读旧表的地方：改读合并表并加类型过滤（子查询保留原别名，原 SQL 其余部分不动）"""
    pat = re.compile(r'\bdwd\.(' + '|'.join(map(re.escape, FILTER)) + r')\b(\s+(?:AS\s+)?([A-Za-z_]\w*))?')

    def rep(m):
        old, alias = m.group(1), m.group(3)
        if alias and alias.upper() in KW:
            alias, tail = None, m.group(2)
        else:
            tail = ''
        return f'(SELECT * FROM dwd.{RENAME[old]} WHERE {FILTER[old]}) {alias or old}{tail}'
    for t, e in etl.items():
        if e.get('sql'):
            e['sql'] = pat.sub(rep, e['sql'])


# ---------------------------------------------------------------- 字典：表清单 / 字段清单合并
def _merge_dict(D, new, olds, kcol, kcmt, cn, grain, note, cols, typ):
    PENDING.append(('union', new, olds, kcol, kcmt, cn, grain, note))


def _enrich_dict(D, base, ext, ecols):
    PENDING.append(('enrich', base, ext))


def apply_dict(data2, pending):
    T, F = data2['表清单'], data2['字段清单']
    ti, fi = _idx(T), _idx(F)
    short = lambda s: str(s).split('.', 1)[-1]
    for p in pending:
        if p[0] == 'union':
            _, new, olds, kcol, kcmt, cn, grain, note = p
        else:
            _, new, ext = p
            olds, kcol, cn, grain, note = (new, ext), None, ENRICH[3], None, ENRICH[4]
        trs = [r for r in T['rows'] if short(r[ti['表名（库.表）']]) in olds]
        base = trs[0]
        layer = str(base[ti['表名（库.表）']]).split('.')[0]
        base[ti['表名（库.表）']] = f'{layer}.{new}'
        base[ti['表中文名']] = cn
        if grain:
            base[ti['粒度']] = grain
        for k in ('上游表', '下游表', '来源'):
            if k in ti:
                vals = [v for r in trs for v in re.split('、', str(r[ti[k]] or '')) if v and v not in olds and v != new]
                base[ti[k]] = '、'.join(dict.fromkeys(vals))
        base[ti['备注']] = note + '；' + '；'.join(str(r[ti['备注']]) for r in trs if r[ti['备注']])
        for r in trs[1:]:
            T['rows'].remove(r)
        frs = [r for r in F['rows'] if short(r[fi['表名（库.表）']]) in olds]
        if not frs:
            continue
        pos = F['rows'].index(frs[0])
        out, seen = [], set()
        tail = []
        for r in frs:
            n = r[fi['字段名']]
            if n in seen:
                continue
            seen.add(n)
            x = list(r)
            x[fi['表名（库.表）']] = f'{layer}.{new}'
            x[fi['表中文名']] = cn
            src = short(r[fi['表名（库.表）']])
            if src != olds[0] and n not in ('travel_date', 'etl_time'):
                x[fi['字段注释']] = f'{x[fi["字段注释"]]}（仅{"商户 / 分销商账户行" if p[0] == "enrich" else " " + kcol + " = " + _kv(new, src) + " 的行"}有值）'
            (tail if r[fi['字段类别']] in ('分区', 'ETL') else out).append(x)
        if kcol:
            k = 0                                                          # 与加工逻辑输出列顺序一致（INSERT 按位置写入）
            kr = list(out[0])
            kr[fi['字段名']], kr[fi['类型']], kr[fi['字段类别']], kr[fi['字段注释']] = kcol, 'STRING', '状态类型', kcmt
            kr[fi['加工 / 来源']], kr[fi['上游字段']] = '合并来源标识（常量）', ''
            out.insert(k, kr)
        out += tail
        for i, x in enumerate(out, 1):
            x[fi['序号']] = i
        for r in frs:
            F['rows'].remove(r)
        F['rows'][pos:pos] = out


def _kv(new, src):
    olds, _, _, kvals, *_ = MERGE[new]
    return kvals[olds.index(src)]


def rename(o):
    """全部产物统一改名（字典、核对结果、指标模型、加工逻辑）"""
    keys = sorted(RENAME, key=len, reverse=True)
    pat = re.compile(r'(?<![A-Za-z0-9])((?:sr_)?)(' + '|'.join(map(re.escape, keys)) + r')\b')   # 含实时写 StarRocks 的 sr_ 前缀表
    if isinstance(o, str):
        return pat.sub(lambda m: m.group(1) + RENAME[m.group(2)], o)
    if isinstance(o, list):
        out = [rename(x) for x in o]
        if out and all(isinstance(x, list) for x in out):     # 表格行：只去掉「因改名才变得相同」的重复行
            seen, ded = set(), []
            for x, x0 in zip(out, o):
                k = repr(x)
                if k in seen and x != x0:
                    continue
                seen.add(k)
                ded.append(x)
            return ded
        return out
    if isinstance(o, tuple):
        return tuple(rename(x) for x in o)
    if isinstance(o, dict):
        return {rename(k) if isinstance(k, str) else k: rename(v) for k, v in o.items()}
    return o
