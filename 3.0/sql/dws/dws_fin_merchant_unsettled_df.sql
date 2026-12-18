-- ================================================================================================
-- dws.dws_fin_merchant_unsettled_df  预收预付在途快照
-- 依据：《3.0 通用财务报表 · 需求说明》v1.0（2026-11-24）
-- 业务规则：
--   · 粒度：1 行 = 1 本方商户 × 1 报表（预收 / 预付）× 1 张票，只保留在途金额不为 0 的票（归零即出快照）
--   · 今日在途 = 昨日快照 + 今日预收 / 预付明细的余额影响（收 / 付 +，退 / 退回 / 转实收 / 转实付 −，含当日入账的调整行）
--   · 期初 = 区间首日前一天的快照，期末 = 区间末日的快照（5.7）；按票保留全部订单维度，所以按任意维度拆分期初 / 期末都成立
--   · 订单维度以首次进入快照时为准（昨日有就用昨日的）；当日首次出现的票取「首笔收 / 付」那一行的维度（票数记在那一行），组合支付不会因为各笔支付方式不同而取到任意一笔
-- 性能：
--   · 只读昨日快照一个分区 + 今日明细一个分区，不回扫历史
--   · 今日明细按票一次开窗（金额 / 票数求和 + 取首笔），不对十几个维度逐列 MAX
-- ================================================================================================

WITH n AS (   -- 今日变动：每张票一行
    SELECT *
    FROM (SELECT merchant_tenant_id, report_code, ticket_no, order_no,
                 spu_id, sku_id, channel_type, seller_staff_id, sale_point_code,
                 payer_tenant_id, payer_type, payee_tenant_id, payee_type, sale_unit_price_amt,
                 buy_unit_price_amt, receive_pay_method_type, pay_pay_method_type,
                 SUM(balance_effect_amt) OVER w AS chg_amt,   -- 今日余额影响合计（带符号）
                 SUM(ticket_net_qty) OVER w     AS chg_qty,   -- 今日票数变动（收 / 付 +1，退 / 退回 −1，结转 0）
                 -- 首笔收 / 付那一行排第一（只有它的 ticket_net_qty = 1）；当天只有退 / 结转的票按时间取第一行
                 ROW_NUMBER() OVER (PARTITION BY merchant_tenant_id, report_code, ticket_no
                                    ORDER BY ticket_net_qty DESC, event_time, fund_event_id) AS rn
          FROM dwd.dwd_fin_merchant_order_fund_di
          WHERE travel_date = '${bizdate}'                              -- 今日分区（正常行 + 当日入账的调整行）
            AND report_code IN ('ADV_RECEIPT', 'ADV_PAYMENT')
          WINDOW w AS (PARTITION BY merchant_tenant_id, report_code, ticket_no)) t
    WHERE rn = 1
),
p AS (   -- 昨日在途快照（全列）
    SELECT * FROM dws.dws_fin_merchant_unsettled_df WHERE travel_date = DATE_FORMAT(DATE_SUB(TO_DATE('${bizdate}', 'yyyyMMdd'), 1), 'yyyyMMdd')
)
INSERT OVERWRITE TABLE dws.dws_fin_merchant_unsettled_df PARTITION (travel_date = '${bizdate}')
SELECT
    COALESCE(p.merchant_tenant_id, n.merchant_tenant_id)            AS merchant_tenant_id,
    COALESCE(p.report_code, n.report_code)                          AS report_code,
    COALESCE(p.ticket_no, n.ticket_no)                              AS ticket_no,
    -- 维度整行取一边：昨日快照里有这张票就全部沿用（首次进入时的值），否则全部取今日首笔；不逐列 COALESCE，避免两边拼出一行
    IF(p.ticket_no IS NULL, n.order_no, p.order_no)                                  AS order_no,
    IF(p.ticket_no IS NULL, n.spu_id, p.spu_id)                                      AS spu_id,
    IF(p.ticket_no IS NULL, n.sku_id, p.sku_id)                                      AS sku_id,
    IF(p.ticket_no IS NULL, n.channel_type, p.channel_type)                          AS channel_type,
    IF(p.ticket_no IS NULL, n.seller_staff_id, p.seller_staff_id)                    AS seller_staff_id,
    IF(p.ticket_no IS NULL, n.sale_point_code, p.sale_point_code)                    AS sale_point_code,
    IF(p.ticket_no IS NULL, n.payer_tenant_id, p.payer_tenant_id)                    AS payer_tenant_id,
    IF(p.ticket_no IS NULL, n.payer_type, p.payer_type)                              AS payer_type,
    IF(p.ticket_no IS NULL, n.payee_tenant_id, p.payee_tenant_id)                    AS payee_tenant_id,
    IF(p.ticket_no IS NULL, n.payee_type, p.payee_type)                              AS payee_type,
    IF(p.ticket_no IS NULL, n.sale_unit_price_amt, p.sale_unit_price_amt)            AS sale_unit_price_amt,
    IF(p.ticket_no IS NULL, n.buy_unit_price_amt, p.buy_unit_price_amt)              AS buy_unit_price_amt,
    IF(p.ticket_no IS NULL, n.receive_pay_method_type, p.receive_pay_method_type)    AS receive_pay_method_type,
    IF(p.ticket_no IS NULL, n.pay_pay_method_type, p.pay_pay_method_type)            AS pay_pay_method_type,
    COALESCE(p.unsettled_amt, 0) + COALESCE(n.chg_amt, 0)           AS unsettled_amt,          -- 日终在途金额（期末预收 / 期末预付）
    COALESCE(p.unsettled_ticket_qty, 0) + COALESCE(n.chg_qty, 0)    AS unsettled_ticket_qty,   -- 日终在途票数
    COALESCE(p.first_event_date, '${bizdate}')                     AS first_event_date,       -- 首次进入在途的日期
    DATE_FORMAT(CURRENT_TIMESTAMP(), 'yyyy-MM-dd HH:mm:ss') AS etl_time
FROM n
FULL OUTER JOIN p
  ON p.merchant_tenant_id = n.merchant_tenant_id AND p.report_code = n.report_code AND p.ticket_no = n.ticket_no
WHERE COALESCE(p.unsettled_amt, 0) + COALESCE(n.chg_amt, 0) <> 0;   -- 金额是 DECIMAL，归零即精确为 0，不用 ROUND
