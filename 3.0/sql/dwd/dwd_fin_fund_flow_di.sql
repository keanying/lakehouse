-- dwd.dwd_fin_fund_flow_di  资金流水明细（含商户报表归属）
-- 粒度：1行=1条资金流水（全部账户）
-- 资金流水与商户余额明细是同一条流水（余额明细 = 商户 / 分销商账户的流水 + 报表归属、对方商户、业务订单号），合成一张：全部账户的流水都在，商户 / 分销商账户行另带报表归属列（report_code 非空），余额报表按 report_code IS NOT NULL 取数
-- 合并：「资金流水明细」（流水本身）+「商户余额明细（余额报表事实）」（商户 / 分销商账户的报表归属），后者的加工逻辑原样保留为 CTE，按流水号左关联
WITH   -- WITH
fund_flow_rn AS (                                                             -- 「资金流水」当日增量，同一主键按 binlog 时间倒序编号
  SELECT account_no, amount, balance_after, balance_before, create_time, fee_item, flow_no, flow_type, id,   -- 账户编号、支付金额（分）、变动后余额（分）、变动前余额（分）、创建时间、费用项（短信费/提现手续费等）、流水号、流水类型、主键ID
         payment_batch_no, related_no, remark, tenant_id, update_time, binlog_op_type,   -- 关联支付批次号(追溯资金动作来源)、关联业务号（订单号/退款号/提现号等）、备注、租户ID、更新时间、变更类型
         ROW_NUMBER() OVER (PARTITION BY id ORDER BY binlog_time DESC) AS rn  -- 去重序号（1 = 最新）
  FROM ods.ods_fin_fund_flow_di   -- 读「资金流水」
  WHERE travel_date = '${bizdate}'                                            -- 只取当日分区
),
fund_flow_latest AS (                                                         -- 「资金流水」每个主键只保留最新一条，剔除已删除记录
  SELECT account_no, amount, balance_after, balance_before, create_time, fee_item, flow_no, flow_type, id,   -- 账户编号、支付金额（分）、变动后余额（分）、变动前余额（分）、创建时间、费用项（短信费/提现手续费等）、流水号、流水类型、主键ID
         payment_batch_no, related_no, remark, tenant_id, update_time   -- 关联支付批次号(追溯资金动作来源)、关联业务号（订单号/退款号/提现号等）、备注、租户ID、更新时间
  FROM fund_flow_rn   -- 读上一步 fund_flow_rn（流水去重编号）
  WHERE rn = 1   -- 每个键只留最新一版
    AND binlog_op_type <> 'D'                                                 -- 剔除源库已删除的记录
),
account_dim AS (                                                              -- 「账户维度」当日数据，只取用到的列
  SELECT account_no, account_type, subject_id   -- 账户编号、账户类型、主体ID（商户/分销商/平台）
  FROM dim.dim_fin_account_df   -- 读「账户维度」
  WHERE travel_date = '${bizdate}'                                            -- 只取当日分区
),
ff AS (                                                                       -- 资金流水（全部账户）
    SELECT  /*+ BROADCAST(account_dim) */   -- BROADCAST 提示：小表广播到各节点，避免大表 shuffle
      fund_flow_latest.id                             AS flow_id,             -- 资金流水ID（源表主键 id）
      fund_flow_latest.flow_no                        AS flow_no,             -- 流水号
      fund_flow_latest.account_no                     AS account_no,          -- 归属账户编号
      fund_flow_latest.flow_type                      AS flow_type,           -- 流水类型
      ROUND(fund_flow_latest.amount / 100, 6)         AS change_amt,          -- 变动金额
      ROUND(fund_flow_latest.balance_before / 100, 6) AS balance_before_amt,  -- 变动前余额（元）
      ROUND(fund_flow_latest.balance_after / 100, 6)  AS balance_after_amt,   -- 变动后余额（元）
      fund_flow_latest.related_no                     AS related_no,          -- 关联业务号（订单号/退款号/提现号等）
      fund_flow_latest.payment_batch_no               AS payment_batch_no,    -- 关联支付批次号(追溯资金动作来源)
      fund_flow_latest.fee_item                       AS fee_item_code,       -- 费用项（短信费/提现手续费等）
      fund_flow_latest.remark                         AS remark_desc,         -- 备注
      fund_flow_latest.tenant_id                      AS tenant_id,           -- 租户ID（分库维度）
      fund_flow_latest.create_time                    AS create_time,         -- 创建时间
      fund_flow_latest.update_time                    AS update_time,         -- 更新时间
      account_dim.account_type                        AS account_type,        -- 账户类型
      account_dim.subject_id                          AS subject_id,          -- 账户主体ID
      CASE WHEN fund_flow_latest.amount >= 0 THEN 1 ELSE 2 END AS flow_direction_type,  -- 资金方向｜口径：变动金额 ≥ 0 为入账（1），< 0 为出账（2）
      fund_flow_latest.create_time                    AS flow_time,           -- 流水发生时间
      CURRENT_TIMESTAMP()                             AS etl_time             -- ETL 加载时间
    FROM fund_flow_latest   -- 读上一步 fund_flow_latest（流水最新一版）
    LEFT JOIN account_dim                                                     -- 关联「账户维度」，取 账户类型、账户主体ID
      ON account_dim.account_no = fund_flow_latest.account_no                 -- 按 account_no 关联
),
f AS (   -- 本方账户流水
    SELECT /*+ BROADCAST(a) */ f.flow_no,   -- BROADCAST 提示：小表广播到各节点，避免大表 shuffle
           f.flow_time,                                                       -- 流水发生时间
           f.account_no,                                                      -- 归属账户编号
           a.subject_id AS merchant_tenant_id,                                -- 本方商户租户ID（账户主体）
           a.account_type,                                                    -- 账户类型
           f.flow_type,                                                       -- 流水类型
           f.fee_item_code,                                                   -- 费用项（短信费/提现手续费等）
           f.change_amt, f.balance_before_amt, f.balance_after_amt, f.related_no, f.payment_batch_no,   -- 变动金额、变动前余额（元）、变动后余额（元）、关联业务号（订单号/退款号/提现号等）、关联支付批次号(追溯资金动作来源)
           IF(f.change_amt >= 0, 'IN', 'OUT') AS direction_type               -- 方向（相对本方商户）
    FROM ff f   -- 读上一步 ff（全部账户流水）
    JOIN (   -- 关联子查询（内关联：只保留匹配上的）
        SELECT account_no,                                                    -- 归属账户编号
        subject_id,                                                           -- 账户主体ID
        account_type FROM dim.dim_fin_account_df WHERE travel_date = '${bizdate}' AND account_type IN ('MERCHANT', 'DISTRIBUTOR')   -- 读「账户维度」；只取当日分区
    ) a                                                                       -- 主表当日增量，按主键取最新一条
      ON a.account_no = f.account_no                                          -- 按 account_no 关联
),
fe AS (                                                                       -- 当日释放的冻结记录：解冻流水的冻结事件
    SELECT account_no,                                                        -- 归属账户编号
           frozen_no,   -- 冻结记录编号
           ticket_no,   -- 票号
           release_event_type FROM dwd.dwd_fin_frozen_di WHERE travel_date = '${bizdate}' AND frozen_status = 'RELEASED'   -- 读「冻结/解冻明细」；只取当日分区；按状态过滤
),
m AS (   -- 流水 + 冻结事件
    SELECT f.*, COALESCE(e1.release_event_type, e2.release_event_type) AS frozen_event_type  -- 冻结事件（解冻流水）
    FROM f   -- 读上一步 f（本方账户流水）
    LEFT JOIN fe e1   -- 关联上一步 fe（冻结记录）（左关联：没匹配上也保留）
      ON f.flow_type = 'UNFREEZE' AND e1.account_no = f.account_no AND e1.frozen_no = f.related_no  -- 按 account_no、related_no→frozen_no 关联
    LEFT JOIN fe e2   -- 关联上一步 fe（冻结记录）（左关联：没匹配上也保留）
      ON f.flow_type = 'UNFREEZE'   -- 关联条件（含筛选）
        AND e1.frozen_no IS NULL   -- 只取该列为空的行（前面的关联没匹配上 / 尚无值）
        AND e2.account_no = f.account_no   -- 关联条件
        AND e2.ticket_no = f.related_no   -- 关联条件
),
hit AS (                                                                      -- 规则匹配：取最具体的一条
    SELECT * FROM (
        SELECT m.flow_no, r.report_code, r.fee_type_name,   -- 流水号、报表、费用类型
               ROW_NUMBER() OVER (                                            -- 同一主键多次变更，按 binlog 时间倒序编号｜去重序号（1 = 最新）
                   PARTITION BY m.flow_no ORDER BY (r.frozen_event_type <> '') DESC,
                   (r.direction_type <> '') DESC,
                   (r.fee_item_code <> '') DESC
               ) AS rn                                                        -- 去重序号（1 = 最新）
        FROM m   -- 读上一步 m（流水 + 冻结事件）
        JOIN (SELECT * FROM dim.dim_fin_report_rule_f WHERE source_type = 'FUND_FLOW') r  -- 关联「财务报表归属规则」按键聚合
          ON r.flow_type = m.flow_type AND (r.fee_item_code = '' OR r.fee_item_code = m.fee_item_code)  -- 按 flow_type、fee_item_code 关联
         AND (r.direction_type = '' OR r.direction_type = m.direction_type)   -- 过滤条件
           AND (r.frozen_event_type = '' OR r.frozen_event_type = COALESCE(m.frozen_event_type, ''))   -- 过滤条件
    ) z WHERE rn = 1   -- 子查询结果再过滤：每个键只留最新一版
),
pin AS (                                                                      -- 流入：本方为收款方的支付记录 → 对方 = 付款方
    SELECT batch_no,   -- 批量支付单号(同批共享)
           payee_account_no AS account_no,                                    -- 归属账户编号
           MAX(payer_tenant_id) AS cp_id,                                     -- 交易对手ID
           MAX(pay_direction_type) AS dir,                                    -- 资金方向
           MAX(order_group_no) AS order_group_no                              -- 归属聚合单号
    FROM dwd.dwd_fin_payment_di WHERE travel_date BETWEEN DATE_FORMAT(DATE_SUB(TO_DATE('${bizdate}', 'yyyyMMdd'), 400), 'yyyyMMdd')   -- 读「支付明细」；过滤条件
        AND '${bizdate}' GROUP BY batch_no,   -- 过滤条件
    payee_account_no   -- 收款方账户
),
pout AS (                                                                     -- 支出：本方为付款方的支付记录 → 对方 = 收款方
    SELECT batch_no,   -- 批量支付单号(同批共享)
           payer_account_no AS account_no,                                    -- 归属账户编号
           MAX(payee_tenant_id) AS cp_id,                                     -- 交易对手ID
           MAX(order_group_no) AS order_group_no                              -- 归属聚合单号
    FROM dwd.dwd_fin_payment_di WHERE travel_date BETWEEN DATE_FORMAT(DATE_SUB(TO_DATE('${bizdate}', 'yyyyMMdd'), 400), 'yyyyMMdd')   -- 读「支付明细」；过滤条件
        AND '${bizdate}' GROUP BY batch_no,   -- 过滤条件
    payer_account_no   -- 付款方账户
),
bd AS (                                                                       -- 商户 / 分销商账户流水的报表归属（原「商户余额明细（余额报表事实）」）
    SELECT /*+ BROADCAST(h) */   -- BROADCAST 提示：小表广播到各节点，避免大表 shuffle
        m.flow_no,                                                            -- 业务流水号
        m.flow_time,                                                          -- 流水发生时间｜交易时间
        m.merchant_tenant_id,                                                 -- 本方商户租户ID（账户主体）
        m.account_no,                                                         -- 归属账户编号｜所属账本
        m.account_type,                                                       -- 账户类型
        m.flow_type,                                                          -- 流水类型（业务库枚举）
        COALESCE(m.fee_item_code, '')                                    AS fee_item_code,  -- 费用项（短信费/提现手续费等）｜费用项
        m.frozen_event_type,                                                  -- 冻结事件（解冻流水）
        COALESCE(h.report_code, 'UNCLASSIFIED')                          AS report_code,  -- 归属
        COALESCE(h.fee_type_name, m.flow_type)                           AS fee_type_name,  -- 费用类型
        IF(m.change_amt >= 0, '流入', '支出')                             AS direction_name,  -- 收支方向（明细筛选）
        m.change_amt,                                                         -- 变动金额
        IF(h.report_code IN ('BALANCE', 'EXPENSE') AND m.change_amt > 0, m.change_amt, 0)   AS balance_in_amt,  -- 计入余额报表的流入（元）
        IF(                                                                   -- 计入余额报表的流出
            h.report_code IN ('BALANCE', 'EXPENSE') AND m.change_amt < 0,
            -m.change_amt,
            0
        )  AS balance_out_amt,                                                -- 计入余额报表的流出
        m.balance_before_amt,                                                 -- 变动前余额（元）｜变动前可用余额（元）
        m.balance_after_amt,                                                  -- 变动后余额（元）｜余额
        CASE WHEN m.flow_type IN ('RECHARGE', 'WITHDRAW', 'FEE', 'RESOURCE', 'FREEZE', 'UNFREEZE') THEN 0
             WHEN m.direction_type = 'IN' THEN COALESCE(pi.cp_id, 0) ELSE COALESCE(po.cp_id, 0) END              AS counterparty_tenant_id,  -- 对方商户（明细筛选）
        CASE WHEN m.flow_type IN ('RECHARGE', 'WITHDRAW') THEN 'BANK'
             WHEN m.flow_type IN ('FEE', 'RESOURCE') THEN 'PLATFORM'
             WHEN m.flow_type IN ('FREEZE', 'UNFREEZE') THEN 'SELF'
             WHEN m.direction_type = 'IN' THEN IF(pi.dir = 'INBOUND', 'CUSTOMER', 'DISTRIBUTOR')
             ELSE 'SUPPLIER' END                                                                                    AS counterparty_type,  -- 对方类型
        COALESCE(pi.order_group_no, po.order_group_no)                   AS biz_order_no,  -- 业务订单号
        m.related_no,                                                         -- 关联业务号（订单号/退款号/提现号等）｜关联订单号
        m.payment_batch_no,                                                   -- 关联支付批次号(追溯资金动作来源)｜关联支付批次号
        DATE_FORMAT(CURRENT_TIMESTAMP(), 'yyyy-MM-dd HH:mm:ss') AS etl_time   -- ETL 加载时间
    FROM m   -- 读上一步 m（流水 + 冻结事件）
    LEFT JOIN hit h ON h.flow_no = m.flow_no   -- 关联上一步 hit（命中的归属规则（取最具体一条））（左关联：没匹配上也保留）
    LEFT JOIN pin pi   -- 关联上一步 pin（入账流水的付款方）（左关联：没匹配上也保留）
      ON m.direction_type = 'IN' AND pi.batch_no = m.payment_batch_no AND pi.account_no = m.account_no  -- 按 payment_batch_no→batch_no、account_no 关联
    LEFT JOIN pout po   -- 关联上一步 pout（出账流水的收款方）（左关联：没匹配上也保留）
      ON m.direction_type = 'OUT' AND po.batch_no = m.payment_batch_no AND po.account_no = m.account_no  -- 按 payment_batch_no→batch_no、account_no 关联
)
INSERT OVERWRITE TABLE dwd.dwd_fin_fund_flow_di PARTITION (travel_date = '${bizdate}')  -- 写入当日分区
SELECT /*+ BROADCAST(bd) */   -- BROADCAST 提示：小表广播到各节点，避免大表 shuffle
    ff.flow_id,                                                               -- 资金流水ID（源表主键 id）
    ff.flow_no,                                                               -- 流水号
    ff.account_no,                                                            -- 归属账户编号
    ff.flow_type,                                                             -- 流水类型
    ff.change_amt,                                                            -- 变动金额
    ff.balance_before_amt,                                                    -- 变动前余额（元）
    ff.balance_after_amt,                                                     -- 变动后余额（元）
    ff.related_no,                                                            -- 关联业务号（订单号/退款号/提现号等）
    ff.payment_batch_no,                                                      -- 关联支付批次号(追溯资金动作来源)
    ff.fee_item_code,                                                         -- 费用项（短信费/提现手续费等）
    ff.remark_desc,                                                           -- 备注
    ff.tenant_id,                                                             -- 租户ID（分库维度）
    ff.create_time,                                                           -- 创建时间
    ff.update_time,                                                           -- 更新时间
    ff.account_type,                                                          -- 账户类型
    ff.subject_id,                                                            -- 账户主体ID
    ff.flow_direction_type,                                                   -- 资金方向
    ff.flow_time,                                                             -- 流水发生时间
    bd.merchant_tenant_id,                                                    -- 本方商户租户ID（账户主体）
    bd.frozen_event_type,                                                     -- 冻结事件（解冻流水）
    bd.report_code,                                                           -- 归属
    bd.fee_type_name,                                                         -- 费用类型
    bd.direction_name,                                                        -- 收支方向（明细筛选）
    bd.balance_in_amt,                                                        -- 计入余额报表的流入（元）
    bd.balance_out_amt,                                                       -- 计入余额报表的流出
    bd.counterparty_tenant_id,                                                -- 对方商户（明细筛选）
    bd.counterparty_type,                                                     -- 对方类型
    bd.biz_order_no,                                                          -- 业务订单号
    CURRENT_TIMESTAMP() AS etl_time                                           -- ETL 加载时间
FROM ff   -- 读上一步 ff（全部账户流水）
LEFT JOIN bd ON bd.flow_no = ff.flow_no;   -- 关联上一步 bd（商户账户行的报表归属）（左关联：没匹配上也保留）
