-- ================================================================================================
-- ads.ads_fin_order_report_dim_rt  订单报表多维汇总（服务表）
-- 依据：《3.0 通用财务报表 · 需求说明》v1.0（2026-11-24）
-- 业务规则：
--   · 与离线 ads_fin_order_report_dim_di 同一套通用列、同一表结构；实时只重算今日分区，T+1 离线跑完后同步覆盖该日分区
--   · 今日日终余额 = 本表昨日分区的 close_amt（离线已覆盖则为 T+1 定版，否则为实时当时算的值）+ 今日余额影响
--   · 只保留有发生额或有余额的组合
-- 性能：
--   · StarRocks 定时任务 1 分钟一次；只扫今日明细分区 + 本表昨日一个分区
-- ================================================================================================
-- ① 实时：每分钟重算处理窗口（今日；零点后 10 分钟内含昨日收尾），只覆盖结果里出现的 travel_date 分区
--    期初 / 期末是时点值：今日余额从本表昨日分区起算，不依赖离线是否已跑完
SUBMIT TASK ads_fin_order_report_dim_rt_task
SCHEDULE EVERY (INTERVAL 1 MINUTE)
PROPERTIES ("session.dynamic_overwrite" = "true")  -- 动态覆盖：只替换本次结果涉及的日分区，历史分区不动（StarRocks ≥ 3.4；低版本改为按分区名覆盖）
AS
INSERT OVERWRITE ads.ads_fin_order_report_dim_rt (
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
       pay_pay_method_type,      -- 付款支付方式
       in_amt,                   -- 本期收 / 本期付
       out_amt,                  -- 本期退 / 本期退回
       trans_amt,                -- 转实收 / 转实付
       confirm_amt,              -- 履约收入 / 成本结算
       close_amt,                -- 期末预收 / 期末预付（日终时点值）
       net_ticket_qty,           -- 净票数（预收 / 预付）
       confirm_ticket_qty,       -- 核销票数（确认收入 / 确认成本）
       travel_date,              -- 数据日期
       etl_time                  -- ETL 加载时间
)
WITH d AS (                      -- 处理窗口内各日、各维度组合的期间值与余额变动
    SELECT travel_date,          -- 数据日期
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
           pay_pay_method_type,  -- 付款支付方式
           SUM(IF(measure_code IN ('RECEIVE', 'PAY'), event_amt, 0))          AS in_amt,  -- 本期收 / 本期付
           SUM(IF(measure_code IN ('REFUND', 'RETURN'), event_amt, 0))        AS out_amt,  -- 本期退 / 本期退回
           SUM(IF(measure_code IN ('TO_REVENUE', 'TO_COST'), event_amt, 0))   AS trans_amt,  -- 转实收 / 转实付
           SUM(IF(measure_code = 'CONFIRM', event_amt, 0))                    AS confirm_amt,  -- 履约收入 / 成本结算｜确认收入 / 确认成本
           SUM(IF(report_code IN ('ADV_RECEIPT', 'ADV_PAYMENT'), balance_effect_amt, 0)) AS chg_amt,  -- 变动金额（元）｜预收 / 预付余额当日变动
           SUM(ticket_net_qty)                                                AS net_ticket_qty,  -- 净票数（预收 / 预付）｜净票数（售 − 退）
           SUM(confirm_ticket_qty)                                            AS confirm_ticket_qty  -- 核销票数（确认收入 / 确认成本）｜核销票数
    FROM dwd.dwd_fin_merchant_order_fund_rt
    WHERE travel_date >= DATE_FORMAT(DATE_SUB(NOW(), INTERVAL 10 MINUTE), '%Y%m%d')  -- 只处理今日（零点后 10 分钟内含昨日收尾）
    GROUP BY travel_date,        -- 按粒度键汇总
             merchant_tenant_id,  -- 本方商户租户ID
             report_code,        -- 报表
             spu_id,             -- 产品(SPU)ID
             sku_id,             -- SKU ID
             channel_type,       -- 下单渠道（维度）
             seller_staff_id,    -- 售票员
             sale_point_code,    -- 售票站点
             payer_tenant_id,    -- 付款方
             payer_type,         -- 付款方类型
             payee_tenant_id,    -- 收款方
             payee_type,         -- 收款方类型
             sale_unit_price_amt,  -- 卖出单价
             buy_unit_price_amt,  -- 买入单价
             receive_pay_method_type,  -- 收款支付方式
             pay_pay_method_type  -- 付款支付方式
),
dd AS (                          -- 要出的日期：今日（零点后 10 分钟内另含昨日）
    SELECT DATE_FORMAT(DATE_SUB(NOW(), INTERVAL 10 MINUTE), '%Y%m%d') AS travel_date  -- 数据日期
    UNION
    SELECT DATE_FORMAT(NOW(), '%Y%m%d')
),
y AS (                           -- 余额起点：本表窗口首日前一天的日终余额
    SELECT merchant_tenant_id,   -- 本方商户租户ID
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
           pay_pay_method_type,  -- 付款支付方式
           close_amt             -- 期末预收 / 期末预付（日终时点值）
    FROM ads.ads_fin_order_report_dim_rt
    WHERE travel_date = DATE_FORMAT(DATE_SUB(DATE_SUB(NOW(), INTERVAL 10 MINUTE), INTERVAL 1 DAY), '%Y%m%d')
      AND close_amt <> 0
),
u AS (
    SELECT travel_date,          -- 数据日期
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
           pay_pay_method_type,  -- 付款支付方式
           in_amt,               -- 本期收 / 本期付
           out_amt,              -- 本期退 / 本期退回
           trans_amt,            -- 转实收 / 转实付
           confirm_amt,          -- 履约收入 / 成本结算
           CAST(0 AS DECIMAL(18,2)) AS close_amt, net_ticket_qty, confirm_ticket_qty
    FROM d
    UNION ALL                    -- 日终余额 = 起点余额 + 截至当天的累计变动
    SELECT dd.travel_date,       -- 数据日期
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
           pay_pay_method_type,  -- 付款支付方式
           0,
           0,
           0,
           0,
           close_amt,            -- 期末预收 / 期末预付（日终时点值）
           0,
           0
    FROM y CROSS JOIN dd
    UNION ALL
    SELECT dd.travel_date,       -- 数据日期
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
           pay_pay_method_type,  -- 付款支付方式
           0,
           0,
           0,
           0,
           d.chg_amt,
           0,
           0
    FROM d JOIN dd ON d.travel_date <= dd.travel_date
),
res AS (                         -- 结果列与离线 ads_fin_order_report_dim_di 同名同义
    SELECT travel_date,          -- 数据日期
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
           pay_pay_method_type,  -- 付款支付方式
           SUM(in_amt) AS in_amt,  -- 本期收 / 本期付
           SUM(out_amt) AS out_amt,  -- 本期退 / 本期退回
           SUM(trans_amt) AS trans_amt,  -- 转实收 / 转实付
           SUM(confirm_amt) AS confirm_amt,  -- 履约收入 / 成本结算
           SUM(close_amt) AS close_amt,  -- 期末预收 / 期末预付（日终时点值）
           SUM(net_ticket_qty) AS net_ticket_qty,  -- 净票数（预收 / 预付）
           SUM(confirm_ticket_qty) AS confirm_ticket_qty,  -- 核销票数（确认收入 / 确认成本）
           DATE_FORMAT(NOW(), '%Y-%m-%d %H:%i:%s') AS etl_time  -- ETL 加载时间｜本次重算时间（页面「数据截至」）
    FROM u
    GROUP BY travel_date,        -- 按粒度键汇总
             merchant_tenant_id,  -- 本方商户租户ID
             report_code,        -- 报表
             spu_id,             -- 产品(SPU)ID
             sku_id,             -- SKU ID
             channel_type,       -- 下单渠道（维度）
             seller_staff_id,    -- 售票员
             sale_point_code,    -- 售票站点
             payer_tenant_id,    -- 付款方
             payer_type,         -- 付款方类型
             payee_tenant_id,    -- 收款方
             payee_type,         -- 收款方类型
             sale_unit_price_amt,  -- 卖出单价
             buy_unit_price_amt,  -- 买入单价
             receive_pay_method_type,  -- 收款支付方式
             pay_pay_method_type  -- 付款支付方式
    HAVING SUM(ABS(in_amt)) + SUM(ABS(out_amt)) + SUM(ABS(trans_amt)) + SUM(ABS(confirm_amt)) + ABS(SUM(close_amt)) > 0
)
SELECT merchant_tenant_id,       -- 本方商户租户ID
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
       pay_pay_method_type,      -- 付款支付方式
       in_amt,                   -- 本期收 / 本期付
       out_amt,                  -- 本期退 / 本期退回
       trans_amt,                -- 转实收 / 转实付
       confirm_amt,              -- 履约收入 / 成本结算
       close_amt,                -- 期末预收 / 期末预付（日终时点值）
       net_ticket_qty,           -- 净票数（预收 / 预付）
       confirm_ticket_qty,       -- 核销票数（确认收入 / 确认成本）
       travel_date,              -- 数据日期
       etl_time                  -- ETL 加载时间｜按离线表字段顺序输出（两表结构完全一致）
FROM res;

-- ② 离线 T+1 同步覆盖：离线 ads.ads_fin_order_report_dim_di 当日分区跑完且质检通过后执行（离线调度的下游节点）
--    覆盖前先做实时 / 离线对账（差异记日志告警，以离线为准），再整体替换该日分区；今日之后的实时重算从覆盖后的结果起算
SET dynamic_overwrite = true;
INSERT OVERWRITE ads.ads_fin_order_report_dim_rt (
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
       pay_pay_method_type,      -- 付款支付方式
       in_amt,                   -- 本期收 / 本期付
       out_amt,                  -- 本期退 / 本期退回
       trans_amt,                -- 转实收 / 转实付
       confirm_amt,              -- 履约收入 / 成本结算
       close_amt,                -- 期末预收 / 期末预付（日终时点值）
       net_ticket_qty,           -- 净票数（预收 / 预付）
       confirm_ticket_qty,       -- 核销票数（确认收入 / 确认成本）
       travel_date,              -- 数据日期
       etl_time                  -- ETL 加载时间
)
SELECT merchant_tenant_id,       -- 本方商户租户ID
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
       pay_pay_method_type,      -- 付款支付方式
       in_amt,                   -- 本期收 / 本期付
       out_amt,                  -- 本期退 / 本期退回
       trans_amt,                -- 转实收 / 转实付
       confirm_amt,              -- 履约收入 / 成本结算
       close_amt,                -- 期末预收 / 期末预付（日终时点值）
       net_ticket_qty,           -- 净票数（预收 / 预付）
       confirm_ticket_qty,       -- 核销票数（确认收入 / 确认成本）
       travel_date,              -- 数据日期
       etl_time                  -- ETL 加载时间
FROM hive_catalog.ads.ads_fin_order_report_dim_di
WHERE travel_date = '${bizdate}';  -- 只取当日分区
