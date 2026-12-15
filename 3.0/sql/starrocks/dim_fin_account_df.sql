-- ================================================================================================
-- dim.dim_fin_account_df（StarRocks 服务副本）  账户维度
-- 依据：《3.0 通用财务报表 · 需求说明》v1.0（2026-11-24）
-- 业务规则：
--   · 用途：余额报表：本方商户（subject_id）→ 账本
--   · Hive 维表仍是唯一加工源；本表是同步出的只读副本，列与 Hive 同名同义，报表服务 / StarRocks 加工只读本表，不再经 hive_catalog 读外表
--   · 按 travel_date 日分区，保留最近 3 个就绪分区；同步完成后登记 dim_opr_data_ready_f，报表服务按登记取本表分区（参数 :dt_dim_fin_account_df），当日同步有误标 STALE 即自动退回上一个分区
--   · 超出保留个数的分区：先摘登记，次日删分区（dim_opr_data_ready_f.sql ③ ⑤）
-- 性能：
--   · 排序键 subject_id, account_no = 报表 / 加工的关联键，按键取值走前缀索引；维表小，查询侧可广播
--   · 同步只读 Hive 当日一个分区（_f 读整表），INSERT OVERWRITE 先写临时分区再原子交换：同步中、同步失败都不影响正在跑的查询
-- ================================================================================================

-- ① 建表（一次性，上线前执行）：列与 Hive 同名同类型，排序键放最前，分区列放最后
CREATE TABLE IF NOT EXISTS dim.dim_fin_account_df (
    subject_id    BIGINT          COMMENT '主体ID（商户/分销商/平台）',
    account_no    VARCHAR(64)     COMMENT '账户编号，由流水号生成器生成',
    account_id    BIGINT          COMMENT '统一账户ID（源表主键 id）',
    account_type  STRING          COMMENT '账户类型：MERCHANT-商户，DISTRIBUTOR-分销商，PLATFORM-平台',
    tenant_id     BIGINT          COMMENT '租户ID（分库维度）',
    create_time   STRING          COMMENT '创建时间',
    update_time   STRING          COMMENT '更新时间',
    subject_name  STRING          COMMENT '主体名称',
    etl_time      STRING          COMMENT 'ETL 加载时间，格式 yyyy-MM-dd HH:mm:ss',
    travel_date   VARCHAR(8)      NOT NULL COMMENT '分区日期 yyyyMMdd（= Hive 分区；报表服务按登记表取）'
)
DUPLICATE KEY (subject_id, account_no)   -- 排序键 = 关联键
COMMENT '账户维度 · 服务副本（按 travel_date 日分区，保留最近 3 个就绪分区）'
PARTITION BY (travel_date)   -- 列表达式分区：写入新日期自动建分区，分区名 p + 日期（StarRocks ≥ 3.1）
DISTRIBUTED BY HASH (subject_id)   -- 分桶数不写：按数据量自动定
PROPERTIES ("replication_num" = "3");

-- ② 同步（节点 sync.dim_fin_account_df，等 dq.dim_fin_account_df）：只替换当日分区，写入行数回传登记节点 ready.dim_fin_account_df
SET dynamic_overwrite = true;   -- 动态覆盖：只替换结果涉及的分区，其余分区不动（StarRocks ≥ 3.4）
INSERT OVERWRITE dim.dim_fin_account_df (
       subject_id,
       account_no,
       account_id,
       account_type,
       tenant_id,
       create_time,
       update_time,
       subject_name,
       etl_time,
       travel_date
)
SELECT subject_id,
       account_no,
       account_id,
       account_type,
       tenant_id,
       create_time,
       update_time,
       subject_name,
       etl_time,
       travel_date
FROM hive_catalog.dim.dim_fin_account_df
WHERE travel_date = '${bizdate}';

-- ③ 最新就绪版本视图（建一次；Flink 订单资金作业 lookup 用：账户 → 主体（付款方 / 收款方租户））
--    只露出登记为 READY 的最新一个分区：当日同步有误标 STALE 即自动退回上一个分区；Flink 侧按键点查、缓存 10 分钟
CREATE VIEW IF NOT EXISTS dim.dim_view_fin_account_cur_df AS
SELECT subject_id,
       account_no,
       account_id,
       account_type,
       tenant_id,
       create_time,
       update_time,
       subject_name,
       etl_time
FROM dim.dim_fin_account_df
WHERE travel_date = (SELECT MAX(biz_date) FROM dim.dim_opr_data_ready_f WHERE table_name = 'dim.dim_fin_account_df' AND ready_status = 'READY');
