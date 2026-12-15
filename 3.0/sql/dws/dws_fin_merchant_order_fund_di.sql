-- ================================================================================================
-- dws.dws_fin_merchant_order_fund_di  商户订单资金日汇总
-- 依据：《3.0 通用财务报表 · 需求说明》v1.0（2026-11-24）
-- 业务规则：
--   · 期间值（5.7）：本期收 / 退 / 转实收、本期付 / 退回 / 转实付、履约收入、成本结算，及各口径票数
--   · 粒度 = 全部订单维度；维度无值保持为空（界面显示「—」，4.5）
-- 性能：
--   · 一次扫描当日明细，条件聚合出全部列
-- ================================================================================================

INSERT OVERWRITE TABLE dws.dws_fin_merchant_order_fund_di PARTITION (travel_date = '${bizdate}')  -- 写入当日分区
SELECT   -- SELECT
    merchant_tenant_id,                                                       -- 本方商户租户ID
    spu_id,                                                                   -- 产品(SPU)ID
    sku_id,                                                                   -- SKU ID
    channel_type,                                                             -- 下单渠道（维度）
    seller_staff_id,                                                          -- 售票员
    sale_point_code,                                                          -- 售票站点（维度）。待确认
    payer_tenant_id,                                                          -- 付款方
    payer_type,                                                               -- 付款方类型
    payee_tenant_id,                                                          -- 收款方
    payee_type,                                                               -- 收款方类型
    sale_unit_price_amt,                                                      -- 卖出单价
    buy_unit_price_amt,                                                       -- 买入单价
    receive_pay_method_type,                                                  -- 收款支付方式
    pay_pay_method_type,                                                      -- 付款支付方式
    SUM(IF(                                                                   -- 本期收
        report_code = 'ADV_RECEIPT' AND measure_code = 'RECEIVE',
        event_amt,
        0
    )) AS adv_receipt_receive_amt,                                            -- 本期收
    SUM(IF(report_code = 'ADV_RECEIPT' AND measure_code = 'REFUND', event_amt, 0)) AS adv_receipt_refund_amt,  -- 本期退
    SUM(IF(                                                                   -- 转实收
        report_code = 'ADV_RECEIPT' AND measure_code = 'TO_REVENUE',
        event_amt,
        0
    )) AS adv_receipt_to_revenue_amt,                                         -- 转实收
    SUM(IF(report_code = 'ADV_PAYMENT' AND measure_code = 'PAY', event_amt, 0)) AS adv_payment_pay_amt,  -- 本期付
    SUM(IF(report_code = 'ADV_PAYMENT' AND measure_code = 'RETURN', event_amt, 0)) AS adv_payment_return_amt,  -- 本期退回
    SUM(IF(                                                                   -- 转实付
        report_code = 'ADV_PAYMENT' AND measure_code = 'TO_COST',
        event_amt,
        0
    )) AS adv_payment_to_cost_amt,                                            -- 转实付
    SUM(IF(report_code = 'REVENUE' AND measure_code = 'CONFIRM', event_amt, 0)) AS revenue_confirm_amt,  -- 履约收入
    SUM(IF(report_code = 'COST' AND measure_code = 'CONFIRM', event_amt, 0)) AS cost_confirm_amt,  -- 成本结算
    SUM(IF(measure_code='RECEIVE', ticket_net_qty, 0)) AS sale_ticket_qty,    -- 售票数
    SUM(IF(measure_code='REFUND', -ticket_net_qty, 0)) AS refund_ticket_qty,  -- 退款票数
    SUM(IF(measure_code='PAY', ticket_net_qty, 0)) AS buy_ticket_qty,         -- 采购票数
    SUM(IF(measure_code='RETURN', -ticket_net_qty, 0)) AS return_ticket_qty,  -- 退回票数
    SUM(IF(report_code='REVENUE', confirm_ticket_qty, 0)) AS revenue_ticket_qty,  -- 确认收入票数
    SUM(IF(report_code='COST', confirm_ticket_qty, 0)) AS cost_ticket_qty,    -- 确认成本票数
    DATE_FORMAT(CURRENT_TIMESTAMP(), 'yyyy-MM-dd HH:mm:ss') AS etl_time       -- ETL 加载时间
FROM dwd.dwd_fin_merchant_order_fund_di   -- 读「商户订单资金明细（订单报表事实）」
WHERE travel_date = '${bizdate}'                                              -- 只取当日分区
GROUP BY merchant_tenant_id,                                                  -- 按粒度键汇总
         spu_id,                                                              -- 产品(SPU)ID
         sku_id,                                                              -- SKU ID
         channel_type,                                                        -- 下单渠道（维度）
         seller_staff_id,                                                     -- 售票员
         sale_point_code,                                                     -- 售票站点（维度）。待确认
         payer_tenant_id,                                                     -- 付款方
         payer_type,                                                          -- 付款方类型
         payee_tenant_id,                                                     -- 收款方
         payee_type,                                                          -- 收款方类型
         sale_unit_price_amt,                                                 -- 卖出单价
         buy_unit_price_amt,                                                  -- 买入单价
         receive_pay_method_type,                                             -- 收款支付方式
         pay_pay_method_type;
