-- ================================================================================================
-- dws.dws_fin_account_balance_df  账户余额日快照
-- 依据：《3.0 通用财务报表 · 需求说明》v1.0（2026-11-24）
-- 业务规则：
--   · 粒度：1 行 = 1 个账户 × 1 日；可用 / 冻结余额取账户表日终值，期初 / 期末余额取资金流水上的余额（5.7）
--   · 期初 = 当日第一笔流水的变动前余额，期末 = 当日最后一笔流水的变动后余额；先后按流水主键 flow_id（源库自增 = 记账顺序）
--   · 当日没有流水的账户：期初 = 期末 = 昨日期末（余额没动）；从没有过流水的账户期初 / 期末为空（报表按 0 汇总）
--   · 上线首日先执行一次 ⓪ 初始化，写出上线前一天的期末作为起点；之后每天只做 ① 增量
-- 性能：
--   · 日常只读：今日流水一个分区 + 今日账户表一个分区 + 昨日快照一个分区；不再每天把资金流水全部历史分区按账户汇总一遍
--   · 流水按账户一次聚合（MIN_BY / MAX_BY），三份数据都是一账户一行，直接按账户关联
-- ================================================================================================

-- ⓪ 上线初始化（只执行一次，${init_date} = 上线前一天）：用流水全部历史算出当天的日终余额，作为 ① 的「昨日快照」起点
--    初始化分区只当起点用，期初列同期末
INSERT OVERWRITE TABLE dws.dws_fin_account_balance_df PARTITION (travel_date = '${init_date}')
SELECT COALESCE(b.account_no, f.account_no)                    AS account_no,
       b.available_balance_amt,
       b.frozen_balance_amt,
       f.last_after_amt                                         AS opening_balance_amt,
       f.last_after_amt                                         AS closing_balance_amt,
       DATE_FORMAT(CURRENT_TIMESTAMP(), 'yyyy-MM-dd HH:mm:ss')  AS etl_time
FROM (SELECT account_no, available_balance_amt, frozen_balance_amt
      FROM dwd.dwd_fin_account_balance_df WHERE travel_date = '${init_date}') b
FULL OUTER JOIN (SELECT account_no, MAX_BY(balance_after_amt, flow_id) AS last_after_amt   -- 截至当天最后一笔流水的变动后余额
                 FROM dwd.dwd_fin_fund_flow_di WHERE travel_date <= '${init_date}'
                 GROUP BY account_no) f
  ON f.account_no = b.account_no;

-- ① 日常（每天一次）：昨日快照 + 今日流水
WITH f AS (   -- 今日流水：每个账户首笔的变动前余额、末笔的变动后余额
    SELECT account_no,
           MIN_BY(balance_before_amt, flow_id) AS first_before_amt,
           MAX_BY(balance_after_amt, flow_id)  AS last_after_amt
    FROM dwd.dwd_fin_fund_flow_di
    WHERE travel_date = '${bizdate}'
    GROUP BY account_no
),
b AS (   -- 今日账户表日终余额（全量账户）
    SELECT account_no, available_balance_amt, frozen_balance_amt
    FROM dwd.dwd_fin_account_balance_df
    WHERE travel_date = '${bizdate}'
),
p AS (   -- 昨日快照：只要期末
    SELECT account_no, closing_balance_amt
    FROM dws.dws_fin_account_balance_df
    WHERE travel_date = DATE_FORMAT(DATE_SUB(TO_DATE('${bizdate}', 'yyyyMMdd'), 1), 'yyyyMMdd')
)
INSERT OVERWRITE TABLE dws.dws_fin_account_balance_df PARTITION (travel_date = '${bizdate}')
SELECT
    COALESCE(b.account_no, f.account_no, p.account_no)          AS account_no,   -- 三份任一有即保留（销户但昨日还有余额的账户不丢）
    b.available_balance_amt,                                     -- 可用余额（账户表日终值）
    b.frozen_balance_amt,                                        -- 冻结余额（账户表日终值）
    COALESCE(f.first_before_amt, p.closing_balance_amt)          AS opening_balance_amt,   -- 期初：今日首笔变动前；无流水 = 昨日期末
    COALESCE(f.last_after_amt, p.closing_balance_amt)            AS closing_balance_amt,   -- 期末：今日末笔变动后；无流水 = 昨日期末
    DATE_FORMAT(CURRENT_TIMESTAMP(), 'yyyy-MM-dd HH:mm:ss') AS etl_time
FROM b
FULL OUTER JOIN f ON f.account_no = b.account_no
FULL OUTER JOIN p ON p.account_no = COALESCE(b.account_no, f.account_no);

