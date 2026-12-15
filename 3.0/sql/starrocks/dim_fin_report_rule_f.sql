-- ================================================================================================
-- dim.dim_fin_report_rule_f（StarRocks 服务副本）  财务报表归属规则
-- 依据：《3.0 通用财务报表 · 需求说明》v1.0（2026-11-24）
-- 业务规则：
--   · 用途：实时订单资金：归属规则（与离线同一张规则表）
--   · Hive 维表仍是唯一加工源；本表是同步出的只读副本，列与 Hive 同名同义，报表服务 / StarRocks 加工只读本表，不再经 hive_catalog 读外表
--   · 不分区，整表原子替换；不登记：日期维度 / 码表 / 规则表没有「哪一天的版本」之分，读到的总是最近一次完整同步的结果
--   · 同步漏跑由质检「维表服务副本与 Hive 一致」发现
-- 性能：
--   · 排序键 rule_code = 报表 / 加工的关联键，按键取值走前缀索引；维表小，查询侧可广播
--   · 同步只读 Hive 当日一个分区（_f 读整表），INSERT OVERWRITE 先写临时分区再原子交换：同步中、同步失败都不影响正在跑的查询
-- ================================================================================================

-- ① 建表（一次性，上线前执行）：列与 Hive 同名同类型，排序键放最前
CREATE TABLE IF NOT EXISTS dim.dim_fin_report_rule_f (
    rule_code          VARCHAR(64)     COMMENT '规则编码',
    source_type        STRING          COMMENT '来源：PAYMENT-支付记录，REFUND-退款明细，VERIFY-核销解冻，PAY_SETTLE-支付即结算，FUND_FLOW-资金流水',
    flow_type          STRING          COMMENT '资金流水类型（source_type=FUND_FLOW 时）：RECHARGE / PAYMENT / REFUND / FREEZE / UNFREEZE ',
    fee_item_code      STRING          COMMENT '费用项（资金流水 fee_item）',
    direction_type     STRING          COMMENT '方向（相对本方商户）：IN-收 / 流入，OUT-付 / 支出',
    frozen_event_type  STRING          COMMENT '冻结事件（解冻时）：VERIFY-核销触发（界面叫「结算」），REFUND-退款释放',
    report_code        STRING          COMMENT '归属报表：ADV_RECEIPT-预收，ADV_PAYMENT-预付，REVENUE-确认收入，COST-确认成本，EXPENSE-费用收支，BALANCE-仅',
    measure_code       STRING          COMMENT '归属列：RECEIVE-本期收，REFUND-本期退，TO_REVENUE-转实收（转确认收入），PAY-本期付，RETURN-本期退回，TO_COST-转实付',
    fee_type_name      STRING          COMMENT '费用类型（界面显示，原型「费用类型」列）：付款、退款、结算（核销解冻，界面不出现「解冻」二字）、充值/扣款、提现、应用套餐购买、手续费',
    sign_qty           INT             COMMENT '对归属报表余额的方向：1-增加，−1-减少，0-不影响',
    rule_desc          STRING          COMMENT '规则说明（对应需求条目）',
    confirm_status     STRING          COMMENT '确认状态：CONFIRMED-已确认，PENDING-待研发 / 产品确认',
    etl_time           STRING          COMMENT 'ETL 加载时间，格式 yyyy-MM-dd HH:mm:ss'
)
DUPLICATE KEY (rule_code)   -- 排序键 = 关联键
COMMENT '财务报表归属规则 · 服务副本（不分区，整表原子替换）'
DISTRIBUTED BY HASH (rule_code)   -- 分桶数不写：按数据量自动定
PROPERTIES ("replication_num" = "3");

-- ② 同步（节点 sync.dim_fin_report_rule_f，等 dq.dim_fin_report_rule_f）：整表替换；INSERT OVERWRITE 原子生效，读的查询看到的要么全旧要么全新
INSERT OVERWRITE dim.dim_fin_report_rule_f (
       rule_code,
       source_type,
       flow_type,
       fee_item_code,
       direction_type,
       frozen_event_type,
       report_code,
       measure_code,
       fee_type_name,
       sign_qty,
       rule_desc,
       confirm_status,
       etl_time
)
SELECT rule_code,
       source_type,
       flow_type,
       fee_item_code,
       direction_type,
       frozen_event_type,
       report_code,
       measure_code,
       fee_type_name,
       sign_qty,
       rule_desc,
       confirm_status,
       etl_time
FROM hive_catalog.dim.dim_fin_report_rule_f;
