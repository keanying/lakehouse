-- ================================================================================================
-- dim.dim_prd_sku_zip（StarRocks 服务副本）  SKU维度
-- 依据：《3.0 通用财务报表 · 需求说明》v1.0（2026-11-24）
-- 业务规则：
--   · 用途：报表维度「票种」ID → 名称
--   · Hive 维表仍是唯一加工源；本表是同步出的只读副本，列与 Hive 同名同义，报表服务 / StarRocks 加工只读本表，不再经 hive_catalog 读外表
--   · 只同步当前版本；按 travel_date 日分区，保留最近 3 个就绪分区；同步完成后登记 dim_opr_data_ready_f，报表服务按登记取本表分区（参数 :dt_dim_prd_sku_zip），当日同步有误标 STALE 即自动退回上一个分区
--   · 超出保留个数的分区：先摘登记，次日删分区（dim_opr_data_ready_f.sql ③ ⑤）
-- 性能：
--   · 排序键 sku_id = 报表 / 加工的关联键，按键取值走前缀索引；维表小，查询侧可广播
--   · 同步只读 Hive 当日一个分区（_f 读整表），INSERT OVERWRITE 先写临时分区再原子交换：同步中、同步失败都不影响正在跑的查询
-- ================================================================================================

-- ① 建表（一次性，上线前执行）：列与 Hive 同名同类型，排序键放最前，分区列放最后
CREATE TABLE IF NOT EXISTS dim.dim_prd_sku_zip (
    sku_id                  BIGINT          COMMENT 'SKUID（源表主键 id）',
    sku_no                  STRING          COMMENT 'SKU编号，格式SKU+yyyyMMdd+6位随机',
    spu_id                  BIGINT          COMMENT '归属SPU ID',
    tenant_id               BIGINT          COMMENT '归属商户ID',
    sku_name                STRING          COMMENT 'SKU名称（如"成人票""VIP套票"）',
    cost_price_amt          DECIMAL(18,6)   COMMENT '成本价（元）——供应商商品属性，不在售价体系内',
    sale_mode_type          STRING          COMMENT '售卖模式：FIXED_DATE-指定日期，TIMED_RESERVATION-分时预约，PRE_SALE-预售',
    version_no              INT             COMMENT '版本号，每次属性变更+1（下单时在t_order记录sku_version）',
    sku_status              STRING          COMMENT '状态：DRAFT-草稿，PUBLISHED-已发布，UNPUBLISHED-已下架',
    tag_list_desc           STRING          COMMENT '标签列表（商户自定义）',
    sale_channel_list_desc  STRING          COMMENT '销售渠道列表：[MINI_PROGRAM-小程序，WECHAT_SHOP-微信小店，PC，COUNTER-窗口，OTA_DOUYIN-抖音，OTA_MEITUA',
    create_time             STRING          COMMENT '创建时间',
    update_time             STRING          COMMENT '更新时间',
    spu_no                  STRING          COMMENT 'SPU 编号',
    spu_name                STRING          COMMENT '产品名称',
    product_type            STRING          COMMENT '产品业态：SCENIC-景区门票，HOTEL-酒店，SHOW-演出/…（13 种）',
    poi_id                  BIGINT          COMMENT 'POI ID（景区/场馆）',
    tenant_name             STRING          COMMENT '所属商户名称',
    sale_rule_qty           BIGINT          COMMENT '生效中的售卖规则数',
    real_name_policy_code   STRING          COMMENT '实名制策略',
    refund_policy_code      STRING          COMMENT '退改策略',
    start_date              STRING          COMMENT '拉链开始日期，格式 yyyy-MM-dd',
    end_date                STRING          COMMENT '拉链结束日期，格式 yyyy-MM-dd',
    etl_time                STRING          COMMENT 'ETL 加载时间，格式 yyyy-MM-dd HH:mm:ss',
    travel_date             VARCHAR(8)      NOT NULL COMMENT '分区日期 yyyyMMdd（= Hive 分区；报表服务按登记表取）'
)
DUPLICATE KEY (sku_id)   -- 排序键 = 关联键
COMMENT 'SKU维度 · 服务副本（只同步当前版本；按 travel_date 日分区，保留最近 3 个就绪分区）'
PARTITION BY (travel_date)   -- 列表达式分区：写入新日期自动建分区，分区名 p + 日期（StarRocks ≥ 3.1）
DISTRIBUTED BY HASH (sku_id)   -- 分桶数不写：按数据量自动定
PROPERTIES ("replication_num" = "3");

-- ② 同步（节点 sync.dim_prd_sku_zip，等 dq.dim_prd_sku_zip）：只替换当日分区，写入行数回传登记节点 ready.dim_prd_sku_zip
SET dynamic_overwrite = true;   -- 动态覆盖：只替换结果涉及的分区，其余分区不动（StarRocks ≥ 3.4）
INSERT OVERWRITE dim.dim_prd_sku_zip (
       sku_id,
       sku_no,
       spu_id,
       tenant_id,
       sku_name,
       cost_price_amt,
       sale_mode_type,
       version_no,
       sku_status,
       tag_list_desc,
       sale_channel_list_desc,
       create_time,
       update_time,
       spu_no,
       spu_name,
       product_type,
       poi_id,
       tenant_name,
       sale_rule_qty,
       real_name_policy_code,
       refund_policy_code,
       start_date,
       end_date,
       etl_time,
       travel_date
)
SELECT sku_id,
       sku_no,
       spu_id,
       tenant_id,
       sku_name,
       cost_price_amt,
       sale_mode_type,
       version_no,
       sku_status,
       tag_list_desc,
       sale_channel_list_desc,
       create_time,
       update_time,
       spu_no,
       spu_name,
       product_type,
       poi_id,
       tenant_name,
       sale_rule_qty,
       real_name_policy_code,
       refund_policy_code,
       start_date,
       end_date,
       etl_time,
       travel_date
FROM hive_catalog.dim.dim_prd_sku_zip
WHERE travel_date = '${bizdate}'
  AND end_date = '9999-12-31';   -- 只要当前版本：报表名称按当前版本显示，历史版本留在 Hive

-- ③ 最新就绪版本视图（建一次；Flink 订单资金作业 lookup 用：SKU → 产品）
--    只露出登记为 READY 的最新一个分区：当日同步有误标 STALE 即自动退回上一个分区；Flink 侧按键点查、缓存 10 分钟
CREATE VIEW IF NOT EXISTS dim.dim_view_prd_sku_cur_df AS
SELECT sku_id,
       sku_no,
       spu_id,
       tenant_id,
       sku_name,
       cost_price_amt,
       sale_mode_type,
       version_no,
       sku_status,
       tag_list_desc,
       sale_channel_list_desc,
       create_time,
       update_time,
       spu_no,
       spu_name,
       product_type,
       poi_id,
       tenant_name,
       sale_rule_qty,
       real_name_policy_code,
       refund_policy_code,
       start_date,
       end_date,
       etl_time
FROM dim.dim_prd_sku_zip
WHERE travel_date = (SELECT MAX(biz_date) FROM dim.dim_opr_data_ready_f WHERE table_name = 'dim.dim_prd_sku_zip' AND ready_status = 'READY');
