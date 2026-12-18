-- dwd.dwd_inv_stock_change_di  库存变动明细（库存池 / UNIT 资源）
-- 粒度：1行=1次库存变动（库存池数量变化，或 UNIT 资源状态变化）
-- 库存池数量变化与 UNIT 资源状态变化都是「库存变动」：库存池、SKU、子单、场次 / 房型、变动时间等列一致，合成一张；change_object 区分对象
-- 合并：「库存池变动明细」、「座位/房间锁定释放明细」（各自加工逻辑原样保留为 CTE，按统一列 UNION ALL）
-- 置空列：多个源表 UNION ALL 归一时，某源表没有的字段置空（各源表字段对照见各分支）
WITH
inventory_pool_chg AS (                                                           -- 主表「库存池」：保留每条变更记录，只取用到的列
  SELECT available_quantity, binlog_time, create_time, dimension_key, frozen_quantity, id, pool_no,
         pool_status, pool_type, sku_id, tenant_id, total_quantity, update_time
  FROM ods.ods_inv_inventory_pool_di
  WHERE travel_date = '${bizdate}'                                                -- 只取当日分区
),
pool_change_rows AS (                                                             -- 原「库存池变动明细」的加工结果
    SELECT
      inventory_pool_chg.id                                        AS pool_id,    -- 库存池ID（源表主键 id）
      inventory_pool_chg.pool_no                                   AS pool_no,    -- 库存池编号
      inventory_pool_chg.sku_id                                    AS sku_id,     -- SKU ID
      inventory_pool_chg.pool_type                                 AS pool_type,  -- 池类型
      inventory_pool_chg.pool_status                               AS pool_status,  -- 池状态
      inventory_pool_chg.tenant_id                                 AS tenant_id,  -- 租户ID（分库维度）
      inventory_pool_chg.create_time                               AS create_time,  -- 创建时间
      inventory_pool_chg.update_time                               AS update_time,  -- 更新时间
      CASE                                                                        -- 变动类型｜口径：冻结增、可售减 = 预扣；冻结减、可售增 = 回滚；冻结减、可售不变 = 确认（转已售）；其余 = 人工调整
          WHEN (inventory_pool_chg.frozen_quantity - LAG(inventory_pool_chg.frozen_quantity)
              OVER (PARTITION BY inventory_pool_chg.id ORDER BY inventory_pool_chg.binlog_time)) > 0
                  AND (inventory_pool_chg.available_quantity
                      - LAG(inventory_pool_chg.available_quantity)
                          OVER (PARTITION BY inventory_pool_chg.id ORDER BY inventory_pool_chg.binlog_time)) < 0 THEN 'PRE_DEDUCT'
          WHEN (inventory_pool_chg.frozen_quantity - LAG(inventory_pool_chg.frozen_quantity)
              OVER (PARTITION BY inventory_pool_chg.id ORDER BY inventory_pool_chg.binlog_time)) < 0
                  AND (inventory_pool_chg.available_quantity
                      - LAG(inventory_pool_chg.available_quantity)
                          OVER (PARTITION BY inventory_pool_chg.id ORDER BY inventory_pool_chg.binlog_time)) > 0 THEN 'ROLLBACK'
          WHEN (inventory_pool_chg.frozen_quantity - LAG(inventory_pool_chg.frozen_quantity)
              OVER (PARTITION BY inventory_pool_chg.id ORDER BY inventory_pool_chg.binlog_time)) < 0
                  AND COALESCE((inventory_pool_chg.available_quantity
                      - LAG(inventory_pool_chg.available_quantity) OVER (PARTITION BY inventory_pool_chg.id ORDER BY inventory_pool_chg.binlog_time)),
              0) = 0 THEN 'CONFIRM'
          ELSE 'ADJUST'
      END AS change_type,                                                         -- 变动类型
      u.order_no AS order_no,                                                     -- 引起变动的子单号｜口径：UNIT 池（座位 / 房间）：同一事务内资源个体被锁定的子单号（与池变更 binlog 时间一致）；COUNTING 池源表不记录订单，为空
      GET_JSON_OBJECT(inventory_pool_chg.dimension_key, '$.date')  AS play_date,  -- 库存日期
      GET_JSON_OBJECT(inventory_pool_chg.dimension_key, '$.roomType') AS room_type_code,  -- 房型编码（酒店）
      GET_JSON_OBJECT(inventory_pool_chg.dimension_key, '$.showTime') AS show_time,  -- 场次时间（演出）
      LAG(inventory_pool_chg.total_quantity) OVER (PARTITION BY inventory_pool_chg.id ORDER BY inventory_pool_chg.binlog_time) AS before_total_qty,  -- 变动前总库存
      inventory_pool_chg.total_quantity                            AS after_total_qty,  -- 变动后总库存
      (inventory_pool_chg.total_quantity) - (LAG(inventory_pool_chg.total_quantity)  -- 总库存变化量
          OVER (PARTITION BY inventory_pool_chg.id ORDER BY inventory_pool_chg.binlog_time)) AS total_change_qty,  -- 总库存变化量
      inventory_pool_chg.available_quantity - LAG(inventory_pool_chg.available_quantity)  -- 可售库存变化量
          OVER (PARTITION BY inventory_pool_chg.id ORDER BY inventory_pool_chg.binlog_time) AS available_change_qty,  -- 可售库存变化量
      inventory_pool_chg.frozen_quantity - LAG(inventory_pool_chg.frozen_quantity)  -- 冻结库存变化量
          OVER (PARTITION BY inventory_pool_chg.id ORDER BY inventory_pool_chg.binlog_time) AS frozen_change_qty,  -- 冻结库存变化量
      inventory_pool_chg.binlog_time                               AS change_time,  -- 变动时间
      CURRENT_TIMESTAMP()                                          AS etl_time    -- ETL 加载时间
    FROM inventory_pool_chg
    LEFT JOIN (SELECT pool_no, binlog_time, MAX(order_no) AS order_no FROM ods.ods_inv_inventory_unit_di  -- 关联「UNIT池资源（座位/房间/舱位）」，取 引起变动的子单号
               WHERE travel_date = '${bizdate}' AND order_no <> '' GROUP BY pool_no, binlog_time) u  -- 只取当日分区，并按条件过滤｜UNIT 池资源个体：同一事务锁定 / 释放的子单号
      ON u.pool_no = inventory_pool_chg.pool_no AND u.binlog_time = inventory_pool_chg.binlog_time  -- 按 pool_no、binlog_time 关联｜按池号 + 事务时间对齐，一次变更一行不放大  -- 按 pool_no 关联
),
inventory_unit_chg AS (                                                           -- 主表「UNIT池资源（座位/房间/舱位）」：保留每条变更记录，只取用到的列
  SELECT binlog_time, create_time, id, metadata, order_no, pool_no, tenant_id, unit_no, unit_status,
         update_time                                                              -- 更新时间
  FROM ods.ods_inv_inventory_unit_di
  WHERE travel_date = '${bizdate}'                                                -- 只取当日分区
),
pool_dim AS (                                                                     -- 「库存池维度」当日数据，只取用到的列
  SELECT pool_no, sku_id
  FROM dim.dim_inv_pool_df
  WHERE travel_date = '${bizdate}'                                                -- 只取当日分区
),
unit_change_rows AS (                                                             -- 原「座位/房间锁定释放明细」的加工结果
    SELECT  /*+ BROADCAST(pool_dim) */
      inventory_unit_chg.id                                        AS unit_id,    -- UNIT池资源
      inventory_unit_chg.unit_no                                   AS unit_no,    -- 资源个体编号（座位号/房号/舱位号）
      inventory_unit_chg.pool_no                                   AS pool_no,    -- 归属库存池编号
      inventory_unit_chg.unit_status                               AS unit_status,  -- 状态
      inventory_unit_chg.order_no                                  AS order_no,   -- 引起变动的子单号｜锁定子单号
      inventory_unit_chg.tenant_id                                 AS tenant_id,  -- 租户ID（分库维度）
      inventory_unit_chg.create_time                               AS create_time,  -- 创建时间
      inventory_unit_chg.update_time                               AS update_time,  -- 更新时间
      pool_dim.sku_id                                              AS sku_id,     -- SKU ID
      GET_JSON_OBJECT(inventory_unit_chg.metadata, '$.seatLevel')  AS seat_level_code,  -- 座位等级
      GET_JSON_OBJECT(inventory_unit_chg.metadata, '$.roomType')   AS room_type_code,  -- 房型编码（酒店）｜房型编码
      LAG(inventory_unit_chg.unit_status) OVER (PARTITION BY inventory_unit_chg.id ORDER BY inventory_unit_chg.binlog_time) AS before_status,  -- 变更前状态
      inventory_unit_chg.unit_status                               AS after_status,  -- 变更后状态
      1                                                            AS unit_change_qty,  -- 变更次数
      inventory_unit_chg.binlog_time                               AS change_time,  -- 变动时间｜变更时间
      CURRENT_TIMESTAMP()                                          AS etl_time    -- ETL 加载时间
    FROM inventory_unit_chg
    LEFT JOIN pool_dim                                                            -- 关联「库存池维度」，取 SKU ID
      ON pool_dim.pool_no = inventory_unit_chg.pool_no                            -- 按 pool_no 关联
)
INSERT OVERWRITE TABLE dwd.dwd_inv_stock_change_di PARTITION (travel_date = '${bizdate}')  -- 写入当日分区
SELECT 'POOL' AS change_object,                                                   -- 变动对象
       pool_id,                                                                   -- 库存池ID（源表主键 id）
       pool_no,                                                                   -- 库存池编号
       sku_id,                                                                    -- SKU ID
       pool_type,                                                                 -- 池类型
       pool_status,                                                               -- 池状态
       tenant_id,                                                                 -- 租户ID（分库维度）
       create_time,                                                               -- 创建时间
       update_time,                                                               -- 更新时间
       change_type,                                                               -- 变动类型
       order_no,                                                                  -- 引起变动的子单号
       play_date,                                                                 -- 库存日期
       room_type_code,                                                            -- 房型编码（酒店）
       show_time,                                                                 -- 场次时间（演出）
       before_total_qty,                                                          -- 变动前总库存
       after_total_qty,                                                           -- 变动后总库存
       total_change_qty,                                                          -- 总库存变化量
       available_change_qty,                                                      -- 可售库存变化量
       frozen_change_qty,                                                         -- 冻结库存变化量
       change_time,                                                               -- 变动时间
       CAST(NULL AS BIGINT) AS unit_id,                                           -- UNIT池资源：此源表无此字段，置空
       CAST(NULL AS STRING) AS unit_no,                                           -- 资源个体编号：此源表无此字段，置空
       CAST(NULL AS STRING) AS unit_status,                                       -- 状态：此源表无此字段，置空
       CAST(NULL AS STRING) AS seat_level_code,                                   -- 座位等级：此源表无此字段，置空
       CAST(NULL AS STRING) AS before_status,                                     -- 变更前状态：此源表无此字段，置空
       CAST(NULL AS STRING) AS after_status,                                      -- 变更后状态：此源表无此字段，置空
       CAST(NULL AS BIGINT) AS unit_change_qty,                                   -- 变更次数：此源表无此字段，置空
       CURRENT_TIMESTAMP() AS etl_time                                            -- ETL 加载时间
FROM pool_change_rows
UNION ALL
SELECT 'UNIT' AS change_object,                                                   -- 变动对象
       CAST(NULL AS BIGINT) AS pool_id,                                           -- 库存池ID（源表主键 id）：此源表无此字段，置空
       pool_no,                                                                   -- 库存池编号
       sku_id,                                                                    -- SKU ID
       CAST(NULL AS STRING) AS pool_type,                                         -- 池类型：此源表无此字段，置空
       CAST(NULL AS STRING) AS pool_status,                                       -- 池状态：此源表无此字段，置空
       tenant_id,                                                                 -- 租户ID（分库维度）
       create_time,                                                               -- 创建时间
       update_time,                                                               -- 更新时间
       CAST(NULL AS STRING) AS change_type,                                       -- 变动类型：此源表无此字段，置空
       order_no,                                                                  -- 引起变动的子单号
       CAST(NULL AS STRING) AS play_date,                                         -- 库存日期：此源表无此字段，置空
       room_type_code,                                                            -- 房型编码（酒店）
       CAST(NULL AS STRING) AS show_time,                                         -- 场次时间（演出）：此源表无此字段，置空
       CAST(NULL AS BIGINT) AS before_total_qty,                                  -- 变动前总库存：此源表无此字段，置空
       CAST(NULL AS BIGINT) AS after_total_qty,                                   -- 变动后总库存：此源表无此字段，置空
       CAST(NULL AS BIGINT) AS total_change_qty,                                  -- 总库存变化量：此源表无此字段，置空
       CAST(NULL AS BIGINT) AS available_change_qty,                              -- 可售库存变化量：此源表无此字段，置空
       CAST(NULL AS BIGINT) AS frozen_change_qty,                                 -- 冻结库存变化量：此源表无此字段，置空
       change_time,                                                               -- 变动时间
       unit_id,                                                                   -- UNIT池资源
       unit_no,                                                                   -- 资源个体编号
       unit_status,                                                               -- 状态
       seat_level_code,                                                           -- 座位等级
       before_status,                                                             -- 变更前状态
       after_status,                                                              -- 变更后状态
       unit_change_qty,                                                           -- 变更次数
       CURRENT_TIMESTAMP() AS etl_time                                            -- ETL 加载时间
FROM unit_change_rows;
