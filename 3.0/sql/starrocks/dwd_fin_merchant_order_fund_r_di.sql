-- ================================================================================================
-- dwd.dwd_fin_merchant_order_fund_r_di（StarRocks 服务表）  商户订单资金明细（服务表：今日实时 + 历史 T+1 覆盖）
-- 依据：《3.0 通用财务报表 · 需求说明》v1.0（2026-11-24）
-- 业务规则：
--   · 今日由 Flink 实时写入（sql/flink/dwd_fin_merchant_order_fund_r_di.sql）；历史由离线 T+1 整日覆盖；两种写入同一表结构
-- 性能：
--   · 报表服务只查本表；分区裁剪 travel_date，排序键前缀 merchant_tenant_id + report_code
-- ================================================================================================

-- ① 建表（一次性，上线前执行；StarRocks ≥ 3.3：主键模型可单独指定排序键 ORDER BY；列表达式分区写入新值时自动建分区）
--    · 主键模型（本方商户 + 资金动作ID + 日期 + 调整批次）：今日由 Flink 按触发重算一张聚合单、逐行 upsert——同一单据多次变更、作业从检查点恢复重放 binlog，都只覆盖同一行，不重复记账；资金动作ID 在 (日期, 批次) 内唯一（重述调整行的 ID 带重述单号），分区列、分桶列都在主键里
--    · 分区 = (travel_date, adjust_batch_no) 两级列表分区，与 Hive 分区一一对应：实时只写 (今日, NONE)；离线 T+1 动态覆盖该日全部分区（含该日过账的重述调整行），已关账日期的分区永不改写
--    · 排序键（ORDER BY，与主键分开）= 报表服务每条查询的固定过滤（本方商户 → 报表 → 列）+ 交易时间（明细页按时间排序、翻页）；主键列提到最前，其余列与离线同序，写入一律按列名
--    · 分桶 = 本方商户：每条查询都带 merchant_tenant_id = :mid，只扫一个桶；单个商户一天超过全表一成时（大商户倾斜）改 HASH(merchant_tenant_id, fund_event_id)，代价是查询扫全部桶
--    · 布隆过滤：明细页按业务流水号 / 业务订单号 / 关联订单号 / 票号精确查找时跳过不含该值的数据块；Flink 已记账反查（按退款明细号 / 票号）同样靠它跳块
CREATE TABLE IF NOT EXISTS dwd.dwd_fin_merchant_order_fund_r_di (
    merchant_tenant_id       BIGINT          NOT NULL COMMENT '本方商户租户ID（报表归属方），关联 dim_sup_tenant_zip',
    fund_event_id            VARCHAR(64)     NOT NULL COMMENT '资金动作ID = 来源单号:支付记录号:票号:本方商户:报表:列（组合支付的核销 / 结转每笔一行，所以带支付记录号）',
    travel_date              VARCHAR(8)      NOT NULL COMMENT '数据日期，格式 YYYYMMDD（分区字段）',
    adjust_batch_no          VARCHAR(64)     NOT NULL COMMENT '二级分区 · 调整批次号：''NONE'' = 正常资金动作（日常任务只覆盖这个分区）',
    event_time               VARCHAR(64)     COMMENT '交易时间（明细「交易时间」列）：收 / 付 = 支付时间，退 / 退回 = 退款到账时间，结算 = 核销解冻时间（支付即结算为支付时间）',
    report_code              VARCHAR(64)     COMMENT '报表：ADV_RECEIPT-预收，ADV_PAYMENT-预付，REVENUE-确认收入，COST-确认成本，EXPENSE-费用收支，BALANCE-仅余额',
    measure_code             VARCHAR(64)     COMMENT '报表列：RECEIVE-本期收，REFUND-本期退，TO_REVENUE-转实收（转确认收入），PAY-本期付，RETURN-本期退回，TO_COST-转实付',
    fee_type_name            STRING          COMMENT '费用类型（界面显示，原型「费用类型」列）：付款、退款、结算（核销解冻，界面不出现「解冻」二字）、充值/扣款、提现、应用套餐购买、手续费',
    event_amt                DECIMAL(18,6)   COMMENT '金额（元，正数）：收 / 付 = 支付记录 amount 按票分摊',
    balance_effect_amt       DECIMAL(18,6)   COMMENT '对本报表余额的影响（元，带符号）：收 / 付 +，退 / 退回 / 转实收 / 转实付 −',
    ticket_net_qty           INT             COMMENT '票数（预收 / 预付口径）：售票记正、退款记负、核销不改变票数（需求 3.4、口径说明 7）',
    confirm_ticket_qty       INT             COMMENT '票数（确认收入 / 确认成本口径）：本次履约确认的票数（核销数量）',
    source_type              STRING          COMMENT '来源：PAYMENT-支付记录，REFUND-退款明细，VERIFY-核销解冻，PAY_SETTLE-支付即结算',
    source_no                STRING          COMMENT '业务流水号（明细列，可复制）：支付流水号 / 退款明细号 / 冻结记录号',
    payment_no               STRING          COMMENT '本行这一笔支付记录号',
    order_group_no           STRING          COMMENT '业务订单号（明细列，可复制）：聚合单号',
    order_no                 STRING          COMMENT '关联订单号（明细列，可复制）：子单号。支付挂聚合单、退款挂子单，统一按票落到子单（需求第十章 3）',
    ticket_no                STRING          COMMENT '票号',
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
    settle_timing_type       STRING          COMMENT '结算时点：PAY-支付即结算，VERIFY-核销即结算',
    orig_travel_date         STRING          COMMENT '原业务日期 YYYYMMDD：正常行 = 发生日（= travel_date）',
    adjust_row_qty           INT             COMMENT '行存在数：正常行 = 1',
    etl_time                 STRING          COMMENT 'ETL 加载时间，格式 yyyy-MM-dd HH:mm:ss'
)
PRIMARY KEY (merchant_tenant_id, fund_event_id, travel_date, adjust_batch_no)   -- 主键：同一流水重复写入只保留一行（幂等）
COMMENT '商户订单资金明细（服务表：今日实时 + 历史 T+1 覆盖）'
PARTITION BY (travel_date, adjust_batch_no)   -- 列表达式分区：与 Hive 分区一一对应，写入新值自动建分区
DISTRIBUTED BY HASH (merchant_tenant_id)   -- 分桶数不写：按数据量自动定
ORDER BY (merchant_tenant_id, report_code, measure_code, event_time)   -- 排序键：报表服务的固定过滤在前
PROPERTIES (
    "replication_num" = "3",
    "bloom_filter_columns" = "source_no, order_group_no, order_no, ticket_no",
    "enable_persistent_index" = "true"   -- 主键索引落盘，内存只放热数据
);

-- ①b 已记账反查视图（Flink 订单资金作业 lookup 用：同一笔退款 / 同一张票的核销只记一次，同离线 ref_booked / ver_booked）
--    一行 = 一个已记过账的退款明细号 / 票号，及它最早记账的原业务日期；Flink 按（来源类型, 单号）点查，只有 first_travel_date 早于事件日才算「以前记过」
--    行存在数合计 > 0 才算已记（正常行 +1，关账后重述冲回 −1）；范围同离线：近 400 天正常分区 + 全部调整批次分区
--    性能：按单号点查，谓词下推到明细，靠 source_no / ticket_no 布隆过滤跳块；只在今天的退款 / 核销触发时查（不是每笔支付都查）
CREATE VIEW IF NOT EXISTS dwd.dwd_view_fin_merchant_order_fund_booked_r_di (
    source_type        COMMENT '来源类型：REFUND / VERIFY',
    booked_key         COMMENT '已记账的单号：退款 = 退款明细号（source_no），核销 = 票号（ticket_no）',
    first_travel_date  COMMENT '最早记账的原业务日期（yyyyMMdd）'
) AS
SELECT source_type, booked_key, MIN(orig_travel_date) AS first_travel_date
FROM (
    SELECT 'REFUND' AS source_type, source_no AS booked_key, orig_travel_date, adjust_row_qty
    FROM dwd.dwd_fin_merchant_order_fund_r_di
    WHERE source_type = 'REFUND'
      AND (travel_date >= DATE_FORMAT(DATE_SUB(CURDATE(), INTERVAL 400 DAY), '%Y%m%d') OR adjust_batch_no <> 'NONE')
    UNION ALL
    SELECT 'VERIFY', ticket_no, orig_travel_date, adjust_row_qty
    FROM dwd.dwd_fin_merchant_order_fund_r_di
    WHERE source_type = 'VERIFY'
      AND (travel_date >= DATE_FORMAT(DATE_SUB(CURDATE(), INTERVAL 400 DAY), '%Y%m%d') OR adjust_batch_no <> 'NONE')
) b
GROUP BY source_type, booked_key
HAVING SUM(adjust_row_qty) > 0;

-- ② 实时写入：Flink 作业 flink_job_fin_report（sql/flink/dwd_fin_merchant_order_fund_r_di.sql），StarRocks 连接器按主键写入今日分区

-- ③ 离线 T+1 同步覆盖（节点 sync.dwd_fin_merchant_order_fund_r_di，等离线 dwd_fin_merchant_order_fund_di 质检通过；同步后 ready.dwd_fin_merchant_order_fund_r_di 登记就绪）：整日分区替换，以离线为准；${bizdate} 落在已关账期间时拒绝执行（关账守卫）
--    覆盖前先跑实时 / 离线对账质检（差异告警，不阻断）；INSERT OVERWRITE 先写临时分区再原子交换，同步中报表查询看到的要么全旧要么全新
--    昨日分区此时已无实时写入（Flink 只在零点后 10 分钟内收尾昨日）；按 travel_date 取离线该日全部分区：正常行 (日, NONE) + 该日过账的重述调整行 (日, 批次)
SET dynamic_overwrite = true;   -- 动态覆盖：只替换结果涉及的日分区（StarRocks ≥ 3.4）
INSERT OVERWRITE dwd.dwd_fin_merchant_order_fund_r_di (
       fund_event_id,
       event_time,
       merchant_tenant_id,
       report_code,
       measure_code,
       fee_type_name,
       event_amt,
       balance_effect_amt,
       ticket_net_qty,
       confirm_ticket_qty,
       source_type,
       source_no,
       payment_no,
       order_group_no,
       order_no,
       ticket_no,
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
       settle_timing_type,
       orig_travel_date,
       adjust_row_qty,
       travel_date,
       adjust_batch_no,
       etl_time
)
SELECT fund_event_id,
       event_time,
       merchant_tenant_id,
       report_code,
       measure_code,
       fee_type_name,
       event_amt,
       balance_effect_amt,
       ticket_net_qty,
       confirm_ticket_qty,
       source_type,
       source_no,
       payment_no,
       order_group_no,
       order_no,
       ticket_no,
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
       settle_timing_type,
       orig_travel_date,
       adjust_row_qty,
       travel_date,
       adjust_batch_no,
       etl_time
FROM hive_catalog.dwd.dwd_fin_merchant_order_fund_di
WHERE travel_date = '${bizdate}';
