-- ================================================================================================
-- dim.dim_opr_data_ready_f  数据就绪登记
-- 依据：《3.0 通用财务报表 · 需求说明》v1.0（2026-11-24）
-- 业务规则：
--   · 一张表的一天只有「质检通过 + 同步完成」才登记 READY；报表服务只用 READY 的日期，不读半成品分区
--   · 重跑 / 补数：先把该表（及自依赖的下游快照）从重跑起始日起标 STALE，重跑完逐日重新登记 READY；期间报表自动退回更早的 READY 快照并回放明细，结果不缺不错
--   · 快照保留（近 62 天日快照 + 每月末）、维表服务副本保留（最近 N 个就绪分区）：先摘登记，次日再删分区——删分区时已没有查询会选到它
--   · 登记不读业务表：行数、质检规则数、批次号都由调度从上游节点回传
-- 性能：
--   · 主键表，按（表, 日期）点查 / 取 MAX，几千行；报表服务每次查询 1～4 条前置查询，均走主键前缀
-- ================================================================================================

-- ① 登记：每张表每天一次（节点 ready.<表>），上游 = 该表的同步节点 sync.<表>（服务表 / 快照 / 维表服务副本）；主键表，同主键再登记即覆盖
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
WHERE table_name IN (${rerun_tables})                       -- 调度传入：重跑的表 + 下游快照，如 'dwd.dwd_fin_merchant_order_fund_r_di', 'dws.dws_fin_merchant_unsettled_df'
  AND biz_date >= '${rerun_from}';

-- ③ 删分区（保留任务第一步，先于 ④ ⑤ 执行）：列出「已没有登记、且早于该表最近登记日」的分区，调度逐行执行 ALTER TABLE <表> DROP PARTITION <分区>
--    摘登记（④ ⑤）与删分区错开一天：今天摘掉登记的分区明天才删，此前已取到该日期的查询仍能读完
--    不删：仍有登记的（READY / STALE 重跑中）；晚于最近登记日的（今天刚同步、还没登记）
SELECT p.DB_NAME, p.TABLE_NAME, p.PARTITION_NAME            -- StarRocks 自动分区命名：p + travel_date
FROM information_schema.partitions_meta p                   -- 分区元数据（StarRocks ≥ 3.1）
JOIN (
    SELECT table_name, MAX(biz_date) AS last_date           -- 该表最近登记日
    FROM dim.dim_opr_data_ready_f
    WHERE table_name IN (
        'dws.dws_fin_merchant_unsettled_df',
        'dws.dws_fin_account_balance_df',
        'dim.dim_prd_spu_zip',
        'dim.dim_prd_sku_zip',
        'dim.dim_sup_staff_zip',
        'dim.dim_sup_tenant_zip',
        'dim.dim_fin_account_df',
        'dim.dim_trf_channel_df',
        'dim.dim_fin_settle_timing_df'
    )
    GROUP BY table_name                                     -- 按粒度键汇总
) k
  ON k.table_name = CONCAT(p.DB_NAME, '.', p.TABLE_NAME)
LEFT JOIN dim.dim_opr_data_ready_f r                        -- 关联「数据就绪登记」
       ON r.table_name = k.table_name AND CONCAT('p', r.biz_date) = p.PARTITION_NAME  -- 按 table_name 关联
WHERE r.biz_date IS NULL                                    -- 已没有登记
  AND p.PARTITION_NAME < CONCAT('p', k.last_date);

-- ④ 快照保留：近 62 天日快照 + 每月末日快照（月末取日期维度表），其余摘登记；分区由次日 ③ 删除
DELETE FROM dim.dim_opr_data_ready_f                        -- 摘登记：到期的日快照
WHERE table_name IN ('dws.dws_fin_merchant_unsettled_df', 'dws.dws_fin_account_balance_df')
  AND biz_date < DATE_FORMAT(DATE_SUB(STR_TO_DATE('${bizdate}', '%Y%m%d'), INTERVAL 62 DAY), '%Y%m%d')
  AND biz_date NOT IN (
      SELECT MAX(date_no)                                   -- 每月最后一天
      FROM dim.dim_opr_date_f
      GROUP BY month_start_date                             -- 按粒度键汇总
  );

-- ⑤ 维表服务副本保留：每张表只留最近 N 个 READY 分区（按就绪个数，不按日历天数：维表断更几天，最后一个可用分区也不会被删），更早的登记（含 STALE）摘掉；分区由次日 ③ 删除
--    N：名称类 3 个（当日同步有误时标 STALE，报表自动退回上一个分区）；结算时点 401 个（实时订单资金按收款当天的配置回看近 400 天）
DELETE FROM dim.dim_opr_data_ready_f                        -- 摘登记：超出保留个数的维表分区
USING (                                                     -- 每张维表的保留起点
    SELECT r.table_name, MIN(r.biz_date) AS keep_from       -- 第 N 个最近就绪日：早于它的登记摘掉
    FROM (
        SELECT table_name, biz_date, ROW_NUMBER() OVER (PARTITION BY table_name ORDER BY biz_date DESC) AS rn  -- 去重序号（1 = 最新）
        FROM dim.dim_opr_data_ready_f
        WHERE table_name IN (
            'dim.dim_prd_spu_zip',
            'dim.dim_prd_sku_zip',
            'dim.dim_sup_staff_zip',
            'dim.dim_sup_tenant_zip',
            'dim.dim_fin_account_df',
            'dim.dim_trf_channel_df',
            'dim.dim_fin_settle_timing_df'
        )
          AND ready_status = 'READY'
    ) r
    JOIN (
        SELECT 'dim.dim_prd_spu_zip' AS table_name,         -- 登记的表（库.表）
               3 AS keep_qty
        UNION ALL
        SELECT 'dim.dim_prd_sku_zip' AS table_name,         -- 登记的表（库.表）
               3 AS keep_qty
        UNION ALL
        SELECT 'dim.dim_sup_staff_zip' AS table_name,       -- 登记的表（库.表）
               3 AS keep_qty
        UNION ALL
        SELECT 'dim.dim_sup_tenant_zip' AS table_name,      -- 登记的表（库.表）
               3 AS keep_qty
        UNION ALL
        SELECT 'dim.dim_fin_account_df' AS table_name,      -- 登记的表（库.表）
               3 AS keep_qty
        UNION ALL
        SELECT 'dim.dim_trf_channel_df' AS table_name,      -- 登记的表（库.表）
               3 AS keep_qty
        UNION ALL
        SELECT 'dim.dim_fin_settle_timing_df' AS table_name,  -- 登记的表（库.表）
               401 AS keep_qty
    ) n
      ON n.table_name = r.table_name                        -- 按 table_name 关联
    WHERE r.rn <= n.keep_qty
    GROUP BY r.table_name                                   -- 按粒度键汇总
) k
WHERE dim_opr_data_ready_f.table_name = k.table_name
  AND dim_opr_data_ready_f.biz_date < k.keep_from;
