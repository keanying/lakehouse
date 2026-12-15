-- ================================================================================================
-- dwd.dwd_fin_merchant_order_fund_rt  实时商户订单资金明细
-- 依据：《3.0 通用财务报表 · 需求说明》v1.0（2026-11-24）
-- 业务规则：
--   · 与离线 dwd_fin_merchant_order_fund_di 同一套逻辑、同一表结构（7.3：明细与汇总同规则），只处理今日的支付 / 退款 / 核销；昨日及以前由离线 T+1 同步覆盖
--   · 历史支付、票、聚合单、归属规则、结算时点通过 Hive 外表（hive_catalog）读取；今天的票 / 聚合单取实时票明细、实时子单
--   · 离线与实时重叠的票 / 支付按单号取最新一版；退款按完成时间、核销按解冻时间落日期，不按记录所在分区
-- 性能：
--   · StarRocks 定时任务 1 分钟一次，只重算今日分区（动态覆盖）；源表只读昨日 + 今日两个分区，历史支付 / 票走 Hive 外表近 400 天
-- ================================================================================================
-- ① 实时：每分钟重算处理窗口（今日；零点后 10 分钟内含昨日收尾），只覆盖结果里出现的 travel_date 分区
--    资金动作按发生日落分区；跨零点迟到的退款 / 核销按完成时间落今日
-- 置空列：多个源表 UNION ALL 归一时，某源表没有的字段置空（各源表字段对照见各分支）
SUBMIT TASK dwd_fin_merchant_order_fund_rt_task
SCHEDULE EVERY (INTERVAL 1 MINUTE)
PROPERTIES ("session.dynamic_overwrite" = "true")     -- 动态覆盖：只替换本次结果涉及的日分区，历史分区不动（StarRocks ≥ 3.4；低版本改为按分区名覆盖）
AS
INSERT OVERWRITE dwd.dwd_fin_merchant_order_fund_rt (
       fund_event_id,                                 -- 资金动作ID = 来源单号
       event_time,                                    -- 交易时间（明细「交易时间」列）
       merchant_tenant_id,                            -- 本方商户租户ID（报表归属方）
       report_code,                                   -- 报表
       measure_code,                                  -- 报表列
       fee_type_name,                                 -- 费用类型
       event_amt,                                     -- 金额
       balance_effect_amt,                            -- 对本报表余额的影响
       ticket_net_qty,                                -- 票数（预收 / 预付口径）
       confirm_ticket_qty,                            -- 票数（确认收入 / 确认成本口径）
       source_type,                                   -- 来源
       source_no,                                     -- 业务流水号
       payment_no,                                    -- 本方这一侧的支付记录号
       order_group_no,                                -- 业务订单号
       order_no,                                      -- 关联订单号
       ticket_no,                                     -- 票号
       spu_id,                                        -- 产品(SPU)ID
       sku_id,                                        -- SKU ID
       channel_type,                                  -- 下单渠道（维度）
       seller_staff_id,                               -- 售票员
       sale_point_code,                               -- 售票站点
       payer_tenant_id,                               -- 付款方
       payer_type,                                    -- 付款方类型
       payee_tenant_id,                               -- 收款方
       payee_type,                                    -- 收款方类型
       sale_unit_price_amt,                           -- 卖出单价
       buy_unit_price_amt,                            -- 买入单价
       receive_pay_method_type,                       -- 收款支付方式
       pay_pay_method_type,                           -- 付款支付方式
       settle_timing_type,                            -- 结算时点
       travel_date,                                   -- 数据日期
       etl_time                                       -- ETL 加载时间
)
WITH tk0 AS (                                         -- 票：增量表同一张票每次变更都会在变更日分区再出现一次，先按票号取最新一版（否则分摊权重被摊薄、关联翻倍）
    SELECT ticket_no, order_no, order_group_no, spu_id, sku_id, unit_price_amt,
           ROW_NUMBER() OVER (PARTITION BY ticket_no ORDER BY travel_date DESC) AS rn  -- 去重序号（1 = 最新）
    FROM (SELECT ticket_no, order_no, order_group_no, spu_id, sku_id, unit_price_amt, travel_date
        FROM hive_catalog.dwd.dwd_ord_ticket_di WHERE travel_date >= DATE_FORMAT(DATE_SUB(CURDATE(), INTERVAL 400 DAY), '%Y%m%d')
               UNION ALL SELECT ticket_no,
               order_no,                              -- 关联订单号
               order_group_no,                        -- 业务订单号
               spu_id,                                -- 产品(SPU)ID
               sku_id,                                -- SKU ID
               unit_price_amt,
               travel_date FROM dwd.dwd_ord_ticket_rt WHERE travel_date >= DATE_FORMAT(DATE_SUB(CURDATE(), INTERVAL 1 DAY), '%Y%m%d')) t0
),
tk AS (                                               -- 聚合单内按单价占比（全 0 元时均分），用于把按聚合单的支付分摊到票
    SELECT ticket_no, order_no, order_group_no, spu_id, sku_id,
           COALESCE(unit_price_amt / NULLIF(SUM(unit_price_amt) OVER (PARTITION BY order_group_no), 0),
                    1.0 / COUNT(*) OVER (PARTITION BY order_group_no))  AS w  -- 分摊权重（同一订单组按票数均分）
    FROM tk0 WHERE rn = 1
),
pay0 AS (                                             -- 支付记录：同理按支付单号取最新一版（退款后状态变更会再出现一次）
    SELECT *, ROW_NUMBER() OVER (PARTITION BY payment_no ORDER BY travel_date DESC) AS rn,  -- 同一主键多次变更，按 binlog 时间倒序编号
           MIN(IF(                                    -- 首次以已支付出现的分区
               pay_status IN ('PAID', 'PARTIAL_REFUNDED', 'REFUNDED'),
               travel_date,                           -- 数据日期
               NULL
           )) OVER (PARTITION BY payment_no) AS paid_dt
    FROM (SELECT * FROM hive_catalog.dwd.dwd_fin_payment_di WHERE travel_date >= DATE_FORMAT(DATE_SUB(CURDATE(), INTERVAL 400 DAY), '%Y%m%d')
           UNION ALL SELECT * FROM dwd.dwd_fin_payment_rt WHERE travel_date >= DATE_FORMAT(DATE_SUB(CURDATE(), INTERVAL 1 DAY), '%Y%m%d')) p0
),
pay AS (                                              -- 支付记录落到票（近 400 天：退款 / 核销要回找原支付）
    SELECT p.payment_no,                              -- 本方这一侧的支付记录号
           p.order_group_no,                          -- 业务订单号
           COALESCE(NULLIF(p.ticket_no, ''), t.ticket_no) AS ticket_no,  -- 票号
           p.pay_direction_type,
           p.pay_method_type,
           CAST(p.pay_amt * IF(p.ticket_no = '', t.w, 1) AS DECIMAL(18,2)) AS amt,  -- 分摊后金额（元）
           p.pay_time, p.paid_dt, p.payee_tenant_id, p.payer_tenant_id
    FROM pay0 p
    LEFT JOIN tk t ON p.ticket_no = '' AND t.order_group_no = p.order_group_no
    WHERE p.rn = 1 AND p.pay_status IN ('PAID', 'PARTIAL_REFUNDED', 'REFUNDED')
),
side AS (                                             -- (本方商户, 票) → 收侧 / 付侧支付信息（需求 4.4：三对收付维度分开取）
    SELECT merchant_tenant_id, ticket_no,
           MAX(IF(side = 'IN', payment_no, NULL))          AS in_payment_no,  -- 收款支付单号
           MAX(IF(side = 'IN', amt, NULL))                 AS sale_unit_price_amt,  -- 卖出单价
           MAX(IF(side = 'IN', pay_method_type, NULL))     AS receive_pay_method_type,  -- 收款支付方式
           MAX(IF(side = 'IN', pay_time, NULL))            AS in_pay_time,
           MAX(IF(side = 'IN', counterparty, NULL))        AS payer_tenant_id,  -- 付款方
           MAX(IF(side = 'IN', cp_type, NULL))             AS payer_type,  -- 付款方类型
           MAX(IF(side = 'OUT', payment_no, NULL))         AS out_payment_no,  -- 付款支付单号
           MAX(IF(side = 'OUT', amt, NULL))                AS buy_unit_price_amt,  -- 买入单价
           MAX(IF(side = 'OUT', pay_method_type, NULL))    AS pay_pay_method_type,  -- 付款支付方式
           MAX(IF(side = 'OUT', counterparty, NULL))       AS payee_tenant_id,  -- 收款方
           MAX(order_group_no)                             AS order_group_no  -- 业务订单号
    FROM (
        SELECT payee_tenant_id AS merchant_tenant_id,  -- 本方商户租户ID（报表归属方）
               ticket_no,                             -- 票号
               'IN' AS side,                          -- 收付方向：IN-收 / OUT-付
               payment_no,                            -- 本方这一侧的支付记录号
               amt,
               pay_method_type,
               pay_time,
               order_group_no,                        -- 业务订单号
               IF(pay_direction_type = 'OUTBOUND', payer_tenant_id, 0) AS counterparty,  -- 交易对手ID
               IF(pay_direction_type = 'OUTBOUND', 'DISTRIBUTOR', 'CUSTOMER') AS cp_type  -- 交易对手类型
        FROM pay
        UNION ALL
        SELECT payer_tenant_id,                       -- 付款方
               ticket_no,                             -- 票号
               'OUT',
               payment_no,                            -- 本方这一侧的支付记录号
               amt,
               pay_method_type,
               pay_time,
               order_group_no,                        -- 业务订单号
               payee_tenant_id,                       -- 收款方
               'SUPPLIER'
        FROM pay WHERE pay_direction_type = 'OUTBOUND'
    ) x                                               -- 汇总结果，外层再补维度名称
    GROUP BY merchant_tenant_id, ticket_no            -- 按粒度键汇总
),
dims AS (                                             -- 订单维度：产品 / 票种取票，下单渠道 / 售票员取聚合单
    SELECT s.*, t.order_no, t.spu_id, t.sku_id, g.channel_type,
           IF(g.operator_type = 'TENANT_STAFF', g.operator_id, NULL)   AS seller_staff_id,  -- 售票员
           CAST(NULL AS STRING)                                         AS sale_point_code,  -- 售票站点：此源表无此字段，置空
           /* 源端缺口：业务库订单无售票站点 */
           IF(s.out_payment_no IS NULL, 'SELF', 'SUPPLIER')             AS payee_type,  -- 收款方类型
           COALESCE(st.settle_timing_type, sn.settle_timing_type, 'VERIFY') AS settle_timing_type  -- 结算时点｜收款当天的配置；缺当天快照取最新；业务库补字段前缺省 VERIFY（待确认事项）
    FROM side s
    LEFT JOIN tk t ON t.ticket_no = s.ticket_no
    LEFT JOIN (SELECT order_group_no, MAX(channel_type) AS channel_type, MAX(operator_type) AS operator_type, MAX(operator_id) AS operator_id
               FROM (SELECT order_group_no, channel_type, operator_type, operator_id
                   FROM hive_catalog.dwd.dwd_ord_order_group_di WHERE travel_date >= DATE_FORMAT(DATE_SUB(CURDATE(), INTERVAL 400 DAY), '%Y%m%d')
                     UNION ALL SELECT order_group_no,
                     channel_type,                    -- 下单渠道（维度）
                     operator_type,
                     operator_id FROM dwd.dwd_ord_order_rt WHERE travel_date >= DATE_FORMAT(DATE_SUB(CURDATE(), INTERVAL 1 DAY), '%Y%m%d')) og
                         GROUP BY order_group_no) g ON g.order_group_no = s.order_group_no  -- 按粒度键汇总
    LEFT JOIN (                                       -- 关联「」按键聚合｜按收款当天：配置改了只影响之后的新订单（5.8）
        SELECT travel_date,                           -- 数据日期
        tenant_id,
        pay_method_type,
        settle_timing_type FROM hive_catalog.dim.dim_fin_settle_timing_df
            WHERE travel_date >= DATE_FORMAT(DATE_SUB(CURDATE(), INTERVAL 400 DAY), '%Y%m%d')  -- 只取今日数据
    ) st
           ON st.tenant_id = s.merchant_tenant_id     -- 按 merchant_tenant_id→tenant_id 关联｜按 merchant_tenant_id→tenant_id、receive_pay_method_type→pay_method_type 关联
             AND st.pay_method_type = s.receive_pay_method_type
             AND st.travel_date = DATE_FORMAT(s.in_pay_time, '%Y%m%d')
    LEFT JOIN (                                       -- 关联「」按键聚合
        SELECT tenant_id,
        pay_method_type,
        settle_timing_type FROM hive_catalog.dim.dim_fin_settle_timing_df
            WHERE travel_date = (SELECT MAX(travel_date)
                FROM hive_catalog.dim.dim_fin_settle_timing_df WHERE travel_date >= DATE_FORMAT(DATE_SUB(CURDATE(), INTERVAL 3 DAY), '%Y%m%d'))
    ) sn
           ON sn.tenant_id = s.merchant_tenant_id AND sn.pay_method_type = s.receive_pay_method_type  -- 按 merchant_tenant_id→tenant_id、receive_pay_method_type→pay_method_type 关联
),
ref AS (                                              -- 当日成功的退款明细落到票（按退款完成时间，不按明细所在分区）：按退款单票金额占比分摊；售后补偿不纳入（需求第十章 4）
    SELECT r.refund_detail_no,
           r.finish_time,
           p.ticket_no,                               -- 票号
           p.pay_direction_type,
           p.payee_tenant_id,                         -- 收款方
           p.payer_tenant_id,                         -- 付款方
           CAST(r.refund_amt * COALESCE(rt.refund_amt / NULLIF(SUM(rt.refund_amt) OVER (PARTITION BY r.refund_detail_no), 0),
                                        1.0 / COUNT(*) OVER (PARTITION BY r.refund_detail_no)) AS DECIMAL(18,
                                        2)) AS amt    -- 分摊后金额（元）
    FROM (
        SELECT DISTINCT refund_detail_no,
        refund_no,
        payment_no,                                   -- 本方这一侧的支付记录号
        refund_amt,
        finish_time FROM dwd.dwd_fin_refund_payment_rt
            WHERE travel_date >= DATE_FORMAT(DATE_SUB(CURDATE(), INTERVAL 1 DAY), '%Y%m%d')  -- 只取今日数据
              AND DATE_FORMAT(finish_time, '%Y%m%d') >= DATE_FORMAT(DATE_SUB(NOW(), INTERVAL 10 MINUTE), '%Y%m%d')
              AND refund_detail_status = 'SUCCESS'
    ) r
    JOIN (                                            -- 关联「」按键聚合
        SELECT refund_no,
        ticket_no,                                    -- 票号
        MAX(refund_amt) AS refund_amt FROM hive_catalog.dwd.dwd_ord_refund_ticket_di
            WHERE travel_date >= DATE_FORMAT(DATE_SUB(CURDATE(), INTERVAL 400 DAY), '%Y%m%d')  -- 只取今日数据
              AND refund_type = 'ORDER_REFUND' GROUP BY refund_no,
        ticket_no                                     -- 票号
    ) rt
      ON rt.refund_no = r.refund_no                   -- 按 refund_no 关联
    JOIN pay p ON p.payment_no = r.payment_no AND p.ticket_no = rt.ticket_no
),
ev AS (                                               -- 当日资金动作（本方视角）：side IN = 收侧，OUT = 付侧
    SELECT 'PAYMENT' AS source_type,                  -- 来源
           payment_no AS source_no,                   -- 业务流水号
           payee_tenant_id AS merchant_tenant_id,     -- 本方商户租户ID（报表归属方）
           ticket_no,                                 -- 票号
           'IN' AS side,                              -- 收付方向：IN-收 / OUT-付
           amt,
           pay_time AS event_time                     -- 交易时间（明细「交易时间」列）
    FROM pay WHERE DATE_FORMAT(pay_time, '%Y%m%d') >= DATE_FORMAT(DATE_SUB(NOW(), INTERVAL 10 MINUTE), '%Y%m%d')
    UNION ALL
    SELECT 'PAYMENT', payment_no, payer_tenant_id, ticket_no, 'OUT', amt, pay_time
    FROM pay WHERE pay_direction_type = 'OUTBOUND' AND DATE_FORMAT(pay_time, '%Y%m%d') >= DATE_FORMAT(DATE_SUB(NOW(), INTERVAL 10 MINUTE), '%Y%m%d')
    UNION ALL                                         -- 退款上下游成对冲减（5.2 退款联动）
    SELECT 'REFUND', refund_detail_no, payee_tenant_id, ticket_no, 'IN', amt, finish_time FROM ref
    UNION ALL
    SELECT 'REFUND',
           refund_detail_no,
           payer_tenant_id,                           -- 付款方
           ticket_no,                                 -- 票号
           'OUT',
           amt,
           finish_time FROM ref WHERE pay_direction_type = 'OUTBOUND'
),
verify AS (                                           -- 核销：票的冻结记录当日因核销解冻（按解冻时间，不按记录所在分区；同票多账户取最早）
    SELECT ticket_no,                                 -- 票号
           MIN(release_time) AS release_time,         -- 解冻时间
           MIN(frozen_no) AS frozen_no                -- 冻结记录编号
    FROM dwd.dwd_fin_frozen_rt WHERE travel_date >= DATE_FORMAT(DATE_SUB(CURDATE(), INTERVAL 1 DAY), '%Y%m%d')
        AND DATE_FORMAT(release_time, '%Y%m%d') >= DATE_FORMAT(DATE_SUB(NOW(), INTERVAL 10 MINUTE), '%Y%m%d')
          AND frozen_status = 'RELEASED'
          AND release_event_type = 'VERIFY'
    GROUP BY ticket_no                                -- 按粒度键汇总
),
rows_ AS (
    SELECT source_type, source_no, merchant_tenant_id, ticket_no, side, amt, event_time FROM ev
    UNION ALL                                         -- 核销即结算：核销时转实收 / 转实付并确认（收侧按卖出单价、付侧按买入单价）
    SELECT 'VERIFY',
           v.frozen_no,
           d.merchant_tenant_id,                      -- 本方商户租户ID（报表归属方）
           d.ticket_no,                               -- 票号
           s.side,
           IF(s.side = 'IN', d.sale_unit_price_amt, d.buy_unit_price_amt),
           v.release_time
    FROM verify v
    JOIN dims d ON d.ticket_no = v.ticket_no AND d.settle_timing_type = 'VERIFY'
    CROSS JOIN (SELECT 'IN' AS side UNION ALL SELECT 'OUT') s
    WHERE IF(s.side = 'IN', d.in_payment_no, d.out_payment_no) IS NOT NULL
    UNION ALL                                         -- 支付即结算：收款当日同时转实收并确认（同一行收 +、转 −，5.8）
    SELECT 'PAY_SETTLE',
           p.source_no,                               -- 业务流水号
           d.merchant_tenant_id,                      -- 本方商户租户ID（报表归属方）
           d.ticket_no,                               -- 票号
           s.side,
           IF(s.side = 'IN', d.sale_unit_price_amt, d.buy_unit_price_amt),
           p.event_time                               -- 交易时间（明细「交易时间」列）
    FROM (
        SELECT source_no,                             -- 业务流水号
        merchant_tenant_id,                           -- 本方商户租户ID（报表归属方）
        ticket_no,                                    -- 票号
        event_time FROM ev WHERE source_type = 'PAYMENT' AND side = 'IN'
    ) p
    JOIN dims d
      ON d.merchant_tenant_id = p.merchant_tenant_id  -- 按 merchant_tenant_id 关联
        AND d.ticket_no = p.ticket_no
        AND d.settle_timing_type = 'PAY'
    CROSS JOIN (SELECT 'IN' AS side UNION ALL SELECT 'OUT') s
    WHERE IF(s.side = 'IN', d.in_payment_no, d.out_payment_no) IS NOT NULL
),
res AS (                                              -- 结果列与离线 dwd_fin_merchant_order_fund_di 同名同义
    SELECT
        CONCAT_WS(                                    -- 资金动作ID = 来源单号
            ':',
            r.source_no,                              -- 业务流水号
            r.ticket_no,                              -- 票号
            CAST(r.merchant_tenant_id AS STRING),
            rl.report_code,                           -- 报表
            rl.measure_code                           -- 报表列
        ) AS fund_event_id,                           -- 资金动作ID = 来源单号
        r.event_time,                                 -- 交易时间（明细「交易时间」列）
        r.merchant_tenant_id,                         -- 本方商户租户ID（报表归属方）
        rl.report_code,                               -- 报表
        rl.measure_code,                              -- 报表列
        rl.fee_type_name,                             -- 费用类型
        r.amt                                                            AS event_amt,  -- 金额
        r.amt * rl.sign_qty                                              AS balance_effect_amt,  -- 对本报表余额的影响
        IF(rl.measure_code IN ('RECEIVE', 'PAY'), 1, IF(  -- 票数（预收 / 预付口径）
            rl.measure_code IN ('REFUND', 'RETURN'),
            -1,
            0
        )) AS ticket_net_qty,                         -- 票数（预收 / 预付口径）
        IF(rl.measure_code = 'CONFIRM', 1, 0)                            AS confirm_ticket_qty,  -- 票数（确认收入 / 确认成本口径）
        r.source_type,                                -- 来源
        r.source_no,                                  -- 业务流水号
        IF(r.side = 'IN', d.in_payment_no, d.out_payment_no)             AS payment_no,  -- 本方这一侧的支付记录号
        d.order_group_no,                             -- 业务订单号
        d.order_no,                                   -- 关联订单号
        r.ticket_no,                                  -- 票号
        d.spu_id, d.sku_id, d.channel_type, d.seller_staff_id, d.sale_point_code,
        d.payer_tenant_id                                                AS payer_tenant_id,  -- 付款方｜散客已置 0；没有收侧支付（如只买未卖）保持空，界面「—」
        d.payer_type,                                 -- 付款方类型
        COALESCE(d.payee_tenant_id, 0)                                   AS payee_tenant_id,  -- 收款方
        d.payee_type,                                 -- 收款方类型
        d.sale_unit_price_amt,                        -- 卖出单价
        d.buy_unit_price_amt,                         -- 买入单价
        d.receive_pay_method_type,                    -- 收款支付方式
        d.pay_pay_method_type,                        -- 付款支付方式
        d.settle_timing_type,                         -- 结算时点
        DATE_FORMAT(r.event_time, '%Y%m%d') AS travel_date,  -- 数据日期｜按资金动作发生日（今日）
        DATE_FORMAT(NOW(), '%Y-%m-%d %H:%i:%s') AS etl_time  -- ETL 加载时间
    FROM rows_ r
    JOIN dims d ON d.merchant_tenant_id = r.merchant_tenant_id AND d.ticket_no = r.ticket_no
    JOIN (SELECT * FROM hive_catalog.dim.dim_fin_report_rule_f WHERE source_type IN (  -- 关联「」按键聚合
        'PAYMENT',
        'REFUND',
        'VERIFY',
        'PAY_SETTLE'
    )) rl
      ON rl.source_type = r.source_type AND rl.direction_type = r.side  -- 按 source_type、side→direction_type 关联
)
SELECT fund_event_id,                                 -- 资金动作ID = 来源单号
       event_time,                                    -- 交易时间（明细「交易时间」列）
       merchant_tenant_id,                            -- 本方商户租户ID（报表归属方）
       report_code,                                   -- 报表
       measure_code,                                  -- 报表列
       fee_type_name,                                 -- 费用类型
       event_amt,                                     -- 金额
       balance_effect_amt,                            -- 对本报表余额的影响
       ticket_net_qty,                                -- 票数（预收 / 预付口径）
       confirm_ticket_qty,                            -- 票数（确认收入 / 确认成本口径）
       source_type,                                   -- 来源
       source_no,                                     -- 业务流水号
       payment_no,                                    -- 本方这一侧的支付记录号
       order_group_no,                                -- 业务订单号
       order_no,                                      -- 关联订单号
       ticket_no,                                     -- 票号
       spu_id,                                        -- 产品(SPU)ID
       sku_id,                                        -- SKU ID
       channel_type,                                  -- 下单渠道（维度）
       seller_staff_id,                               -- 售票员
       sale_point_code,                               -- 售票站点
       payer_tenant_id,                               -- 付款方
       payer_type,                                    -- 付款方类型
       payee_tenant_id,                               -- 收款方
       payee_type,                                    -- 收款方类型
       sale_unit_price_amt,                           -- 卖出单价
       buy_unit_price_amt,                            -- 买入单价
       receive_pay_method_type,                       -- 收款支付方式
       pay_pay_method_type,                           -- 付款支付方式
       settle_timing_type,                            -- 结算时点
       travel_date,                                   -- 数据日期
       etl_time                                       -- ETL 加载时间｜按离线表字段顺序输出（两表结构完全一致）
FROM res;

-- ② 离线 T+1 同步覆盖：离线 dwd.dwd_fin_merchant_order_fund_di 当日分区跑完且质检通过后执行（离线调度的下游节点）
--    覆盖前先做实时 / 离线对账（差异记日志告警，以离线为准），再整体替换该日分区；今日之后的实时重算从覆盖后的结果起算
SET dynamic_overwrite = true;
INSERT OVERWRITE dwd.dwd_fin_merchant_order_fund_rt (
       fund_event_id,                                 -- 资金动作ID = 来源单号
       event_time,                                    -- 交易时间（明细「交易时间」列）
       merchant_tenant_id,                            -- 本方商户租户ID（报表归属方）
       report_code,                                   -- 报表
       measure_code,                                  -- 报表列
       fee_type_name,                                 -- 费用类型
       event_amt,                                     -- 金额
       balance_effect_amt,                            -- 对本报表余额的影响
       ticket_net_qty,                                -- 票数（预收 / 预付口径）
       confirm_ticket_qty,                            -- 票数（确认收入 / 确认成本口径）
       source_type,                                   -- 来源
       source_no,                                     -- 业务流水号
       payment_no,                                    -- 本方这一侧的支付记录号
       order_group_no,                                -- 业务订单号
       order_no,                                      -- 关联订单号
       ticket_no,                                     -- 票号
       spu_id,                                        -- 产品(SPU)ID
       sku_id,                                        -- SKU ID
       channel_type,                                  -- 下单渠道（维度）
       seller_staff_id,                               -- 售票员
       sale_point_code,                               -- 售票站点
       payer_tenant_id,                               -- 付款方
       payer_type,                                    -- 付款方类型
       payee_tenant_id,                               -- 收款方
       payee_type,                                    -- 收款方类型
       sale_unit_price_amt,                           -- 卖出单价
       buy_unit_price_amt,                            -- 买入单价
       receive_pay_method_type,                       -- 收款支付方式
       pay_pay_method_type,                           -- 付款支付方式
       settle_timing_type,                            -- 结算时点
       travel_date,                                   -- 数据日期
       etl_time                                       -- ETL 加载时间
)
SELECT fund_event_id,                                 -- 资金动作ID = 来源单号
       event_time,                                    -- 交易时间（明细「交易时间」列）
       merchant_tenant_id,                            -- 本方商户租户ID（报表归属方）
       report_code,                                   -- 报表
       measure_code,                                  -- 报表列
       fee_type_name,                                 -- 费用类型
       event_amt,                                     -- 金额
       balance_effect_amt,                            -- 对本报表余额的影响
       ticket_net_qty,                                -- 票数（预收 / 预付口径）
       confirm_ticket_qty,                            -- 票数（确认收入 / 确认成本口径）
       source_type,                                   -- 来源
       source_no,                                     -- 业务流水号
       payment_no,                                    -- 本方这一侧的支付记录号
       order_group_no,                                -- 业务订单号
       order_no,                                      -- 关联订单号
       ticket_no,                                     -- 票号
       spu_id,                                        -- 产品(SPU)ID
       sku_id,                                        -- SKU ID
       channel_type,                                  -- 下单渠道（维度）
       seller_staff_id,                               -- 售票员
       sale_point_code,                               -- 售票站点
       payer_tenant_id,                               -- 付款方
       payer_type,                                    -- 付款方类型
       payee_tenant_id,                               -- 收款方
       payee_type,                                    -- 收款方类型
       sale_unit_price_amt,                           -- 卖出单价
       buy_unit_price_amt,                            -- 买入单价
       receive_pay_method_type,                       -- 收款支付方式
       pay_pay_method_type,                           -- 付款支付方式
       settle_timing_type,                            -- 结算时点
       travel_date,                                   -- 数据日期
       etl_time                                       -- ETL 加载时间
FROM hive_catalog.dwd.dwd_fin_merchant_order_fund_di
WHERE travel_date = '${bizdate}';                     -- 只取当日分区
