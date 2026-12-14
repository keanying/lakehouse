-- dwd.dwd_ord_status_log_di  订单状态流转明细（子单 / 票）
-- 粒度：1行=1次子单或票的状态变更
-- 子单与票的状态变更是同一个「状态流转」过程，列完全一致（票多一个票号），合成一张；status_object 区分对象，汇总时按它过滤
-- 合并：「子单状态流转明细」、「票状态流转明细」（各自加工逻辑原样保留为 CTE，按统一列 UNION ALL）
-- 置空列：多个源表 UNION ALL 归一时，某源表没有的字段置空（各源表字段对照见各分支）
WITH
order_chg AS (                                                                    -- 主表「子单」：保留每条变更记录，只取用到的列
  SELECT binlog_time, id, order_group_no, order_no, order_status, seller_tenant_id, sku_id, tenant_id
  FROM ods.ods_ord_order_di
  WHERE travel_date = '${bizdate}'                                                -- 只取当日分区
),
order_status_log_rows AS (                                                        -- 原「子单状态流转明细」的加工结果
    SELECT
      order_chg.order_no                                           AS order_no,   -- 子单号
      order_chg.order_group_no                                     AS order_group_no,  -- 所属聚合单号
      order_chg.seller_tenant_id                                   AS seller_tenant_id,  -- 卖家租户ID
      order_chg.sku_id                                             AS sku_id,     -- SKU ID
      LAG(order_chg.order_status) OVER (PARTITION BY order_chg.id ORDER BY order_chg.binlog_time) AS before_status,  -- 变更前状态
      order_chg.order_status                                       AS after_status,  -- 变更后状态
      order_chg.binlog_time                                        AS change_time,  -- 状态变更时间
      1                                                            AS status_change_qty,  -- 状态变更次数
      (UNIX_TIMESTAMP(order_chg.binlog_time) - UNIX_TIMESTAMP(LAG(order_chg.binlog_time)  -- 前一状态停留时长（分钟）
          OVER (PARTITION BY order_chg.id ORDER BY order_chg.binlog_time))) / 60 AS stay_minute_qty,  -- 前一状态停留时长（分钟）
      order_chg.tenant_id                                          AS tenant_id,  -- 租户ID（分库维度）
      CURRENT_TIMESTAMP()                                          AS etl_time    -- ETL 加载时间
    FROM order_chg
),
ticket_chg AS (                                                                   -- 主表「票」：保留每条变更记录，只取用到的列
  SELECT binlog_time, id, order_no, tenant_id, ticket_no, ticket_status
  FROM ods.ods_ord_ticket_di
  WHERE travel_date = '${bizdate}'                                                -- 只取当日分区
),
ticket_dtl AS (                                                                   -- 「票明细（出票）」当日数据，只取用到的列
  SELECT order_group_no, seller_tenant_id, sku_id, ticket_id
  FROM dwd.dwd_ord_ticket_di
  WHERE travel_date = '${bizdate}'                                                -- 只取当日分区
),
ticket_status_log_rows AS (                                                       -- 原「票状态流转明细」的加工结果
    SELECT
      ticket_chg.ticket_no                                         AS ticket_no,  -- 票号
      ticket_chg.order_no                                          AS order_no,   -- 所属子单号
      ticket_dtl.order_group_no                                    AS order_group_no,  -- 所属聚合单号
      ticket_dtl.seller_tenant_id                                  AS seller_tenant_id,  -- 卖家租户ID
      ticket_dtl.sku_id                                            AS sku_id,     -- SKU ID
      LAG(ticket_chg.ticket_status) OVER (PARTITION BY ticket_chg.id ORDER BY ticket_chg.binlog_time) AS before_status,  -- 变更前状态
      ticket_chg.ticket_status                                     AS after_status,  -- 变更后状态
      ticket_chg.binlog_time                                       AS change_time,  -- 状态变更时间
      1                                                            AS status_change_qty,  -- 状态变更次数
      (UNIX_TIMESTAMP(ticket_chg.binlog_time) - UNIX_TIMESTAMP(LAG(ticket_chg.binlog_time)  -- 前一状态停留时长（分钟）
          OVER (PARTITION BY ticket_chg.id ORDER BY ticket_chg.binlog_time))) / 60 AS stay_minute_qty,  -- 前一状态停留时长（分钟）
      ticket_chg.tenant_id                                         AS tenant_id,  -- 租户ID（分库维度）
      CURRENT_TIMESTAMP()                                          AS etl_time    -- ETL 加载时间
    FROM ticket_chg
    LEFT JOIN ticket_dtl                                                          -- 关联「票明细（出票）」，取 所属聚合单号、卖家租户ID、SKU ID
      ON ticket_dtl.ticket_id = ticket_chg.id                                     -- 按 id→ticket_id 关联
)
INSERT OVERWRITE TABLE dwd.dwd_ord_status_log_di PARTITION (travel_date = '${bizdate}')  -- 写入当日分区
SELECT 'ORDER' AS status_object,                                                  -- 变更对象
       order_no,                                                                  -- 子单号
       order_group_no,                                                            -- 所属聚合单号
       seller_tenant_id,                                                          -- 卖家租户ID
       sku_id,                                                                    -- SKU ID
       before_status,                                                             -- 变更前状态
       after_status,                                                              -- 变更后状态
       change_time,                                                               -- 状态变更时间
       status_change_qty,                                                         -- 状态变更次数
       stay_minute_qty,                                                           -- 前一状态停留时长（分钟）
       tenant_id,                                                                 -- 租户ID（分库维度）
       CAST(NULL AS STRING) AS ticket_no,                                         -- 票号：此源表无此字段，置空
       CURRENT_TIMESTAMP() AS etl_time                                            -- ETL 加载时间
FROM order_status_log_rows
UNION ALL
SELECT 'TICKET' AS status_object,                                                 -- 变更对象
       order_no,                                                                  -- 子单号
       order_group_no,                                                            -- 所属聚合单号
       seller_tenant_id,                                                          -- 卖家租户ID
       sku_id,                                                                    -- SKU ID
       before_status,                                                             -- 变更前状态
       after_status,                                                              -- 变更后状态
       change_time,                                                               -- 状态变更时间
       status_change_qty,                                                         -- 状态变更次数
       stay_minute_qty,                                                           -- 前一状态停留时长（分钟）
       tenant_id,                                                                 -- 租户ID（分库维度）
       ticket_no,                                                                 -- 票号
       CURRENT_TIMESTAMP() AS etl_time                                            -- ETL 加载时间
FROM ticket_status_log_rows;
