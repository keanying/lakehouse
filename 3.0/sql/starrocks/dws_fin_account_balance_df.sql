-- ================================================================================================
-- dws.dws_fin_account_balance_df（StarRocks 服务副本）  账户余额日快照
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
--    · 排序键 / 分桶 = 账户编号：期初查询按本方商户的账本清单（account_no IN …）取，按键走前缀索引
CREATE TABLE IF NOT EXISTS dws.dws_fin_account_balance_df (
    account_no             VARCHAR(64)     COMMENT '账户编号，关联 dim_fin_account_df',
    available_balance_amt  DECIMAL(18,6)   COMMENT '可用余额：日终账户可用余额，单位：元',
    frozen_balance_amt     DECIMAL(18,6)   COMMENT '冻结余额：日终账户冻结余额，单位：元',
    opening_balance_amt    DECIMAL(18,6)   COMMENT '期初余额：当日第一条流水的变动前余额，单位：元',
    closing_balance_amt    DECIMAL(18,6)   COMMENT '期末余额：当日最后一条流水的变动后余额，单位：元',
    etl_time               STRING          COMMENT 'ETL 加载时间，格式 yyyy-MM-dd HH:mm:ss',
    travel_date            VARCHAR(8)      NOT NULL COMMENT '数据日期，格式 YYYYMMDD（分区字段）'
)
COMMENT '账户余额日快照'
PARTITION BY (travel_date)   -- 列表达式分区：与 Hive 分区一一对应，写入新值自动建分区
DISTRIBUTED BY HASH (account_no)   -- 分桶数不写：按数据量自动定
ORDER BY (account_no)   -- 排序键：报表服务的固定过滤在前
PROPERTIES (
    "replication_num" = "3"
);

-- ② 离线 T+1 同步覆盖（节点 sync.dws_fin_account_balance_df，等离线 dws_fin_account_balance_df 质检通过；同步后 ready.dws_fin_account_balance_df 登记就绪）：整日分区替换，以离线为准；${bizdate} 落在已关账期间时拒绝执行（关账守卫）
--    INSERT OVERWRITE 先写临时分区再原子交换：同步中、同步失败都不影响正在跑的查询（它们读的是已登记的旧分区）
SET dynamic_overwrite = true;   -- 动态覆盖：只替换结果涉及的日分区（StarRocks ≥ 3.4）
INSERT OVERWRITE dws.dws_fin_account_balance_df (
       account_no,
       available_balance_amt,
       frozen_balance_amt,
       opening_balance_amt,
       closing_balance_amt,
       etl_time,
       travel_date
)
SELECT account_no,
       available_balance_amt,
       frozen_balance_amt,
       opening_balance_amt,
       closing_balance_amt,
       etl_time,
       travel_date
FROM hive_catalog.dws.dws_fin_account_balance_df
WHERE travel_date = '${bizdate}';
