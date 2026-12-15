-- ================================================================================================
-- dim.dim_fin_period_close_f  会计期间关账
-- 依据：《3.0 通用财务报表 · 需求说明》v1.0（2026-11-24）
-- 业务规则：
--   · 期间 = 日期维度表的自然月；顺序关账：上月未关不能关本月（关账检查）
--   · 关账检查（gate 节点，阻断）：期间内每天受控表都已登记 READY、待归类流水清零、上期已关；通过后回传控制数
--   · 关账后：补数守卫拒绝起始日落在已关期间的重跑；同步不覆盖已关日期；更正只能走重述（调整行过账到当期）
--   · 反关账：只能反关最近一个已关期间，须审批（原因写 reopen_reason_desc），处理完重新关账（version_no + 1）
-- 性能：
--   · 主键表，每月 4 行；报表服务前置查询按 close_status 取 MAX(period_end_date)
-- ================================================================================================
-- 置空列：多个源表 UNION ALL 归一时，某源表没有的字段置空（各源表字段对照见各分支）

-- ① 开期（月度关账工作流第一步）：为待关期间登记受控表；已登记的不动（主键表 INSERT 会覆盖，所以只插缺的）
INSERT INTO dim.dim_fin_period_close_f (period_code, table_name, period_start_date, period_end_date, close_status, row_qty, control_amt,  -- 写入 StarRocks 目标表
                                        close_time, close_batch_no, reopen_reason_desc, version_no, etl_time)
SELECT p.period_code,                                                -- 会计期间
       t.table_name,                                                 -- 受控表（库.表）
       p.period_start_date,                                          -- 期间首日 yyyyMMdd
       p.period_end_date,                                            -- 期间末日 yyyyMMdd
       'OPEN'                                    AS close_status,    -- 关账状态
       0                                         AS row_qty,         -- 控制数 · 行数：此源表无此字段，置空
       0                                         AS control_amt,     -- 控制数 · 金额：此源表无此字段，置空
       NULL                                      AS close_time,      -- 最近一次关账时间 yyyy-MM-dd HH：此源表无此字段，置空
       NULL                                      AS close_batch_no,  -- 关账批次号（调度实例 ID）：此源表无此字段，置空
       NULL                                      AS reopen_reason_desc,  -- 反关账原因（审批单号 + 说明）：此源表无此字段，置空
       0                                         AS version_no,      -- 关账次数：此源表无此字段，置空
       DATE_FORMAT(NOW(), '%Y-%m-%d %H:%i:%s')   AS etl_time         -- ETL 加载时间
FROM (
    SELECT '${period_code}' AS period_code,                          -- 会计期间
           MIN(date_no) AS period_start_date,                        -- 期间首日 yyyyMMdd
           MAX(date_no) AS period_end_date                           -- 期间末日 yyyyMMdd｜期间首末日取日期维度表
    FROM hive_catalog.dim.dim_opr_date_f
    WHERE REPLACE(LEFT(month_start_date, 7), '-', '') = '${period_code}'
) p
CROSS JOIN (
    SELECT 'dwd.dwd_fin_merchant_order_fund_rt' AS table_name        -- 受控表（库.表）
    UNION ALL
    SELECT 'dwd.dwd_fin_fund_flow_rt' AS table_name                  -- 受控表（库.表）
    UNION ALL
    SELECT 'dws.dws_fin_merchant_unsettled_df' AS table_name         -- 受控表（库.表）
    UNION ALL
    SELECT 'dws.dws_fin_account_balance_df' AS table_name            -- 受控表（库.表）
) t
LEFT JOIN dim.dim_fin_period_close_f e                               -- 关联「会计期间关账」
       ON e.period_code = p.period_code AND e.table_name = t.table_name  -- 按 period_code、table_name 关联
WHERE e.period_code IS NULL;

-- ② 关账（关账检查全部通过后，按受控表逐张执行）：写控制数，状态 → CLOSED
UPDATE dim.dim_fin_period_close_f
SET close_status = 'CLOSED',
    row_qty = ${row_qty},                                            -- 关账检查节点回传
    control_amt = ${control_amt},                                    -- 关账检查节点回传
    close_time = DATE_FORMAT(NOW(), '%Y-%m-%d %H:%i:%s'),
    close_batch_no = '${batch_no}',
    version_no = version_no + 1,
    etl_time = DATE_FORMAT(NOW(), '%Y-%m-%d %H:%i:%s')
WHERE period_code = '${period_code}'
  AND table_name = '${table_name}'
  AND close_status IN ('OPEN', 'REOPENED');

-- ③ 反关账（审批后人工触发，不在调度里）：只能反关最近一个已关期间；之后允许补数，处理完重新走 ①②
UPDATE dim.dim_fin_period_close_f
SET close_status = 'REOPENED',
    reopen_reason_desc = '${reopen_reason}',                         -- 审批单号 + 原因
    etl_time = DATE_FORMAT(NOW(), '%Y-%m-%d %H:%i:%s')
WHERE period_code = '${period_code}'
  AND close_status = 'CLOSED'
  AND period_code = (SELECT MAX(period_code) FROM dim.dim_fin_period_close_f WHERE close_status = 'CLOSED');
