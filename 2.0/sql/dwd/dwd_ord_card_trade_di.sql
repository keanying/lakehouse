-- ================================================================================================
-- dwd.dwd_ord_card_trade_di  卡交易明细（年卡 / 园区一卡通）
-- 粒度：1行=1笔卡交易（年卡：售卡 / 续费 / 补卡 / 取消 / 激活 / 特权支付 / 激活申请；一卡通：卡操作 / 消费 / 退款 / IC 卡购卡）
-- 分区：travel_date（YYYYMMDD）
-- 调度：每日，依赖上游 ODS 当日分区与相关维表
-- 上游：ods_fin_card_order_journal_di、ods_fin_card_order_refund_journal_di、ods_ord_allinone_card_trades_di、ods_ord_annual_card_active_apply_df、ods_ord_annual_card_trade_di、ods_ord_park_card_order_df、dim_prd_ticket_df、dwd_ord_order_di
-- 业务规则 / 修正：
--   · 合并原 dwd_ord_annual_card_trade_di、dwd_ord_allinone_card_trade_di（同一业务过程、同一粒度）；card_kind 区分来源，汇总时按 card_kind 过滤
--   · 修正交易类型码值：源表 0 售卡 1 续费 2 补卡 3 取消 4 激活 5 验证（特权支付），原映射把 2（补卡）当激活
--   · 激活申请人姓名 / 手机 / 证件、审核材料（证件照片）、激活参数报文属个人信息，不进事实表
--   · 四类流水 UNION ALL（IC 卡购卡订单为全量快照，按下单日取当日）；金额统一分 → 元、退款取负，SUM 即净额；消费笔数统计时过滤 pay_status = 2（已支付）、退款过滤 refund_status = 2（成功）
--   · 旧系统 dws_tps_aioc_summary_* 把 operation1~10 做成透视列，这里保留 trade_type 一列，DWS 按行汇总
--   · 景区 / 票 / 订单支付方式按订单号关联近 2 年订单明细（同旧缓存表口径）；卡消费口径同旧系统：pay_status <> 3、排除 CMB 开头流水、排除预存卡已计的重复支付
-- ================================================================================================
-- 置空列：多个源表 UNION ALL 归一时，某源表没有的字段置空（各源表字段对照见各分支）
INSERT OVERWRITE TABLE dwd.dwd_ord_card_trade_di PARTITION (travel_date = '${bizdate}')  -- 写入当日分区
-- (1) ods_ord_annual_card_trade_di
SELECT
    'TRADE'                                                      AS trade_source,  -- 来源
    CAST(id AS BIGINT)                                           AS trade_id,     -- 记录ID（与来源联合唯一）
    'ANNUAL'                                                     AS card_kind,    -- 卡种
    ordernum                                                     AS trade_no,     -- 交易订单号（激活申请为申请ID）
    ordernum                                                     AS order_no,     -- 平台订单号（售卡 / 续费订单）
    CAST(card_id AS BIGINT)                                      AS card_id,      -- 年卡ID
    CAST(pid AS BIGINT)                                          AS card_product_id,  -- 年卡产品ID
    p_name                                                       AS card_package_name,  -- 卡套餐名称
    CASE type
        WHEN 0 THEN 'SELL'
        WHEN 1 THEN 'RENEW'
        WHEN 2 THEN 'REISSUE'
        WHEN 3 THEN 'CANCEL'
        WHEN 4 THEN 'ACTIVE'
        WHEN 5 THEN 'PRIVILEGE_PAY'
        ELSE CAST(type AS STRING)
    END AS trade_type,                                                            -- 交易类型
    CAST(ticket_id AS BIGINT)                                    AS ticket_id,    -- 票ID
    CAST(t_scenic_id AS BIGINT)                                  AS scenic_id,    -- 景区ID
    CAST(sid AS BIGINT)                                          AS supplier_id,  -- 供应商ID（租户ID）
    CAST(member_id AS BIGINT)                                    AS member_id,    -- 持卡会员ID
    CAST(payway AS INT)                                          AS pay_way,      -- 支付方式
    CAST(source AS INT)                                          AS trade_channel,  -- 交易来源
    CAST(num AS BIGINT)                                          AS trade_qty,    -- 数量
    CAST(pay_money AS DECIMAL(18,6)) / 100                       AS trade_amt,    -- 支付金额（元）
    card_no                                                      AS card_no_mask,  -- 实体卡号（ODS 已脱敏）
    virtual_no,                                                                   -- 虚拟卡号
    physics_no,                                                                   -- 物理卡号
    CAST(NULL AS INT)                                            AS audit_status,  -- 激活申请审核状态：此源表无此字段，置空
    CAST(NULL AS STRING)                                         AS apply_remark,  -- 激活申请备注：此源表无此字段，置空
    CAST(NULL AS STRING)                                         AS audit_remark,  -- 激活审核备注：此源表无此字段，置空
    remark,                                                                       -- 交易备注
    CAST(operator_id AS BIGINT)                                  AS operator_id,  -- 操作员 / 审核人ID
    FROM_UNIXTIME(add_time)                                      AS trade_time,   -- 交易 / 申请时间
    FROM_UNIXTIME(update_time)                                   AS update_time,  -- 更新时间
    CAST(NULL AS STRING)                                         AS related_trade_no,  -- 退款对应的原消费流水号：此源表无此字段，置空
    CAST(NULL AS BIGINT)                                         AS counterparty_member_id,  -- 转账接收方用户ID（消费时的收款方）：此源表无此字段，置空
    CAST(NULL AS BIGINT)                                         AS wrist_id,     -- 腕带ID：此源表无此字段，置空
    CAST(NULL AS BIGINT)                                         AS site_id,      -- 站点ID：此源表无此字段，置空
    CAST(NULL AS BIGINT)                                         AS sub_merchant_id,  -- 子商户ID：此源表无此字段，置空
    CAST(NULL AS INT)                                            AS pay_type,     -- 支付方式：此源表无此字段，置空
    CAST(NULL AS INT)                                            AS channel,      -- 操作渠道：此源表无此字段，置空
    CAST(NULL AS DECIMAL(18,6))                                  AS principal_amt,  -- 卡本金发生额（元）：此源表无此字段，置空
    CAST(NULL AS DECIMAL(18,6))                                  AS bonus_amt,    -- 卡奖励金发生额（元）：此源表无此字段，置空
    CAST(NULL AS DECIMAL(18,6))                                  AS principal_balance_amt,  -- 交易后卡本金余额（元）：此源表无此字段，置空
    CAST(NULL AS DECIMAL(18,6))                                  AS bonus_balance_amt,  -- 交易后卡奖励金余额（元）：此源表无此字段，置空
    CAST(NULL AS INT)                                            AS pay_status,   -- 消费支付状态：此源表无此字段，置空
    CAST(NULL AS INT)                                            AS refund_status,  -- 退款状态：此源表无此字段，置空
    CAST(NULL AS INT)                                            AS order_pay_mode,  -- 订单支付方式（关联订单）：此源表无此字段，置空
    CAST(NULL AS INT)                                            AS prepaid_dup_flag,  -- 卡消费是否与预存卡充值：此源表无此字段，置空
    DATE_FORMAT(CURRENT_TIMESTAMP(), 'yyyy-MM-dd HH:mm:ss') AS etl_time           -- ETL 加载时间
FROM (
        SELECT a.*, tk.t_scenic_id
        FROM ods.ods_ord_annual_card_trade_di a                                   -- 主表「年卡卡交易」
        LEFT JOIN (SELECT ticket_id, MAX(scenic_id) AS t_scenic_id FROM dim.dim_prd_ticket_df GROUP BY ticket_id) tk  -- 关联「票维度」按键聚合｜票 → 景区
          ON tk.ticket_id = a.ticket_id                                           -- 按 ticket_id 关联
        WHERE a.travel_date = '${bizdate}'                                        -- 只取当日分区
    ) t
UNION ALL
-- (2) ods_ord_annual_card_active_apply_df
SELECT
    'ACTIVE_APPLY'                                               AS trade_source,  -- 来源
    CAST(id AS BIGINT)                                           AS trade_id,     -- 记录ID（与来源联合唯一）
    'ANNUAL'                                                     AS card_kind,    -- 卡种
    CAST(id AS STRING)                                           AS trade_no,     -- 交易订单号（激活申请为申请ID）
    CAST(NULL AS STRING)                                         AS order_no,     -- 平台订单号（售卡 / 续费订单）：此源表无此字段，置空
    CAST(annual_id AS BIGINT)                                    AS card_id,      -- 年卡ID
    CAST(NULL AS BIGINT)                                         AS card_product_id,  -- 年卡产品ID：此源表无此字段，置空
    CAST(NULL AS STRING)                                         AS card_package_name,  -- 卡套餐名称：此源表无此字段，置空
    'ACTIVE_APPLY'                                               AS trade_type,   -- 交易类型
    CAST(tid AS BIGINT)                                          AS ticket_id,    -- 票ID
    CAST(t_scenic_id AS BIGINT)                                  AS scenic_id,    -- 景区ID
    CAST(sid AS BIGINT)                                          AS supplier_id,  -- 供应商ID（租户ID）
    CAST(NULL AS BIGINT)                                         AS member_id,    -- 持卡会员ID：此源表无此字段，置空
    CAST(NULL AS INT)                                            AS pay_way,      -- 支付方式：此源表无此字段，置空
    CAST(NULL AS INT)                                            AS trade_channel,  -- 交易来源：此源表无此字段，置空
    CAST(NULL AS BIGINT)                                         AS trade_qty,    -- 数量：此源表无此字段，置空
    CAST(NULL AS DECIMAL(18,6))                                  AS trade_amt,    -- 支付金额（元）：此源表无此字段，置空
    CAST(NULL AS STRING)                                         AS card_no_mask,  -- 实体卡号（ODS 已脱敏）：此源表无此字段，置空
    CAST(NULL AS STRING)                                         AS virtual_no,   -- 虚拟卡号：此源表无此字段，置空
    CAST(NULL AS STRING)                                         AS physics_no,   -- 物理卡号：此源表无此字段，置空
    CAST(state AS INT)                                           AS audit_status,  -- 激活申请审核状态
    apply_remark,                                                                 -- 激活申请备注
    audit_remark,                                                                 -- 激活审核备注
    CAST(NULL AS STRING)                                         AS remark,       -- 交易备注：此源表无此字段，置空
    CAST(op_id AS BIGINT)                                        AS operator_id,  -- 操作员 / 审核人ID
    create_time                                                  AS trade_time,   -- 交易 / 申请时间
    update_time,                                                                  -- 更新时间
    CAST(NULL AS STRING)                                         AS related_trade_no,  -- 退款对应的原消费流水号：此源表无此字段，置空
    CAST(NULL AS BIGINT)                                         AS counterparty_member_id,  -- 转账接收方用户ID（消费时的收款方）：此源表无此字段，置空
    CAST(NULL AS BIGINT)                                         AS wrist_id,     -- 腕带ID：此源表无此字段，置空
    CAST(NULL AS BIGINT)                                         AS site_id,      -- 站点ID：此源表无此字段，置空
    CAST(NULL AS BIGINT)                                         AS sub_merchant_id,  -- 子商户ID：此源表无此字段，置空
    CAST(NULL AS INT)                                            AS pay_type,     -- 支付方式：此源表无此字段，置空
    CAST(NULL AS INT)                                            AS channel,      -- 操作渠道：此源表无此字段，置空
    CAST(NULL AS DECIMAL(18,6))                                  AS principal_amt,  -- 卡本金发生额（元）：此源表无此字段，置空
    CAST(NULL AS DECIMAL(18,6))                                  AS bonus_amt,    -- 卡奖励金发生额（元）：此源表无此字段，置空
    CAST(NULL AS DECIMAL(18,6))                                  AS principal_balance_amt,  -- 交易后卡本金余额（元）：此源表无此字段，置空
    CAST(NULL AS DECIMAL(18,6))                                  AS bonus_balance_amt,  -- 交易后卡奖励金余额（元）：此源表无此字段，置空
    CAST(NULL AS INT)                                            AS pay_status,   -- 消费支付状态：此源表无此字段，置空
    CAST(NULL AS INT)                                            AS refund_status,  -- 退款状态：此源表无此字段，置空
    CAST(NULL AS INT)                                            AS order_pay_mode,  -- 订单支付方式（关联订单）：此源表无此字段，置空
    CAST(NULL AS INT)                                            AS prepaid_dup_flag,  -- 卡消费是否与预存卡充值：此源表无此字段，置空
    DATE_FORMAT(CURRENT_TIMESTAMP(), 'yyyy-MM-dd HH:mm:ss') AS etl_time           -- ETL 加载时间
FROM (
        SELECT a.*, tk.t_scenic_id
        FROM ods.ods_ord_annual_card_active_apply_df a                            -- 主表「年卡卡激活申请」
        LEFT JOIN (SELECT ticket_id, MAX(scenic_id) AS t_scenic_id FROM dim.dim_prd_ticket_df GROUP BY ticket_id) tk  -- 关联「票维度」按键聚合｜票 → 景区
          ON tk.ticket_id = a.tid                                                 -- 按 tid→ticket_id 关联
        WHERE a.travel_date = '${bizdate}'                                        -- 只取当日分区｜全量快照取当日申请
          AND REGEXP_REPLACE(SUBSTR(a.create_time, 1, 10), '-', '') = '${bizdate}'
    ) t
UNION ALL
-- (3) ods_ord_allinone_card_trades_di
SELECT
    'CARD_OP'                                                    AS trade_source,  -- 来源
    CAST(id AS BIGINT)                                           AS trade_id,     -- 记录ID（与来源联合唯一）
    'ALLINONE'                                                   AS card_kind,    -- 卡种
    ordernum                                                     AS trade_no,     -- 交易订单号（激活申请为申请ID）
    CAST(NULL AS STRING)                                         AS order_no,     -- 平台订单号（售卡 / 续费订单）：此源表无此字段，置空
    CAST(aio_card_id AS BIGINT)                                  AS card_id,      -- 年卡ID
    CAST(NULL AS BIGINT)                                         AS card_product_id,  -- 年卡产品ID：此源表无此字段，置空
    CAST(NULL AS STRING)                                         AS card_package_name,  -- 卡套餐名称：此源表无此字段，置空
    CAST(operation_type AS STRING)                               AS trade_type,   -- 交易类型
    CAST(o_ticket_id AS BIGINT)                                  AS ticket_id,    -- 票ID
    CAST(o_scenic_id AS BIGINT)                                  AS scenic_id,    -- 景区ID
    CAST(sid AS BIGINT)                                          AS supplier_id,  -- 供应商ID（租户ID）
    CAST(member_id AS BIGINT)                                    AS member_id,    -- 持卡会员ID
    CAST(NULL AS INT)                                            AS pay_way,      -- 支付方式：此源表无此字段，置空
    CAST(NULL AS INT)                                            AS trade_channel,  -- 交易来源：此源表无此字段，置空
    CAST(NULL AS BIGINT)                                         AS trade_qty,    -- 数量：此源表无此字段，置空
    CAST(money AS DECIMAL(18,6)) / 100                           AS trade_amt,    -- 支付金额（元）
    card_no                                                      AS card_no_mask,  -- 实体卡号（ODS 已脱敏）
    CAST(NULL AS STRING)                                         AS virtual_no,   -- 虚拟卡号：此源表无此字段，置空
    CAST(NULL AS STRING)                                         AS physics_no,   -- 物理卡号：此源表无此字段，置空
    CAST(NULL AS INT)                                            AS audit_status,  -- 激活申请审核状态：此源表无此字段，置空
    CAST(NULL AS STRING)                                         AS apply_remark,  -- 激活申请备注：此源表无此字段，置空
    CAST(NULL AS STRING)                                         AS audit_remark,  -- 激活审核备注：此源表无此字段，置空
    CAST(NULL AS STRING)                                         AS remark,       -- 交易备注：此源表无此字段，置空
    CAST(operate_id AS BIGINT)                                   AS operator_id,  -- 操作员 / 审核人ID
    FROM_UNIXTIME(create_time)                                   AS trade_time,   -- 交易 / 申请时间
    CAST(NULL AS STRING)                                         AS update_time,  -- 更新时间：此源表无此字段，置空
    CAST(NULL AS STRING)                                         AS related_trade_no,  -- 退款对应的原消费流水号：此源表无此字段，置空
    CAST(NULL AS BIGINT)                                         AS counterparty_member_id,  -- 转账接收方用户ID（消费时的收款方）：此源表无此字段，置空
    CAST(wrist_id AS BIGINT)                                     AS wrist_id,     -- 腕带ID
    CAST(site_id AS BIGINT)                                      AS site_id,      -- 站点ID
    CAST(sub_merchant_id AS BIGINT)                              AS sub_merchant_id,  -- 子商户ID
    CAST(pay_type AS INT)                                        AS pay_type,     -- 支付方式
    CAST(channel AS INT)                                         AS channel,      -- 操作渠道
    CAST(physical_principal AS DECIMAL(18,6)) / 100              AS principal_amt,  -- 卡本金发生额（元）
    CAST(physical_bonus AS DECIMAL(18,6)) / 100                  AS bonus_amt,    -- 卡奖励金发生额（元）
    CAST(physical_principal_balance AS DECIMAL(18,6)) / 100      AS principal_balance_amt,  -- 交易后卡本金余额（元）
    CAST(physical_bonus_balance AS DECIMAL(18,6)) / 100          AS bonus_balance_amt,  -- 交易后卡奖励金余额（元）
    CAST(NULL AS INT)                                            AS pay_status,   -- 消费支付状态：此源表无此字段，置空
    CAST(NULL AS INT)                                            AS refund_status,  -- 退款状态：此源表无此字段，置空
    CAST(o_pay_mode AS INT)                                      AS order_pay_mode,  -- 订单支付方式（关联订单）
    0                                                            AS prepaid_dup_flag,  -- 卡消费是否与预存卡充值：此源表无此字段，置空
    DATE_FORMAT(CURRENT_TIMESTAMP(), 'yyyy-MM-dd HH:mm:ss') AS etl_time           -- ETL 加载时间
FROM (
        SELECT a.*, o.*
        FROM ods.ods_ord_allinone_card_trades_di a                                -- 主表「allinone卡交易（待确认）」
        LEFT JOIN (SELECT order_no, MAX(scenic_id) AS o_scenic_id, MAX(ticket_id) AS o_ticket_id, MAX(pay_mode) AS o_pay_mode
                   FROM dwd.dwd_ord_order_di
                   WHERE travel_date >= DATE_FORMAT(DATE_SUB(TO_DATE('${bizdate}', 'yyyyMMdd'), 732), 'yyyyMMdd')  -- 近 2 年订单（同旧缓存表）
                   GROUP BY order_no) o ON o.order_no = a.ordernum                -- 按粒度键汇总
        WHERE a.travel_date = '${bizdate}'                                        -- 只取当日分区
    ) t
UNION ALL
-- (4) ods_fin_card_order_journal_di
SELECT
    'PAY'                                                        AS trade_source,  -- 来源
    CAST(id AS BIGINT)                                           AS trade_id,     -- 记录ID（与来源联合唯一）
    'ALLINONE'                                                   AS card_kind,    -- 卡种
    ordernum                                                     AS trade_no,     -- 交易订单号（激活申请为申请ID）
    CAST(NULL AS STRING)                                         AS order_no,     -- 平台订单号（售卡 / 续费订单）：此源表无此字段，置空
    CAST(NULL AS BIGINT)                                         AS card_id,      -- 年卡ID：此源表无此字段，置空
    CAST(NULL AS BIGINT)                                         AS card_product_id,  -- 年卡产品ID：此源表无此字段，置空
    CAST(NULL AS STRING)                                         AS card_package_name,  -- 卡套餐名称：此源表无此字段，置空
    'CONSUME'                                                    AS trade_type,   -- 交易类型
    CAST(o_ticket_id AS BIGINT)                                  AS ticket_id,    -- 票ID
    CAST(o_scenic_id AS BIGINT)                                  AS scenic_id,    -- 景区ID
    CAST(sid AS BIGINT)                                          AS supplier_id,  -- 供应商ID（租户ID）
    CAST(member_id AS BIGINT)                                    AS member_id,    -- 持卡会员ID
    CAST(NULL AS INT)                                            AS pay_way,      -- 支付方式：此源表无此字段，置空
    CAST(NULL AS INT)                                            AS trade_channel,  -- 交易来源：此源表无此字段，置空
    CAST(NULL AS BIGINT)                                         AS trade_qty,    -- 数量：此源表无此字段，置空
    CAST(money AS DECIMAL(18,6)) / 100                           AS trade_amt,    -- 支付金额（元）
    CAST(NULL AS STRING)                                         AS card_no_mask,  -- 实体卡号（ODS 已脱敏）：此源表无此字段，置空
    CAST(NULL AS STRING)                                         AS virtual_no,   -- 虚拟卡号：此源表无此字段，置空
    CAST(NULL AS STRING)                                         AS physics_no,   -- 物理卡号：此源表无此字段，置空
    CAST(NULL AS INT)                                            AS audit_status,  -- 激活申请审核状态：此源表无此字段，置空
    CAST(NULL AS STRING)                                         AS apply_remark,  -- 激活申请备注：此源表无此字段，置空
    CAST(NULL AS STRING)                                         AS audit_remark,  -- 激活审核备注：此源表无此字段，置空
    CAST(NULL AS STRING)                                         AS remark,       -- 交易备注：此源表无此字段，置空
    CAST(operate_id AS BIGINT)                                   AS operator_id,  -- 操作员 / 审核人ID
    FROM_UNIXTIME(create_time)                                   AS trade_time,   -- 交易 / 申请时间
    CAST(NULL AS STRING)                                         AS update_time,  -- 更新时间：此源表无此字段，置空
    CAST(NULL AS STRING)                                         AS related_trade_no,  -- 退款对应的原消费流水号：此源表无此字段，置空
    CAST(order_member_id AS BIGINT)                              AS counterparty_member_id,  -- 转账接收方用户ID（消费时的收款方）
    CAST(NULL AS BIGINT)                                         AS wrist_id,     -- 腕带ID：此源表无此字段，置空
    CAST(NULL AS BIGINT)                                         AS site_id,      -- 站点ID：此源表无此字段，置空
    CAST(NULL AS BIGINT)                                         AS sub_merchant_id,  -- 子商户ID：此源表无此字段，置空
    CAST(NULL AS INT)                                            AS pay_type,     -- 支付方式：此源表无此字段，置空
    CAST(NULL AS INT)                                            AS channel,      -- 操作渠道：此源表无此字段，置空
    CAST(balance_pay_money AS DECIMAL(18,6)) / 100               AS principal_amt,  -- 卡本金发生额（元）
    CAST(award_pay_money AS DECIMAL(18,6)) / 100                 AS bonus_amt,    -- 卡奖励金发生额（元）
    CAST(NULL AS DECIMAL(18,6))                                  AS principal_balance_amt,  -- 交易后卡本金余额（元）：此源表无此字段，置空
    CAST(NULL AS DECIMAL(18,6))                                  AS bonus_balance_amt,  -- 交易后卡奖励金余额（元）：此源表无此字段，置空
    CAST(pay_status AS INT)                                      AS pay_status,   -- 消费支付状态
    CAST(refund_status AS INT)                                   AS refund_status,  -- 退款状态
    CAST(o_pay_mode AS INT)                                      AS order_pay_mode,  -- 订单支付方式（关联订单）
    COALESCE(dup_flag, 0)                                        AS prepaid_dup_flag,  -- 卡消费是否与预存卡充值
    DATE_FORMAT(CURRENT_TIMESTAMP(), 'yyyy-MM-dd HH:mm:ss') AS etl_time           -- ETL 加载时间
FROM (
        SELECT a.*, o.*, d.dup_flag
        FROM (SELECT *, ROW_NUMBER() OVER (PARTITION BY id ORDER BY update_time DESC) AS rn  -- 同一主键多次变更，按 binlog 时间倒序编号
              FROM ods.ods_fin_card_order_journal_di WHERE travel_date = '${bizdate}') a
        LEFT JOIN (SELECT order_no, MAX(scenic_id) AS o_scenic_id, MAX(ticket_id) AS o_ticket_id, MAX(pay_mode) AS o_pay_mode
                   FROM dwd.dwd_ord_order_di
                   WHERE travel_date >= DATE_FORMAT(DATE_SUB(TO_DATE('${bizdate}', 'yyyyMMdd'), 732), 'yyyyMMdd')  -- 近 2 年订单（同旧缓存表）
                   GROUP BY order_no) o ON o.order_no = a.ordernum                -- 按粒度键汇总
        LEFT JOIN (SELECT DISTINCT ordernum, 1 AS dup_flag FROM ods.ods_ord_allinone_card_trades_di
                   WHERE travel_date = '${bizdate}' AND pay_type = 4 AND money > 0 AND operation_type <> 18) d  -- 只取当日分区，并按条件过滤
          ON d.ordernum = a.ordernum                                              -- 按 ordernum 关联｜预存卡支付已在卡操作里计过
        WHERE a.rn = 1                                                            -- 只保留每个主键的最新一条
    ) t
UNION ALL
-- (5) ods_fin_card_order_refund_journal_di
SELECT
    'REFUND'                                                     AS trade_source,  -- 来源
    CAST(id AS BIGINT)                                           AS trade_id,     -- 记录ID（与来源联合唯一）
    'ALLINONE'                                                   AS card_kind,    -- 卡种
    refund_order_num                                             AS trade_no,     -- 交易订单号（激活申请为申请ID）
    CAST(NULL AS STRING)                                         AS order_no,     -- 平台订单号（售卡 / 续费订单）：此源表无此字段，置空
    CAST(NULL AS BIGINT)                                         AS card_id,      -- 年卡ID：此源表无此字段，置空
    CAST(NULL AS BIGINT)                                         AS card_product_id,  -- 年卡产品ID：此源表无此字段，置空
    CAST(NULL AS STRING)                                         AS card_package_name,  -- 卡套餐名称：此源表无此字段，置空
    'REFUND'                                                     AS trade_type,   -- 交易类型
    CAST(o_ticket_id AS BIGINT)                                  AS ticket_id,    -- 票ID
    CAST(o_scenic_id AS BIGINT)                                  AS scenic_id,    -- 景区ID
    CAST(sid AS BIGINT)                                          AS supplier_id,  -- 供应商ID（租户ID）
    CAST(member_id AS BIGINT)                                    AS member_id,    -- 持卡会员ID
    CAST(NULL AS INT)                                            AS pay_way,      -- 支付方式：此源表无此字段，置空
    CAST(NULL AS INT)                                            AS trade_channel,  -- 交易来源：此源表无此字段，置空
    CAST(NULL AS BIGINT)                                         AS trade_qty,    -- 数量：此源表无此字段，置空
    -CAST(refund_money AS DECIMAL(18,6)) / 100                   AS trade_amt,    -- 支付金额（元）
    CAST(NULL AS STRING)                                         AS card_no_mask,  -- 实体卡号（ODS 已脱敏）：此源表无此字段，置空
    CAST(NULL AS STRING)                                         AS virtual_no,   -- 虚拟卡号：此源表无此字段，置空
    CAST(NULL AS STRING)                                         AS physics_no,   -- 物理卡号：此源表无此字段，置空
    CAST(NULL AS INT)                                            AS audit_status,  -- 激活申请审核状态：此源表无此字段，置空
    CAST(NULL AS STRING)                                         AS apply_remark,  -- 激活申请备注：此源表无此字段，置空
    CAST(NULL AS STRING)                                         AS audit_remark,  -- 激活审核备注：此源表无此字段，置空
    CAST(NULL AS STRING)                                         AS remark,       -- 交易备注：此源表无此字段，置空
    CAST(operate_id AS BIGINT)                                   AS operator_id,  -- 操作员 / 审核人ID
    FROM_UNIXTIME(create_time)                                   AS trade_time,   -- 交易 / 申请时间
    CAST(NULL AS STRING)                                         AS update_time,  -- 更新时间：此源表无此字段，置空
    ordernum                                                     AS related_trade_no,  -- 退款对应的原消费流水号
    CAST(NULL AS BIGINT)                                         AS counterparty_member_id,  -- 转账接收方用户ID（消费时的收款方）：此源表无此字段，置空
    CAST(NULL AS BIGINT)                                         AS wrist_id,     -- 腕带ID：此源表无此字段，置空
    CAST(NULL AS BIGINT)                                         AS site_id,      -- 站点ID：此源表无此字段，置空
    CAST(NULL AS BIGINT)                                         AS sub_merchant_id,  -- 子商户ID：此源表无此字段，置空
    CAST(NULL AS INT)                                            AS pay_type,     -- 支付方式：此源表无此字段，置空
    CAST(NULL AS INT)                                            AS channel,      -- 操作渠道：此源表无此字段，置空
    -CAST(balance_refund_money AS DECIMAL(18,6)) / 100           AS principal_amt,  -- 卡本金发生额（元）
    -CAST(award_refund_money AS DECIMAL(18,6)) / 100             AS bonus_amt,    -- 卡奖励金发生额（元）
    CAST(NULL AS DECIMAL(18,6))                                  AS principal_balance_amt,  -- 交易后卡本金余额（元）：此源表无此字段，置空
    CAST(NULL AS DECIMAL(18,6))                                  AS bonus_balance_amt,  -- 交易后卡奖励金余额（元）：此源表无此字段，置空
    CAST(NULL AS INT)                                            AS pay_status,   -- 消费支付状态：此源表无此字段，置空
    CAST(refund_status AS INT)                                   AS refund_status,  -- 退款状态
    CAST(o_pay_mode AS INT)                                      AS order_pay_mode,  -- 订单支付方式（关联订单）
    0                                                            AS prepaid_dup_flag,  -- 卡消费是否与预存卡充值：此源表无此字段，置空
    DATE_FORMAT(CURRENT_TIMESTAMP(), 'yyyy-MM-dd HH:mm:ss') AS etl_time           -- ETL 加载时间
FROM (
        SELECT a.*, o.*
        FROM ods.ods_fin_card_order_refund_journal_di a                           -- 主表「卡订单退款流水」
        LEFT JOIN (SELECT order_no, MAX(scenic_id) AS o_scenic_id, MAX(ticket_id) AS o_ticket_id, MAX(pay_mode) AS o_pay_mode
                   FROM dwd.dwd_ord_order_di
                   WHERE travel_date >= DATE_FORMAT(DATE_SUB(TO_DATE('${bizdate}', 'yyyyMMdd'), 732), 'yyyyMMdd')  -- 近 2 年订单（同旧缓存表）
                   GROUP BY order_no) o ON o.order_no = a.ordernum                -- 按粒度键汇总
        WHERE a.travel_date = '${bizdate}'                                        -- 只取当日分区
    ) t
UNION ALL
-- (6) ods_ord_park_card_order_df
SELECT
    'IC_ORDER'                                                   AS trade_source,  -- 来源
    CAST(id AS BIGINT)                                           AS trade_id,     -- 记录ID（与来源联合唯一）
    'ALLINONE'                                                   AS card_kind,    -- 卡种
    ordernum                                                     AS trade_no,     -- 交易订单号（激活申请为申请ID）
    CAST(NULL AS STRING)                                         AS order_no,     -- 平台订单号（售卡 / 续费订单）：此源表无此字段，置空
    CAST(card_id AS BIGINT)                                      AS card_id,      -- 年卡ID
    CAST(NULL AS BIGINT)                                         AS card_product_id,  -- 年卡产品ID：此源表无此字段，置空
    CAST(NULL AS STRING)                                         AS card_package_name,  -- 卡套餐名称：此源表无此字段，置空
    'IC_CARD_BUY'                                                AS trade_type,   -- 交易类型
    CAST(NULL AS BIGINT)                                         AS ticket_id,    -- 票ID：此源表无此字段，置空
    CAST(NULL AS BIGINT)                                         AS scenic_id,    -- 景区ID：此源表无此字段，置空
    CAST(sid AS BIGINT)                                          AS supplier_id,  -- 供应商ID（租户ID）
    CAST(member_id AS BIGINT)                                    AS member_id,    -- 持卡会员ID
    CAST(NULL AS INT)                                            AS pay_way,      -- 支付方式：此源表无此字段，置空
    CAST(NULL AS INT)                                            AS trade_channel,  -- 交易来源：此源表无此字段，置空
    CAST(NULL AS BIGINT)                                         AS trade_qty,    -- 数量：此源表无此字段，置空
    CAST(money AS DECIMAL(18,6)) / 100                           AS trade_amt,    -- 支付金额（元）
    CAST(NULL AS STRING)                                         AS card_no_mask,  -- 实体卡号（ODS 已脱敏）：此源表无此字段，置空
    CAST(NULL AS STRING)                                         AS virtual_no,   -- 虚拟卡号：此源表无此字段，置空
    CAST(NULL AS STRING)                                         AS physics_no,   -- 物理卡号：此源表无此字段，置空
    CAST(NULL AS INT)                                            AS audit_status,  -- 激活申请审核状态：此源表无此字段，置空
    CAST(NULL AS STRING)                                         AS apply_remark,  -- 激活申请备注：此源表无此字段，置空
    CAST(NULL AS STRING)                                         AS audit_remark,  -- 激活审核备注：此源表无此字段，置空
    CAST(NULL AS STRING)                                         AS remark,       -- 交易备注：此源表无此字段，置空
    CAST(op_id AS BIGINT)                                        AS operator_id,  -- 操作员 / 审核人ID
    FROM_UNIXTIME(order_time)                                    AS trade_time,   -- 交易 / 申请时间
    CAST(NULL AS STRING)                                         AS update_time,  -- 更新时间：此源表无此字段，置空
    CAST(NULL AS STRING)                                         AS related_trade_no,  -- 退款对应的原消费流水号：此源表无此字段，置空
    CAST(NULL AS BIGINT)                                         AS counterparty_member_id,  -- 转账接收方用户ID（消费时的收款方）：此源表无此字段，置空
    CAST(NULL AS BIGINT)                                         AS wrist_id,     -- 腕带ID：此源表无此字段，置空
    CAST(NULL AS BIGINT)                                         AS site_id,      -- 站点ID：此源表无此字段，置空
    CAST(NULL AS BIGINT)                                         AS sub_merchant_id,  -- 子商户ID：此源表无此字段，置空
    CAST(NULL AS INT)                                            AS pay_type,     -- 支付方式：此源表无此字段，置空
    CAST(NULL AS INT)                                            AS channel,      -- 操作渠道：此源表无此字段，置空
    CAST(NULL AS DECIMAL(18,6))                                  AS principal_amt,  -- 卡本金发生额（元）：此源表无此字段，置空
    CAST(NULL AS DECIMAL(18,6))                                  AS bonus_amt,    -- 卡奖励金发生额（元）：此源表无此字段，置空
    CAST(NULL AS DECIMAL(18,6))                                  AS principal_balance_amt,  -- 交易后卡本金余额（元）：此源表无此字段，置空
    CAST(NULL AS DECIMAL(18,6))                                  AS bonus_balance_amt,  -- 交易后卡奖励金余额（元）：此源表无此字段，置空
    CAST(NULL AS INT)                                            AS pay_status,   -- 消费支付状态：此源表无此字段，置空
    CAST(NULL AS INT)                                            AS refund_status,  -- 退款状态：此源表无此字段，置空
    CAST(NULL AS INT)                                            AS order_pay_mode,  -- 订单支付方式（关联订单）：此源表无此字段，置空
    0                                                            AS prepaid_dup_flag,  -- 卡消费是否与预存卡充值：此源表无此字段，置空
    DATE_FORMAT(CURRENT_TIMESTAMP(), 'yyyy-MM-dd HH:mm:ss') AS etl_time           -- ETL 加载时间
FROM ods.ods_ord_park_card_order_df
WHERE travel_date = '${bizdate}'                                                  -- 只取当日分区
  AND FROM_UNIXTIME(order_time, 'yyyyMMdd') = '${bizdate}'                        -- 全量快照取当日事件
