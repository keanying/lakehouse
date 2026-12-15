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
    fund_event_id            STRING          COMMENT '资金动作ID = 来源单号:支付记录号:票号:本方商户:报表:列（组合支付的核销 / 结转每笔一行，所以带支付记录号）',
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
    payment_no               STRING          COMMENT '本行这一笔支付记录号',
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
    sale_unit_price_amt      DECIMAL(18,6)   COMMENT '卖出单价（收侧维度，元）：本方这张票实际收到的金额（收侧各笔支付记录分到这张票的合计，组合支付不只取一笔）',
    buy_unit_price_amt       DECIMAL(18,6)   COMMENT '买入单价（付侧维度，元）：本方这张票付给上级的金额（各笔采购付款分到这张票的合计）',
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
--    与离线同一段 SQL（生成器同源）：资金动作按发生日落分区；跨零点迟到的退款 / 核销按完成时间落今日
SUBMIT TASK dwd_fin_merchant_order_fund_rt_task
SCHEDULE EVERY (INTERVAL 1 MINUTE)
PROPERTIES ("session.dynamic_overwrite" = "true")   -- 动态覆盖：只替换本次结果涉及的日分区，历史分区不动（StarRocks ≥ 3.4；低版本改为按分区名覆盖）
AS
INSERT OVERWRITE dwd.dwd_fin_merchant_order_fund_rt (
       fund_event_id,
       event_time,
       merchant_tenant_id,
       report_code,
       measure_code,
       fee_type_name,
       event_amt,
       balance_effect_amt,
       ticket_net_qty,
       confirm_ticket_qty,
       source_type,
       source_no,
       payment_no,
       order_group_no,
       order_no,
       ticket_no,
       spu_id,
       sku_id,
       channel_type,
       seller_staff_id,
       sale_point_code,
       payer_tenant_id,
       payer_type,
       payee_tenant_id,
       payee_type,
       sale_unit_price_amt,
       buy_unit_price_amt,
       receive_pay_method_type,
       pay_pay_method_type,
       settle_timing_type,
       orig_travel_date,
       adjust_row_qty,
       travel_date,
       adjust_batch_no,
       etl_time
)
WITH
-- ============ 第 1 步 · 驱动集：今天要处理哪些单据（只读 1～2 个分区），圈出涉及的聚合单 ============
pay_new AS (   -- 今天以已支付状态出现的支付记录 → 所属聚合单
    SELECT DISTINCT order_group_no
    FROM dwd.dwd_fin_payment_rt
    WHERE travel_date >= DATE_FORMAT(DATE_SUB(CURDATE(), INTERVAL 1 DAY), '%Y%m%d')   -- 实时明细：昨日 + 今日
      AND pay_status IN ('PAID', 'PARTIAL_REFUNDED', 'REFUNDED')
      AND order_group_no IS NOT NULL
),
ref_cand AS (   -- 今天出现的成功退款明细（完成时间在今天（零点后 10 分钟内含昨天收尾））
    SELECT DISTINCT refund_detail_no, refund_no, payment_no, order_group_no, refund_amt, finish_time
    FROM dwd.dwd_fin_refund_payment_rt
    WHERE travel_date >= DATE_FORMAT(DATE_SUB(CURDATE(), INTERVAL 1 DAY), '%Y%m%d')
      AND refund_detail_status = 'SUCCESS'
      AND refund_detail_no IS NOT NULL
      AND DATE_FORMAT(finish_time, '%Y%m%d') >= DATE_FORMAT(DATE_SUB(NOW(), INTERVAL 10 MINUTE), '%Y%m%d')
),
ref_booked AS (   -- 候选里以前已记过账的：退款明细被更新（如回填流水号）会在新分区再出现一次，不能重复冲减
    SELECT source_no
    FROM dwd.dwd_fin_merchant_order_fund_rt
    WHERE (travel_date >= DATE_FORMAT(DATE_SUB(CURDATE(), INTERVAL 400 DAY), '%Y%m%d') OR adjust_batch_no <> 'NONE')   -- 近 400 天的正常分区 + 各调整批次分区
      AND orig_travel_date < DATE_FORMAT(DATE_SUB(NOW(), INTERVAL 10 MINUTE), '%Y%m%d')   -- 原业务日期早于本次计算日 = 以前记的
      AND source_type = 'REFUND'
      AND source_no IN (SELECT refund_detail_no FROM ref_cand)   -- 只查今天的候选（小表半关联），不把历史退款全读出来
    GROUP BY source_no
    HAVING SUM(adjust_row_qty) > 0   -- 行存在数：正常行 +1，关账后重述冲回 −1；合计 > 0 才算已记
),
ref_new AS (   -- 今天要记的退款明细 = 候选 − 已记过的
    SELECT c.*
    FROM ref_cand c
    WHERE NOT EXISTS (SELECT 1 FROM ref_booked b WHERE b.source_no = c.refund_detail_no)
),
ver_cand AS (   -- 今天出现的核销解冻（解冻时间在今天）：同一张票各级账户各有一条冻结，按票取最早一条
    SELECT ticket_no, MIN(release_time) AS release_time, MIN(frozen_no) AS frozen_no
    FROM dwd.dwd_fin_frozen_rt
    WHERE travel_date >= DATE_FORMAT(DATE_SUB(CURDATE(), INTERVAL 1 DAY), '%Y%m%d')
      AND frozen_status = 'RELEASED'
      AND release_event_type = 'VERIFY'   -- 只认核销触发的解冻；退款释放不是结转
      AND ticket_no IS NOT NULL
      AND DATE_FORMAT(release_time, '%Y%m%d') >= DATE_FORMAT(DATE_SUB(NOW(), INTERVAL 10 MINUTE), '%Y%m%d')
    GROUP BY ticket_no
),
ver_booked AS (   -- 候选里以前已核销记过账的票（同 ref_booked）
    SELECT ticket_no
    FROM dwd.dwd_fin_merchant_order_fund_rt
    WHERE (travel_date >= DATE_FORMAT(DATE_SUB(CURDATE(), INTERVAL 400 DAY), '%Y%m%d') OR adjust_batch_no <> 'NONE')
      AND orig_travel_date < DATE_FORMAT(DATE_SUB(NOW(), INTERVAL 10 MINUTE), '%Y%m%d')
      AND source_type = 'VERIFY'
      AND ticket_no IN (SELECT ticket_no FROM ver_cand)
    GROUP BY ticket_no
    HAVING SUM(adjust_row_qty) > 0
),
ver_new AS (   -- 今天要记的核销票
    SELECT c.*
    FROM ver_cand c
    WHERE NOT EXISTS (SELECT 1 FROM ver_booked b WHERE b.ticket_no = c.ticket_no)
),
kg AS (   -- 今天涉及的聚合单：第 2 步的近 400 天回查都只查这些单
    SELECT order_group_no FROM pay_new
    UNION
    SELECT order_group_no FROM ref_new   -- 退款明细自带聚合单号
    UNION
    SELECT order_group_no FROM (SELECT ticket_no, order_no, order_group_no, spu_id, sku_id, unit_price_amt, travel_date FROM dwd.dwd_ord_ticket_hist_f   -- 回找表：截至 T-1，每票最新一版
            UNION ALL SELECT ticket_no, order_no, order_group_no, spu_id, sku_id, unit_price_amt, travel_date FROM dwd.dwd_ord_ticket_rt WHERE travel_date >= DATE_FORMAT(DATE_SUB(CURDATE(), INTERVAL 1 DAY), '%Y%m%d')) t
    WHERE ticket_no IN (SELECT ticket_no FROM ver_new)   -- 冻结记录上没有聚合单号，按票反查
),
-- ============ 第 2 步 · 回查：只查涉及聚合单的票 / 支付 / 聚合单（近 400 天 = 票有效期上限），每单取最新一版 ============
tk AS (   -- 票：增量表里一张票每变更一次就在变更日分区再出现一次，按票号取最新一版
    SELECT ticket_no, order_no, order_group_no, spu_id, sku_id, COALESCE(unit_price_amt, 0) AS price_amt
    FROM (
        SELECT t.*, ROW_NUMBER() OVER (PARTITION BY ticket_no ORDER BY travel_date DESC) AS rn
        FROM (SELECT ticket_no, order_no, order_group_no, spu_id, sku_id, unit_price_amt, travel_date FROM dwd.dwd_ord_ticket_hist_f   -- 回找表：截至 T-1，每票最新一版
            UNION ALL SELECT ticket_no, order_no, order_group_no, spu_id, sku_id, unit_price_amt, travel_date FROM dwd.dwd_ord_ticket_rt WHERE travel_date >= DATE_FORMAT(DATE_SUB(CURDATE(), INTERVAL 1 DAY), '%Y%m%d')) t
        WHERE order_group_no IN (SELECT order_group_no FROM kg)
    ) x
    WHERE rn = 1
),
tk_w AS (   -- 聚合单内的分摊区间：票按票号排队，本票占 (累计到上一张, 累计到本张] 这一段；按单价，整单 0 元时按张数
    SELECT ticket_no, order_group_no,
           IF(grp_price > 0, cum_price - price_amt, seq - 1) AS lo_qty,   -- 区间起点
           IF(grp_price > 0, cum_price, seq)                 AS hi_qty,   -- 区间终点
           IF(grp_price > 0, grp_price, grp_cnt)             AS den_qty   -- 分母：整单单价合计（或张数）
    FROM (
        SELECT ticket_no, order_group_no, price_amt,
               SUM(price_amt) OVER (PARTITION BY order_group_no ORDER BY ticket_no
                                    ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW) AS cum_price,
               SUM(price_amt) OVER (PARTITION BY order_group_no)                      AS grp_price,
               ROW_NUMBER()   OVER (PARTITION BY order_group_no ORDER BY ticket_no)   AS seq,
               COUNT(*)       OVER (PARTITION BY order_group_no)                      AS grp_cnt
        FROM tk
    ) x
),
pay0 AS (   -- 支付记录：每笔取最新一版，并记下首次以已支付出现的分区（判断迟到、排「首笔」用）
    SELECT payment_no, order_group_no, ticket_no, pay_direction_type, pay_method_type, pay_amt, pay_time, pay_status,
           payee_tenant_id, payer_tenant_id,
           ROW_NUMBER() OVER (PARTITION BY payment_no ORDER BY travel_date DESC)                 AS rn,
           MIN(IF(pay_status IN ('PAID', 'PARTIAL_REFUNDED', 'REFUNDED'), travel_date, NULL)) OVER (PARTITION BY payment_no)    AS paid_dt
    FROM (SELECT payment_no, order_group_no, ticket_no, pay_direction_type, pay_method_type, pay_amt, pay_time, pay_status, payee_tenant_id, payer_tenant_id, travel_date FROM dwd.dwd_fin_payment_hist_f   -- 回找表：截至 T-1，每单最新一版
           UNION ALL SELECT payment_no, order_group_no, ticket_no, pay_direction_type, pay_method_type, pay_amt, pay_time, pay_status, payee_tenant_id, payer_tenant_id, travel_date FROM dwd.dwd_fin_payment_rt WHERE travel_date >= DATE_FORMAT(DATE_SUB(CURDATE(), INTERVAL 1 DAY), '%Y%m%d')) p
    WHERE order_group_no IN (SELECT order_group_no FROM kg)
),
pay AS (   -- 支付落到票：票级支付整笔落该票；聚合单级支付（票号为空）按区间累计取整到 6 位小数——
           -- 本票 = ROUND(支付额 × 区间终点 / 分母, 6) − ROUND(支付额 × 区间起点 / 分母, 6)；各票相加首尾抵消，合计正好 = 支付额，不用另补尾差
    SELECT p.payment_no, p.order_group_no,
           IF(p.ticket_no > '', p.ticket_no, w.ticket_no) AS ticket_no,   -- 票号为空串或 NULL 都按聚合单级处理
           p.pay_direction_type, p.pay_method_type, p.pay_time, p.paid_dt, p.payee_tenant_id, p.payer_tenant_id,
           CAST(IF(p.ticket_no > '', p.pay_amt,
                   ROUND(p.pay_amt * w.hi_qty / w.den_qty, 6) - ROUND(p.pay_amt * w.lo_qty / w.den_qty, 6)) AS DECIMAL(18,6)) AS amt
    FROM pay0 p
    LEFT JOIN tk_w w
           ON w.order_group_no = p.order_group_no
          AND COALESCE(p.ticket_no, '') = ''   -- 只有聚合单级支付才展开到票；找不到票的保留为空，由质检「按票分摊无损」报出
    WHERE p.rn = 1
      AND p.pay_status IN ('PAID', 'PARTIAL_REFUNDED', 'REFUNDED')
),
og AS (   -- 聚合单：下单渠道、操作人（每单取最新一版）
    SELECT order_group_no, channel_type, operator_type, operator_id
    FROM (
        SELECT g.*, ROW_NUMBER() OVER (PARTITION BY order_group_no ORDER BY travel_date DESC) AS rn
        FROM (SELECT order_group_no, channel_type, operator_type, operator_id, travel_date FROM dwd.dwd_ord_order_group_hist_f   -- 回找表：截至 T-1，每单最新一版
            UNION ALL SELECT order_group_no, channel_type, operator_type, operator_id, travel_date FROM dwd.dwd_ord_order_rt WHERE travel_date >= DATE_FORMAT(DATE_SUB(CURDATE(), INTERVAL 1 DAY), '%Y%m%d')) g
        WHERE order_group_no IN (SELECT order_group_no FROM kg)
    ) x
    WHERE rn = 1
),
-- ============ 第 3 步 · 本方视角：一笔支付份额从两方各看一次，后面四类资金动作都从这里展开 ============
pv AS (   -- 一行 = 本方商户 × 票 × 一笔支付份额；收款方记「收」(IN)，采购付款（OUTBOUND）时付款方另记「付」(OUT)
    SELECT v.*,
           -- 首笔：本方这张票这一侧最早入账的一笔（先比首次已支付分区，迟到的排后，已记过的首笔不会被后到的改掉）。
           -- 组合支付（微信 + 余额 + 现金）一张票有多笔收款，票数只记在首笔那一行，不重复计票
           IF(ROW_NUMBER() OVER (PARTITION BY merchant_tenant_id, ticket_no, side ORDER BY paid_dt, pay_time, payment_no) = 1, 1, 0) AS main_flag
    FROM (
        SELECT IF(s.side = 'IN', p.payee_tenant_id, p.payer_tenant_id) AS merchant_tenant_id,
               s.side, p.payment_no, p.order_group_no, p.ticket_no, p.amt, p.pay_method_type, p.pay_time, p.paid_dt,
               CASE WHEN s.side = 'OUT'                    THEN p.payee_tenant_id   -- 付：对方 = 上级供应商
                    WHEN p.pay_direction_type = 'OUTBOUND' THEN p.payer_tenant_id   -- 收：下级分销商采购付款，对方 = 分销商
                    ELSE 0 END                                                  AS counterparty_id,   -- 收：游客直接付款，对方记 0（散客）
               CASE WHEN s.side = 'OUT'                    THEN 'SUPPLIER'
                    WHEN p.pay_direction_type = 'OUTBOUND' THEN 'DISTRIBUTOR'
                    ELSE 'CUSTOMER' END                                         AS counterparty_type
        FROM pay p
        JOIN (SELECT 'IN' AS side UNION ALL SELECT 'OUT' AS side) s
          ON s.side = 'IN' OR p.pay_direction_type = 'OUTBOUND'   -- 每笔都有收方；只有采购付款才有付方
    ) v
),
dims AS (   -- 本方 × 票 一行：订单维度、两侧单价（各笔合计）、首笔收 / 首笔付的属性、结算时点
    SELECT v.*,
           t.order_no, t.spu_id, t.sku_id, g.channel_type,
           IF(g.operator_type = 'TENANT_STAFF', g.operator_id, NULL)        AS seller_staff_id,   -- 员工代下单才有售票员，游客自助下单为空
           'UNSET'                                                          AS sale_point_code,   -- 待确认：业务库订单上没有售票站点，补齐前记 UNSET（界面「未区分站点」）
           IF(v.out_payment_no IS NULL, 'SELF', 'SUPPLIER')                 AS payee_type,        -- 本方对这张票有采购付款 = 从上级进货，否则自营
           -- 结算时点：本方首笔收款当天、按其支付方式的配置（之后改配置不影响这张票，5.8）；当天没有配置快照取最新；都没有按核销即结算
           COALESCE(st.settle_timing_type, sn.settle_timing_type, 'VERIFY') AS settle_timing_type
    FROM (
        SELECT merchant_tenant_id, ticket_no,
               MAX(order_group_no)                                              AS order_group_no,
               SUM(IF(side = 'IN', amt, NULL))                                  AS sale_unit_price_amt,      -- 卖出单价 = 本方这张票各笔收款合计
               SUM(IF(side = 'OUT', amt, NULL))                                 AS buy_unit_price_amt,       -- 买入单价 = 各笔采购付款合计
               MAX(IF(side = 'IN' AND main_flag = 1, payment_no, NULL))         AS in_payment_no,
               MAX(IF(side = 'IN' AND main_flag = 1, pay_method_type, NULL))    AS receive_pay_method_type,
               MAX(IF(side = 'IN' AND main_flag = 1, pay_time, NULL))           AS in_pay_time,
               MAX(IF(side = 'IN' AND main_flag = 1, counterparty_id, NULL))    AS payer_tenant_id,
               MAX(IF(side = 'IN' AND main_flag = 1, counterparty_type, NULL))  AS payer_type,
               MAX(IF(side = 'OUT' AND main_flag = 1, payment_no, NULL))        AS out_payment_no,
               MAX(IF(side = 'OUT' AND main_flag = 1, pay_method_type, NULL))   AS pay_pay_method_type,
               MAX(IF(side = 'OUT' AND main_flag = 1, counterparty_id, NULL))   AS payee_tenant_id
        FROM pv
        GROUP BY merchant_tenant_id, ticket_no
    ) v
    LEFT JOIN tk t ON t.ticket_no = v.ticket_no
    LEFT JOIN og g ON g.order_group_no = v.order_group_no
    LEFT JOIN (SELECT travel_date, tenant_id, pay_method_type, settle_timing_type FROM dim.dim_fin_settle_timing_df WHERE travel_date >= DATE_FORMAT(DATE_SUB(CURDATE(), INTERVAL 400 DAY), '%Y%m%d')) st
           ON st.tenant_id = v.merchant_tenant_id
          AND st.pay_method_type = v.receive_pay_method_type
          AND st.travel_date = DATE_FORMAT(v.in_pay_time, '%Y%m%d')
    LEFT JOIN (SELECT tenant_id, pay_method_type, settle_timing_type FROM dim.dim_fin_settle_timing_df WHERE travel_date = (SELECT MAX(biz_date) FROM dim.dim_opr_data_ready_f
                     WHERE table_name = 'dim.dim_fin_settle_timing_df' AND ready_status = 'READY')) sn
           ON sn.tenant_id = v.merchant_tenant_id
          AND sn.pay_method_type = v.receive_pay_method_type
),
rtk AS (   -- 今天要记的退款单退了哪些票；只认订单退款，售后补偿本期不纳入（需求第十章 4）
    SELECT DISTINCT refund_no, ticket_no
    FROM (SELECT refund_no, ticket_no, refund_type FROM dwd.dwd_ord_refund_ticket_hist_f   -- 回找表：截至 T-1
            UNION ALL SELECT refund_no, ticket_no, refund_type FROM dwd.dwd_ord_refund_ticket_rt WHERE travel_date >= DATE_FORMAT(DATE_SUB(CURDATE(), INTERVAL 1 DAY), '%Y%m%d')) r
    WHERE refund_type = 'ORDER_REFUND'
      AND refund_no IN (SELECT refund_no FROM ref_new)
),
ref AS (   -- 退款明细落到被退的票：按原支付当初分到这些票上的金额占比，同样累计取整（整单全退时每票冲减 = 当初收到的额，在途正好归零）
    SELECT refund_detail_no, finish_time, payment_no, ticket_no,
           CAST(IF(tot_amt > 0,
                   ROUND(refund_amt * cum_amt / tot_amt, 6) - ROUND(refund_amt * (cum_amt - pay_amt) / tot_amt, 6),
                   ROUND(refund_amt * seq / cnt, 6) - ROUND(refund_amt * (seq - 1) / cnt, 6)) AS DECIMAL(18,6)) AS amt
    FROM (
        SELECT r.refund_detail_no, r.finish_time, r.refund_amt, p.payment_no, p.ticket_no, p.amt AS pay_amt,
               SUM(p.amt)   OVER (PARTITION BY r.refund_detail_no ORDER BY p.ticket_no
                                  ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW) AS cum_amt,
               SUM(p.amt)   OVER (PARTITION BY r.refund_detail_no)                    AS tot_amt,
               ROW_NUMBER() OVER (PARTITION BY r.refund_detail_no ORDER BY p.ticket_no) AS seq,
               COUNT(*)     OVER (PARTITION BY r.refund_detail_no)                    AS cnt
        FROM ref_new r
        JOIN rtk k ON k.refund_no = r.refund_no
        JOIN pay p ON p.payment_no = r.payment_no AND p.ticket_no = k.ticket_no   -- 原支付在被退票上的份额
    ) x
),
ev AS (   -- 今天的收 / 付 / 退 / 退回（一行 = 本方 × 票 × 一笔支付份额 × 一个动作）
    -- 收 / 付：支付当天入账（跨零点迟到的按首次出现日）
    SELECT 'PAYMENT' AS source_type, payment_no AS source_no, merchant_tenant_id, ticket_no, side, amt, pay_time AS event_time,
           payment_no, pay_method_type, counterparty_id, counterparty_type, main_flag
    FROM pv
    WHERE DATE_FORMAT(pay_time, '%Y%m%d') >= DATE_FORMAT(DATE_SUB(NOW(), INTERVAL 10 MINUTE), '%Y%m%d')
    UNION ALL
    -- 退 / 退回：退款上下游成对冲减（5.2 退款联动）——本方退给下级记收侧，上级退回本方记付侧
    SELECT 'REFUND', r.refund_detail_no, v.merchant_tenant_id, v.ticket_no, v.side, r.amt, r.finish_time,
           v.payment_no, v.pay_method_type, v.counterparty_id, v.counterparty_type, v.main_flag
    FROM ref r
    JOIN pv v ON v.payment_no = r.payment_no AND v.ticket_no = r.ticket_no
),
act AS (   -- 今天的全部资金动作 = 收付退 + 结转（转实收 / 转实付，同时确认收入 / 成本）
    SELECT * FROM ev
    UNION ALL
    -- 核销即结算：票今天核销，本方这张票的每一笔收 / 付份额各自结转（组合支付按各笔合计结转，不只结最大一笔）
    SELECT 'VERIFY', c.frozen_no, v.merchant_tenant_id, v.ticket_no, v.side, v.amt, c.release_time,
           v.payment_no, v.pay_method_type, v.counterparty_id, v.counterparty_type, v.main_flag
    FROM ver_new c
    JOIN pv v ON v.ticket_no = c.ticket_no
    JOIN dims d
      ON d.merchant_tenant_id = v.merchant_tenant_id AND d.ticket_no = v.ticket_no
     AND d.settle_timing_type = 'VERIFY'
    UNION ALL
    -- 支付即结算 · 收侧：每笔收款入账当时结转它自己（组合支付每笔各结各的，不重复）
    SELECT 'PAY_SETTLE', e.source_no, e.merchant_tenant_id, e.ticket_no, 'IN', e.amt, e.event_time,
           e.payment_no, e.pay_method_type, e.counterparty_id, e.counterparty_type, e.main_flag
    FROM ev e
    JOIN dims d
      ON d.merchant_tenant_id = e.merchant_tenant_id AND d.ticket_no = e.ticket_no
     AND d.settle_timing_type = 'PAY'
    WHERE e.source_type = 'PAYMENT' AND e.side = 'IN'
    UNION ALL
    -- 支付即结算 · 付侧：成本随收入同时确认（配比，FR11 / FR12）——本方首笔收款入账时，这张票的各笔采购付款一起结转
    SELECT 'PAY_SETTLE', e.source_no, e.merchant_tenant_id, e.ticket_no, 'OUT', o.amt, e.event_time,
           o.payment_no, o.pay_method_type, o.counterparty_id, o.counterparty_type, o.main_flag
    FROM ev e
    JOIN dims d
      ON d.merchant_tenant_id = e.merchant_tenant_id AND d.ticket_no = e.ticket_no
     AND d.settle_timing_type = 'PAY'
    JOIN pv o
      ON o.merchant_tenant_id = e.merchant_tenant_id AND o.ticket_no = e.ticket_no AND o.side = 'OUT'
    WHERE e.source_type = 'PAYMENT' AND e.side = 'IN' AND e.main_flag = 1
),
res AS (   -- 结果列与离线 dwd_fin_merchant_order_fund_di 同名同义
    SELECT
        -- 主键：来源单号 + 支付记录号 + 票 + 本方 + 报表 + 列（组合支付的核销 / 结算每笔一行，所以带支付记录号）
        CONCAT_WS(':', r.source_no, r.payment_no, r.ticket_no, CAST(r.merchant_tenant_id AS STRING), rl.report_code, rl.measure_code) AS fund_event_id,
        r.event_time,                                                     -- 交易时间：收付 = 支付时间，退 = 退款到账时间，结算 = 解冻 / 支付时间
        r.merchant_tenant_id,
        rl.report_code,                                                   -- 报表、列、费用类型都由归属规则给出，不在 SQL 里写死
        rl.measure_code,
        rl.fee_type_name,
        r.amt                                                          AS event_amt,            -- 金额（正数）
        r.amt * rl.sign_qty                                            AS balance_effect_amt,   -- 对本报表余额的影响（带符号）
        -- 票数只记在首笔那一行：收 / 付 +1，退 / 退回 −1，结转不改票数（需求 3.4）；确认票数 = 确认收入 / 成本那一行 +1
        IF(r.main_flag = 1, CASE WHEN rl.measure_code IN ('RECEIVE', 'PAY') THEN 1
                                 WHEN rl.measure_code IN ('REFUND', 'RETURN') THEN -1 ELSE 0 END, 0) AS ticket_net_qty,
        IF(r.main_flag = 1 AND rl.measure_code = 'CONFIRM', 1, 0)      AS confirm_ticket_qty,
        r.source_type,
        r.source_no,
        r.payment_no,                                                     -- 本行这一笔支付记录号（组合支付各笔不同）
        d.order_group_no,
        d.order_no,
        r.ticket_no,
        d.spu_id,
        d.sku_id,
        d.channel_type,
        d.seller_staff_id,
        d.sale_point_code,
        -- 收侧维度：收侧行取本行那一笔；付侧行取本方首笔收款（没有收款时为空，界面「—」）
        IF(r.side = 'IN', r.counterparty_id, d.payer_tenant_id)        AS payer_tenant_id,
        IF(r.side = 'IN', r.counterparty_type, d.payer_type)           AS payer_type,
        -- 付侧维度：付侧行取本行那一笔；收侧行取本方首笔采购付款（自营票没有，记 0）
        COALESCE(IF(r.side = 'OUT', r.counterparty_id, d.payee_tenant_id), 0) AS payee_tenant_id,
        d.payee_type,
        d.sale_unit_price_amt,
        d.buy_unit_price_amt,
        IF(r.side = 'IN', r.pay_method_type, d.receive_pay_method_type) AS receive_pay_method_type,
        IF(r.side = 'OUT', r.pay_method_type, d.pay_pay_method_type)   AS pay_pay_method_type,
        d.settle_timing_type,
        DATE_FORMAT(r.event_time, '%Y%m%d')                            AS orig_travel_date,   -- 原业务日期 = 发生日（今日）
        1                                                              AS adjust_row_qty,
        'NONE'                                                         AS adjust_batch_no,    -- 实时只有正常行
        DATE_FORMAT(r.event_time, '%Y%m%d')                            AS travel_date,        -- 按资金动作发生日（今日）
        DATE_FORMAT(NOW(), '%Y-%m-%d %H:%i:%s') AS etl_time
    FROM act r
    JOIN dims d ON d.merchant_tenant_id = r.merchant_tenant_id AND d.ticket_no = r.ticket_no
    JOIN (SELECT source_type, direction_type, report_code, measure_code, fee_type_name, sign_qty
          FROM dim.dim_fin_report_rule_f
          WHERE source_type IN ('PAYMENT', 'REFUND', 'VERIFY', 'PAY_SETTLE')) rl   -- 归属规则（小表，广播）：一个动作可落多张报表（如核销 = 预收转实收 + 确认收入）
      ON rl.source_type = r.source_type AND rl.direction_type = r.side
)
SELECT fund_event_id,
       event_time,
       merchant_tenant_id,
       report_code,
       measure_code,
       fee_type_name,
       event_amt,
       balance_effect_amt,
       ticket_net_qty,
       confirm_ticket_qty,
       source_type,
       source_no,
       payment_no,
       order_group_no,
       order_no,
       ticket_no,
       spu_id,
       sku_id,
       channel_type,
       seller_staff_id,
       sale_point_code,
       payer_tenant_id,
       payer_type,
       payee_tenant_id,
       payee_type,
       sale_unit_price_amt,
       buy_unit_price_amt,
       receive_pay_method_type,
       pay_pay_method_type,
       settle_timing_type,
       orig_travel_date,
       adjust_row_qty,
       travel_date,
       adjust_batch_no,
       etl_time   -- 按离线表字段顺序输出（两表结构完全一致）
FROM res;

-- ③ 离线 T+1 同步覆盖：离线 dwd.dwd_fin_merchant_order_fund_di 当日分区跑完且质检通过后执行（离线调度的下游节点）
--    覆盖前先做实时 / 离线对账（差异记日志告警，以离线为准），再整体替换该日分区；今日之后的实时重算从覆盖后的结果起算
SET dynamic_overwrite = true;
INSERT OVERWRITE dwd.dwd_fin_merchant_order_fund_rt (
       fund_event_id,
       event_time,
       merchant_tenant_id,
       report_code,
       measure_code,
       fee_type_name,
       event_amt,
       balance_effect_amt,
       ticket_net_qty,
       confirm_ticket_qty,
       source_type,
       source_no,
       payment_no,
       order_group_no,
       order_no,
       ticket_no,
       spu_id,
       sku_id,
       channel_type,
       seller_staff_id,
       sale_point_code,
       payer_tenant_id,
       payer_type,
       payee_tenant_id,
       payee_type,
       sale_unit_price_amt,
       buy_unit_price_amt,
       receive_pay_method_type,
       pay_pay_method_type,
       settle_timing_type,
       orig_travel_date,
       adjust_row_qty,
       travel_date,
       adjust_batch_no,
       etl_time
)
SELECT fund_event_id,
       event_time,
       merchant_tenant_id,
       report_code,
       measure_code,
       fee_type_name,
       event_amt,
       balance_effect_amt,
       ticket_net_qty,
       confirm_ticket_qty,
       source_type,
       source_no,
       payment_no,
       order_group_no,
       order_no,
       ticket_no,
       spu_id,
       sku_id,
       channel_type,
       seller_staff_id,
       sale_point_code,
       payer_tenant_id,
       payer_type,
       payee_tenant_id,
       payee_type,
       sale_unit_price_amt,
       buy_unit_price_amt,
       receive_pay_method_type,
       pay_pay_method_type,
       settle_timing_type,
       orig_travel_date,
       adjust_row_qty,
       travel_date,
       adjust_batch_no,
       etl_time
FROM hive_catalog.dwd.dwd_fin_merchant_order_fund_di
WHERE travel_date = '${bizdate}';
