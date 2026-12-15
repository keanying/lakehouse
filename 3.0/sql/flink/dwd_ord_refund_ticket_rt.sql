-- ================================================================================================
-- dwd.dwd_ord_refund_ticket_rt  实时退款票明细（今日发起 / 变更的退款单拆票）
-- 依据：《3.0 通用财务报表 · 需求说明》v1.0（2026-11-24）
-- 业务规则：
--   · 今天发起、今天退完的退款单离线 T+1 才有：实时订单资金明细的「本期退 / 本期退回」要按票冲减，被退的票从这里取
--   · 与离线 dwd_ord_refund_ticket_di 同口径：refund_items 是 JSON 数组 [{orderNo, ticketNos[], amount}]，先展开子单、再展开票号，一行一张票；本票退款金额 = 子单退款金额（分）÷ 票数 ÷ 100
--   · travel_date = 变更日（update_time）：当天有变更的退款单都在当天分区，取数方按（退款单, 票）取最大金额（与离线一致）
-- 性能：
--   · CDC 变更流，按（退款单号, 票号, travel_date）upsert；只保留今日 + 昨日分区
--   · JSON 只在流上解析一次，StarRocks 侧每分钟的重算直接读展开后的行
-- ================================================================================================

INSERT INTO sr_dwd_ord_refund_ticket_rt                                           -- 写入 StarRocks 目标表
SELECT
    DATE_FORMAT(r.update_time, 'yyyyMMdd')                           AS travel_date,  -- 变更日
    r.refund_no,                                                                  -- 退款单号
    k.ticket_no,                                                                  -- 被退的票号｜refund_items[*].ticketNos[*]
    r.order_group_no,                                                             -- 归属聚合单号
    JSON_VALUE(i.item, '$.orderNo')                                  AS order_no,  -- 子单号
    r.refund_type,                                                                -- 退款类型
    r.refund_status,                                                              -- 退款单状态
    CAST(CAST(JSON_VALUE(i.item, '$.amount' RETURNING BIGINT) AS DECIMAL(18,6))
         / NULLIF(CARDINALITY(JSON_QUERY(i.item, '$.ticketNos' RETURNING ARRAY<STRING>)), 0) / 100 AS DECIMAL(18,6)) AS refund_amt,  -- 本票分摊退款金额｜子单退款金额（分）÷ 票数 ÷ 100，与离线同口径
    CAST(r.create_time AS STRING)                                    AS apply_time,  -- 退款申请时间
    r.tenant_id,                                                                  -- 租户ID（分库维度）
    r.proc_time                                                      AS event_time  -- 处理时间
FROM ods_ord_refund_order_rt r   -- 读「退款单 binlog 流」
CROSS JOIN UNNEST(JSON_QUERY(r.refund_items, '$' RETURNING ARRAY<STRING>)) AS i (item)  -- 展开子单：一行 = refund_items 里的一个元素
CROSS JOIN UNNEST(JSON_QUERY(i.item, '$.ticketNos' RETURNING ARRAY<STRING>)) AS k (ticket_no)  -- 再展开票号：一行 = 一张被退的票
WHERE r.binlog_op_type <> 'D';                                                    -- 剔除源库已删除的记录（与离线一致）
