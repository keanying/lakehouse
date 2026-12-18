-- ================================================================================================
-- dws.dws_fin_merchant_unsettled_df（StarRocks 服务副本）  预收预付在途快照
-- 依据：《3.0 通用财务报表 · 需求说明》v1.0（2026-11-24）
-- 业务规则：
--   · Hive 快照是唯一加工源；本表是 T+1 同步出的只读副本，列与 Hive 同名同义，报表服务只读本表（期初起点）
-- 性能：
--   · 报表服务按登记取一个日分区，排序键前缀走索引
-- ================================================================================================

-- ① 建表（一次性，上线前执行；StarRocks ≥ 3.3：明细模型可单独指定排序键 ORDER BY；列表达式分区写入新值时自动建分区）
--    · 日终快照的服务副本：Hive 是唯一加工源，本表只由 T+1 同步写（无实时写入）；报表服务只读登记为 READY 的一个日分区（:snap_dt）作期初起点
--    · 明细模型：整日分区覆盖，不按行更新
--    · 分区 = travel_date 日分区；保留近 62 天日快照 + 每月末，到期先摘登记、次日删分区（dim_opr_data_ready_f.sql ④ ⑤）
--    · 排序键 / 分桶 = 本方商户 → 报表：期初查询固定条件 travel_date = :snap_dt AND merchant_tenant_id = :mid AND report_code = …，只扫一个分区的一个桶
CREATE TABLE IF NOT EXISTS dws.dws_fin_merchant_unsettled_df (
    merchant_tenant_id       BIGINT          COMMENT '本方商户租户ID',
    report_code              VARCHAR(64)     COMMENT '报表：ADV_RECEIPT-预收，ADV_PAYMENT-预付',
    ticket_no                VARCHAR(64)     COMMENT '票号',
    order_no                 STRING          COMMENT '子单号',
    spu_id                   BIGINT          COMMENT '产品(SPU)ID，关联 dim_prd_spu_zip（维度：产品）',
    sku_id                   BIGINT          COMMENT 'SKU ID，关联 dim_prd_sku_zip（维度：票种）',
    channel_type             STRING          COMMENT '下单渠道（维度）：MP-小程序，OFFLINE-窗口，H5，API-OTA，PC-后台代下',
    seller_staff_id          BIGINT          COMMENT '售票员',
    sale_point_code          STRING          COMMENT '售票站点（维度）。待确认：业务库订单上暂无站点字段，补齐前统一记 UNSET（界面显示「未区分站点」）',
    payer_tenant_id          BIGINT          COMMENT '付款方（收侧维度：把钱付给本方的一方）：下级分销商为其租户ID，散客为 0',
    payer_type               STRING          COMMENT '付款方类型：DISTRIBUTOR-分销商，CUSTOMER-散客（「没有分销商、自己直接买」，不是空值）',
    payee_tenant_id          BIGINT          COMMENT '收款方（付侧维度：本方把钱付给的一方，即上级供应商）',
    payee_type               STRING          COMMENT '收款方类型：SUPPLIER-供应商，SELF-自营（自营票没有外部收款方）',
    sale_unit_price_amt      DECIMAL(18,6)   COMMENT '卖出单价（收侧维度，元）：本方这张票实际收到的金额（收侧各笔支付记录分到这张票的合计，组合支付不只取一笔）',
    buy_unit_price_amt       DECIMAL(18,6)   COMMENT '买入单价（付侧维度，元）：本方这张票付给上级的金额（各笔采购付款分到这张票的合计）',
    receive_pay_method_type  STRING          COMMENT '收款支付方式（收侧维度：下级付给本方的方式）：BALANCE-余额，WECHAT-微信，ALIPAY-支付宝，CREDIT-授信，OFFLINE-线下，ZERO',
    pay_pay_method_type      STRING          COMMENT '付款支付方式（付侧维度：本方付给上级的方式）',
    unsettled_amt            DECIMAL(18,6)   COMMENT '在途金额（期末预收 / 期末预付）：截至统计日日终已卖出（已采购）、尚未核销且未退款的金额，单位：元',
    unsettled_ticket_qty     BIGINT          COMMENT '在途票数：截至统计日日终在途的净票数，单位：张',
    first_event_date         STRING          COMMENT '首次进入在途的日期（收 / 付日期）',
    travel_date              VARCHAR(8)      NOT NULL COMMENT '数据日期，格式 YYYYMMDD（分区字段）',
    etl_time                 STRING          COMMENT 'ETL 加载时间，格式 yyyy-MM-dd HH:mm:ss'
)
COMMENT '预收预付在途快照'
PARTITION BY (travel_date)   -- 列表达式分区：与 Hive 分区一一对应，写入新值自动建分区
DISTRIBUTED BY HASH (merchant_tenant_id)   -- 分桶数不写：按数据量自动定
ORDER BY (merchant_tenant_id, report_code, ticket_no)   -- 排序键：报表服务的固定过滤在前
PROPERTIES (
    "replication_num" = "3"
);

-- ② 离线 T+1 同步覆盖（节点 sync.dws_fin_merchant_unsettled_df，等离线 dws_fin_merchant_unsettled_df 质检通过；同步后 ready.dws_fin_merchant_unsettled_df 登记就绪）：整日分区替换，以离线为准；${bizdate} 落在已关账期间时拒绝执行（关账守卫）
--    INSERT OVERWRITE 先写临时分区再原子交换：同步中、同步失败都不影响正在跑的查询（它们读的是已登记的旧分区）
SET dynamic_overwrite = true;   -- 动态覆盖：只替换结果涉及的日分区（StarRocks ≥ 3.4）
INSERT OVERWRITE dws.dws_fin_merchant_unsettled_df (
       merchant_tenant_id,
       report_code,
       ticket_no,
       order_no,
       spu_id,
       sku_id,
       channel_type,
       seller_staff_id,
       sale_point_code,
       payer_tenant_id,
       payer_type,
       payee_tenant_id,
       payee_type,
       sale_unit_price_amt,
       buy_unit_price_amt,
       receive_pay_method_type,
       pay_pay_method_type,
       unsettled_amt,
       unsettled_ticket_qty,
       first_event_date,
       travel_date,
       etl_time
)
SELECT merchant_tenant_id,
       report_code,
       ticket_no,
       order_no,
       spu_id,
       sku_id,
       channel_type,
       seller_staff_id,
       sale_point_code,
       payer_tenant_id,
       payer_type,
       payee_tenant_id,
       payee_type,
       sale_unit_price_amt,
       buy_unit_price_amt,
       receive_pay_method_type,
       pay_pay_method_type,
       unsettled_amt,
       unsettled_ticket_qty,
       first_event_date,
       travel_date,
       etl_time
FROM hive_catalog.dws.dws_fin_merchant_unsettled_df
WHERE travel_date = '${bizdate}';
