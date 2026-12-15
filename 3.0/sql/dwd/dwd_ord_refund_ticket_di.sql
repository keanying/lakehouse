-- dwd.dwd_ord_refund_ticket_di  退款票明细
-- 粒度：1行=1个退款单里的1张票
-- 来源：ods_ord_order_di + ods_ord_refund_order_di + ods_ord_ticket_di
-- 生成方式：手写（结构不适合按字段自动翻译）；业务规则：
--   · refund_items 是 JSON 数组 [{orderNo, ticketNos[], amount}]：先展开子单、再展开票号，一行一张票
--   · 本票退款金额 = 该子单退款金额（分）÷ 票数 ÷ 100
--   · 退票时票状态 = 退款申请时间之前最后一条票状态流转的变更后状态；无流转记录 = 可用
--   · 原自动生成版本按聚合单关联票 / 状态流转（一对多放大）、对数组直接取 $.orderNo，此处重写
-- 性能：
--   · 票、状态流转只取近 400 天，按票号关联

WITH r AS (   -- 汇总结果
    SELECT id,   -- 主键ID
           refund_no,                                                             -- 退款单号
           order_group_no,                                                        -- 聚合单号
           refund_type,                                                           -- 退款类型
           refund_reason,   -- 退款原因
           refund_status,                                                         -- 退款状态
           refund_items,   -- 退款明细
           initiator_type,                                                        -- 发起方
           tenant_id,                                                             -- 租户ID（分库维度）
           create_time,   -- 创建时间
           ROW_NUMBER() OVER (PARTITION BY id ORDER BY binlog_time DESC) AS rn, binlog_op_type  -- 同一主键多次变更，按 binlog 时间倒序编号
    FROM ods.ods_ord_refund_order_di WHERE travel_date = '${bizdate}'   -- 读「退款单」；只取当日分区
),
it AS (                                                                           -- 一行 = 一张退款票
    SELECT r.refund_no,                                                           -- 退款单号
           r.order_group_no,                                                      -- 聚合单号
           r.refund_type,                                                         -- 退款类型
           r.refund_reason,   -- 退款原因
           r.refund_status,                                                       -- 退款状态
           r.initiator_type,                                                      -- 发起方
           r.tenant_id,                                                           -- 租户ID（分库维度）
           r.create_time,   -- 创建时间
           i.orderNo AS order_no,                                                 -- 子单号
           tk AS ticket_no,                                                       -- 票号
           CAST(i.amount AS DECIMAL(18,2)) / NULLIF(SIZE(i.ticketNos), 0) / 100 AS refund_amt  -- 本票分摊退款金额（元）
    FROM r   -- 读上一步 r（汇总结果）
    LATERAL VIEW EXPLODE(FROM_JSON(r.refund_items, 'array<struct<orderNo:string,ticketNos:array<string>,amount:bigint>>')) e AS i  -- 数组下标
    LATERAL VIEW EXPLODE(i.ticketNos) t AS tk   -- tk
    WHERE r.rn = 1 AND r.binlog_op_type <> 'DELETE'                               -- 剔除源库已删除的记录
),
ticket AS (                                                                       -- 票 → 子单属性直接取 ODS（近 400 天按主键取最新），不再经由 DWD 票明细
  SELECT t.ticket_no, o.seller_tenant_id, o.sku_id, GET_JSON_OBJECT(o.sale_dims, '$.date') AS play_date  -- 游玩日期
  FROM (   -- 读子查询结果
        SELECT ticket_no,                                                         -- 票号
               order_no,                                                          -- 子单号
               binlog_op_type,   -- 变更类型
               ROW_NUMBER() OVER (PARTITION BY id ORDER BY binlog_time DESC) AS rn  -- 去重序号（1 = 最新）
        FROM ods.ods_ord_ticket_di WHERE travel_date >= DATE_FORMAT(DATE_SUB(TO_DATE('${bizdate}', 'yyyyMMdd'), 400), 'yyyyMMdd')   -- 读「票」；分区裁剪：只扫近 400 天
            AND ticket_no IN (SELECT ticket_no FROM it)   -- 只取子查询里出现的键
  ) t
  JOIN (   -- 关联子查询（内关联：只保留匹配上的）
        SELECT order_no,                                                          -- 子单号
               seller_tenant_id,                                                  -- 卖家租户ID
               sku_id,                                                            -- SKU ID
               sale_dims,   -- 用户选择的售卖维度快照
               binlog_op_type,   -- 变更类型
               ROW_NUMBER() OVER (PARTITION BY id ORDER BY binlog_time DESC) AS rn  -- 去重序号（1 = 最新）
        FROM ods.ods_ord_order_di WHERE travel_date >= DATE_FORMAT(DATE_SUB(TO_DATE('${bizdate}', 'yyyyMMdd'), 400), 'yyyyMMdd')   -- 读「子单」；分区裁剪：只扫近 400 天
  ) o ON o.order_no = t.order_no AND o.rn = 1 AND o.binlog_op_type <> 'DELETE'    -- 剔除源库已删除的记录
  WHERE t.rn = 1 AND t.binlog_op_type <> 'DELETE'                                 -- 剔除源库已删除的记录
),
st AS (                                                                           -- 退款申请前最后一次票状态：直接取 ODS 票的变更记录
    SELECT it.refund_no, it.ticket_no, MAX_BY(l.ticket_status, l.binlog_time) AS before_status  -- 变更前状态
    FROM it   -- 读上一步 it
    JOIN (SELECT ticket_no, ticket_status, binlog_time FROM ods.ods_ord_ticket_di   -- 关联子查询（内关联：只保留匹配上的）
          WHERE travel_date >= DATE_FORMAT(DATE_SUB(TO_DATE('${bizdate}', 'yyyyMMdd'), 400), 'yyyyMMdd')   -- 分区裁剪：只扫近 400 天
            AND binlog_op_type <> 'DELETE') l                                     -- 剔除源库已删除的记录
      ON l.ticket_no = it.ticket_no AND l.binlog_time < it.create_time            -- 按 ticket_no 关联
    GROUP BY it.refund_no, it.ticket_no                                           -- 按粒度键汇总
),
fin AS (                                                                          -- 退款完成时间：直接取 ODS 退款单变为 COMPLETED 的时间
    SELECT refund_no, MAX(binlog_time) AS finish_time                             -- 退款完成时间
    FROM ods.ods_ord_refund_order_di   -- 读「退款单」
    WHERE travel_date = '${bizdate}' AND refund_status = 'COMPLETED' AND binlog_op_type <> 'DELETE'  -- 剔除源库已删除的记录
    GROUP BY refund_no                                                            -- 按粒度键汇总
)
INSERT OVERWRITE TABLE dwd.dwd_ord_refund_ticket_di PARTITION (travel_date = '${bizdate}')  -- 写入当日分区
SELECT   -- SELECT
    it.refund_no, it.order_group_no, it.order_no, it.ticket_no,   -- 退款单号、归属聚合单号、子单号、票号
    tk.seller_tenant_id, tk.sku_id, tk.play_date,   -- 卖家租户ID、SKU ID、游玩日期
    it.refund_type, it.refund_status, it.initiator_type, it.refund_reason AS refund_reason_desc,  -- 退款原因
    COALESCE(st.before_status, 'AVAILABLE')                       AS before_ticket_status,  -- 退票时票状态
    1                                                             AS refund_ticket_qty,  -- 退款票数
    ROUND(it.refund_amt, 2)                                       AS refund_amt,  -- 本票分摊退款金额（元）
    it.create_time                                                AS apply_time,  -- 退款申请时间
    fin.finish_time,                                                              -- 退款完成时间
    it.tenant_id,                                                                 -- 租户ID（分库维度）
    CURRENT_TIMESTAMP() AS etl_time                                               -- ETL 加载时间
FROM it   -- 读上一步 it
LEFT JOIN ticket tk ON tk.ticket_no = it.ticket_no   -- 关联上一步 ticket（左关联：没匹配上也保留）
LEFT JOIN st ON st.refund_no = it.refund_no AND st.ticket_no = it.ticket_no   -- 关联上一步 st（收款当天的结算时点配置）（左关联：没匹配上也保留）
LEFT JOIN fin ON fin.refund_no = it.refund_no;   -- 关联上一步 fin（左关联：没匹配上也保留）
