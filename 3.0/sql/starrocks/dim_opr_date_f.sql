-- ================================================================================================
-- dim.dim_opr_date_f（StarRocks 服务副本）  日期维度
-- 依据：《3.0 通用财务报表 · 需求说明》v1.0（2026-11-24）
-- 业务规则：
--   · 用途：报表时间桶、按月下钻的月份首末日、关账期间首末日
--   · Hive 维表仍是唯一加工源；本表是同步出的只读副本，列与 Hive 同名同义，报表服务 / StarRocks 加工只读本表，不再经 hive_catalog 读外表
--   · 不分区，整表原子替换；不登记：日期维度 / 码表 / 规则表没有「哪一天的版本」之分，读到的总是最近一次完整同步的结果
--   · 同步漏跑由质检「维表服务副本与 Hive 一致」发现
-- 性能：
--   · 排序键 date_no = 报表 / 加工的关联键，按键取值走前缀索引；维表小，查询侧可广播
--   · 同步只读 Hive 当日一个分区（_f 读整表），INSERT OVERWRITE 先写临时分区再原子交换：同步中、同步失败都不影响正在跑的查询
-- ================================================================================================

-- ① 建表（一次性，上线前执行）：列与 Hive 同名同类型，排序键放最前
CREATE TABLE IF NOT EXISTS dim.dim_opr_date_f (
    date_no                  VARCHAR(64)     COMMENT '日期，格式 YYYYMMDD-与分区一致',
    date_code                STRING          COMMENT '日期，格式 yyyy-MM-dd',
    year_no                  INT             COMMENT '年，如 2026',
    quarter_no               INT             COMMENT '季度：1~4',
    month_no                 INT             COMMENT '月：1~12',
    week_of_year_no          INT             COMMENT 'ISO 周序号：1~53',
    weekday_no               INT             COMMENT '星期几：1-周一 … 7-周日',
    weekday_mask_code        STRING          COMMENT '星期位值：周一=1，周二=2，周三=4 … 周日=64（与价格点 weekday_mask 对应）',
    weekend_type             INT             COMMENT '是否周末：0-否，1-是',
    holiday_type             INT             COMMENT '日期类型：0-工作日，1-周末，2-法定节假日，3-调休上班日',
    holiday_name             STRING          COMMENT '节假日名称，如 国庆节',
    vacation_type            INT             COMMENT '是否寒暑假：0-否，1-寒假，2-暑假',
    season_type              INT             COMMENT '旺淡季：1-旺季，2-平季，3-淡季',
    week_start_date          STRING          COMMENT '所在自然周周一日期',
    month_start_date         STRING          COMMENT '所在自然月第一天',
    half_year_no             INT             COMMENT '半年：1-上半年，2-下半年',
    quarter_start_date       STRING          COMMENT '所在季度第一天，格式 yyyy-MM-dd',
    year_start_date          STRING          COMMENT '所在年第一天，格式 yyyy-MM-dd',
    holiday_period_code      STRING          COMMENT '所属节假日区间编码，关联 dim_opr_holiday_period_f',
    holiday_day_no           INT             COMMENT '节假日第 N 天（从 1 开始）',
    lunar_date_code          STRING          COMMENT '农历日期，如 正月初一（春节同比对齐用）',
    last_year_same_day_date  STRING          COMMENT '同比对齐日：假期内取去年同一假期第 N 天，否则取 364 天前（同星期），格式 yyyy-MM-dd',
    etl_time                 STRING          COMMENT 'ETL 加载时间，格式 yyyy-MM-dd HH:mm:ss'
)
DUPLICATE KEY (date_no)   -- 排序键 = 关联键
COMMENT '日期维度 · 服务副本（不分区，整表原子替换）'
DISTRIBUTED BY HASH (date_no)   -- 分桶数不写：按数据量自动定
PROPERTIES ("replication_num" = "3");

-- ② 同步（节点 sync.dim_opr_date_f，等 dq.dim_opr_date_f）：整表替换；INSERT OVERWRITE 原子生效，读的查询看到的要么全旧要么全新
INSERT OVERWRITE dim.dim_opr_date_f (
       date_no,
       date_code,
       year_no,
       quarter_no,
       month_no,
       week_of_year_no,
       weekday_no,
       weekday_mask_code,
       weekend_type,
       holiday_type,
       holiday_name,
       vacation_type,
       season_type,
       week_start_date,
       month_start_date,
       half_year_no,
       quarter_start_date,
       year_start_date,
       holiday_period_code,
       holiday_day_no,
       lunar_date_code,
       last_year_same_day_date,
       etl_time
)
SELECT date_no,
       date_code,
       year_no,
       quarter_no,
       month_no,
       week_of_year_no,
       weekday_no,
       weekday_mask_code,
       weekend_type,
       holiday_type,
       holiday_name,
       vacation_type,
       season_type,
       week_start_date,
       month_start_date,
       half_year_no,
       quarter_start_date,
       year_start_date,
       holiday_period_code,
       holiday_day_no,
       lunar_date_code,
       last_year_same_day_date,
       etl_time
FROM hive_catalog.dim.dim_opr_date_f;
