-- ================================================================================================
-- ads.ads_fin_expense_report_rt  费用收支报表（实时 · 日 × 费用项）
-- 依据：《3.0 通用财务报表 · 需求说明》v1.0（2026-11-24）
-- 业务规则：
--   · 今日段：由实时余额明细按日 × 费用项汇总；昨日及以前查离线 ads_fin_expense_report_di（T+1 定版）
-- 性能：
--   · StarRocks 异步物化视图，按 travel_date 分区增量刷新
-- ================================================================================================

CREATE MATERIALIZED VIEW IF NOT EXISTS ads.ads_fin_expense_report_rt              -- 异步物化视图，StarRocks 定时刷新
PARTITION BY travel_date
REFRESH ASYNC EVERY (INTERVAL 1 MINUTE)
PROPERTIES ("partition_ttl_number" = "2")                                         -- 只保留今日 + 昨日分区（实时只算今日）
AS
SELECT travel_date, merchant_tenant_id,
       flow_type                                                     AS fee_item_type,  -- 费用项
       MAX(fee_type_name)                                            AS fee_item_name,  -- 费用项名称
       SUM(IF(change_amt > 0, change_amt, 0))                        AS expense_income_amt,  -- 费用收入
       SUM(IF(change_amt < 0, -change_amt, 0))                       AS expense_out_amt,  -- 费用支出
       COUNT(flow_no)                                                AS expense_flow_qty,  -- 费用流水笔数
       NOW()                                                         AS update_time  -- 最近一次刷新时间
FROM dwd.dwd_fin_fund_flow_rt
WHERE report_code = 'EXPENSE'
GROUP BY travel_date, merchant_tenant_id, flow_type;                              -- 按粒度键汇总
