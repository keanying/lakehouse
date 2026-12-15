-- dwd.dwd_ord_order_group_di  聚合单明细
-- 粒度：1行=1个聚合单（order_group_no）
-- 来源：ods_ord_order_group_di
-- 生成方式：Spark SQL / Hive；字段 29 个：直接翻译 25 · 规则翻译 4 · 待确认 0
-- 主表增量先去重再关联；每个 WITH 逻辑块只取用到的列并先过滤分区；小维表广播关联

WITH   -- WITH
order_group_rn AS (                                                             -- 「聚合单」当日增量，同一主键按 binlog 时间倒序编号
  SELECT app_id, app_ref, buyer_customer_id, buyer_id, buyer_type, channel_id, contact_id_number,   -- 对接端标识、对接端自定义子标识（app_id对应）、买家游客ID、付款方ID、付款方类型、入口渠道ID、联系人证件号（脱敏）
         contact_id_type, contact_name, contact_phone, create_time, currency, id, operator_id,   -- 联系人证件类型、联系人姓名、联系人手机（脱敏）、创建时间、币种、主键ID、操作人ID
         operator_tenant_id, operator_type, order_group_no, pay_status, pay_timeout_at, seller_tenant_id,   -- 操作人所属租户ID、操作人类型、归属聚合单号、支付状态、支付超时截止时间、卖家租户ID
         tenant_id, total_amount, update_time, binlog_op_type,   -- 租户ID、总金额（分）、更新时间、变更类型
         ROW_NUMBER() OVER (PARTITION BY id ORDER BY binlog_time DESC) AS rn    -- 去重序号（1 = 最新）
  FROM ods.ods_ord_order_group_di   -- 读「聚合单」
  WHERE travel_date = '${bizdate}'                                              -- 只取当日分区
),
order_group_latest AS (                                                         -- 「聚合单」每个主键只保留最新一条，剔除已删除记录
  SELECT app_id, app_ref, buyer_customer_id, buyer_id, buyer_type, channel_id, contact_id_number,   -- 对接端标识、对接端自定义子标识（app_id对应）、买家游客ID、付款方ID、付款方类型、入口渠道ID、联系人证件号（脱敏）
         contact_id_type, contact_name, contact_phone, create_time, currency, id, operator_id,   -- 联系人证件类型、联系人姓名、联系人手机（脱敏）、创建时间、币种、主键ID、操作人ID
         operator_tenant_id, operator_type, order_group_no, pay_status, pay_timeout_at, seller_tenant_id,   -- 操作人所属租户ID、操作人类型、归属聚合单号、支付状态、支付超时截止时间、卖家租户ID
         tenant_id, total_amount, update_time   -- 租户ID、总金额（分）、更新时间
  FROM order_group_rn   -- 读上一步 order_group_rn
  WHERE rn = 1   -- 每个键只留最新一版
    AND binlog_op_type <> 'DELETE'                                              -- 剔除源库已删除的记录
),
payment_record_rn AS (                                                          -- 「支付记录」当日增量，同一主键按 binlog 时间倒序编号
  SELECT id, order_group_no, pay_time, pay_direction, pay_status, binlog_op_type,   -- 主键ID、归属聚合单号、支付时间、资金方向、支付状态、变更类型
         ROW_NUMBER() OVER (PARTITION BY id ORDER BY binlog_time DESC) AS rn    -- 去重序号（1 = 最新）
  FROM ods.ods_fin_payment_record_di   -- 读「支付记录」
  WHERE travel_date >= DATE_FORMAT(DATE_SUB(TO_DATE('${bizdate}', 'yyyyMMdd'), 400), 'yyyyMMdd')  -- 支付可能早于聚合单今天的变更，取近 400 天  -- 只取当日分区
),
payment_record_latest AS (                                                      -- 「支付记录」每个主键只保留最新一条，剔除已删除记录
  SELECT order_group_no,                                                        -- 聚合单号
         MIN(CASE WHEN pay_direction = 'INBOUND' AND pay_status IN ('PAID', 'PARTIAL_REFUNDED', 'REFUNDED') THEN pay_time END) AS first_pay_time  -- 首次支付成功时间
  FROM payment_record_rn   -- 读上一步 payment_record_rn
  WHERE rn = 1   -- 每个键只留最新一版
    AND binlog_op_type <> 'DELETE'                                              -- 剔除源库已删除的记录
      GROUP BY order_group_no                                                   -- 按粒度键汇总
),
order_rn AS (                                                                   -- 「子单」当日增量，同一主键按 binlog 时间倒序编号
  SELECT id, order_group_no, quantity, binlog_op_type,   -- 主键ID、归属聚合单号、购买数量、变更类型
         ROW_NUMBER() OVER (PARTITION BY id ORDER BY binlog_time DESC) AS rn    -- 去重序号（1 = 最新）
  FROM ods.ods_ord_order_di   -- 读「子单」
  WHERE travel_date >= DATE_FORMAT(DATE_SUB(TO_DATE('${bizdate}', 'yyyyMMdd'), 400), 'yyyyMMdd')  -- 子单随聚合单创建，聚合单后续变更时需回看  -- 只取当日分区
),
order_latest AS (                                                               -- 「子单」每个主键只保留最新一条，剔除已删除记录
  SELECT order_group_no, SUM(quantity) AS order_ticket_qty                      -- 聚合单内购买票数合计
  FROM order_rn   -- 读上一步 order_rn
  WHERE rn = 1   -- 每个键只留最新一版
    AND binlog_op_type <> 'DELETE'                                              -- 剔除源库已删除的记录
      GROUP BY order_group_no                                                   -- 按粒度键汇总
),
order_count AS (                                                                -- 「子单」按 order_group_no 预聚合
  SELECT order_group_no, COUNT(order_no) AS v                                   -- 拆分 / 展开后的单个值
  FROM ods.ods_ord_order_di   -- 读「子单」
  WHERE travel_date = '${bizdate}'                                              -- 只取当日分区
  GROUP BY order_group_no                                                       -- 按粒度键汇总
),
channel_dim AS (                                                                -- 「渠道/接入端维度」当日数据，只取用到的列
  SELECT channel_id, channel_type   -- 入口渠道ID、下单渠道（维度）
  FROM dim.dim_trf_channel_df   -- 读「渠道/接入端维度」
  WHERE travel_date = '${bizdate}'                                              -- 只取当日分区
)
INSERT OVERWRITE TABLE dwd.dwd_ord_order_group_di PARTITION (travel_date = '${bizdate}')  -- 写入当日分区
SELECT  /*+ BROADCAST(channel_dim) */   -- BROADCAST 提示：小表广播到各节点，避免大表 shuffle
  order_group_latest.id                                   AS order_group_id,    -- 聚合单ID（源表主键 id）
  order_group_latest.order_group_no                       AS order_group_no,    -- 聚合单号
  order_group_latest.seller_tenant_id                     AS seller_tenant_id,  -- 卖家租户ID
  order_group_latest.channel_id                           AS channel_id,        -- 入口端ID
  order_group_latest.app_id                               AS app_code,          -- 对接端标识
  order_group_latest.app_ref                              AS app_ref_code,      -- 对接端自定义子标识（app_id对应）
  order_group_latest.operator_type                        AS operator_type,     -- 操作人类型
  order_group_latest.operator_id                          AS operator_id,       -- 操作人ID
  order_group_latest.operator_tenant_id                   AS operator_tenant_id,  -- 操作人所属租户ID
  order_group_latest.buyer_type                           AS buyer_type,        -- 付款方类型
  order_group_latest.buyer_id                             AS buyer_id,          -- 付款方ID
  order_group_latest.buyer_customer_id                    AS buyer_customer_id,  -- C端筛选冗余
  CONCAT(SUBSTR(order_group_latest.contact_name, 1, 1), '**') AS contact_name_mask,  -- 联系人姓名掩码（只留姓；明文不入仓）
  SHA2(TRIM(order_group_latest.contact_phone), 256) AS contact_phone_hash,      -- 联系人手机号哈希（SHA-256；明文不入仓）
  order_group_latest.contact_id_type                      AS contact_cert_type,  -- 联系人证件类型
  SHA2(UPPER(TRIM(order_group_latest.contact_id_number)), 256) AS contact_cert_hash,  -- 联系人证件号哈希（SHA-256；明文不入仓）
  ROUND(order_group_latest.total_amount / 100, 2)         AS total_amt,         -- 总金额（元）
  order_group_latest.currency                             AS currency_code,     -- 币种
  order_group_latest.pay_status                           AS pay_status,        -- 支付状态
  order_group_latest.pay_timeout_at                       AS pay_timeout_time,  -- 支付超时截止时间
  order_group_latest.tenant_id                            AS tenant_id,         -- 租户ID
  order_group_latest.create_time                          AS create_time,       -- 创建时间
  order_group_latest.update_time                          AS update_time,       -- 更新时间
  DATE_FORMAT(order_group_latest.create_time, 'yyyyMMdd') AS order_date,        -- 下单日期
  payment_record_latest.first_pay_time AS first_pay_time,                       -- 首次支付成功时间｜口径：近 400 天支付记录中，收款（INBOUND）且已支付的最早支付时间
  order_latest.order_ticket_qty AS order_ticket_qty,                            -- 聚合单内购买票数合计｜口径：聚合单下子单购买数量合计
  COALESCE(order_count.v, 0)                              AS sub_order_qty,     -- 聚合单内子单数（套票子项单除外）
  channel_dim.channel_type                                AS channel_type,      -- 入口渠道类型
  CURRENT_TIMESTAMP()                                     AS etl_time           -- ETL 加载时间
FROM order_group_latest   -- 读上一步 order_group_latest
LEFT JOIN payment_record_latest                                                 -- 关联「支付记录」，取 首次支付成功时间
  ON payment_record_latest.order_group_no = order_group_latest.order_group_no   -- 按 order_group_no 关联
LEFT JOIN order_latest                                                          -- 关联「子单」，取 聚合单内购买票数合计
  ON order_latest.order_group_no = order_group_latest.order_group_no            -- 按 order_group_no 关联
LEFT JOIN order_count                                                           -- 关联「子单」，取 聚合单内子单数（套票子项单除外）
  ON order_count.order_group_no = order_group_latest.order_group_no             -- 按 order_group_no 关联
LEFT JOIN channel_dim                                                           -- 关联「渠道/接入端维度」，取 入口渠道类型
  ON channel_dim.channel_id = order_group_latest.channel_id;                    -- 按 channel_id 关联
