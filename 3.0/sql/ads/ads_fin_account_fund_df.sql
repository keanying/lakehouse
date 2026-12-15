-- ================================================================================================
-- ads.ads_fin_account_fund_df  账户资金看板
-- 依据：《3.0 通用财务报表 · 需求说明》v1.0（2026-11-24）
-- 业务规则：
--   · 粒度：1 行 = 1 个账户 × 1 日；余额取账户余额日快照，提现取当日的账户资金日汇总（列名带「日」的都是当天发生，不是累计）
--   · 当日没有提现的账户，提现金额 / 笔数记 0
--   · 待确认：授信额度 / 已用授信的来源（分销关系授信快照）按分销关系记，没有账户编号，无法落到账户粒度；研发确认「授信对应哪个账户」之前两列留空，不再像旧版那样把全部授信汇成一行账户编号为空的数据
-- 性能：
--   · 只读两张日表的当日分区（旧版把账户资金日汇总的全部历史分区按账户汇总，既慢又把「日」指标算成了累计）
-- ================================================================================================

WITH w AS (   -- 当日提现：账户资金日汇总按账户合并各流水类型
    SELECT account_no,
           SUM(withdraw_apply_amt)   AS withdraw_apply_amt,
           SUM(withdraw_success_amt) AS withdraw_success_amt,
           SUM(withdraw_fail_qty)    AS withdraw_fail_qty
    FROM dws.dws_fin_account_flow_di
    WHERE travel_date = '${bizdate}'
    GROUP BY account_no
),
b AS (   -- 当日账户余额快照（全部账户，一账户一行）
    SELECT account_no, available_balance_amt, frozen_balance_amt
    FROM dws.dws_fin_account_balance_df
    WHERE travel_date = '${bizdate}'
)
INSERT OVERWRITE TABLE ads.ads_fin_account_fund_df PARTITION (travel_date = '${bizdate}')
SELECT
    COALESCE(b.account_no, w.account_no)          AS account_no,
    b.available_balance_amt,                      -- 可用余额（日终）
    b.frozen_balance_amt,                         -- 冻结余额（日终）
    CAST(NULL AS DECIMAL(18,6))                   AS credit_limit_amt,       -- 待确认：授信按分销关系记，缺账户映射
    CAST(NULL AS DECIMAL(18,6))                   AS credit_used_amt,        -- 待确认：同上
    COALESCE(w.withdraw_apply_amt, 0)             AS withdraw_apply_amt,     -- 当日提现申请金额
    COALESCE(w.withdraw_success_amt, 0)           AS withdraw_success_amt,   -- 当日提现成功金额
    COALESCE(w.withdraw_fail_qty, 0)              AS withdraw_fail_qty,      -- 当日提现失败笔数
    DATE_FORMAT(CURRENT_TIMESTAMP(), 'yyyy-MM-dd HH:mm:ss') AS etl_time
FROM b
FULL OUTER JOIN w ON w.account_no = b.account_no;

