-- ================================================================================================
-- dim.dim_cus_tourist_df  游客维度
-- 粒度：1行=1位游客（证件号哈希）
-- 分区：无分区
-- 调度：每日，ODS 全部完成后；维表之间按上游顺序
-- 上游：ods_cus_tourist_auth_info_df、ods_cus_tourist_info_df、ods_opr_city_phone_df、ods_opr_idcard_city_df、ods_ord_order_di、ods_ord_order_traveler_di、ods_prd_scenic_df、ods_prd_ticket_df、ods_sup_member_df
-- 业务规则 / 修正：
--   · 旧系统没有游客维度，复购 / 首游等在各 ADS 里临时 COUNT DISTINCT personid
-- 性能：
--   · 增量累计：当前维表 + 今日新增明细合并，不再每天扫全部历史订单
--   · Spark 不允许同表边读边覆盖：先落临时表再写回
-- ================================================================================================
DROP TABLE IF EXISTS tmp.dim_cus_tourist_df_${bizdate};

CREATE TABLE tmp.dim_cus_tourist_df_${bizdate} STORED AS ORC AS
WITH today AS (                                                                   -- 今日游客直接取 ODS 订单游客（不回读 DWD；游客维度成为基础表）；测试订单按票 / 景区 / 账号三项剔除，与订单明细一致
    SELECT SUBSTRING_INDEX(t.idcard, '#', -1) AS tourist_key,                     -- 游客键 = SHA256(证件类型 + 证件号)｜游客键 = 证件号哈希（ODS 已脱敏：前缀 # 哈希）
           t.voucher_type AS id_card_type,                                        -- 证件类型
           IF(LENGTH(SUBSTRING_INDEX(t.idcard, '#', 1)) = 11,
              IF(CAST(SUBSTR(t.idcard, 11, 1) AS INT) % 2 = 1, 'M', 'F'), 'U') AS gender,  -- 证件前缀 11 位 = 地区 6 + 出生年 4 + 性别位 1
           IF(
               LENGTH(SUBSTRING_INDEX(t.idcard, '#', 1)) = 11,
               CAST(SUBSTR(t.idcard, 7, 4) AS INT),
               NULL
           ) AS birth_year,                                                       -- 出生年份
           COALESCE(IF(ic.area_code IS NOT NULL, CONCAT(SUBSTR(ic.area_code, 1, 2), '0000'), NULL),  -- 证件地区优先，手机号段次之
                    ph.province_code) AS province_code,                           -- 客源省编码（取票人证件 / 手机号归属）
           COALESCE(IF(ic.area_code IS NOT NULL, CONCAT(SUBSTR(ic.area_code, 1, 4), '00'), NULL),
                    ph.city_code) AS city_code,                                   -- 客源市编码
           SUBSTRING_INDEX(t.mobile, '#', -1) AS phone_hash,                      -- 最近手机号哈希
           FROM_UNIXTIME(CAST(t.order_time AS BIGINT), 'yyyy-MM-dd') AS order_date,
           SUBSTR(NULLIF(t.check_time, '0'), 1, 10) AS visit_date,                -- 游览日期
           t.orderid AS order_no,                                                 -- 订单号
           CAST(t.lid AS BIGINT) AS scenic_id                                     -- 景区ID
    FROM (SELECT *, ROW_NUMBER() OVER (PARTITION BY orderid, idx ORDER BY update_time DESC) AS rn  -- 同一主键多次变更，按 binlog 时间倒序编号
          FROM ods.ods_ord_order_traveler_di WHERE travel_date = '${bizdate}') t
    LEFT JOIN (SELECT LPAD(CAST(idcard AS STRING), 6, '0') AS area_code FROM ods.ods_opr_idcard_city_df WHERE travel_date = '${bizdate}') ic  -- 关联「dim身份证号市（待确认）」按键聚合
      ON ic.area_code = SUBSTR(t.idcard, 1, 6)
    LEFT JOIN (SELECT CAST(number AS STRING) AS phone_prefix, CAST(province_code AS STRING) AS province_code, CAST(city_code AS STRING) AS city_code
               FROM ods.ods_opr_city_phone_df WHERE travel_date = '${bizdate}') ph
      ON ph.phone_prefix = SUBSTRING_INDEX(t.mobile, '#', 1)
    LEFT JOIN (SELECT CAST(l.id AS BIGINT) AS scenic_id, l.title AS scenic_name, l.p_type AS scenic_type_code,
                  IF(
                      l.title LIKE '%测试%' OR l.title LIKE '%压测%' OR m.group_id IN ('2', '3'),
                      1,
                      0
                  ) AS test_flag                                                  -- 是否测试订单
           FROM ods.ods_prd_scenic_df l
           LEFT JOIN ods.ods_sup_member_df m                                      -- 关联「会员角色表」
             ON CAST(m.id AS BIGINT) = CAST(l.apply_did AS BIGINT) AND m.travel_date = '${bizdate}'
           WHERE l.travel_date = '${bizdate}') s ON s.scenic_id = CAST(t.lid AS BIGINT)  -- 只取当日分区
    LEFT JOIN (SELECT ordernum, tid, aid                                          -- 游客所在订单的票 / 分销商（游客表没有票ID，经订单取；订单按变更日增量，取近 400 天最新一条）
               FROM (SELECT ordernum, tid, aid, ROW_NUMBER() OVER (PARTITION BY ordernum ORDER BY update_time DESC, id DESC) AS rn  -- 同一主键多次变更，按 binlog 时间倒序编号
                     FROM ods.ods_ord_order_di
                     WHERE travel_date >= DATE_FORMAT(DATE_SUB(TO_DATE('${bizdate}', 'yyyyMMdd'), 400), 'yyyyMMdd')
                       AND ordernum IN (SELECT orderid FROM ods.ods_ord_order_traveler_di WHERE travel_date = '${bizdate}')) x  -- 只取当日分区
               WHERE rn = 1) o ON o.ordernum = t.orderid
    LEFT JOIN (SELECT CAST(id AS BIGINT) AS ticket_id, IF(title LIKE '%测试%', 1, 0) AS test_flag  -- 测试票：票名含「测试」（同票维度口径）
               FROM ods.ods_prd_ticket_df WHERE travel_date = '${bizdate}') tk ON tk.ticket_id = CAST(o.tid AS BIGINT)
    LEFT JOIN (SELECT CAST(id AS BIGINT) AS member_id, IF(group_id IN ('2', '3'), 1, 0) AS test_flag  -- 测试账号（同会员维度口径）
               FROM ods.ods_sup_member_df WHERE travel_date = '${bizdate}') ms ON ms.member_id = CAST(o.aid AS BIGINT)
    WHERE t.rn = 1 AND SUBSTRING_INDEX(t.idcard, '#', -1) <> '' AND t.idcard IS NOT NULL
      AND COALESCE(s.test_flag, 0) = 0                                            -- 排除测试景区的游客
      AND COALESCE(tk.test_flag, 0) = 0                                           -- 排除测试票的游客
      AND COALESCE(ms.test_flag, 0) = 0                                           -- 排除测试账号下单的游客（与订单明细 test_flag 同口径：票 / 景区 / 账号任一为测试即剔除）
),
n AS (
    SELECT tourist_key,                                                           -- 游客键 = SHA256(证件类型 + 证件号)
           MAX(id_card_type) AS id_card_type,                                     -- 证件类型
           MAX(gender) AS gender,                                                 -- 性别
           MAX(birth_year) AS birth_year,                                         -- 出生年份
           MAX(province_code) AS source_province_code,                            -- 客源省（证件地区）
           MAX(city_code) AS source_city_code,                                    -- 客源市（证件地区）
           MAX(phone_hash) AS phone_hash,                                         -- 最近手机号哈希
           MIN(order_date) AS first_order_date,                                   -- 首次下单日期
           MAX(order_date) AS last_order_date,                                    -- 最近下单日期
           MIN(visit_date) AS first_visit_date,                                   -- 首次到访（核销）日期
           MAX(visit_date) AS last_visit_date,                                    -- 最近到访日期
           COUNT(DISTINCT order_no) AS order_qty,                                 -- 累计订单数
           COUNT(visit_date) AS visit_qty,                                        -- 累计到访次数
           COUNT(DISTINCT IF(visit_date IS NOT NULL, scenic_id, NULL)) AS visit_scenic_qty  -- 累计到访景区数
    FROM today
    GROUP BY tourist_key                                                          -- 按粒度键汇总
),
auth AS (                                                                         -- 实名认证：tourist_info 证件号在 ODS 已哈希，取哈希段关联
    SELECT SUBSTRING_INDEX(i.certificate_no, '#', -1) AS tourist_key,             -- 游客键 = SHA256(证件类型 + 证件号)
           MAX(IF(a.status = '1', 1, 0)) AS real_name_flag                        -- 是否实名认证
    FROM ods.ods_cus_tourist_info_df i
    JOIN ods.ods_cus_tourist_auth_info_df a ON a.tourist_id = i.id AND a.travel_date = '${bizdate}'
    WHERE i.travel_date = '${bizdate}'                                            -- 只取当日分区
    GROUP BY SUBSTRING_INDEX(i.certificate_no, '#', -1)                           -- 按粒度键汇总
),
m AS (
    SELECT
        COALESCE(n.tourist_key, h.tourist_key)                         AS tourist_key,  -- 游客键 = SHA256(证件类型 + 证件号)
        COALESCE(n.id_card_type, h.id_card_type)                       AS id_card_type,  -- 证件类型
        COALESCE(h.gender, n.gender)                                   AS gender,  -- 性别
        COALESCE(h.birth_year, n.birth_year)                           AS birth_year,  -- 出生年份
        COALESCE(h.source_province_code, n.source_province_code)       AS source_province_code,  -- 客源省（证件地区）
        COALESCE(h.source_city_code, n.source_city_code)               AS source_city_code,  -- 客源市（证件地区）
        h.phone_province_code,                                                    -- 手机号归属省（最近一次）｜待确认：维表只存手机号哈希，号段归属需在 DWD 单独带出后再累计
        COALESCE(n.phone_hash, h.phone_hash)                           AS phone_hash,  -- 最近手机号哈希｜取最近一次
        GREATEST(COALESCE(h.real_name_flag, 0), COALESCE(au.real_name_flag, 0)) AS real_name_flag,  -- 是否实名认证
        CASE
            WHEN h.first_order_date IS NULL OR n.first_order_date < h.first_order_date THEN n.first_order_date
            ELSE h.first_order_date
        END AS first_order_date,                                                  -- 首次下单日期
        CASE
            WHEN h.last_order_date IS NULL OR n.last_order_date > h.last_order_date THEN n.last_order_date
            ELSE h.last_order_date
        END AS last_order_date,                                                   -- 最近下单日期
        CASE
            WHEN h.first_visit_date IS NULL OR n.first_visit_date < h.first_visit_date THEN n.first_visit_date
            ELSE h.first_visit_date
        END AS first_visit_date,                                                  -- 首次到访（核销）日期
        CASE
            WHEN h.last_visit_date IS NULL OR n.last_visit_date > h.last_visit_date THEN n.last_visit_date
            ELSE h.last_visit_date
        END AS last_visit_date,                                                   -- 最近到访日期
        COALESCE(h.order_qty, 0) + COALESCE(n.order_qty, 0)            AS order_qty,  -- 累计订单数
        COALESCE(h.visit_qty, 0) + COALESCE(n.visit_qty, 0)            AS visit_qty,  -- 累计到访次数
        -- 近似：跨日同一景区会重复计；精确去重需按 游客 × 景区 累计表
        COALESCE(h.visit_scenic_qty, 0) + COALESCE(n.visit_scenic_qty, 0) AS visit_scenic_qty  -- 累计到访景区数
    FROM n
    FULL OUTER JOIN dim.dim_cus_tourist_df h ON h.tourist_key = n.tourist_key     -- 当前维表（昨日结果）
    LEFT JOIN auth au ON au.tourist_key = COALESCE(n.tourist_key, h.tourist_key)
)
SELECT
    tourist_key, id_card_type, gender, birth_year,
    CASE
        WHEN birth_year IS NULL THEN '未知'
        WHEN YEAR(CURRENT_DATE()) - birth_year <= 7 THEN '0-7'
        WHEN YEAR(CURRENT_DATE()) - birth_year <= 17 THEN '8-17'
        WHEN YEAR(CURRENT_DATE()) - birth_year <= 27 THEN '18-27'
         WHEN YEAR(CURRENT_DATE()) - birth_year <= 40 THEN '28-40'
             WHEN YEAR(CURRENT_DATE()) - birth_year <= 60 THEN '41-60' ELSE '61+' END AS age_group,  -- 年龄段（按统计日）
    source_province_code, source_city_code, phone_province_code, phone_hash, real_name_flag,
    first_order_date,                                                             -- 首次下单日期
    last_order_date,                                                              -- 最近下单日期
    first_visit_date,                                                             -- 首次到访（核销）日期
    last_visit_date,                                                              -- 最近到访日期
    order_qty,                                                                    -- 累计订单数
    visit_qty,                                                                    -- 累计到访次数
    visit_scenic_qty,                                                             -- 累计到访景区数
    DATE_FORMAT(CURRENT_TIMESTAMP(), 'yyyy-MM-dd HH:mm:ss') AS etl_time           -- ETL 加载时间
FROM m;

INSERT OVERWRITE TABLE dim.dim_cus_tourist_df                                     -- 整表覆盖写入
SELECT * FROM tmp.dim_cus_tourist_df_${bizdate};

DROP TABLE IF EXISTS tmp.dim_cus_tourist_df_${bizdate};
