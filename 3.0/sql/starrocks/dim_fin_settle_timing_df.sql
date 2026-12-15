-- ================================================================================================
-- dim.dim_fin_settle_timing_df（StarRocks 服务副本）  结算时点配置
-- 依据：《3.0 通用财务报表 · 需求说明》v1.0（2026-11-24）
-- 业务规则：
--   · 用途：实时订单资金：按收款当天的结算时点配置（Flink 按首笔收款日点查，几百天前付款今天核销也要当天的配置，保留 401 个分区）
--   · Hive 维表仍是唯一加工源；本表是同步出的只读副本，列与 Hive 同名同义，报表服务 / StarRocks 加工只读本表，不再经 hive_catalog 读外表
--   · 按 travel_date 日分区，保留最近 401 个就绪分区；同步完成后登记 dim_opr_data_ready_f，报表服务按登记取本表分区（参数 :dt_dim_fin_settle_timing_df），当日同步有误标 STALE 即自动退回上一个分区
--   · 超出保留个数的分区：先摘登记，次日删分区（dim_opr_data_ready_f.sql ③ ⑤）
-- 性能：
--   · 排序键 tenant_id, pay_method_type = 报表 / 加工的关联键，按键取值走前缀索引；维表小，查询侧可广播
--   · 同步只读 Hive 当日一个分区（_f 读整表），INSERT OVERWRITE 先写临时分区再原子交换：同步中、同步失败都不影响正在跑的查询
-- ================================================================================================

-- ① 建表（一次性，上线前执行）：列与 Hive 同名同类型，排序键放最前，分区列放最后
CREATE TABLE IF NOT EXISTS dim.dim_fin_settle_timing_df (
    tenant_id           BIGINT          COMMENT '商户租户ID',
    pay_method_type     VARCHAR(64)     COMMENT '支付方式：BALANCE / WECHAT / ALIPAY / CREDIT / OFFLINE / ZERO_FEE',
    settle_timing_type  STRING          COMMENT '结算时点：PAY-支付即结算，VERIFY-核销即结算',
    valid_start_time    STRING          COMMENT '配置生效时间：只影响生效之后的订单，历史订单按原时点（需求 5.8）。待确认：业务库无该字段，暂取收款配置最早创建时间',
    etl_time            STRING          COMMENT 'ETL 加载时间，格式 yyyy-MM-dd HH:mm:ss',
    travel_date         VARCHAR(8)      NOT NULL COMMENT '分区日期 yyyyMMdd（= Hive 分区；报表服务按登记表取）'
)
DUPLICATE KEY (tenant_id, pay_method_type)   -- 排序键 = 关联键
COMMENT '结算时点配置 · 服务副本（按 travel_date 日分区，保留最近 401 个就绪分区）'
PARTITION BY (travel_date)   -- 列表达式分区：写入新日期自动建分区，分区名 p + 日期（StarRocks ≥ 3.1）
DISTRIBUTED BY HASH (tenant_id)   -- 分桶数不写：按数据量自动定
PROPERTIES ("replication_num" = "3");

-- ② 同步（节点 sync.dim_fin_settle_timing_df，等 dq.dim_fin_settle_timing_df）：只替换当日分区，写入行数回传登记节点 ready.dim_fin_settle_timing_df
SET dynamic_overwrite = true;   -- 动态覆盖：只替换结果涉及的分区，其余分区不动（StarRocks ≥ 3.4）
INSERT OVERWRITE dim.dim_fin_settle_timing_df (
       tenant_id,
       pay_method_type,
       settle_timing_type,
       valid_start_time,
       etl_time,
       travel_date
)
SELECT tenant_id,
       pay_method_type,
       settle_timing_type,
       valid_start_time,
       etl_time,
       travel_date
FROM hive_catalog.dim.dim_fin_settle_timing_df
WHERE travel_date = '${bizdate}';

-- ③ 最新就绪版本视图（建一次；Flink 订单资金作业 lookup 用：收款当天没有配置快照时的兜底：最新配置）
--    只露出登记为 READY 的最新一个分区：当日同步有误标 STALE 即自动退回上一个分区；Flink 侧按键点查、缓存 10 分钟
CREATE VIEW IF NOT EXISTS dim.dim_view_fin_settle_timing_cur_df AS
SELECT tenant_id,
       pay_method_type,
       settle_timing_type,
       valid_start_time,
       etl_time
FROM dim.dim_fin_settle_timing_df
WHERE travel_date = (SELECT MAX(biz_date) FROM dim.dim_opr_data_ready_f WHERE table_name = 'dim.dim_fin_settle_timing_df' AND ready_status = 'READY');
