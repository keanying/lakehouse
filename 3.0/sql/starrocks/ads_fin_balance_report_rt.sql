-- ================================================================================================
-- ads.ads_fin_balance_report_rt  余额报表（服务表 · 日 × 账本）
-- 依据：《3.0 通用财务报表 · 需求说明》v1.0（2026-11-24）
-- 业务规则：
--   · 与离线 ads_fin_balance_report_di 同一表结构；今日由实时余额明细按日 × 账本汇总，T+1 离线跑完后同步覆盖该日分区
--   · 期初 = 当日第一笔流水的变动前余额，期末 = 最后一笔的变动后余额（快照值，5.7）；当日无流水的账本不出行，查询时取最近有数日顺延
-- 性能：
--   · StarRocks 定时任务 1 分钟一次，只扫余额明细今日分区
-- ================================================================================================
-- ① 实时：每分钟重算处理窗口（今日；零点后 10 分钟内含昨日收尾），只覆盖结果里出现的 travel_date 分区
--    余额明细今日分区按账本汇总
SUBMIT TASK ads_fin_balance_report_rt_task   -- StarRocks 定时任务（实时服务表重算）
SCHEDULE EVERY (INTERVAL 1 MINUTE)   -- 每分钟执行一次
PROPERTIES ("session.dynamic_overwrite" = "true")                                 -- 动态覆盖：只替换本次结果涉及的日分区，历史分区不动（StarRocks ≥ 3.4；低版本改为按分区名覆盖）
AS   -- 任务内容
INSERT OVERWRITE ads.ads_fin_balance_report_rt (   -- 写入目标表（列清单与离线表一致）
       merchant_tenant_id,                                                        -- 本方商户租户ID
       account_no,                                                                -- 账本
       balance_open_amt,                                                          -- 期初余额（日快照）
       balance_in_amt,                                                            -- 资金流入
       balance_out_amt,                                                           -- 资金流出
       balance_close_amt,                                                         -- 期末余额（日快照）
       recharge_amt,                                                              -- 其中充值
       withdraw_amt,                                                              -- 其中提现
       expense_income_amt,                                                        -- 费用收入（二期 · 费用收支报表）
       expense_out_amt,                                                           -- 费用支出（二期 · 费用收支报表）
       unclassified_flow_qty,                                                     -- 待归类流水笔数（应为 0）
       travel_date,                                                               -- 数据日期
       etl_time                                                                   -- ETL 加载时间
)
WITH res AS (                                                                     -- 结果列与离线 ads_fin_balance_report_di 同名同义
    SELECT travel_date, merchant_tenant_id, account_no,   -- 数据日期分区、本方商户租户ID、账户编号
           MIN_BY(balance_before_amt, flow_time)                         AS balance_open_amt,  -- 期初余额（日快照）｜期初：当日第一笔的变动前余额
           SUM(balance_in_amt)                                           AS balance_in_amt,  -- 资金流入
           SUM(balance_out_amt)                                          AS balance_out_amt,  -- 资金流出
           MAX_BY(balance_after_amt, flow_time)                          AS balance_close_amt,  -- 期末余额（日快照）｜期末：当日最后一笔的变动后余额
           SUM(IF(flow_type = 'RECHARGE' AND change_amt > 0, change_amt, 0))    AS recharge_amt,  -- 其中充值
           SUM(IF(flow_type = 'WITHDRAW' AND change_amt < 0, -change_amt, 0))   AS withdraw_amt,  -- 其中提现
           SUM(IF(report_code = 'EXPENSE' AND change_amt > 0, change_amt, 0))   AS expense_income_amt,  -- 费用收入（二期 · 费用收支报表）｜费用收入
           SUM(IF(report_code = 'EXPENSE' AND change_amt < 0, -change_amt, 0))  AS expense_out_amt,  -- 费用支出（二期 · 费用收支报表）｜费用支出
           SUM(IF(report_code = 'UNCLASSIFIED', 1, 0))                   AS unclassified_flow_qty,  -- 待归类流水笔数（应为 0）
           DATE_FORMAT(NOW(), '%Y-%m-%d %H:%i:%s')                                                      AS etl_time  -- ETL 加载时间｜本次重算时间
    FROM dwd.dwd_fin_fund_flow_rt   -- 读「商户余额明细（服务表：今日实时 + 历史 T+1 覆盖）」
    WHERE travel_date >= DATE_FORMAT(DATE_SUB(NOW(), INTERVAL 10 MINUTE), '%Y%m%d')  -- 只处理今日
    GROUP BY travel_date, merchant_tenant_id, account_no                          -- 按粒度键汇总
)
SELECT merchant_tenant_id,                                                        -- 本方商户租户ID
       account_no,                                                                -- 账本
       balance_open_amt,                                                          -- 期初余额（日快照）
       balance_in_amt,                                                            -- 资金流入
       balance_out_amt,                                                           -- 资金流出
       balance_close_amt,                                                         -- 期末余额（日快照）
       recharge_amt,                                                              -- 其中充值
       withdraw_amt,                                                              -- 其中提现
       expense_income_amt,                                                        -- 费用收入（二期 · 费用收支报表）
       expense_out_amt,                                                           -- 费用支出（二期 · 费用收支报表）
       unclassified_flow_qty,                                                     -- 待归类流水笔数（应为 0）
       travel_date,                                                               -- 数据日期
       etl_time                                                                   -- ETL 加载时间｜按离线表字段顺序输出（两表结构完全一致）
FROM res;   -- 读上一步 res（结果（列名与离线一致））

-- ② 离线 T+1 同步覆盖：离线 ads.ads_fin_balance_report_di 当日分区跑完且质检通过后执行（离线调度的下游节点）
--    覆盖前先做实时 / 离线对账（差异记日志告警，以离线为准），再整体替换该日分区；今日之后的实时重算从覆盖后的结果起算
SET dynamic_overwrite = true;   -- 动态覆盖：只替换结果涉及的日分区
INSERT OVERWRITE ads.ads_fin_balance_report_rt (   -- 写入目标表（列清单与离线表一致）
       merchant_tenant_id,                                                        -- 本方商户租户ID
       account_no,                                                                -- 账本
       balance_open_amt,                                                          -- 期初余额（日快照）
       balance_in_amt,                                                            -- 资金流入
       balance_out_amt,                                                           -- 资金流出
       balance_close_amt,                                                         -- 期末余额（日快照）
       recharge_amt,                                                              -- 其中充值
       withdraw_amt,                                                              -- 其中提现
       expense_income_amt,                                                        -- 费用收入（二期 · 费用收支报表）
       expense_out_amt,                                                           -- 费用支出（二期 · 费用收支报表）
       unclassified_flow_qty,                                                     -- 待归类流水笔数（应为 0）
       travel_date,                                                               -- 数据日期
       etl_time                                                                   -- ETL 加载时间
)
SELECT merchant_tenant_id,                                                        -- 本方商户租户ID
       account_no,                                                                -- 账本
       balance_open_amt,                                                          -- 期初余额（日快照）
       balance_in_amt,                                                            -- 资金流入
       balance_out_amt,                                                           -- 资金流出
       balance_close_amt,                                                         -- 期末余额（日快照）
       recharge_amt,                                                              -- 其中充值
       withdraw_amt,                                                              -- 其中提现
       expense_income_amt,                                                        -- 费用收入（二期 · 费用收支报表）
       expense_out_amt,                                                           -- 费用支出（二期 · 费用收支报表）
       unclassified_flow_qty,                                                     -- 待归类流水笔数（应为 0）
       travel_date,                                                               -- 数据日期
       etl_time                                                                   -- ETL 加载时间
FROM hive_catalog.ads.ads_fin_balance_report_di   -- 读Hive 外表「余额报表（日 × 账本）」
WHERE travel_date = '${bizdate}';                                                 -- 只取当日分区
