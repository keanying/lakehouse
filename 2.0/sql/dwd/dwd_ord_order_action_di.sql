-- ================================================================================================
-- dwd.dwd_ord_order_action_di  订单操作明细（含核销）
-- 粒度：1行=1次订单操作（支付 / 加票 / 修改 / 取消 / 撤销 / 完结 / 取票 / 售后 / 核销）
-- 分区：travel_date（YYYYMMDD）
-- 调度：每日，依赖上游 ODS 当日分区与相关维表
-- 上游：ods_ord_order_track_di、ods_ord_order_traveler_track_di、dwd_ord_order_di
-- 替代旧任务 8 个（上线对数一致后下线）：
--   · 数据中台/DW/dwd_order_track_d_i（EMR_SPARK_SQL，cron 00 00 02 * * ?）
--   · 数据平台/DWS/dws_ord_order_track_wide_di（SERVERLESS_SPARK_SQL，cron 00 45 02 * * ?）
--   · 业务工厂/经营数据/验证单表/dwd_order_verify_d_i（EMR_SPARK_SQL，cron 00 00 02 * * ?）
--   · 数据平台/DWD/dwd_ord_verification_detail_di（SERVERLESS_SPARK_SQL，cron 00 40 00 * * ?）
--   · 数据平台/DWD/dwd_ord_traveler_verification_details_di（SERVERLESS_SPARK_SQL，cron 00 43 01 * * ?）
--   · 数据中台/DW/dwd_tourist_verify_d_i（EMR_SPARK_SQL，cron 00 00 02 * * ?）
--   · 数据中台/DW/dwd_tourist_verify_d_i_temp（SERVERLESS_SPARK_SQL，cron 00 15 00 * * ?）
--   · 数据平台/DWS/dws_ord_traveler_verify_log_wide_di（SERVERLESS_SPARK_SQL，cron 00 30 07 * * ?）
-- 业务规则 / 修正：
--   · 合并原「订单操作明细」「核销明细」：两者读同一张轨迹表、粒度都是一次操作，核销只是其中 action = 5 / 33 的行；合并后轨迹只读一遍、只关联一次订单
--   · 替代 dwd_order_track_d_i、ods_track_tnum_d_i、dwd_order_verify_d_i、dwd_tourist_verify_d_i 等：取消 / 撤销 / 完结 / 取票 / 售后 / 核销票数原来在多个脚本各自按 action 拆列
--   · 操作码统一转标准编码（码表 track_action），下游不再写数字码
--   · 核销票数沿用旧 ods_track_tnum_d_i 规则（见字段注释）；修正：旧 dwd_order_verify_d_i 读 pt='pt'（字面量）取不到分区
-- 性能：
--   · 轨迹按操作日增量，一天一分区；扩展报文只解析一次（JSON_TUPLE 一次取多个键，替代多次 GET_JSON_OBJECT）
--   · 关联订单带下单日分区条件，触发动态分区裁剪
--   · 游客核销人数先按订单聚合再 BROADCAST 关联
-- ================================================================================================
WITH t AS (
    SELECT t0.id,
           t0.ordernum,
           t0.action,
           t0.source,
           t0.tid,
           t0.tnum,
           t0.left_num,
           t0.terminal,
           t0.branchterminal,
           t0.oper_member,
           t0.inserttime,
           FROM_UNIXTIME(t0.order_time, 'yyyyMMdd') AS order_date,
           j.need_write_num, j.card_no, j.refund_money, j.service_money
    FROM ods.ods_ord_order_track_di t0
    LATERAL VIEW JSON_TUPLE(t0.ext_content, 'need_write_num', 'card_no', 'refund_money', 'service_money') j
         AS need_write_num, card_no, refund_money, service_money                  -- 扩展报文一次解析
    WHERE t0.travel_date = '${bizdate}'                                           -- 只取当日分区
      AND t0.tnum > 0                                                             -- 旧规则：变更票数为 0 的轨迹不出指标
),
v AS (                                                                            -- 核销票数（仅核销动作）：沿用旧 ods_track_tnum_d_i 规则
    SELECT t.*,
           CASE WHEN action = 5 AND CAST(need_write_num AS INT) > 0 THEN CAST(need_write_num AS INT)
                WHEN (action = 5 AND source NOT IN (53, 54, 32, 85)) OR (action = 33 AND source IN (32, 85)) THEN tnum
                ELSE 0 END AS verify_qty                                          -- 核销数量
    FROM t
),
traveler AS (                                                                     -- 当日核销的游客人数（游客轨迹 track_action=1 为入园核销）
    SELECT ordernum, COUNT(DISTINCT idx) AS traveler_qty                          -- 本次核销游客人数
    FROM ods.ods_ord_order_traveler_track_di
    WHERE travel_date = '${bizdate}' AND track_action = 1                         -- 只取当日分区，并按条件过滤
    GROUP BY ordernum                                                             -- 按粒度键汇总
)
INSERT OVERWRITE TABLE dwd.dwd_ord_order_action_di PARTITION (travel_date = '${bizdate}')  -- 写入当日分区
SELECT /*+ BROADCAST(tv) */
    v.id                                                             AS action_id,  -- 操作记录ID（轨迹ID）
    v.ordernum                                                       AS order_no,  -- 订单号
    o.main_order_no,                                                              -- 主票订单号（订单退化维度）
    CASE v.action
        WHEN 0 THEN 'BOOK' WHEN 1 THEN 'MODIFY' WHEN 2 THEN 'CANCEL' WHEN 3 THEN 'PRINT' WHEN 4 THEN 'PAY' WHEN 5 THEN 'VERIFY'
        WHEN 6 THEN 'REVOKE' WHEN 7 THEN 'REVOKE_MODIFY' WHEN 8 THEN 'REPRINT' WHEN 12 THEN 'EXPIRE' WHEN 16 THEN 'ADD_TICKET'
        WHEN 17 THEN 'FINISH' WHEN 33 THEN 'VERIFY'
            WHEN 38 THEN 'AFTER_SALE' ELSE 'OTHER' END                                                     AS track_action,  -- 操作
    v.inserttime                                                     AS action_time,  -- 操作时间（核销行即验证时间）
    v.tnum                                                           AS ticket_qty,  -- 本次操作票数
    v.left_num                                                       AS left_ticket_qty,  -- 操作后剩余票数
    CAST(v.tnum * o.sale_price_amt AS DECIMAL(18,6))                 AS sale_amt,  -- 本次操作金额（元）= 票数 × 售价
    CAST(v.tnum * o.cost_price_amt AS DECIMAL(18,6))                 AS cost_amt,  -- 本次操作成本（元）= 票数 × 结算价
    -- 待确认：售后金额旧系统取业务库报表 report_checked 预计算，明细里只有扩展报文；键名 refund_money / service_money（分）上线前与业务库核对
    IF(v.action = 38, CAST(v.refund_money AS DECIMAL(18,6)) / 100, 0)   AS refund_amt,  -- 退回金额
    IF(v.action = 38, CAST(v.service_money AS DECIMAL(18,6)) / 100, 0)  AS service_fee_amt,  -- 手续费收入
    v.verify_qty                                                     AS verify_ticket_qty,  -- 核销票数（仅 VERIFY 行）
    CAST(v.verify_qty * o.sale_price_amt AS DECIMAL(18,6))           AS verify_sale_amt,  -- 核销金额
    CAST(v.verify_qty * o.cost_price_amt AS DECIMAL(18,6))           AS verify_cost_amt,  -- 核销成本
    CASE WHEN v.action NOT IN (5, 33) THEN NULL
         WHEN v.card_no IS NOT NULL THEN 'ANNUAL_CARD'
         WHEN v.action = 33 THEN 'OTA_CALLBACK'                                   -- 外部平台回传验证
         ELSE CAST(v.source AS STRING) END                           AS verify_type,  -- 验证方式（仅 VERIFY 行）
    CAST(v.source AS INT)                                            AS terminal_type,  -- 操作终端类型（旧终端过闸报表 terminal_type 同源）
    CAST(v.terminal AS STRING)                                       AS terminal_no,  -- 操作 / 验证终端号
    CAST(v.branchterminal AS STRING)                                 AS branch_terminal_no,  -- 分终端号
    v.oper_member                                                    AS operator_id,  -- 操作人ID
    IF(v.action IN (5, 33) AND v.card_no IS NOT NULL, 1, 0)          AS annual_card_flag,  -- 是否年卡核销（仅 VERIFY 行）
    IF(v.action IN (5, 33), COALESCE(tv.traveler_qty, 0), 0)         AS traveler_qty,  -- 本次核销游客人数
    o.scenic_id,                                                                  -- 景区ID
    v.tid                                                            AS ticket_id,  -- 票ID
    o.order_role,                                                                 -- 主子单
    o.supplier_id,                                                                -- 供应商ID（租户ID）
    o.distributor_id,                                                             -- 一级分销商ID（订单退化维度）
    o.order_mode,                                                                 -- 下单渠道（订单退化维度）
    o.pay_mode,                                                                   -- 支付方式（订单退化维度）
    o.team_flag,                                                                  -- 是否团队订单（订单退化维度）
    o.taker_province_code,                                                        -- 取票人客源省（订单退化维度）
    o.taker_city_code,                                                            -- 取票人客源市（订单退化维度）
    o.taker_district_code,                                                        -- 取票人客源区县（订单退化维度）
    COALESCE(o.test_flag, 0)                                         AS test_flag,  -- 是否测试订单
    DATE_FORMAT(CURRENT_TIMESTAMP(), 'yyyy-MM-dd HH:mm:ss') AS etl_time           -- ETL 加载时间
FROM v
-- 关联订单取单价与退化维度：ON 带上下单日分区（ODS 轨迹自带逻辑下单时间），Spark 动态分区裁剪只扫涉及的下单日
LEFT JOIN (
    SELECT order_no,                                                              -- 订单号
           travel_date,                                                           -- 数据日期
           sale_price_amt,
           cost_price_amt,
           order_role,                                                            -- 主子单
           supplier_id,                                                           -- 供应商ID（租户ID）
           distributor_id,                                                        -- 一级分销商ID（订单退化维度）
           order_mode,                                                            -- 下单渠道（订单退化维度）
           pay_mode,                                                              -- 支付方式（订单退化维度）
           team_flag,                                                             -- 是否团队订单（订单退化维度）
           taker_province_code,                                                   -- 取票人客源省（订单退化维度）
           taker_city_code,                                                       -- 取票人客源市（订单退化维度）
           taker_district_code,                                                   -- 取票人客源区县（订单退化维度）
           scenic_id,                                                             -- 景区ID
           main_order_no,                                                         -- 主票订单号（订单退化维度）
           test_flag                                                              -- 是否测试订单
    FROM dwd.dwd_ord_order_di
) o ON o.travel_date = v.order_date AND o.order_no = v.ordernum
LEFT JOIN traveler tv ON tv.ordernum = v.ordernum AND v.action IN (5, 33)
