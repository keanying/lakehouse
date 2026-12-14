-- ================================================================================================
-- dws.dws_trf_scenic_inout_hrs  景区出入园小时汇总
-- 粒度：1行=1小时×景区×闸机组×终端
-- 分区：travel_date（YYYYMMDD）
-- 调度：每日，依赖上游 DWD 当日分区
-- 上游：ods_ord_order_traveler_track_di、dim_trf_gate_f、dwd_ord_order_action_di、dwd_ord_traveler_di、dwd_trf_scenic_inout_di
-- 替代旧任务 17 个（上线对数一致后下线）：
--   · 业务工厂/票务数据/出入园/出入园周月数据汇总工作流/dws_scenic_inout_cycle_summary_d_i（EMR_SPARK_SQL，cron 00 20 00 * * ?）
--   · 业务工厂/票务数据/出入园/出入园周月数据汇总工作流/dws_scenic_inout_week_summary_d_i（EMR_SPARK_SQL，cron 00 20 00 * * ?）
--   · 业务工厂/票务数据/出入园/出入园周月数据汇总工作流/dws_scenic_inout_week_summary_last_d_f（EMR_SPARK_SQL，cron 00 20 00 * * ?）
--   · 业务工厂/票务数据/终端过闸/终端过闸汇总工作流/dws_daily_terminal_pass_summary_d_i（EMR_SPARK_SQL，cron 00 15 00 * * ?）
--   · 业务工厂/票务数据/终端过闸/终端过闸汇总工作流_小时维度/dws_hourly_terminal_pass_summary_d_i（EMR_SPARK_SQL，cron 00 21 00 * * ?）
--   · 业务工厂/票务数据/终端过闸/终端过闸汇总工作流/dws_monthly_terminal_pass_summary_d_i（EMR_SPARK_SQL，cron 00 15 00 * * ?）
--   · 业务工厂/票务数据/终端过闸/终端过闸汇总工作流/dws_yearly_terminal_pass_summary_d_i（EMR_SPARK_SQL，cron 00 15 00 * * ?）
--   · 业务工厂/票务数据/终端过闸/终端过闸汇总工作流/dws_daily_report_terminal_pass_full_d_i（EMR_SPARK_SQL，cron 00 15 00 * * ?）
--   · 业务工厂/票务数据/终端过闸/终端过闸汇总工作流_小时维度/dws_hourly_report_terminal_pass_full_d_i（EMR_SPARK_SQL，cron 00 21 00 * * ?）
--   · 业务工厂/票务数据/终端过闸/分终端汇总工作流/dws_daily_report_branch_terminal_summary_d_i（EMR_SPARK_SQL，cron 00 05 00 * * ?）
--   · 业务工厂/票务数据/终端过闸/分终端汇总工作流/dws_daily_report_ticket_branch_terminal_summary_d_i（EMR_SPARK_SQL，cron 00 05 00 * * ?）
--   · 业务工厂/票务数据/终端过闸/分终端汇总工作流/dws_monthly_report_branch_terminal_summary_d_i（EMR_SPARK_SQL，cron 00 05 00 * * ?）
--   · … 另 5 个
-- 性能：
--   · 同一来源的指标在一个子查询里预聚合（一次扫描），各来源 UNION ALL 后按粒度汇总，不做明细级 JOIN
--   · 来源：inout = dwd.dwd_trf_scenic_inout_di（闸机进出流水，闸机组取自 dim_trf_gate_f）；vfy = dwd.dwd_ord_order_action_di（核销：订单操作明细中的核销行（计票的），验证日分区 = bizdate）；stay = ods.ods_ord_order_traveler_track_di（游客停留：当日首末轨迹配对（游客轨迹 + 游客明细取景区））
-- ================================================================================================
-- 补 0 / 补空列：多来源 UNION ALL 时，某来源不产出的指标补 0 或空，外层按粒度 SUM 后即为各来源之和，不影响结果
-- 取 -1 的维度列：该来源没有这个维度（如核销来源没有下单渠道），用 -1 表示「不适用」，按该维度分析时只看产出它的来源
INSERT OVERWRITE TABLE dws.dws_trf_scenic_inout_hrs PARTITION (travel_date = '${bizdate}')  -- 写入当日分区
SELECT
    supplier_id,                                                                  -- 供应商ID（租户ID）
    scenic_id,                                                                    -- 景区ID
    gate_group_id,                                                                -- 闸机组ID
    terminal_no,                                                                  -- 终端号（闸机 / 手持机）
    stat_hour,                                                                    -- 小时
    ticket_id,                                                                    -- 票ID
    terminal_type,                                                                -- 验证终端类型
    SUM(enter_qty)                                               AS enter_qty,    -- 入园人次
    SUM(exit_qty)                                                AS exit_qty,     -- 出园人次
    SUM(SUM(in_park_qty)) OVER (                                                  -- 在园 = 当日累计入园 − 累计出园（截至该小时）
        PARTITION BY supplier_id,
        scenic_id,                                                                -- 景区ID
        gate_group_id,                                                            -- 闸机组ID
        terminal_no,                                                              -- 终端号（闸机 / 手持机）
        ticket_id,                                                                -- 票ID
        terminal_type ORDER BY stat_hour
    ) AS in_park_qty,                                                             -- 在园人数
    SUM(verify_order_qty)                                        AS verify_order_qty,  -- 验证订单数
    SUM(verify_ticket_qty)                                       AS verify_ticket_qty,  -- 验证票数
    SUM(verify_person_qty)                                       AS verify_person_qty,  -- 核销人数
    SUM(stay_minutes_qty)                                        AS stay_minutes_qty,  -- 游客停留分钟合计
    SUM(stay_person_qty)                                         AS stay_person_qty,  -- 停留游客数
    DATE_FORMAT(CURRENT_TIMESTAMP(), 'yyyy-MM-dd HH:mm:ss') AS etl_time           -- ETL 加载时间
FROM (
    -- inout：闸机进出流水，闸机组取自 dim_trf_gate_f
    SELECT
        COALESCE(supplier_id, CAST(-1 AS BIGINT))                    AS supplier_id,  -- 供应商ID（租户ID）
        COALESCE(scenic_id, CAST(-1 AS BIGINT))                      AS scenic_id,  -- 景区ID
        COALESCE(gate_group_id, CAST(-1 AS BIGINT))                  AS gate_group_id,  -- 闸机组ID
        terminal_no,                                                              -- 终端号（闸机 / 手持机）
        COALESCE(HOUR(inout_time), CAST(-1 AS INT))                  AS stat_hour,  -- 小时
        COALESCE(ticket_id, CAST(-1 AS BIGINT))                      AS ticket_id,  -- 票ID
        CAST(-1 AS INT)                                              AS terminal_type,  -- 验证终端类型：此来源不区分，取 -1（不适用）
        SUM(IF(inout_type = 'IN', person_qty, 0))                    AS enter_qty,  -- 入园人次
        SUM(IF(inout_type = 'OUT', person_qty, 0))                   AS exit_qty,  -- 出园人次
        SUM(CASE inout_type WHEN 'IN' THEN person_qty WHEN 'OUT' THEN -person_qty ELSE 0 END) AS in_park_qty,  -- 在园人数
        CAST(0 AS BIGINT)                                            AS verify_order_qty,  -- 验证订单数：此来源不产出，补0
        CAST(0 AS BIGINT)                                            AS verify_ticket_qty,  -- 验证票数：此来源不产出，补0
        CAST(0 AS BIGINT)                                            AS verify_person_qty,  -- 核销人数：此来源不产出，补0
        CAST(0 AS DECIMAL(18,2))                                     AS stay_minutes_qty,  -- 游客停留分钟合计：此来源不产出，补0
        CAST(0 AS BIGINT)                                            AS stay_person_qty  -- 停留游客数：此来源不产出，补0
    FROM (
        SELECT /*+ BROADCAST(g) */ i.*, g.gate_group_id
        FROM dwd.dwd_trf_scenic_inout_di i
        LEFT JOIN (SELECT terminal_no, MAX(gate_group_id) AS gate_group_id FROM dim.dim_trf_gate_f GROUP BY terminal_no) g  -- 关联「闸机 / 终端维度」按键聚合
               ON g.terminal_no = i.terminal_no                                   -- 按 terminal_no 关联
        WHERE i.travel_date = '${bizdate}'                                        -- 只取当日分区
    ) t
    GROUP BY COALESCE(supplier_id, CAST(-1 AS BIGINT)),                           -- 按粒度键汇总
             COALESCE(scenic_id, CAST(-1 AS BIGINT)),
             COALESCE(gate_group_id, CAST(-1 AS BIGINT)),
             terminal_no,                                                         -- 终端号（闸机 / 手持机）
             COALESCE(HOUR(inout_time), CAST(-1 AS INT)),
             COALESCE(ticket_id, CAST(-1 AS BIGINT))
    UNION ALL
    -- vfy：核销：订单操作明细中的核销行（计票的），验证日分区 = bizdate
    SELECT
        COALESCE(supplier_id, CAST(-1 AS BIGINT))                    AS supplier_id,  -- 供应商ID（租户ID）
        COALESCE(scenic_id, CAST(-1 AS BIGINT))                      AS scenic_id,  -- 景区ID
        CAST(-1 AS BIGINT)                                           AS gate_group_id,  -- 闸机组ID：此来源不区分，取 -1（不适用）
        terminal_no,                                                              -- 终端号（闸机 / 手持机）
        COALESCE(HOUR(action_time), CAST(-1 AS INT))                 AS stat_hour,  -- 小时
        COALESCE(ticket_id, CAST(-1 AS BIGINT))                      AS ticket_id,  -- 票ID
        COALESCE(terminal_type, CAST(-1 AS INT))                     AS terminal_type,  -- 验证终端类型
        CAST(0 AS BIGINT)                                            AS enter_qty,  -- 入园人次：此来源不产出，补0
        CAST(0 AS BIGINT)                                            AS exit_qty,  -- 出园人次：此来源不产出，补0
        CAST(NULL AS BIGINT)                                         AS in_park_qty,  -- 在园人数：此来源不产出，补空
        COUNT(DISTINCT order_no)                                     AS verify_order_qty,  -- 验证订单数
        SUM(verify_ticket_qty)                                       AS verify_ticket_qty,  -- 验证票数
        SUM(COALESCE(traveler_qty, verify_ticket_qty))               AS verify_person_qty,  -- 核销人数
        CAST(0 AS DECIMAL(18,2))                                     AS stay_minutes_qty,  -- 游客停留分钟合计：此来源不产出，补0
        CAST(0 AS BIGINT)                                            AS stay_person_qty  -- 停留游客数：此来源不产出，补0
    FROM dwd.dwd_ord_order_action_di
    WHERE travel_date = '${bizdate}'                                              -- 只取当日分区
      AND test_flag = 0
      AND track_action = 'VERIFY'
      AND verify_ticket_qty > 0
    GROUP BY COALESCE(supplier_id, CAST(-1 AS BIGINT)),                           -- 按粒度键汇总
             COALESCE(scenic_id, CAST(-1 AS BIGINT)),
             terminal_no,                                                         -- 终端号（闸机 / 手持机）
             COALESCE(HOUR(action_time), CAST(-1 AS INT)),
             COALESCE(ticket_id, CAST(-1 AS BIGINT)),
             COALESCE(terminal_type, CAST(-1 AS INT))
    UNION ALL
    -- stay：游客停留：当日首末轨迹配对（游客轨迹 + 游客明细取景区）
    SELECT
        CAST(-1 AS BIGINT)                                           AS supplier_id,  -- 供应商ID（租户ID）：此来源不区分，取 -1（不适用）
        COALESCE(scenic_id, CAST(-1 AS BIGINT))                      AS scenic_id,  -- 景区ID
        CAST(-1 AS BIGINT)                                           AS gate_group_id,  -- 闸机组ID：此来源不区分，取 -1（不适用）
        CAST(NULL AS STRING)                                         AS terminal_no,  -- 终端号（闸机 / 手持机）：此来源不区分，取 -1（不适用）
        COALESCE(stat_hour, CAST(-1 AS INT))                         AS stat_hour,  -- 小时
        COALESCE(ticket_id, CAST(-1 AS BIGINT))                      AS ticket_id,  -- 票ID
        CAST(-1 AS INT)                                              AS terminal_type,  -- 验证终端类型：此来源不区分，取 -1（不适用）
        CAST(0 AS BIGINT)                                            AS enter_qty,  -- 入园人次：此来源不产出，补0
        CAST(0 AS BIGINT)                                            AS exit_qty,  -- 出园人次：此来源不产出，补0
        CAST(NULL AS BIGINT)                                         AS in_park_qty,  -- 在园人数：此来源不产出，补空
        CAST(0 AS BIGINT)                                            AS verify_order_qty,  -- 验证订单数：此来源不产出，补0
        CAST(0 AS BIGINT)                                            AS verify_ticket_qty,  -- 验证票数：此来源不产出，补0
        CAST(0 AS BIGINT)                                            AS verify_person_qty,  -- 核销人数：此来源不产出，补0
        SUM(stay_minutes)                                            AS stay_minutes_qty,  -- 游客停留分钟合计
        COUNT(1)                                                     AS stay_person_qty  -- 停留游客数
    FROM (
        -- 游客轨迹：每位游客当日首末条轨迹（同旧口径：不区分动作，取时间差）
        SELECT tr.scenic_id, s.ticket_id, HOUR(s.first_time) AS stat_hour,        -- 小时
               CAST((UNIX_TIMESTAMP(s.last_time) - UNIX_TIMESTAMP(s.first_time)) / 60 AS DECIMAL(18,2)) AS stay_minutes
        FROM (SELECT ordernum, CAST(idx AS INT) AS traveler_seq, MIN(tid) AS ticket_id,
                     FROM_UNIXTIME(MIN(insert_time)) AS first_time,
                     FROM_UNIXTIME(MAX(insert_time)) AS last_time
              FROM ods.ods_ord_order_traveler_track_di
              WHERE travel_date = '${bizdate}' AND FROM_UNIXTIME(insert_time, 'yyyyMMdd') = '${bizdate}'  -- 只取当日分区，并按条件过滤
              GROUP BY ordernum, CAST(idx AS INT)) s                              -- 按粒度键汇总
        JOIN (SELECT order_no, traveler_seq, scenic_id FROM dwd.dwd_ord_traveler_di  -- 景区取游客所在订单（近 90 天下单）
              WHERE travel_date BETWEEN DATE_FORMAT(DATE_SUB(TO_DATE('${bizdate}', 'yyyyMMdd'), 90), 'yyyyMMdd')
                AND '${bizdate}') tr
          ON tr.order_no = s.ordernum AND tr.traveler_seq = s.traveler_seq        -- 按 ordernum→order_no、traveler_seq 关联
    ) t
    GROUP BY COALESCE(scenic_id, CAST(-1 AS BIGINT)),                             -- 按粒度键汇总
             COALESCE(stat_hour, CAST(-1 AS INT)),
             COALESCE(ticket_id, CAST(-1 AS BIGINT))
) u                                                                               -- 各来源合并后的明细
GROUP BY supplier_id, scenic_id, gate_group_id, terminal_no, stat_hour, ticket_id, terminal_type  -- 按粒度键汇总
