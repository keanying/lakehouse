-- ================================================================================================
-- dim.dim_fin_report_column_f  财务报表列定义
-- 依据：《3.0 通用财务报表 · 需求说明》v1.0（2026-11-24）
-- 业务规则：
--   · 人工维护，改列名 / 列顺序 / 某个归属列编码归哪一列只改这里，不发版（7.4）
--   · 订单报表：列值 = 所含 measure_code 的 balance_effect_amt 合计，符号由归属规则 sign_qty 决定，本表不另设正负号（避免两处口径打架）
--   · 资金报表：列值 = 所含 measure_code 的资金流水 change_amt，按 direction_type 只取流入 / 只取流出（取正）；* = 报表范围内全部流水
--   · 每个订单报表的每个归属列编码必须恰好挂在一个启用的期间列上（质检阻断）：漏挂则「期初 + 各列 ≠ 期末」，重复挂则重复计数
-- 性能：
--   · 码表，几十行；报表服务按报表取一次、按版本缓存
-- ================================================================================================

INSERT OVERWRITE TABLE dim.dim_fin_report_column_f  -- 整表覆盖写入
SELECT report_code, column_code, measure_code, column_name, column_type, direction_type, sort_no, column_desc,
       'ACTIVE' AS column_status,                   -- 状态
       DATE_FORMAT(CURRENT_TIMESTAMP(), 'yyyy-MM-dd HH:mm:ss') AS etl_time  -- ETL 加载时间
FROM VALUES
        ('ADV_RECEIPT', 'adv_receipt_open_amt', '', '期初预收', 'OPEN', '', 1, '时点值：桶首日前一天日终的在途预收'),
        ('ADV_RECEIPT', 'adv_receipt_receive_amt', 'RECEIVE', '本期收', 'PERIOD', '', 2, '订单卖出收款（含授信）'),
        ('ADV_RECEIPT', 'adv_receipt_refund_amt', 'REFUND', '本期退', 'PERIOD', '', 3, '履约前退给下级（界面带负号：规则 sign_qty = −1）'),
        ('ADV_RECEIPT', 'adv_receipt_to_revenue_amt', 'TO_REVENUE', '转实收', 'PERIOD', '', 4, '核销 / 支付即结算转确认收入（界面带负号，原型 −240.00 标红）'),
        ('ADV_RECEIPT', 'adv_receipt_close_amt', '', '期末预收', 'CLOSE', '', 5, '时点值：桶末日日终在途预收 = 期初 + 各期间列'),
        ('ADV_PAYMENT', 'adv_payment_open_amt', '', '期初预付', 'OPEN', '', 1, '时点值：桶首日前一天日终的在途预付'),
        ('ADV_PAYMENT', 'adv_payment_pay_amt', 'PAY', '本期付', 'PERIOD', '', 2, '采购付给上级'),
        ('ADV_PAYMENT', 'adv_payment_return_amt', 'RETURN', '本期退回', 'PERIOD', '', 3, '上级退回（界面带负号）'),
        ('ADV_PAYMENT', 'adv_payment_to_cost_amt', 'TO_COST', '转实付', 'PERIOD', '', 4, '核销 / 支付即结算转确认成本（界面带负号）'),
        ('ADV_PAYMENT', 'adv_payment_close_amt', '', '期末预付', 'CLOSE', '', 5, '时点值：桶末日日终在途预付 = 期初 + 各期间列'),
        ('REVENUE', 'revenue_confirm_amt', 'CONFIRM', '履约收入', 'PERIOD', '', 1, '总额法，按实收单价 × 核销数量'),
        ('COST', 'cost_confirm_amt', 'CONFIRM', '成本结算', 'PERIOD', '', 1, '按买入单价'),
        ('BALANCE', 'balance_open_amt', '', '期初余额', 'OPEN', '', 1, '时点值：桶首日前一天日终的账户可用余额（账户余额快照 + 之后的流水）'),
        ('BALANCE', 'balance_in_amt', '*', '资金流入', 'PERIOD', 'IN', 2, '本方账本全部流水中的流入（change_amt > 0）'),
        ('BALANCE', 'balance_out_amt', '*', '资金流出', 'PERIOD', 'OUT', 3, '本方账本全部流水中的流出（取正数）'),
        ('BALANCE', 'balance_close_amt', '', '期末余额', 'CLOSE', '', 4, '时点值：桶末日日终余额 = 期初 + 流入 − 流出'),
        ('BALANCE', 'recharge_amt', 'RECHARGE', '其中充值', 'ITEM', 'IN', 5, '资金流入中的充值'),
        ('BALANCE', 'withdraw_amt', 'WITHDRAW', '其中提现', 'ITEM', 'OUT', 6, '资金流出中的提现（取正数）'),
        ('EXPENSE', 'expense_income_amt', 'INCOME', '费用收入', 'PERIOD', 'IN', 1, '归属费用收支的流入（如手续费退回）'),
        ('EXPENSE', 'expense_out_amt', 'EXPENSE', '费用支出', 'PERIOD', 'OUT', 2, '归属费用收支的流出（手续费、应用套餐购买，取正数）')
    AS v(
        report_code,                                -- 报表
        column_code,                                -- 列编码 = 报表服务返回的字段名
        measure_code,                               -- 该列汇总的归属列编码
        column_name,                                -- 界面列名（同一列各行相同）
        column_type,                                -- 列类型
        direction_type,                             -- 取数方向
        sort_no,                                    -- 列顺序（同一列各行相同）
        column_desc                                 -- 口径说明（页面列头提示）
    );
