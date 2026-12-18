-- ================================================================================================
-- ads.ads_view_fin_adv_receipt_detail_r_di  预收报表明细视图
-- 依据：《3.0 通用财务报表 · 需求说明》v1.0（2026-11-24）
-- 业务规则：
--   · 对外入口：分析 / BI 只授本视图；口径与报表服务同一份（同一服务表、同一归属规则与列定义），不另写一套
--   · 今日数据实时、历史由离线 T+1 覆盖（以离线为准）；关账后的更正以调整行出现（adjust_batch_no ≠ NONE），按 travel_date 汇总即当期口径
--   · 按 report_column_name 分组求和 balance_effect_amt = 报表各期间列（ADV_RECEIPT）；期初 / 期末是时点值，不在明细视图里
-- 性能：
--   · 不落数据：查询时按视图定义读服务表，按 travel_date / merchant_tenant_id 过滤会下推到服务表（分区裁剪 + 排序键前缀）
--   · 维表服务副本只有几千到几十万行，关联走广播；就绪分区一行 CROSS JOIN，不逐行子查询
-- ================================================================================================

-- ① 建视图（上线前执行；可重复执行）。改口径改服务表加工 / 归属规则 / 列定义，视图不用动
CREATE OR REPLACE VIEW ads.ads_view_fin_adv_receipt_detail_r_di
COMMENT '预收报表明细视图'
AS
WITH rd AS (                                -- 各维表服务副本最近一个就绪分区（数据就绪登记表；维表副本只同步当前版本）
    SELECT MAX(IF(table_name = 'dim.dim_sup_tenant_zip', biz_date, NULL)) AS dt_dim_sup_tenant_zip,
           MAX(IF(table_name = 'dim.dim_prd_spu_zip', biz_date, NULL)) AS dt_dim_prd_spu_zip,
           MAX(IF(table_name = 'dim.dim_prd_sku_zip', biz_date, NULL)) AS dt_dim_prd_sku_zip,
           MAX(IF(table_name = 'dim.dim_sup_staff_zip', biz_date, NULL)) AS dt_dim_sup_staff_zip
    FROM dim.dim_opr_data_ready_f
    WHERE ready_status = 'READY'
      AND table_name IN (
          'dim.dim_sup_tenant_zip',
          'dim.dim_prd_spu_zip',
          'dim.dim_prd_sku_zip',
          'dim.dim_sup_staff_zip'
      )
)
SELECT f.travel_date,                       -- 数据日期 yyyyMMdd
       f.event_time,                        -- 交易时间（明细「交易时间」列）
       f.merchant_tenant_id,                -- 本方商户租户ID（报表归属方），关联 dim_sup_tenant_zip
       mt.tenant_name AS merchant_tenant_name,  -- 本方商户名称
       c.column_name AS report_column_name,  -- 报表列（界面列名）
       f.measure_code,                      -- 报表列
       f.fee_type_name,                     -- 费用类型（界面显示，原型「费用类型」列）
       f.balance_effect_amt,                -- 金额（元，带符号）
       f.ticket_net_qty,                    -- 票数（预收 / 预付口径）
       f.source_no,                         -- 业务流水号（明细列，可复制）
       f.order_group_no,                    -- 业务订单号（明细列，可复制）
       f.order_no,                          -- 关联订单号（明细列，可复制）
       f.ticket_no,                         -- 票号
       f.spu_id,                            -- 产品(SPU)ID，关联 dim_prd_spu_zip
       spu.spu_name,                        -- 产品名称
       f.sku_id,                            -- SKU ID，关联 dim_prd_sku_zip
       sku.sku_name,                        -- 票种名称
       f.channel_type,                      -- 下单渠道（维度）
       f.seller_staff_id,                   -- 售票员
       st.staff_name AS seller_staff_name,  -- 售票员姓名
       f.sale_point_code,                   -- 售票站点（维度）。待确认
       f.payer_tenant_id,                   -- 付款方
       pr.tenant_name AS payer_tenant_name,  -- 付款方名称（散客为空）
       f.payer_type,                        -- 付款方类型
       f.sale_unit_price_amt,               -- 卖出单价（收侧维度，元）
       f.receive_pay_method_type,           -- 收款支付方式
       f.settle_timing_type,                -- 结算时点
       f.adjust_batch_no,                   -- 调整批次号
       f.orig_travel_date                   -- 原业务日期 YYYYMMDD
FROM dwd.dwd_fin_merchant_order_fund_r_di f  -- 明细服务表：今日实时 + 历史 T+1 覆盖
CROSS JOIN rd
LEFT JOIN dim.dim_fin_report_column_f c     -- 关联「财务报表列定义」｜报表列名：每个（报表, 归属列编码）恰好落在一个启用的期间列（质检保证，不会放大行数）
       ON c.report_code = f.report_code     -- 按 report_code 关联｜按 report_code、measure_code 关联
         AND c.measure_code = f.measure_code
         AND c.column_type = 'PERIOD'
         AND c.column_status = 'ACTIVE'
LEFT JOIN dim.dim_sup_tenant_zip mt         -- 关联「租户（商户/供应商/分销商）维度」｜本方商户名称
       ON mt.tenant_id = f.merchant_tenant_id  -- 按 merchant_tenant_id→tenant_id 关联｜按 merchant_tenant_id→tenant_id、dt_dim_sup_tenant_zip→travel_date 关联
         AND mt.travel_date = rd.dt_dim_sup_tenant_zip
         AND mt.end_date = '9999-12-31'     -- 只取拉链当前有效版本
LEFT JOIN dim.dim_prd_spu_zip spu           -- 关联「产品(SPU)维度」｜产品名称
       ON spu.spu_id = f.spu_id AND spu.travel_date = rd.dt_dim_prd_spu_zip AND spu.end_date = '9999-12-31'  -- 按 spu_id、dt_dim_prd_spu_zip→travel_date 关联
LEFT JOIN dim.dim_prd_sku_zip sku           -- 关联「SKU维度」｜票种名称
       ON sku.sku_id = f.sku_id AND sku.travel_date = rd.dt_dim_prd_sku_zip AND sku.end_date = '9999-12-31'  -- 按 sku_id、dt_dim_prd_sku_zip→travel_date 关联
LEFT JOIN dim.dim_sup_staff_zip st          -- 关联「员工维度」｜售票员姓名
       ON st.staff_id = f.seller_staff_id   -- 按 seller_staff_id→staff_id 关联｜按 seller_staff_id→staff_id、dt_dim_sup_staff_zip→travel_date 关联
         AND st.travel_date = rd.dt_dim_sup_staff_zip
         AND st.end_date = '9999-12-31'     -- 只取拉链当前有效版本
LEFT JOIN dim.dim_sup_tenant_zip pr         -- 关联「租户（商户/供应商/分销商）维度」｜付款方名称（散客为空）
       ON pr.tenant_id = f.payer_tenant_id  -- 按 payer_tenant_id→tenant_id 关联｜按 payer_tenant_id→tenant_id、dt_dim_sup_tenant_zip→travel_date 关联
         AND pr.travel_date = rd.dt_dim_sup_tenant_zip
         AND pr.end_date = '9999-12-31'     -- 只取拉链当前有效版本
WHERE f.report_code = 'ADV_RECEIPT';        -- 固定报表

-- ② 授权：分析 / BI 角色只授视图，不授 dwd / dim 底表（StarRocks 查视图只校验视图本身的 SELECT 权限）
--    视图含全部商户：只开给平台内部财务 / 分析；商户侧（租户）只能经报表服务查（服务端按 :mid 隔离），不直接开放视图
CREATE ROLE IF NOT EXISTS fin_report_reader;
GRANT SELECT ON VIEW ads.ads_view_fin_adv_receipt_detail_r_di TO ROLE fin_report_reader;
