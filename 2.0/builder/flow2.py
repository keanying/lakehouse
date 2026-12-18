"""2.0 数据流收敛（生成后、排版前统一处理），规则与 3.0 相同（见 3.0/docs/standards/数据流规范.md）：
  1. 无环；2. 只读下层（ODS → DIM → DWD → DWS → ADS）；3. 同层最多一跳（同层只读「基础表」= 不读同层任何表的表）。

改法（最少改动、不新增表）：
  · DIM：票维度改为直接取 ODS 景区名 / 测试标记，成为基础表；产品维度、供应商维度不再读景区维度
  · DIM：游客维度不再回读 DWD 游客明细，直接从 ODS 订单游客取当日游客（证件 / 手机号段归属直接查 ODS 码表）
  · DWD：资源中心订单的采购成本直接取 ODS 分销拆单；订单营销标签的「资源中心 / 卡」直接按 ODS 判定
  · DWS：供应商×日直接由供应商×订单上卷（不再经供应商×票）
"""
import sys
import pathlib

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2] / '3.0' / 'builder'))
from supplement.flow import cte, sub, TOUCHED  # noqa: E402,F401

B = "'${bizdate}'"

# 景区名 / 类型 / 测试标记：与景区维度同一口径（名称含「测试 / 压测」或所属供应商为测试账号 group_id IN (2,3)），直接取 ODS
SCENIC = f"""(SELECT CAST(l.id AS BIGINT) AS scenic_id, l.title AS scenic_name, l.p_type AS scenic_type_code,
                  IF(l.title LIKE '%测试%' OR l.title LIKE '%压测%' OR m.group_id IN ('2', '3'), 1, 0) AS test_flag
           FROM ods.ods_prd_scenic_df l
           LEFT JOIN ods.ods_sup_member_df m ON CAST(m.id AS BIGINT) = CAST(l.apply_did AS BIGINT) AND m.travel_date = {B}
           WHERE l.travel_date = {B})"""


def apply(etl):
    msgs = []
    # ---------------------------------------------------------------- DIM
    sub(etl, 'dim_prd_ticket_df',
        "LEFT JOIN (SELECT scenic_id, scenic_name, test_flag FROM dim.dim_prd_scenic_df) s ON s.scenic_id = t.scenic_id",
        f"LEFT JOIN {SCENIC} s ON s.scenic_id = t.scenic_id   -- 景区名 / 测试标记直接取 ODS（票维度成为基础表，产品、供应商维度读它只算一跳）")
    sub(etl, 'dim_prd_product_df',
        "LEFT JOIN (SELECT scenic_id, scenic_name, scenic_type_code, test_flag FROM dim.dim_prd_scenic_df) s ON s.scenic_id = t.scenic_id",
        f"LEFT JOIN {SCENIC} s ON s.scenic_id = t.scenic_id   -- 景区名 / 类型 / 测试标记直接取 ODS，不再经景区维度")
    sub(etl, 'dim_sup_supplier_df',
        "scenic AS (SELECT supplier_id, COUNT(1) AS scenic_qty FROM dim.dim_prd_scenic_df GROUP BY supplier_id),",
        f"scenic AS (SELECT CAST(apply_did AS BIGINT) AS supplier_id, COUNT(1) AS scenic_qty   -- 景区数直接数 ODS 景区（同景区维度全量）\n"
        f"    FROM ods.ods_prd_scenic_df WHERE travel_date = {B} GROUP BY CAST(apply_did AS BIGINT)),")
    cte(etl, 'dim_cus_tourist_df', 'today', f"""
    SELECT SUBSTRING_INDEX(t.idcard, '#', -1) AS tourist_key,                          -- 游客键 = 证件号哈希（ODS 已脱敏：前缀 # 哈希）
           t.voucher_type AS id_card_type,
           IF(LENGTH(SUBSTRING_INDEX(t.idcard, '#', 1)) = 11,
              IF(CAST(SUBSTR(t.idcard, 11, 1) AS INT) % 2 = 1, 'M', 'F'), 'U') AS gender,  -- 证件前缀 11 位 = 地区 6 + 出生年 4 + 性别位 1
           IF(LENGTH(SUBSTRING_INDEX(t.idcard, '#', 1)) = 11, CAST(SUBSTR(t.idcard, 7, 4) AS INT), NULL) AS birth_year,
           COALESCE(IF(ic.area_code IS NOT NULL, CONCAT(SUBSTR(ic.area_code, 1, 2), '0000'), NULL), ph.province_code) AS province_code,  -- 证件地区优先，手机号段次之
           COALESCE(IF(ic.area_code IS NOT NULL, CONCAT(SUBSTR(ic.area_code, 1, 4), '00'), NULL), ph.city_code) AS city_code,
           SUBSTRING_INDEX(t.mobile, '#', -1) AS phone_hash,
           FROM_UNIXTIME(CAST(t.order_time AS BIGINT), 'yyyy-MM-dd') AS order_date,
           SUBSTR(NULLIF(t.check_time, '0'), 1, 10) AS visit_date,
           t.orderid AS order_no,
           CAST(t.lid AS BIGINT) AS scenic_id
    FROM (SELECT *, ROW_NUMBER() OVER (PARTITION BY orderid, idx ORDER BY update_time DESC) AS rn
          FROM ods.ods_ord_order_traveler_di WHERE travel_date = {B}) t
    LEFT JOIN (SELECT LPAD(CAST(idcard AS STRING), 6, '0') AS area_code FROM ods.ods_opr_idcard_city_df WHERE travel_date = {B}) ic
      ON ic.area_code = SUBSTR(t.idcard, 1, 6)
    LEFT JOIN (SELECT CAST(number AS STRING) AS phone_prefix, CAST(province_code AS STRING) AS province_code, CAST(city_code AS STRING) AS city_code
               FROM ods.ods_opr_city_phone_df WHERE travel_date = {B}) ph
      ON ph.phone_prefix = SUBSTRING_INDEX(t.mobile, '#', 1)
    LEFT JOIN {SCENIC} s ON s.scenic_id = CAST(t.lid AS BIGINT)
    LEFT JOIN (SELECT ordernum, tid, aid                                             -- 游客所在订单的票 / 分销商（游客表没有票ID，经订单取；订单按变更日增量，取近 400 天最新一条）
               FROM (SELECT ordernum, tid, aid, ROW_NUMBER() OVER (PARTITION BY ordernum ORDER BY update_time DESC, id DESC) AS rn
                     FROM ods.ods_ord_order_di
                     WHERE travel_date >= DATE_FORMAT(DATE_SUB(TO_DATE('${{bizdate}}', 'yyyyMMdd'), 400), 'yyyyMMdd')
                       AND ordernum IN (SELECT orderid FROM ods.ods_ord_order_traveler_di WHERE travel_date = {B})) x
               WHERE rn = 1) o ON o.ordernum = t.orderid
    LEFT JOIN (SELECT CAST(id AS BIGINT) AS ticket_id, IF(title LIKE '%测试%', 1, 0) AS test_flag   -- 测试票：票名含「测试」（同票维度口径）
               FROM ods.ods_prd_ticket_df WHERE travel_date = {B}) tk ON tk.ticket_id = CAST(o.tid AS BIGINT)
    LEFT JOIN (SELECT CAST(id AS BIGINT) AS member_id, IF(group_id IN ('2', '3'), 1, 0) AS test_flag  -- 测试账号（同会员维度口径）
               FROM ods.ods_sup_member_df WHERE travel_date = {B}) ms ON ms.member_id = CAST(o.aid AS BIGINT)
    WHERE t.rn = 1 AND SUBSTRING_INDEX(t.idcard, '#', -1) <> '' AND t.idcard IS NOT NULL
      AND COALESCE(s.test_flag, 0) = 0                                               -- 排除测试景区的游客
      AND COALESCE(tk.test_flag, 0) = 0                                              -- 排除测试票的游客
      AND COALESCE(ms.test_flag, 0) = 0                                              -- 排除测试账号下单的游客（与订单明细 test_flag 同口径：票 / 景区 / 账号任一为测试即剔除）
""", '今日游客直接取 ODS 订单游客（不回读 DWD；游客维度成为基础表）；测试订单按票 / 景区 / 账号三项剔除，与订单明细一致')
    msgs.append('DIM：票维度成为基础表；产品、供应商维度不再读景区维度；游客维度改读 ODS（不再回读 DWD）')
    # ---------------------------------------------------------------- DWD
    sub(etl, 'dwd_prd_resource_order_di',
        "LEFT JOIN (SELECT order_no, buyer_id, SUM(price_amt * ticket_qty) AS purchase_cost_amt FROM dwd.dwd_ord_order_distribution_di\n"
        "                   WHERE travel_date = '${bizdate}' GROUP BY order_no, buyer_id) dist ON dist.order_no = o.order_no AND dist.buyer_id = o.rc_purchase_id",
        "LEFT JOIN (SELECT orderid, CAST(buyerid AS BIGINT) AS buyer_id, SUM(CAST(sale_money AS DECIMAL(18,6))) / 100 AS price_amt   -- 采购单价直接取 ODS 分销拆单（同分销明细口径）\n"
        "                   FROM (SELECT *, ROW_NUMBER() OVER (PARTITION BY orderid, sellerid, buyerid ORDER BY update_time DESC) AS rn\n"
        "                         FROM ods.ods_ord_order_distribution_split_di WHERE travel_date = '${bizdate}') x\n"
        "                   WHERE rn = 1 GROUP BY orderid, CAST(buyerid AS BIGINT)) dist ON dist.orderid = o.order_no AND dist.buyer_id = o.rc_purchase_id")
    sub(etl, 'dwd_prd_resource_order_di', 'dist.purchase_cost_amt,', 'dist.price_amt * o.ticket_qty AS purchase_cost_amt,')
    sub(etl, 'dwd_mkt_order_tag_di',
        "JOIN (SELECT DISTINCT order_no, 'RESOURCE_CENTER' AS marketing_type FROM dwd.dwd_prd_resource_order_di WHERE travel_date = '${bizdate}') x\n"
        "          ON x.order_no = o.order_no",
        "JOIN (SELECT DISTINCT CAST(ticket_id AS BIGINT) AS ticket_id, CAST(fid AS BIGINT) AS fid, 'RESOURCE_CENTER' AS marketing_type\n"
        "              FROM ods.ods_prd_resource_purchase_df WHERE travel_date = '${bizdate}') x   -- 资源中心：采购商用资源中心采购关系下的单（同资源中心订单口径）\n"
        "          ON x.ticket_id = o.ticket_id AND x.fid = o.buyer_id")
    sub(etl, 'dwd_mkt_order_tag_di',
        "JOIN (SELECT DISTINCT IF(card_kind = 'ANNUAL', order_no, trade_no) AS order_no, IF(card_kind = 'ANNUAL', 'ANNUAL_CARD', 'PARK_CARD') AS marketing_type FROM dwd.dwd_ord_card_trade_di WHERE travel_date = '${bizdate}' AND ((card_kind = 'ALLINONE' AND trade_source = 'PAY') OR (card_kind = 'ANNUAL' AND COALESCE(order_no, '') <> ''))) x",
        "JOIN (SELECT DISTINCT ordernum AS order_no, 'ANNUAL_CARD' AS marketing_type FROM ods.ods_ord_annual_card_trade_di   -- 年卡交易 / 一卡通支付流水直接取 ODS（同卡交易明细口径）\n"
        "              WHERE travel_date = '${bizdate}' AND COALESCE(ordernum, '') <> ''\n"
        "              UNION ALL\n"
        "              SELECT DISTINCT ordernum, 'PARK_CARD' FROM ods.ods_fin_card_order_journal_di WHERE travel_date = '${bizdate}') x")
    msgs.append('DWD：资源中心订单采购成本、订单营销标签（资源中心 / 年卡 / 一卡通）直接按 ODS 判定')
    # ---------------------------------------------------------------- DWS
    sub(etl, 'dws_ord_supplier_di', 'FROM dws.dws_ord_supplier_ticket_di', 'FROM dws.dws_ord_supplier_order_di   -- 直接由供应商×订单上卷（不再经供应商×票，少一跳）')
    sub(etl, 'dws_ord_supplier_di', '-- stkt：供应商×票×日 上卷', '-- sord：供应商×订单×日 上卷')
    sub(etl, 'dws_ord_supplier_di', '来源：stkt = dws.dws_ord_supplier_ticket_di（供应商×票×日 上卷）', '来源：sord = dws.dws_ord_supplier_order_di（供应商×订单×日 上卷）')
    msgs.append('DWS：供应商×日直接由供应商×订单上卷')
    return msgs


# 字段「加工 / 来源」里仍写着已不读的表的，改成现在的来源
TEXT = {('dim_cus_tourist_df', 'first_order_date'): '旧字段：MIN(ods_ord_order_traveler_di.order_time)',
        ('dim_prd_product_df', 'test_flag'): '旧字段：ods_prd_scenic_df.title / ods_sup_member_df.group_id（景区名含测试 / 压测，或供应商为测试账号）',
        ('dim_prd_ticket_df', 'test_flag'): '旧字段：uu_jq_ticket.title / ods_prd_scenic_df.title / ods_sup_member_df.group_id',
        ('dim_sup_supplier_df', 'scenic_qty'): '旧字段：COUNT(ods_prd_scenic_df)'}


def fix_text(sh_):
    F = sh_['字段清单']
    fi = {c: i for i, c in enumerate(F['cols'])}
    for r in F['rows']:
        k = (str(r[fi['表名（库.表）']]).split('.', 1)[-1], r[fi['字段名']])
        if k in TEXT:
            r[fi['加工 / 来源']] = TEXT[k]
