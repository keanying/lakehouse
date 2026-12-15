-- ================================================================================================
-- dim.dim_prd_spu_zip（StarRocks 服务副本）  产品(SPU)维度
-- 依据：《3.0 通用财务报表 · 需求说明》v1.0（2026-11-24）
-- 业务规则：
--   · 用途：报表维度「产品」ID → 名称
--   · Hive 维表仍是唯一加工源；本表是同步出的只读副本，列与 Hive 同名同义，报表服务 / StarRocks 加工只读本表，不再经 hive_catalog 读外表
--   · 只同步当前版本；按 travel_date 日分区，保留最近 3 个就绪分区；同步完成后登记 dim_opr_data_ready_f，报表服务按登记取本表分区（参数 :dt_dim_prd_spu_zip），当日同步有误标 STALE 即自动退回上一个分区
--   · 超出保留个数的分区：先摘登记，次日删分区（dim_opr_data_ready_f.sql ③ ⑤）
-- 性能：
--   · 排序键 spu_id = 报表 / 加工的关联键，按键取值走前缀索引；维表小，查询侧可广播
--   · 同步只读 Hive 当日一个分区（_f 读整表），INSERT OVERWRITE 先写临时分区再原子交换：同步中、同步失败都不影响正在跑的查询
-- ================================================================================================

-- ① 建表（一次性，上线前执行）：列与 Hive 同名同类型，排序键放最前，分区列放最后
CREATE TABLE IF NOT EXISTS dim.dim_prd_spu_zip (
    spu_id                BIGINT          COMMENT 'SPUID（源表主键 id）',
    spu_no                STRING          COMMENT 'SPU编号，格式SPU+yyyyMMdd+6位随机',
    tenant_id             BIGINT          COMMENT '归属商户ID',
    product_type          STRING          COMMENT '产品类型（平台字典）：SCENIC-景区门票，HOTEL-酒店，SHOW-演出，Cruise，RESTAURANT-餐饮，ANNUAL_PASS-年卡，SPEC',
    spu_name              STRING          COMMENT '产品名称',
    poi_id                BIGINT          COMMENT '关联POI ID',
    cover_image_url_desc  STRING          COMMENT '封面图URL',
    spu_status            STRING          COMMENT '状态：DRAFT-草稿，PUBLISHED-已发布，UNPUBLISHED-已下架',
    create_time           STRING          COMMENT '创建时间',
    update_time           STRING          COMMENT '更新时间',
    tenant_name           STRING          COMMENT '所属商户名称',
    start_date            STRING          COMMENT '拉链开始日期，格式 yyyy-MM-dd',
    end_date              STRING          COMMENT '拉链结束日期，格式 yyyy-MM-dd',
    etl_time              STRING          COMMENT 'ETL 加载时间，格式 yyyy-MM-dd HH:mm:ss',
    travel_date           VARCHAR(8)      NOT NULL COMMENT '分区日期 yyyyMMdd（= Hive 分区；报表服务按登记表取）'
)
DUPLICATE KEY (spu_id)   -- 排序键 = 关联键
COMMENT '产品(SPU)维度 · 服务副本（只同步当前版本；按 travel_date 日分区，保留最近 3 个就绪分区）'
PARTITION BY (travel_date)   -- 列表达式分区：写入新日期自动建分区，分区名 p + 日期（StarRocks ≥ 3.1）
DISTRIBUTED BY HASH (spu_id)   -- 分桶数不写：按数据量自动定
PROPERTIES ("replication_num" = "3");

-- ② 同步（节点 sync.dim_prd_spu_zip，等 dq.dim_prd_spu_zip）：只替换当日分区，写入行数回传登记节点 ready.dim_prd_spu_zip
SET dynamic_overwrite = true;   -- 动态覆盖：只替换结果涉及的分区，其余分区不动（StarRocks ≥ 3.4）
INSERT OVERWRITE dim.dim_prd_spu_zip (
       spu_id,
       spu_no,
       tenant_id,
       product_type,
       spu_name,
       poi_id,
       cover_image_url_desc,
       spu_status,
       create_time,
       update_time,
       tenant_name,
       start_date,
       end_date,
       etl_time,
       travel_date
)
SELECT spu_id,
       spu_no,
       tenant_id,
       product_type,
       spu_name,
       poi_id,
       cover_image_url_desc,
       spu_status,
       create_time,
       update_time,
       tenant_name,
       start_date,
       end_date,
       etl_time,
       travel_date
FROM hive_catalog.dim.dim_prd_spu_zip
WHERE travel_date = '${bizdate}'
  AND end_date = '9999-12-31';   -- 只要当前版本：报表名称按当前版本显示，历史版本留在 Hive
