-- ================================================================================================
-- dwd.dwd_fin_fund_flow_di  资金流水明细（含商户报表归属）
-- 依据：《3.0 通用财务报表 · 需求说明》v1.0（2026-11-24）
-- 业务规则：
--   · 粒度：1 行 = 1 条资金流水（全部账户）；商户 / 分销商账户的行另带报表归属列（report_code 非空），余额报表按 report_code IS NOT NULL 取数
--   · 只取商户 / 分销商账户做归属（平台账户不算），双式记账只算本方这一条（第十章 2）
--   · 归属按规则表：命中多条取最具体（带冻结事件 > 带方向 > 带费用项）；都不命中 = UNCLASSIFIED（5.5），进「待归类流水」清单
--   · 解冻流水分核销 / 退款：关联同账户的冻结记录，先按冻结单号、再按票号（关联键待研发确认）
--   · 对方商户：订单类按支付批次号找支付记录的另一侧（流入取付款方、支出取收款方，散客为 0）；充值 / 提现为银行；费用为平台；冻结 / 解冻为本方
--   · 金额：源表单位为分，入仓按十进制精确换算为元（不走浮点除法）
-- 性能：
--   · ODS 当日分区去重后一条流水只过一遍：账户、冻结事件、归属规则、对方都在同一条链路上关联，不再把归属结果和流水本身自关联
--   · 对方商户只回查今天流水涉及的支付批次（小表半关联），不再每天把近 400 天支付记录按批次全量汇总
--   · 账户维度、归属规则为小表 BROADCAST
-- ================================================================================================
WITH
flow AS (   -- 当日资金流水：ODS 同一条流水可能有多条 binlog（插入后又被更新），按主键取最新一版，剔除源库已删除的
    SELECT id, flow_no, account_no, flow_type, amount, balance_before, balance_after, related_no, payment_batch_no,
           fee_item, remark, tenant_id, create_time, update_time
    FROM (
        SELECT f.*, ROW_NUMBER() OVER (PARTITION BY id ORDER BY binlog_time DESC) AS rn
        FROM ods.ods_fin_fund_flow_di f
        WHERE travel_date = '${bizdate}'   -- 只读当日分区
    ) x
    WHERE rn = 1
      AND binlog_op_type <> 'D'
),
m AS (   -- 流水 + 账户（全部账户都保留）；金额分 → 元；方向相对本方账户
    SELECT /*+ BROADCAST(a) */
           f.*,
           CAST(CAST(f.amount AS DECIMAL(20,0)) / 100 AS DECIMAL(18,6))         AS change_amt,
           CAST(CAST(f.balance_before AS DECIMAL(20,0)) / 100 AS DECIMAL(18,6)) AS balance_before_amt,
           CAST(CAST(f.balance_after AS DECIMAL(20,0)) / 100 AS DECIMAL(18,6))  AS balance_after_amt,
           IF(f.amount >= 0, 'IN', 'OUT')                                        AS direction_type,
           a.account_type, a.subject_id,
           IF(a.account_type IN ('MERCHANT', 'DISTRIBUTOR'), 1, 0)              AS biz_flag   -- 1 = 商户 / 分销商账户：要做报表归属
    FROM flow f
    LEFT JOIN (SELECT account_no, account_type, subject_id FROM dim.dim_fin_account_df WHERE travel_date = '${bizdate}') a
           ON a.account_no = f.account_no
),
fe AS (   -- 当日释放的冻结记录：给解冻流水认核销 / 退款
    SELECT account_no, frozen_no, ticket_no, release_event_type
    FROM dwd.dwd_fin_frozen_di
    WHERE travel_date = '${bizdate}'
      AND frozen_status = 'RELEASED'
),
mf AS (   -- 商户 / 分销商账户的流水 + 冻结事件（解冻流水先按冻结单号对上，对不上再按票号）
    SELECT m.flow_no, m.flow_type, m.fee_item, m.direction_type, m.account_no, m.payment_batch_no,
           COALESCE(e1.release_event_type, e2.release_event_type) AS frozen_event_type
    FROM m
    LEFT JOIN fe e1
           ON m.flow_type = 'UNFREEZE' AND e1.account_no = m.account_no AND e1.frozen_no = m.related_no
    LEFT JOIN fe e2
           ON m.flow_type = 'UNFREEZE' AND e1.frozen_no IS NULL AND e2.account_no = m.account_no AND e2.ticket_no = m.related_no
    WHERE m.biz_flag = 1
),
hit AS (   -- 归属规则：同一条流水命中多条时取最具体的一条（带冻结事件 > 带方向 > 带费用项；规则里空串 = 不限）
    SELECT flow_no, report_code, measure_code, fee_type_name
    FROM (
        SELECT /*+ BROADCAST(r) */
               mf.flow_no, r.report_code, r.measure_code, r.fee_type_name,
               ROW_NUMBER() OVER (PARTITION BY mf.flow_no
                                  ORDER BY (r.frozen_event_type <> '') DESC, (r.direction_type <> '') DESC, (r.fee_item_code <> '') DESC) AS rn
        FROM mf
        JOIN (SELECT * FROM dim.dim_fin_report_rule_f WHERE source_type = 'FUND_FLOW') r
          ON r.flow_type = mf.flow_type
         AND (r.fee_item_code = '' OR r.fee_item_code = mf.fee_item)
         AND (r.direction_type = '' OR r.direction_type = mf.direction_type)
         AND (r.frozen_event_type = '' OR r.frozen_event_type = COALESCE(mf.frozen_event_type, ''))
    ) x
    WHERE rn = 1
),
pp AS (   -- 今天流水涉及的支付批次下的支付记录（近 400 天：退款 / 核销的流水要找几天前的支付）
    SELECT batch_no, payee_account_no, payer_account_no, payee_tenant_id, payer_tenant_id, pay_direction_type, order_group_no
    FROM dwd.dwd_fin_payment_di
    WHERE travel_date BETWEEN DATE_FORMAT(DATE_SUB(TO_DATE('${bizdate}', 'yyyyMMdd'), 400), 'yyyyMMdd') AND '${bizdate}'
      AND batch_no IN (SELECT payment_batch_no FROM mf WHERE payment_batch_no > '')   -- 只查今天用到的批次
),
cp AS (   -- （批次, 本方账户）→ 对方：本方是收款方时对方 = 付款方（游客直付记 0，分销商采购记分销商）；本方是付款方时对方 = 收款方（上级供应商）
    SELECT batch_no, payee_account_no AS account_no, 'IN' AS direction_type,
           MAX(IF(pay_direction_type = 'INBOUND', 0, payer_tenant_id))                AS cp_id,
           MAX(IF(pay_direction_type = 'INBOUND', 'CUSTOMER', 'DISTRIBUTOR'))         AS cp_type,
           MAX(order_group_no)                                                       AS order_group_no
    FROM pp
    GROUP BY batch_no, payee_account_no
    UNION ALL
    SELECT batch_no, payer_account_no, 'OUT', MAX(payee_tenant_id), 'SUPPLIER', MAX(order_group_no)
    FROM pp
    GROUP BY batch_no, payer_account_no
)
INSERT OVERWRITE TABLE dwd.dwd_fin_fund_flow_di PARTITION (travel_date = '${bizdate}')
SELECT m.id                                  AS flow_id,
       m.flow_no,
       m.account_no,
       m.flow_type,
       m.change_amt,                                                     -- 变动金额（元，带符号：入账 +、出账 −）
       m.balance_before_amt,
       m.balance_after_amt,
       m.related_no,                                                     -- 关联业务号：订单号 / 退款号 / 提现号 / 冻结单号 / 票号
       m.payment_batch_no,
       m.fee_item                            AS fee_item_code,
       m.remark                              AS remark_desc,
       m.tenant_id,
       m.create_time,
       m.update_time,
       m.account_type,
       m.subject_id,
       IF(m.amount >= 0, 1, 2)               AS flow_direction_type,     -- 1 入账、2 出账
       m.create_time                         AS flow_time,
       -- 以下报表归属列只在商户 / 分销商账户行有值；平台等其他账户为空
       IF(m.biz_flag = 1, m.subject_id, NULL)                                AS merchant_tenant_id,
       mf.frozen_event_type,
       IF(m.biz_flag = 1, COALESCE(h.report_code, 'UNCLASSIFIED'), NULL)     AS report_code,    -- 没命中规则 = 待归类，不默认归到任何报表
       IF(m.biz_flag = 1, COALESCE(h.measure_code, 'UNCLASSIFIED'), NULL)    AS measure_code,
       IF(m.biz_flag = 1, COALESCE(h.fee_type_name, m.flow_type), NULL)      AS fee_type_name,
       IF(m.biz_flag = 1, IF(m.amount >= 0, '流入', '支出'), NULL)            AS direction_name,
       CASE WHEN m.biz_flag = 0 THEN NULL
            WHEN m.flow_type IN ('RECHARGE', 'WITHDRAW', 'FEE', 'RESOURCE', 'FREEZE', 'UNFREEZE') THEN 0   -- 银行 / 平台 / 本方，不是商户
            ELSE COALESCE(c.cp_id, 0) END                                    AS counterparty_tenant_id,
       CASE WHEN m.biz_flag = 0 THEN NULL
            WHEN m.flow_type IN ('RECHARGE', 'WITHDRAW') THEN 'BANK'
            WHEN m.flow_type IN ('FEE', 'RESOURCE') THEN 'PLATFORM'
            WHEN m.flow_type IN ('FREEZE', 'UNFREEZE') THEN 'SELF'
            WHEN m.direction_type = 'IN' THEN COALESCE(c.cp_type, 'DISTRIBUTOR')
            ELSE 'SUPPLIER' END                                              AS counterparty_type,
       IF(m.biz_flag = 1, c.order_group_no, NULL)                            AS biz_order_no,   -- 业务订单号（聚合单号）
       DATE_FORMAT(CURRENT_TIMESTAMP(), 'yyyy-MM-dd HH:mm:ss')              AS etl_time
FROM m
LEFT JOIN mf  ON mf.flow_no = m.flow_no
LEFT JOIN hit h ON h.flow_no = m.flow_no
LEFT JOIN cp c
       ON c.batch_no = m.payment_batch_no AND c.account_no = m.account_no AND c.direction_type = m.direction_type;

