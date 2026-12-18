-- dws.dws_cus_customer_lifetime_df  游客累计至今汇总
-- 粒度：travel_date（快照日）× buyer_customer_id × seller_tenant_id
-- 来源：dim_cus_customer_zip + dwd_ord_order_di
-- 生成方式：手写（结构不适合按字段自动翻译）；业务规则：
--   · 累计口径用「昨日快照 + 今日增量」滚动，不回扫全部历史；首次上线需按日期顺序回刷一次
--   · 首次 / 最近支付日、累计单数 / 金额：昨日快照与今日支付合并；近 30 天：读 30 个日分区
--   · 复购（buyer_type = 1）：近 30 天支付子单数 ≥ 2
--   · 支付买家：真人买家（customer_type = REAL），剔除匿名与商户代下单占位买家；本行（游客 × 商户）有支付记 1
--   · 老客买家：今日支付、且首次支付早于今日
-- 性能：
--   · 只读 T-1 一个快照分区 + 30 个日汇总分区；游客维表只取当前版本的 REAL 账号

WITH today AS (                                                                   -- 今日支付：支付时间在今日的子单（当日分区里还有今天只改了别的字段的旧单，按支付日期过滤）
    SELECT buyer_customer_id, seller_tenant_id,
           COUNT(order_no) AS pay_order_qty,                                      -- 支付子单数
           SUM(unit_price_amt * buy_ticket_qty) AS pay_amt                        -- 支付金额（GMV）
    FROM (SELECT order_no, buyer_customer_id, seller_tenant_id, unit_price_amt, buy_ticket_qty,
                 ROW_NUMBER() OVER (PARTITION BY order_no ORDER BY travel_date DESC) AS rn  -- 去重序号（1 = 最新）｜同一子单取最新分区
          FROM dwd.dwd_ord_order_di
          WHERE travel_date = '${bizdate}'                                        -- 只取当日分区
            AND DATE_FORMAT(pay_time, 'yyyyMMdd') = '${bizdate}'
            AND buyer_customer_id IS NOT NULL) o
    WHERE rn = 1
    GROUP BY buyer_customer_id, seller_tenant_id                                  -- 按粒度键汇总
),
prev AS (                                                                         -- 昨日快照
    SELECT buyer_customer_id,                                                     -- 买家游客ID
           seller_tenant_id,                                                      -- 卖家租户ID
           first_pay_date,                                                        -- 首次支付日期
           last_pay_date,                                                         -- 最近支付日期
           total_pay_order_qty,                                                   -- 累计支付单数
           total_pay_amt                                                          -- 累计支付金额
    FROM dws.dws_cus_customer_lifetime_df
    WHERE travel_date = DATE_FORMAT(DATE_SUB(TO_DATE('${bizdate}', 'yyyyMMdd'), 1), 'yyyyMMdd')
),
d30 AS (                                                                          -- 近 30 天（含今日）支付的子单：支付日一定有变更，扫近 30 个分区即可覆盖；按子单去重
    SELECT buyer_customer_id, seller_tenant_id,
           COUNT(order_no) AS pay_order_30d_qty,                                  -- 近30天支付单数
           SUM(unit_price_amt * buy_ticket_qty) AS pay_30d_amt                    -- 近30天支付金额
    FROM (SELECT order_no, buyer_customer_id, seller_tenant_id, unit_price_amt, buy_ticket_qty,
                 ROW_NUMBER() OVER (PARTITION BY order_no ORDER BY travel_date DESC) AS rn  -- 去重序号（1 = 最新）｜同一子单取最新分区
          FROM dwd.dwd_ord_order_di
          WHERE travel_date BETWEEN DATE_FORMAT(DATE_SUB(TO_DATE('${bizdate}', 'yyyyMMdd'), 29), 'yyyyMMdd')
            AND '${bizdate}'
            AND DATE_FORMAT(pay_time, 'yyyyMMdd') BETWEEN DATE_FORMAT(DATE_SUB(TO_DATE('${bizdate}', 'yyyyMMdd'), 29), 'yyyyMMdd')
            AND '${bizdate}'
            AND buyer_customer_id IS NOT NULL) o
    WHERE rn = 1
    GROUP BY buyer_customer_id, seller_tenant_id                                  -- 按粒度键汇总
),
real_buyer AS (                                                                   -- 真人账号
    SELECT customer_id FROM dim.dim_cus_customer_zip
    WHERE travel_date = '${bizdate}' AND end_date = '9999-12-31' AND customer_type = 'REAL'  -- 取当日分区里的拉链当前有效版本
),
m AS (
    SELECT COALESCE(t.buyer_customer_id, p.buyer_customer_id) AS buyer_customer_id,  -- 买家游客ID
           COALESCE(t.seller_tenant_id, p.seller_tenant_id) AS seller_tenant_id,  -- 卖家租户ID
           COALESCE(p.first_pay_date,                                             -- 首次支付日期
                    IF(t.buyer_customer_id IS NOT NULL, '${bizdate_dash}', NULL)) AS first_pay_date,  -- 首次支付日期
           IF(t.buyer_customer_id IS NOT NULL, '${bizdate_dash}', p.last_pay_date) AS last_pay_date,  -- 最近支付日期
           COALESCE(p.total_pay_order_qty, 0) + COALESCE(t.pay_order_qty, 0) AS total_pay_order_qty,  -- 累计支付单数
           COALESCE(p.total_pay_amt, 0) + COALESCE(t.pay_amt, 0) AS total_pay_amt,  -- 累计支付金额
           t.buyer_customer_id IS NOT NULL AS paid_today                          -- 当日是否有支付
    FROM today t
    FULL OUTER JOIN prev p
      ON p.buyer_customer_id = t.buyer_customer_id AND p.seller_tenant_id = t.seller_tenant_id  -- 按 buyer_customer_id、seller_tenant_id 关联
)
INSERT OVERWRITE TABLE dws.dws_cus_customer_lifetime_df PARTITION (travel_date = '${bizdate}')  -- 写入当日分区
SELECT /*+ BROADCAST(r) */
    m.buyer_customer_id,                                                          -- 买家游客ID
    m.seller_tenant_id,                                                           -- 卖家租户ID
    m.first_pay_date,                                                             -- 首次支付日期
    m.last_pay_date,                                                              -- 最近支付日期
    m.total_pay_order_qty,                                                        -- 累计支付单数
    m.total_pay_amt,                                                              -- 累计支付金额
    COALESCE(d.pay_order_30d_qty, 0)                                              AS pay_order_30d_qty,  -- 近30天支付单数
    COALESCE(d.pay_30d_amt, 0)                                                    AS pay_30d_amt,  -- 近30天支付金额
    CAST(IF(COALESCE(d.pay_order_30d_qty, 0) >= 2, 1, 0) AS TINYINT)              AS buyer_type,  -- 买家类型
    IF(m.paid_today AND r.customer_id IS NOT NULL, 1, 0)                          AS pay_buyer_qty,  -- 支付买家数
    TO_BITMAP(IF(m.paid_today AND r.customer_id IS NOT NULL, m.buyer_customer_id, NULL)) AS pay_buyer_bitmap,  -- 支付买家数去重位图
    IF(                                                                           -- 老客买家数
        m.paid_today AND r.customer_id IS NOT NULL AND m.first_pay_date < '${bizdate_dash}',
        1,
        0
    ) AS repeat_buyer_qty,                                                        -- 老客买家数
    TO_BITMAP(IF(                                                                 -- 老客买家数去重位图
        m.paid_today AND r.customer_id IS NOT NULL AND m.first_pay_date < '${bizdate_dash}',
        m.buyer_customer_id,                                                      -- 买家游客ID
        NULL
    )) AS repeat_buyer_bitmap,                                                    -- 老客买家数去重位图
    CURRENT_TIMESTAMP() AS etl_time                                               -- ETL 加载时间
FROM m
LEFT JOIN d30 d ON d.buyer_customer_id = m.buyer_customer_id AND d.seller_tenant_id = m.seller_tenant_id
LEFT JOIN real_buyer r ON r.customer_id = m.buyer_customer_id;
