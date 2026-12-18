-- dwd.dwd_fin_payment_r_di  实时支付明细
-- 粒度：1行=1条支付记录（payment_no）
-- 来源：ods_fin_payment_record_r_di + dim_fin_account_df
-- 生成方式：Flink SQL（CDC 源表 → StarRocks 主键模型表；维表 Lookup Join）；字段 30 个：直接翻译 26 · 规则翻译 4 · 待确认 0
-- 源表 ods.*_r_di 为 Flink CDC 表（含 proc_time AS PROCTIME()），目标表在 StarRocks catalog 中

INSERT INTO dwd.dwd_fin_payment_r_di                                              -- 写入 StarRocks 目标表
SELECT /*+ LOOKUP(
    'table'='j1',
    'retry-predicate'='lookup_miss',
    'retry-strategy'='fixed_delay',
    'fixed-delay'='2s',
    'max-attempts'='3'
),
       LOOKUP(
           'table'='j4t',
           'retry-predicate'='lookup_miss',
           'retry-strategy'='fixed_delay',
           'fixed-delay'='2s',
           'max-attempts'='3'
       ) */
  DATE_FORMAT(a.update_time, 'yyyyMMdd')                    AS travel_date,       -- 数据日期
  a.id                                                      AS payment_id,        -- 支付记录ID（源表主键 id）
  a.payment_no                                              AS payment_no,        -- 支付流水号
  a.batch_no                                                AS batch_no,          -- 批量支付单号(同批共享)
  a.item_no                                                 AS item_no,           -- 批内项号
  a.depend_on_item                                          AS depend_on_item_no,  -- 依赖项号
  a.order_group_no                                          AS order_group_no,    -- 归属聚合单号
  a.pay_direction                                           AS pay_direction_type,  -- 资金方向
  a.pay_method                                              AS pay_method_type,   -- 支付方式
  a.receive_channel                                         AS receive_channel_type,  -- 收款渠道(INBOUND-收款时填)
  ROUND(CAST(a.amount AS DECIMAL(18,6)) / 100, 6)                                  AS pay_amt,  -- 支付金额（元）
  ROUND(CAST(a.settle_amount AS DECIMAL(18,6)) / 100, 6)                           AS settle_amt,  -- 结算金额
  a.transaction_no                                          AS transaction_no,    -- 渠道流水号
  a.payer_account_no                                        AS payer_account_no,  -- 付款方账户
  a.payee_account_no                                        AS payee_account_no,  -- 收款方账户
  a.ticket_no                                               AS ticket_no,         -- 关联票号(用于关联冻结记录)
  a.external_frozen                                         AS external_frozen_type,  -- 是否外部渠道冻结
  a.pay_time                                                AS pay_time,          -- 支付时间
  a.pay_status                                              AS pay_status,        -- 支付状态
  a.tenant_id                                               AS tenant_id,         -- 租户ID（分库维度）
  a.create_time                                             AS create_time,       -- 创建时间
  a.update_time                                             AS update_time,       -- 更新时间
  j1.seller_tenant_id                                       AS seller_tenant_id,  -- 卖家租户ID
  j2.subject_id                                             AS payer_tenant_id,   -- 付款方租户ID
  j3.subject_id                                             AS payee_tenant_id,   -- 收款方租户ID
  j4.sku_id                                                 AS sku_id,            -- SKU ID（按票关联）
  JSON_VALUE(a.freeze_instructions, '$[0].freezeType') AS freeze_type,            -- 冻结类型
  ROUND(CAST((a.amount - a.settle_amount) AS DECIMAL(18,6)) / 100, 6)                 AS profit_amt,  -- 本级利润（元）= 支付金额 - 结算金额
  DATE_FORMAT(a.pay_time, 'yyyyMMdd')                       AS pay_date,          -- 支付日期
  CURRENT_TIMESTAMP                                         AS event_time         -- 事件时间（binlog 时间）
FROM ods.ods_fin_payment_record_r_di a                                            -- 主表「支付记录 binlog 流」
LEFT JOIN pft_order.t_order_group FOR SYSTEM_TIME AS OF a.proc_time AS j1         -- 关联「业务库 t_order_group」，取 卖家租户ID｜聚合单：卖家、入口渠道（业务库只读从库 JDBC 维表，缓存 10 分钟；刚下的单主从延迟查不到时重试）
  ON j1.order_group_no = a.order_group_no                                         -- 按 order_group_no 关联
LEFT JOIN dim.dim_fin_account_df FOR SYSTEM_TIME AS OF a.proc_time AS j2          -- 关联「账户维度」，取 付款方租户ID
  ON j2.account_no = a.payer_account_no                                           -- 按 payer_account_no→account_no 关联
LEFT JOIN dim.dim_fin_account_df FOR SYSTEM_TIME AS OF a.proc_time AS j3          -- 关联「账户维度」，取 收款方租户ID
  ON j3.account_no = a.payee_account_no                                           -- 按 payee_account_no→account_no 关联
LEFT JOIN pft_order.t_ticket FOR SYSTEM_TIME AS OF a.proc_time AS j4t             -- 关联「业务库 t_ticket」｜票 → 子单号（业务库只读从库 JDBC 维表，缓存 10 分钟；刚下的单主从延迟查不到时重试）
  ON j4t.ticket_no = a.ticket_no                                                  -- 按 ticket_no 关联
LEFT JOIN pft_order.t_order FOR SYSTEM_TIME AS OF a.proc_time AS j4               -- 关联「业务库 t_order」，取 SKU ID（按票关联）｜子单：卖家、SKU、单价、游玩日期
  ON j4.order_no = j4t.order_no;                                                  -- 按 order_no 关联
