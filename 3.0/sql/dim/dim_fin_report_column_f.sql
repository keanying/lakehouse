-- ================================================================================================
-- dim.dim_fin_report_column_f  财务报表列定义
-- 依据：《3.0 通用财务报表 · 需求说明》v1.0（2026-11-24）
-- 业务规则：
--   · 人工维护，改列名 / 列顺序 / 某个归属列编码归哪一列只改这里，不发版（7.4）
--   · 列值 = 所含 measure_code 的 balance_effect_amt 合计：符号由归属规则 sign_qty 决定，本表不另设正负号（避免两处口径打架）
--   · 每个订单报表的每个归属列编码必须恰好挂在一个启用的期间列上（质检阻断）：漏挂则「期初 + 各列 ≠ 期末」，重复挂则重复计数
-- 性能：
--   · 码表，几十行；报表服务按报表取一次、按版本缓存
-- ================================================================================================

INSERT OVERWRITE TABLE dim.dim_fin_report_column_f                          -- 整表覆盖写入
SELECT report_code, column_code, measure_code, column_name, column_type, sort_no, column_desc,
       'ACTIVE' AS column_status,                                           -- 状态
       DATE_FORMAT(CURRENT_TIMESTAMP(), 'yyyy-MM-dd HH:mm:ss') AS etl_time  -- ETL 加载时间
FROM VALUES
        ('ADV_RECEIPT', 'adv_receipt_open_amt', '', '期初预收', 'OPEN', 1, '时点值：桶首日前一天日终的在途预收'),
        ('ADV_RECEIPT', 'adv_receipt_receive_amt', 'RECEIVE', '本期收', 'PERIOD', 2, '订单卖出收款（含授信）'),
        ('ADV_RECEIPT', 'adv_receipt_refund_amt', 'REFUND', '本期退', 'PERIOD', 3, '履约前退给下级（界面带负号：规则 sign_qty = −1）'),
        ('ADV_RECEIPT', 'adv_receipt_to_revenue_amt', 'TO_REVENUE', '转实收', 'PERIOD', 4, '核销 / 支付即结算转确认收入（界面带负号，原型 −240.00 标红）'),
        ('ADV_RECEIPT', 'adv_receipt_close_amt', '', '期末预收', 'CLOSE', 5, '时点值：桶末日日终在途预收 = 期初 + 各期间列'),
        ('ADV_PAYMENT', 'adv_payment_open_amt', '', '期初预付', 'OPEN', 1, '时点值：桶首日前一天日终的在途预付'),
        ('ADV_PAYMENT', 'adv_payment_pay_amt', 'PAY', '本期付', 'PERIOD', 2, '采购付给上级'),
        ('ADV_PAYMENT', 'adv_payment_return_amt', 'RETURN', '本期退回', 'PERIOD', 3, '上级退回（界面带负号）'),
        ('ADV_PAYMENT', 'adv_payment_to_cost_amt', 'TO_COST', '转实付', 'PERIOD', 4, '核销 / 支付即结算转确认成本（界面带负号）'),
        ('ADV_PAYMENT', 'adv_payment_close_amt', '', '期末预付', 'CLOSE', 5, '时点值：桶末日日终在途预付 = 期初 + 各期间列'),
        ('REVENUE', 'revenue_confirm_amt', 'CONFIRM', '履约收入', 'PERIOD', 1, '总额法，按实收单价 × 核销数量'),
        ('COST', 'cost_confirm_amt', 'CONFIRM', '成本结算', 'PERIOD', 1, '按买入单价')
    AS v(report_code, column_code, measure_code, column_name, column_type, sort_no, column_desc);
