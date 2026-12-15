-- ================================================================================================
-- dwd.dwd_fin_merchant_order_fund_di  商户订单资金明细（订单报表事实）
-- 依据：《3.0 通用财务报表 · 需求说明》v1.0（2026-11-24）
-- 业务规则：
--   · 取数来源：支付记录（收 / 付）、退款明细（退 / 退回）、冻结记录核销解冻（结算）——授信订单不产生资金流水，按需求 3.1「下单即计入预收」须以支付记录为准；维度来自订单（原则 3）
--   · 一笔支付记录拆成两侧：收款方记「收」，采购付款方记「付」；只取本方商户侧（第十章 2）
--   · 金额 = 支付记录 amount（这笔记录实际转移的钱）；支付挂聚合单时按票单价占比分摊到票（第十章 3：按产品拆分须从订单侧取）
--   · 退款：只取订单退款（售后补偿本期不纳入），上下游成对冲减；核销：转实收 / 转实付 并确认收入 / 成本；支付即结算：收款当日同时结转
--   · 费用类型：付款 / 退款 / 结算（界面不出现「解冻」）；票数：售票记正、退款记负、核销不改变票数，核销票数单列
-- 性能：
--   · 票维度与两侧支付信息先按 (商户, 票) 汇成一行，各类动作只关联一次
--   · 支付 / 票只扫近 400 天分区（票有效期上限）
--   · 归属规则为小表 BROADCAST
-- ================================================================================================
-- ① 日常：资金动作落发生日（迟到的按首次出现日），写 adjust_batch_no = NONE 分区
WITH tk0 AS (                                                            -- 票：增量表同一张票每次变更都会在变更日分区再出现一次，先按票号取最新一版（否则分摊权重被摊薄、关联翻倍）
    SELECT ticket_no, order_no, order_group_no, spu_id, sku_id, unit_price_amt,   -- 票号、子单号、归属聚合单号、产品(SPU)ID、SKU ID、票分摊单价（元）
           ROW_NUMBER() OVER (PARTITION BY ticket_no ORDER BY travel_date DESC) AS rn  -- 去重序号（1 = 最新）
    FROM (   -- 读子查询结果
        SELECT ticket_no,                                                -- 票号
        order_no,                                                        -- 关联订单号
        order_group_no,                                                  -- 业务订单号
        spu_id,                                                          -- 产品(SPU)ID
        sku_id,                                                          -- SKU ID
        unit_price_amt,   -- 票分摊单价（元）
        travel_date FROM dwd.dwd_ord_ticket_di WHERE travel_date BETWEEN DATE_FORMAT(DATE_SUB(TO_DATE('${bizdate}', 'yyyyMMdd'), 400), 'yyyyMMdd')   -- 读「票明细（出票）」；过滤条件
            AND '${bizdate}'   -- 过滤条件
    ) t0
),
tk AS (                                                                  -- 聚合单内按单价占比（全 0 元时均分），用于把按聚合单的支付分摊到票
    SELECT ticket_no, order_no, order_group_no, spu_id, sku_id,   -- 票号、子单号、归属聚合单号、产品(SPU)ID、SKU ID
           COALESCE(unit_price_amt / NULLIF(SUM(unit_price_amt) OVER (PARTITION BY order_group_no), 0),
                    1.0 / COUNT(*) OVER (PARTITION BY order_group_no))  AS w  -- 分摊权重（同一订单组按票数均分）
    FROM tk0 WHERE rn = 1   -- 读上一步 tk0（票明细按票号取最新一版）；每个键只留最新一版
),
pay0 AS (                                                                -- 支付记录：同理按支付单号取最新一版（退款后状态变更会再出现一次）
    SELECT p0.*, ROW_NUMBER() OVER (PARTITION BY payment_no ORDER BY travel_date DESC) AS rn,  -- 去重序号（1 = 最新）
           MIN(IF(                                                       -- 首次以已支付出现的分区
               pay_status IN ('PAID', 'PARTIAL_REFUNDED', 'REFUNDED'),
               travel_date,                                              -- 数据日期
               NULL
           )) OVER (PARTITION BY payment_no) AS paid_dt
    FROM (   -- 读子查询结果
        SELECT payment_no,                                               -- 本方这一侧的支付记录号
        order_group_no,                                                  -- 业务订单号
        ticket_no,                                                       -- 票号
        pay_direction_type,   -- 资金方向
        pay_method_type,   -- 支付方式
        pay_amt,   -- 支付金额（GMV）
        pay_time,   -- 支付时间
        pay_status,   -- 支付状态
        payee_tenant_id,                                                 -- 收款方
        payer_tenant_id,                                                 -- 付款方
        travel_date FROM dwd.dwd_fin_payment_di WHERE travel_date BETWEEN DATE_FORMAT(DATE_SUB(TO_DATE('${bizdate}', 'yyyyMMdd'), 400), 'yyyyMMdd')   -- 读「支付明细」；过滤条件
            AND '${bizdate}'   -- 过滤条件
    ) p0
),
pay1 AS (                                                                -- 支付记录落到票（近 400 天：退款 / 核销要回找原支付）；按权重分摊并保留 6 位
    SELECT p.payment_no,                                                 -- 本方这一侧的支付记录号
           p.order_group_no,                                             -- 业务订单号
           COALESCE(NULLIF(p.ticket_no, ''), t.ticket_no) AS ticket_no,  -- 票号
           p.pay_direction_type,   -- 资金方向
           p.pay_method_type,   -- 支付方式
           p.pay_amt, CAST(p.pay_amt * IF(p.ticket_no = '', t.w, 1) AS DECIMAL(18,6)) AS a0,   -- a0
           p.pay_time, p.paid_dt, p.payee_tenant_id, p.payer_tenant_id   -- 支付时间、首次支付成功日、收款方租户ID、付款方租户ID
    FROM pay0 p   -- 读上一步 pay0（支付记录按支付单号取最新一版）
    LEFT JOIN tk t ON p.ticket_no = '' AND t.order_group_no = p.order_group_no   -- 关联上一步 tk（票 + 聚合单内分摊权重）（左关联：没匹配上也保留）
    WHERE p.rn = 1 AND p.pay_status IN ('PAID', 'PARTIAL_REFUNDED', 'REFUNDED')   -- 每个键只留最新一版；按状态过滤
),
pay AS (                                                                 -- 尾差：分摊四舍五入的差额（如 100 元分 3 张票 = 33.333333 × 3 差 0.000001）记到票号最大的一张，各票合计 = 支付金额
    SELECT payment_no, order_group_no, ticket_no, pay_direction_type, pay_method_type,   -- 支付流水号、归属聚合单号、票号、资金方向、支付方式
           a0 + IF(                                                      -- 分摊后金额（元）
               ROW_NUMBER() OVER (PARTITION BY payment_no ORDER BY ticket_no DESC) = 1,  -- 同一主键多次变更，按 binlog 时间倒序编号
               pay_amt - SUM(a0) OVER (PARTITION BY payment_no),
               0
           ) AS amt,                                                     -- 分摊后金额（元）
           pay_time, paid_dt, payee_tenant_id, payer_tenant_id   -- 支付时间、首次支付成功日、收款方租户ID、付款方租户ID
    FROM pay1   -- 读上一步 pay1
),
side AS (                                                                -- (本方商户, 票) → 收侧 / 付侧支付信息（需求 4.4：三对收付维度分开取）
    SELECT merchant_tenant_id, ticket_no,   -- 本方商户租户ID（账户主体）、票号
           MAX(IF(side = 'IN', payment_no, NULL))          AS in_payment_no,  -- 收款支付单号
           MAX(IF(side = 'IN', amt, NULL))                 AS sale_unit_price_amt,  -- 卖出单价
           MAX(IF(side = 'IN', pay_method_type, NULL))     AS receive_pay_method_type,  -- 收款支付方式
           MAX(IF(side = 'IN', pay_time, NULL))            AS in_pay_time,   -- 收侧支付时间
           MAX(IF(side = 'IN', counterparty, NULL))        AS payer_tenant_id,  -- 付款方
           MAX(IF(side = 'IN', cp_type, NULL))             AS payer_type,  -- 付款方类型
           MAX(IF(side = 'OUT', payment_no, NULL))         AS out_payment_no,  -- 付款支付单号
           MAX(IF(side = 'OUT', amt, NULL))                AS buy_unit_price_amt,  -- 买入单价
           MAX(IF(side = 'OUT', pay_method_type, NULL))    AS pay_pay_method_type,  -- 付款支付方式
           MAX(IF(side = 'OUT', counterparty, NULL))       AS payee_tenant_id,  -- 收款方
           MAX(order_group_no)                             AS order_group_no  -- 业务订单号
    FROM (   -- 读子查询结果
        SELECT payee_tenant_id AS merchant_tenant_id,                    -- 本方商户租户ID（报表归属方）
               ticket_no,                                                -- 票号
               'IN' AS side,                                             -- 收付方向：IN-收 / OUT-付
               payment_no,                                               -- 本方这一侧的支付记录号
               amt,   -- 金额（分摊到票后）
               pay_method_type,   -- 支付方式
               pay_time,   -- 支付时间
               order_group_no,                                           -- 业务订单号
               IF(pay_direction_type = 'OUTBOUND', payer_tenant_id, 0) AS counterparty,  -- 交易对手ID
               IF(pay_direction_type = 'OUTBOUND', 'DISTRIBUTOR', 'CUSTOMER') AS cp_type  -- 交易对手类型
        FROM pay   -- 读上一步 pay（支付记录落到票）
        UNION ALL   -- 上下两段按列对齐合并
        SELECT payer_tenant_id,                                          -- 付款方
               ticket_no,                                                -- 票号
               'OUT',   -- 本段固定取值
               payment_no,                                               -- 本方这一侧的支付记录号
               amt,   -- 金额（分摊到票后）
               pay_method_type,   -- 支付方式
               pay_time,   -- 支付时间
               order_group_no,                                           -- 业务订单号
               payee_tenant_id,                                          -- 收款方
               'SUPPLIER'   -- 本段固定取值
        FROM pay WHERE pay_direction_type = 'OUTBOUND'   -- 读上一步 pay（支付记录落到票）；过滤条件
    ) x                                                                  -- 汇总结果，外层再补维度名称
    GROUP BY merchant_tenant_id, ticket_no                               -- 按粒度键汇总
),
dims AS (                                                                -- 订单维度：产品 / 票种取票，下单渠道 / 售票员取聚合单
    SELECT s.*, t.order_no, t.spu_id, t.sku_id, g.channel_type,   -- 全部列、子单号、产品(SPU)ID、SKU ID、入口渠道类型
           IF(g.operator_type = 'TENANT_STAFF', g.operator_id, NULL)   AS seller_staff_id,  -- 售票员
           'UNSET'                                                      AS sale_point_code,  -- 售票站点（维度）。待确认
           /* 待确认：业务库 t_order_group / t_order 无售票站点字段；补齐前统一记 UNSET（界面显示「未区分站点」），不留空 */
           IF(s.out_payment_no IS NULL, 'SELF', 'SUPPLIER')             AS payee_type,  -- 收款方类型
           COALESCE(st.settle_timing_type, sn.settle_timing_type, 'VERIFY') AS settle_timing_type  -- 结算时点｜收款当天的配置；缺当天快照取最新；业务库补字段前缺省 VERIFY（待确认事项）
    FROM side s   -- 读上一步 side（本方 × 票 的收侧 / 付侧支付信息）
    LEFT JOIN tk t ON t.ticket_no = s.ticket_no   -- 关联上一步 tk（票 + 聚合单内分摊权重）（左关联：没匹配上也保留）
    LEFT JOIN (SELECT order_group_no, MAX(channel_type) AS channel_type, MAX(operator_type) AS operator_type, MAX(operator_id) AS operator_id   -- 关联子查询（左关联：没匹配上也保留）
               FROM dwd.dwd_ord_order_group_di WHERE travel_date BETWEEN DATE_FORMAT(DATE_SUB(TO_DATE('${bizdate}', 'yyyyMMdd'), 400), 'yyyyMMdd')   -- 读「聚合单明细」；过滤条件
                   AND '${bizdate}' GROUP BY order_group_no) g ON g.order_group_no = s.order_group_no   -- 过滤条件
    LEFT JOIN (                                                          -- 关联「结算时点配置」按键聚合｜按收款当天：配置改了只影响之后的新订单（5.8）
        SELECT travel_date,                                              -- 数据日期
        tenant_id,   -- 租户ID
        pay_method_type,   -- 支付方式
        settle_timing_type FROM dim.dim_fin_settle_timing_df   -- 读「结算时点配置」
            WHERE travel_date BETWEEN DATE_FORMAT(DATE_SUB(TO_DATE('${bizdate}', 'yyyyMMdd'), 400), 'yyyyMMdd')   -- 过滤条件
              AND '${bizdate}'   -- 过滤条件
    ) st
           ON st.tenant_id = s.merchant_tenant_id                        -- 按 merchant_tenant_id→tenant_id 关联｜按 merchant_tenant_id→tenant_id、receive_pay_method_type→pay_method_type 关联
             AND st.pay_method_type = s.receive_pay_method_type   -- 关联条件
             AND st.travel_date = DATE_FORMAT(s.in_pay_time, 'yyyyMMdd')   -- 过滤条件
    LEFT JOIN (                                                          -- 关联「结算时点配置」按键聚合
        SELECT tenant_id,   -- 租户ID
        pay_method_type,   -- 支付方式
        settle_timing_type FROM dim.dim_fin_settle_timing_df WHERE travel_date = '${bizdate}'   -- 读「结算时点配置」；只取当日分区
    ) sn
           ON sn.tenant_id = s.merchant_tenant_id AND sn.pay_method_type = s.receive_pay_method_type  -- 按 merchant_tenant_id→tenant_id、receive_pay_method_type→pay_method_type 关联
),
ref0 AS (                                                                -- 当日成功的退款明细落到被退的票（按退款完成时间，不按明细所在分区）；售后补偿不纳入（需求第十章 4）
    -- 权重与收款分摊一致（这张票当初分到的支付金额占比）：整单全退时每张票冲减额 = 当初收到的额，在途正好归零，不留 0.00000x 的残差
    SELECT r.refund_detail_no,   -- 退款明细号
           r.finish_time,   -- 退款完成时间
           r.refund_amt,   -- 退款金额
           p.ticket_no,                                                  -- 票号
           p.pay_direction_type,   -- 资金方向
           p.payee_tenant_id,                                            -- 收款方
           p.payer_tenant_id,                                            -- 付款方
           CAST(r.refund_amt * COALESCE(p.amt / NULLIF(SUM(p.amt) OVER (PARTITION BY r.refund_detail_no), 0),
                                        1.0 / COUNT(*) OVER (PARTITION BY r.refund_detail_no)) AS DECIMAL(18,
                                        6)) AS a0
    FROM (   -- 读子查询结果
        SELECT DISTINCT refund_detail_no,   -- 退款明细号
        refund_no,   -- 退款单号
        payment_no,                                                      -- 本方这一侧的支付记录号
        refund_amt,   -- 退款金额
        finish_time FROM dwd.dwd_fin_refund_payment_di   -- 读「退款资金明细」
            WHERE travel_date = '${bizdate}'                             -- 只取当日分区
              AND (DATE_FORMAT(finish_time, 'yyyyMMdd') BETWEEN DATE_FORMAT(DATE_SUB(TO_DATE('${bizdate}', 'yyyyMMdd'), 400), 'yyyyMMdd')   -- 过滤条件
                  AND '${bizdate}'   -- 过滤条件
                    AND refund_detail_no IS NOT NULL   -- 只取有值的行
                    AND refund_detail_no NOT IN (SELECT source_no   -- 排除子查询里已有的键
                        FROM dwd.dwd_fin_merchant_order_fund_di WHERE (travel_date BETWEEN DATE_FORMAT(DATE_SUB(TO_DATE('${bizdate}', 'yyyyMMdd'), 400), 'yyyyMMdd')
                            AND '${bizdate}'   -- 过滤条件
                              OR adjust_batch_no <> 'NONE') AND orig_travel_date < '${bizdate}'   -- 过滤条件
                                  AND source_type = 'REFUND'   -- 过滤条件
                                    AND source_no IS NOT NULL GROUP BY source_no HAVING SUM(adjust_row_qty) > 0))   -- 只取有值的行
              AND refund_detail_status = 'SUCCESS'   -- 按状态过滤
    ) r
    JOIN (                                                               -- 关联「退款票明细」按键聚合
        SELECT refund_no,   -- 退款单号
        ticket_no,                                                       -- 票号
        MAX(refund_amt) AS refund_amt FROM dwd.dwd_ord_refund_ticket_di   -- 读「退款票明细」
            WHERE travel_date BETWEEN DATE_FORMAT(DATE_SUB(TO_DATE('${bizdate}', 'yyyyMMdd'), 400), 'yyyyMMdd')   -- 过滤条件
              AND '${bizdate}'   -- 过滤条件
              AND refund_type = 'ORDER_REFUND' GROUP BY refund_no,   -- 过滤条件
        ticket_no                                                        -- 票号
    ) rt
      ON rt.refund_no = r.refund_no                                      -- 按 refund_no 关联
    JOIN pay p ON p.payment_no = r.payment_no AND p.ticket_no = rt.ticket_no   -- 关联上一步 pay（支付记录落到票）（内关联：只保留匹配上的）
),
ref AS (                                                                 -- 尾差记到票号最大的一张：各票冲减合计 = 退款金额
    SELECT refund_detail_no, finish_time, ticket_no, pay_direction_type, payee_tenant_id, payer_tenant_id,   -- 退款明细号、退款完成时间、票号、资金方向、收款方租户ID、付款方租户ID
           a0 + IF(                                                      -- 分摊后金额（元）
               ROW_NUMBER() OVER (PARTITION BY refund_detail_no ORDER BY ticket_no DESC) = 1,  -- 同一主键多次变更，按 binlog 时间倒序编号
               refund_amt - SUM(a0) OVER (PARTITION BY refund_detail_no),
               0
           ) AS amt                                                      -- 分摊后金额（元）
    FROM ref0   -- 读上一步 ref0
),
ev AS (                                                                  -- 当日资金动作（本方视角）：side IN = 收侧，OUT = 付侧
    SELECT 'PAYMENT' AS source_type,                                     -- 来源
           payment_no AS source_no,                                      -- 业务流水号
           payee_tenant_id AS merchant_tenant_id,                        -- 本方商户租户ID（报表归属方）
           ticket_no,                                                    -- 票号
           'IN' AS side,                                                 -- 收付方向：IN-收 / OUT-付
           amt,   -- 金额（分摊到票后）
           pay_time AS event_time                                        -- 交易时间（明细「交易时间」列）
    FROM pay WHERE ((DATE_FORMAT(pay_time, 'yyyyMMdd') = '${bizdate}'   -- 读上一步 pay（支付记录落到票）；过滤条件
        AND paid_dt <= '${bizdate}') OR (DATE_FORMAT(pay_time, 'yyyyMMdd') = DATE_FORMAT(DATE_SUB(TO_DATE('${bizdate}', 'yyyyMMdd'), 1), 'yyyyMMdd')   -- 过滤条件
          AND paid_dt = '${bizdate}'))   -- 过滤条件
    UNION ALL   -- 上下两段按列对齐合并
    SELECT 'PAYMENT', payment_no, payer_tenant_id, ticket_no, 'OUT', amt, pay_time   -- 本段来源 = PAYMENT：各列按 UNION 列顺序对齐
    FROM pay WHERE pay_direction_type = 'OUTBOUND'   -- 读上一步 pay（支付记录落到票）；过滤条件
        AND ((DATE_FORMAT(pay_time, 'yyyyMMdd') = '${bizdate}'   -- 过滤条件
            AND paid_dt <= '${bizdate}') OR (DATE_FORMAT(pay_time, 'yyyyMMdd') = DATE_FORMAT(DATE_SUB(TO_DATE('${bizdate}', 'yyyyMMdd'), 1), 'yyyyMMdd')   -- 过滤条件
              AND paid_dt = '${bizdate}'))   -- 过滤条件
    UNION ALL                                                            -- 退款上下游成对冲减（5.2 退款联动）
    SELECT 'REFUND', refund_detail_no, payee_tenant_id, ticket_no, 'IN', amt, finish_time FROM ref   -- 本段来源 = REFUND：各列按 UNION 列顺序对齐；读上一步 ref（当日成功退款落到票）
    UNION ALL   -- 上下两段按列对齐合并
    SELECT 'REFUND',   -- 本段来源 = REFUND：各列按 UNION 列顺序对齐
           refund_detail_no,   -- 退款明细号
           payer_tenant_id,                                              -- 付款方
           ticket_no,                                                    -- 票号
           'OUT',   -- 本段固定取值
           amt,   -- 金额（分摊到票后）
           finish_time FROM ref WHERE pay_direction_type = 'OUTBOUND'   -- 读上一步 ref（当日成功退款落到票）；过滤条件
),
verify AS (                                                              -- 核销：票的冻结记录当日因核销解冻（按解冻时间，不按记录所在分区；同票多账户取最早）
    SELECT ticket_no,                                                    -- 票号
           MIN(release_time) AS release_time,                            -- 解冻时间
           MIN(frozen_no) AS frozen_no                                   -- 冻结记录编号
    FROM dwd.dwd_fin_frozen_di WHERE travel_date = '${bizdate}'   -- 读「冻结/解冻明细」；只取当日分区
        AND (DATE_FORMAT(release_time, 'yyyyMMdd') BETWEEN DATE_FORMAT(DATE_SUB(TO_DATE('${bizdate}', 'yyyyMMdd'), 400), 'yyyyMMdd')   -- 过滤条件
            AND '${bizdate}'   -- 过滤条件
              AND ticket_no IS NOT NULL   -- 只取有值的行
              AND ticket_no NOT IN (SELECT ticket_no FROM dwd.dwd_fin_merchant_order_fund_di   -- 排除子查询里已有的键
                  WHERE (travel_date BETWEEN DATE_FORMAT(DATE_SUB(TO_DATE('${bizdate}', 'yyyyMMdd'), 400), 'yyyyMMdd')   -- 过滤条件
                      AND '${bizdate}' OR adjust_batch_no <> 'NONE')   -- 过滤条件
                    AND orig_travel_date < '${bizdate}'   -- 过滤条件
                    AND source_type = 'VERIFY'   -- 过滤条件
                    AND ticket_no IS NOT NULL GROUP BY ticket_no HAVING SUM(adjust_row_qty) > 0))   -- 只取有值的行
          AND frozen_status = 'RELEASED'   -- 按状态过滤
          AND release_event_type = 'VERIFY'   -- 过滤条件
    GROUP BY ticket_no                                                   -- 按粒度键汇总
),
rows_ AS (   -- 资金动作汇总（含核销 / 支付即结算）
    SELECT source_type, source_no, merchant_tenant_id, ticket_no, side, amt, event_time FROM ev   -- 读上一步 ev（当日资金动作）
    UNION ALL                                                            -- 核销即结算：核销时转实收 / 转实付并确认（收侧按卖出单价、付侧按买入单价）
    SELECT 'VERIFY',   -- 本段来源 = VERIFY：各列按 UNION 列顺序对齐
           v.frozen_no,   -- 冻结记录编号
           d.merchant_tenant_id,                                         -- 本方商户租户ID（报表归属方）
           d.ticket_no,                                                  -- 票号
           s.side,   -- 本方这一侧：IN 收款 / OUT 付款
           IF(s.side = 'IN', d.sale_unit_price_amt, d.buy_unit_price_amt),
           v.release_time   -- 解冻时间
    FROM verify v   -- 读上一步 verify（当日核销解冻）
    JOIN dims d ON d.ticket_no = v.ticket_no AND d.settle_timing_type = 'VERIFY'   -- 关联上一步 dims（订单维度）（内关联：只保留匹配上的）
    CROSS JOIN (SELECT 'IN' AS side UNION ALL SELECT 'OUT') s   -- 关联子查询（交叉展开）
    WHERE IF(s.side = 'IN', d.in_payment_no, d.out_payment_no) IS NOT NULL   -- 只取有值的行
    UNION ALL                                                            -- 支付即结算：收款当日同时转实收并确认（同一行收 +、转 −，5.8）
    SELECT 'PAY_SETTLE',   -- 本段来源 = PAY_SETTLE：各列按 UNION 列顺序对齐
           p.source_no,                                                  -- 业务流水号
           d.merchant_tenant_id,                                         -- 本方商户租户ID（报表归属方）
           d.ticket_no,                                                  -- 票号
           s.side,   -- 本方这一侧：IN 收款 / OUT 付款
           IF(s.side = 'IN', d.sale_unit_price_amt, d.buy_unit_price_amt),
           p.event_time                                                  -- 交易时间（明细「交易时间」列）
    FROM (   -- 读子查询结果
        SELECT source_no,                                                -- 业务流水号
        merchant_tenant_id,                                              -- 本方商户租户ID（报表归属方）
        ticket_no,                                                       -- 票号
        event_time FROM ev WHERE source_type = 'PAYMENT' AND side = 'IN'   -- 读上一步 ev（当日资金动作）；过滤条件
    ) p
    JOIN dims d   -- 关联上一步 dims（订单维度）（内关联：只保留匹配上的）
      ON d.merchant_tenant_id = p.merchant_tenant_id                     -- 按 merchant_tenant_id 关联
        AND d.ticket_no = p.ticket_no   -- 关联条件
        AND d.settle_timing_type = 'PAY'   -- 过滤条件
    CROSS JOIN (SELECT 'IN' AS side UNION ALL SELECT 'OUT') s   -- 关联子查询（交叉展开）
    WHERE IF(s.side = 'IN', d.in_payment_no, d.out_payment_no) IS NOT NULL   -- 只取有值的行
)
INSERT OVERWRITE TABLE dwd.dwd_fin_merchant_order_fund_di PARTITION (travel_date = '${bizdate}', adjust_batch_no = 'NONE')  -- 写入当日分区｜只覆盖正常行分区，已过账的调整行不动
SELECT /*+ BROADCAST(rl) */   -- BROADCAST 提示：小表广播到各节点，避免大表 shuffle
    CONCAT_WS(                                                           -- 资金动作ID = 来源单号
        ':',
        r.source_no,                                                     -- 业务流水号
        r.ticket_no,                                                     -- 票号
        CAST(r.merchant_tenant_id AS STRING),
        rl.report_code,                                                  -- 报表
        rl.measure_code                                                  -- 报表列
    ) AS fund_event_id,                                                  -- 资金动作ID = 来源单号
    r.event_time,                                                        -- 交易时间（明细「交易时间」列）
    r.merchant_tenant_id,                                                -- 本方商户租户ID（报表归属方）
    rl.report_code,                                                      -- 报表
    rl.measure_code,                                                     -- 报表列
    rl.fee_type_name,                                                    -- 费用类型
    r.amt                                                            AS event_amt,  -- 金额
    r.amt * rl.sign_qty                                              AS balance_effect_amt,  -- 对本报表余额的影响
    IF(rl.measure_code IN ('RECEIVE', 'PAY'), 1, IF(                     -- 票数（预收 / 预付口径）
        rl.measure_code IN ('REFUND', 'RETURN'),
        -1,
        0
    )) AS ticket_net_qty,                                                -- 票数（预收 / 预付口径）
    IF(rl.measure_code = 'CONFIRM', 1, 0)                            AS confirm_ticket_qty,  -- 票数（确认收入 / 确认成本口径）
    r.source_type,                                                       -- 来源
    r.source_no,                                                         -- 业务流水号
    IF(r.side = 'IN', d.in_payment_no, d.out_payment_no)             AS payment_no,  -- 本方这一侧的支付记录号
    d.order_group_no,                                                    -- 业务订单号
    d.order_no,                                                          -- 关联订单号
    r.ticket_no,                                                         -- 票号
    d.spu_id, d.sku_id, d.channel_type, d.seller_staff_id, d.sale_point_code,   -- 产品(SPU)ID、SKU ID、入口渠道类型、售票员、售票站点（维度）。待确认
    d.payer_tenant_id                                                AS payer_tenant_id,  -- 付款方｜散客已置 0；没有收侧支付（如只买未卖）保持空，界面「—」
    d.payer_type,                                                        -- 付款方类型
    COALESCE(d.payee_tenant_id, 0)                                   AS payee_tenant_id,  -- 收款方
    d.payee_type,                                                        -- 收款方类型
    d.sale_unit_price_amt,                                               -- 卖出单价
    d.buy_unit_price_amt,                                                -- 买入单价
    d.receive_pay_method_type,                                           -- 收款支付方式
    d.pay_pay_method_type,                                               -- 付款支付方式
    d.settle_timing_type,                                                -- 结算时点
    '${bizdate}'                                                     AS orig_travel_date,  -- 原业务日期 YYYYMMDD
    1                                                                AS adjust_row_qty,  -- 行存在数
    DATE_FORMAT(CURRENT_TIMESTAMP(), 'yyyy-MM-dd HH:mm:ss') AS etl_time  -- ETL 加载时间
FROM rows_ r   -- 读上一步 rows_（资金动作汇总（含核销 / 支付即结算））
JOIN dims d ON d.merchant_tenant_id = r.merchant_tenant_id AND d.ticket_no = r.ticket_no   -- 关联上一步 dims（订单维度）（内关联：只保留匹配上的）
JOIN (SELECT * FROM dim.dim_fin_report_rule_f WHERE source_type IN (     -- 关联「财务报表归属规则」按键聚合
    'PAYMENT',
    'REFUND',
    'VERIFY',
    'PAY_SETTLE'
)) rl
  ON rl.source_type = r.source_type AND rl.direction_type = r.side;      -- 按 source_type、side→direction_type 关联


-- ② 重述（关账后更正，按需触发，不在日调度里）：已关账日期的分区只读，口径 / 规则修正后对它的影响以调整行过账到当前未关账日期
--    参数：${bizdate} = 被更正的已关账日期（同一重述单按日期从早到晚逐日执行）；${post_date} = 过账日（当前未关账、尚未跑日调度的日期，一般 = 今天）；${restate_no} = 重述单号
--    前置校验（调度 guard 节点）：${bizdate} 已关账、${post_date} 未关账且未登记就绪；结果在过账日的日调度后随快照 / 服务表生效（次日可见）
WITH tk0 AS (                                                            -- 票：增量表同一张票每次变更都会在变更日分区再出现一次，先按票号取最新一版（否则分摊权重被摊薄、关联翻倍）
    SELECT ticket_no, order_no, order_group_no, spu_id, sku_id, unit_price_amt,   -- 票号、子单号、归属聚合单号、产品(SPU)ID、SKU ID、票分摊单价（元）
           ROW_NUMBER() OVER (PARTITION BY ticket_no ORDER BY travel_date DESC) AS rn  -- 去重序号（1 = 最新）
    FROM (   -- 读子查询结果
        SELECT ticket_no,                                                -- 票号
        order_no,                                                        -- 关联订单号
        order_group_no,                                                  -- 业务订单号
        spu_id,                                                          -- 产品(SPU)ID
        sku_id,                                                          -- SKU ID
        unit_price_amt,   -- 票分摊单价（元）
        travel_date FROM dwd.dwd_ord_ticket_di WHERE travel_date BETWEEN DATE_FORMAT(DATE_SUB(TO_DATE('${bizdate}', 'yyyyMMdd'), 400), 'yyyyMMdd')   -- 读「票明细（出票）」；过滤条件
            AND '${bizdate}'   -- 过滤条件
    ) t0
),
tk AS (                                                                  -- 聚合单内按单价占比（全 0 元时均分），用于把按聚合单的支付分摊到票
    SELECT ticket_no, order_no, order_group_no, spu_id, sku_id,   -- 票号、子单号、归属聚合单号、产品(SPU)ID、SKU ID
           COALESCE(unit_price_amt / NULLIF(SUM(unit_price_amt) OVER (PARTITION BY order_group_no), 0),
                    1.0 / COUNT(*) OVER (PARTITION BY order_group_no))  AS w  -- 分摊权重（同一订单组按票数均分）
    FROM tk0 WHERE rn = 1   -- 读上一步 tk0（票明细按票号取最新一版）；每个键只留最新一版
),
pay0 AS (                                                                -- 支付记录：同理按支付单号取最新一版（退款后状态变更会再出现一次）
    SELECT p0.*, ROW_NUMBER() OVER (PARTITION BY payment_no ORDER BY travel_date DESC) AS rn,  -- 去重序号（1 = 最新）
           MIN(IF(                                                       -- 首次以已支付出现的分区
               pay_status IN ('PAID', 'PARTIAL_REFUNDED', 'REFUNDED'),
               travel_date,                                              -- 数据日期
               NULL
           )) OVER (PARTITION BY payment_no) AS paid_dt
    FROM (   -- 读子查询结果
        SELECT payment_no,                                               -- 本方这一侧的支付记录号
        order_group_no,                                                  -- 业务订单号
        ticket_no,                                                       -- 票号
        pay_direction_type,   -- 资金方向
        pay_method_type,   -- 支付方式
        pay_amt,   -- 支付金额（GMV）
        pay_time,   -- 支付时间
        pay_status,   -- 支付状态
        payee_tenant_id,                                                 -- 收款方
        payer_tenant_id,                                                 -- 付款方
        travel_date FROM dwd.dwd_fin_payment_di WHERE travel_date BETWEEN DATE_FORMAT(DATE_SUB(TO_DATE('${bizdate}', 'yyyyMMdd'), 400), 'yyyyMMdd')   -- 读「支付明细」；过滤条件
            AND '${bizdate}'   -- 过滤条件
    ) p0
),
pay1 AS (                                                                -- 支付记录落到票（近 400 天：退款 / 核销要回找原支付）；按权重分摊并保留 6 位
    SELECT p.payment_no,                                                 -- 本方这一侧的支付记录号
           p.order_group_no,                                             -- 业务订单号
           COALESCE(NULLIF(p.ticket_no, ''), t.ticket_no) AS ticket_no,  -- 票号
           p.pay_direction_type,   -- 资金方向
           p.pay_method_type,   -- 支付方式
           p.pay_amt, CAST(p.pay_amt * IF(p.ticket_no = '', t.w, 1) AS DECIMAL(18,6)) AS a0,   -- a0
           p.pay_time, p.paid_dt, p.payee_tenant_id, p.payer_tenant_id   -- 支付时间、首次支付成功日、收款方租户ID、付款方租户ID
    FROM pay0 p   -- 读上一步 pay0（支付记录按支付单号取最新一版）
    LEFT JOIN tk t ON p.ticket_no = '' AND t.order_group_no = p.order_group_no   -- 关联上一步 tk（票 + 聚合单内分摊权重）（左关联：没匹配上也保留）
    WHERE p.rn = 1 AND p.pay_status IN ('PAID', 'PARTIAL_REFUNDED', 'REFUNDED')   -- 每个键只留最新一版；按状态过滤
),
pay AS (                                                                 -- 尾差：分摊四舍五入的差额（如 100 元分 3 张票 = 33.333333 × 3 差 0.000001）记到票号最大的一张，各票合计 = 支付金额
    SELECT payment_no, order_group_no, ticket_no, pay_direction_type, pay_method_type,   -- 支付流水号、归属聚合单号、票号、资金方向、支付方式
           a0 + IF(                                                      -- 分摊后金额（元）
               ROW_NUMBER() OVER (PARTITION BY payment_no ORDER BY ticket_no DESC) = 1,  -- 同一主键多次变更，按 binlog 时间倒序编号
               pay_amt - SUM(a0) OVER (PARTITION BY payment_no),
               0
           ) AS amt,                                                     -- 分摊后金额（元）
           pay_time, paid_dt, payee_tenant_id, payer_tenant_id   -- 支付时间、首次支付成功日、收款方租户ID、付款方租户ID
    FROM pay1   -- 读上一步 pay1
),
side AS (                                                                -- (本方商户, 票) → 收侧 / 付侧支付信息（需求 4.4：三对收付维度分开取）
    SELECT merchant_tenant_id, ticket_no,   -- 本方商户租户ID（账户主体）、票号
           MAX(IF(side = 'IN', payment_no, NULL))          AS in_payment_no,  -- 收款支付单号
           MAX(IF(side = 'IN', amt, NULL))                 AS sale_unit_price_amt,  -- 卖出单价
           MAX(IF(side = 'IN', pay_method_type, NULL))     AS receive_pay_method_type,  -- 收款支付方式
           MAX(IF(side = 'IN', pay_time, NULL))            AS in_pay_time,   -- 收侧支付时间
           MAX(IF(side = 'IN', counterparty, NULL))        AS payer_tenant_id,  -- 付款方
           MAX(IF(side = 'IN', cp_type, NULL))             AS payer_type,  -- 付款方类型
           MAX(IF(side = 'OUT', payment_no, NULL))         AS out_payment_no,  -- 付款支付单号
           MAX(IF(side = 'OUT', amt, NULL))                AS buy_unit_price_amt,  -- 买入单价
           MAX(IF(side = 'OUT', pay_method_type, NULL))    AS pay_pay_method_type,  -- 付款支付方式
           MAX(IF(side = 'OUT', counterparty, NULL))       AS payee_tenant_id,  -- 收款方
           MAX(order_group_no)                             AS order_group_no  -- 业务订单号
    FROM (   -- 读子查询结果
        SELECT payee_tenant_id AS merchant_tenant_id,                    -- 本方商户租户ID（报表归属方）
               ticket_no,                                                -- 票号
               'IN' AS side,                                             -- 收付方向：IN-收 / OUT-付
               payment_no,                                               -- 本方这一侧的支付记录号
               amt,   -- 金额（分摊到票后）
               pay_method_type,   -- 支付方式
               pay_time,   -- 支付时间
               order_group_no,                                           -- 业务订单号
               IF(pay_direction_type = 'OUTBOUND', payer_tenant_id, 0) AS counterparty,  -- 交易对手ID
               IF(pay_direction_type = 'OUTBOUND', 'DISTRIBUTOR', 'CUSTOMER') AS cp_type  -- 交易对手类型
        FROM pay   -- 读上一步 pay（支付记录落到票）
        UNION ALL   -- 上下两段按列对齐合并
        SELECT payer_tenant_id,                                          -- 付款方
               ticket_no,                                                -- 票号
               'OUT',   -- 本段固定取值
               payment_no,                                               -- 本方这一侧的支付记录号
               amt,   -- 金额（分摊到票后）
               pay_method_type,   -- 支付方式
               pay_time,   -- 支付时间
               order_group_no,                                           -- 业务订单号
               payee_tenant_id,                                          -- 收款方
               'SUPPLIER'   -- 本段固定取值
        FROM pay WHERE pay_direction_type = 'OUTBOUND'   -- 读上一步 pay（支付记录落到票）；过滤条件
    ) x                                                                  -- 汇总结果，外层再补维度名称
    GROUP BY merchant_tenant_id, ticket_no                               -- 按粒度键汇总
),
dims AS (                                                                -- 订单维度：产品 / 票种取票，下单渠道 / 售票员取聚合单
    SELECT s.*, t.order_no, t.spu_id, t.sku_id, g.channel_type,   -- 全部列、子单号、产品(SPU)ID、SKU ID、入口渠道类型
           IF(g.operator_type = 'TENANT_STAFF', g.operator_id, NULL)   AS seller_staff_id,  -- 售票员
           'UNSET'                                                      AS sale_point_code,  -- 售票站点（维度）。待确认
           /* 待确认：业务库 t_order_group / t_order 无售票站点字段；补齐前统一记 UNSET（界面显示「未区分站点」），不留空 */
           IF(s.out_payment_no IS NULL, 'SELF', 'SUPPLIER')             AS payee_type,  -- 收款方类型
           COALESCE(st.settle_timing_type, sn.settle_timing_type, 'VERIFY') AS settle_timing_type  -- 结算时点｜收款当天的配置；缺当天快照取最新；业务库补字段前缺省 VERIFY（待确认事项）
    FROM side s   -- 读上一步 side（本方 × 票 的收侧 / 付侧支付信息）
    LEFT JOIN tk t ON t.ticket_no = s.ticket_no   -- 关联上一步 tk（票 + 聚合单内分摊权重）（左关联：没匹配上也保留）
    LEFT JOIN (SELECT order_group_no, MAX(channel_type) AS channel_type, MAX(operator_type) AS operator_type, MAX(operator_id) AS operator_id   -- 关联子查询（左关联：没匹配上也保留）
               FROM dwd.dwd_ord_order_group_di WHERE travel_date BETWEEN DATE_FORMAT(DATE_SUB(TO_DATE('${bizdate}', 'yyyyMMdd'), 400), 'yyyyMMdd')   -- 读「聚合单明细」；过滤条件
                   AND '${bizdate}' GROUP BY order_group_no) g ON g.order_group_no = s.order_group_no   -- 过滤条件
    LEFT JOIN (                                                          -- 关联「结算时点配置」按键聚合｜按收款当天：配置改了只影响之后的新订单（5.8）
        SELECT travel_date,                                              -- 数据日期
        tenant_id,   -- 租户ID
        pay_method_type,   -- 支付方式
        settle_timing_type FROM dim.dim_fin_settle_timing_df   -- 读「结算时点配置」
            WHERE travel_date BETWEEN DATE_FORMAT(DATE_SUB(TO_DATE('${bizdate}', 'yyyyMMdd'), 400), 'yyyyMMdd')   -- 过滤条件
              AND '${bizdate}'   -- 过滤条件
    ) st
           ON st.tenant_id = s.merchant_tenant_id                        -- 按 merchant_tenant_id→tenant_id 关联｜按 merchant_tenant_id→tenant_id、receive_pay_method_type→pay_method_type 关联
             AND st.pay_method_type = s.receive_pay_method_type   -- 关联条件
             AND st.travel_date = DATE_FORMAT(s.in_pay_time, 'yyyyMMdd')   -- 过滤条件
    LEFT JOIN (                                                          -- 关联「结算时点配置」按键聚合
        SELECT tenant_id,   -- 租户ID
        pay_method_type,   -- 支付方式
        settle_timing_type FROM dim.dim_fin_settle_timing_df WHERE travel_date = '${bizdate}'   -- 读「结算时点配置」；只取当日分区
    ) sn
           ON sn.tenant_id = s.merchant_tenant_id AND sn.pay_method_type = s.receive_pay_method_type  -- 按 merchant_tenant_id→tenant_id、receive_pay_method_type→pay_method_type 关联
),
ref0 AS (                                                                -- 当日成功的退款明细落到被退的票（按退款完成时间，不按明细所在分区）；售后补偿不纳入（需求第十章 4）
    -- 权重与收款分摊一致（这张票当初分到的支付金额占比）：整单全退时每张票冲减额 = 当初收到的额，在途正好归零，不留 0.00000x 的残差
    SELECT r.refund_detail_no,   -- 退款明细号
           r.finish_time,   -- 退款完成时间
           r.refund_amt,   -- 退款金额
           p.ticket_no,                                                  -- 票号
           p.pay_direction_type,   -- 资金方向
           p.payee_tenant_id,                                            -- 收款方
           p.payer_tenant_id,                                            -- 付款方
           CAST(r.refund_amt * COALESCE(p.amt / NULLIF(SUM(p.amt) OVER (PARTITION BY r.refund_detail_no), 0),
                                        1.0 / COUNT(*) OVER (PARTITION BY r.refund_detail_no)) AS DECIMAL(18,
                                        6)) AS a0
    FROM (   -- 读子查询结果
        SELECT DISTINCT refund_detail_no,   -- 退款明细号
        refund_no,   -- 退款单号
        payment_no,                                                      -- 本方这一侧的支付记录号
        refund_amt,   -- 退款金额
        finish_time FROM dwd.dwd_fin_refund_payment_di   -- 读「退款资金明细」
            WHERE travel_date = '${bizdate}'                             -- 只取当日分区
              AND (DATE_FORMAT(finish_time, 'yyyyMMdd') BETWEEN DATE_FORMAT(DATE_SUB(TO_DATE('${bizdate}', 'yyyyMMdd'), 400), 'yyyyMMdd')   -- 过滤条件
                  AND '${bizdate}'   -- 过滤条件
                    AND refund_detail_no IS NOT NULL   -- 只取有值的行
                    AND refund_detail_no NOT IN (SELECT source_no   -- 排除子查询里已有的键
                        FROM dwd.dwd_fin_merchant_order_fund_di WHERE (travel_date BETWEEN DATE_FORMAT(DATE_SUB(TO_DATE('${bizdate}', 'yyyyMMdd'), 400), 'yyyyMMdd')
                            AND '${bizdate}'   -- 过滤条件
                              OR adjust_batch_no <> 'NONE') AND orig_travel_date < '${bizdate}'   -- 过滤条件
                                  AND source_type = 'REFUND'   -- 过滤条件
                                    AND source_no IS NOT NULL GROUP BY source_no HAVING SUM(adjust_row_qty) > 0))   -- 只取有值的行
              AND refund_detail_status = 'SUCCESS'   -- 按状态过滤
    ) r
    JOIN (                                                               -- 关联「退款票明细」按键聚合
        SELECT refund_no,   -- 退款单号
        ticket_no,                                                       -- 票号
        MAX(refund_amt) AS refund_amt FROM dwd.dwd_ord_refund_ticket_di   -- 读「退款票明细」
            WHERE travel_date BETWEEN DATE_FORMAT(DATE_SUB(TO_DATE('${bizdate}', 'yyyyMMdd'), 400), 'yyyyMMdd')   -- 过滤条件
              AND '${bizdate}'   -- 过滤条件
              AND refund_type = 'ORDER_REFUND' GROUP BY refund_no,   -- 过滤条件
        ticket_no                                                        -- 票号
    ) rt
      ON rt.refund_no = r.refund_no                                      -- 按 refund_no 关联
    JOIN pay p ON p.payment_no = r.payment_no AND p.ticket_no = rt.ticket_no   -- 关联上一步 pay（支付记录落到票）（内关联：只保留匹配上的）
),
ref AS (                                                                 -- 尾差记到票号最大的一张：各票冲减合计 = 退款金额
    SELECT refund_detail_no, finish_time, ticket_no, pay_direction_type, payee_tenant_id, payer_tenant_id,   -- 退款明细号、退款完成时间、票号、资金方向、收款方租户ID、付款方租户ID
           a0 + IF(                                                      -- 分摊后金额（元）
               ROW_NUMBER() OVER (PARTITION BY refund_detail_no ORDER BY ticket_no DESC) = 1,  -- 同一主键多次变更，按 binlog 时间倒序编号
               refund_amt - SUM(a0) OVER (PARTITION BY refund_detail_no),
               0
           ) AS amt                                                      -- 分摊后金额（元）
    FROM ref0   -- 读上一步 ref0
),
ev AS (                                                                  -- 当日资金动作（本方视角）：side IN = 收侧，OUT = 付侧
    SELECT 'PAYMENT' AS source_type,                                     -- 来源
           payment_no AS source_no,                                      -- 业务流水号
           payee_tenant_id AS merchant_tenant_id,                        -- 本方商户租户ID（报表归属方）
           ticket_no,                                                    -- 票号
           'IN' AS side,                                                 -- 收付方向：IN-收 / OUT-付
           amt,   -- 金额（分摊到票后）
           pay_time AS event_time                                        -- 交易时间（明细「交易时间」列）
    FROM pay WHERE ((DATE_FORMAT(pay_time, 'yyyyMMdd') = '${bizdate}'   -- 读上一步 pay（支付记录落到票）；过滤条件
        AND paid_dt <= '${bizdate}') OR (DATE_FORMAT(pay_time, 'yyyyMMdd') = DATE_FORMAT(DATE_SUB(TO_DATE('${bizdate}', 'yyyyMMdd'), 1), 'yyyyMMdd')   -- 过滤条件
          AND paid_dt = '${bizdate}'))   -- 过滤条件
    UNION ALL   -- 上下两段按列对齐合并
    SELECT 'PAYMENT', payment_no, payer_tenant_id, ticket_no, 'OUT', amt, pay_time   -- 本段来源 = PAYMENT：各列按 UNION 列顺序对齐
    FROM pay WHERE pay_direction_type = 'OUTBOUND'   -- 读上一步 pay（支付记录落到票）；过滤条件
        AND ((DATE_FORMAT(pay_time, 'yyyyMMdd') = '${bizdate}'   -- 过滤条件
            AND paid_dt <= '${bizdate}') OR (DATE_FORMAT(pay_time, 'yyyyMMdd') = DATE_FORMAT(DATE_SUB(TO_DATE('${bizdate}', 'yyyyMMdd'), 1), 'yyyyMMdd')   -- 过滤条件
              AND paid_dt = '${bizdate}'))   -- 过滤条件
    UNION ALL                                                            -- 退款上下游成对冲减（5.2 退款联动）
    SELECT 'REFUND', refund_detail_no, payee_tenant_id, ticket_no, 'IN', amt, finish_time FROM ref   -- 本段来源 = REFUND：各列按 UNION 列顺序对齐；读上一步 ref（当日成功退款落到票）
    UNION ALL   -- 上下两段按列对齐合并
    SELECT 'REFUND',   -- 本段来源 = REFUND：各列按 UNION 列顺序对齐
           refund_detail_no,   -- 退款明细号
           payer_tenant_id,                                              -- 付款方
           ticket_no,                                                    -- 票号
           'OUT',   -- 本段固定取值
           amt,   -- 金额（分摊到票后）
           finish_time FROM ref WHERE pay_direction_type = 'OUTBOUND'   -- 读上一步 ref（当日成功退款落到票）；过滤条件
),
verify AS (                                                              -- 核销：票的冻结记录当日因核销解冻（按解冻时间，不按记录所在分区；同票多账户取最早）
    SELECT ticket_no,                                                    -- 票号
           MIN(release_time) AS release_time,                            -- 解冻时间
           MIN(frozen_no) AS frozen_no                                   -- 冻结记录编号
    FROM dwd.dwd_fin_frozen_di WHERE travel_date = '${bizdate}'   -- 读「冻结/解冻明细」；只取当日分区
        AND (DATE_FORMAT(release_time, 'yyyyMMdd') BETWEEN DATE_FORMAT(DATE_SUB(TO_DATE('${bizdate}', 'yyyyMMdd'), 400), 'yyyyMMdd')   -- 过滤条件
            AND '${bizdate}'   -- 过滤条件
              AND ticket_no IS NOT NULL   -- 只取有值的行
              AND ticket_no NOT IN (SELECT ticket_no FROM dwd.dwd_fin_merchant_order_fund_di   -- 排除子查询里已有的键
                  WHERE (travel_date BETWEEN DATE_FORMAT(DATE_SUB(TO_DATE('${bizdate}', 'yyyyMMdd'), 400), 'yyyyMMdd')   -- 过滤条件
                      AND '${bizdate}' OR adjust_batch_no <> 'NONE')   -- 过滤条件
                    AND orig_travel_date < '${bizdate}'   -- 过滤条件
                    AND source_type = 'VERIFY'   -- 过滤条件
                    AND ticket_no IS NOT NULL GROUP BY ticket_no HAVING SUM(adjust_row_qty) > 0))   -- 只取有值的行
          AND frozen_status = 'RELEASED'   -- 按状态过滤
          AND release_event_type = 'VERIFY'   -- 过滤条件
    GROUP BY ticket_no                                                   -- 按粒度键汇总
),
rows_ AS (   -- 资金动作汇总（含核销 / 支付即结算）
    SELECT source_type, source_no, merchant_tenant_id, ticket_no, side, amt, event_time FROM ev   -- 读上一步 ev（当日资金动作）
    UNION ALL                                                            -- 核销即结算：核销时转实收 / 转实付并确认（收侧按卖出单价、付侧按买入单价）
    SELECT 'VERIFY',   -- 本段来源 = VERIFY：各列按 UNION 列顺序对齐
           v.frozen_no,   -- 冻结记录编号
           d.merchant_tenant_id,                                         -- 本方商户租户ID（报表归属方）
           d.ticket_no,                                                  -- 票号
           s.side,   -- 本方这一侧：IN 收款 / OUT 付款
           IF(s.side = 'IN', d.sale_unit_price_amt, d.buy_unit_price_amt),
           v.release_time   -- 解冻时间
    FROM verify v   -- 读上一步 verify（当日核销解冻）
    JOIN dims d ON d.ticket_no = v.ticket_no AND d.settle_timing_type = 'VERIFY'   -- 关联上一步 dims（订单维度）（内关联：只保留匹配上的）
    CROSS JOIN (SELECT 'IN' AS side UNION ALL SELECT 'OUT') s   -- 关联子查询（交叉展开）
    WHERE IF(s.side = 'IN', d.in_payment_no, d.out_payment_no) IS NOT NULL   -- 只取有值的行
    UNION ALL                                                            -- 支付即结算：收款当日同时转实收并确认（同一行收 +、转 −，5.8）
    SELECT 'PAY_SETTLE',   -- 本段来源 = PAY_SETTLE：各列按 UNION 列顺序对齐
           p.source_no,                                                  -- 业务流水号
           d.merchant_tenant_id,                                         -- 本方商户租户ID（报表归属方）
           d.ticket_no,                                                  -- 票号
           s.side,   -- 本方这一侧：IN 收款 / OUT 付款
           IF(s.side = 'IN', d.sale_unit_price_amt, d.buy_unit_price_amt),
           p.event_time                                                  -- 交易时间（明细「交易时间」列）
    FROM (   -- 读子查询结果
        SELECT source_no,                                                -- 业务流水号
        merchant_tenant_id,                                              -- 本方商户租户ID（报表归属方）
        ticket_no,                                                       -- 票号
        event_time FROM ev WHERE source_type = 'PAYMENT' AND side = 'IN'   -- 读上一步 ev（当日资金动作）；过滤条件
    ) p
    JOIN dims d   -- 关联上一步 dims（订单维度）（内关联：只保留匹配上的）
      ON d.merchant_tenant_id = p.merchant_tenant_id                     -- 按 merchant_tenant_id 关联
        AND d.ticket_no = p.ticket_no   -- 关联条件
        AND d.settle_timing_type = 'PAY'   -- 过滤条件
    CROSS JOIN (SELECT 'IN' AS side UNION ALL SELECT 'OUT') s   -- 关联子查询（交叉展开）
    WHERE IF(s.side = 'IN', d.in_payment_no, d.out_payment_no) IS NOT NULL   -- 只取有值的行
),
rc AS (                                                                  -- 重算：现行口径下该日应有的资金动作
    SELECT /*+ BROADCAST(rl) */   -- BROADCAST 提示：小表广播到各节点，避免大表 shuffle
    CONCAT_WS(                                                           -- 资金动作ID = 来源单号
        ':',
        r.source_no,                                                     -- 业务流水号
        r.ticket_no,                                                     -- 票号
        CAST(r.merchant_tenant_id AS STRING),
        rl.report_code,                                                  -- 报表
        rl.measure_code                                                  -- 报表列
    ) AS fund_event_id,                                                  -- 资金动作ID = 来源单号
    r.event_time,                                                        -- 交易时间（明细「交易时间」列）
    r.merchant_tenant_id,                                                -- 本方商户租户ID（报表归属方）
    rl.report_code,                                                      -- 报表
    rl.measure_code,                                                     -- 报表列
    rl.fee_type_name,                                                    -- 费用类型
    r.amt                                                            AS event_amt,  -- 金额
    r.amt * rl.sign_qty                                              AS balance_effect_amt,  -- 对本报表余额的影响
    IF(rl.measure_code IN ('RECEIVE', 'PAY'), 1, IF(                     -- 票数（预收 / 预付口径）
        rl.measure_code IN ('REFUND', 'RETURN'),
        -1,
        0
    )) AS ticket_net_qty,                                                -- 票数（预收 / 预付口径）
    IF(rl.measure_code = 'CONFIRM', 1, 0)                            AS confirm_ticket_qty,  -- 票数（确认收入 / 确认成本口径）
    r.source_type,                                                       -- 来源
    r.source_no,                                                         -- 业务流水号
    IF(r.side = 'IN', d.in_payment_no, d.out_payment_no)             AS payment_no,  -- 本方这一侧的支付记录号
    d.order_group_no,                                                    -- 业务订单号
    d.order_no,                                                          -- 关联订单号
    r.ticket_no,                                                         -- 票号
    d.spu_id, d.sku_id, d.channel_type, d.seller_staff_id, d.sale_point_code,   -- 产品(SPU)ID、SKU ID、入口渠道类型、售票员、售票站点（维度）。待确认
    d.payer_tenant_id                                                AS payer_tenant_id,  -- 付款方｜散客已置 0；没有收侧支付（如只买未卖）保持空，界面「—」
    d.payer_type,                                                        -- 付款方类型
    COALESCE(d.payee_tenant_id, 0)                                   AS payee_tenant_id,  -- 收款方
    d.payee_type,                                                        -- 收款方类型
    d.sale_unit_price_amt,                                               -- 卖出单价
    d.buy_unit_price_amt,                                                -- 买入单价
    d.receive_pay_method_type,                                           -- 收款支付方式
    d.pay_pay_method_type,                                               -- 付款支付方式
    d.settle_timing_type,                                                -- 结算时点
    '${bizdate}'                                                     AS orig_travel_date,  -- 原业务日期 YYYYMMDD
    1                                                                AS adjust_row_qty  -- 行存在数
FROM rows_ r   -- 读上一步 rows_（资金动作汇总（含核销 / 支付即结算））
JOIN dims d ON d.merchant_tenant_id = r.merchant_tenant_id AND d.ticket_no = r.ticket_no   -- 关联上一步 dims（订单维度）（内关联：只保留匹配上的）
JOIN (SELECT * FROM dim.dim_fin_report_rule_f WHERE source_type IN (     -- 关联「财务报表归属规则」按键聚合
    'PAYMENT',
    'REFUND',
    'VERIFY',
    'PAY_SETTLE'
)) rl
  ON rl.source_type = r.source_type AND rl.direction_type = r.side       -- 按 source_type、side→direction_type 关联
),
fz AS (                                                                  -- 定版：该日原明细 + 以前批次对该日的调整（本批次本日的结果除外，可重跑）
    SELECT IF(adjust_batch_no = 'NONE', fund_event_id, REGEXP_EXTRACT(
        fund_event_id,                                                   -- 资金动作ID = 来源单号
        '^ADJ:[^:]+:(.*):[ARC]$',
        1
    )) AS fund_event_id,                                                 -- 资金动作ID = 来源单号
           event_time,                                                   -- 交易时间（明细「交易时间」列）
           merchant_tenant_id,                                           -- 本方商户租户ID（报表归属方）
           report_code,                                                  -- 报表
           measure_code,                                                 -- 报表列
           fee_type_name,                                                -- 费用类型
           event_amt,                                                    -- 金额
           balance_effect_amt,                                           -- 对本报表余额的影响
           ticket_net_qty,                                               -- 票数（预收 / 预付口径）
           confirm_ticket_qty,                                           -- 票数（确认收入 / 确认成本口径）
           source_type,                                                  -- 来源
           source_no,                                                    -- 业务流水号
           payment_no,                                                   -- 本方这一侧的支付记录号
           order_group_no,                                               -- 业务订单号
           order_no,                                                     -- 关联订单号
           ticket_no,                                                    -- 票号
           spu_id,                                                       -- 产品(SPU)ID
           sku_id,                                                       -- SKU ID
           channel_type,                                                 -- 下单渠道（维度）
           seller_staff_id,                                              -- 售票员
           sale_point_code,                                              -- 售票站点（维度）。待确认
           payer_tenant_id,                                              -- 付款方
           payer_type,                                                   -- 付款方类型
           payee_tenant_id,                                              -- 收款方
           payee_type,                                                   -- 收款方类型
           sale_unit_price_amt,                                          -- 卖出单价
           buy_unit_price_amt,                                           -- 买入单价
           receive_pay_method_type,                                      -- 收款支付方式
           pay_pay_method_type,                                          -- 付款支付方式
           settle_timing_type,                                           -- 结算时点
           adjust_row_qty AS n                                           -- 行存在数
    FROM dwd.dwd_fin_merchant_order_fund_di   -- 读「商户订单资金明细（订单报表事实）」
    WHERE orig_travel_date = '${bizdate}'                                -- 只取当日分区｜原业务日期 = 被更正日期
      AND (travel_date = '${bizdate}' OR adjust_batch_no <> 'NONE')      -- 只取当日分区｜该日分区 + 各过账日的调整分区
      AND adjust_batch_no <> '${restate_no}-${bizdate}'                  -- 本批次本日的结果除外（可重跑）
)
INSERT OVERWRITE TABLE dwd.dwd_fin_merchant_order_fund_di PARTITION (travel_date = '${post_date}', adjust_batch_no = '${restate_no}-${bizdate}')  -- 写入当日分区｜写到过账日的本批次分区
SELECT CONCAT_WS(':', 'ADJ', '${restate_no}', u.fund_event_id, IF(       -- 资金动作ID = 来源单号｜调整行主键：ADJ:重述单号:原主键:补记 A / 冲回 R / 改额 C
    SUM(u.s * u.n) > 0,
    'A',
    IF(SUM(u.s * u.n) < 0, 'R', 'C')
)) AS fund_event_id,                                                     -- 资金动作ID = 来源单号
       u.event_time,                                                     -- 交易时间（明细「交易时间」列）
       u.merchant_tenant_id,                                             -- 本方商户租户ID（报表归属方）
       u.report_code,                                                    -- 报表
       u.measure_code,                                                   -- 报表列
       u.fee_type_name,                                                  -- 费用类型
       SUM(u.s * u.event_amt) AS event_amt,                              -- 金额｜重算 − 定版（冲回为负）
       SUM(u.s * u.balance_effect_amt) AS balance_effect_amt,            -- 对本报表余额的影响｜重算 − 定版（冲回为负）
       SUM(u.s * u.ticket_net_qty) AS ticket_net_qty,                    -- 票数（预收 / 预付口径）｜重算 − 定版（冲回为负）
       SUM(u.s * u.confirm_ticket_qty) AS confirm_ticket_qty,            -- 票数（确认收入 / 确认成本口径）｜重算 − 定版（冲回为负）
       u.source_type,                                                    -- 来源
       u.source_no,                                                      -- 业务流水号
       u.payment_no,                                                     -- 本方这一侧的支付记录号
       u.order_group_no,                                                 -- 业务订单号
       u.order_no,                                                       -- 关联订单号
       u.ticket_no,                                                      -- 票号
       u.spu_id,                                                         -- 产品(SPU)ID
       u.sku_id,                                                         -- SKU ID
       u.channel_type,                                                   -- 下单渠道（维度）
       u.seller_staff_id,                                                -- 售票员
       u.sale_point_code,                                                -- 售票站点（维度）。待确认
       u.payer_tenant_id,                                                -- 付款方
       u.payer_type,                                                     -- 付款方类型
       u.payee_tenant_id,                                                -- 收款方
       u.payee_type,                                                     -- 收款方类型
       u.sale_unit_price_amt,                                            -- 卖出单价
       u.buy_unit_price_amt,                                             -- 买入单价
       u.receive_pay_method_type,                                        -- 收款支付方式
       u.pay_pay_method_type,                                            -- 付款支付方式
       u.settle_timing_type,                                             -- 结算时点
       '${bizdate}' AS orig_travel_date,                                 -- 原业务日期 YYYYMMDD｜被更正的已关账日期
       SUM(u.s * u.n) AS adjust_row_qty,                                 -- 行存在数｜+1 补记 / −1 冲回 / 0 改额
       DATE_FORMAT(CURRENT_TIMESTAMP(), 'yyyy-MM-dd HH:mm:ss') AS etl_time  -- ETL 加载时间
FROM (   -- 读子查询结果
    SELECT 1 AS s,                                                       -- 区间开始日期｜符号：重算记正
           1 AS n,                                                       -- 行存在数：重算的每行 = 1
           fund_event_id,                                                -- 资金动作ID = 来源单号
           event_time,                                                   -- 交易时间（明细「交易时间」列）
           merchant_tenant_id,                                           -- 本方商户租户ID（报表归属方）
           report_code,                                                  -- 报表
           measure_code,                                                 -- 报表列
           fee_type_name,                                                -- 费用类型
           event_amt,                                                    -- 金额
           balance_effect_amt,                                           -- 对本报表余额的影响
           ticket_net_qty,                                               -- 票数（预收 / 预付口径）
           confirm_ticket_qty,                                           -- 票数（确认收入 / 确认成本口径）
           source_type,                                                  -- 来源
           source_no,                                                    -- 业务流水号
           payment_no,                                                   -- 本方这一侧的支付记录号
           order_group_no,                                               -- 业务订单号
           order_no,                                                     -- 关联订单号
           ticket_no,                                                    -- 票号
           spu_id,                                                       -- 产品(SPU)ID
           sku_id,                                                       -- SKU ID
           channel_type,                                                 -- 下单渠道（维度）
           seller_staff_id,                                              -- 售票员
           sale_point_code,                                              -- 售票站点（维度）。待确认
           payer_tenant_id,                                              -- 付款方
           payer_type,                                                   -- 付款方类型
           payee_tenant_id,                                              -- 收款方
           payee_type,                                                   -- 收款方类型
           sale_unit_price_amt,                                          -- 卖出单价
           buy_unit_price_amt,                                           -- 买入单价
           receive_pay_method_type,                                      -- 收款支付方式
           pay_pay_method_type,                                          -- 付款支付方式
           settle_timing_type                                            -- 结算时点
    FROM rc   -- 读上一步 rc
    UNION ALL   -- 上下两段按列对齐合并
    SELECT -1 AS s,                                                      -- 区间开始日期｜符号：定版记负
           n,                                                            -- 行存在数：原明细 1、以前调整按其值
           fund_event_id,                                                -- 资金动作ID = 来源单号
           event_time,                                                   -- 交易时间（明细「交易时间」列）
           merchant_tenant_id,                                           -- 本方商户租户ID（报表归属方）
           report_code,                                                  -- 报表
           measure_code,                                                 -- 报表列
           fee_type_name,                                                -- 费用类型
           event_amt,                                                    -- 金额
           balance_effect_amt,                                           -- 对本报表余额的影响
           ticket_net_qty,                                               -- 票数（预收 / 预付口径）
           confirm_ticket_qty,                                           -- 票数（确认收入 / 确认成本口径）
           source_type,                                                  -- 来源
           source_no,                                                    -- 业务流水号
           payment_no,                                                   -- 本方这一侧的支付记录号
           order_group_no,                                               -- 业务订单号
           order_no,                                                     -- 关联订单号
           ticket_no,                                                    -- 票号
           spu_id,                                                       -- 产品(SPU)ID
           sku_id,                                                       -- SKU ID
           channel_type,                                                 -- 下单渠道（维度）
           seller_staff_id,                                              -- 售票员
           sale_point_code,                                              -- 售票站点（维度）。待确认
           payer_tenant_id,                                              -- 付款方
           payer_type,                                                   -- 付款方类型
           payee_tenant_id,                                              -- 收款方
           payee_type,                                                   -- 收款方类型
           sale_unit_price_amt,                                          -- 卖出单价
           buy_unit_price_amt,                                           -- 买入单价
           receive_pay_method_type,                                      -- 收款支付方式
           pay_pay_method_type,                                          -- 付款支付方式
           settle_timing_type                                            -- 结算时点
    FROM fz   -- 读上一步 fz
) u                                                                      -- 各来源合并后的明细
GROUP BY u.fund_event_id,                                                -- 按粒度键汇总
         u.event_time,                                                   -- 交易时间（明细「交易时间」列）
         u.merchant_tenant_id,                                           -- 本方商户租户ID（报表归属方）
         u.report_code,                                                  -- 报表
         u.measure_code,                                                 -- 报表列
         u.fee_type_name,                                                -- 费用类型
         u.source_type,                                                  -- 来源
         u.source_no,                                                    -- 业务流水号
         u.payment_no,                                                   -- 本方这一侧的支付记录号
         u.order_group_no,                                               -- 业务订单号
         u.order_no,                                                     -- 关联订单号
         u.ticket_no,                                                    -- 票号
         u.spu_id,                                                       -- 产品(SPU)ID
         u.sku_id,                                                       -- SKU ID
         u.channel_type,                                                 -- 下单渠道（维度）
         u.seller_staff_id,                                              -- 售票员
         u.sale_point_code,                                              -- 售票站点（维度）。待确认
         u.payer_tenant_id,                                              -- 付款方
         u.payer_type,                                                   -- 付款方类型
         u.payee_tenant_id,                                              -- 收款方
         u.payee_type,                                                   -- 收款方类型
         u.sale_unit_price_amt,                                          -- 卖出单价
         u.buy_unit_price_amt,                                           -- 买入单价
         u.receive_pay_method_type,                                      -- 收款支付方式
         u.pay_pay_method_type,                                          -- 付款支付方式
         u.settle_timing_type                                            -- 结算时点
HAVING SUM(u.s * u.event_amt) <> 0                                       -- 重算与定版完全相同的行相互抵消，不产生调整
   OR SUM(u.s * u.balance_effect_amt) <> 0   -- 过滤条件
   OR SUM(u.s * u.ticket_net_qty) <> 0   -- 过滤条件
   OR SUM(u.s * u.confirm_ticket_qty) <> 0   -- 过滤条件
   OR SUM(u.s * u.n) <> 0;   -- 过滤条件
