-- ================================================================================================
-- dwd.dwd_fin_payment_hist_f  实时回找 · 历史支付（每单最新一版）
-- 依据：《3.0 通用财务报表 · 需求说明》v1.0（2026-11-24）
-- 业务规则：
--   · 用途：只给实时订单资金明细（dwd_fin_merchant_order_fund_rt）每分钟回找历史用——今日退款回找原支付；今日核销 / 支付即结算回找两侧支付（卖出 / 买入单价、支付方式、付款方 / 收款方）；报表服务不查
--   · 来源：离线 dwd_fin_payment_di，每天在它质检通过后把当日分区 upsert 进来；合并口径同 离线「按单号取最新一版」：每个单号只留最近一次出现的那一版
--   · 保留：删掉最新一版早于 400 天的键（= 离线回看窗口）；截至 T-1，今日 / 昨日由实时源表补上，同步晚一天不丢数
--   · 已知限制：离线重跑时若某单号在该日分区里消失（源库物理删除），本表不会删它——源库只做逻辑删除，删除状态随新版本覆盖
-- 性能：
--   · 主键表（payment_no）：同主键写入即覆盖，日同步只写当日分区的几万～几十万行，不扫历史
--   · 实时任务读本表 + 实时源表两天分区，不再每分钟扫 Hive 近 400 天分区；表小、在本地、有统计信息，关联走本地 / 广播
-- ================================================================================================

-- ① 建表（一次性，上线前执行）：主键表，同主键写入即覆盖；不分区（每个单号一行，按 travel_date 清理）
CREATE TABLE IF NOT EXISTS dwd.dwd_fin_payment_hist_f (
    payment_no          VARCHAR(64)     NOT NULL COMMENT '支付流水号，由流水号生成器生成',
    order_group_no      STRING          COMMENT '归属聚合单号',
    ticket_no           STRING          COMMENT '关联票号(用于关联冻结记录)',
    pay_direction_type  STRING          COMMENT '资金方向:INBOUND-收款，OUTBOUND-采购付款',
    pay_method_type     STRING          COMMENT '支付方式：BALANCE-余额，WECHAT-微信，ALIPAY-支付宝，CREDIT-授信，OFFLINE-线下或离线，ZERO_FEE-0元单等',
    pay_amt             DECIMAL(18,6)   COMMENT '支付金额（元）',
    pay_time            STRING          COMMENT '支付时间',
    pay_status          STRING          COMMENT '支付状态：CREATED-已创建，PAID-已支付，PARTIAL_REFUNDED-部分退款，REFUNDED-已退款',
    payee_tenant_id     BIGINT          COMMENT '收款方租户ID',
    payer_tenant_id     BIGINT          COMMENT '付款方租户ID',
    travel_date         VARCHAR(8)      COMMENT '这一行取自离线哪天的分区（YYYYMMDD）：同步时只让更新的分区覆盖，保留期按它清理',
    etl_time            VARCHAR(32)     COMMENT '本行最近一次同步时间'
)
PRIMARY KEY (payment_no)
COMMENT '实时回找 · 历史支付（每单最新一版）'
DISTRIBUTED BY HASH (payment_no)  -- 分桶数不写：按数据量自动定
PROPERTIES ("replication_num" = "3", "enable_persistent_index" = "true");

-- ② 初始化（一次性，上线当天执行；${bizdate} = 昨天）：近 400 天离线分区一次装入
INSERT OVERWRITE dwd.dwd_fin_payment_hist_f (  -- 全量装入：覆盖整表
       payment_no,            -- 支付流水号
       order_group_no,        -- 归属聚合单号
       ticket_no,             -- 关联票号(用于关联冻结记录)
       pay_direction_type,    -- 资金方向
       pay_method_type,       -- 支付方式
       pay_amt,               -- 支付金额（元）
       pay_time,              -- 支付时间
       pay_status,            -- 支付状态
       payee_tenant_id,       -- 收款方租户ID
       payer_tenant_id,       -- 付款方租户ID
       travel_date,           -- 这一行取自离线哪天的分区
       etl_time               -- 本行最近一次同步时间
)
SELECT payment_no,            -- 支付流水号
       order_group_no,        -- 归属聚合单号
       ticket_no,             -- 关联票号(用于关联冻结记录)
       pay_direction_type,    -- 资金方向
       pay_method_type,       -- 支付方式
       pay_amt,               -- 支付金额（元）
       pay_time,              -- 支付时间
       pay_status,            -- 支付状态
       payee_tenant_id,       -- 收款方租户ID
       payer_tenant_id,       -- 付款方租户ID
       travel_date,           -- 这一行取自离线哪天的分区
       DATE_FORMAT(NOW(), '%Y-%m-%d %H:%i:%s') AS etl_time  -- 本行最近一次同步时间
FROM (SELECT payment_no, order_group_no, ticket_no, pay_direction_type, pay_method_type, pay_amt, pay_time, pay_status, payee_tenant_id, payer_tenant_id, travel_date,   -- 读子查询结果
             ROW_NUMBER() OVER (PARTITION BY payment_no ORDER BY travel_date DESC) AS rn  -- 去重序号（1 = 最新）｜同一单号每次变更都会在变更日分区再出现一次：取最新一版
      FROM hive_catalog.dwd.dwd_fin_payment_di   -- 读Hive 外表「支付明细」
      WHERE travel_date BETWEEN DATE_FORMAT(DATE_SUB(STR_TO_DATE('${bizdate}', '%Y%m%d'), INTERVAL 400 DAY), '%Y%m%d')  -- 近 400 天且不晚于同步日（= 离线回看窗口）
        AND '${bizdate}'   -- 过滤条件
     ) t
WHERE rn = 1;   -- 每个键只留最新一版

-- ③ 日同步（节点 dwd_fin_payment_hist_f，等 dq.dwd_fin_payment_di）：离线当日分区按主键 upsert
INSERT INTO dwd.dwd_fin_payment_hist_f (  -- 写入 StarRocks 目标表｜按主键 upsert：已有单号覆盖、新单号新增
       payment_no,            -- 支付流水号
       order_group_no,        -- 归属聚合单号
       ticket_no,             -- 关联票号(用于关联冻结记录)
       pay_direction_type,    -- 资金方向
       pay_method_type,       -- 支付方式
       pay_amt,               -- 支付金额（元）
       pay_time,              -- 支付时间
       pay_status,            -- 支付状态
       payee_tenant_id,       -- 收款方租户ID
       payer_tenant_id,       -- 付款方租户ID
       travel_date,           -- 这一行取自离线哪天的分区
       etl_time               -- 本行最近一次同步时间
)
SELECT n.payment_no,          -- 支付流水号
       n.order_group_no,      -- 归属聚合单号
       n.ticket_no,           -- 关联票号(用于关联冻结记录)
       n.pay_direction_type,  -- 资金方向
       n.pay_method_type,     -- 支付方式
       n.pay_amt,             -- 支付金额（元）
       n.pay_time,            -- 支付时间
       n.pay_status,          -- 支付状态
       n.payee_tenant_id,     -- 收款方租户ID
       n.payer_tenant_id,     -- 付款方租户ID
       n.travel_date,         -- 这一行取自离线哪天的分区
       DATE_FORMAT(NOW(), '%Y-%m-%d %H:%i:%s') AS etl_time  -- 本行最近一次同步时间
FROM (   -- 读子查询结果
    SELECT payment_no,        -- 支付流水号
    order_group_no,           -- 归属聚合单号
    ticket_no,                -- 关联票号(用于关联冻结记录)
    pay_direction_type,       -- 资金方向
    pay_method_type,          -- 支付方式
    pay_amt,                  -- 支付金额（元）
    pay_time,                 -- 支付时间
    pay_status,               -- 支付状态
    payee_tenant_id,          -- 收款方租户ID
    payer_tenant_id,          -- 付款方租户ID
    travel_date FROM hive_catalog.dwd.dwd_fin_payment_di WHERE travel_date = '${bizdate}'   -- 读Hive 外表「支付明细」；只取当日分区
) n
LEFT JOIN dwd.dwd_fin_payment_hist_f o ON o.payment_no = n.payment_no   -- 关联「实时回找 · 历史支付（每单最新一版）」（左关联：没匹配上也保留）
WHERE o.payment_no IS NULL OR o.travel_date <= n.travel_date;  -- 只让同日或更新的分区覆盖：补跑历史日期不会把更新的版本冲掉

-- ④ 保留（同一节点，③ 之后）：最新一版早于 400 天的键不再会被实时回找
DELETE FROM dwd.dwd_fin_payment_hist_f WHERE travel_date < DATE_FORMAT(DATE_SUB(STR_TO_DATE('${bizdate}', '%Y%m%d'), INTERVAL 400 DAY), '%Y%m%d');  -- 清理：最新一版早于保留期的键
