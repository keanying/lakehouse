-- ================================================================================================
-- ads.ads_view_fin_balance_detail_r_di  余额报表明细视图
-- 依据：《3.0 通用财务报表 · 需求说明》v1.0（2026-11-24）
-- 业务规则：
--   · 对外入口：分析 / BI 只授本视图；口径与报表服务同一份（同一服务表、同一归属规则与列定义），不另写一套
--   · 余额报表范围 = 本方账本全部流水：SUM(balance_in_amt) / SUM(balance_out_amt) = 资金流入 / 流出；费用收支报表 = report_code = EXPENSE 的行；待归类 = UNCLASSIFIED
-- 性能：
--   · 不落数据：查询时按视图定义读服务表，按 travel_date / merchant_tenant_id 过滤会下推到服务表（分区裁剪 + 排序键前缀）
--   · 维表服务副本只有几千到几十万行，关联走广播；就绪分区一行 CROSS JOIN，不逐行子查询
-- ================================================================================================

-- ① 建视图（上线前执行；可重复执行）。改口径改服务表加工 / 归属规则 / 列定义，视图不用动
CREATE OR REPLACE VIEW ads.ads_view_fin_balance_detail_r_di
COMMENT '余额报表明细视图'
AS
WITH rd AS (                                    -- 各维表服务副本最近一个就绪分区（数据就绪登记表；维表副本只同步当前版本）
    SELECT MAX(IF(table_name = 'dim.dim_sup_tenant_zip', biz_date, NULL)) AS dt_dim_sup_tenant_zip
    FROM dim.dim_opr_data_ready_f
    WHERE ready_status = 'READY' AND table_name IN ('dim.dim_sup_tenant_zip')
)
SELECT f.travel_date,                           -- 数据日期 yyyyMMdd（= 流水发生日）
       f.flow_time,                             -- 交易时间
       f.merchant_tenant_id,                    -- 本方商户租户ID
       mt.tenant_name AS merchant_tenant_name,  -- 本方商户名称
       f.account_no,                            -- 所属账本
       f.flow_type,                             -- 流水类型
       f.report_code,                           -- 归属
       f.measure_code,                          -- 归属列编码
       f.fee_type_name,                         -- 费用类型（界面显示）
       f.direction_name,                        -- 收支方向
       f.change_amt,                            -- 变动金额
       IF(f.change_amt > 0, f.change_amt, 0) AS balance_in_amt,  -- 资金流入（元）
       IF(f.change_amt < 0, -f.change_amt, 0) AS balance_out_amt,  -- 资金流出（元，正数）
       f.balance_after_amt,                     -- 余额（快照值）
       f.counterparty_tenant_id,                -- 对方商户（银行 / 平台 / 本方 / 散客为 0）
       f.counterparty_type,                     -- 对方类型
       cp.tenant_name AS counterparty_tenant_name,  -- 对方商户名称
       f.flow_no,                               -- 业务流水号
       f.biz_order_no,                          -- 业务订单号
       f.related_no                             -- 关联订单号
FROM dwd.dwd_fin_fund_flow_r_di f               -- 明细服务表：今日实时 + 历史 T+1 覆盖
CROSS JOIN rd
LEFT JOIN dim.dim_sup_tenant_zip mt             -- 关联「租户（商户/供应商/分销商）维度」｜本方商户名称
       ON mt.tenant_id = f.merchant_tenant_id   -- 按 merchant_tenant_id→tenant_id 关联｜按 merchant_tenant_id→tenant_id、dt_dim_sup_tenant_zip→travel_date 关联
         AND mt.travel_date = rd.dt_dim_sup_tenant_zip
         AND mt.end_date = '9999-12-31'         -- 只取拉链当前有效版本
LEFT JOIN dim.dim_sup_tenant_zip cp             -- 关联「租户（商户/供应商/分销商）维度」｜对方商户名称（银行 / 平台 / 散客为空）
       ON cp.tenant_id = f.counterparty_tenant_id  -- 按 counterparty_tenant_id→tenant_id 关联｜按 counterparty_tenant_id→tenant_id、dt_dim_sup_tenant_zip→travel_date 关联
         AND cp.travel_date = rd.dt_dim_sup_tenant_zip
         AND cp.end_date = '9999-12-31'         -- 只取拉链当前有效版本
WHERE f.report_code IS NOT NULL;                -- 本方账本（商户 / 分销商账户）的全部流水

-- ② 授权：分析 / BI 角色只授视图，不授 dwd / dim 底表（StarRocks 查视图只校验视图本身的 SELECT 权限）
--    视图含全部商户：只开给平台内部财务 / 分析；商户侧（租户）只能经报表服务查（服务端按 :mid 隔离），不直接开放视图
CREATE ROLE IF NOT EXISTS fin_report_reader;
GRANT SELECT ON VIEW ads.ads_view_fin_balance_detail_r_di TO ROLE fin_report_reader;
