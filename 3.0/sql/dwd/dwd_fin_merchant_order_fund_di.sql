-- ================================================================================================
-- dwd.dwd_fin_merchant_order_fund_di  商户订单资金明细（订单报表事实）
-- 依据：《3.0 通用财务报表 · 需求说明》v1.0（2026-11-24）
-- 业务规则：
--   · 取数来源：支付记录（收 / 付）、退款明细（退 / 退回）、冻结记录核销解冻（结转）——授信订单不产生资金流水，按需求 3.1「下单即计入预收」须以支付记录为准；维度来自订单（原则 3）
--   · 一行 = 本方商户 × 票 × 一笔支付份额 × 一个资金动作 × 一个报表列；一笔支付记录拆两侧：收款方记「收」，采购付款方记「付」，只取本方商户侧（第十章 2）
--   · 金额 = 支付记录 amount（这笔记录实际转移的钱）；挂聚合单的支付按票单价占比分摊到票，6 位小数累计取整，各票合计 = 支付额（第十章 3）
--   · 组合支付（一张票多笔收款，如微信 + 余额 + 现金）：每笔各出一行、各自结转；卖出 / 买入单价 = 各笔合计；票数只记在首笔那一行
--   · 退款：只取订单退款（售后补偿本期不纳入），上下游成对冲减；核销：转实收 / 转实付并确认收入 / 成本；支付即结算：收款当时结转，成本随收入同时确认（配比）
--   · 同一条退款明细 / 同一张票的核销只记一次：被更新后在新分区再出现时，按本表历史「行存在数合计 > 0」认定已记
--   · 费用类型、报表、列都由归属规则表给出；票数：售票记正、退款记负、核销不改变票数，核销票数单列（确认票数）
-- 性能：
--   · 先定驱动集再回查：今天的支付 / 退款 / 核销只读 1～2 个分区，圈出涉及的聚合单；近 400 天的票 / 支付 / 聚合单只回查这些单（小表半关联裁剪），去重窗口只在小集合上做
--   · 已记账判断只查今天候选的单号（半关联 + NOT EXISTS 反关联），不再整段读 400 天事实表做 NOT IN（NOT IN 遇空值语义复杂，Spark 只能走广播嵌套循环）
--   · 分摊用累计取整：一次窗口算出每票区间，不再二次窗口补尾差；支付份额本方视角只展开一次（pv），四类动作都从它取
--   · 归属规则为小表 BROADCAST
-- ================================================================================================
-- ① 日常（每天一次，${bizdate} = 跑批日）：资金动作落发生日（迟到的按首次出现日），写 adjust_batch_no = NONE 分区
WITH
-- ============ 第 1 步 · 驱动集：今天要处理哪些单据（只读 1～2 个分区），圈出涉及的聚合单 ============
pay_new AS (   -- 今天以已支付状态出现的支付记录 → 所属聚合单
    SELECT DISTINCT order_group_no
    FROM dwd.dwd_fin_payment_di
    WHERE travel_date BETWEEN DATE_FORMAT(DATE_SUB(TO_DATE('${bizdate}', 'yyyyMMdd'), 1), 'yyyyMMdd') AND '${bizdate}'   -- 今日 + 昨日两个分区（昨日分区兜住支付时间在今天、分区落在昨天的少数情况）
      AND pay_status IN ('PAID', 'PARTIAL_REFUNDED', 'REFUNDED')
      AND order_group_no IS NOT NULL
),
ref_cand AS (   -- 今天出现的成功退款明细（完成时间在近 400 天到今天：迟到多少天都在首次出现日补记）
    SELECT DISTINCT refund_detail_no, refund_no, payment_no, order_group_no, refund_amt, finish_time
    FROM dwd.dwd_fin_refund_payment_di
    WHERE travel_date = '${bizdate}'   -- 只读今日分区
      AND refund_detail_status = 'SUCCESS'
      AND refund_detail_no IS NOT NULL
      AND DATE_FORMAT(finish_time, 'yyyyMMdd') BETWEEN DATE_FORMAT(DATE_SUB(TO_DATE('${bizdate}', 'yyyyMMdd'), 400), 'yyyyMMdd') AND '${bizdate}'
),
ref_booked AS (   -- 候选里以前已记过账的：退款明细被更新（如回填流水号）会在新分区再出现一次，不能重复冲减
    SELECT source_no
    FROM dwd.dwd_fin_merchant_order_fund_di
    WHERE (travel_date BETWEEN DATE_FORMAT(DATE_SUB(TO_DATE('${bizdate}', 'yyyyMMdd'), 400), 'yyyyMMdd') AND '${bizdate}' OR adjust_batch_no <> 'NONE')   -- 近 400 天的正常分区 + 各调整批次分区
      AND orig_travel_date < '${bizdate}'   -- 原业务日期早于本次计算日 = 以前记的
      AND source_type = 'REFUND'
      AND source_no IN (SELECT refund_detail_no FROM ref_cand)   -- 只查今天的候选（小表半关联），不把历史退款全读出来
    GROUP BY source_no
    HAVING SUM(adjust_row_qty) > 0   -- 行存在数：正常行 +1，关账后重述冲回 −1；合计 > 0 才算已记
),
ref_new AS (   -- 今天要记的退款明细 = 候选 − 已记过的
    SELECT c.*
    FROM ref_cand c
    WHERE NOT EXISTS (SELECT 1 FROM ref_booked b WHERE b.source_no = c.refund_detail_no)
),
ver_cand AS (   -- 今天出现的核销解冻（解冻时间在近 400 天到今天）：同一张票各级账户各有一条冻结，按票取最早一条
    SELECT ticket_no, MIN(release_time) AS release_time, MIN(frozen_no) AS frozen_no
    FROM dwd.dwd_fin_frozen_di
    WHERE travel_date = '${bizdate}'   -- 只读今日分区
      AND frozen_status = 'RELEASED'
      AND release_event_type = 'VERIFY'   -- 只认核销触发的解冻；退款释放不是结转
      AND ticket_no IS NOT NULL
      AND DATE_FORMAT(release_time, 'yyyyMMdd') BETWEEN DATE_FORMAT(DATE_SUB(TO_DATE('${bizdate}', 'yyyyMMdd'), 400), 'yyyyMMdd') AND '${bizdate}'
    GROUP BY ticket_no
),
ver_booked AS (   -- 候选里以前已核销记过账的票（同 ref_booked）
    SELECT ticket_no
    FROM dwd.dwd_fin_merchant_order_fund_di
    WHERE (travel_date BETWEEN DATE_FORMAT(DATE_SUB(TO_DATE('${bizdate}', 'yyyyMMdd'), 400), 'yyyyMMdd') AND '${bizdate}' OR adjust_batch_no <> 'NONE')
      AND orig_travel_date < '${bizdate}'
      AND source_type = 'VERIFY'
      AND ticket_no IN (SELECT ticket_no FROM ver_cand)
    GROUP BY ticket_no
    HAVING SUM(adjust_row_qty) > 0
),
ver_new AS (   -- 今天要记的核销票
    SELECT c.*
    FROM ver_cand c
    WHERE NOT EXISTS (SELECT 1 FROM ver_booked b WHERE b.ticket_no = c.ticket_no)
),
kg AS (   -- 今天涉及的聚合单：第 2 步的近 400 天回查都只查这些单
    SELECT order_group_no FROM pay_new
    UNION
    SELECT order_group_no FROM ref_new   -- 退款明细自带聚合单号
    UNION
    SELECT order_group_no FROM (SELECT ticket_no, order_no, order_group_no, spu_id, sku_id, unit_price_amt, travel_date FROM dwd.dwd_ord_ticket_di WHERE travel_date BETWEEN DATE_FORMAT(DATE_SUB(TO_DATE('${bizdate}', 'yyyyMMdd'), 400), 'yyyyMMdd') AND '${bizdate}') t
    WHERE ticket_no IN (SELECT ticket_no FROM ver_new)   -- 冻结记录上没有聚合单号，按票反查
),
-- ============ 第 2 步 · 回查：只查涉及聚合单的票 / 支付 / 聚合单（近 400 天 = 票有效期上限），每单取最新一版 ============
tk AS (   -- 票：增量表里一张票每变更一次就在变更日分区再出现一次，按票号取最新一版
    SELECT ticket_no, order_no, order_group_no, spu_id, sku_id, COALESCE(unit_price_amt, 0) AS price_amt
    FROM (
        SELECT t.*, ROW_NUMBER() OVER (PARTITION BY ticket_no ORDER BY travel_date DESC) AS rn
        FROM (SELECT ticket_no, order_no, order_group_no, spu_id, sku_id, unit_price_amt, travel_date FROM dwd.dwd_ord_ticket_di WHERE travel_date BETWEEN DATE_FORMAT(DATE_SUB(TO_DATE('${bizdate}', 'yyyyMMdd'), 400), 'yyyyMMdd') AND '${bizdate}') t
        WHERE order_group_no IN (SELECT order_group_no FROM kg)
    ) x
    WHERE rn = 1
),
tk_w AS (   -- 聚合单内的分摊区间：票按票号排队，本票占 (累计到上一张, 累计到本张] 这一段；按单价，整单 0 元时按张数
    SELECT ticket_no, order_group_no,
           IF(grp_price > 0, cum_price - price_amt, seq - 1) AS lo_qty,   -- 区间起点
           IF(grp_price > 0, cum_price, seq)                 AS hi_qty,   -- 区间终点
           IF(grp_price > 0, grp_price, grp_cnt)             AS den_qty   -- 分母：整单单价合计（或张数）
    FROM (
        SELECT ticket_no, order_group_no, price_amt,
               SUM(price_amt) OVER (PARTITION BY order_group_no ORDER BY ticket_no
                                    ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW) AS cum_price,
               SUM(price_amt) OVER (PARTITION BY order_group_no)                      AS grp_price,
               ROW_NUMBER()   OVER (PARTITION BY order_group_no ORDER BY ticket_no)   AS seq,
               COUNT(*)       OVER (PARTITION BY order_group_no)                      AS grp_cnt
        FROM tk
    ) x
),
pay0 AS (   -- 支付记录：每笔取最新一版，并记下首次以已支付出现的分区（判断迟到、排「首笔」用）
    SELECT payment_no, order_group_no, ticket_no, pay_direction_type, pay_method_type, pay_amt, pay_time, pay_status,
           payee_tenant_id, payer_tenant_id,
           ROW_NUMBER() OVER (PARTITION BY payment_no ORDER BY travel_date DESC)                 AS rn,
           MIN(IF(pay_status IN ('PAID', 'PARTIAL_REFUNDED', 'REFUNDED'), travel_date, NULL)) OVER (PARTITION BY payment_no)    AS paid_dt
    FROM (SELECT payment_no, order_group_no, ticket_no, pay_direction_type, pay_method_type, pay_amt, pay_time, pay_status, payee_tenant_id, payer_tenant_id, travel_date FROM dwd.dwd_fin_payment_di WHERE travel_date BETWEEN DATE_FORMAT(DATE_SUB(TO_DATE('${bizdate}', 'yyyyMMdd'), 400), 'yyyyMMdd') AND '${bizdate}') p
    WHERE order_group_no IN (SELECT order_group_no FROM kg)
),
pay AS (   -- 支付落到票：票级支付整笔落该票；聚合单级支付（票号为空）按区间累计取整到 6 位小数——
           -- 本票 = ROUND(支付额 × 区间终点 / 分母, 6) − ROUND(支付额 × 区间起点 / 分母, 6)；各票相加首尾抵消，合计正好 = 支付额，不用另补尾差
    SELECT p.payment_no, p.order_group_no,
           IF(p.ticket_no > '', p.ticket_no, w.ticket_no) AS ticket_no,   -- 票号为空串或 NULL 都按聚合单级处理
           p.pay_direction_type, p.pay_method_type, p.pay_time, p.paid_dt, p.payee_tenant_id, p.payer_tenant_id,
           CAST(IF(p.ticket_no > '', p.pay_amt,
                   ROUND(p.pay_amt * w.hi_qty / w.den_qty, 6) - ROUND(p.pay_amt * w.lo_qty / w.den_qty, 6)) AS DECIMAL(18,6)) AS amt
    FROM pay0 p
    LEFT JOIN tk_w w
           ON w.order_group_no = p.order_group_no
          AND COALESCE(p.ticket_no, '') = ''   -- 只有聚合单级支付才展开到票；找不到票的保留为空，由质检「按票分摊无损」报出
    WHERE p.rn = 1
      AND p.pay_status IN ('PAID', 'PARTIAL_REFUNDED', 'REFUNDED')
),
og AS (   -- 聚合单：下单渠道、操作人（每单取最新一版）
    SELECT order_group_no, channel_type, operator_type, operator_id
    FROM (
        SELECT g.*, ROW_NUMBER() OVER (PARTITION BY order_group_no ORDER BY travel_date DESC) AS rn
        FROM (SELECT order_group_no, channel_type, operator_type, operator_id, travel_date FROM dwd.dwd_ord_order_group_di WHERE travel_date BETWEEN DATE_FORMAT(DATE_SUB(TO_DATE('${bizdate}', 'yyyyMMdd'), 400), 'yyyyMMdd') AND '${bizdate}') g
        WHERE order_group_no IN (SELECT order_group_no FROM kg)
    ) x
    WHERE rn = 1
),
-- ============ 第 3 步 · 本方视角：一笔支付份额从两方各看一次，后面四类资金动作都从这里展开 ============
pv AS (   -- 一行 = 本方商户 × 票 × 一笔支付份额；收款方记「收」(IN)，采购付款（OUTBOUND）时付款方另记「付」(OUT)
    SELECT v.*,
           -- 首笔：本方这张票这一侧最早入账的一笔（先比首次已支付分区，迟到的排后，已记过的首笔不会被后到的改掉）。
           -- 组合支付（微信 + 余额 + 现金）一张票有多笔收款，票数只记在首笔那一行，不重复计票
           IF(ROW_NUMBER() OVER (PARTITION BY merchant_tenant_id, ticket_no, side ORDER BY paid_dt, pay_time, payment_no) = 1, 1, 0) AS main_flag
    FROM (
        SELECT IF(s.side = 'IN', p.payee_tenant_id, p.payer_tenant_id) AS merchant_tenant_id,
               s.side, p.payment_no, p.order_group_no, p.ticket_no, p.amt, p.pay_method_type, p.pay_time, p.paid_dt,
               CASE WHEN s.side = 'OUT'                    THEN p.payee_tenant_id   -- 付：对方 = 上级供应商
                    WHEN p.pay_direction_type = 'OUTBOUND' THEN p.payer_tenant_id   -- 收：下级分销商采购付款，对方 = 分销商
                    ELSE 0 END                                                  AS counterparty_id,   -- 收：游客直接付款，对方记 0（散客）
               CASE WHEN s.side = 'OUT'                    THEN 'SUPPLIER'
                    WHEN p.pay_direction_type = 'OUTBOUND' THEN 'DISTRIBUTOR'
                    ELSE 'CUSTOMER' END                                         AS counterparty_type
        FROM pay p
        JOIN (SELECT 'IN' AS side UNION ALL SELECT 'OUT' AS side) s
          ON s.side = 'IN' OR p.pay_direction_type = 'OUTBOUND'   -- 每笔都有收方；只有采购付款才有付方
    ) v
),
dims AS (   -- 本方 × 票 一行：订单维度、两侧单价（各笔合计）、首笔收 / 首笔付的属性、结算时点
    SELECT v.*,
           t.order_no, t.spu_id, t.sku_id, g.channel_type,
           IF(g.operator_type = 'TENANT_STAFF', g.operator_id, NULL)        AS seller_staff_id,   -- 员工代下单才有售票员，游客自助下单为空
           'UNSET'                                                          AS sale_point_code,   -- 待确认：业务库订单上没有售票站点，补齐前记 UNSET（界面「未区分站点」）
           IF(v.out_payment_no IS NULL, 'SELF', 'SUPPLIER')                 AS payee_type,        -- 本方对这张票有采购付款 = 从上级进货，否则自营
           -- 结算时点：本方首笔收款当天、按其支付方式的配置（之后改配置不影响这张票，5.8）；当天没有配置快照取最新；都没有按核销即结算
           COALESCE(st.settle_timing_type, sn.settle_timing_type, 'VERIFY') AS settle_timing_type
    FROM (
        SELECT merchant_tenant_id, ticket_no,
               MAX(order_group_no)                                              AS order_group_no,
               SUM(IF(side = 'IN', amt, NULL))                                  AS sale_unit_price_amt,      -- 卖出单价 = 本方这张票各笔收款合计
               SUM(IF(side = 'OUT', amt, NULL))                                 AS buy_unit_price_amt,       -- 买入单价 = 各笔采购付款合计
               MAX(IF(side = 'IN' AND main_flag = 1, payment_no, NULL))         AS in_payment_no,
               MAX(IF(side = 'IN' AND main_flag = 1, pay_method_type, NULL))    AS receive_pay_method_type,
               MAX(IF(side = 'IN' AND main_flag = 1, pay_time, NULL))           AS in_pay_time,
               MAX(IF(side = 'IN' AND main_flag = 1, counterparty_id, NULL))    AS payer_tenant_id,
               MAX(IF(side = 'IN' AND main_flag = 1, counterparty_type, NULL))  AS payer_type,
               MAX(IF(side = 'OUT' AND main_flag = 1, payment_no, NULL))        AS out_payment_no,
               MAX(IF(side = 'OUT' AND main_flag = 1, pay_method_type, NULL))   AS pay_pay_method_type,
               MAX(IF(side = 'OUT' AND main_flag = 1, counterparty_id, NULL))   AS payee_tenant_id
        FROM pv
        GROUP BY merchant_tenant_id, ticket_no
    ) v
    LEFT JOIN tk t ON t.ticket_no = v.ticket_no
    LEFT JOIN og g ON g.order_group_no = v.order_group_no
    LEFT JOIN (SELECT travel_date, tenant_id, pay_method_type, settle_timing_type FROM dim.dim_fin_settle_timing_df WHERE travel_date BETWEEN DATE_FORMAT(DATE_SUB(TO_DATE('${bizdate}', 'yyyyMMdd'), 400), 'yyyyMMdd') AND '${bizdate}') st
           ON st.tenant_id = v.merchant_tenant_id
          AND st.pay_method_type = v.receive_pay_method_type
          AND st.travel_date = DATE_FORMAT(v.in_pay_time, 'yyyyMMdd')
    LEFT JOIN (SELECT tenant_id, pay_method_type, settle_timing_type FROM dim.dim_fin_settle_timing_df WHERE travel_date = '${bizdate}') sn
           ON sn.tenant_id = v.merchant_tenant_id
          AND sn.pay_method_type = v.receive_pay_method_type
),
rtk AS (   -- 今天要记的退款单退了哪些票；只认订单退款，售后补偿本期不纳入（需求第十章 4）
    SELECT DISTINCT refund_no, ticket_no
    FROM (SELECT refund_no, ticket_no, refund_type FROM dwd.dwd_ord_refund_ticket_di WHERE travel_date BETWEEN DATE_FORMAT(DATE_SUB(TO_DATE('${bizdate}', 'yyyyMMdd'), 400), 'yyyyMMdd') AND '${bizdate}') r
    WHERE refund_type = 'ORDER_REFUND'
      AND refund_no IN (SELECT refund_no FROM ref_new)
),
ref AS (   -- 退款明细落到被退的票：按原支付当初分到这些票上的金额占比，同样累计取整（整单全退时每票冲减 = 当初收到的额，在途正好归零）
    SELECT refund_detail_no, finish_time, payment_no, ticket_no,
           CAST(IF(tot_amt > 0,
                   ROUND(refund_amt * cum_amt / tot_amt, 6) - ROUND(refund_amt * (cum_amt - pay_amt) / tot_amt, 6),
                   ROUND(refund_amt * seq / cnt, 6) - ROUND(refund_amt * (seq - 1) / cnt, 6)) AS DECIMAL(18,6)) AS amt
    FROM (
        SELECT r.refund_detail_no, r.finish_time, r.refund_amt, p.payment_no, p.ticket_no, p.amt AS pay_amt,
               SUM(p.amt)   OVER (PARTITION BY r.refund_detail_no ORDER BY p.ticket_no
                                  ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW) AS cum_amt,
               SUM(p.amt)   OVER (PARTITION BY r.refund_detail_no)                    AS tot_amt,
               ROW_NUMBER() OVER (PARTITION BY r.refund_detail_no ORDER BY p.ticket_no) AS seq,
               COUNT(*)     OVER (PARTITION BY r.refund_detail_no)                    AS cnt
        FROM ref_new r
        JOIN rtk k ON k.refund_no = r.refund_no
        JOIN pay p ON p.payment_no = r.payment_no AND p.ticket_no = k.ticket_no   -- 原支付在被退票上的份额
    ) x
),
ev AS (   -- 今天的收 / 付 / 退 / 退回（一行 = 本方 × 票 × 一笔支付份额 × 一个动作）
    -- 收 / 付：支付当天入账（跨零点迟到的按首次出现日）
    SELECT 'PAYMENT' AS source_type, payment_no AS source_no, merchant_tenant_id, ticket_no, side, amt, pay_time AS event_time,
           payment_no, pay_method_type, counterparty_id, counterparty_type, main_flag
    FROM pv
    WHERE ((DATE_FORMAT(pay_time, 'yyyyMMdd') = '${bizdate}' AND paid_dt <= '${bizdate}')
           OR (DATE_FORMAT(pay_time, 'yyyyMMdd') = DATE_FORMAT(DATE_SUB(TO_DATE('${bizdate}', 'yyyyMMdd'), 1), 'yyyyMMdd') AND paid_dt = '${bizdate}'))
    UNION ALL
    -- 退 / 退回：退款上下游成对冲减（5.2 退款联动）——本方退给下级记收侧，上级退回本方记付侧
    SELECT 'REFUND', r.refund_detail_no, v.merchant_tenant_id, v.ticket_no, v.side, r.amt, r.finish_time,
           v.payment_no, v.pay_method_type, v.counterparty_id, v.counterparty_type, v.main_flag
    FROM ref r
    JOIN pv v ON v.payment_no = r.payment_no AND v.ticket_no = r.ticket_no
),
act AS (   -- 今天的全部资金动作 = 收付退 + 结转（转实收 / 转实付，同时确认收入 / 成本）
    SELECT * FROM ev
    UNION ALL
    -- 核销即结算：票今天核销，本方这张票的每一笔收 / 付份额各自结转（组合支付按各笔合计结转，不只结最大一笔）
    SELECT 'VERIFY', c.frozen_no, v.merchant_tenant_id, v.ticket_no, v.side, v.amt, c.release_time,
           v.payment_no, v.pay_method_type, v.counterparty_id, v.counterparty_type, v.main_flag
    FROM ver_new c
    JOIN pv v ON v.ticket_no = c.ticket_no
    JOIN dims d
      ON d.merchant_tenant_id = v.merchant_tenant_id AND d.ticket_no = v.ticket_no
     AND d.settle_timing_type = 'VERIFY'
    UNION ALL
    -- 支付即结算 · 收侧：每笔收款入账当时结转它自己（组合支付每笔各结各的，不重复）
    SELECT 'PAY_SETTLE', e.source_no, e.merchant_tenant_id, e.ticket_no, 'IN', e.amt, e.event_time,
           e.payment_no, e.pay_method_type, e.counterparty_id, e.counterparty_type, e.main_flag
    FROM ev e
    JOIN dims d
      ON d.merchant_tenant_id = e.merchant_tenant_id AND d.ticket_no = e.ticket_no
     AND d.settle_timing_type = 'PAY'
    WHERE e.source_type = 'PAYMENT' AND e.side = 'IN'
    UNION ALL
    -- 支付即结算 · 付侧：成本随收入同时确认（配比，FR11 / FR12）——本方首笔收款入账时，这张票的各笔采购付款一起结转
    SELECT 'PAY_SETTLE', e.source_no, e.merchant_tenant_id, e.ticket_no, 'OUT', o.amt, e.event_time,
           o.payment_no, o.pay_method_type, o.counterparty_id, o.counterparty_type, o.main_flag
    FROM ev e
    JOIN dims d
      ON d.merchant_tenant_id = e.merchant_tenant_id AND d.ticket_no = e.ticket_no
     AND d.settle_timing_type = 'PAY'
    JOIN pv o
      ON o.merchant_tenant_id = e.merchant_tenant_id AND o.ticket_no = e.ticket_no AND o.side = 'OUT'
    WHERE e.source_type = 'PAYMENT' AND e.side = 'IN' AND e.main_flag = 1
)
INSERT OVERWRITE TABLE dwd.dwd_fin_merchant_order_fund_di PARTITION (travel_date = '${bizdate}', adjust_batch_no = 'NONE')   -- 只覆盖正常行分区，已过账的调整行分区不动
SELECT /*+ BROADCAST(rl) */
    -- 主键：来源单号 + 支付记录号 + 票 + 本方 + 报表 + 列（组合支付的核销 / 结算每笔一行，所以带支付记录号）
    CONCAT_WS(':', r.source_no, r.payment_no, r.ticket_no, CAST(r.merchant_tenant_id AS STRING), rl.report_code, rl.measure_code) AS fund_event_id,
    r.event_time,                                                     -- 交易时间：收付 = 支付时间，退 = 退款到账时间，结算 = 解冻 / 支付时间
    r.merchant_tenant_id,
    rl.report_code,                                                   -- 报表、列、费用类型都由归属规则给出，不在 SQL 里写死
    rl.measure_code,
    rl.fee_type_name,
    r.amt                                                          AS event_amt,            -- 金额（正数）
    r.amt * rl.sign_qty                                            AS balance_effect_amt,   -- 对本报表余额的影响（带符号）
    -- 票数只记在首笔那一行：收 / 付 +1，退 / 退回 −1，结转不改票数（需求 3.4）；确认票数 = 确认收入 / 成本那一行 +1
    IF(r.main_flag = 1, CASE WHEN rl.measure_code IN ('RECEIVE', 'PAY') THEN 1
                             WHEN rl.measure_code IN ('REFUND', 'RETURN') THEN -1 ELSE 0 END, 0) AS ticket_net_qty,
    IF(r.main_flag = 1 AND rl.measure_code = 'CONFIRM', 1, 0)      AS confirm_ticket_qty,
    r.source_type,
    r.source_no,
    r.payment_no,                                                     -- 本行这一笔支付记录号（组合支付各笔不同）
    d.order_group_no,
    d.order_no,
    r.ticket_no,
    d.spu_id,
    d.sku_id,
    d.channel_type,
    d.seller_staff_id,
    d.sale_point_code,
    -- 收侧维度：收侧行取本行那一笔；付侧行取本方首笔收款（没有收款时为空，界面「—」）
    IF(r.side = 'IN', r.counterparty_id, d.payer_tenant_id)        AS payer_tenant_id,
    IF(r.side = 'IN', r.counterparty_type, d.payer_type)           AS payer_type,
    -- 付侧维度：付侧行取本行那一笔；收侧行取本方首笔采购付款（自营票没有，记 0）
    COALESCE(IF(r.side = 'OUT', r.counterparty_id, d.payee_tenant_id), 0) AS payee_tenant_id,
    d.payee_type,
    d.sale_unit_price_amt,
    d.buy_unit_price_amt,
    IF(r.side = 'IN', r.pay_method_type, d.receive_pay_method_type) AS receive_pay_method_type,
    IF(r.side = 'OUT', r.pay_method_type, d.pay_pay_method_type)   AS pay_pay_method_type,
    d.settle_timing_type,
    '${bizdate}'                                                   AS orig_travel_date,   -- 原业务日期 = 本次计算日
    1                                                              AS adjust_row_qty,     -- 正常行行存在数 = 1（关账后重述的调整行另算）
    DATE_FORMAT(CURRENT_TIMESTAMP(), 'yyyy-MM-dd HH:mm:ss') AS etl_time
FROM act r
JOIN dims d ON d.merchant_tenant_id = r.merchant_tenant_id AND d.ticket_no = r.ticket_no
JOIN (SELECT source_type, direction_type, report_code, measure_code, fee_type_name, sign_qty
      FROM dim.dim_fin_report_rule_f
      WHERE source_type IN ('PAYMENT', 'REFUND', 'VERIFY', 'PAY_SETTLE')) rl   -- 归属规则（小表，广播）：一个动作可落多张报表（如核销 = 预收转实收 + 确认收入）
  ON rl.source_type = r.source_type AND rl.direction_type = r.side;


-- ② 重述（关账后更正，按需触发，不在日调度里）：已关账日期的分区只读，口径 / 规则修正后对它的影响以调整行过账到当前未关账日期
--    参数：${bizdate} = 被更正的已关账日期（同一重述单按日期从早到晚逐日执行）；${post_date} = 过账日（当前未关账、尚未跑日调度的日期，一般 = 今天）；${restate_no} = 重述单号
--    前置校验（调度 guard 节点）：${bizdate} 已关账、${post_date} 未关账且未登记就绪；结果在过账日的日调度后随快照 / 服务表生效（次日可见）
WITH
-- ============ 第 1 步 · 驱动集：今天要处理哪些单据（只读 1～2 个分区），圈出涉及的聚合单 ============
pay_new AS (   -- 今天以已支付状态出现的支付记录 → 所属聚合单
    SELECT DISTINCT order_group_no
    FROM dwd.dwd_fin_payment_di
    WHERE travel_date BETWEEN DATE_FORMAT(DATE_SUB(TO_DATE('${bizdate}', 'yyyyMMdd'), 1), 'yyyyMMdd') AND '${bizdate}'   -- 今日 + 昨日两个分区（昨日分区兜住支付时间在今天、分区落在昨天的少数情况）
      AND pay_status IN ('PAID', 'PARTIAL_REFUNDED', 'REFUNDED')
      AND order_group_no IS NOT NULL
),
ref_cand AS (   -- 今天出现的成功退款明细（完成时间在近 400 天到今天：迟到多少天都在首次出现日补记）
    SELECT DISTINCT refund_detail_no, refund_no, payment_no, order_group_no, refund_amt, finish_time
    FROM dwd.dwd_fin_refund_payment_di
    WHERE travel_date = '${bizdate}'   -- 只读今日分区
      AND refund_detail_status = 'SUCCESS'
      AND refund_detail_no IS NOT NULL
      AND DATE_FORMAT(finish_time, 'yyyyMMdd') BETWEEN DATE_FORMAT(DATE_SUB(TO_DATE('${bizdate}', 'yyyyMMdd'), 400), 'yyyyMMdd') AND '${bizdate}'
),
ref_booked AS (   -- 候选里以前已记过账的：退款明细被更新（如回填流水号）会在新分区再出现一次，不能重复冲减
    SELECT source_no
    FROM dwd.dwd_fin_merchant_order_fund_di
    WHERE (travel_date BETWEEN DATE_FORMAT(DATE_SUB(TO_DATE('${bizdate}', 'yyyyMMdd'), 400), 'yyyyMMdd') AND '${bizdate}' OR adjust_batch_no <> 'NONE')   -- 近 400 天的正常分区 + 各调整批次分区
      AND orig_travel_date < '${bizdate}'   -- 原业务日期早于本次计算日 = 以前记的
      AND source_type = 'REFUND'
      AND source_no IN (SELECT refund_detail_no FROM ref_cand)   -- 只查今天的候选（小表半关联），不把历史退款全读出来
    GROUP BY source_no
    HAVING SUM(adjust_row_qty) > 0   -- 行存在数：正常行 +1，关账后重述冲回 −1；合计 > 0 才算已记
),
ref_new AS (   -- 今天要记的退款明细 = 候选 − 已记过的
    SELECT c.*
    FROM ref_cand c
    WHERE NOT EXISTS (SELECT 1 FROM ref_booked b WHERE b.source_no = c.refund_detail_no)
),
ver_cand AS (   -- 今天出现的核销解冻（解冻时间在近 400 天到今天）：同一张票各级账户各有一条冻结，按票取最早一条
    SELECT ticket_no, MIN(release_time) AS release_time, MIN(frozen_no) AS frozen_no
    FROM dwd.dwd_fin_frozen_di
    WHERE travel_date = '${bizdate}'   -- 只读今日分区
      AND frozen_status = 'RELEASED'
      AND release_event_type = 'VERIFY'   -- 只认核销触发的解冻；退款释放不是结转
      AND ticket_no IS NOT NULL
      AND DATE_FORMAT(release_time, 'yyyyMMdd') BETWEEN DATE_FORMAT(DATE_SUB(TO_DATE('${bizdate}', 'yyyyMMdd'), 400), 'yyyyMMdd') AND '${bizdate}'
    GROUP BY ticket_no
),
ver_booked AS (   -- 候选里以前已核销记过账的票（同 ref_booked）
    SELECT ticket_no
    FROM dwd.dwd_fin_merchant_order_fund_di
    WHERE (travel_date BETWEEN DATE_FORMAT(DATE_SUB(TO_DATE('${bizdate}', 'yyyyMMdd'), 400), 'yyyyMMdd') AND '${bizdate}' OR adjust_batch_no <> 'NONE')
      AND orig_travel_date < '${bizdate}'
      AND source_type = 'VERIFY'
      AND ticket_no IN (SELECT ticket_no FROM ver_cand)
    GROUP BY ticket_no
    HAVING SUM(adjust_row_qty) > 0
),
ver_new AS (   -- 今天要记的核销票
    SELECT c.*
    FROM ver_cand c
    WHERE NOT EXISTS (SELECT 1 FROM ver_booked b WHERE b.ticket_no = c.ticket_no)
),
kg AS (   -- 今天涉及的聚合单：第 2 步的近 400 天回查都只查这些单
    SELECT order_group_no FROM pay_new
    UNION
    SELECT order_group_no FROM ref_new   -- 退款明细自带聚合单号
    UNION
    SELECT order_group_no FROM (SELECT ticket_no, order_no, order_group_no, spu_id, sku_id, unit_price_amt, travel_date FROM dwd.dwd_ord_ticket_di WHERE travel_date BETWEEN DATE_FORMAT(DATE_SUB(TO_DATE('${bizdate}', 'yyyyMMdd'), 400), 'yyyyMMdd') AND '${bizdate}') t
    WHERE ticket_no IN (SELECT ticket_no FROM ver_new)   -- 冻结记录上没有聚合单号，按票反查
),
-- ============ 第 2 步 · 回查：只查涉及聚合单的票 / 支付 / 聚合单（近 400 天 = 票有效期上限），每单取最新一版 ============
tk AS (   -- 票：增量表里一张票每变更一次就在变更日分区再出现一次，按票号取最新一版
    SELECT ticket_no, order_no, order_group_no, spu_id, sku_id, COALESCE(unit_price_amt, 0) AS price_amt
    FROM (
        SELECT t.*, ROW_NUMBER() OVER (PARTITION BY ticket_no ORDER BY travel_date DESC) AS rn
        FROM (SELECT ticket_no, order_no, order_group_no, spu_id, sku_id, unit_price_amt, travel_date FROM dwd.dwd_ord_ticket_di WHERE travel_date BETWEEN DATE_FORMAT(DATE_SUB(TO_DATE('${bizdate}', 'yyyyMMdd'), 400), 'yyyyMMdd') AND '${bizdate}') t
        WHERE order_group_no IN (SELECT order_group_no FROM kg)
    ) x
    WHERE rn = 1
),
tk_w AS (   -- 聚合单内的分摊区间：票按票号排队，本票占 (累计到上一张, 累计到本张] 这一段；按单价，整单 0 元时按张数
    SELECT ticket_no, order_group_no,
           IF(grp_price > 0, cum_price - price_amt, seq - 1) AS lo_qty,   -- 区间起点
           IF(grp_price > 0, cum_price, seq)                 AS hi_qty,   -- 区间终点
           IF(grp_price > 0, grp_price, grp_cnt)             AS den_qty   -- 分母：整单单价合计（或张数）
    FROM (
        SELECT ticket_no, order_group_no, price_amt,
               SUM(price_amt) OVER (PARTITION BY order_group_no ORDER BY ticket_no
                                    ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW) AS cum_price,
               SUM(price_amt) OVER (PARTITION BY order_group_no)                      AS grp_price,
               ROW_NUMBER()   OVER (PARTITION BY order_group_no ORDER BY ticket_no)   AS seq,
               COUNT(*)       OVER (PARTITION BY order_group_no)                      AS grp_cnt
        FROM tk
    ) x
),
pay0 AS (   -- 支付记录：每笔取最新一版，并记下首次以已支付出现的分区（判断迟到、排「首笔」用）
    SELECT payment_no, order_group_no, ticket_no, pay_direction_type, pay_method_type, pay_amt, pay_time, pay_status,
           payee_tenant_id, payer_tenant_id,
           ROW_NUMBER() OVER (PARTITION BY payment_no ORDER BY travel_date DESC)                 AS rn,
           MIN(IF(pay_status IN ('PAID', 'PARTIAL_REFUNDED', 'REFUNDED'), travel_date, NULL)) OVER (PARTITION BY payment_no)    AS paid_dt
    FROM (SELECT payment_no, order_group_no, ticket_no, pay_direction_type, pay_method_type, pay_amt, pay_time, pay_status, payee_tenant_id, payer_tenant_id, travel_date FROM dwd.dwd_fin_payment_di WHERE travel_date BETWEEN DATE_FORMAT(DATE_SUB(TO_DATE('${bizdate}', 'yyyyMMdd'), 400), 'yyyyMMdd') AND '${bizdate}') p
    WHERE order_group_no IN (SELECT order_group_no FROM kg)
),
pay AS (   -- 支付落到票：票级支付整笔落该票；聚合单级支付（票号为空）按区间累计取整到 6 位小数——
           -- 本票 = ROUND(支付额 × 区间终点 / 分母, 6) − ROUND(支付额 × 区间起点 / 分母, 6)；各票相加首尾抵消，合计正好 = 支付额，不用另补尾差
    SELECT p.payment_no, p.order_group_no,
           IF(p.ticket_no > '', p.ticket_no, w.ticket_no) AS ticket_no,   -- 票号为空串或 NULL 都按聚合单级处理
           p.pay_direction_type, p.pay_method_type, p.pay_time, p.paid_dt, p.payee_tenant_id, p.payer_tenant_id,
           CAST(IF(p.ticket_no > '', p.pay_amt,
                   ROUND(p.pay_amt * w.hi_qty / w.den_qty, 6) - ROUND(p.pay_amt * w.lo_qty / w.den_qty, 6)) AS DECIMAL(18,6)) AS amt
    FROM pay0 p
    LEFT JOIN tk_w w
           ON w.order_group_no = p.order_group_no
          AND COALESCE(p.ticket_no, '') = ''   -- 只有聚合单级支付才展开到票；找不到票的保留为空，由质检「按票分摊无损」报出
    WHERE p.rn = 1
      AND p.pay_status IN ('PAID', 'PARTIAL_REFUNDED', 'REFUNDED')
),
og AS (   -- 聚合单：下单渠道、操作人（每单取最新一版）
    SELECT order_group_no, channel_type, operator_type, operator_id
    FROM (
        SELECT g.*, ROW_NUMBER() OVER (PARTITION BY order_group_no ORDER BY travel_date DESC) AS rn
        FROM (SELECT order_group_no, channel_type, operator_type, operator_id, travel_date FROM dwd.dwd_ord_order_group_di WHERE travel_date BETWEEN DATE_FORMAT(DATE_SUB(TO_DATE('${bizdate}', 'yyyyMMdd'), 400), 'yyyyMMdd') AND '${bizdate}') g
        WHERE order_group_no IN (SELECT order_group_no FROM kg)
    ) x
    WHERE rn = 1
),
-- ============ 第 3 步 · 本方视角：一笔支付份额从两方各看一次，后面四类资金动作都从这里展开 ============
pv AS (   -- 一行 = 本方商户 × 票 × 一笔支付份额；收款方记「收」(IN)，采购付款（OUTBOUND）时付款方另记「付」(OUT)
    SELECT v.*,
           -- 首笔：本方这张票这一侧最早入账的一笔（先比首次已支付分区，迟到的排后，已记过的首笔不会被后到的改掉）。
           -- 组合支付（微信 + 余额 + 现金）一张票有多笔收款，票数只记在首笔那一行，不重复计票
           IF(ROW_NUMBER() OVER (PARTITION BY merchant_tenant_id, ticket_no, side ORDER BY paid_dt, pay_time, payment_no) = 1, 1, 0) AS main_flag
    FROM (
        SELECT IF(s.side = 'IN', p.payee_tenant_id, p.payer_tenant_id) AS merchant_tenant_id,
               s.side, p.payment_no, p.order_group_no, p.ticket_no, p.amt, p.pay_method_type, p.pay_time, p.paid_dt,
               CASE WHEN s.side = 'OUT'                    THEN p.payee_tenant_id   -- 付：对方 = 上级供应商
                    WHEN p.pay_direction_type = 'OUTBOUND' THEN p.payer_tenant_id   -- 收：下级分销商采购付款，对方 = 分销商
                    ELSE 0 END                                                  AS counterparty_id,   -- 收：游客直接付款，对方记 0（散客）
               CASE WHEN s.side = 'OUT'                    THEN 'SUPPLIER'
                    WHEN p.pay_direction_type = 'OUTBOUND' THEN 'DISTRIBUTOR'
                    ELSE 'CUSTOMER' END                                         AS counterparty_type
        FROM pay p
        JOIN (SELECT 'IN' AS side UNION ALL SELECT 'OUT' AS side) s
          ON s.side = 'IN' OR p.pay_direction_type = 'OUTBOUND'   -- 每笔都有收方；只有采购付款才有付方
    ) v
),
dims AS (   -- 本方 × 票 一行：订单维度、两侧单价（各笔合计）、首笔收 / 首笔付的属性、结算时点
    SELECT v.*,
           t.order_no, t.spu_id, t.sku_id, g.channel_type,
           IF(g.operator_type = 'TENANT_STAFF', g.operator_id, NULL)        AS seller_staff_id,   -- 员工代下单才有售票员，游客自助下单为空
           'UNSET'                                                          AS sale_point_code,   -- 待确认：业务库订单上没有售票站点，补齐前记 UNSET（界面「未区分站点」）
           IF(v.out_payment_no IS NULL, 'SELF', 'SUPPLIER')                 AS payee_type,        -- 本方对这张票有采购付款 = 从上级进货，否则自营
           -- 结算时点：本方首笔收款当天、按其支付方式的配置（之后改配置不影响这张票，5.8）；当天没有配置快照取最新；都没有按核销即结算
           COALESCE(st.settle_timing_type, sn.settle_timing_type, 'VERIFY') AS settle_timing_type
    FROM (
        SELECT merchant_tenant_id, ticket_no,
               MAX(order_group_no)                                              AS order_group_no,
               SUM(IF(side = 'IN', amt, NULL))                                  AS sale_unit_price_amt,      -- 卖出单价 = 本方这张票各笔收款合计
               SUM(IF(side = 'OUT', amt, NULL))                                 AS buy_unit_price_amt,       -- 买入单价 = 各笔采购付款合计
               MAX(IF(side = 'IN' AND main_flag = 1, payment_no, NULL))         AS in_payment_no,
               MAX(IF(side = 'IN' AND main_flag = 1, pay_method_type, NULL))    AS receive_pay_method_type,
               MAX(IF(side = 'IN' AND main_flag = 1, pay_time, NULL))           AS in_pay_time,
               MAX(IF(side = 'IN' AND main_flag = 1, counterparty_id, NULL))    AS payer_tenant_id,
               MAX(IF(side = 'IN' AND main_flag = 1, counterparty_type, NULL))  AS payer_type,
               MAX(IF(side = 'OUT' AND main_flag = 1, payment_no, NULL))        AS out_payment_no,
               MAX(IF(side = 'OUT' AND main_flag = 1, pay_method_type, NULL))   AS pay_pay_method_type,
               MAX(IF(side = 'OUT' AND main_flag = 1, counterparty_id, NULL))   AS payee_tenant_id
        FROM pv
        GROUP BY merchant_tenant_id, ticket_no
    ) v
    LEFT JOIN tk t ON t.ticket_no = v.ticket_no
    LEFT JOIN og g ON g.order_group_no = v.order_group_no
    LEFT JOIN (SELECT travel_date, tenant_id, pay_method_type, settle_timing_type FROM dim.dim_fin_settle_timing_df WHERE travel_date BETWEEN DATE_FORMAT(DATE_SUB(TO_DATE('${bizdate}', 'yyyyMMdd'), 400), 'yyyyMMdd') AND '${bizdate}') st
           ON st.tenant_id = v.merchant_tenant_id
          AND st.pay_method_type = v.receive_pay_method_type
          AND st.travel_date = DATE_FORMAT(v.in_pay_time, 'yyyyMMdd')
    LEFT JOIN (SELECT tenant_id, pay_method_type, settle_timing_type FROM dim.dim_fin_settle_timing_df WHERE travel_date = '${bizdate}') sn
           ON sn.tenant_id = v.merchant_tenant_id
          AND sn.pay_method_type = v.receive_pay_method_type
),
rtk AS (   -- 今天要记的退款单退了哪些票；只认订单退款，售后补偿本期不纳入（需求第十章 4）
    SELECT DISTINCT refund_no, ticket_no
    FROM (SELECT refund_no, ticket_no, refund_type FROM dwd.dwd_ord_refund_ticket_di WHERE travel_date BETWEEN DATE_FORMAT(DATE_SUB(TO_DATE('${bizdate}', 'yyyyMMdd'), 400), 'yyyyMMdd') AND '${bizdate}') r
    WHERE refund_type = 'ORDER_REFUND'
      AND refund_no IN (SELECT refund_no FROM ref_new)
),
ref AS (   -- 退款明细落到被退的票：按原支付当初分到这些票上的金额占比，同样累计取整（整单全退时每票冲减 = 当初收到的额，在途正好归零）
    SELECT refund_detail_no, finish_time, payment_no, ticket_no,
           CAST(IF(tot_amt > 0,
                   ROUND(refund_amt * cum_amt / tot_amt, 6) - ROUND(refund_amt * (cum_amt - pay_amt) / tot_amt, 6),
                   ROUND(refund_amt * seq / cnt, 6) - ROUND(refund_amt * (seq - 1) / cnt, 6)) AS DECIMAL(18,6)) AS amt
    FROM (
        SELECT r.refund_detail_no, r.finish_time, r.refund_amt, p.payment_no, p.ticket_no, p.amt AS pay_amt,
               SUM(p.amt)   OVER (PARTITION BY r.refund_detail_no ORDER BY p.ticket_no
                                  ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW) AS cum_amt,
               SUM(p.amt)   OVER (PARTITION BY r.refund_detail_no)                    AS tot_amt,
               ROW_NUMBER() OVER (PARTITION BY r.refund_detail_no ORDER BY p.ticket_no) AS seq,
               COUNT(*)     OVER (PARTITION BY r.refund_detail_no)                    AS cnt
        FROM ref_new r
        JOIN rtk k ON k.refund_no = r.refund_no
        JOIN pay p ON p.payment_no = r.payment_no AND p.ticket_no = k.ticket_no   -- 原支付在被退票上的份额
    ) x
),
ev AS (   -- 今天的收 / 付 / 退 / 退回（一行 = 本方 × 票 × 一笔支付份额 × 一个动作）
    -- 收 / 付：支付当天入账（跨零点迟到的按首次出现日）
    SELECT 'PAYMENT' AS source_type, payment_no AS source_no, merchant_tenant_id, ticket_no, side, amt, pay_time AS event_time,
           payment_no, pay_method_type, counterparty_id, counterparty_type, main_flag
    FROM pv
    WHERE ((DATE_FORMAT(pay_time, 'yyyyMMdd') = '${bizdate}' AND paid_dt <= '${bizdate}')
           OR (DATE_FORMAT(pay_time, 'yyyyMMdd') = DATE_FORMAT(DATE_SUB(TO_DATE('${bizdate}', 'yyyyMMdd'), 1), 'yyyyMMdd') AND paid_dt = '${bizdate}'))
    UNION ALL
    -- 退 / 退回：退款上下游成对冲减（5.2 退款联动）——本方退给下级记收侧，上级退回本方记付侧
    SELECT 'REFUND', r.refund_detail_no, v.merchant_tenant_id, v.ticket_no, v.side, r.amt, r.finish_time,
           v.payment_no, v.pay_method_type, v.counterparty_id, v.counterparty_type, v.main_flag
    FROM ref r
    JOIN pv v ON v.payment_no = r.payment_no AND v.ticket_no = r.ticket_no
),
act AS (   -- 今天的全部资金动作 = 收付退 + 结转（转实收 / 转实付，同时确认收入 / 成本）
    SELECT * FROM ev
    UNION ALL
    -- 核销即结算：票今天核销，本方这张票的每一笔收 / 付份额各自结转（组合支付按各笔合计结转，不只结最大一笔）
    SELECT 'VERIFY', c.frozen_no, v.merchant_tenant_id, v.ticket_no, v.side, v.amt, c.release_time,
           v.payment_no, v.pay_method_type, v.counterparty_id, v.counterparty_type, v.main_flag
    FROM ver_new c
    JOIN pv v ON v.ticket_no = c.ticket_no
    JOIN dims d
      ON d.merchant_tenant_id = v.merchant_tenant_id AND d.ticket_no = v.ticket_no
     AND d.settle_timing_type = 'VERIFY'
    UNION ALL
    -- 支付即结算 · 收侧：每笔收款入账当时结转它自己（组合支付每笔各结各的，不重复）
    SELECT 'PAY_SETTLE', e.source_no, e.merchant_tenant_id, e.ticket_no, 'IN', e.amt, e.event_time,
           e.payment_no, e.pay_method_type, e.counterparty_id, e.counterparty_type, e.main_flag
    FROM ev e
    JOIN dims d
      ON d.merchant_tenant_id = e.merchant_tenant_id AND d.ticket_no = e.ticket_no
     AND d.settle_timing_type = 'PAY'
    WHERE e.source_type = 'PAYMENT' AND e.side = 'IN'
    UNION ALL
    -- 支付即结算 · 付侧：成本随收入同时确认（配比，FR11 / FR12）——本方首笔收款入账时，这张票的各笔采购付款一起结转
    SELECT 'PAY_SETTLE', e.source_no, e.merchant_tenant_id, e.ticket_no, 'OUT', o.amt, e.event_time,
           o.payment_no, o.pay_method_type, o.counterparty_id, o.counterparty_type, o.main_flag
    FROM ev e
    JOIN dims d
      ON d.merchant_tenant_id = e.merchant_tenant_id AND d.ticket_no = e.ticket_no
     AND d.settle_timing_type = 'PAY'
    JOIN pv o
      ON o.merchant_tenant_id = e.merchant_tenant_id AND o.ticket_no = e.ticket_no AND o.side = 'OUT'
    WHERE e.source_type = 'PAYMENT' AND e.side = 'IN' AND e.main_flag = 1
),
rc AS (   -- 重算：现行口径下该日应有的资金动作
    SELECT /*+ BROADCAST(rl) */
    -- 主键：来源单号 + 支付记录号 + 票 + 本方 + 报表 + 列（组合支付的核销 / 结算每笔一行，所以带支付记录号）
    CONCAT_WS(':', r.source_no, r.payment_no, r.ticket_no, CAST(r.merchant_tenant_id AS STRING), rl.report_code, rl.measure_code) AS fund_event_id,
    r.event_time,                                                     -- 交易时间：收付 = 支付时间，退 = 退款到账时间，结算 = 解冻 / 支付时间
    r.merchant_tenant_id,
    rl.report_code,                                                   -- 报表、列、费用类型都由归属规则给出，不在 SQL 里写死
    rl.measure_code,
    rl.fee_type_name,
    r.amt                                                          AS event_amt,            -- 金额（正数）
    r.amt * rl.sign_qty                                            AS balance_effect_amt,   -- 对本报表余额的影响（带符号）
    -- 票数只记在首笔那一行：收 / 付 +1，退 / 退回 −1，结转不改票数（需求 3.4）；确认票数 = 确认收入 / 成本那一行 +1
    IF(r.main_flag = 1, CASE WHEN rl.measure_code IN ('RECEIVE', 'PAY') THEN 1
                             WHEN rl.measure_code IN ('REFUND', 'RETURN') THEN -1 ELSE 0 END, 0) AS ticket_net_qty,
    IF(r.main_flag = 1 AND rl.measure_code = 'CONFIRM', 1, 0)      AS confirm_ticket_qty,
    r.source_type,
    r.source_no,
    r.payment_no,                                                     -- 本行这一笔支付记录号（组合支付各笔不同）
    d.order_group_no,
    d.order_no,
    r.ticket_no,
    d.spu_id,
    d.sku_id,
    d.channel_type,
    d.seller_staff_id,
    d.sale_point_code,
    -- 收侧维度：收侧行取本行那一笔；付侧行取本方首笔收款（没有收款时为空，界面「—」）
    IF(r.side = 'IN', r.counterparty_id, d.payer_tenant_id)        AS payer_tenant_id,
    IF(r.side = 'IN', r.counterparty_type, d.payer_type)           AS payer_type,
    -- 付侧维度：付侧行取本行那一笔；收侧行取本方首笔采购付款（自营票没有，记 0）
    COALESCE(IF(r.side = 'OUT', r.counterparty_id, d.payee_tenant_id), 0) AS payee_tenant_id,
    d.payee_type,
    d.sale_unit_price_amt,
    d.buy_unit_price_amt,
    IF(r.side = 'IN', r.pay_method_type, d.receive_pay_method_type) AS receive_pay_method_type,
    IF(r.side = 'OUT', r.pay_method_type, d.pay_pay_method_type)   AS pay_pay_method_type,
    d.settle_timing_type,
    '${bizdate}'                                                   AS orig_travel_date,   -- 原业务日期 = 本次计算日
    1                                                              AS adjust_row_qty,     -- 正常行行存在数 = 1（关账后重述的调整行另算）
    DATE_FORMAT(CURRENT_TIMESTAMP(), 'yyyy-MM-dd HH:mm:ss') AS etl_time
FROM act r
JOIN dims d ON d.merchant_tenant_id = r.merchant_tenant_id AND d.ticket_no = r.ticket_no
JOIN (SELECT source_type, direction_type, report_code, measure_code, fee_type_name, sign_qty
      FROM dim.dim_fin_report_rule_f
      WHERE source_type IN ('PAYMENT', 'REFUND', 'VERIFY', 'PAY_SETTLE')) rl   -- 归属规则（小表，广播）：一个动作可落多张报表（如核销 = 预收转实收 + 确认收入）
  ON rl.source_type = r.source_type AND rl.direction_type = r.side
),
fz AS (   -- 定版：该日原明细 + 以前批次对该日的调整（本批次本日的结果除外，可重跑）
    SELECT IF(adjust_batch_no = 'NONE', fund_event_id, REGEXP_EXTRACT(fund_event_id, '^ADJ:[^:]+:(.*):[ARC]$', 1)) AS fund_event_id, event_time, merchant_tenant_id, report_code, measure_code, fee_type_name, event_amt, balance_effect_amt, ticket_net_qty, confirm_ticket_qty, source_type, source_no, payment_no, order_group_no, order_no, ticket_no, spu_id, sku_id, channel_type, seller_staff_id, sale_point_code, payer_tenant_id, payer_type, payee_tenant_id, payee_type, sale_unit_price_amt, buy_unit_price_amt, receive_pay_method_type, pay_pay_method_type, settle_timing_type,
           adjust_row_qty AS n   -- 行存在数
    FROM dwd.dwd_fin_merchant_order_fund_di
    WHERE orig_travel_date = '${bizdate}'   -- 原业务日期 = 被更正日期
      AND (travel_date = '${bizdate}' OR adjust_batch_no <> 'NONE')   -- 该日分区 + 各过账日的调整分区
      AND adjust_batch_no <> '${restate_no}-${bizdate}'   -- 本批次本日的结果除外（可重跑）
)
INSERT OVERWRITE TABLE dwd.dwd_fin_merchant_order_fund_di PARTITION (travel_date = '${post_date}', adjust_batch_no = '${restate_no}-${bizdate}')   -- 写到过账日的本批次分区
SELECT CONCAT_WS(':', 'ADJ', '${restate_no}', u.fund_event_id, IF(SUM(u.s * u.n) > 0, 'A', IF(SUM(u.s * u.n) < 0, 'R', 'C'))) AS fund_event_id,   -- 调整行主键：ADJ:重述单号:原主键:补记 A / 冲回 R / 改额 C
       u.event_time,
       u.merchant_tenant_id,
       u.report_code,
       u.measure_code,
       u.fee_type_name,
       SUM(u.s * u.event_amt) AS event_amt,   -- 重算 − 定版（冲回为负）
       SUM(u.s * u.balance_effect_amt) AS balance_effect_amt,   -- 重算 − 定版（冲回为负）
       SUM(u.s * u.ticket_net_qty) AS ticket_net_qty,   -- 重算 − 定版（冲回为负）
       SUM(u.s * u.confirm_ticket_qty) AS confirm_ticket_qty,   -- 重算 − 定版（冲回为负）
       u.source_type,
       u.source_no,
       u.payment_no,
       u.order_group_no,
       u.order_no,
       u.ticket_no,
       u.spu_id,
       u.sku_id,
       u.channel_type,
       u.seller_staff_id,
       u.sale_point_code,
       u.payer_tenant_id,
       u.payer_type,
       u.payee_tenant_id,
       u.payee_type,
       u.sale_unit_price_amt,
       u.buy_unit_price_amt,
       u.receive_pay_method_type,
       u.pay_pay_method_type,
       u.settle_timing_type,
       '${bizdate}' AS orig_travel_date,   -- 被更正的已关账日期
       SUM(u.s * u.n) AS adjust_row_qty,   -- +1 补记 / −1 冲回 / 0 改额
       DATE_FORMAT(CURRENT_TIMESTAMP(), 'yyyy-MM-dd HH:mm:ss') AS etl_time
FROM (
    SELECT 1 AS s,   -- 符号：重算记正
           1 AS n,   -- 行存在数：重算的每行 = 1
           fund_event_id, event_time, merchant_tenant_id, report_code, measure_code, fee_type_name, event_amt, balance_effect_amt, ticket_net_qty, confirm_ticket_qty, source_type, source_no, payment_no, order_group_no, order_no, ticket_no, spu_id, sku_id, channel_type, seller_staff_id, sale_point_code, payer_tenant_id, payer_type, payee_tenant_id, payee_type, sale_unit_price_amt, buy_unit_price_amt, receive_pay_method_type, pay_pay_method_type, settle_timing_type
    FROM rc
    UNION ALL
    SELECT -1 AS s,   -- 符号：定版记负
           n,   -- 行存在数：原明细 1、以前调整按其值
           fund_event_id, event_time, merchant_tenant_id, report_code, measure_code, fee_type_name, event_amt, balance_effect_amt, ticket_net_qty, confirm_ticket_qty, source_type, source_no, payment_no, order_group_no, order_no, ticket_no, spu_id, sku_id, channel_type, seller_staff_id, sale_point_code, payer_tenant_id, payer_type, payee_tenant_id, payee_type, sale_unit_price_amt, buy_unit_price_amt, receive_pay_method_type, pay_pay_method_type, settle_timing_type
    FROM fz
) u
GROUP BY u.fund_event_id, u.event_time, u.merchant_tenant_id, u.report_code, u.measure_code, u.fee_type_name, u.source_type, u.source_no, u.payment_no, u.order_group_no, u.order_no, u.ticket_no, u.spu_id, u.sku_id, u.channel_type, u.seller_staff_id, u.sale_point_code, u.payer_tenant_id, u.payer_type, u.payee_tenant_id, u.payee_type, u.sale_unit_price_amt, u.buy_unit_price_amt, u.receive_pay_method_type, u.pay_pay_method_type, u.settle_timing_type
HAVING SUM(u.s * u.event_amt) <> 0 OR SUM(u.s * u.balance_effect_amt) <> 0 OR SUM(u.s * u.ticket_net_qty) <> 0 OR SUM(u.s * u.confirm_ticket_qty) <> 0 OR SUM(u.s * u.n) <> 0;   -- 重算与定版完全相同的行相互抵消，不产生调整
