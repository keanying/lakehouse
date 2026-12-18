-- dwd.dwd_ord_ticket_di  票明细（出票）
-- 粒度：1行=1张票（ticket_no）
-- 来源：ods_ord_order_di + ods_ord_order_group_di + ods_ord_ticket_di + ods_ord_verify_record_di + dim_prd_sku_zip
-- 生成方式：Spark SQL / Hive；字段 27 个：直接翻译 21 · 规则翻译 6 · 待确认 0
-- 主表增量先去重再关联；每个 WITH 逻辑块只取用到的列并先过滤分区

WITH   -- WITH
ticket_rn AS (                                                                 -- 「票」当日增量，同一主键按 binlog 时间倒序编号
  SELECT create_time, id, metadata, order_no, pass_policy, tenant_id, ticket_no, ticket_status,   -- 创建时间、主键ID、资源属性（座位等级/房型等）、子单号、放行策略（从SKU继承）、租户ID、归属票号、票状态
         update_time, valid_end, valid_start, binlog_op_type,   -- 更新时间、权益有效期终止（毫秒精度）、权益有效期起始、变更类型
         ROW_NUMBER() OVER (PARTITION BY id ORDER BY binlog_time DESC) AS rn   -- 去重序号（1 = 最新）
  FROM ods.ods_ord_ticket_di   -- 读「票」
  WHERE travel_date = '${bizdate}'                                             -- 只取当日分区
),
ticket_latest AS (                                                             -- 「票」每个主键只保留最新一条，剔除已删除记录
  SELECT create_time, id, metadata, order_no, pass_policy, tenant_id, ticket_no, ticket_status,   -- 创建时间、主键ID、资源属性（座位等级/房型等）、子单号、放行策略（从SKU继承）、租户ID、归属票号、票状态
         update_time, valid_end, valid_start   -- 更新时间、权益有效期终止（毫秒精度）、权益有效期起始
  FROM ticket_rn   -- 读上一步 ticket_rn
  WHERE rn = 1   -- 每个键只留最新一版
    AND binlog_op_type <> 'D'                                                  -- 剔除源库已删除的记录
),
order_dtl AS (                                                                 -- 子单属性直接取 ODS 子单 + 聚合单（近 400 天按主键取最新），不再经由 DWD 子单明细
  SELECT o.order_no, o.order_group_no, o.seller_tenant_id, o.sku_id, s.spu_id,   -- 子单号、归属聚合单号、卖家租户ID、SKU ID、产品(SPU)ID
         ROUND(o.unit_price / 100, 6) AS unit_price_amt,                       -- 票分摊单价（元）
         GET_JSON_OBJECT(o.sale_dims, '$.date') AS play_date,                  -- 游玩日期
         g.channel_id, g.buyer_customer_id   -- 入口渠道ID、买家游客ID
  FROM (   -- 读子查询结果
        SELECT order_no,                                                       -- 归属子单号
               order_group_no,                                                 -- 所属聚合单号
               seller_tenant_id,                                               -- 卖家租户ID
               sku_id,                                                         -- SKU ID
               unit_price,   -- 单价（分）
               sale_dims,   -- 用户选择的售卖维度快照
               binlog_op_type,   -- 变更类型
               ROW_NUMBER() OVER (PARTITION BY id ORDER BY binlog_time DESC) AS rn  -- 去重序号（1 = 最新）
        FROM ods.ods_ord_order_di WHERE travel_date >= DATE_FORMAT(DATE_SUB(TO_DATE('${bizdate}', 'yyyyMMdd'), 400), 'yyyyMMdd')   -- 读「子单」；分区裁剪：只扫近 400 天
            AND order_no IN (SELECT order_no FROM ticket_latest)   -- 只取子查询里出现的键
  ) o
  LEFT JOIN (   -- 关联子查询（左关联：没匹配上也保留）
        SELECT order_group_no,                                                 -- 所属聚合单号
               channel_id,                                                     -- 入口渠道ID
               buyer_customer_id,                                              -- 买家游客ID
               binlog_op_type,   -- 变更类型
               ROW_NUMBER() OVER (PARTITION BY id ORDER BY binlog_time DESC) AS rn  -- 去重序号（1 = 最新）
        FROM ods.ods_ord_order_group_di WHERE travel_date >= DATE_FORMAT(DATE_SUB(TO_DATE('${bizdate}', 'yyyyMMdd'), 400), 'yyyyMMdd')   -- 读「聚合单」；分区裁剪：只扫近 400 天
  ) g ON g.order_group_no = o.order_group_no AND g.rn = 1 AND g.binlog_op_type <> 'D'  -- 剔除源库已删除的记录
  LEFT JOIN (SELECT sku_id, spu_id FROM dim.dim_prd_sku_zip WHERE travel_date = '${bizdate}' AND end_date = '9999-12-31') s  -- 关联「SKU维度」按键聚合
    ON s.sku_id = o.sku_id                                                     -- 按 sku_id 关联
  WHERE o.rn = 1 AND o.binlog_op_type <> 'D'                                   -- 剔除源库已删除的记录
),
verify_dtl AS (                                                                -- 首次核销时间直接取 ODS 核销记录（断开 票 → 核销 → 票 的循环）
  SELECT ticket_no, MIN(create_time) AS first_verify_time                      -- 首次核销时间
  FROM ods.ods_ord_verify_record_di   -- 读「核销记录」
  WHERE travel_date >= DATE_FORMAT(DATE_SUB(TO_DATE('${bizdate}', 'yyyyMMdd'), 400), 'yyyyMMdd')   -- 分区裁剪：只扫近 400 天
    AND verify_result = 'SUCCESS' AND binlog_op_type <> 'D'                    -- 剔除源库已删除的记录
  GROUP BY ticket_no                                                           -- 按粒度键汇总
)
INSERT OVERWRITE TABLE dwd.dwd_ord_ticket_di PARTITION (travel_date = '${bizdate}')  -- 写入当日分区
SELECT
  ticket_latest.id                                       AS ticket_id,         -- 票ID（源表主键 id）
  ticket_latest.ticket_no                                AS ticket_no,         -- 票号
  ticket_latest.order_no                                 AS order_no,          -- 归属子单号
  ticket_latest.ticket_status                            AS ticket_status,     -- 票状态
  ticket_latest.valid_start                              AS valid_start_time,  -- 有效期起始
  ticket_latest.valid_end                                AS valid_end_time,    -- 有效期终止（毫秒精度）
  ticket_latest.pass_policy                              AS pass_policy_type,  -- 放行策略（从SKU继承）
  ticket_latest.tenant_id                                AS tenant_id,         -- 租户ID（分库维度）
  ticket_latest.create_time                              AS create_time,       -- 创建时间
  ticket_latest.update_time                              AS update_time,       -- 更新时间
  order_dtl.order_group_no                               AS order_group_no,    -- 所属聚合单号
  order_dtl.seller_tenant_id                             AS seller_tenant_id,  -- 卖家租户ID
  order_dtl.sku_id                                       AS sku_id,            -- SKU ID
  order_dtl.spu_id                                       AS spu_id,            -- 产品(SPU)ID
  order_dtl.channel_id                                   AS channel_id,        -- 入口渠道ID
  order_dtl.buyer_customer_id                            AS buyer_customer_id,  -- 买家游客ID
  order_dtl.play_date                                    AS play_date,         -- 游玩日期
  DATE_FORMAT(ticket_latest.valid_end, 'yyyyMMdd')       AS valid_end_date,    -- 有效期截止日期
  GET_JSON_OBJECT(ticket_latest.metadata, '$.seatInfo')  AS seat_no,           -- 座位号（演出/场馆）
  GET_JSON_OBJECT(ticket_latest.metadata, '$.cabinInfo') AS cabin_no,          -- 舱位号（游船）
  GET_JSON_OBJECT(ticket_latest.metadata, '$.schedule')  AS schedule_time,     -- 场次/班次时间
  order_dtl.unit_price_amt                               AS unit_price_amt,    -- 票分摊单价（元）
  1                                                      AS ticket_qty,        -- 票数
  CASE                                                                         -- 是否延迟激活｜口径：有效期起始为空或默认值（首次核销时回填）即延迟激活
      WHEN ticket_latest.valid_start IS NULL OR ticket_latest.valid_start = '' OR ticket_latest.valid_start LIKE '1970-01-01%' THEN 1
      ELSE 0
  END AS delay_active_type,                                                    -- 是否延迟激活
  verify_dtl.first_verify_time AS first_verify_time,                           -- 首次核销时间｜口径：近 400 天核销成功记录的最早时间
  ticket_latest.create_time                              AS issue_time,        -- 出票时间
  CURRENT_TIMESTAMP()                                    AS etl_time           -- ETL 加载时间
FROM ticket_latest   -- 读上一步 ticket_latest
LEFT JOIN order_dtl                                                            -- 关联「子单明细」，取 所属聚合单号、卖家租户ID、SKU ID、产品(SPU)ID、入口渠道ID 等 8 个字段
  ON order_dtl.order_no = ticket_latest.order_no                               -- 按 order_no 关联
LEFT JOIN verify_dtl                                                           -- 关联「核销明细（权益级）」，取 首次核销时间
  ON verify_dtl.ticket_no = ticket_latest.ticket_no;                           -- 按 ticket_no 关联
