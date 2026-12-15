-- ================================================================================================
-- dwd.dwd_fin_fund_flow_r_di（StarRocks 服务表）  商户余额明细（服务表：今日实时 + 历史 T+1 覆盖）
-- 依据：《3.0 通用财务报表 · 需求说明》v1.0（2026-11-24）
-- 业务规则：
--   · 今日由 Flink 实时写入（sql/flink/dwd_fin_fund_flow_r_di.sql）；历史由离线 T+1 整日覆盖；两种写入同一表结构
-- 性能：
--   · 报表服务只查本表；分区裁剪 travel_date，排序键前缀 merchant_tenant_id + report_code
-- ================================================================================================

-- ① 建表（一次性，上线前执行；StarRocks ≥ 3.3：主键模型可单独指定排序键 ORDER BY；列表达式分区写入新值时自动建分区）
--    · 主键模型（flow_no + travel_date）：实时由 Flink 逐条追加，作业从检查点恢复、重放 binlog 时同一流水再写一次只会覆盖同一行，不会重复记账；分区列必须在主键里
--    · 主键模型要求主键列排在最前：flow_no、travel_date 提到前面，其余列与离线同序；同步 / 写入一律按列名写，不依赖列序
--    · 分区 = travel_date 日分区，与 Hive 一一对应：实时只写今日分区；离线 T+1 整日覆盖（离线是全部账户的流水，与实时口径相同）
--    · 排序键（ORDER BY，与主键分开）= 本方商户 → 报表归属 → 账本 → 流水时间：余额 / 费用收支 / 待归类都按 merchant_tenant_id + report_code 过滤，账本维度再按 account_no，明细按时间排序
--    · 分桶 = 流水号（主键模型的分桶列必须取自主键）：查询按排序键前缀在每个桶内跳块；数据按流水号均匀分布，不会因大商户倾斜
--    · 布隆过滤：明细页按关联业务号 / 业务订单号精确查找
CREATE TABLE IF NOT EXISTS dwd.dwd_fin_fund_flow_r_di (
    flow_no                 VARCHAR(64)     NOT NULL COMMENT '流水号，格式FL+yyyyMMdd+6位随机',
    travel_date             VARCHAR(8)      NOT NULL COMMENT '数据日期，格式 YYYYMMDD（分区字段）',
    flow_id                 BIGINT          COMMENT '资金流水ID（源表主键 id）',
    account_no              VARCHAR(64)     COMMENT '归属账户编号',
    flow_type               STRING          COMMENT '流水类型：RECHARGE-充值，PAYMENT-支付，REFUND-退款，FREEZE-冻结，UNFREEZE-解冻，WITHDRAW-提现，FEE-手续费，',
    change_amt              DECIMAL(18,6)   COMMENT '变动金额（元，正=入，负=出）',
    balance_before_amt      DECIMAL(18,6)   COMMENT '变动前余额（元）',
    balance_after_amt       DECIMAL(18,6)   COMMENT '变动后余额（元）',
    related_no              STRING          COMMENT '关联业务号（订单号/退款号/提现号等）',
    payment_batch_no        STRING          COMMENT '关联支付批次号(追溯资金动作来源)',
    fee_item_code           STRING          COMMENT '费用项（短信费/提现手续费等）',
    remark_desc             STRING          COMMENT '备注',
    tenant_id               BIGINT          COMMENT '租户ID（分库维度）',
    create_time             STRING          COMMENT '创建时间',
    update_time             STRING          COMMENT '更新时间',
    account_type            STRING          COMMENT '账户类型：MERCHANT-商户，DISTRIBUTOR-分销商，PLATFORM-平台',
    subject_id              BIGINT          COMMENT '账户主体ID',
    flow_direction_type     INT             COMMENT '资金方向：1-入账，2-出账',
    flow_time               VARCHAR(64)     COMMENT '流水发生时间',
    merchant_tenant_id      BIGINT          COMMENT '本方商户租户ID（账户主体），关联 dim_sup_tenant_zip（仅商户 / 分销商账户行有值）',
    frozen_event_type       STRING          COMMENT '冻结事件（解冻流水）：VERIFY-核销触发，REFUND-退款释放（仅商户 / 分销商账户行有值）',
    report_code             VARCHAR(64)     COMMENT '归属：BALANCE-仅余额，EXPENSE-费用收支，NONE-不进余额，UNCLASSIFIED-待归类（进异常清单）（仅商户 / 分销商账户行有值）',
    measure_code            STRING          COMMENT '归属列编码（余额 / 费用收支报表按列定义表取列）：RECHARGE-充值，DEDUCT-扣款，WITHDRAW-提现，SETTLE-结算（核销解冻），INCO',
    fee_type_name           STRING          COMMENT '费用类型（界面显示，原型「费用类型」列）：付款、退款、结算（核销解冻，界面不出现「解冻」二字）、充值/扣款、提现、应用套餐购买、手续费',
    direction_name          STRING          COMMENT '收支方向（明细筛选）：流入 / 支出',
    counterparty_tenant_id  BIGINT          COMMENT '对方商户（明细筛选）：订单类为支付记录另一侧的租户（散客 0）',
    counterparty_type       STRING          COMMENT '对方类型：DISTRIBUTOR-分销商，SUPPLIER-供应商，CUSTOMER-散客，BANK-银行，PLATFORM-平台，SELF-本方',
    biz_order_no            STRING          COMMENT '业务订单号（明细列，可复制）：订单类流水对应的聚合单号（仅商户 / 分销商账户行有值）',
    etl_time                STRING          COMMENT 'ETL 加载时间，格式 yyyy-MM-dd HH:mm:ss'
)
PRIMARY KEY (flow_no, travel_date)   -- 主键：同一流水重复写入只保留一行（幂等）
COMMENT '商户余额明细（服务表：今日实时 + 历史 T+1 覆盖）'
PARTITION BY (travel_date)   -- 列表达式分区：与 Hive 分区一一对应，写入新值自动建分区
DISTRIBUTED BY HASH (flow_no)   -- 分桶数不写：按数据量自动定
ORDER BY (merchant_tenant_id, report_code, account_no, flow_time)   -- 排序键：报表服务的固定过滤在前
PROPERTIES (
    "replication_num" = "3",
    "bloom_filter_columns" = "related_no, biz_order_no",
    "enable_persistent_index" = "true"   -- 主键索引落盘，内存只放热数据
);

-- ② 实时写入：Flink 作业 flink_job_fin_report（sql/flink/dwd_fin_fund_flow_r_di.sql），StarRocks 连接器按主键写入今日分区

-- ③ 离线 T+1 同步覆盖（节点 sync.dwd_fin_fund_flow_r_di，等离线 dwd_fin_fund_flow_di 质检通过；同步后 ready.dwd_fin_fund_flow_r_di 登记就绪）：整日分区替换，以离线为准；${bizdate} 落在已关账期间时拒绝执行（关账守卫）
--    覆盖前先跑实时 / 离线对账质检（差异告警，不阻断）；INSERT OVERWRITE 先写临时分区再原子交换，同步中报表查询看到的要么全旧要么全新
--    昨日分区此时已无实时写入（Flink 只写流水发生日 = 今日）；零点前后的迟到流水落在发生日分区，T+1 覆盖时以离线为准
SET dynamic_overwrite = true;   -- 动态覆盖：只替换结果涉及的日分区（StarRocks ≥ 3.4）
INSERT OVERWRITE dwd.dwd_fin_fund_flow_r_di (
       flow_id,
       flow_no,
       account_no,
       flow_type,
       change_amt,
       balance_before_amt,
       balance_after_amt,
       related_no,
       payment_batch_no,
       fee_item_code,
       remark_desc,
       tenant_id,
       create_time,
       update_time,
       account_type,
       subject_id,
       flow_direction_type,
       flow_time,
       merchant_tenant_id,
       frozen_event_type,
       report_code,
       measure_code,
       fee_type_name,
       direction_name,
       counterparty_tenant_id,
       counterparty_type,
       biz_order_no,
       etl_time,
       travel_date
)
SELECT flow_id,
       flow_no,
       account_no,
       flow_type,
       change_amt,
       balance_before_amt,
       balance_after_amt,
       related_no,
       payment_batch_no,
       fee_item_code,
       remark_desc,
       tenant_id,
       create_time,
       update_time,
       account_type,
       subject_id,
       flow_direction_type,
       flow_time,
       merchant_tenant_id,
       frozen_event_type,
       report_code,
       measure_code,
       fee_type_name,
       direction_name,
       counterparty_tenant_id,
       counterparty_type,
       biz_order_no,
       etl_time,
       travel_date
FROM hive_catalog.dwd.dwd_fin_fund_flow_di   -- 全部账户的流水（与实时口径相同）
WHERE travel_date = '${bizdate}';
