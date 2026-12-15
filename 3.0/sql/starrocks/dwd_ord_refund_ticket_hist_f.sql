-- ================================================================================================
-- dwd.dwd_ord_refund_ticket_hist_f  实时回找 · 历史退款票
-- 依据：《3.0 通用财务报表 · 需求说明》v1.0（2026-11-24）
-- 业务规则：
--   · 用途：只给实时订单资金明细（dwd_fin_merchant_order_fund_rt）每分钟回找历史用——今日完成的退款回找被退的票（退款单可能几天前发起）；报表服务不查
--   · 来源：离线 dwd_ord_refund_ticket_di，每天在它质检通过后把当日分区 upsert 进来；合并口径同 离线「按单号 GROUP BY 各列取 MAX」：新分区与已有行逐列取较大值，结果与离线整段重算一致
--   · 保留：删掉最新一版早于 400 天的键（= 离线回看窗口）；截至 T-1，今日 / 昨日由实时源表补上，同步晚一天不丢数
--   · 已知限制：离线重跑时若某单号在该日分区里消失（源库物理删除），本表不会删它——源库只做逻辑删除，删除状态随新版本覆盖
-- 性能：
--   · 主键表（refund_no, ticket_no）：同主键写入即覆盖，日同步只写当日分区的几万～几十万行，不扫历史
--   · 实时任务读本表 + 实时源表两天分区，不再每分钟扫 Hive 近 400 天分区；表小、在本地、有统计信息，关联走本地 / 广播
-- ================================================================================================

-- ① 建表（一次性，上线前执行）：主键表，同主键写入即覆盖；不分区（每个单号一行，按 travel_date 清理）
CREATE TABLE IF NOT EXISTS dwd.dwd_ord_refund_ticket_hist_f (
    refund_no    VARCHAR(64)     NOT NULL COMMENT '退款单号',
    ticket_no    VARCHAR(64)     NOT NULL COMMENT '票号',
    refund_type  STRING          COMMENT '退款类型：ORDER_REFUND-订单退款，COMPENSATION-售后补偿，PARTIAL_REFUND-部分退款',
    refund_amt   DECIMAL(18,6)   COMMENT '本票分摊退款金额（元）',
    travel_date  VARCHAR(8)      COMMENT '这一行取自离线哪天的分区（YYYYMMDD）：同步时只让更新的分区覆盖，保留期按它清理',
    etl_time     VARCHAR(32)     COMMENT '本行最近一次同步时间'
)
PRIMARY KEY (refund_no, ticket_no)
COMMENT '实时回找 · 历史退款票'
DISTRIBUTED BY HASH (refund_no)                                                   -- 分桶数不写：按数据量自动定
PROPERTIES ("replication_num" = "3", "enable_persistent_index" = "true");

-- ② 初始化（一次性，上线当天执行；${bizdate} = 昨天）：近 400 天离线分区一次装入
INSERT OVERWRITE dwd.dwd_ord_refund_ticket_hist_f (                               -- 全量装入：覆盖整表
       refund_no, ticket_no, refund_type, refund_amt, travel_date, etl_time   -- 退款单号、票号、退款类型、退款金额、数据日期分区、ETL 加载时间
)
SELECT refund_no,                                                                 -- 退款单号
       ticket_no,                                                                 -- 票号
       MAX(refund_type) AS refund_type,                                           -- 退款类型
       MAX(refund_amt) AS refund_amt,                                             -- 本票分摊退款金额（元）
       MAX(travel_date) AS travel_date,                                           -- 这一行取自离线哪天的分区
       DATE_FORMAT(NOW(), '%Y-%m-%d %H:%i:%s') AS etl_time                        -- 本行最近一次同步时间
FROM hive_catalog.dwd.dwd_ord_refund_ticket_di   -- 读Hive 外表「退款票明细」
WHERE travel_date BETWEEN DATE_FORMAT(DATE_SUB(STR_TO_DATE('${bizdate}', '%Y%m%d'), INTERVAL 400 DAY), '%Y%m%d')  -- 近 400 天且不晚于同步日（= 离线回看窗口）
  AND '${bizdate}'   -- 过滤条件
GROUP BY refund_no, ticket_no;                                                    -- 按粒度键汇总

-- ③ 日同步（节点 dwd_ord_refund_ticket_hist_f，等 dq.dwd_ord_refund_ticket_di）：离线当日分区按主键 upsert
INSERT INTO dwd.dwd_ord_refund_ticket_hist_f (                                    -- 写入 StarRocks 目标表｜按主键 upsert：已有单号覆盖、新单号新增
       refund_no, ticket_no, refund_type, refund_amt, travel_date, etl_time   -- 退款单号、票号、退款类型、退款金额、数据日期分区、ETL 加载时间
)
SELECT n.refund_no,                                                               -- 退款单号
       n.ticket_no,                                                               -- 票号
       GREATEST(COALESCE(n.refund_type, o.refund_type), COALESCE(o.refund_type, n.refund_type)) AS refund_type,  -- 退款类型
       GREATEST(COALESCE(n.refund_amt, o.refund_amt), COALESCE(o.refund_amt, n.refund_amt)) AS refund_amt,  -- 本票分摊退款金额（元）
       GREATEST(n.travel_date, COALESCE(o.travel_date, n.travel_date)) AS travel_date,  -- 这一行取自离线哪天的分区
       DATE_FORMAT(NOW(), '%Y-%m-%d %H:%i:%s') AS etl_time                        -- 本行最近一次同步时间
FROM (   -- 读子查询结果
    SELECT refund_no,                                                             -- 退款单号
    ticket_no,                                                                    -- 票号
    MAX(refund_type) AS refund_type,                                              -- 退款类型
    MAX(refund_amt) AS refund_amt,                                                -- 本票分摊退款金额（元）
    MAX(travel_date) AS travel_date FROM hive_catalog.dwd.dwd_ord_refund_ticket_di WHERE travel_date = '${bizdate}' GROUP BY refund_no,   -- 读Hive 外表「退款票明细」；只取当日分区
    ticket_no                                                                     -- 票号
) n
LEFT JOIN dwd.dwd_ord_refund_ticket_hist_f o ON o.refund_no = n.refund_no AND o.ticket_no = n.ticket_no;   -- 关联「实时回找 · 历史退款票」（左关联：没匹配上也保留）

-- ④ 保留（同一节点，③ 之后）：最新一版早于 400 天的键不再会被实时回找
DELETE FROM dwd.dwd_ord_refund_ticket_hist_f                                      -- 清理：最新一版早于保留期的键
    WHERE travel_date < DATE_FORMAT(DATE_SUB(STR_TO_DATE('${bizdate}', '%Y%m%d'), INTERVAL 400 DAY), '%Y%m%d');   -- 过滤条件
