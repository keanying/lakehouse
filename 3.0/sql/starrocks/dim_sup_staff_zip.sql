-- ================================================================================================
-- dim.dim_sup_staff_zip（StarRocks 服务副本）  员工维度
-- 依据：《3.0 通用财务报表 · 需求说明》v1.0（2026-11-24）
-- 业务规则：
--   · 用途：报表维度「售票员」ID → 名称
--   · Hive 维表仍是唯一加工源；本表是同步出的只读副本，列与 Hive 同名同义，报表服务 / StarRocks 加工只读本表，不再经 hive_catalog 读外表
--   · 只同步当前版本；按 travel_date 日分区，保留最近 3 个就绪分区；同步完成后登记 dim_opr_data_ready_f，报表服务按登记取本表分区（参数 :dt_dim_sup_staff_zip），当日同步有误标 STALE 即自动退回上一个分区
--   · 超出保留个数的分区：先摘登记，次日删分区（dim_opr_data_ready_f.sql ③ ⑤）
--   · 不同步个人信息列：phone_no（售票员手机号）——报表不用，最小可用
-- 性能：
--   · 排序键 staff_id = 报表 / 加工的关联键，按键取值走前缀索引；维表小，查询侧可广播
--   · 同步只读 Hive 当日一个分区（_f 读整表），INSERT OVERWRITE 先写临时分区再原子交换：同步中、同步失败都不影响正在跑的查询
-- ================================================================================================

-- ① 建表（一次性，上线前执行）：列与 Hive 同名同类型，排序键放最前，分区列放最后
CREATE TABLE IF NOT EXISTS dim.dim_sup_staff_zip (
    staff_id             BIGINT          COMMENT 'B端员工ID（源表主键 id）',
    staff_no             STRING          COMMENT '员工编号(工号),格式yyMMdd+4位随机,纯数字短编号,不带前缀;员工日常使用,越短越好',
    tenant_id            BIGINT          COMMENT '所属租户ID（内部员工=tenant_type=INTERNAL-内部运营主体 租户id）',
    org_id               BIGINT          COMMENT '所属部门ID(0=未分配; FK→t_org.id); 一个员工只属于一个主部门,多部门数据访问走RBAC角色+数据范围',
    position_id          BIGINT          COMMENT '岗位ID(0=未分配; FK→t_tenant_position.id); 一个员工一个岗位(1:N),兼岗需求走RBAC角色',
    staff_name           STRING          COMMENT '姓名',
    staff_status         STRING          COMMENT '状态：ACTIVE-有效，DISABLED-已停用，RESIGNED-已离职',
    create_time          STRING          COMMENT '创建时间',
    update_time          STRING          COMMENT '更新时间',
    org_name             STRING          COMMENT '所属部门名称',
    org_path_desc        STRING          COMMENT '部门完整路径，如 总部/运营中心/票务部',
    position_name        STRING          COMMENT '岗位名称',
    role_code_list_desc  STRING          COMMENT '角色编码列表，逗号分隔',
    role_name_list_desc  STRING          COMMENT '角色名称列表，逗号分隔',
    start_date           STRING          COMMENT '拉链开始日期，格式 yyyy-MM-dd',
    end_date             STRING          COMMENT '拉链结束日期，格式 yyyy-MM-dd',
    etl_time             STRING          COMMENT 'ETL 加载时间，格式 yyyy-MM-dd HH:mm:ss',
    travel_date          VARCHAR(8)      NOT NULL COMMENT '分区日期 yyyyMMdd（= Hive 分区；报表服务按登记表取）'
)
DUPLICATE KEY (staff_id)   -- 排序键 = 关联键
COMMENT '员工维度 · 服务副本（只同步当前版本；按 travel_date 日分区，保留最近 3 个就绪分区）'
PARTITION BY (travel_date)   -- 列表达式分区：写入新日期自动建分区，分区名 p + 日期（StarRocks ≥ 3.1）
DISTRIBUTED BY HASH (staff_id)   -- 分桶数不写：按数据量自动定
PROPERTIES ("replication_num" = "3");

-- ② 同步（节点 sync.dim_sup_staff_zip，等 dq.dim_sup_staff_zip）：只替换当日分区，写入行数回传登记节点 ready.dim_sup_staff_zip
SET dynamic_overwrite = true;   -- 动态覆盖：只替换结果涉及的分区，其余分区不动（StarRocks ≥ 3.4）
INSERT OVERWRITE dim.dim_sup_staff_zip (
       staff_id,
       staff_no,
       tenant_id,
       org_id,
       position_id,
       staff_name,
       staff_status,
       create_time,
       update_time,
       org_name,
       org_path_desc,
       position_name,
       role_code_list_desc,
       role_name_list_desc,
       start_date,
       end_date,
       etl_time,
       travel_date
)
SELECT staff_id,
       staff_no,
       tenant_id,
       org_id,
       position_id,
       staff_name,
       staff_status,
       create_time,
       update_time,
       org_name,
       org_path_desc,
       position_name,
       role_code_list_desc,
       role_name_list_desc,
       start_date,
       end_date,
       etl_time,
       travel_date
FROM hive_catalog.dim.dim_sup_staff_zip
WHERE travel_date = '${bizdate}'
  AND end_date = '9999-12-31';   -- 只要当前版本：报表名称按当前版本显示，历史版本留在 Hive
