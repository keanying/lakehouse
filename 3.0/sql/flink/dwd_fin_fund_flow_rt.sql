-- ================================================================================================
-- dwd.dwd_fin_fund_flow_rt  资金流水明细（服务表：今日实时 + 历史 T+1 覆盖）
-- 依据：《3.0 通用财务报表 · 需求说明》v1.0（2026-11-24）
-- 业务规则：
--   · 与离线 dwd_fin_fund_flow_di 同一逻辑、同一表结构：全部账户的流水都写，商户 / 分销商账户行另带报表归属列（其余账户这些列为空，同离线）
--   · 只处理新增流水（流水不可变）；归属规则、账户、冻结记录、支付记录 lookup（缓存 10 分钟）；规则命中多条时按具体程度取第一条
-- 性能：
--   · lookup join，写 StarRocks 主键模型服务表（主键 flow_no + travel_date）：实时只写今日新增流水；T+1 离线 dwd_fin_fund_flow_di 跑完后同步覆盖该日分区：SET dynamic_overwrite = true; INSERT OVERWRITE dwd.dwd_fin_fund_flow_rt SELECT 同列 FROM hive_catalog.(SELECT * FROM dwd.dwd_fin_fund_flow_di WHERE report_code IS NOT NULL) dwd_fin_fund_flow_di WHERE travel_date = 该日
-- ================================================================================================

INSERT INTO sr_dwd_fin_fund_flow_rt                                               -- 写入 StarRocks 目标表｜服务表列与离线 dwd_fin_fund_flow_di 完全一致（同名、同序）
SELECT   -- SELECT
    q.flow_id,                                                                    -- 资金流水ID（源表主键 id）
    q.flow_no,                                                                    -- 流水号
    q.account_no,                                                                 -- 归属账户编号
    q.flow_type,                                                                  -- 流水类型
    q.change_amt,                                                                 -- 变动金额
    q.balance_before_amt,                                                         -- 变动前余额（元）
    q.balance_after_amt,                                                          -- 变动后余额（元）
    q.related_no,                                                                 -- 关联业务号（订单号/退款号/提现号等）
    q.payment_batch_no,                                                           -- 关联支付批次号(追溯资金动作来源)
    q.fee_item_code,                                                              -- 费用项（短信费/提现手续费等）
    q.remark_desc,                                                                -- 备注
    q.tenant_id,                                                                  -- 租户ID（分库维度）
    q.create_time,                                                                -- 创建时间
    q.update_time,                                                                -- 更新时间
    q.account_type,                                                               -- 账户类型
    q.subject_id,                                                                 -- 账户主体ID
    q.flow_direction_type,                                                        -- 资金方向
    q.flow_time,                                                                  -- 流水发生时间
    q.merchant_tenant_id,                                                         -- 本方商户租户ID（账户主体）
    q.frozen_event_type,                                                          -- 冻结事件（解冻流水）
    q.report_code,                                                                -- 归属
    q.fee_type_name,                                                              -- 费用类型
    q.direction_name,                                                             -- 收支方向（明细筛选）
    q.balance_in_amt,                                                             -- 计入余额报表的流入（元）
    q.balance_out_amt,                                                            -- 计入余额报表的流出
    q.counterparty_tenant_id,                                                     -- 对方商户（明细筛选）
    q.counterparty_type,                                                          -- 对方类型
    q.biz_order_no,                                                               -- 业务订单号
    q.etl_time,                                                                   -- ETL 加载时间
    q.travel_date                                                                 -- 数据日期
FROM (   -- 读子查询结果
SELECT   -- SELECT
    DATE_FORMAT(f.create_time, 'yyyyMMdd')                           AS travel_date,  -- 数据日期 = 流水发生日
    f.id                                                             AS flow_id,  -- 资金流水ID（源表主键 id）｜审批流ID｜资金流水ID（源表主键）
    f.flow_no,                                                                    -- 业务流水号｜流水号
    CAST(f.create_time AS STRING)                                    AS flow_time,  -- 交易时间｜流水发生时间
    f.account_no,                                                                 -- 所属账本｜归属账户编号
    a.account_type,                                                               -- 账户类型
    a.subject_id,                                                                 -- 账户主体ID
    f.flow_type,                                                                  -- 流水类型（业务库枚举）｜流水类型
    COALESCE(f.fee_item, '')                                         AS fee_item_code,  -- 费用项（短信费/提现手续费等）｜费用项（无费用项记空串）
    f.remark                                                         AS remark_desc,  -- 备注
    f.tenant_id,                                                                  -- 租户ID（分库维度）
    CAST(f.create_time AS STRING)                                    AS create_time,  -- 创建时间
    CAST(f.update_time AS STRING)                                    AS update_time,  -- 更新时间
    CASE WHEN f.amount >= 0 THEN 1 ELSE 2 END                        AS flow_direction_type,  -- 资金方向：1 入账 / 2 出账（同离线）
    CAST(f.amount AS DECIMAL(18,6)) / 100                            AS change_amt,  -- 变动金额（元）
    CAST(f.balance_before AS DECIMAL(18,6)) / 100                    AS balance_before_amt,  -- 变动前可用余额（元）｜变动前余额（元）
    CAST(f.balance_after AS DECIMAL(18,6)) / 100                     AS balance_after_amt,  -- 变动后余额（元）
    f.related_no,                                                                 -- 关联业务号（订单号/退款号/提现号等）｜关联订单号｜关联业务号
    f.payment_batch_no,                                                           -- 关联支付批次号(追溯资金动作来源)｜关联支付批次号
    -- 以下为报表归属列：只有商户 / 分销商账户行有值，平台等其他账户为空（与离线合并表一致，余额报表按 report_code IS NOT NULL 取数）
    IF(                                                                           -- 本方商户租户ID（账户主体）｜本方商户租户ID
        a.account_type IN ('MERCHANT', 'DISTRIBUTOR'),
        a.subject_id,                                                             -- 账户主体ID
        NULL
    )                                    AS merchant_tenant_id,                   -- 本方商户租户ID（账户主体）
    IF(                                                                           -- 冻结事件（解冻流水）｜冻结事件（解冻流水：核销 / 退款）
        a.account_type IN ('MERCHANT', 'DISTRIBUTOR'),
        COALESCE(fz.release_event_type, fz2.release_event_type),
        NULL
    ) AS frozen_event_type,                                                       -- 冻结事件（解冻流水）
    IF(a.account_type IN ('MERCHANT', 'DISTRIBUTOR'), COALESCE(IF(                -- 归属报表；未命中规则 = 待归类
        COALESCE(r1.spec_qty, -1) >= COALESCE(r0.spec_qty, -1),
        r1.report_code,                                                           -- 归属
        r0.report_code                                                            -- 归属
    ), 'UNCLASSIFIED'), NULL)         AS report_code,                             -- 归属
    IF(a.account_type IN ('MERCHANT', 'DISTRIBUTOR'), COALESCE(IF(                -- 费用类型；未命中规则显示流水类型
        COALESCE(r1.spec_qty, -1) >= COALESCE(r0.spec_qty, -1),
        r1.fee_type_name,                                                         -- 费用类型
        r0.fee_type_name                                                          -- 费用类型
    ), f.flow_type), NULL)          AS fee_type_name,                             -- 费用类型
    IF(                                                                           -- 收支方向（明细筛选）
        a.account_type IN ('MERCHANT', 'DISTRIBUTOR'),
        IF(f.amount >= 0, '流入', '支出'),
        NULL
    )                AS direction_name,                                           -- 收支方向（明细筛选）
    IF(a.account_type IN ('MERCHANT', 'DISTRIBUTOR') AND IF(                      -- 计入余额报表的流入（元）｜计入余额报表的流入
        COALESCE(r1.spec_qty, -1) >= COALESCE(r0.spec_qty, -1),
        r1.report_code,                                                           -- 归属
        r0.report_code                                                            -- 归属
    ) IN ('BALANCE',
    'EXPENSE') AND f.amount > 0, CAST(f.amount AS DECIMAL(18,6)) / 100, IF(a.account_type IN ('MERCHANT', 'DISTRIBUTOR'),
    0,
    NULL))  AS balance_in_amt,                                                    -- 计入余额报表的流入（元）
    IF(a.account_type IN ('MERCHANT', 'DISTRIBUTOR') AND IF(                      -- 计入余额报表的流出
        COALESCE(r1.spec_qty, -1) >= COALESCE(r0.spec_qty, -1),
        r1.report_code,                                                           -- 归属
        r0.report_code                                                            -- 归属
    ) IN ('BALANCE',
    'EXPENSE') AND f.amount < 0, -CAST(f.amount AS DECIMAL(18,6)) / 100, IF(a.account_type IN ('MERCHANT', 'DISTRIBUTOR'),
    0,
    NULL)) AS balance_out_amt,                                                    -- 计入余额报表的流出
    IF(a.account_type IN ('MERCHANT', 'DISTRIBUTOR'), CASE WHEN f.flow_type IN (
        'RECHARGE',
        'WITHDRAW',
        'FEE',
        'RESOURCE',
        'FREEZE',
        'UNFREEZE'
    ) THEN 0
         WHEN f.amount >= 0 THEN COALESCE(pi.payer_tenant_id, 0) ELSE COALESCE(po.payee_tenant_id, 0) END,  -- 对方商户（明细筛选）｜对方商户；银行 / 平台 / 本方 / 散客为 0
         NULL) AS counterparty_tenant_id,                                         -- 对方商户（明细筛选）
    IF(a.account_type IN ('MERCHANT', 'DISTRIBUTOR'), CASE
        WHEN f.flow_type IN ('RECHARGE', 'WITHDRAW') THEN 'BANK' WHEN f.flow_type IN ('FEE', 'RESOURCE') THEN 'PLATFORM'
         WHEN f.flow_type IN ('FREEZE', 'UNFREEZE') THEN 'SELF'
         WHEN f.amount >= 0 THEN IF(                                              -- 对方类型
             pi.pay_direction_type = 'INBOUND',
             'CUSTOMER',
             'DISTRIBUTOR'
         ) ELSE 'SUPPLIER' END,
         NULL) AS counterparty_type,                                              -- 对方类型
    IF(                                                                           -- 业务订单号
        a.account_type IN ('MERCHANT', 'DISTRIBUTOR'),
        COALESCE(pi.order_group_no, po.order_group_no),
        NULL
    )  AS biz_order_no,                                                           -- 业务订单号
    DATE_FORMAT(CURRENT_TIMESTAMP, 'yyyy-MM-dd HH:mm:ss')            AS etl_time  -- ETL 加载时间｜写入时间（与离线 etl_time 同格式）
FROM ods_fin_fund_flow_rt f   -- 读「资金流水 binlog 流」
LEFT JOIN dim_fin_account_lookup FOR SYSTEM_TIME AS OF f.proc_time AS a           -- 关联账户维度（维表查找）：全部账户都保留，同离线
  ON a.account_no = f.account_no                                                  -- 按 account_no 关联
LEFT JOIN dwd_fin_frozen_rt_lookup FOR SYSTEM_TIME AS OF f.proc_time AS fz        -- 解冻流水关联冻结记录，取冻结原因（核销 / 退款）；同离线只认已释放的冻结
  ON f.flow_type = 'UNFREEZE'                                                     -- 按 account_no、related_no→frozen_no 关联
    AND fz.account_no = f.account_no   -- 关联条件
    AND fz.frozen_no = f.related_no   -- 关联条件
    AND fz.frozen_status = 'RELEASED'   -- 按状态过滤
LEFT JOIN dwd_fin_frozen_rt_lookup FOR SYSTEM_TIME AS OF f.proc_time AS fz2       -- 同离线的兜底：related_no 填的是票号时按（账户, 票号）找冻结记录
  ON f.flow_type = 'UNFREEZE'                                                     -- 按 account_no、related_no→ticket_no 关联
    AND fz2.account_no = f.account_no   -- 关联条件
    AND fz2.ticket_no = f.related_no   -- 关联条件
    AND fz2.frozen_status = 'RELEASED'   -- 按状态过滤
-- 规则视图 dim_fin_report_rule_first（建在规则表所在库，JDBC lookup 表指向它）：把离线「命中多条取最具体」预先算好，
-- 每个（流水类型, 费用项, 方向, 冻结事件）组合只留一条，方向 / 冻结事件展开成具体值：
--   CREATE VIEW dim_fin_report_rule_first AS
--   SELECT flow_type, fee_item_code, direction_type, frozen_event_type, report_code, fee_type_name, spec_qty FROM (
--     SELECT r.flow_type, r.fee_item_code, d.v AS direction_type, e.v AS frozen_event_type, r.report_code, r.fee_type_name,
--            IF(r.frozen_event_type <> '', 4, 0) + IF(r.direction_type <> '', 2, 0) + IF(r.fee_item_code <> '', 1, 0) AS spec_qty,   -- 具体程度，同离线排序
--            ROW_NUMBER() OVER (PARTITION BY r.flow_type, r.fee_item_code, d.v, e.v
--                               ORDER BY (r.frozen_event_type <> '') DESC, (r.direction_type <> '') DESC) AS rn
--     FROM dim_fin_report_rule_f r
--     JOIN (SELECT 'IN' AS v UNION ALL SELECT 'OUT') d ON r.direction_type IN ('', d.v)
--     JOIN (SELECT '' AS v UNION ALL SELECT 'VERIFY' UNION ALL SELECT 'REFUND') e ON r.frozen_event_type IN ('', e.v)
--     WHERE r.source_type = 'FUND_FLOW'
--   ) z WHERE rn = 1;
-- 按具体费用项查一条（r1）、按费用项 = '' 的通用规则查一条（r0），取 spec_qty 大的：与离线「带冻结事件 > 带方向 > 带费用项」完全一致
LEFT JOIN dim_fin_report_rule_first_lookup FOR SYSTEM_TIME AS OF f.proc_time AS r1   -- 关联上一步 dim_fin_report_rule_first_lookup（左关联：没匹配上也保留）
  ON r1.flow_type = f.flow_type                                                   -- 按 flow_type 关联
    AND r1.fee_item_code = COALESCE(f.fee_item, '')   -- 过滤条件
    AND r1.direction_type = IF(f.amount >= 0, 'IN', 'OUT')   -- 过滤条件
 AND r1.frozen_event_type = COALESCE(fz.release_event_type, fz2.release_event_type, '')   -- 过滤条件
LEFT JOIN dim_fin_report_rule_first_lookup FOR SYSTEM_TIME AS OF f.proc_time AS r0   -- 关联上一步 dim_fin_report_rule_first_lookup（左关联：没匹配上也保留）
  ON r0.flow_type = f.flow_type                                                   -- 按 flow_type 关联
    AND r0.fee_item_code = ''   -- 过滤条件
    AND r0.direction_type = IF(f.amount >= 0, 'IN', 'OUT')   -- 过滤条件
 AND r0.frozen_event_type = COALESCE(fz.release_event_type, fz2.release_event_type, '')   -- 过滤条件
LEFT JOIN dwd_fin_payment_rt_lookup FOR SYSTEM_TIME AS OF f.proc_time AS pi       -- 入账流水关联支付单，取付款方（交易对手）
  ON f.amount >= 0 AND pi.batch_no = f.payment_batch_no AND pi.payee_account_no = f.account_no  -- 按 payment_batch_no→batch_no、account_no→payee_account_no 关联
LEFT JOIN dwd_fin_payment_rt_lookup FOR SYSTEM_TIME AS OF f.proc_time AS po       -- 出账流水关联支付单，取收款方（交易对手）
  ON f.amount < 0 AND po.batch_no = f.payment_batch_no AND po.payer_account_no = f.account_no  -- 按 payment_batch_no→batch_no、account_no→payer_account_no 关联
WHERE f.op_type = 'I'                                                             -- 流水只增不改，只取新增
) q;
