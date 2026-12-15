-- ================================================================================================
-- dwd.dwd_ord_ticket_rt  实时票明细（今日出票 / 变更）
-- 依据：《3.0 通用财务报表 · 需求说明》v1.0（2026-11-24）
-- 业务规则：
--   · 今天新出的票离线 T+1 才有：实时订单资金明细的按票分摊、产品 / 票种维度从这里取今天的票
--   · 子单属性查业务库只读从库（JDBC 维表），刚下的单主从延迟查不到时重试；SPU 查 SKU 维表
--   · travel_date = 变更日（update_time）：当天有变更的票都在当天分区，取数方按票号取最新一版
-- 性能：
--   · CDC 变更流，按（票号, travel_date）upsert；只保留今日 + 昨日分区
-- ================================================================================================

INSERT INTO sr_dwd_ord_ticket_rt                                                  -- 写入 StarRocks 目标表
SELECT /*+ LOOKUP(
    'table'='o',
    'retry-predicate'='lookup_miss',
    'retry-strategy'='fixed_delay',
    'fixed-delay'='2s',
    'max-attempts'='3'
) */
    DATE_FORMAT(t.update_time, 'yyyyMMdd')                           AS travel_date,  -- 变更日
    t.ticket_no,                                                                  -- 票号
    t.order_no,                                                                   -- 所属子单号
    o.order_group_no,                                                             -- 所属聚合单号
    o.seller_tenant_id,                                                           -- 卖家租户ID
    o.sku_id,                                                                     -- SKU ID
    s.spu_id,                                                                     -- 产品(SPU)ID
    CAST(o.unit_price AS DECIMAL(18,6)) / 100                        AS unit_price_amt,  -- 票分摊单价（元）
    t.ticket_status,                                                              -- 票状态
    CAST(t.create_time AS STRING)                                    AS issue_time,  -- 出票时间
    t.proc_time                                                      AS event_time  -- 处理时间
FROM ods_ord_ticket_rt t   -- 读「票 binlog 流」
LEFT JOIN pft_order.t_order FOR SYSTEM_TIME AS OF t.proc_time AS o                -- 关联「业务库 t_order」｜子单：聚合单号、卖家、SKU、单价（业务库只读从库 JDBC 维表）
  ON o.order_no = t.order_no                                                      -- 按 order_no 关联
LEFT JOIN dim_prd_sku_lookup FOR SYSTEM_TIME AS OF t.proc_time AS s               -- SKU 维表取 SPU
  ON s.sku_id = o.sku_id                                                          -- 按 sku_id 关联
WHERE t.op_type <> 'D';   -- 过滤条件
