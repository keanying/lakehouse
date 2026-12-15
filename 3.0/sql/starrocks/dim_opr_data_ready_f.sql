-- ================================================================================================
-- dim.dim_opr_data_ready_f  数据就绪登记
-- 依据：《3.0 通用财务报表 · 需求说明》v1.0（2026-11-24）
-- 业务规则：
--   · 一张表的一天只有「质检通过 + 同步完成」才登记 READY；报表服务只用 READY 的日期，不读半成品分区
--   · 重跑 / 补数：先把该表（及自依赖的下游快照）从重跑起始日起标 STALE，重跑完逐日重新登记 READY；期间报表自动退回更早的 READY 快照并回放明细，结果不缺不错
--   · 快照保留（近 62 天日快照 + 每月末）：先删登记，次日再删分区——删分区时已没有查询会选到它
--   · 登记不读业务表：行数、质检规则数、批次号都由调度从上游节点回传
-- 性能：
--   · 主键表，按（表, 日期）点查 / 取 MAX，几千行；报表服务每次查询 1～4 条前置查询，均走主键前缀
-- ================================================================================================

-- ① 登记：每张表每天一次（节点 ready.<表>），上游 = 该表的同步节点（维表 = 质检节点）；主键表，同主键再登记即覆盖
INSERT INTO dim.dim_opr_data_ready_f (                      -- 写入 StarRocks 目标表
    table_name,                                             -- 登记的表（库.表）
    biz_date,                                               -- 业务日期
    ready_status,                                           -- 就绪状态
    row_qty,                                                -- 该分区同步后的行数
    dq_rule_qty,                                            -- 本次通过的阻断级质检规则数
    version_no,                                             -- 登记版本
    batch_no,                                               -- 调度批次号（调度实例 ID）
    source_table_name,                                      -- 来源离线表（库.表）
    publish_time,                                           -- 最近一次登记（发布）或标记时间
    etl_time                                                -- ETL 加载时间
)
SELECT '${table_name}'                    AS table_name,    -- 登记的表（库.表）
       '${bizdate}'                       AS biz_date,      -- 业务日期
       'READY'                            AS ready_status,  -- 就绪状态
       ${row_qty}                         AS row_qty,       -- 该分区同步后的行数｜同步任务回传的写入行数
       ${dq_rule_qty}                     AS dq_rule_qty,   -- 本次通过的阻断级质检规则数｜质检节点回传的通过规则数
       COALESCE(MAX(r.version_no), 0) + 1 AS version_no,    -- 登记版本｜重跑过则 > 1
       '${batch_no}'                      AS batch_no,      -- 调度批次号（调度实例 ID）
       '${source_table_name}'             AS source_table_name,  -- 来源离线表（库.表）
       DATE_FORMAT(NOW(), '%Y-%m-%d %H:%i:%s') AS publish_time,  -- 最近一次登记（发布）或标记时间
       DATE_FORMAT(NOW(), '%Y-%m-%d %H:%i:%s') AS etl_time  -- ETL 加载时间
FROM (SELECT 1 AS one) d
LEFT JOIN dim.dim_opr_data_ready_f r                        -- 关联「数据就绪登记」
       ON r.table_name = '${table_name}' AND r.biz_date = '${bizdate}';

-- ② 重跑 / 补数前：该表及其自依赖下游（在途快照、账户余额快照按 T-1 递推）从重跑起始日起全部标 STALE；重跑完成后由 ① 逐日改回 READY
UPDATE dim.dim_opr_data_ready_f
SET ready_status = 'STALE',
    publish_time = DATE_FORMAT(NOW(), '%Y-%m-%d %H:%i:%s'),
    etl_time = DATE_FORMAT(NOW(), '%Y-%m-%d %H:%i:%s')
WHERE table_name IN (${rerun_tables})                       -- 调度传入：重跑的表 + 下游快照，如 'dwd.dwd_fin_merchant_order_fund_rt', 'dws.dws_fin_merchant_unsettled_df'
  AND biz_date >= '${rerun_from}';

-- ③ 快照保留：近 62 天日快照 + 每月末日快照（月末取日期维度表），其余先删登记；分区由次日的清理任务删除（只删「已无登记且早于 63 天」的分区）
DELETE FROM dim.dim_opr_data_ready_f
WHERE table_name IN ('dws.dws_fin_merchant_unsettled_df', 'dws.dws_fin_account_balance_df')
  AND biz_date < DATE_FORMAT(DATE_SUB(STR_TO_DATE('${bizdate}', '%Y%m%d'), INTERVAL 62 DAY), '%Y%m%d')
  AND biz_date NOT IN (
      SELECT MAX(date_no)                                   -- 每月最后一天
      FROM hive_catalog.dim.dim_opr_date_f
      GROUP BY month_start_date                             -- 按粒度键汇总
  );
