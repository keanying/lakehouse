-- ================================================================================================
-- dim.dim_opr_dict_f（StarRocks 服务副本）  枚举码表
-- 依据：《3.0 通用财务报表 · 需求说明》v1.0（2026-11-24）
-- 业务规则：
--   · 用途：报表枚举编码 → 中文名称（渠道 / 支付方式 / 售票站点）
--   · Hive 维表仍是唯一加工源；本表是同步出的只读副本，列与 Hive 同名同义，报表服务 / StarRocks 加工只读本表，不再经 hive_catalog 读外表
--   · 不分区，整表原子替换；不登记：日期维度 / 码表 / 规则表没有「哪一天的版本」之分，读到的总是最近一次完整同步的结果
--   · 同步漏跑由质检「维表服务副本与 Hive 一致」发现
-- 性能：
--   · 排序键 dict_type_code, dict_code = 报表 / 加工的关联键，按键取值走前缀索引；维表小，查询侧可广播
--   · 同步只读 Hive 当日一个分区（_f 读整表），INSERT OVERWRITE 先写临时分区再原子交换：同步中、同步失败都不影响正在跑的查询
-- ================================================================================================

-- ① 建表（一次性，上线前执行）：列与 Hive 同名同类型，排序键放最前
CREATE TABLE IF NOT EXISTS dim.dim_opr_dict_f (
    dict_type_code  VARCHAR(64)     COMMENT '字典类型（如product_type/verify_type/id_type）',
    dict_code       VARCHAR(64)     COMMENT '字典代码',
    dict_id         BIGINT          COMMENT '平台字典ID（源表主键 id）',
    dict_name       STRING          COMMENT '字典名称',
    dict_en_name    STRING          COMMENT '英文名称（i18n）',
    sort_no         INT             COMMENT '排序',
    dict_status     STRING          COMMENT '状态：ACTIVE-有效，INACTIVE-停用',
    scope_type      STRING          COMMENT '范围：PLATFORM-平台，TENANT-租户',
    tenant_id       BIGINT          COMMENT '租户ID（scope=TENANT-租户时）',
    create_time     STRING          COMMENT '创建时间',
    update_time     STRING          COMMENT '更新时间',
    etl_time        STRING          COMMENT 'ETL 加载时间，格式 yyyy-MM-dd HH:mm:ss'
)
DUPLICATE KEY (dict_type_code, dict_code)   -- 排序键 = 关联键
COMMENT '枚举码表 · 服务副本（不分区，整表原子替换）'
DISTRIBUTED BY HASH (dict_type_code)   -- 分桶数不写：按数据量自动定
PROPERTIES ("replication_num" = "3");

-- ② 同步（节点 sync.dim_opr_dict_f，等 dq.dim_opr_dict_f）：整表替换；INSERT OVERWRITE 原子生效，读的查询看到的要么全旧要么全新
INSERT OVERWRITE dim.dim_opr_dict_f (
       dict_type_code,
       dict_code,
       dict_id,
       dict_name,
       dict_en_name,
       sort_no,
       dict_status,
       scope_type,
       tenant_id,
       create_time,
       update_time,
       etl_time
)
SELECT dict_type_code,
       dict_code,
       dict_id,
       dict_name,
       dict_en_name,
       sort_no,
       dict_status,
       scope_type,
       tenant_id,
       create_time,
       update_time,
       etl_time
FROM hive_catalog.dim.dim_opr_dict_f;
