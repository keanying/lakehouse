-- ================================================================================================
-- dwd.dwd_fin_merchant_order_fund_rt  实时商户订单资金明细
-- 依据：《3.0 通用财务报表 · 需求说明》v1.0（2026-11-24）
-- 业务规则：
--   · 与离线 dwd_fin_merchant_order_fund_di 同一套逻辑、同一表结构（7.3：明细与汇总同规则），只处理今日的支付 / 退款 / 核销；昨日及以前由离线 T+1 同步覆盖
--   · 只读 StarRocks 内表，不读 Hive 外表：历史支付 / 票 / 聚合单 / 退款票读实时回找表（*_hist_f，离线 T+1 按主键 upsert，截至 T-1）；昨日 + 今日读实时源表；归属规则、结算时点读维表服务副本（按登记取分区）
--   · 已记账反查（同一笔退款 / 同一张票的核销只记一次）读本表自己的历史分区：历史分区就是离线同步过来的定版（含重述调整行），与离线反查同一份数据
--   · 今天发起、今天退完的退款：被退的票取实时退款票明细（dwd_ord_refund_ticket_rt，refund_items 展开），不再等离线 T+1
--   · 离线与实时重叠的票 / 支付按单号取最新一版；退款按完成时间、核销按解冻时间落日期，不按记录所在分区
-- 性能：
--   · StarRocks 定时任务 1 分钟一次，只重算今日分区（动态覆盖）；实时源表只读昨日 + 今日两个分区
--   · 历史回找读回找表（每个单号一行的主键表，本地、有统计信息），不再每分钟扫 Hive 近 400 天分区；Hive / HMS 抖动不影响实时
-- ================================================================================================
-- ① 建表（一次性，上线前执行；StarRocks ≥ 3.3：明细模型可单独指定排序键 ORDER BY；列表达式分区写入新值时自动建分区）
--    · 明细模型（不去重）：两个写入方都是「整分区覆盖」（实时 INSERT OVERWRITE 今日、离线 T+1 INSERT OVERWRITE 当日），不存在按行更新，明细模型扫描最快、写入最省
--    · 分区 = (travel_date, adjust_batch_no) 两级列表分区，与 Hive 分区一一对应：日常只覆盖 (日, NONE)；重述调整行落 (过账日, 重述批次) 自己的分区，T+1 同步随过账日一起带过来，已关账日期的分区永不改写
--    · 排序键 = 报表服务每条查询的固定过滤（本方商户 → 报表 → 列）+ 交易时间（明细页按时间排序、翻页）；列顺序不动，与离线逐列一致
--    · 分桶 = 本方商户：每条查询都带 merchant_tenant_id = :mid，只扫一个桶；单个商户一天超过全表一成时（大商户倾斜）改 HASH(merchant_tenant_id, fund_event_id)，代价是查询扫全部桶
--    · 布隆过滤：明细页按业务流水号 / 业务订单号 / 关联订单号 / 票号精确查找时跳过不含该值的数据块
CREATE TABLE IF NOT EXISTS dwd.dwd_fin_merchant_order_fund_rt (
    fund_event_id            STRING          COMMENT '资金动作ID = 来源单号:票号:本方商户:报表:列',
    event_time               VARCHAR(64)     COMMENT '交易时间（明细「交易时间」列）：收 / 付 = 支付时间，退 / 退回 = 退款到账时间，结算 = 核销解冻时间（支付即结算为支付时间）',
    merchant_tenant_id       BIGINT          COMMENT '本方商户租户ID（报表归属方），关联 dim_sup_tenant_zip',
    report_code              VARCHAR(64)     COMMENT '报表：ADV_RECEIPT-预收，ADV_PAYMENT-预付，REVENUE-确认收入，COST-确认成本，EXPENSE-费用收支，BALANCE-仅余额',
    measure_code             VARCHAR(64)     COMMENT '报表列：RECEIVE-本期收，REFUND-本期退，TO_REVENUE-转实收（转确认收入），PAY-本期付，RETURN-本期退回，TO_COST-转实付',
    fee_type_name            STRING          COMMENT '费用类型（界面显示，原型「费用类型」列）：付款、退款、结算（核销解冻，界面不出现「解冻」二字）、充值/扣款、提现、应用套餐购买、手续费',
    event_amt                DECIMAL(18,6)   COMMENT '金额（元，正数）：收 / 付 = 支付记录 amount 按票分摊',
    balance_effect_amt       DECIMAL(18,6)   COMMENT '对本报表余额的影响（元，带符号）：收 / 付 +，退 / 退回 / 转实收 / 转实付 −',
    ticket_net_qty           INT             COMMENT '票数（预收 / 预付口径）：售票记正、退款记负、核销不改变票数（需求 3.4、口径说明 7）',
    confirm_ticket_qty       INT             COMMENT '票数（确认收入 / 确认成本口径）：本次履约确认的票数（核销数量）',
    source_type              STRING          COMMENT '来源：PAYMENT-支付记录，REFUND-退款明细，VERIFY-核销解冻，PAY_SETTLE-支付即结算',
    source_no                STRING          COMMENT '业务流水号（明细列，可复制）：支付流水号 / 退款明细号 / 冻结记录号',
    payment_no               STRING          COMMENT '本方这一侧的支付记录号',
    order_group_no           STRING          COMMENT '业务订单号（明细列，可复制）：聚合单号',
    order_no                 STRING          COMMENT '关联订单号（明细列，可复制）：子单号。支付挂聚合单、退款挂子单，统一按票落到子单（需求第十章 3）',
    ticket_no                STRING          COMMENT '票号',
    spu_id                   BIGINT          COMMENT '产品(SPU)ID，关联 dim_prd_spu_zip（维度：产品）',
    sku_id                   BIGINT          COMMENT 'SKU ID，关联 dim_prd_sku_zip（维度：票种）',
    channel_type             STRING          COMMENT '下单渠道（维度）：MP-小程序，OFFLINE-窗口，H5，API-OTA，PC-后台代下',
    seller_staff_id          BIGINT          COMMENT '售票员',
    sale_point_code          STRING          COMMENT '售票站点（维度）。待确认：业务库订单上暂无站点字段，补齐前统一记 UNSET（界面显示「未区分站点」）',
    payer_tenant_id          BIGINT          COMMENT '付款方（收侧维度：把钱付给本方的一方）：下级分销商为其租户ID，散客为 0',
    payer_type               STRING          COMMENT '付款方类型：DISTRIBUTOR-分销商，CUSTOMER-散客（「没有分销商、自己直接买」，不是空值）',
    payee_tenant_id          BIGINT          COMMENT '收款方（付侧维度：本方把钱付给的一方，即上级供应商）',
    payee_type               STRING          COMMENT '收款方类型：SUPPLIER-供应商，SELF-自营（自营票没有外部收款方）',
    sale_unit_price_amt      DECIMAL(18,6)   COMMENT '卖出单价（收侧维度，元）：本方这张票实际收到的金额',
    buy_unit_price_amt       DECIMAL(18,6)   COMMENT '买入单价（付侧维度，元）：本方这张票付给上级的金额（采购付款支付记录 amount）',
    receive_pay_method_type  STRING          COMMENT '收款支付方式（收侧维度：下级付给本方的方式）：BALANCE-余额，WECHAT-微信，ALIPAY-支付宝，CREDIT-授信，OFFLINE-线下，ZERO',
    pay_pay_method_type      STRING          COMMENT '付款支付方式（付侧维度：本方付给上级的方式）',
    settle_timing_type       STRING          COMMENT '结算时点：PAY-支付即结算，VERIFY-核销即结算',
    orig_travel_date         STRING          COMMENT '原业务日期 YYYYMMDD：正常行 = 发生日（= travel_date）',
    adjust_row_qty           INT             COMMENT '行存在数：正常行 = 1',
    travel_date              VARCHAR(8)      NOT NULL COMMENT '数据日期，格式 YYYYMMDD（分区字段）',
    adjust_batch_no          VARCHAR(64)     NOT NULL COMMENT '二级分区 · 调整批次号：''NONE'' = 正常资金动作（日常任务只覆盖这个分区）',
    etl_time                 STRING          COMMENT 'ETL 加载时间，格式 yyyy-MM-dd HH:mm:ss'
)
COMMENT '商户订单资金明细（服务表：今日实时 + 历史 T+1 覆盖）'
PARTITION BY (travel_date, adjust_batch_no)   -- 列表达式分区：与 Hive 分区一一对应，写入新值自动建分区
DISTRIBUTED BY HASH (merchant_tenant_id)   -- 分桶数不写：按数据量自动定
ORDER BY (merchant_tenant_id, report_code, measure_code, event_time)   -- 排序键：报表服务的固定过滤在前
PROPERTIES (
    "replication_num" = "3",
    "bloom_filter_columns" = "source_no, order_group_no, order_no, ticket_no"
);

-- ② 实时：每分钟重算处理窗口（今日；零点后 10 分钟内含昨日收尾），只覆盖结果里出现的 travel_date 分区
--    资金动作按发生日落分区；跨零点迟到的退款 / 核销按完成时间落今日
SUBMIT TASK dwd_fin_merchant_order_fund_rt_task   -- StarRocks 定时任务（实时服务表重算）
SCHEDULE EVERY (INTERVAL 1 MINUTE)   -- 每分钟执行一次
PROPERTIES ("session.dynamic_overwrite" = "true")            -- 动态覆盖：只替换本次结果涉及的日分区，历史分区不动（StarRocks ≥ 3.4；低版本改为按分区名覆盖）
AS   -- 任务内容
INSERT OVERWRITE dwd.dwd_fin_merchant_order_fund_rt (   -- 写入目标表（列清单与离线表一致）
       fund_event_id,                                        -- 资金动作ID = 来源单号
       event_time,                                           -- 交易时间（明细「交易时间」列）
       merchant_tenant_id,                                   -- 本方商户租户ID（报表归属方）
       report_code,                                          -- 报表
       measure_code,                                         -- 报表列
       fee_type_name,                                        -- 费用类型
       event_amt,                                            -- 金额
       balance_effect_amt,                                   -- 对本报表余额的影响
       ticket_net_qty,                                       -- 票数（预收 / 预付口径）
       confirm_ticket_qty,                                   -- 票数（确认收入 / 确认成本口径）
       source_type,                                          -- 来源
       source_no,                                            -- 业务流水号
       payment_no,                                           -- 本方这一侧的支付记录号
       order_group_no,                                       -- 业务订单号
       order_no,                                             -- 关联订单号
       ticket_no,                                            -- 票号
       spu_id,                                               -- 产品(SPU)ID
       sku_id,                                               -- SKU ID
       channel_type,                                         -- 下单渠道（维度）
       seller_staff_id,                                      -- 售票员
       sale_point_code,                                      -- 售票站点（维度）。待确认
       payer_tenant_id,                                      -- 付款方
       payer_type,                                           -- 付款方类型
       payee_tenant_id,                                      -- 收款方
       payee_type,                                           -- 收款方类型
       sale_unit_price_amt,                                  -- 卖出单价
       buy_unit_price_amt,                                   -- 买入单价
       receive_pay_method_type,                              -- 收款支付方式
       pay_pay_method_type,                                  -- 付款支付方式
       settle_timing_type,                                   -- 结算时点
       orig_travel_date,                                     -- 原业务日期 YYYYMMDD
       adjust_row_qty,                                       -- 行存在数
       travel_date,                                          -- 数据日期
       adjust_batch_no,                                      -- 二级分区 · 调整批次号
       etl_time                                              -- ETL 加载时间
)
WITH tk0 AS (                                                -- 票：增量表同一张票每次变更都会在变更日分区再出现一次，先按票号取最新一版（否则分摊权重被摊薄、关联翻倍）
    SELECT ticket_no, order_no, order_group_no, spu_id, sku_id, unit_price_amt,   -- 票号、子单号、归属聚合单号、产品(SPU)ID、SKU ID、票分摊单价（元）
           ROW_NUMBER() OVER (PARTITION BY ticket_no ORDER BY travel_date DESC) AS rn  -- 去重序号（1 = 最新）
    FROM (SELECT ticket_no, order_no, order_group_no, spu_id, sku_id, unit_price_amt, travel_date FROM dwd.dwd_ord_ticket_hist_f  -- 回找表：截至 T-1，每票最新一版
               UNION ALL SELECT ticket_no,   -- 上下两段按列对齐合并
               order_no,                                     -- 关联订单号
               order_group_no,                               -- 业务订单号
               spu_id,                                       -- 产品(SPU)ID
               sku_id,                                       -- SKU ID
               unit_price_amt,   -- 票分摊单价（元）
               travel_date FROM dwd.dwd_ord_ticket_rt WHERE travel_date >= DATE_FORMAT(DATE_SUB(CURDATE(), INTERVAL 1 DAY), '%Y%m%d')) t0   -- 读「实时票明细（今日出票 / 变更）」；分区裁剪：只扫昨日 + 今日
),
tk AS (                                                      -- 聚合单内按单价占比（全 0 元时均分），用于把按聚合单的支付分摊到票
    SELECT ticket_no, order_no, order_group_no, spu_id, sku_id,   -- 票号、子单号、归属聚合单号、产品(SPU)ID、SKU ID
           COALESCE(unit_price_amt / NULLIF(SUM(unit_price_amt) OVER (PARTITION BY order_group_no), 0),
                    1.0 / COUNT(*) OVER (PARTITION BY order_group_no))  AS w  -- 分摊权重（同一订单组按票数均分）
    FROM tk0 WHERE rn = 1   -- 读上一步 tk0（票明细按票号取最新一版）；每个键只留最新一版
),
pay0 AS (                                                    -- 支付记录：同理按支付单号取最新一版（退款后状态变更会再出现一次）
    SELECT p0.*, ROW_NUMBER() OVER (PARTITION BY payment_no ORDER BY travel_date DESC) AS rn,  -- 去重序号（1 = 最新）
           MIN(IF(                                           -- 首次以已支付出现的分区
               pay_status IN ('PAID', 'PARTIAL_REFUNDED', 'REFUNDED'),
               travel_date,                                  -- 数据日期
               NULL
           )) OVER (PARTITION BY payment_no) AS paid_dt
    FROM (SELECT payment_no, order_group_no, ticket_no, pay_direction_type, pay_method_type, pay_amt, pay_time, pay_status, payee_tenant_id, payer_tenant_id, travel_date  -- 回找表：截至 T-1，每单最新一版
        FROM dwd.dwd_fin_payment_hist_f   -- 读「实时回找 · 历史支付（每单最新一版）」
           UNION ALL SELECT payment_no,   -- 上下两段按列对齐合并
           order_group_no,                                   -- 业务订单号
           ticket_no,                                        -- 票号
           pay_direction_type,   -- 资金方向
           pay_method_type,   -- 支付方式
           pay_amt,   -- 支付金额（GMV）
           pay_time,   -- 支付时间
           pay_status,   -- 支付状态
           payee_tenant_id,                                  -- 收款方
           payer_tenant_id,                                  -- 付款方
           travel_date FROM dwd.dwd_fin_payment_rt WHERE travel_date >= DATE_FORMAT(DATE_SUB(CURDATE(), INTERVAL 1 DAY), '%Y%m%d')) p0   -- 读「实时支付明细」；分区裁剪：只扫昨日 + 今日
),
pay1 AS (                                                    -- 支付记录落到票（近 400 天：退款 / 核销要回找原支付）；按权重分摊并保留 6 位
    SELECT p.payment_no,                                     -- 本方这一侧的支付记录号
           p.order_group_no,                                 -- 业务订单号
           COALESCE(NULLIF(p.ticket_no, ''), t.ticket_no) AS ticket_no,  -- 票号
           p.pay_direction_type,   -- 资金方向
           p.pay_method_type,   -- 支付方式
           p.pay_amt, CAST(p.pay_amt * IF(p.ticket_no = '', t.w, 1) AS DECIMAL(18,6)) AS a0,   -- a0
           p.pay_time, p.paid_dt, p.payee_tenant_id, p.payer_tenant_id   -- 支付时间、首次支付成功日、收款方租户ID、付款方租户ID
    FROM pay0 p   -- 读上一步 pay0（支付记录按支付单号取最新一版）
    LEFT JOIN tk t ON p.ticket_no = '' AND t.order_group_no = p.order_group_no   -- 关联上一步 tk（票 + 聚合单内分摊权重）（左关联：没匹配上也保留）
    WHERE p.rn = 1 AND p.pay_status IN ('PAID', 'PARTIAL_REFUNDED', 'REFUNDED')   -- 每个键只留最新一版；按状态过滤
),
pay AS (                                                     -- 尾差：分摊四舍五入的差额（如 100 元分 3 张票 = 33.333333 × 3 差 0.000001）记到票号最大的一张，各票合计 = 支付金额
    SELECT payment_no, order_group_no, ticket_no, pay_direction_type, pay_method_type,   -- 支付流水号、归属聚合单号、票号、资金方向、支付方式
           a0 + IF(                                          -- 分摊后金额（元）
               ROW_NUMBER() OVER (PARTITION BY payment_no ORDER BY ticket_no DESC) = 1,  -- 同一主键多次变更，按 binlog 时间倒序编号
               pay_amt - SUM(a0) OVER (PARTITION BY payment_no),
               0
           ) AS amt,                                         -- 分摊后金额（元）
           pay_time, paid_dt, payee_tenant_id, payer_tenant_id   -- 支付时间、首次支付成功日、收款方租户ID、付款方租户ID
    FROM pay1   -- 读上一步 pay1
),
side AS (                                                    -- (本方商户, 票) → 收侧 / 付侧支付信息（需求 4.4：三对收付维度分开取）
    SELECT merchant_tenant_id, ticket_no,   -- 本方商户租户ID（账户主体）、票号
           MAX(IF(side = 'IN', payment_no, NULL))          AS in_payment_no,  -- 收款支付单号
           MAX(IF(side = 'IN', amt, NULL))                 AS sale_unit_price_amt,  -- 卖出单价
           MAX(IF(side = 'IN', pay_method_type, NULL))     AS receive_pay_method_type,  -- 收款支付方式
           MAX(IF(side = 'IN', pay_time, NULL))            AS in_pay_time,   -- 收侧支付时间
           MAX(IF(side = 'IN', counterparty, NULL))        AS payer_tenant_id,  -- 付款方
           MAX(IF(side = 'IN', cp_type, NULL))             AS payer_type,  -- 付款方类型
           MAX(IF(side = 'OUT', payment_no, NULL))         AS out_payment_no,  -- 付款支付单号
           MAX(IF(side = 'OUT', amt, NULL))                AS buy_unit_price_amt,  -- 买入单价
           MAX(IF(side = 'OUT', pay_method_type, NULL))    AS pay_pay_method_type,  -- 付款支付方式
           MAX(IF(side = 'OUT', counterparty, NULL))       AS payee_tenant_id,  -- 收款方
           MAX(order_group_no)                             AS order_group_no  -- 业务订单号
    FROM (   -- 读子查询结果
        SELECT payee_tenant_id AS merchant_tenant_id,        -- 本方商户租户ID（报表归属方）
               ticket_no,                                    -- 票号
               'IN' AS side,                                 -- 收付方向：IN-收 / OUT-付
               payment_no,                                   -- 本方这一侧的支付记录号
               amt,   -- 金额（分摊到票后）
               pay_method_type,   -- 支付方式
               pay_time,   -- 支付时间
               order_group_no,                               -- 业务订单号
               IF(pay_direction_type = 'OUTBOUND', payer_tenant_id, 0) AS counterparty,  -- 交易对手ID
               IF(pay_direction_type = 'OUTBOUND', 'DISTRIBUTOR', 'CUSTOMER') AS cp_type  -- 交易对手类型
        FROM pay   -- 读上一步 pay（支付记录落到票）
        UNION ALL   -- 上下两段按列对齐合并
        SELECT payer_tenant_id,                              -- 付款方
               ticket_no,                                    -- 票号
               'OUT',   -- 本段固定取值
               payment_no,                                   -- 本方这一侧的支付记录号
               amt,   -- 金额（分摊到票后）
               pay_method_type,   -- 支付方式
               pay_time,   -- 支付时间
               order_group_no,                               -- 业务订单号
               payee_tenant_id,                              -- 收款方
               'SUPPLIER'   -- 本段固定取值
        FROM pay WHERE pay_direction_type = 'OUTBOUND'   -- 读上一步 pay（支付记录落到票）；过滤条件
    ) x                                                      -- 汇总结果，外层再补维度名称
    GROUP BY merchant_tenant_id, ticket_no                   -- 按粒度键汇总
),
dims AS (                                                    -- 订单维度：产品 / 票种取票，下单渠道 / 售票员取聚合单
    SELECT s.*, t.order_no, t.spu_id, t.sku_id, g.channel_type,   -- 全部列、子单号、产品(SPU)ID、SKU ID、入口渠道类型
           IF(g.operator_type = 'TENANT_STAFF', g.operator_id, NULL)   AS seller_staff_id,  -- 售票员
           'UNSET'                                                      AS sale_point_code,  -- 售票站点（维度）。待确认
           /* 待确认：业务库 t_order_group / t_order 无售票站点字段；补齐前统一记 UNSET（界面显示「未区分站点」），不留空 */
           IF(s.out_payment_no IS NULL, 'SELF', 'SUPPLIER')             AS payee_type,  -- 收款方类型
           COALESCE(st.settle_timing_type, sn.settle_timing_type, 'VERIFY') AS settle_timing_type  -- 结算时点｜收款当天的配置；缺当天快照取最新；业务库补字段前缺省 VERIFY（待确认事项）
    FROM side s   -- 读上一步 side（本方 × 票 的收侧 / 付侧支付信息）
    LEFT JOIN tk t ON t.ticket_no = s.ticket_no   -- 关联上一步 tk（票 + 聚合单内分摊权重）（左关联：没匹配上也保留）
    LEFT JOIN (SELECT order_group_no, MAX(channel_type) AS channel_type, MAX(operator_type) AS operator_type, MAX(operator_id) AS operator_id   -- 关联子查询（左关联：没匹配上也保留）
               FROM (SELECT order_group_no, channel_type, operator_type, operator_id FROM dwd.dwd_ord_order_group_hist_f  -- 回找表：截至 T-1
                     UNION ALL SELECT order_group_no,   -- 上下两段按列对齐合并
                     channel_type,                           -- 下单渠道（维度）
                     operator_type,   -- 操作人类型
                     operator_id FROM dwd.dwd_ord_order_rt WHERE travel_date >= DATE_FORMAT(DATE_SUB(CURDATE(), INTERVAL 1 DAY), '%Y%m%d')) og   -- 读「实时下单明细」；分区裁剪：只扫昨日 + 今日
                         GROUP BY order_group_no) g ON g.order_group_no = s.order_group_no  -- 按粒度键汇总
    LEFT JOIN (                                              -- 关联「结算时点配置」按键聚合｜按收款当天：配置改了只影响之后的新订单（5.8）
        SELECT travel_date,                                  -- 数据日期
        tenant_id,   -- 租户ID
        pay_method_type,   -- 支付方式
        settle_timing_type FROM dim.dim_fin_settle_timing_df WHERE travel_date >= DATE_FORMAT(DATE_SUB(CURDATE(), INTERVAL 400 DAY), '%Y%m%d')   -- 读「结算时点配置」；分区裁剪：只扫近 400 天
    ) st
           ON st.tenant_id = s.merchant_tenant_id            -- 按 merchant_tenant_id→tenant_id 关联｜按 merchant_tenant_id→tenant_id、receive_pay_method_type→pay_method_type 关联
             AND st.pay_method_type = s.receive_pay_method_type   -- 关联条件
             AND st.travel_date = DATE_FORMAT(s.in_pay_time, '%Y%m%d')   -- 过滤条件
    LEFT JOIN (                                              -- 关联「结算时点配置」按键聚合
        SELECT tenant_id,   -- 租户ID
        pay_method_type,   -- 支付方式
        settle_timing_type FROM dim.dim_fin_settle_timing_df   -- 读「结算时点配置」
            WHERE travel_date = (SELECT MAX(biz_date)   -- 过滤条件
                FROM dim.dim_opr_data_ready_f WHERE table_name = 'dim.dim_fin_settle_timing_df' AND ready_status = 'READY')   -- 读「数据就绪登记」；按状态过滤
    ) sn
           ON sn.tenant_id = s.merchant_tenant_id AND sn.pay_method_type = s.receive_pay_method_type  -- 按 merchant_tenant_id→tenant_id、receive_pay_method_type→pay_method_type 关联
),
ref0 AS (                                                    -- 当日成功的退款明细落到被退的票（按退款完成时间，不按明细所在分区）；售后补偿不纳入（需求第十章 4）
    -- 权重与收款分摊一致（这张票当初分到的支付金额占比）：整单全退时每张票冲减额 = 当初收到的额，在途正好归零，不留 0.00000x 的残差
    SELECT r.refund_detail_no,   -- 退款明细号
           r.finish_time,   -- 退款完成时间
           r.refund_amt,   -- 退款金额
           p.ticket_no,                                      -- 票号
           p.pay_direction_type,   -- 资金方向
           p.payee_tenant_id,                                -- 收款方
           p.payer_tenant_id,                                -- 付款方
           CAST(r.refund_amt * COALESCE(p.amt / NULLIF(SUM(p.amt) OVER (PARTITION BY r.refund_detail_no), 0),
                                        1.0 / COUNT(*) OVER (PARTITION BY r.refund_detail_no)) AS DECIMAL(18,
                                        6)) AS a0
    FROM (   -- 读子查询结果
        SELECT DISTINCT refund_detail_no,   -- 退款明细号
        refund_no,   -- 退款单号
        payment_no,                                          -- 本方这一侧的支付记录号
        refund_amt,   -- 退款金额
        finish_time FROM dwd.dwd_fin_refund_payment_rt   -- 读「实时退款明细（按支付记录）」
            WHERE travel_date >= DATE_FORMAT(DATE_SUB(CURDATE(), INTERVAL 1 DAY), '%Y%m%d')  -- 分区裁剪：只扫昨日 + 今日
              AND (DATE_FORMAT(finish_time, '%Y%m%d') >= DATE_FORMAT(DATE_SUB(NOW(), INTERVAL 10 MINUTE), '%Y%m%d')   -- 只处理今日（零点后 10 分钟内含昨日收尾）
                  AND refund_detail_no IS NOT NULL   -- 只取有值的行
                    AND refund_detail_no NOT IN (SELECT source_no   -- 排除子查询里已有的键
                        FROM dwd.dwd_fin_merchant_order_fund_rt WHERE (travel_date >= DATE_FORMAT(DATE_SUB(CURDATE(), INTERVAL 400 DAY), '%Y%m%d') OR adjust_batch_no <> 'NONE')
                            AND orig_travel_date < DATE_FORMAT(DATE_SUB(NOW(), INTERVAL 10 MINUTE), '%Y%m%d')   -- 原业务日期早于本次重算窗口 = 之前已记过账（窗口内的行正在重算，不算）
                              AND source_type = 'REFUND'   -- 过滤条件
                              AND source_no IS NOT NULL GROUP BY source_no HAVING SUM(adjust_row_qty) > 0))   -- 只取有值的行
              AND refund_detail_status = 'SUCCESS'   -- 按状态过滤
    ) r
    JOIN (SELECT refund_no, ticket_no, MAX(refund_amt) AS refund_amt   -- 关联子查询（内关联：只保留匹配上的）
        FROM (SELECT refund_no, ticket_no, refund_type, refund_amt FROM dwd.dwd_ord_refund_ticket_hist_f   -- 读子查询结果
                UNION ALL SELECT refund_no,   -- 上下两段按列对齐合并
                ticket_no,                                   -- 票号
                refund_type,   -- 退款类型
                refund_amt FROM dwd.dwd_ord_refund_ticket_rt   -- 读「实时退款票明细（今日发起 / 变更的退款单拆票）」
                    WHERE travel_date >= DATE_FORMAT(DATE_SUB(CURDATE(), INTERVAL 1 DAY), '%Y%m%d')) rt0  -- 分区裁剪：只扫昨日 + 今日
                        WHERE refund_no IS NOT NULL   -- 只取有值的行
                          AND refund_type = 'ORDER_REFUND' GROUP BY refund_no, ticket_no) rt   -- 过滤条件
      ON rt.refund_no = r.refund_no                          -- 按 refund_no 关联
    JOIN pay p ON p.payment_no = r.payment_no AND p.ticket_no = rt.ticket_no   -- 关联上一步 pay（支付记录落到票）（内关联：只保留匹配上的）
),
ref AS (                                                     -- 尾差记到票号最大的一张：各票冲减合计 = 退款金额
    SELECT refund_detail_no, finish_time, ticket_no, pay_direction_type, payee_tenant_id, payer_tenant_id,   -- 退款明细号、退款完成时间、票号、资金方向、收款方租户ID、付款方租户ID
           a0 + IF(                                          -- 分摊后金额（元）
               ROW_NUMBER() OVER (PARTITION BY refund_detail_no ORDER BY ticket_no DESC) = 1,  -- 同一主键多次变更，按 binlog 时间倒序编号
               refund_amt - SUM(a0) OVER (PARTITION BY refund_detail_no),
               0
           ) AS amt                                          -- 分摊后金额（元）
    FROM ref0   -- 读上一步 ref0
),
ev AS (                                                      -- 当日资金动作（本方视角）：side IN = 收侧，OUT = 付侧
    SELECT 'PAYMENT' AS source_type,                         -- 来源
           payment_no AS source_no,                          -- 业务流水号
           payee_tenant_id AS merchant_tenant_id,            -- 本方商户租户ID（报表归属方）
           ticket_no,                                        -- 票号
           'IN' AS side,                                     -- 收付方向：IN-收 / OUT-付
           amt,   -- 金额（分摊到票后）
           pay_time AS event_time                            -- 交易时间（明细「交易时间」列）
    FROM pay WHERE DATE_FORMAT(pay_time, '%Y%m%d') >= DATE_FORMAT(DATE_SUB(NOW(), INTERVAL 10 MINUTE), '%Y%m%d')   -- 读上一步 pay（支付记录落到票）；只处理今日（零点后 10 分钟内含昨日收尾）
    UNION ALL   -- 上下两段按列对齐合并
    SELECT 'PAYMENT', payment_no, payer_tenant_id, ticket_no, 'OUT', amt, pay_time   -- 本段来源 = PAYMENT：各列按 UNION 列顺序对齐
    FROM pay WHERE pay_direction_type = 'OUTBOUND' AND DATE_FORMAT(pay_time, '%Y%m%d') >= DATE_FORMAT(DATE_SUB(NOW(), INTERVAL 10 MINUTE), '%Y%m%d')   -- 读上一步 pay（支付记录落到票）；只处理今日（零点后 10 分钟内含昨日收尾）
    UNION ALL                                                -- 退款上下游成对冲减（5.2 退款联动）
    SELECT 'REFUND', refund_detail_no, payee_tenant_id, ticket_no, 'IN', amt, finish_time FROM ref   -- 本段来源 = REFUND：各列按 UNION 列顺序对齐；读上一步 ref（当日成功退款落到票）
    UNION ALL   -- 上下两段按列对齐合并
    SELECT 'REFUND',   -- 本段来源 = REFUND：各列按 UNION 列顺序对齐
           refund_detail_no,   -- 退款明细号
           payer_tenant_id,                                  -- 付款方
           ticket_no,                                        -- 票号
           'OUT',   -- 本段固定取值
           amt,   -- 金额（分摊到票后）
           finish_time FROM ref WHERE pay_direction_type = 'OUTBOUND'   -- 读上一步 ref（当日成功退款落到票）；过滤条件
),
verify AS (                                                  -- 核销：票的冻结记录当日因核销解冻（按解冻时间，不按记录所在分区；同票多账户取最早）
    SELECT ticket_no,                                        -- 票号
           MIN(release_time) AS release_time,                -- 解冻时间
           MIN(frozen_no) AS frozen_no                       -- 冻结记录编号
    FROM dwd.dwd_fin_frozen_rt WHERE travel_date >= DATE_FORMAT(DATE_SUB(CURDATE(), INTERVAL 1 DAY), '%Y%m%d')   -- 读「实时冻结/解冻明细」；分区裁剪：只扫昨日 + 今日
        AND (DATE_FORMAT(release_time, '%Y%m%d') >= DATE_FORMAT(DATE_SUB(NOW(), INTERVAL 10 MINUTE), '%Y%m%d')   -- 只处理今日（零点后 10 分钟内含昨日收尾）
            AND ticket_no IS NOT NULL   -- 只取有值的行
              AND ticket_no NOT IN (SELECT ticket_no FROM dwd.dwd_fin_merchant_order_fund_rt   -- 排除子查询里已有的键
                  WHERE (travel_date >= DATE_FORMAT(DATE_SUB(CURDATE(), INTERVAL 400 DAY), '%Y%m%d') OR adjust_batch_no <> 'NONE')  -- 分区裁剪：只扫近 400 天，另加各过账日的调整行
                    AND orig_travel_date < DATE_FORMAT(DATE_SUB(NOW(), INTERVAL 10 MINUTE), '%Y%m%d')   -- 原业务日期早于本次重算窗口 = 之前已记过账（窗口内的行正在重算，不算）
                    AND source_type = 'VERIFY'   -- 过滤条件
                    AND ticket_no IS NOT NULL GROUP BY ticket_no HAVING SUM(adjust_row_qty) > 0))   -- 只取有值的行
          AND frozen_status = 'RELEASED'   -- 按状态过滤
          AND release_event_type = 'VERIFY'   -- 过滤条件
    GROUP BY ticket_no                                       -- 按粒度键汇总
),
rows_ AS (   -- 资金动作汇总（含核销 / 支付即结算）
    SELECT source_type, source_no, merchant_tenant_id, ticket_no, side, amt, event_time FROM ev   -- 读上一步 ev（当日资金动作）
    UNION ALL                                                -- 核销即结算：核销时转实收 / 转实付并确认（收侧按卖出单价、付侧按买入单价）
    SELECT 'VERIFY',   -- 本段来源 = VERIFY：各列按 UNION 列顺序对齐
           v.frozen_no,   -- 冻结记录编号
           d.merchant_tenant_id,                             -- 本方商户租户ID（报表归属方）
           d.ticket_no,                                      -- 票号
           s.side,   -- 本方这一侧：IN 收款 / OUT 付款
           IF(s.side = 'IN', d.sale_unit_price_amt, d.buy_unit_price_amt),
           v.release_time   -- 解冻时间
    FROM verify v   -- 读上一步 verify（当日核销解冻）
    JOIN dims d ON d.ticket_no = v.ticket_no AND d.settle_timing_type = 'VERIFY'   -- 关联上一步 dims（订单维度）（内关联：只保留匹配上的）
    CROSS JOIN (SELECT 'IN' AS side UNION ALL SELECT 'OUT') s   -- 关联子查询（交叉展开）
    WHERE IF(s.side = 'IN', d.in_payment_no, d.out_payment_no) IS NOT NULL   -- 只取有值的行
    UNION ALL                                                -- 支付即结算：收款当日同时转实收并确认（同一行收 +、转 −，5.8）
    SELECT 'PAY_SETTLE',   -- 本段来源 = PAY_SETTLE：各列按 UNION 列顺序对齐
           p.source_no,                                      -- 业务流水号
           d.merchant_tenant_id,                             -- 本方商户租户ID（报表归属方）
           d.ticket_no,                                      -- 票号
           s.side,   -- 本方这一侧：IN 收款 / OUT 付款
           IF(s.side = 'IN', d.sale_unit_price_amt, d.buy_unit_price_amt),
           p.event_time                                      -- 交易时间（明细「交易时间」列）
    FROM (   -- 读子查询结果
        SELECT source_no,                                    -- 业务流水号
        merchant_tenant_id,                                  -- 本方商户租户ID（报表归属方）
        ticket_no,                                           -- 票号
        event_time FROM ev WHERE source_type = 'PAYMENT' AND side = 'IN'   -- 读上一步 ev（当日资金动作）；过滤条件
    ) p
    JOIN dims d   -- 关联上一步 dims（订单维度）（内关联：只保留匹配上的）
      ON d.merchant_tenant_id = p.merchant_tenant_id         -- 按 merchant_tenant_id 关联
        AND d.ticket_no = p.ticket_no   -- 关联条件
        AND d.settle_timing_type = 'PAY'   -- 过滤条件
    CROSS JOIN (SELECT 'IN' AS side UNION ALL SELECT 'OUT') s   -- 关联子查询（交叉展开）
    WHERE IF(s.side = 'IN', d.in_payment_no, d.out_payment_no) IS NOT NULL   -- 只取有值的行
),
res AS (                                                     -- 结果列与离线 dwd_fin_merchant_order_fund_di 同名同义
    SELECT
        CONCAT_WS(                                           -- 资金动作ID = 来源单号
            ':',
            r.source_no,                                     -- 业务流水号
            r.ticket_no,                                     -- 票号
            CAST(r.merchant_tenant_id AS STRING),
            rl.report_code,                                  -- 报表
            rl.measure_code                                  -- 报表列
        ) AS fund_event_id,                                  -- 资金动作ID = 来源单号
        r.event_time,                                        -- 交易时间（明细「交易时间」列）
        r.merchant_tenant_id,                                -- 本方商户租户ID（报表归属方）
        rl.report_code,                                      -- 报表
        rl.measure_code,                                     -- 报表列
        rl.fee_type_name,                                    -- 费用类型
        r.amt                                                            AS event_amt,  -- 金额
        r.amt * rl.sign_qty                                              AS balance_effect_amt,  -- 对本报表余额的影响
        IF(rl.measure_code IN ('RECEIVE', 'PAY'), 1, IF(     -- 票数（预收 / 预付口径）
            rl.measure_code IN ('REFUND', 'RETURN'),
            -1,
            0
        )) AS ticket_net_qty,                                -- 票数（预收 / 预付口径）
        IF(rl.measure_code = 'CONFIRM', 1, 0)                            AS confirm_ticket_qty,  -- 票数（确认收入 / 确认成本口径）
        r.source_type,                                       -- 来源
        r.source_no,                                         -- 业务流水号
        IF(r.side = 'IN', d.in_payment_no, d.out_payment_no)             AS payment_no,  -- 本方这一侧的支付记录号
        d.order_group_no,                                    -- 业务订单号
        d.order_no,                                          -- 关联订单号
        r.ticket_no,                                         -- 票号
        d.spu_id, d.sku_id, d.channel_type, d.seller_staff_id, d.sale_point_code,   -- 产品(SPU)ID、SKU ID、入口渠道类型、售票员、售票站点（维度）。待确认
        d.payer_tenant_id                                                AS payer_tenant_id,  -- 付款方｜散客已置 0；没有收侧支付（如只买未卖）保持空，界面「—」
        d.payer_type,                                        -- 付款方类型
        COALESCE(d.payee_tenant_id, 0)                                   AS payee_tenant_id,  -- 收款方
        d.payee_type,                                        -- 收款方类型
        d.sale_unit_price_amt,                               -- 卖出单价
        d.buy_unit_price_amt,                                -- 买入单价
        d.receive_pay_method_type,                           -- 收款支付方式
        d.pay_pay_method_type,                               -- 付款支付方式
        d.settle_timing_type,                                -- 结算时点
        DATE_FORMAT(r.event_time, '%Y%m%d')                              AS orig_travel_date,  -- 原业务日期 YYYYMMDD
        1                                                                AS adjust_row_qty,  -- 行存在数
        'NONE'                                                           AS adjust_batch_no,  -- 二级分区 · 调整批次号
        DATE_FORMAT(r.event_time, '%Y%m%d') AS travel_date,  -- 数据日期｜按资金动作发生日（今日）
        DATE_FORMAT(NOW(), '%Y-%m-%d %H:%i:%s') AS etl_time  -- ETL 加载时间
    FROM rows_ r   -- 读上一步 rows_（资金动作汇总（含核销 / 支付即结算））
    JOIN dims d ON d.merchant_tenant_id = r.merchant_tenant_id AND d.ticket_no = r.ticket_no   -- 关联上一步 dims（订单维度）（内关联：只保留匹配上的）
    JOIN (SELECT * FROM dim.dim_fin_report_rule_f WHERE source_type IN (  -- 关联「财务报表归属规则」按键聚合
        'PAYMENT',
        'REFUND',
        'VERIFY',
        'PAY_SETTLE'
    )) rl
      ON rl.source_type = r.source_type AND rl.direction_type = r.side  -- 按 source_type、side→direction_type 关联
)
SELECT fund_event_id,                                        -- 资金动作ID = 来源单号
       event_time,                                           -- 交易时间（明细「交易时间」列）
       merchant_tenant_id,                                   -- 本方商户租户ID（报表归属方）
       report_code,                                          -- 报表
       measure_code,                                         -- 报表列
       fee_type_name,                                        -- 费用类型
       event_amt,                                            -- 金额
       balance_effect_amt,                                   -- 对本报表余额的影响
       ticket_net_qty,                                       -- 票数（预收 / 预付口径）
       confirm_ticket_qty,                                   -- 票数（确认收入 / 确认成本口径）
       source_type,                                          -- 来源
       source_no,                                            -- 业务流水号
       payment_no,                                           -- 本方这一侧的支付记录号
       order_group_no,                                       -- 业务订单号
       order_no,                                             -- 关联订单号
       ticket_no,                                            -- 票号
       spu_id,                                               -- 产品(SPU)ID
       sku_id,                                               -- SKU ID
       channel_type,                                         -- 下单渠道（维度）
       seller_staff_id,                                      -- 售票员
       sale_point_code,                                      -- 售票站点（维度）。待确认
       payer_tenant_id,                                      -- 付款方
       payer_type,                                           -- 付款方类型
       payee_tenant_id,                                      -- 收款方
       payee_type,                                           -- 收款方类型
       sale_unit_price_amt,                                  -- 卖出单价
       buy_unit_price_amt,                                   -- 买入单价
       receive_pay_method_type,                              -- 收款支付方式
       pay_pay_method_type,                                  -- 付款支付方式
       settle_timing_type,                                   -- 结算时点
       orig_travel_date,                                     -- 原业务日期 YYYYMMDD
       adjust_row_qty,                                       -- 行存在数
       travel_date,                                          -- 数据日期
       adjust_batch_no,                                      -- 二级分区 · 调整批次号
       etl_time                                              -- ETL 加载时间｜按离线表字段顺序输出（两表结构完全一致）
FROM res;   -- 读上一步 res（结果（列名与离线一致））

-- ③ 离线 T+1 同步覆盖：离线 dwd.dwd_fin_merchant_order_fund_di 当日分区跑完且质检通过后执行（离线调度的下游节点）
--    覆盖前先做实时 / 离线对账（差异记日志告警，以离线为准），再整体替换该日分区；今日之后的实时重算从覆盖后的结果起算
SET dynamic_overwrite = true;   -- 动态覆盖：只替换结果涉及的日分区
INSERT OVERWRITE dwd.dwd_fin_merchant_order_fund_rt (   -- 写入目标表（列清单与离线表一致）
       fund_event_id,                                        -- 资金动作ID = 来源单号
       event_time,                                           -- 交易时间（明细「交易时间」列）
       merchant_tenant_id,                                   -- 本方商户租户ID（报表归属方）
       report_code,                                          -- 报表
       measure_code,                                         -- 报表列
       fee_type_name,                                        -- 费用类型
       event_amt,                                            -- 金额
       balance_effect_amt,                                   -- 对本报表余额的影响
       ticket_net_qty,                                       -- 票数（预收 / 预付口径）
       confirm_ticket_qty,                                   -- 票数（确认收入 / 确认成本口径）
       source_type,                                          -- 来源
       source_no,                                            -- 业务流水号
       payment_no,                                           -- 本方这一侧的支付记录号
       order_group_no,                                       -- 业务订单号
       order_no,                                             -- 关联订单号
       ticket_no,                                            -- 票号
       spu_id,                                               -- 产品(SPU)ID
       sku_id,                                               -- SKU ID
       channel_type,                                         -- 下单渠道（维度）
       seller_staff_id,                                      -- 售票员
       sale_point_code,                                      -- 售票站点（维度）。待确认
       payer_tenant_id,                                      -- 付款方
       payer_type,                                           -- 付款方类型
       payee_tenant_id,                                      -- 收款方
       payee_type,                                           -- 收款方类型
       sale_unit_price_amt,                                  -- 卖出单价
       buy_unit_price_amt,                                   -- 买入单价
       receive_pay_method_type,                              -- 收款支付方式
       pay_pay_method_type,                                  -- 付款支付方式
       settle_timing_type,                                   -- 结算时点
       orig_travel_date,                                     -- 原业务日期 YYYYMMDD
       adjust_row_qty,                                       -- 行存在数
       travel_date,                                          -- 数据日期
       adjust_batch_no,                                      -- 二级分区 · 调整批次号
       etl_time                                              -- ETL 加载时间
)
SELECT fund_event_id,                                        -- 资金动作ID = 来源单号
       event_time,                                           -- 交易时间（明细「交易时间」列）
       merchant_tenant_id,                                   -- 本方商户租户ID（报表归属方）
       report_code,                                          -- 报表
       measure_code,                                         -- 报表列
       fee_type_name,                                        -- 费用类型
       event_amt,                                            -- 金额
       balance_effect_amt,                                   -- 对本报表余额的影响
       ticket_net_qty,                                       -- 票数（预收 / 预付口径）
       confirm_ticket_qty,                                   -- 票数（确认收入 / 确认成本口径）
       source_type,                                          -- 来源
       source_no,                                            -- 业务流水号
       payment_no,                                           -- 本方这一侧的支付记录号
       order_group_no,                                       -- 业务订单号
       order_no,                                             -- 关联订单号
       ticket_no,                                            -- 票号
       spu_id,                                               -- 产品(SPU)ID
       sku_id,                                               -- SKU ID
       channel_type,                                         -- 下单渠道（维度）
       seller_staff_id,                                      -- 售票员
       sale_point_code,                                      -- 售票站点（维度）。待确认
       payer_tenant_id,                                      -- 付款方
       payer_type,                                           -- 付款方类型
       payee_tenant_id,                                      -- 收款方
       payee_type,                                           -- 收款方类型
       sale_unit_price_amt,                                  -- 卖出单价
       buy_unit_price_amt,                                   -- 买入单价
       receive_pay_method_type,                              -- 收款支付方式
       pay_pay_method_type,                                  -- 付款支付方式
       settle_timing_type,                                   -- 结算时点
       orig_travel_date,                                     -- 原业务日期 YYYYMMDD
       adjust_row_qty,                                       -- 行存在数
       travel_date,                                          -- 数据日期
       adjust_batch_no,                                      -- 二级分区 · 调整批次号
       etl_time                                              -- ETL 加载时间
FROM hive_catalog.dwd.dwd_fin_merchant_order_fund_di   -- 读Hive 外表「商户订单资金明细（订单报表事实）」
WHERE travel_date = '${bizdate}';                            -- 只取当日分区
