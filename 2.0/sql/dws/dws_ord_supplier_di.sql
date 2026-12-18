-- ================================================================================================
-- dws.dws_ord_supplier_di  供应商交易日汇总
-- 粒度：1行=1天×供应商
-- 分区：travel_date（YYYYMMDD）
-- 调度：每日，依赖上游 DWD 当日分区
-- 上游：dws_ord_supplier_order_di
-- 性能：
--   · 同一来源的指标在一个子查询里预聚合（一次扫描），各来源 UNION ALL 后按粒度汇总，不做明细级 JOIN
--   · 去重类指标存位图（TO_BITMAP / BITMAP_UNION，UDF 与 PFT3.0 同一套），任意周期 BITMAP_UNION_COUNT
--   · 来源：sord = dws.dws_ord_supplier_order_di（供应商×订单×日 上卷）
-- ================================================================================================
INSERT OVERWRITE TABLE dws.dws_ord_supplier_di PARTITION (travel_date = '${bizdate}')  -- 写入当日分区
SELECT
    supplier_id,                                                                  -- 供应商ID（租户ID）
    SUM(order_order_qty)                                         AS order_order_qty,  -- 预订订单数
    SUM(order_ticket_qty)                                        AS order_ticket_qty,  -- 预订票数
    SUM(order_sale_amt)                                          AS order_sale_amt,  -- 预订金额
    SUM(order_cost_amt)                                          AS order_cost_amt,  -- 预订成本金额
    SUM(pay_order_qty)                                           AS pay_order_qty,  -- 支付订单数
    SUM(pay_ticket_qty)                                          AS pay_ticket_qty,  -- 支付票数
    SUM(pay_sale_amt)                                            AS pay_sale_amt,  -- 支付金额
    SUM(cancel_order_qty)                                        AS cancel_order_qty,  -- 取消订单数
    SUM(cancel_ticket_qty)                                       AS cancel_ticket_qty,  -- 取消票数
    SUM(cancel_sale_amt)                                         AS cancel_sale_amt,  -- 取消金额
    SUM(cancel_cost_amt)                                         AS cancel_cost_amt,  -- 取消成本金额
    SUM(verify_order_qty)                                        AS verify_order_qty,  -- 验证订单数
    SUM(verify_ticket_qty)                                       AS verify_ticket_qty,  -- 验证票数
    SUM(verify_sale_amt)                                         AS verify_sale_amt,  -- 验证金额
    SUM(verify_cost_amt)                                         AS verify_cost_amt,  -- 验证成本金额
    SUM(finish_order_qty)                                        AS finish_order_qty,  -- 完结订单数
    SUM(finish_ticket_qty)                                       AS finish_ticket_qty,  -- 完结票数
    SUM(finish_sale_amt)                                         AS finish_sale_amt,  -- 完结金额
    SUM(finish_cost_amt)                                         AS finish_cost_amt,  -- 完结成本金额
    SUM(revoke_order_qty)                                        AS revoke_order_qty,  -- 撤销订单数
    SUM(revoke_ticket_qty)                                       AS revoke_ticket_qty,  -- 撤销票数
    SUM(revoke_sale_amt)                                         AS revoke_sale_amt,  -- 撤销金额
    SUM(revoke_cost_amt)                                         AS revoke_cost_amt,  -- 撤销成本金额
    SUM(print_order_qty)                                         AS print_order_qty,  -- 取票订单数
    SUM(print_ticket_qty)                                        AS print_ticket_qty,  -- 取票票数
    SUM(print_sale_amt)                                          AS print_sale_amt,  -- 取票金额
    SUM(after_sale_ticket_qty)                                   AS after_sale_ticket_qty,  -- 售后票数
    SUM(after_sale_refund_amt)                                   AS after_sale_refund_amt,  -- 售后退回金额
    SUM(after_sale_income_amt)                                   AS after_sale_income_amt,  -- 售后收入金额
    BITMAP_UNION(buyer_qty)                                      AS buyer_qty,    -- 购买人数
    SUM(pay_cost_amt)                                            AS pay_cost_amt,  -- 支付成本金额
    SUM(cancel_fee_amt)                                          AS cancel_fee_amt,  -- 取消手续费
    SUM(revoke_fee_amt)                                          AS revoke_fee_amt,  -- 撤销手续费
    SUM(pay_sale_discount_amt)                                   AS pay_sale_discount_amt,  -- 预订销售优惠金额
    SUM(pay_cost_discount_amt)                                   AS pay_cost_discount_amt,  -- 预订采购优惠金额
    SUM(verify_sale_discount_amt)                                AS verify_sale_discount_amt,  -- 核销销售优惠金额
    SUM(verify_cost_discount_amt)                                AS verify_cost_discount_amt,  -- 核销采购优惠金额
    SUM(cancel_sale_discount_amt)                                AS cancel_sale_discount_amt,  -- 取消销售优惠金额
    SUM(cancel_cost_discount_amt)                                AS cancel_cost_discount_amt,  -- 取消采购优惠金额
    SUM(revoke_sale_discount_amt)                                AS revoke_sale_discount_amt,  -- 撤销销售优惠金额
    SUM(revoke_cost_discount_amt)                                AS revoke_cost_discount_amt,  -- 撤销采购优惠金额
    SUM(cancel_cost_fee_amt)                                     AS cancel_cost_fee_amt,  -- 取消采购手续费
    SUM(revoke_cost_fee_amt)                                     AS revoke_cost_fee_amt,  -- 撤销采购手续费
    SUM(after_sale_cost_amt)                                     AS after_sale_cost_amt,  -- 售后支出金额
    SUM(reprint_ticket_qty)                                      AS reprint_ticket_qty,  -- 重打印票数
    DATE_FORMAT(CURRENT_TIMESTAMP(), 'yyyy-MM-dd HH:mm:ss') AS etl_time           -- ETL 加载时间
FROM (
    -- sord：供应商×订单×日 上卷
    SELECT
        COALESCE(supplier_id, CAST(-1 AS BIGINT))                    AS supplier_id,  -- 供应商ID（租户ID）
        SUM(order_order_qty)                                         AS order_order_qty,  -- 预订订单数
        SUM(order_ticket_qty)                                        AS order_ticket_qty,  -- 预订票数
        SUM(order_sale_amt)                                          AS order_sale_amt,  -- 预订金额
        SUM(order_cost_amt)                                          AS order_cost_amt,  -- 预订成本金额
        SUM(pay_order_qty)                                           AS pay_order_qty,  -- 支付订单数
        SUM(pay_ticket_qty)                                          AS pay_ticket_qty,  -- 支付票数
        SUM(pay_sale_amt)                                            AS pay_sale_amt,  -- 支付金额
        SUM(cancel_order_qty)                                        AS cancel_order_qty,  -- 取消订单数
        SUM(cancel_ticket_qty)                                       AS cancel_ticket_qty,  -- 取消票数
        SUM(cancel_sale_amt)                                         AS cancel_sale_amt,  -- 取消金额
        SUM(cancel_cost_amt)                                         AS cancel_cost_amt,  -- 取消成本金额
        SUM(verify_order_qty)                                        AS verify_order_qty,  -- 验证订单数
        SUM(verify_ticket_qty)                                       AS verify_ticket_qty,  -- 验证票数
        SUM(verify_sale_amt)                                         AS verify_sale_amt,  -- 验证金额
        SUM(verify_cost_amt)                                         AS verify_cost_amt,  -- 验证成本金额
        SUM(finish_order_qty)                                        AS finish_order_qty,  -- 完结订单数
        SUM(finish_ticket_qty)                                       AS finish_ticket_qty,  -- 完结票数
        SUM(finish_sale_amt)                                         AS finish_sale_amt,  -- 完结金额
        SUM(finish_cost_amt)                                         AS finish_cost_amt,  -- 完结成本金额
        SUM(revoke_order_qty)                                        AS revoke_order_qty,  -- 撤销订单数
        SUM(revoke_ticket_qty)                                       AS revoke_ticket_qty,  -- 撤销票数
        SUM(revoke_sale_amt)                                         AS revoke_sale_amt,  -- 撤销金额
        SUM(revoke_cost_amt)                                         AS revoke_cost_amt,  -- 撤销成本金额
        SUM(print_order_qty)                                         AS print_order_qty,  -- 取票订单数
        SUM(print_ticket_qty)                                        AS print_ticket_qty,  -- 取票票数
        SUM(print_sale_amt)                                          AS print_sale_amt,  -- 取票金额
        SUM(after_sale_ticket_qty)                                   AS after_sale_ticket_qty,  -- 售后票数
        SUM(after_sale_refund_amt)                                   AS after_sale_refund_amt,  -- 售后退回金额
        SUM(after_sale_income_amt)                                   AS after_sale_income_amt,  -- 售后收入金额
        BITMAP_UNION(buyer_qty)                                      AS buyer_qty,  -- 购买人数
        SUM(pay_cost_amt)                                            AS pay_cost_amt,  -- 支付成本金额
        SUM(cancel_fee_amt)                                          AS cancel_fee_amt,  -- 取消手续费
        SUM(revoke_fee_amt)                                          AS revoke_fee_amt,  -- 撤销手续费
        SUM(pay_sale_discount_amt)                                   AS pay_sale_discount_amt,  -- 预订销售优惠金额
        SUM(pay_cost_discount_amt)                                   AS pay_cost_discount_amt,  -- 预订采购优惠金额
        SUM(verify_sale_discount_amt)                                AS verify_sale_discount_amt,  -- 核销销售优惠金额
        SUM(verify_cost_discount_amt)                                AS verify_cost_discount_amt,  -- 核销采购优惠金额
        SUM(cancel_sale_discount_amt)                                AS cancel_sale_discount_amt,  -- 取消销售优惠金额
        SUM(cancel_cost_discount_amt)                                AS cancel_cost_discount_amt,  -- 取消采购优惠金额
        SUM(revoke_sale_discount_amt)                                AS revoke_sale_discount_amt,  -- 撤销销售优惠金额
        SUM(revoke_cost_discount_amt)                                AS revoke_cost_discount_amt,  -- 撤销采购优惠金额
        SUM(cancel_cost_fee_amt)                                     AS cancel_cost_fee_amt,  -- 取消采购手续费
        SUM(revoke_cost_fee_amt)                                     AS revoke_cost_fee_amt,  -- 撤销采购手续费
        SUM(after_sale_cost_amt)                                     AS after_sale_cost_amt,  -- 售后支出金额
        SUM(reprint_ticket_qty)                                      AS reprint_ticket_qty  -- 重打印票数
    FROM dws.dws_ord_supplier_order_di                                            -- 直接由供应商×订单上卷（不再经供应商×票，少一跳）
    WHERE travel_date = '${bizdate}'                                              -- 只取当日分区
    GROUP BY COALESCE(supplier_id, CAST(-1 AS BIGINT))                            -- 按粒度键汇总
) u                                                                               -- 各来源合并后的明细
GROUP BY supplier_id                                                              -- 按粒度键汇总
