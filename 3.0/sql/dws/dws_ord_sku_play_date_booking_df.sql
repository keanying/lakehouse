-- dws.dws_ord_sku_play_date_booking_df  SKU×游玩日 预订存量快照
-- 粒度：travel_date（快照日）× sku_id × play_date × time_slot_code
-- 来源：dwd_ord_order_di, dwd_ord_refund_ticket_di, dwd_ord_verify_di, dwd_inv_pool_snapshot_df
-- 生成方式：Spark SQL / Hive；字段 9 个：直接翻译 2 · 规则翻译 4 · 待确认 3
-- 多来源：每个来源先按粒度键预聚合，UNION ALL 后再汇总；快照/累计表：增量来源取截至统计日的全部分区
-- 标「待确认」的字段：加工说明是业务描述，这里给出近似写法，上线前需人工核对
-- 补 0 / 补空列：多来源 UNION ALL 时，某来源不产出的指标补 0 或空，外层按粒度 SUM 后即为各来源之和，不影响结果

WITH
src_order AS (                                                             -- 来源「子单明细」按粒度键预聚合
  SELECT
    sku_id AS sku_id,                                                      -- SKU ID
    play_date AS play_date,                                                -- 游玩日期
    time_slot_code AS time_slot_code,                                      -- 游玩时段
    SUM(CASE WHEN pay_time IS NOT NULL THEN buy_ticket_qty END) AS pay_ticket_qty,  -- 支付票数
    NULL AS refund_ticket_qty,                                             -- 退款票数：此来源不产出，补空
    NULL AS verify_ticket_qty,                                             -- 核销票数：此来源不产出，补空
    SUM(CASE WHEN pay_time IS NOT NULL THEN DATEDIFF(play_date, TO_DATE(pay_time)) * buy_ticket_qty END) AS advance_book_day_qty,  -- 提前预订天数合计｜口径：（游玩日 − 支付日）× 票数，求平均提前天数用
    NULL AS stock_available_qty                                            -- 可用库存：此来源不产出，补空
  FROM (SELECT * FROM (SELECT d.*, ROW_NUMBER() OVER (PARTITION BY order_id ORDER BY travel_date DESC) AS rn_latest  -- 同一主键多次变更，按 binlog 时间倒序编号
                FROM dwd.dwd_ord_order_di d WHERE travel_date <= '${bizdate}') d0  -- 累计口径：取截至统计日的全部分区
        WHERE rn_latest = 1) s                                             -- 来源表「子单明细」｜按主键取最新分区（变更日增量，同一单据多次变更只算一次）
  WHERE s.travel_date <= '${bizdate}'                                      -- 累计口径：取截至统计日的全部分区
  GROUP BY sku_id, play_date, time_slot_code                               -- 按粒度键汇总
),
src_refund_ticket AS (                                                     -- 来源「退款票明细」按粒度键预聚合
  SELECT
    sku_id AS sku_id,                                                      -- SKU ID
    play_date AS play_date,                                                -- 游玩日期
    CAST(NULL AS STRING) AS time_slot_code ,                               -- 待确认：来源无此粒度键，补空
    NULL AS pay_ticket_qty,                                                -- 支付票数：此来源不产出，补空
    COUNT(DISTINCT CASE WHEN refund_status = 'COMPLETED' THEN ticket_no END) AS refund_ticket_qty,  -- 退款票数｜口径：退款完成的票
    NULL AS verify_ticket_qty,                                             -- 核销票数：此来源不产出，补空
    NULL AS advance_book_day_qty,                                          -- 提前预订天数合计：此来源不产出，补空
    NULL AS stock_available_qty                                            -- 可用库存：此来源不产出，补空
  FROM dwd.dwd_ord_refund_ticket_di s                                      -- 来源表「退款票明细」
  WHERE s.travel_date <= '${bizdate}'                                      -- 累计口径：取截至统计日的全部分区
  GROUP BY sku_id, play_date                                               -- 按粒度键汇总
),
src_verify AS (                                                            -- 来源「核销明细（权益级）」按粒度键预聚合
  SELECT
    sku_id AS sku_id,                                                      -- SKU ID
    play_date AS play_date,                                                -- 游玩日期
    CAST(NULL AS STRING) AS time_slot_code ,                               -- 待确认：来源无此粒度键，补空
    NULL AS pay_ticket_qty,                                                -- 支付票数：此来源不产出，补空
    NULL AS refund_ticket_qty,                                             -- 退款票数：此来源不产出，补空
    COUNT(DISTINCT CASE WHEN verify_result_type='SUCCESS' THEN ticket_no END) AS verify_ticket_qty,  -- 核销票数
    NULL AS advance_book_day_qty,                                          -- 提前预订天数合计：此来源不产出，补空
    NULL AS stock_available_qty                                            -- 可用库存：此来源不产出，补空
  FROM (SELECT * FROM (SELECT d.*, ROW_NUMBER() OVER (PARTITION BY verify_id ORDER BY travel_date DESC) AS rn_latest  -- 同一主键多次变更，按 binlog 时间倒序编号
                FROM dwd.dwd_ord_verify_di d WHERE travel_date <= '${bizdate}') d0  -- 累计口径：取截至统计日的全部分区
        WHERE rn_latest = 1) s                                             -- 来源表「核销明细（权益级）」｜按主键取最新分区（变更日增量，同一单据多次变更只算一次）
  WHERE s.travel_date <= '${bizdate}'                                      -- 累计口径：取截至统计日的全部分区
  GROUP BY sku_id, play_date                                               -- 按粒度键汇总
),
src_pool_snapshot AS (                                                     -- 来源「库存池日快照」按粒度键预聚合
  SELECT
    sku_id AS sku_id,                                                      -- SKU ID
    play_date AS play_date,                                                -- 游玩日期
    CAST(NULL AS STRING) AS time_slot_code ,                               -- 待确认：来源无此粒度键，补空
    NULL AS pay_ticket_qty,                                                -- 支付票数：此来源不产出，补空
    NULL AS refund_ticket_qty,                                             -- 退款票数：此来源不产出，补空
    NULL AS verify_ticket_qty,                                             -- 核销票数：此来源不产出，补空
    NULL AS advance_book_day_qty,                                          -- 提前预订天数合计：此来源不产出，补空
    SUM(available_qty) AS stock_available_qty                              -- 可用库存
  FROM dwd.dwd_inv_pool_snapshot_df s                                      -- 来源表「库存池日快照」
  WHERE s.travel_date = '${bizdate}'                                       -- 只取当日分区
  GROUP BY sku_id, play_date                                               -- 按粒度键汇总
),
all_src AS (                                                               -- 各来源字段已对齐，UNION ALL 合并（比多表 FULL JOIN 少 shuffle）
  SELECT * FROM src_order
  UNION ALL
  SELECT * FROM src_refund_ticket
  UNION ALL
  SELECT * FROM src_verify
  UNION ALL
  SELECT * FROM src_pool_snapshot
)
INSERT OVERWRITE TABLE dws.dws_ord_sku_play_date_booking_df PARTITION (travel_date = '${bizdate}')  -- 写入当日分区
SELECT
  u.sku_id,                                                                -- SKU ID
  u.play_date,                                                             -- 游玩日期
  u.time_slot_code,                                                        -- 游玩时段
  SUM(u.pay_ticket_qty) AS pay_ticket_qty,                                 -- 支付票数
  SUM(u.refund_ticket_qty) AS refund_ticket_qty,                           -- 退款票数
  SUM(u.pay_ticket_qty) - SUM(u.refund_ticket_qty) AS net_pay_ticket_qty,  -- 净支付票数
  SUM(u.verify_ticket_qty) AS verify_ticket_qty,                           -- 核销票数
  SUM(u.advance_book_day_qty) AS advance_book_day_qty,                     -- 提前预订天数合计
  SUM(u.stock_available_qty) AS stock_available_qty,                       -- 可用库存
  CURRENT_TIMESTAMP() AS etl_time                                          -- ETL 加载时间
FROM all_src u
GROUP BY u.sku_id, u.play_date, u.time_slot_code;                          -- 按粒度键汇总
