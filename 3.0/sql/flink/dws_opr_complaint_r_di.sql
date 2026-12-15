-- dws.dws_opr_complaint_r_di  投诉实时处理
-- 粒度：tenant_id × complaint_type
-- 来源：dwd_opr_complaint_r_di
-- 生成方式：Flink SQL（持续聚合（快照类，按主键更新） → StarRocks 主键模型表）；字段 6 个：直接翻译 3 · 规则翻译 3 · 待确认 0
-- 来源先按粒度键预聚合

INSERT INTO dws.dws_opr_complaint_r_di             -- 写入 StarRocks 目标表
WITH
src_complaint AS (                                 -- 来源「实时投诉工单」按粒度键预聚合
  SELECT
    travel_date AS travel_date,                    -- 数据日期
    tenant_id AS tenant_id,                        -- 租户ID
    complaint_type AS complaint_type,              -- 投诉类型
    COUNT(complaint_no) AS complaint_qty,          -- 投诉数
    COUNT(CASE WHEN complaint_status IN ('RESOLVED', 'CLOSED') THEN complaint_no END) AS complaint_resolved_qty,  -- 投诉解决数｜口径：已解决或已关闭
    COUNT(CASE WHEN sla_timeout_type = 1 THEN complaint_no END) AS complaint_overdue_qty  -- 投诉超SLA数｜口径：超 SLA
  FROM dwd.dwd_opr_complaint_r_di s                -- 来源表「实时投诉工单」
  GROUP BY travel_date, tenant_id, complaint_type  -- 按粒度键汇总
)
SELECT
  u.travel_date,                                   -- 数据日期
  u.tenant_id,                                     -- 租户ID
  u.complaint_type,                                -- 投诉类型
  u.complaint_qty,                                 -- 投诉数
  u.complaint_resolved_qty,                        -- 投诉解决数
  u.complaint_overdue_qty,                         -- 投诉超SLA数
  CURRENT_TIMESTAMP AS update_time                 -- 最近一次写入时间
FROM src_complaint u;
