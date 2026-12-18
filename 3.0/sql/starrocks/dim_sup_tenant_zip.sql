-- ================================================================================================
-- dim.dim_sup_tenant_zip（StarRocks 服务副本）  租户（商户/供应商/分销商）维度
-- 依据：《3.0 通用财务报表 · 需求说明》v1.0（2026-11-24）
-- 业务规则：
--   · 用途：报表维度「付款方 / 收款方」、余额明细「对方商户」ID → 名称
--   · Hive 维表仍是唯一加工源；本表是同步出的只读副本，列与 Hive 同名同义，报表服务 / StarRocks 加工只读本表，不再经 hive_catalog 读外表
--   · 只同步当前版本；按 travel_date 日分区，保留最近 3 个就绪分区；同步完成后登记 dim_opr_data_ready_f，报表服务按登记取本表分区（参数 :dt_dim_sup_tenant_zip），当日同步有误标 STALE 即自动退回上一个分区
--   · 超出保留个数的分区：先摘登记，次日删分区（dim_opr_data_ready_f.sql ③ ⑤）
--   · 不同步个人信息列：contact_phone_no（商户联系电话）——报表不用，最小可用
-- 性能：
--   · 排序键 tenant_id = 报表 / 加工的关联键，按键取值走前缀索引；维表小，查询侧可广播
--   · 同步只读 Hive 当日一个分区（_f 读整表），INSERT OVERWRITE 先写临时分区再原子交换：同步中、同步失败都不影响正在跑的查询
-- ================================================================================================

-- ① 建表（一次性，上线前执行）：列与 Hive 同名同类型，排序键放最前，分区列放最后
CREATE TABLE IF NOT EXISTS dim.dim_sup_tenant_zip (
    tenant_id                BIGINT          COMMENT '租户ID（源表主键 id）',
    tenant_no                STRING          COMMENT '租户编号,格式TNT+yyyyMMdd+6位随机;内部租户同样走此规则,不再用PLATFORM-平台约定',
    tenant_name              STRING          COMMENT '租户名称',
    tenant_type              STRING          COMMENT '租户类型: INTERNAL-内部运营主体，可多个，平级，EXTERNAL-外部业务租户',
    country_code             STRING          COMMENT '国家码 ISO 3166-1(如 CN，US，JP),关联 t_country.country_code',
    region_id                BIGINT          COMMENT '最末级地区ID,关联 t_region.id;0表示未设置',
    region_path_desc         STRING          COMMENT '行政区划完整路径(冗余,取自 t_region.region_path),展示+检索用,如"中国/福建省/厦门市/思明区"',
    business_type_list_desc  STRING          COMMENT '业态列表(多选):[SCENIC-景区门票，HOTEL-酒店，SHOW-演出/...]',
    auth_status              STRING          COMMENT '认证状态: UNAUTHENTICATED-未认证，PENDING_REVIEW-审核中，CERTIFIED-已认证，REJECTED-已驳回',
    register_source_code     STRING          COMMENT '租户来源: SELF_REGISTER-自行注册，PLATFORM_CREATED-后台添加，IMPORT-批量导入，PARTNER_INVITE-合作伙伴邀请',
    tenant_status            STRING          COMMENT '状态: ACTIVE-有效，BANNED-已封禁，INACTIVE-停用',
    create_time              STRING          COMMENT '创建时间',
    update_time              STRING          COMMENT '更新时间',
    country_name             STRING          COMMENT '国家名称',
    province_name            STRING          COMMENT '省份名称',
    city_name                STRING          COMMENT '城市名称',
    currency_code            STRING          COMMENT '结算币种',
    locale_code              STRING          COMMENT '默认语言',
    package_id               BIGINT          COMMENT '当前生效套餐ID',
    package_expire_time      STRING          COMMENT '当前套餐到期时间',
    start_date               STRING          COMMENT '拉链开始日期，格式 yyyy-MM-dd',
    end_date                 STRING          COMMENT '拉链结束日期，格式 yyyy-MM-dd',
    etl_time                 STRING          COMMENT 'ETL 加载时间，格式 yyyy-MM-dd HH:mm:ss',
    travel_date              VARCHAR(8)      NOT NULL COMMENT '分区日期 yyyyMMdd（= Hive 分区；报表服务按登记表取）'
)
DUPLICATE KEY (tenant_id)   -- 排序键 = 关联键
COMMENT '租户（商户/供应商/分销商）维度 · 服务副本（只同步当前版本；按 travel_date 日分区，保留最近 3 个就绪分区）'
PARTITION BY (travel_date)   -- 列表达式分区：写入新日期自动建分区，分区名 p + 日期（StarRocks ≥ 3.1）
DISTRIBUTED BY HASH (tenant_id)   -- 分桶数不写：按数据量自动定
PROPERTIES ("replication_num" = "3");

-- ② 同步（节点 sync.dim_sup_tenant_zip，等 dq.dim_sup_tenant_zip）：只替换当日分区，写入行数回传登记节点 ready.dim_sup_tenant_zip
SET dynamic_overwrite = true;   -- 动态覆盖：只替换结果涉及的分区，其余分区不动（StarRocks ≥ 3.4）
INSERT OVERWRITE dim.dim_sup_tenant_zip (
       tenant_id,
       tenant_no,
       tenant_name,
       tenant_type,
       country_code,
       region_id,
       region_path_desc,
       business_type_list_desc,
       auth_status,
       register_source_code,
       tenant_status,
       create_time,
       update_time,
       country_name,
       province_name,
       city_name,
       currency_code,
       locale_code,
       package_id,
       package_expire_time,
       start_date,
       end_date,
       etl_time,
       travel_date
)
SELECT tenant_id,
       tenant_no,
       tenant_name,
       tenant_type,
       country_code,
       region_id,
       region_path_desc,
       business_type_list_desc,
       auth_status,
       register_source_code,
       tenant_status,
       create_time,
       update_time,
       country_name,
       province_name,
       city_name,
       currency_code,
       locale_code,
       package_id,
       package_expire_time,
       start_date,
       end_date,
       etl_time,
       travel_date
FROM hive_catalog.dim.dim_sup_tenant_zip
WHERE travel_date = '${bizdate}'
  AND end_date = '9999-12-31';   -- 只要当前版本：报表名称按当前版本显示，历史版本留在 Hive
