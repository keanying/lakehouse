-- ================================================================================================
-- dim.dim_fin_report_column_f（StarRocks 服务副本）  财务报表列定义
-- 依据：《3.0 通用财务报表 · 需求说明》v1.0（2026-11-24）
-- 业务规则：
--   · 用途：报表服务：五张报表的列定义（拼汇总 / 下钻 SQL 前取一次，按版本缓存）
--   · Hive 维表仍是唯一加工源；本表是同步出的只读副本，列与 Hive 同名同义，报表服务 / StarRocks 加工只读本表，不再经 hive_catalog 读外表
--   · 不分区，整表原子替换；不登记：日期维度 / 码表 / 规则表没有「哪一天的版本」之分，读到的总是最近一次完整同步的结果
--   · 同步漏跑由质检「维表服务副本与 Hive 一致」发现
-- 性能：
--   · 排序键 report_code, column_code = 报表 / 加工的关联键，按键取值走前缀索引；维表小，查询侧可广播
--   · 同步只读 Hive 当日一个分区（_f 读整表），INSERT OVERWRITE 先写临时分区再原子交换：同步中、同步失败都不影响正在跑的查询
-- ================================================================================================

-- ① 建表（一次性，上线前执行）：列与 Hive 同名同类型，排序键放最前
CREATE TABLE IF NOT EXISTS dim.dim_fin_report_column_f (
    report_code     VARCHAR(64)     COMMENT '报表：ADV_RECEIPT-预收，ADV_PAYMENT-预付，REVENUE-确认收入，COST-确认成本，EXPENSE-费用收支，BALANCE-仅余额',
    column_code     VARCHAR(64)     COMMENT '列编码 = 报表服务返回的字段名（小写字母 / 数字 / 下划线，会拼进 SQL，服务端按白名单格式校验）',
    measure_code    STRING          COMMENT '该列汇总的归属列编码：订单：RECEIVE-本期收，REFUND-本期退，TO_REVENUE-转实收（转确认收入），PAY-本期付，RETURN-本期退回，T',
    column_name     STRING          COMMENT '界面列名（同一列各行相同）',
    column_type     STRING          COMMENT '列类型：OPEN-期初（时点值），PERIOD-期间值（期初 + 各期间列 = 期末），CLOSE-期末（时点值），ITEM-其中项（某期间列的组成部分，不参与',
    direction_type  STRING          COMMENT '取数方向（只用于资金报表，读资金流水 change_amt）：IN-只取流入，OUT-只取流出并取正数',
    sort_no         INT             COMMENT '列顺序（同一列各行相同）',
    column_desc     STRING          COMMENT '口径说明（页面列头提示）',
    column_status   STRING          COMMENT '状态：ACTIVE-启用，INACTIVE-停用（停用即从报表撤下，不删行，留痕）',
    etl_time        STRING          COMMENT 'ETL 加载时间，格式 yyyy-MM-dd HH:mm:ss'
)
DUPLICATE KEY (report_code, column_code)   -- 排序键 = 关联键
COMMENT '财务报表列定义 · 服务副本（不分区，整表原子替换）'
DISTRIBUTED BY HASH (report_code)   -- 分桶数不写：按数据量自动定
PROPERTIES ("replication_num" = "3");

-- ② 同步（节点 sync.dim_fin_report_column_f，等 dq.dim_fin_report_column_f）：整表替换；INSERT OVERWRITE 原子生效，读的查询看到的要么全旧要么全新
INSERT OVERWRITE dim.dim_fin_report_column_f (
       report_code,
       column_code,
       measure_code,
       column_name,
       column_type,
       direction_type,
       sort_no,
       column_desc,
       column_status,
       etl_time
)
SELECT report_code,
       column_code,
       measure_code,
       column_name,
       column_type,
       direction_type,
       sort_no,
       column_desc,
       column_status,
       etl_time
FROM hive_catalog.dim.dim_fin_report_column_f;
