-- dws.dws_ord_tenant_sku_channel_trade_di  商户×SKU×渠道 交易日汇总
-- 粒度：travel_date × seller_tenant_id × sku_id × channel_id × app_ref_code × operator_type
-- 来源：dwd_ord_order_group_di + dws_ord_tenant_order_di
-- 生成方式：Spark SQL / Hive；字段 23 个：直接翻译 5 · 规则翻译 17 · 待确认 1
-- 多来源：每个来源先按粒度键预聚合，UNION ALL 后再汇总
-- 标「待确认」的字段：加工说明是业务描述，这里给出近似写法，上线前需人工核对
-- 补 0 / 补空列：多来源 UNION ALL 时，某来源不产出的指标补 0 或空，外层按粒度 SUM 后即为各来源之和，不影响结果

WITH
src_order_group AS (                                    -- 来源「聚合单明细」按粒度键预聚合
  SELECT
    seller_tenant_id AS seller_tenant_id,               -- 卖家租户ID
    CAST(NULL AS BIGINT) AS sku_id ,                    -- 待确认：来源无此粒度键，补空
    channel_id AS channel_id,                           -- 入口渠道ID
    app_ref_code AS app_ref_code,                       -- 对接端引用
    operator_type AS operator_type,                     -- 操作人类型
    COUNT(DISTINCT order_group_no) AS order_group_qty,  -- 下单聚合单数
    NULL AS order_qty,                                  -- 下单子单数：此来源不产出，补空
    NULL AS order_ticket_qty,                           -- 下单票数：此来源不产出，补空
    NULL AS order_amt,                                  -- 下单金额：此来源不产出，补空
    NULL AS pay_order_qty,                              -- 支付子单数：此来源不产出，补空
    NULL AS pay_ticket_qty,                             -- 支付票数：此来源不产出，补空
    NULL AS pay_amt,                                    -- 支付金额（GMV）：此来源不产出，补空
    CAST(NULL AS BINARY) AS pay_buyer_bitmap,           -- 支付买家数去重位图：此来源不产出，补空
    NULL AS cancel_order_qty,                           -- 取消子单数：此来源不产出，补空
    NULL AS cancel_amt,                                 -- 取消金额：此来源不产出，补空
    NULL AS staff_order_qty,                            -- 员工代下单数：此来源不产出，补空
    NULL AS combo_order_qty,                            -- 套票主单数：此来源不产出，补空
    COUNT(DISTINCT CASE WHEN pay_status='PAID' THEN order_group_no END) AS pay_order_group_qty,  -- 支付聚合单数
    NULL AS cost_amt,                                   -- 成本金额：此来源不产出，补空
    NULL AS pay_minute_qty,                             -- 下单到支付总时长：此来源不产出，补空
    NULL AS timeout_cancel_order_qty,                   -- 超时取消子单数：此来源不产出，补空
    NULL AS advance_book_day_qty                        -- 提前预订天数合计：此来源不产出，补空
  FROM dwd.dwd_ord_order_group_di s                     -- 来源表「聚合单明细」
  WHERE s.travel_date = '${bizdate}'                    -- 只取当日分区
  GROUP BY seller_tenant_id, channel_id, app_ref_code, operator_type  -- 按粒度键汇总
),
src_tenant_order AS (                                   -- 来源「商户×子单 交易日汇总」按粒度键预聚合
  SELECT
    seller_tenant_id AS seller_tenant_id,               -- 卖家租户ID
    sku_id AS sku_id,                                   -- SKU ID
    channel_id AS channel_id,                           -- 入口渠道ID
    app_ref_code AS app_ref_code,                       -- 对接端引用
    operator_type AS operator_type,                     -- 操作人类型
    NULL AS order_group_qty,                            -- 下单聚合单数：此来源不产出，补空
    SUM(order_qty) AS order_qty,                        -- 下单子单数
    SUM(order_ticket_qty) AS order_ticket_qty,          -- 下单票数
    SUM(order_amt) AS order_amt,                        -- 下单金额
    SUM(pay_order_qty) AS pay_order_qty,                -- 支付子单数
    SUM(pay_ticket_qty) AS pay_ticket_qty,              -- 支付票数
    SUM(pay_amt) AS pay_amt,                            -- 支付金额（GMV）
    BITMAP_UNION(pay_buyer_bitmap) AS pay_buyer_bitmap,  -- 支付买家数去重位图
    SUM(cancel_order_qty) AS cancel_order_qty,          -- 取消子单数
    SUM(cancel_amt) AS cancel_amt,                      -- 取消金额
    SUM(staff_order_qty) AS staff_order_qty,            -- 员工代下单数
    SUM(combo_order_qty) AS combo_order_qty,            -- 套票主单数
    NULL AS pay_order_group_qty,                        -- 支付聚合单数：此来源不产出，补空
    SUM(cost_amt) AS cost_amt,                          -- 成本金额
    SUM(pay_minute_qty) AS pay_minute_qty,              -- 下单到支付总时长
    SUM(timeout_cancel_order_qty) AS timeout_cancel_order_qty,  -- 超时取消子单数
    SUM(advance_book_day_qty) AS advance_book_day_qty   -- 提前预订天数合计
  FROM dws.dws_ord_tenant_order_di s                    -- 来源表「商户×子单 交易日汇总」
  WHERE s.travel_date = '${bizdate}'                    -- 只取当日分区
  GROUP BY seller_tenant_id, sku_id, channel_id, app_ref_code, operator_type  -- 按粒度键汇总
),
all_src AS (                                            -- 各来源字段已对齐，UNION ALL 合并（比多表 FULL JOIN 少 shuffle）
  SELECT * FROM src_order_group
  UNION ALL
  SELECT * FROM src_tenant_order
)
INSERT OVERWRITE TABLE dws.dws_ord_tenant_sku_channel_trade_di PARTITION (travel_date = '${bizdate}')  -- 写入当日分区
SELECT
  u.seller_tenant_id,                                   -- 卖家租户ID
  u.sku_id,                                             -- SKU ID
  u.channel_id,                                         -- 入口渠道ID
  u.app_ref_code,                                       -- 对接端引用
  u.operator_type,                                      -- 操作人类型
  SUM(u.order_group_qty) AS order_group_qty,            -- 下单聚合单数
  SUM(u.order_qty) AS order_qty,                        -- 下单子单数
  SUM(u.order_ticket_qty) AS order_ticket_qty,          -- 下单票数
  SUM(u.order_amt) AS order_amt,                        -- 下单金额
  SUM(u.pay_order_qty) AS pay_order_qty,                -- 支付子单数
  SUM(u.pay_ticket_qty) AS pay_ticket_qty,              -- 支付票数
  SUM(u.pay_amt) AS pay_amt,                            -- 支付金额（GMV）
  BITMAP_COUNT(BITMAP_UNION(u.pay_buyer_bitmap)) AS pay_buyer_qty,  -- 支付买家数
  BITMAP_UNION(u.pay_buyer_bitmap) AS pay_buyer_bitmap,  -- 支付买家数去重位图
  SUM(u.cancel_order_qty) AS cancel_order_qty,          -- 取消子单数
  SUM(u.cancel_amt) AS cancel_amt,                      -- 取消金额
  SUM(u.staff_order_qty) AS staff_order_qty,            -- 员工代下单数
  SUM(u.combo_order_qty) AS combo_order_qty,            -- 套票主单数
  SUM(u.pay_order_group_qty) AS pay_order_group_qty,    -- 支付聚合单数
  SUM(u.cost_amt) AS cost_amt,                          -- 成本金额
  SUM(u.pay_minute_qty) AS pay_minute_qty,              -- 下单到支付总时长
  SUM(u.timeout_cancel_order_qty) AS timeout_cancel_order_qty,  -- 超时取消子单数
  SUM(u.advance_book_day_qty) AS advance_book_day_qty,  -- 提前预订天数合计
  CURRENT_TIMESTAMP() AS etl_time                       -- ETL 加载时间
FROM all_src u
GROUP BY u.seller_tenant_id, u.sku_id, u.channel_id, u.app_ref_code, u.operator_type;  -- 按粒度键汇总
