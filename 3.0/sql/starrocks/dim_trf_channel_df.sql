-- ================================================================================================
-- dim.dim_trf_channel_df（StarRocks 服务副本）  渠道/接入端维度
-- 依据：《3.0 通用财务报表 · 需求说明》v1.0（2026-11-24）
-- 业务规则：
--   · 用途：实时订单资金：聚合单入口渠道 → 渠道类型（Flink 查最新就绪版本）
--   · Hive 维表仍是唯一加工源；本表是同步出的只读副本，列与 Hive 同名同义，报表服务 / StarRocks 加工只读本表，不再经 hive_catalog 读外表
--   · 按 travel_date 日分区，保留最近 3 个就绪分区；同步完成后登记 dim_opr_data_ready_f，报表服务按登记取本表分区（参数 :dt_dim_trf_channel_df），当日同步有误标 STALE 即自动退回上一个分区
--   · 超出保留个数的分区：先摘登记，次日删分区（dim_opr_data_ready_f.sql ③ ⑤）
-- 性能：
--   · 排序键 channel_id = 报表 / 加工的关联键，按键取值走前缀索引；维表小，查询侧可广播
--   · 同步只读 Hive 当日一个分区（_f 读整表），INSERT OVERWRITE 先写临时分区再原子交换：同步中、同步失败都不影响正在跑的查询
-- ================================================================================================

-- ① 建表（一次性，上线前执行）：列与 Hive 同名同类型，排序键放最前，分区列放最后
CREATE TABLE IF NOT EXISTS dim.dim_trf_channel_df (
    channel_id                 BIGINT          COMMENT '接入端/渠道ID（源表主键 id）',
    channel_code               STRING          COMMENT '渠道唯一编码：MP_TENANT_HOSTED-租户托管小程序，MP_PLATFORM-平台小程序，PC_TENANT-租户后台，PC_PLATFORM-平台后',
    channel_name               STRING          COMMENT '渠道展示名（"租户托管小程序"/"美团接入"）',
    partner_code               STRING          COMMENT '合作方ID（Partner 统一抽象：美团partnerId/微信appId/抖音appId/携程agentId，AI-AI 接入 Agent ID等）',
    partner_name               STRING          COMMENT '合作方名称（冗余展示用：美团/微信/抖音/携程等）',
    channel_type               STRING          COMMENT '渠道类型：MP-小程序，PC，API-API 接口，OFFLINE-线下或离线，H5',
    channel_scope_type         STRING          COMMENT '渠道作用域：PLATFORM-平台运营方持有，全平台共用，TENANT-具体租户持有',
    owner_tenant_id            BIGINT          COMMENT '渠道所有者租户ID（channel_scope=TENANT-租户时必填=持有该渠道的租户',
    default_operator_staff_id  BIGINT          COMMENT '默认操作员ID（channel_type=API-API 接口必填，请求未带staffCode时兜底）',
    channel_status             STRING          COMMENT '状态：ENABLED-启用，DISABLED-已停用',
    valid_start_time           STRING          COMMENT '生效开始时间',
    valid_end_time             STRING          COMMENT '生效结束时间',
    create_time                STRING          COMMENT '创建时间',
    update_time                STRING          COMMENT '更新时间',
    api_key_qty                BIGINT          COMMENT '有效 API-API 接口 Key 数',
    rate_limit_qps_qty         BIGINT          COMMENT 'API-API 接口 限流 QPS-取最大',
    etl_time                   STRING          COMMENT 'ETL 加载时间，格式 yyyy-MM-dd HH:mm:ss',
    travel_date                VARCHAR(8)      NOT NULL COMMENT '分区日期 yyyyMMdd（= Hive 分区；报表服务按登记表取）'
)
DUPLICATE KEY (channel_id)   -- 排序键 = 关联键
COMMENT '渠道/接入端维度 · 服务副本（按 travel_date 日分区，保留最近 3 个就绪分区）'
PARTITION BY (travel_date)   -- 列表达式分区：写入新日期自动建分区，分区名 p + 日期（StarRocks ≥ 3.1）
DISTRIBUTED BY HASH (channel_id)   -- 分桶数不写：按数据量自动定
PROPERTIES ("replication_num" = "3");

-- ② 同步（节点 sync.dim_trf_channel_df，等 dq.dim_trf_channel_df）：只替换当日分区，写入行数回传登记节点 ready.dim_trf_channel_df
SET dynamic_overwrite = true;   -- 动态覆盖：只替换结果涉及的分区，其余分区不动（StarRocks ≥ 3.4）
INSERT OVERWRITE dim.dim_trf_channel_df (
       channel_id,
       channel_code,
       channel_name,
       partner_code,
       partner_name,
       channel_type,
       channel_scope_type,
       owner_tenant_id,
       default_operator_staff_id,
       channel_status,
       valid_start_time,
       valid_end_time,
       create_time,
       update_time,
       api_key_qty,
       rate_limit_qps_qty,
       etl_time,
       travel_date
)
SELECT channel_id,
       channel_code,
       channel_name,
       partner_code,
       partner_name,
       channel_type,
       channel_scope_type,
       owner_tenant_id,
       default_operator_staff_id,
       channel_status,
       valid_start_time,
       valid_end_time,
       create_time,
       update_time,
       api_key_qty,
       rate_limit_qps_qty,
       etl_time,
       travel_date
FROM hive_catalog.dim.dim_trf_channel_df
WHERE travel_date = '${bizdate}';

-- ③ 最新就绪版本视图（建一次；Flink 订单资金作业 lookup 用：入口渠道 → 渠道类型）
--    只露出登记为 READY 的最新一个分区：当日同步有误标 STALE 即自动退回上一个分区；Flink 侧按键点查、缓存 10 分钟
CREATE VIEW IF NOT EXISTS dim.dim_view_trf_channel_cur_df AS
SELECT channel_id,
       channel_code,
       channel_name,
       partner_code,
       partner_name,
       channel_type,
       channel_scope_type,
       owner_tenant_id,
       default_operator_staff_id,
       channel_status,
       valid_start_time,
       valid_end_time,
       create_time,
       update_time,
       api_key_qty,
       rate_limit_qps_qty,
       etl_time
FROM dim.dim_trf_channel_df
WHERE travel_date = (SELECT MAX(biz_date) FROM dim.dim_opr_data_ready_f WHERE table_name = 'dim.dim_trf_channel_df' AND ready_status = 'READY');
