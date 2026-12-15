-- ================================================================================================
-- ads.ads_fin_expense_report_di  费用收支报表（日 × 费用项）
-- 依据：《3.0 通用财务报表 · 需求说明》v1.0（2026-11-24）
-- 业务规则：
--   · 只取归属为「费用收支」的流水（订单之外的钱：应用套餐、平台服务费、手续费；3.5）
--   · 费用项为固定维度（4.3）；新费用项未配规则时进待归类，不会默认进本表（5.5）
-- 性能：
--   · 单表扫描当日分区，按商户 × 费用项聚合
-- ================================================================================================

INSERT OVERWRITE TABLE ads.ads_fin_expense_report_di PARTITION (travel_date = '${bizdate}')  -- 写入当日分区
SELECT merchant_tenant_id,                                                        -- 本方商户租户ID
       flow_type                                                     AS fee_item_type,  -- 费用项
       MAX(fee_type_name)                                            AS fee_item_name,  -- 费用项名称
       SUM(fund_in_amt)                                              AS expense_income_amt,  -- 费用收入
       SUM(fund_out_amt)                                             AS expense_out_amt,  -- 费用支出
       SUM(fund_flow_qty)                                            AS expense_flow_qty,  -- 费用流水笔数
       DATE_FORMAT(CURRENT_TIMESTAMP(), 'yyyy-MM-dd HH:mm:ss') AS etl_time        -- ETL 加载时间
FROM dws.dws_fin_merchant_balance_di   -- 读「商户余额与费用日汇总」
WHERE travel_date = '${bizdate}' AND report_code = 'EXPENSE'                      -- 只取当日分区，并按条件过滤
GROUP BY merchant_tenant_id, flow_type;                                           -- 按粒度键汇总
