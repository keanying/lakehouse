-- ================================================================================================
-- dwd.dwd_ord_order_group_hist_f  实时回找 · 历史聚合单
-- 依据：《3.0 通用财务报表 · 需求说明》v1.0（2026-11-24）
-- 业务规则：
--   · 用途：只给实时订单资金明细（dwd_fin_merchant_order_fund_rt）每分钟回找历史用——下单渠道、售票员；报表服务不查
--   · 来源：离线 dwd_ord_order_group_di，每天在它质检通过后把当日分区 upsert 进来；合并口径同 离线「按单号 GROUP BY 各列取 MAX」：新分区与已有行逐列取较大值，结果与离线整段重算一致
--   · 保留：删掉最新一版早于 400 天的键（= 离线回看窗口）；截至 T-1，今日 / 昨日由实时源表补上，同步晚一天不丢数
--   · 已知限制：离线重跑时若某单号在该日分区里消失（源库物理删除），本表不会删它——源库只做逻辑删除，删除状态随新版本覆盖
-- 性能：
--   · 主键表（order_group_no）：同主键写入即覆盖，日同步只写当日分区的几万～几十万行，不扫历史
--   · 实时任务读本表 + 实时源表两天分区，不再每分钟扫 Hive 近 400 天分区；表小、在本地、有统计信息，关联走本地 / 广播
-- ================================================================================================

-- ① 建表（一次性，上线前执行）：主键表，同主键写入即覆盖；不分区（每个单号一行，按 travel_date 清理）
CREATE TABLE IF NOT EXISTS dwd.dwd_ord_order_group_hist_f (
    order_group_no  VARCHAR(64)     NOT NULL COMMENT '聚合单号，支付幂等键来源，由流水号生成器生成',
    channel_type    STRING          COMMENT '入口渠道类型：MP-小程序，PC，API-API 接口，OFFLINE-线下或离线，H5',
    operator_type   STRING          COMMENT '操作人类型：CUSTOMER-C端会员，TENANT_STAFF-B端员工含平台员工',
    operator_id     BIGINT          COMMENT '操作人ID（多态：customer_id 或 tenant_staff_id）',
    travel_date     VARCHAR(8)      COMMENT '这一行取自离线哪天的分区（YYYYMMDD）：同步时只让更新的分区覆盖，保留期按它清理',
    etl_time        VARCHAR(32)     COMMENT '本行最近一次同步时间'
)
PRIMARY KEY (order_group_no)
COMMENT '实时回找 · 历史聚合单'
DISTRIBUTED BY HASH (order_group_no)                                              -- 分桶数不写：按数据量自动定
PROPERTIES ("replication_num" = "3", "enable_persistent_index" = "true");

-- ② 初始化（一次性，上线当天执行；${bizdate} = 昨天）：近 400 天离线分区一次装入
INSERT OVERWRITE dwd.dwd_ord_order_group_hist_f (                                 -- 全量装入：覆盖整表
       order_group_no, channel_type, operator_type, operator_id, travel_date, etl_time   -- 归属聚合单号、入口渠道类型、操作人类型、操作人ID、数据日期分区、ETL 加载时间
)
SELECT order_group_no,                                                            -- 聚合单号
       MAX(channel_type) AS channel_type,                                         -- 入口渠道类型
       MAX(operator_type) AS operator_type,                                       -- 操作人类型
       MAX(operator_id) AS operator_id,                                           -- 操作人ID
       MAX(travel_date) AS travel_date,                                           -- 这一行取自离线哪天的分区
       DATE_FORMAT(NOW(), '%Y-%m-%d %H:%i:%s') AS etl_time                        -- 本行最近一次同步时间
FROM hive_catalog.dwd.dwd_ord_order_group_di   -- 读Hive 外表「聚合单明细」
WHERE travel_date BETWEEN DATE_FORMAT(DATE_SUB(STR_TO_DATE('${bizdate}', '%Y%m%d'), INTERVAL 400 DAY), '%Y%m%d')  -- 近 400 天且不晚于同步日（= 离线回看窗口）
  AND '${bizdate}'   -- 过滤条件
GROUP BY order_group_no;                                                          -- 按粒度键汇总

-- ③ 日同步（节点 dwd_ord_order_group_hist_f，等 dq.dwd_ord_order_group_di）：离线当日分区按主键 upsert
INSERT INTO dwd.dwd_ord_order_group_hist_f (                                      -- 写入 StarRocks 目标表｜按主键 upsert：已有单号覆盖、新单号新增
       order_group_no, channel_type, operator_type, operator_id, travel_date, etl_time   -- 归属聚合单号、入口渠道类型、操作人类型、操作人ID、数据日期分区、ETL 加载时间
)
SELECT n.order_group_no,                                                          -- 聚合单号
       GREATEST(COALESCE(n.channel_type, o.channel_type), COALESCE(o.channel_type, n.channel_type)) AS channel_type,  -- 入口渠道类型
       GREATEST(COALESCE(n.operator_type, o.operator_type), COALESCE(o.operator_type, n.operator_type)) AS operator_type,  -- 操作人类型
       GREATEST(COALESCE(n.operator_id, o.operator_id), COALESCE(o.operator_id, n.operator_id)) AS operator_id,  -- 操作人ID
       GREATEST(n.travel_date, COALESCE(o.travel_date, n.travel_date)) AS travel_date,  -- 这一行取自离线哪天的分区
       DATE_FORMAT(NOW(), '%Y-%m-%d %H:%i:%s') AS etl_time                        -- 本行最近一次同步时间
FROM (   -- 读子查询结果
    SELECT order_group_no,                                                        -- 聚合单号
    MAX(channel_type) AS channel_type,                                            -- 入口渠道类型
    MAX(operator_type) AS operator_type,                                          -- 操作人类型
    MAX(operator_id) AS operator_id,                                              -- 操作人ID
    MAX(travel_date) AS travel_date FROM hive_catalog.dwd.dwd_ord_order_group_di WHERE travel_date = '${bizdate}' GROUP BY order_group_no   -- 读Hive 外表「聚合单明细」；只取当日分区
) n
LEFT JOIN dwd.dwd_ord_order_group_hist_f o ON o.order_group_no = n.order_group_no;   -- 关联「实时回找 · 历史聚合单」（左关联：没匹配上也保留）

-- ④ 保留（同一节点，③ 之后）：最新一版早于 400 天的键不再会被实时回找
DELETE FROM dwd.dwd_ord_order_group_hist_f WHERE travel_date < DATE_FORMAT(DATE_SUB(STR_TO_DATE('${bizdate}', '%Y%m%d'), INTERVAL 400 DAY), '%Y%m%d');  -- 清理：最新一版早于保留期的键
