-- ================================================================================================
-- ads.ads_fin_order_report_dim_rt  订单报表多维汇总（今日实时）
-- 依据：《3.0 通用财务报表 · 需求说明》v1.0（2026-11-24）
-- 业务规则：
--   · 算昨日 + 今日两天：早上离线 T+1 跑完前，昨日仍由本表兜底；跑完后报表服务按定版水位切到离线表（6.1 分段拼接）
--   · 日终余额 = 前天 close_amt（离线定版，同步到 StarRocks，任何时候都已就绪）+ 截至当天的累计余额影响
--   · 与离线同一套通用列；只保留有发生额或有余额的组合
-- 性能：
--   · StarRocks 异步物化视图，1 分钟刷新
-- ================================================================================================
-- 补 0 / 补空列：多来源 UNION ALL 时，某来源不产出的指标补 0 或空，外层按粒度 SUM 后即为各来源之和，不影响结果

CREATE MATERIALIZED VIEW IF NOT EXISTS ads.ads_fin_order_report_dim_rt  -- 异步物化视图，StarRocks 定时刷新
REFRESH ASYNC EVERY (INTERVAL 1 MINUTE)
AS
WITH d AS (                        -- 昨日、今日各自的期间值与余额变动
    SELECT travel_date,            -- 数据日期
           merchant_tenant_id,     -- 本方商户租户ID
           report_code,            -- 报表
           spu_id,                 -- 产品(SPU)ID
           sku_id,                 -- SKU ID
           channel_type,           -- 下单渠道（维度）
           seller_staff_id,        -- 售票员
           sale_point_code,        -- 售票站点
           payer_tenant_id,        -- 付款方
           payer_type,             -- 付款方类型
           payee_tenant_id,        -- 收款方
           payee_type,             -- 收款方类型
           sale_unit_price_amt,    -- 卖出单价
           buy_unit_price_amt,     -- 买入单价
           receive_pay_method_type,  -- 收款支付方式
           pay_pay_method_type,    -- 付款支付方式
           SUM(IF(measure_code IN ('RECEIVE', 'PAY'), event_amt, 0))          AS in_amt,  -- 本期收 / 本期付
           SUM(IF(measure_code IN ('REFUND', 'RETURN'), event_amt, 0))        AS out_amt,  -- 本期退 / 本期退回
           SUM(IF(measure_code IN ('TO_REVENUE', 'TO_COST'), event_amt, 0))   AS trans_amt,  -- 转实收 / 转实付
           SUM(IF(measure_code = 'CONFIRM', event_amt, 0))                    AS confirm_amt,  -- 履约收入 / 成本结算
           SUM(IF(report_code IN ('ADV_RECEIPT', 'ADV_PAYMENT'), balance_effect_amt, 0)) AS chg_amt,  -- 变动金额（元）
           SUM(ticket_net_qty)                                                AS net_ticket_qty,  -- 净票数（预收 / 预付）
           SUM(confirm_ticket_qty)                                            AS confirm_ticket_qty  -- 核销票数（确认收入 / 确认成本）
    FROM dwd.dwd_fin_merchant_order_fund_rt
    WHERE travel_date >= DATE_FORMAT(DATE_SUB(CURDATE(), INTERVAL 1 DAY), '%Y%m%d')  -- 只取今日数据
    GROUP BY travel_date,          -- 按粒度键汇总
             merchant_tenant_id,   -- 本方商户租户ID
             report_code,          -- 报表
             spu_id,               -- 产品(SPU)ID
             sku_id,               -- SKU ID
             channel_type,         -- 下单渠道（维度）
             seller_staff_id,      -- 售票员
             sale_point_code,      -- 售票站点
             payer_tenant_id,      -- 付款方
             payer_type,           -- 付款方类型
             payee_tenant_id,      -- 收款方
             payee_type,           -- 收款方类型
             sale_unit_price_amt,  -- 卖出单价
             buy_unit_price_amt,   -- 买入单价
             receive_pay_method_type,  -- 收款支付方式
             pay_pay_method_type   -- 付款支付方式
),
dd AS (                            -- 要出的两天
    SELECT DATE_FORMAT(DATE_SUB(CURDATE(), INTERVAL 1 DAY), '%Y%m%d') AS travel_date  -- 数据日期
    UNION ALL
    SELECT DATE_FORMAT(CURDATE(), '%Y%m%d')
),
y AS (                             -- 余额起点：前天日终（离线定版）
    SELECT merchant_tenant_id,     -- 本方商户租户ID
           report_code,            -- 报表
           spu_id,                 -- 产品(SPU)ID
           sku_id,                 -- SKU ID
           channel_type,           -- 下单渠道（维度）
           seller_staff_id,        -- 售票员
           sale_point_code,        -- 售票站点
           payer_tenant_id,        -- 付款方
           payer_type,             -- 付款方类型
           payee_tenant_id,        -- 收款方
           payee_type,             -- 收款方类型
           sale_unit_price_amt,    -- 卖出单价
           buy_unit_price_amt,     -- 买入单价
           receive_pay_method_type,  -- 收款支付方式
           pay_pay_method_type,    -- 付款支付方式
           close_amt               -- 期末预收 / 期末预付（日终时点值）
    FROM ads.ads_fin_order_report_dim_di
    WHERE travel_date = DATE_FORMAT(DATE_SUB(CURDATE(), INTERVAL 2 DAY), '%Y%m%d') AND close_amt <> 0  -- 只取今日数据
),
u AS (
    SELECT travel_date,            -- 数据日期
           merchant_tenant_id,     -- 本方商户租户ID
           report_code,            -- 报表
           spu_id,                 -- 产品(SPU)ID
           sku_id,                 -- SKU ID
           channel_type,           -- 下单渠道（维度）
           seller_staff_id,        -- 售票员
           sale_point_code,        -- 售票站点
           payer_tenant_id,        -- 付款方
           payer_type,             -- 付款方类型
           payee_tenant_id,        -- 收款方
           payee_type,             -- 收款方类型
           sale_unit_price_amt,    -- 卖出单价
           buy_unit_price_amt,     -- 买入单价
           receive_pay_method_type,  -- 收款支付方式
           pay_pay_method_type,    -- 付款支付方式
           in_amt,                 -- 本期收 / 本期付
           out_amt,                -- 本期退 / 本期退回
           trans_amt,              -- 转实收 / 转实付
           confirm_amt,            -- 履约收入 / 成本结算
           CAST(0 AS DECIMAL(18,2)) AS close_amt,  -- 期末预收 / 期末预付（日终时点值）：此来源不产出，补0
           net_ticket_qty,         -- 净票数（预收 / 预付）
           confirm_ticket_qty FROM d
    UNION ALL                      -- 每天的日终余额 = 前天余额 + 截至当天的累计变动
    SELECT dd.travel_date,         -- 数据日期
           merchant_tenant_id,     -- 本方商户租户ID
           report_code,            -- 报表
           spu_id,                 -- 产品(SPU)ID
           sku_id,                 -- SKU ID
           channel_type,           -- 下单渠道（维度）
           seller_staff_id,        -- 售票员
           sale_point_code,        -- 售票站点
           payer_tenant_id,        -- 付款方
           payer_type,             -- 付款方类型
           payee_tenant_id,        -- 收款方
           payee_type,             -- 收款方类型
           sale_unit_price_amt,    -- 卖出单价
           buy_unit_price_amt,     -- 买入单价
           receive_pay_method_type,  -- 收款支付方式
           pay_pay_method_type,    -- 付款支付方式
           0,
           0,
           0,
           0,
           close_amt,              -- 期末预收 / 期末预付（日终时点值）
           0,
           0 FROM y CROSS JOIN dd
    UNION ALL
    SELECT dd.travel_date,         -- 数据日期
           merchant_tenant_id,     -- 本方商户租户ID
           report_code,            -- 报表
           spu_id,                 -- 产品(SPU)ID
           sku_id,                 -- SKU ID
           channel_type,           -- 下单渠道（维度）
           seller_staff_id,        -- 售票员
           sale_point_code,        -- 售票站点
           payer_tenant_id,        -- 付款方
           payer_type,             -- 付款方类型
           payee_tenant_id,        -- 收款方
           payee_type,             -- 收款方类型
           sale_unit_price_amt,    -- 卖出单价
           buy_unit_price_amt,     -- 买入单价
           receive_pay_method_type,  -- 收款支付方式
           pay_pay_method_type,    -- 付款支付方式
           0,
           0,
           0,
           0,
           d.chg_amt,
           0,
           0 FROM d JOIN dd ON d.travel_date <= dd.travel_date
)
SELECT travel_date,                -- 数据日期
       merchant_tenant_id,         -- 本方商户租户ID
       report_code,                -- 报表
       spu_id,                     -- 产品(SPU)ID
       sku_id,                     -- SKU ID
       channel_type,               -- 下单渠道（维度）
       seller_staff_id,            -- 售票员
       sale_point_code,            -- 售票站点
       payer_tenant_id,            -- 付款方
       payer_type,                 -- 付款方类型
       payee_tenant_id,            -- 收款方
       payee_type,                 -- 收款方类型
       sale_unit_price_amt,        -- 卖出单价
       buy_unit_price_amt,         -- 买入单价
       receive_pay_method_type,    -- 收款支付方式
       pay_pay_method_type,        -- 付款支付方式
       SUM(in_amt) AS in_amt,      -- 本期收 / 本期付
       SUM(out_amt) AS out_amt,    -- 本期退 / 本期退回
       SUM(trans_amt) AS trans_amt,  -- 转实收 / 转实付
       SUM(confirm_amt) AS confirm_amt,  -- 履约收入 / 成本结算
       SUM(close_amt) AS close_amt,  -- 期末预收 / 期末预付（日终时点值）
       SUM(net_ticket_qty) AS net_ticket_qty,  -- 净票数（预收 / 预付）
       SUM(confirm_ticket_qty) AS confirm_ticket_qty,  -- 核销票数（确认收入 / 确认成本）
       NOW() AS update_time        -- 最近一次刷新时间
FROM u
GROUP BY travel_date,              -- 按粒度键汇总
         merchant_tenant_id,       -- 本方商户租户ID
         report_code,              -- 报表
         spu_id,                   -- 产品(SPU)ID
         sku_id,                   -- SKU ID
         channel_type,             -- 下单渠道（维度）
         seller_staff_id,          -- 售票员
         sale_point_code,          -- 售票站点
         payer_tenant_id,          -- 付款方
         payer_type,               -- 付款方类型
         payee_tenant_id,          -- 收款方
         payee_type,               -- 收款方类型
         sale_unit_price_amt,      -- 卖出单价
         buy_unit_price_amt,       -- 买入单价
         receive_pay_method_type,  -- 收款支付方式
         pay_pay_method_type       -- 付款支付方式
HAVING SUM(ABS(in_amt)) + SUM(ABS(out_amt)) + SUM(ABS(trans_amt)) + SUM(ABS(confirm_amt)) + ABS(SUM(close_amt)) > 0;
