-- ================================================================================================
-- ads.ads_fin_merchant_report_rt  商户财务报表总览（服务表）
-- 依据：《3.0 通用财务报表 · 需求说明》v1.0（2026-11-24）
-- 业务规则：
--   · 与离线 ads_fin_merchant_report_di 同一表结构；今日：订单部分取多维汇总服务表，余额取余额服务表；T+1 离线跑完后同步覆盖该日分区
--   · 期初 = 前一日期末，取多维汇总服务表前一日分区（离线已覆盖则为定版值）
-- 性能：
--   · StarRocks 定时任务 1 分钟一次（排在两张基础服务表之后）
-- ================================================================================================
-- ① 实时：每分钟重算处理窗口（今日；零点后 10 分钟内含昨日收尾），只覆盖结果里出现的 travel_date 分区
--    商户级总数 = 两张服务表今日分区按商户相加
SUBMIT TASK ads_fin_merchant_report_rt_task   -- StarRocks 定时任务（实时服务表重算）
SCHEDULE EVERY (INTERVAL 1 MINUTE)   -- 每分钟执行一次
PROPERTIES ("session.dynamic_overwrite" = "true")                      -- 动态覆盖：只替换本次结果涉及的日分区，历史分区不动（StarRocks ≥ 3.4；低版本改为按分区名覆盖）
AS   -- 任务内容
INSERT OVERWRITE ads.ads_fin_merchant_report_rt (   -- 写入目标表（列清单与离线表一致）
       merchant_tenant_id,                                             -- 本方商户租户ID
       adv_receipt_open_amt,                                           -- 期初预收（日快照）
       adv_receipt_receive_amt,                                        -- 本期收（日）
       adv_receipt_refund_amt,                                         -- 本期退（日）
       adv_receipt_to_revenue_amt,                                     -- 转实收（日）
       adv_receipt_close_amt,                                          -- 期末预收（日快照）
       adv_payment_open_amt,                                           -- 期初预付（日快照）
       adv_payment_pay_amt,                                            -- 本期付（日）
       adv_payment_return_amt,                                         -- 本期退回（日）
       adv_payment_to_cost_amt,                                        -- 转实付（日）
       adv_payment_close_amt,                                          -- 期末预付（日快照）
       revenue_confirm_amt,                                            -- 履约收入（日）
       cost_confirm_amt,                                               -- 成本结算（日）
       net_ticket_qty,                                                 -- 净票数（日）
       balance_open_amt,                                               -- 期初余额（日快照）
       balance_in_amt,                                                 -- 资金流入（日）
       balance_out_amt,                                                -- 资金流出（日）
       balance_close_amt,                                              -- 期末余额（日快照）
       recharge_amt,                                                   -- 充值（日）
       withdraw_amt,                                                   -- 提现（日）
       expense_income_amt,                                             -- 费用收入（日）
       expense_out_amt,                                                -- 费用支出（日）
       unclassified_flow_qty,                                          -- 待归类流水笔数（日）
       travel_date,                                                    -- 数据日期
       etl_time                                                        -- ETL 加载时间
)
WITH o AS (                                                            -- 订单报表各列：今日
    SELECT travel_date, merchant_tenant_id,   -- 数据日期分区、本方商户租户ID
           SUM(IF(report_code = 'ADV_RECEIPT', close_amt, 0)) AS adv_receipt_close_amt,  -- 期末预收（日快照）｜期末预收
           SUM(IF(report_code = 'ADV_RECEIPT', in_amt, 0))    AS adv_receipt_receive_amt,  -- 本期收（日）｜本期收
           SUM(IF(report_code = 'ADV_RECEIPT', out_amt, 0))   AS adv_receipt_refund_amt,  -- 本期退（日）｜本期退
           SUM(IF(report_code = 'ADV_RECEIPT', trans_amt, 0)) AS adv_receipt_to_revenue_amt,  -- 转实收（日）｜转实收
           SUM(IF(report_code = 'ADV_PAYMENT', close_amt, 0)) AS adv_payment_close_amt,  -- 期末预付（日快照）｜期末预付
           SUM(IF(report_code = 'ADV_PAYMENT', in_amt, 0))    AS adv_payment_pay_amt,  -- 本期付（日）｜本期付
           SUM(IF(report_code = 'ADV_PAYMENT', out_amt, 0))   AS adv_payment_return_amt,  -- 本期退回（日）｜本期退回
           SUM(IF(report_code = 'ADV_PAYMENT', trans_amt, 0)) AS adv_payment_to_cost_amt,  -- 转实付（日）｜转实付
           SUM(IF(report_code = 'REVENUE', confirm_amt, 0))   AS revenue_confirm_amt,  -- 履约收入（日）｜确认收入
           SUM(IF(report_code = 'COST', confirm_amt, 0))      AS cost_confirm_amt,  -- 成本结算（日）｜确认成本
           SUM(IF(report_code = 'ADV_RECEIPT', net_ticket_qty, 0)) AS net_ticket_qty  -- 净票数（日）｜净票数
    FROM ads.ads_fin_order_report_dim_rt   -- 读「订单报表多维汇总（服务表）」
    WHERE travel_date >= DATE_FORMAT(DATE_SUB(NOW(), INTERVAL 10 MINUTE), '%Y%m%d')   -- 只处理今日（零点后 10 分钟内含昨日收尾）
    GROUP BY travel_date, merchant_tenant_id                           -- 按粒度键汇总
),
y AS (                                                                 -- 期初 = 前一日期末（服务表前一日分区）
    SELECT DATE_FORMAT(DATE_ADD(STR_TO_DATE(travel_date, '%Y%m%d'), INTERVAL 1 DAY), '%Y%m%d') AS travel_date,  -- 数据日期
           merchant_tenant_id,                                         -- 本方商户租户ID
           SUM(IF(report_code = 'ADV_RECEIPT', close_amt, 0)) AS adv_receipt_open_amt,  -- 期初预收（日快照）｜期初预收
           SUM(IF(report_code = 'ADV_PAYMENT', close_amt, 0)) AS adv_payment_open_amt  -- 期初预付（日快照）｜期初预付
    FROM ads.ads_fin_order_report_dim_rt   -- 读「订单报表多维汇总（服务表）」
    WHERE travel_date >= DATE_FORMAT(DATE_SUB(DATE_SUB(NOW(), INTERVAL 10 MINUTE), INTERVAL 1 DAY), '%Y%m%d')   -- 只处理今日（零点后 10 分钟内含昨日收尾）
      AND travel_date < DATE_FORMAT(NOW(), '%Y%m%d')   -- 过滤条件
    GROUP BY travel_date, merchant_tenant_id                           -- 按粒度键汇总
),
b AS (                                                                 -- 余额报表各列：今日
    SELECT travel_date,                                                -- 数据日期
           merchant_tenant_id,                                         -- 本方商户租户ID
           SUM(balance_open_amt) AS balance_open_amt,                  -- 期初余额（日快照）
           SUM(balance_in_amt) AS balance_in_amt,                      -- 资金流入（日）
           SUM(balance_out_amt) AS balance_out_amt,                    -- 资金流出（日）
           SUM(balance_close_amt) AS balance_close_amt,                -- 期末余额（日快照）
           SUM(recharge_amt) AS recharge_amt,                          -- 充值（日）
           SUM(withdraw_amt) AS withdraw_amt,                          -- 提现（日）
           SUM(expense_income_amt) AS expense_income_amt,              -- 费用收入（日）
           SUM(expense_out_amt) AS expense_out_amt,                    -- 费用支出（日）
           SUM(unclassified_flow_qty) AS unclassified_flow_qty         -- 待归类流水笔数（日）
    FROM ads.ads_fin_balance_report_rt   -- 读「余额报表（服务表 · 日 × 账本）」
    WHERE travel_date >= DATE_FORMAT(DATE_SUB(NOW(), INTERVAL 10 MINUTE), '%Y%m%d')   -- 只处理今日（零点后 10 分钟内含昨日收尾）
    GROUP BY travel_date, merchant_tenant_id                           -- 按粒度键汇总
),
k AS (                                                                 -- 当天出现过的商户
    SELECT travel_date, merchant_tenant_id FROM o   -- 读上一步 o（订单报表各列）
    UNION   -- 上下两段按列对齐合并（去重）
    SELECT travel_date, merchant_tenant_id FROM y   -- 读上一步 y（余额起点 / 期初）
    UNION   -- 上下两段按列对齐合并（去重）
    SELECT travel_date, merchant_tenant_id FROM b   -- 读上一步 b（余额报表各列）
),
res AS (                                                               -- 结果列与离线 ads_fin_merchant_report_di 同名同义
    SELECT k.travel_date,                                              -- 数据日期
           k.merchant_tenant_id,                                       -- 本方商户租户ID
           COALESCE(y.adv_receipt_open_amt, 0) AS adv_receipt_open_amt,  -- 期初预收（日快照）
           COALESCE(o.adv_receipt_receive_amt, 0) AS adv_receipt_receive_amt,  -- 本期收（日）
           COALESCE(o.adv_receipt_refund_amt, 0) AS adv_receipt_refund_amt,  -- 本期退（日）
           COALESCE(o.adv_receipt_to_revenue_amt, 0) AS adv_receipt_to_revenue_amt,  -- 转实收（日）
           COALESCE(o.adv_receipt_close_amt, 0) AS adv_receipt_close_amt,  -- 期末预收（日快照）
           COALESCE(y.adv_payment_open_amt, 0) AS adv_payment_open_amt,  -- 期初预付（日快照）
           COALESCE(o.adv_payment_pay_amt, 0) AS adv_payment_pay_amt,  -- 本期付（日）
           COALESCE(o.adv_payment_return_amt, 0) AS adv_payment_return_amt,  -- 本期退回（日）
           COALESCE(o.adv_payment_to_cost_amt, 0) AS adv_payment_to_cost_amt,  -- 转实付（日）
           COALESCE(o.adv_payment_close_amt, 0) AS adv_payment_close_amt,  -- 期末预付（日快照）
           COALESCE(o.revenue_confirm_amt, 0) AS revenue_confirm_amt,  -- 履约收入（日）
           COALESCE(o.cost_confirm_amt, 0) AS cost_confirm_amt,        -- 成本结算（日）
           COALESCE(o.net_ticket_qty, 0) AS net_ticket_qty,            -- 净票数（日）
           COALESCE(b.balance_open_amt, 0) AS balance_open_amt,        -- 期初余额（日快照）
           COALESCE(b.balance_in_amt, 0) AS balance_in_amt,            -- 资金流入（日）
           COALESCE(b.balance_out_amt, 0) AS balance_out_amt,          -- 资金流出（日）
           COALESCE(b.balance_close_amt, 0) AS balance_close_amt,      -- 期末余额（日快照）
           COALESCE(b.recharge_amt, 0) AS recharge_amt,                -- 充值（日）
           COALESCE(b.withdraw_amt, 0) AS withdraw_amt,                -- 提现（日）
           COALESCE(b.expense_income_amt, 0) AS expense_income_amt,    -- 费用收入（日）
           COALESCE(b.expense_out_amt, 0) AS expense_out_amt,          -- 费用支出（日）
           COALESCE(b.unclassified_flow_qty, 0) AS unclassified_flow_qty,  -- 待归类流水笔数（日）
           DATE_FORMAT(NOW(), '%Y-%m-%d %H:%i:%s') AS etl_time         -- ETL 加载时间
    FROM k   -- 读上一步 k（当天出现过的商户）
    LEFT JOIN o ON o.travel_date = k.travel_date AND o.merchant_tenant_id = k.merchant_tenant_id   -- 关联上一步 o（订单报表各列）（左关联：没匹配上也保留）
    LEFT JOIN y ON y.travel_date = k.travel_date AND y.merchant_tenant_id = k.merchant_tenant_id   -- 关联上一步 y（余额起点 / 期初）（左关联：没匹配上也保留）
    LEFT JOIN b ON b.travel_date = k.travel_date AND b.merchant_tenant_id = k.merchant_tenant_id   -- 关联上一步 b（余额报表各列）（左关联：没匹配上也保留）
)
SELECT merchant_tenant_id,                                             -- 本方商户租户ID
       adv_receipt_open_amt,                                           -- 期初预收（日快照）
       adv_receipt_receive_amt,                                        -- 本期收（日）
       adv_receipt_refund_amt,                                         -- 本期退（日）
       adv_receipt_to_revenue_amt,                                     -- 转实收（日）
       adv_receipt_close_amt,                                          -- 期末预收（日快照）
       adv_payment_open_amt,                                           -- 期初预付（日快照）
       adv_payment_pay_amt,                                            -- 本期付（日）
       adv_payment_return_amt,                                         -- 本期退回（日）
       adv_payment_to_cost_amt,                                        -- 转实付（日）
       adv_payment_close_amt,                                          -- 期末预付（日快照）
       revenue_confirm_amt,                                            -- 履约收入（日）
       cost_confirm_amt,                                               -- 成本结算（日）
       net_ticket_qty,                                                 -- 净票数（日）
       balance_open_amt,                                               -- 期初余额（日快照）
       balance_in_amt,                                                 -- 资金流入（日）
       balance_out_amt,                                                -- 资金流出（日）
       balance_close_amt,                                              -- 期末余额（日快照）
       recharge_amt,                                                   -- 充值（日）
       withdraw_amt,                                                   -- 提现（日）
       expense_income_amt,                                             -- 费用收入（日）
       expense_out_amt,                                                -- 费用支出（日）
       unclassified_flow_qty,                                          -- 待归类流水笔数（日）
       travel_date,                                                    -- 数据日期
       etl_time                                                        -- ETL 加载时间｜按离线表字段顺序输出（两表结构完全一致）
FROM res;   -- 读上一步 res（结果（列名与离线一致））

-- ② 离线 T+1 同步覆盖：离线 ads.ads_fin_merchant_report_di 当日分区跑完且质检通过后执行（离线调度的下游节点）
--    覆盖前先做实时 / 离线对账（差异记日志告警，以离线为准），再整体替换该日分区；今日之后的实时重算从覆盖后的结果起算
SET dynamic_overwrite = true;   -- 动态覆盖：只替换结果涉及的日分区
INSERT OVERWRITE ads.ads_fin_merchant_report_rt (   -- 写入目标表（列清单与离线表一致）
       merchant_tenant_id,                                             -- 本方商户租户ID
       adv_receipt_open_amt,                                           -- 期初预收（日快照）
       adv_receipt_receive_amt,                                        -- 本期收（日）
       adv_receipt_refund_amt,                                         -- 本期退（日）
       adv_receipt_to_revenue_amt,                                     -- 转实收（日）
       adv_receipt_close_amt,                                          -- 期末预收（日快照）
       adv_payment_open_amt,                                           -- 期初预付（日快照）
       adv_payment_pay_amt,                                            -- 本期付（日）
       adv_payment_return_amt,                                         -- 本期退回（日）
       adv_payment_to_cost_amt,                                        -- 转实付（日）
       adv_payment_close_amt,                                          -- 期末预付（日快照）
       revenue_confirm_amt,                                            -- 履约收入（日）
       cost_confirm_amt,                                               -- 成本结算（日）
       net_ticket_qty,                                                 -- 净票数（日）
       balance_open_amt,                                               -- 期初余额（日快照）
       balance_in_amt,                                                 -- 资金流入（日）
       balance_out_amt,                                                -- 资金流出（日）
       balance_close_amt,                                              -- 期末余额（日快照）
       recharge_amt,                                                   -- 充值（日）
       withdraw_amt,                                                   -- 提现（日）
       expense_income_amt,                                             -- 费用收入（日）
       expense_out_amt,                                                -- 费用支出（日）
       unclassified_flow_qty,                                          -- 待归类流水笔数（日）
       travel_date,                                                    -- 数据日期
       etl_time                                                        -- ETL 加载时间
)
SELECT merchant_tenant_id,                                             -- 本方商户租户ID
       adv_receipt_open_amt,                                           -- 期初预收（日快照）
       adv_receipt_receive_amt,                                        -- 本期收（日）
       adv_receipt_refund_amt,                                         -- 本期退（日）
       adv_receipt_to_revenue_amt,                                     -- 转实收（日）
       adv_receipt_close_amt,                                          -- 期末预收（日快照）
       adv_payment_open_amt,                                           -- 期初预付（日快照）
       adv_payment_pay_amt,                                            -- 本期付（日）
       adv_payment_return_amt,                                         -- 本期退回（日）
       adv_payment_to_cost_amt,                                        -- 转实付（日）
       adv_payment_close_amt,                                          -- 期末预付（日快照）
       revenue_confirm_amt,                                            -- 履约收入（日）
       cost_confirm_amt,                                               -- 成本结算（日）
       net_ticket_qty,                                                 -- 净票数（日）
       balance_open_amt,                                               -- 期初余额（日快照）
       balance_in_amt,                                                 -- 资金流入（日）
       balance_out_amt,                                                -- 资金流出（日）
       balance_close_amt,                                              -- 期末余额（日快照）
       recharge_amt,                                                   -- 充值（日）
       withdraw_amt,                                                   -- 提现（日）
       expense_income_amt,                                             -- 费用收入（日）
       expense_out_amt,                                                -- 费用支出（日）
       unclassified_flow_qty,                                          -- 待归类流水笔数（日）
       travel_date,                                                    -- 数据日期
       etl_time                                                        -- ETL 加载时间
FROM hive_catalog.ads.ads_fin_merchant_report_di   -- 读Hive 外表「商户财务报表总览（日）」
WHERE travel_date = '${bizdate}';                                      -- 只取当日分区
