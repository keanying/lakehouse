-- ================================================================================================
-- dwd.dwd_fin_merchant_order_fund_r_di  商户订单资金明细 · 今日实时（Flink 作业）
-- 依据：《3.0 通用财务报表 · 需求说明》v1.0（2026-11-24）六、时效策略：今天取实时，昨天及以前取 T+1 定版
-- 业务规则：
--   · 与离线 dwd_fin_merchant_order_fund_di 同一套口径、同一表结构：按票分摊（累计取整）、组合支付按笔出行、票数只记首笔、
--     结算时点取本方首笔收款当天的配置、核销 / 支付即结算的结转、退款按原支付份额冲减，逐步对应离线的 pay / pv / dims / ref / act
--   · 触发：今天的支付成功、退款成功、核销解冻（binlog）各触发一次「这一单的重算」；同一单据多次变更会多次触发，结果按主键覆盖，不重复记
--   · 回查：触发时到业务库只读从库按聚合单查全量（支付记录、子单 → 票、聚合单、退款单），历史多久都查得到，不依赖数仓回找表
--   · 只写今天：每次触发只写发生日 = 今天的资金动作（零点后 10 分钟内含昨天收尾）；昨天及以前的分区只由离线 T+1 同步覆盖，实时永不改写
--   · 已记账反查（同一笔退款 / 同一张票的核销只记一次）：查服务表自身的历史分区（离线定版），与离线反查同一份数据
--   · 与离线的已知差异（T+1 同步后以离线为准）：首笔排序按支付时间（离线先比首次以已支付出现的分区）；当天先记的退款 / 核销行，
--     之后同一票又来新的支付时，这些行上的维度不再刷新；零点后 10 分钟内到达的昨天迟到支付记在昨天（离线记在首次出现的今天）
-- 表（Flink catalog，库名即前缀）：
--   · ods.*_r_di：业务库 binlog 的 CDC 源表（同现有作业，含 binlog_op_type / binlog_time 与 proc_time AS PROCTIME()）
--   · pft_payment.* / pft_order.*：业务库只读从库的 JDBC 查找表（按聚合单号 / 子单号 / 单号点查）
--   · dim.dim_view_*_cur_*、dim.dim_fin_settle_timing_df、dim.dim_fin_report_rule_f、dwd.dwd_view_fin_merchant_order_fund_booked_r_di：StarRocks 的 JDBC 查找表
--     （视图定义见 sql/starrocks/ 下对应维表与服务表文件；lookup.cache = PARTIAL，10 分钟过期）
--   · dwd.dwd_fin_merchant_order_fund_r_di：StarRocks 连接器写主键模型服务表（建表见 sql/starrocks/dwd_fin_merchant_order_fund_r_di.sql）
-- 测试：tests/finsql/flink_test.py 在本地 Flink 1.20 MiniCluster 上真跑本作业，今天分区与离线日常 SQL 逐列一致
-- 性能：
--   · 每次触发只算一张聚合单（几张票、几笔支付），所有中间状态都按触发号 trig_id 分组，算完即不再变化；状态保留 2 小时
--     （核销按票去重的状态保留 26 小时，跨零点收尾用）
--   · 业务库回查按聚合单号 / 子单号走索引，不开查找缓存（缓存会拿到组合支付另一笔到账前的旧结果）；StarRocks 维表查「最新就绪版本」视图，缓存 10 分钟
--   · 写 StarRocks 主键模型服务表，按（本方商户, 资金动作ID, 日期, 调整批次）upsert；作业从检查点恢复、重放 binlog 只会覆盖同一行
--   · 每次触发的查库次数（已用 EXPLAIN 核对，计划里每张表只出现一次）：触发阶段 退款 → 支付记录 1 次 + 已记账 1 次、核销 → 票 / 子单 / 已记账各 1 次；
--     回查阶段 支付记录、子单、票、聚合单、退款单各 1 次（按聚合单一次查全），StarRocks 维表各 1 次（账户查付 / 收两侧各 1 次）。
--     写法要点：同一个带查库的视图，各处引用时用到的列与过滤必须一致，否则计划里会各展开一份、重复查库
--   · 前提：业务库从库 t_payment_record(order_group_no)、t_order(order_group_no)、t_ticket(order_no) 有索引；高峰 QPS ≈ 触发数 × 上述次数
-- ================================================================================================

SET 'table.local-time-zone' = 'Asia/Shanghai';
SET 'table.exec.state.ttl' = '2 h';                     -- 按触发号分组的状态：一次触发几秒内算完，2 小时足够覆盖查找重试与反压
SET 'table.exec.mini-batch.enabled' = 'true';           -- 微批：一次触发查回来的多行合并成一批再聚合，减少中间结果的撤回 / 重发
SET 'table.exec.mini-batch.allow-latency' = '2 s';
SET 'table.exec.mini-batch.size' = '5000';

-- ============ 第 1 步 · 触发：今天的三类资金动作，各自确定这一单（聚合单） ============
-- 处理日 d0 = 今天；d1 = 零点后 10 分钟内为昨天（收尾跨零点到达的 binlog），其余时间同 d0。只写发生日为 d0 / d1 的资金动作

-- 写法约束：带查库（lookup）的触发视图 trig_ref / trig_ver 只输出固定的 3 列（触发号、聚合单、处理时间），
-- 下游各处用到的列一致，计划里只生成一份查库；退款 / 核销的其他属性从不查库的 ref_src / ver_src 取（源表只读一次，过滤 / 投影不查库）

CREATE TEMPORARY VIEW trig_pay AS   -- 支付成功：本笔支付当天（或收尾窗口内）以已支付状态出现；支付记录自带聚合单号，不用查库
SELECT CONCAT_WS(':', 'PAY', p.payment_no, DATE_FORMAT(p.binlog_time, 'yyyyMMddHHmmssSSS')) AS trig_id,   -- 同一笔每次变更各是一次触发
       p.order_group_no,
       DATE_FORMAT(p.proc_time, 'yyyyMMdd')                                                         AS d0,
       IF(DATE_FORMAT(p.proc_time, 'HHmm') < '0010', DATE_FORMAT(p.proc_time - INTERVAL '1' DAY, 'yyyyMMdd'), DATE_FORMAT(p.proc_time, 'yyyyMMdd')) AS d1,
       p.payment_no, p.ticket_no, p.pay_direction, p.pay_method, p.amount, p.pay_time, p.pay_status,
       p.payer_account_no, p.payee_account_no,
       p.proc_time
FROM ods.ods_fin_payment_record_r_di p
WHERE p.binlog_op_type <> 'D'
  AND p.pay_status IN ('PAID', 'PARTIAL_REFUNDED', 'REFUNDED')   -- 已支付（含之后部分 / 全部退款的：原支付照常算收，退款另冲减）
  AND p.order_group_no IS NOT NULL
  AND DATE_FORMAT(p.pay_time, 'yyyyMMdd') IN (DATE_FORMAT(p.proc_time, 'yyyyMMdd'), IF(DATE_FORMAT(p.proc_time, 'HHmm') < '0010', DATE_FORMAT(p.proc_time - INTERVAL '1' DAY, 'yyyyMMdd'), DATE_FORMAT(p.proc_time, 'yyyyMMdd')));   -- 只认今天（收尾窗口含昨天）的支付；更早的支付被更新不重算

CREATE TEMPORARY VIEW ref_src AS   -- 退款成功的 binlog（不查库）：退款到账时间 = 明细变为 SUCCESS 的 binlog 时间（同离线）
SELECT CONCAT_WS(':', 'REF', d.refund_detail_no, DATE_FORMAT(d.binlog_time, 'yyyyMMddHHmmssSSS'))   AS trig_id,
       DATE_FORMAT(d.proc_time, 'yyyyMMdd')                                                         AS d0,
       IF(DATE_FORMAT(d.proc_time, 'HHmm') < '0010', DATE_FORMAT(d.proc_time - INTERVAL '1' DAY, 'yyyyMMdd'), DATE_FORMAT(d.proc_time, 'yyyyMMdd')) AS d1,
       d.refund_detail_no, d.refund_no, d.payment_no,
       CAST(CAST(d.refund_amount AS DECIMAL(20, 0)) / 100 AS DECIMAL(18, 6))                        AS refund_amt,   -- 分 → 元，十进制精确换算
       d.binlog_time                                                                                AS finish_time,
       d.proc_time
FROM ods.ods_ord_refund_detail_r_di d
WHERE d.binlog_op_type <> 'D'
  AND d.refund_detail_status = 'SUCCESS'
  AND DATE_FORMAT(d.binlog_time, 'yyyyMMdd') IN (DATE_FORMAT(d.proc_time, 'yyyyMMdd'), IF(DATE_FORMAT(d.proc_time, 'HHmm') < '0010', DATE_FORMAT(d.proc_time - INTERVAL '1' DAY, 'yyyyMMdd'), DATE_FORMAT(d.proc_time, 'yyyyMMdd')));

CREATE TEMPORARY VIEW ver_src AS   -- 核销解冻的 binlog（不查库）：冻结记录变为已释放且事件为核销（退款释放不是结转）
SELECT CONCAT_WS(':', 'VER', f.frozen_no, DATE_FORMAT(f.binlog_time, 'yyyyMMddHHmmssSSS'))          AS trig_id,
       DATE_FORMAT(f.proc_time, 'yyyyMMdd')                                                         AS d0,
       IF(DATE_FORMAT(f.proc_time, 'HHmm') < '0010', DATE_FORMAT(f.proc_time - INTERVAL '1' DAY, 'yyyyMMdd'), DATE_FORMAT(f.proc_time, 'yyyyMMdd')) AS d1,
       f.ticket_no,
       DATE_FORMAT(f.binlog_time, 'yyyyMMdd')                                                       AS release_day,
       f.proc_time
FROM ods.ods_fin_frozen_record_r_di f
WHERE f.binlog_op_type <> 'D'
  AND f.frozen_status = 'RELEASED'
  AND f.frozen_event = 'VERIFY'
  AND f.ticket_no IS NOT NULL
  AND DATE_FORMAT(f.binlog_time, 'yyyyMMdd') IN (DATE_FORMAT(f.proc_time, 'yyyyMMdd'), IF(DATE_FORMAT(f.proc_time, 'HHmm') < '0010', DATE_FORMAT(f.proc_time - INTERVAL '1' DAY, 'yyyyMMdd'), DATE_FORMAT(f.proc_time, 'yyyyMMdd')));

CREATE TEMPORARY VIEW trig_ref AS   -- 退款触发：按原支付记录找聚合单；今天以前已记过这笔退款的不再触发
SELECT /*+ LOOKUP('table'='p', 'retry-predicate'='lookup_miss', 'retry-strategy'='fixed_delay', 'fixed-delay'='2s', 'max-attempts'='3') */
       r.trig_id, p.order_group_no, r.proc_time
FROM ref_src r
JOIN pft_payment.t_payment_record /*+ OPTIONS('lookup.cache'='NONE') */ FOR SYSTEM_TIME AS OF r.proc_time AS p
  ON p.payment_no = r.payment_no
LEFT JOIN dwd.dwd_view_fin_merchant_order_fund_booked_r_di FOR SYSTEM_TIME AS OF r.proc_time AS b   -- 已记账反查（查服务表历史分区 = 离线定版）
  ON b.source_type = 'REFUND' AND b.booked_key = r.refund_detail_no
WHERE b.first_travel_date IS NULL OR b.first_travel_date >= DATE_FORMAT(r.finish_time, 'yyyyMMdd');   -- 回填流水号等更新让旧退款再出现：不重复冲减

CREATE TEMPORARY VIEW trig_ver AS   -- 核销触发：票 → 子单 → 聚合单；这张票今天以前已核销记过账的不再触发
SELECT /*+ LOOKUP('table'='t', 'retry-predicate'='lookup_miss', 'retry-strategy'='fixed_delay', 'fixed-delay'='2s', 'max-attempts'='3') */
       v.trig_id, o.order_group_no, v.proc_time
FROM ver_src v
JOIN pft_order.t_ticket /*+ OPTIONS('lookup.cache'='NONE') */ FOR SYSTEM_TIME AS OF v.proc_time AS t
  ON t.ticket_no = v.ticket_no
JOIN pft_order.t_order FOR SYSTEM_TIME AS OF v.proc_time AS o   -- 子单归属的聚合单不会变，可用缓存
  ON o.order_no = t.order_no
LEFT JOIN dwd.dwd_view_fin_merchant_order_fund_booked_r_di FOR SYSTEM_TIME AS OF v.proc_time AS b
  ON b.source_type = 'VERIFY' AND b.booked_key = v.ticket_no
WHERE b.first_travel_date IS NULL OR b.first_travel_date >= v.release_day;

CREATE TEMPORARY VIEW trig AS   -- 全部触发：一行 = 一次「这一单的重算」。只放三列：下游三处回查（支付 / 票 / 触发上下文）都用到且只用到这三列，
                                -- 计划里触发阶段的查库只生成一份；触发类型、处理日、加载时间在 trig_ctx 里由这三列算出
SELECT trig_id, order_group_no, proc_time FROM trig_pay
UNION ALL
SELECT trig_id, order_group_no, proc_time FROM trig_ref
UNION ALL
SELECT trig_id, order_group_no, proc_time FROM trig_ver;

-- 一张票各级账户各有一条冻结，核销时同时释放：每条都会触发，但同一张票同一天只记一次核销，
-- 来源单号 / 解冻时间取当天最小的冻结单号 / 最早的释放时间（同离线 ver_cand），各次触发写出的主键因此相同
CREATE TEMPORARY VIEW ver_day AS
SELECT /*+ STATE_TTL('f' = '26 h') */
       f.ticket_no,
       DATE_FORMAT(f.binlog_time, 'yyyyMMdd') AS release_day,
       MIN(f.frozen_no)                       AS frozen_no,
       MIN(f.binlog_time)                     AS release_time
FROM ods.ods_fin_frozen_record_r_di f
WHERE f.binlog_op_type <> 'D'
  AND f.frozen_status = 'RELEASED'
  AND f.frozen_event = 'VERIFY'
  AND f.ticket_no IS NOT NULL
GROUP BY f.ticket_no, DATE_FORMAT(f.binlog_time, 'yyyyMMdd');

-- 同一笔退款当天可能多次更新（如回填退款流水号），每次都触发；退款到账时间取当天最早变为 SUCCESS 的那次（同离线）
CREATE TEMPORARY VIEW ref_day AS
SELECT /*+ STATE_TTL('d' = '26 h') */
       d.refund_detail_no,
       DATE_FORMAT(d.binlog_time, 'yyyyMMdd') AS finish_day,
       MIN(d.binlog_time)                     AS finish_time
FROM ods.ods_ord_refund_detail_r_di d
WHERE d.binlog_op_type <> 'D'
  AND d.refund_detail_status = 'SUCCESS'
GROUP BY d.refund_detail_no, DATE_FORMAT(d.binlog_time, 'yyyyMMdd');

-- ============ 第 2 步 · 回查：按聚合单查业务库全量（支付 / 票 / 聚合单），每次触发各查一份 ============

CREATE TEMPORARY VIEW pay_src AS   -- 这一单的全部支付记录 + 触发本身那一笔（从库延迟时本笔可能还查不到，以 binlog 为准补上）
SELECT g.trig_id, p.payment_no, p.order_group_no, p.ticket_no, p.pay_direction, p.pay_method, p.amount,
       p.pay_time, p.pay_status, p.payer_account_no, p.payee_account_no, g.proc_time
FROM trig g
JOIN pft_payment.t_payment_record /*+ OPTIONS('lookup.cache'='NONE') */ FOR SYSTEM_TIME AS OF g.proc_time AS p
  ON p.order_group_no = g.order_group_no
UNION ALL
SELECT trig_id, payment_no, order_group_no, ticket_no, pay_direction, pay_method, amount,
       pay_time, pay_status, payer_account_no, payee_account_no, proc_time
FROM trig_pay;

CREATE TEMPORARY VIEW pay_ctx AS   -- 已支付的支付记录：分转元、两侧租户、收款当天的结算时点配置；同一触发里同一笔只留一行
SELECT trig_id, payment_no, order_group_no, ticket_no, pay_direction_type, pay_method_type, pay_amt, pay_time,
       payer_tenant_id, payee_tenant_id, settle_cfg
FROM (
    SELECT s.trig_id, s.payment_no, s.order_group_no, s.ticket_no,
           s.pay_direction                                                      AS pay_direction_type,
           s.pay_method                                                         AS pay_method_type,
           CAST(CAST(s.amount AS DECIMAL(20, 0)) / 100 AS DECIMAL(18, 6))       AS pay_amt,
           s.pay_time,
           ar.subject_id                                                        AS payer_tenant_id,
           ae.subject_id                                                        AS payee_tenant_id,
           -- 结算时点（收侧用）：收款方在收款当天按这种支付方式的配置；当天没有配置快照取最新就绪版本（同离线 st / sn）
           COALESCE(st.settle_timing_type, sn.settle_timing_type)               AS settle_cfg,
           ROW_NUMBER() OVER (PARTITION BY s.trig_id, s.payment_no ORDER BY s.proc_time) AS rn
    FROM pay_src s
    LEFT JOIN dim.dim_view_fin_account_cur_df FOR SYSTEM_TIME AS OF s.proc_time AS ar ON ar.account_no = s.payer_account_no
    LEFT JOIN dim.dim_view_fin_account_cur_df FOR SYSTEM_TIME AS OF s.proc_time AS ae ON ae.account_no = s.payee_account_no
    LEFT JOIN dim.dim_fin_settle_timing_df FOR SYSTEM_TIME AS OF s.proc_time AS st
           ON st.tenant_id = ae.subject_id AND st.pay_method_type = s.pay_method AND st.travel_date = DATE_FORMAT(s.pay_time, 'yyyyMMdd')
    LEFT JOIN dim.dim_view_fin_settle_timing_cur_df FOR SYSTEM_TIME AS OF s.proc_time AS sn
           ON sn.tenant_id = ae.subject_id AND sn.pay_method_type = s.pay_method
    WHERE s.pay_status IN ('PAID', 'PARTIAL_REFUNDED', 'REFUNDED')
) x
WHERE rn = 1;

CREATE TEMPORARY VIEW tk_ctx AS   -- 这一单的全部票：子单（单价、SKU）→ 票；SKU → 产品
SELECT trig_id, ticket_no, order_no, sku_id, spu_id, price_amt
FROM (
    SELECT /*+ LOOKUP('table'='o', 'retry-predicate'='lookup_miss', 'retry-strategy'='fixed_delay', 'fixed-delay'='2s', 'max-attempts'='3'),
               LOOKUP('table'='t', 'retry-predicate'='lookup_miss', 'retry-strategy'='fixed_delay', 'fixed-delay'='2s', 'max-attempts'='3') */
           g.trig_id, t.ticket_no, o.order_no, o.sku_id, s.spu_id,
           COALESCE(CAST(CAST(o.unit_price AS DECIMAL(20, 0)) / 100 AS DECIMAL(18, 6)), 0) AS price_amt,
           ROW_NUMBER() OVER (PARTITION BY g.trig_id, t.ticket_no ORDER BY g.proc_time) AS rn
    FROM trig g
    JOIN pft_order.t_order /*+ OPTIONS('lookup.cache'='NONE') */ FOR SYSTEM_TIME AS OF g.proc_time AS o
      ON o.order_group_no = g.order_group_no
    JOIN pft_order.t_ticket /*+ OPTIONS('lookup.cache'='NONE') */ FOR SYSTEM_TIME AS OF g.proc_time AS t
      ON t.order_no = o.order_no
    LEFT JOIN dim.dim_view_prd_sku_cur_df FOR SYSTEM_TIME AS OF g.proc_time AS s
      ON s.sku_id = o.sku_id
) x
WHERE rn = 1;

CREATE TEMPORARY VIEW trig_ctx AS   -- 触发上下文（每次触发一行）：处理日、加载时间 + 聚合单的下单渠道、操作人
SELECT g.trig_id,
       DATE_FORMAT(g.proc_time, 'yyyyMMdd')                                   AS d0,          -- 处理日：今天
       IF(DATE_FORMAT(g.proc_time, 'HHmm') < '0010',
          DATE_FORMAT(g.proc_time - INTERVAL '1' DAY, 'yyyyMMdd'), DATE_FORMAT(g.proc_time, 'yyyyMMdd')) AS d1,   -- 零点后 10 分钟内含昨天收尾
       DATE_FORMAT(g.proc_time, 'yyyy-MM-dd HH:mm:ss')                        AS etl_time,    -- 加载时间 = 触发处理时间（在只追加的触发流上取定，之后撤回 / 重发时值不变）
       c.channel_type, og.operator_type, og.operator_id
FROM trig g
JOIN pft_order.t_order_group /*+ OPTIONS('lookup.cache'='NONE') */ FOR SYSTEM_TIME AS OF g.proc_time AS og
  ON og.order_group_no = g.order_group_no
LEFT JOIN dim.dim_view_trf_channel_cur_df FOR SYSTEM_TIME AS OF g.proc_time AS c
  ON c.channel_id = og.channel_id;

CREATE TEMPORARY VIEW rule_ctx AS   -- 归属规则：按触发类型取会用到的来源（支付 → 收付 + 支付即结算；退款；核销），规则表改了下一次触发即生效
SELECT g.trig_id, r.source_type, r.direction_type, r.report_code, r.measure_code, r.fee_type_name, r.sign_qty
FROM (SELECT trig_id, 'PAYMENT' AS source_type, proc_time FROM trig_pay   -- 收付 / 支付即结算只挂支付触发：退款 / 核销触发重算出的支付份额不出行
                                                                           -- 取不查库的触发流：已记账被跳过的触发查到规则也关联不上任何行
      UNION ALL SELECT trig_id, 'PAY_SETTLE', proc_time FROM trig_pay
      UNION ALL SELECT trig_id, 'REFUND', proc_time FROM ref_src
      UNION ALL SELECT trig_id, 'VERIFY', proc_time FROM ver_src) g
JOIN dim.dim_fin_report_rule_f FOR SYSTEM_TIME AS OF g.proc_time AS r
  ON r.source_type = g.source_type;

-- ============ 第 3 步 · 与离线同一套计算（每一步都多带触发号 trig_id：一次触发 = 对这一单的一次重算） ============
-- 写法约束：流上没有「按票号排序」的窗口，前缀和用组内自关联；每个视图在后面被引用的次数尽量少——
-- 视图在计划里按引用处逐个展开，引用越多计划越大（规划慢、靠子计划复用才不重复查库）

CREATE TEMPORARY VIEW tk_w AS   -- 分摊区间（同离线 tk_w）：票按票号排队，本票占 (累计到上一张, 累计到本张]；按单价，整单 0 元时按张数
SELECT trig_id, ticket_no,
       IF(grp_price > 0, cum_price - price_amt, CAST(seq - 1 AS DECIMAL(18, 6))) AS lo_qty,   -- 区间起点
       IF(grp_price > 0, cum_price, CAST(seq AS DECIMAL(18, 6)))                  AS hi_qty,   -- 区间终点
       IF(grp_price > 0, grp_price, CAST(grp_cnt AS DECIMAL(18, 6)))              AS den_qty   -- 分母：整单单价合计（或张数）
FROM (
    SELECT x.trig_id, x.ticket_no,   -- 一次组内自关联同时求出：本票单价、累计到本票、序号、整单合计、张数（一单几张票，配对很少）
           MAX(x.price_amt)                                     AS price_amt,
           SUM(IF(y.ticket_no <= x.ticket_no, y.price_amt, 0))  AS cum_price,
           SUM(IF(y.ticket_no <= x.ticket_no, 1, 0))            AS seq,
           SUM(y.price_amt)                                     AS grp_price,
           COUNT(*)                                             AS grp_cnt
    FROM tk_ctx x
    JOIN tk_ctx y ON y.trig_id = x.trig_id
    GROUP BY x.trig_id, x.ticket_no
) c;

CREATE TEMPORARY VIEW pay AS   -- 支付落到票（同离线 pay）：票级支付整笔落该票；聚合单级支付按区间累计取整，合计正好 = 支付额
SELECT p.trig_id, p.payment_no, p.order_group_no,
       IF(p.ticket_no > '', p.ticket_no, w.ticket_no) AS ticket_no,
       p.pay_direction_type, p.pay_method_type, p.pay_time, p.payee_tenant_id, p.payer_tenant_id, p.settle_cfg,
       CAST(IF(p.ticket_no > '', p.pay_amt,
               ROUND(p.pay_amt * w.hi_qty / w.den_qty, 6) - ROUND(p.pay_amt * w.lo_qty / w.den_qty, 6)) AS DECIMAL(18, 6)) AS amt
FROM pay_ctx p
LEFT JOIN tk_w w
       ON w.trig_id = p.trig_id
      AND COALESCE(p.ticket_no, '') = ''
WHERE IF(p.ticket_no > '', p.ticket_no, w.ticket_no) IS NOT NULL;   -- 找不到票的聚合单级支付不出行（离线同样不出行，由质检报出）

CREATE TEMPORARY VIEW pv0 AS   -- 本方视角（同离线 pv）：一笔支付份额从两方各看一次——收款方记「收」(IN)，采购付款（OUTBOUND）时付款方另记「付」(OUT)
SELECT p.trig_id, s.side,
       IF(s.side = 'IN', p.payee_tenant_id, p.payer_tenant_id)            AS merchant_tenant_id,
       p.payment_no, p.order_group_no, p.ticket_no, p.amt, p.pay_method_type, p.pay_time,
       IF(s.side = 'IN', p.settle_cfg, CAST(NULL AS STRING))              AS settle_cfg,          -- 结算时点配置只对收侧有意义
       CASE WHEN s.side = 'OUT'                    THEN p.payee_tenant_id   -- 付：对方 = 上级供应商
            WHEN p.pay_direction_type = 'OUTBOUND' THEN p.payer_tenant_id   -- 收：下级分销商采购付款，对方 = 分销商
            ELSE 0 END                                                    AS counterparty_id,     -- 收：游客直接付款，对方记 0（散客）
       CASE WHEN s.side = 'OUT'                    THEN 'SUPPLIER'
            WHEN p.pay_direction_type = 'OUTBOUND' THEN 'DISTRIBUTOR'
            ELSE 'CUSTOMER' END                                           AS counterparty_type
FROM pay p
CROSS JOIN UNNEST(ARRAY[CAST('IN' AS STRING), CAST('OUT' AS STRING)]) AS s (side)
WHERE s.side = 'IN' OR p.pay_direction_type = 'OUTBOUND';   -- 每笔都有收方；只有采购付款才有付方

CREATE TEMPORARY VIEW pv AS   -- 首笔：本方这张票这一侧最早的一笔（支付时间，再按支付单号），组合支付票数只记在首笔那一行
SELECT v.*,
       IF(CONCAT(DATE_FORMAT(v.pay_time, 'yyyy-MM-dd HH:mm:ss.SSS'), '|', v.payment_no) = m.main_key, 1, 0) AS main_flag
FROM pv0 v
JOIN (SELECT trig_id, merchant_tenant_id, ticket_no, side,
             MIN(CONCAT(DATE_FORMAT(pay_time, 'yyyy-MM-dd HH:mm:ss.SSS'), '|', payment_no)) AS main_key   -- 时间定长格式化后按字符串比较 = 按时间先后
      FROM pv0
      GROUP BY trig_id, merchant_tenant_id, ticket_no, side) m
  ON m.trig_id = v.trig_id AND m.merchant_tenant_id = v.merchant_tenant_id AND m.ticket_no = v.ticket_no AND m.side = v.side;

CREATE TEMPORARY VIEW dims AS   -- 本方 × 票 一行（同离线 dims）：订单维度、两侧单价（各笔合计）、首笔收 / 首笔付的属性、结算时点
SELECT v.trig_id, g.d0, g.d1, g.etl_time, v.merchant_tenant_id, v.ticket_no, v.order_group_no,
       t.order_no, t.spu_id, t.sku_id, g.channel_type,
       IF(g.operator_type = 'TENANT_STAFF', g.operator_id, CAST(NULL AS BIGINT))  AS seller_staff_id,   -- 员工代下单才有售票员
       'UNSET'                                                                    AS sale_point_code,   -- 待确认：业务库订单上没有售票站点，补齐前记 UNSET（界面「未区分站点」）
       v.sale_unit_price_amt, v.buy_unit_price_amt,
       v.in_payment_no, v.in_pay_time, v.receive_pay_method_type, v.payer_tenant_id, v.payer_type,
       v.pay_pay_method_type, v.payee_tenant_id,
       IF(v.out_payment_no IS NULL, 'SELF', 'SUPPLIER')                           AS payee_type,        -- 本方对这张票有采购付款 = 从上级进货
       COALESCE(v.in_settle_cfg, 'VERIFY')                                        AS settle_timing_type -- 本方首笔收款当天的配置；都没有按核销即结算
FROM (
    SELECT trig_id, merchant_tenant_id, ticket_no,
           MAX(order_group_no)                                                              AS order_group_no,
           SUM(IF(side = 'IN', amt, CAST(NULL AS DECIMAL(18, 6))))                          AS sale_unit_price_amt,   -- 卖出单价 = 本方这张票各笔收款合计
           SUM(IF(side = 'OUT', amt, CAST(NULL AS DECIMAL(18, 6))))                         AS buy_unit_price_amt,    -- 买入单价 = 各笔采购付款合计
           MAX(IF(side = 'IN' AND main_flag = 1, payment_no, CAST(NULL AS STRING)))         AS in_payment_no,
           MAX(IF(side = 'IN' AND main_flag = 1, pay_time, CAST(NULL AS TIMESTAMP(3))))     AS in_pay_time,
           MAX(IF(side = 'IN' AND main_flag = 1, pay_method_type, CAST(NULL AS STRING)))    AS receive_pay_method_type,
           MAX(IF(side = 'IN' AND main_flag = 1, settle_cfg, CAST(NULL AS STRING)))         AS in_settle_cfg,
           MAX(IF(side = 'IN' AND main_flag = 1, counterparty_id, CAST(NULL AS BIGINT)))    AS payer_tenant_id,
           MAX(IF(side = 'IN' AND main_flag = 1, counterparty_type, CAST(NULL AS STRING)))  AS payer_type,
           MAX(IF(side = 'OUT' AND main_flag = 1, payment_no, CAST(NULL AS STRING)))        AS out_payment_no,
           MAX(IF(side = 'OUT' AND main_flag = 1, pay_method_type, CAST(NULL AS STRING)))   AS pay_pay_method_type,
           MAX(IF(side = 'OUT' AND main_flag = 1, counterparty_id, CAST(NULL AS BIGINT)))   AS payee_tenant_id
    FROM pv
    GROUP BY trig_id, merchant_tenant_id, ticket_no
) v
LEFT JOIN tk_ctx t ON t.trig_id = v.trig_id AND t.ticket_no = v.ticket_no
JOIN trig_ctx g ON g.trig_id = v.trig_id;

CREATE TEMPORARY VIEW pvd AS   -- 支付份额 + 本方这张票的维度：四类资金动作都从这一份取，出行时不必再关联维度
SELECT v.trig_id, d.d0, d.d1, d.etl_time, v.merchant_tenant_id, v.ticket_no, v.side, v.payment_no, v.amt, v.pay_time,
       v.pay_method_type, v.counterparty_id, v.counterparty_type, v.main_flag,
       d.order_group_no, d.order_no, d.spu_id, d.sku_id, d.channel_type, d.seller_staff_id, d.sale_point_code,
       d.sale_unit_price_amt, d.buy_unit_price_amt, d.in_payment_no, d.in_pay_time, d.receive_pay_method_type,
       d.payer_tenant_id, d.payer_type, d.pay_pay_method_type, d.payee_tenant_id, d.payee_type, d.settle_timing_type
FROM pv v
JOIN dims d ON d.trig_id = v.trig_id AND d.merchant_tenant_id = v.merchant_tenant_id AND d.ticket_no = v.ticket_no;

CREATE TEMPORARY VIEW ref_tk AS   -- 退款退了哪些票：查退款单，展开 refund_items 的票号；只认订单退款（售后补偿本期不纳入，需求第十章 4）
SELECT r.trig_id, r.refund_detail_no, r.payment_no, r.refund_amt, r.finish_time, k.ticket_no
FROM ref_src r   -- 不查库的退款触发；已记账被跳过的触发在后面关联支付份额（按触发号）时自然落空
JOIN pft_order.t_refund_order /*+ OPTIONS('lookup.cache'='NONE') */ FOR SYSTEM_TIME AS OF r.proc_time AS o
  ON o.refund_no = r.refund_no
-- 一次取出各子单下的全部票号：refund_items = [{orderNo, amount, ticketNos[]}]。
-- 不能先按 '$' 展开成元素再取 '$.ticketNos'：Flink 把对象元素转成 Map 文本（{orderNo=…}），不是 JSON，再解析全为空
CROSS JOIN UNNEST(JSON_QUERY(o.refund_items, 'lax $[*].ticketNos[*]' RETURNING ARRAY<STRING> WITH CONDITIONAL ARRAY WRAPPER)) AS k (ticket_no)
WHERE o.refund_type = 'ORDER_REFUND';


CREATE TEMPORARY VIEW ref_x AS   -- 原支付在被退票上的份额
SELECT r.trig_id, r.refund_detail_no, r.finish_time, r.refund_amt, p.payment_no, p.ticket_no, p.amt AS pay_amt
FROM ref_tk r
JOIN pay p ON p.trig_id = r.trig_id AND p.payment_no = r.payment_no AND p.ticket_no = r.ticket_no;

CREATE TEMPORARY VIEW ref_amt AS   -- 退款落到票（同离线 ref）：按原支付分到这些票上的金额占比累计取整；整单全退时每票冲减 = 当初收到的额
SELECT trig_id, refund_detail_no, finish_time, payment_no, ticket_no,
       CAST(IF(tot_amt > 0,
               ROUND(refund_amt * cum_amt / tot_amt, 6) - ROUND(refund_amt * (cum_amt - pay_amt) / tot_amt, 6),
               ROUND(refund_amt * seq / cnt, 6) - ROUND(refund_amt * (seq - 1) / cnt, 6)) AS DECIMAL(18, 6)) AS amt
FROM (
    SELECT x.trig_id, x.refund_detail_no, x.ticket_no,   -- 同 tk_w：一次组内自关联求累计、合计、序号、张数
           MAX(x.finish_time) AS finish_time, MAX(x.refund_amt) AS refund_amt, MAX(x.payment_no) AS payment_no, MAX(x.pay_amt) AS pay_amt,
           SUM(IF(y.ticket_no <= x.ticket_no, y.pay_amt, 0)) AS cum_amt,
           SUM(IF(y.ticket_no <= x.ticket_no, 1, 0))         AS seq,
           SUM(y.pay_amt)                                    AS tot_amt,
           COUNT(*)                                          AS cnt
    FROM ref_x x
    JOIN ref_x y ON y.trig_id = x.trig_id
    GROUP BY x.trig_id, x.refund_detail_no, x.ticket_no
) c;

CREATE TEMPORARY VIEW act AS   -- 全部资金动作（同离线 ev + act）：一行 = 一个资金动作落在一笔支付份额上；份额与维度整行取自 pvd
-- 收 / 付：支付触发时，重写这一单今天（d0 / d1）的全部支付份额——组合支付后到的一笔会把先到那笔的单价合计、首笔标记一起刷新。
-- 「只在支付触发时写」由第 4 步关联 rule_ctx 保证（收付 / 支付即结算的规则只挂在支付触发上），这里不按触发类型过滤：
-- 否则这个过滤会被下推到触发流，计划里多出一整份触发阶段的查库
SELECT 'PAYMENT' AS source_type, v.payment_no AS source_no, v.pay_time AS event_time, v.amt AS event_amt, v.*
FROM pvd v
WHERE DATE_FORMAT(v.pay_time, 'yyyyMMdd') IN (v.d0, v.d1)
UNION ALL
-- 退 / 退回：退款上下游成对冲减（5.2 退款联动）——本方退给下级记收侧，上级退回本方记付侧
SELECT 'REFUND', r.refund_detail_no, rd.finish_time, r.amt, v.*
FROM ref_amt r
JOIN ref_day rd ON rd.refund_detail_no = r.refund_detail_no AND rd.finish_day = DATE_FORMAT(r.finish_time, 'yyyyMMdd')
JOIN pvd v ON v.trig_id = r.trig_id AND v.payment_no = r.payment_no AND v.ticket_no = r.ticket_no
UNION ALL
-- 核销即结算：票今天核销，本方这张票的每一笔收 / 付份额各自结转（组合支付按各笔合计结转）
SELECT 'VERIFY', vd.frozen_no, vd.release_time, v.amt, v.*
FROM ver_src c   -- 不查库的核销触发；已记账被跳过的触发没有 pvd 行，关联落空
JOIN ver_day vd ON vd.ticket_no = c.ticket_no AND vd.release_day = c.release_day
JOIN pvd v ON v.trig_id = c.trig_id AND v.ticket_no = c.ticket_no
WHERE v.settle_timing_type = 'VERIFY'
UNION ALL
-- 支付即结算 · 收侧：每笔收款入账当时结转它自己
SELECT 'PAY_SETTLE', v.payment_no, v.pay_time, v.amt, v.*
FROM pvd v
WHERE v.side = 'IN' AND v.settle_timing_type = 'PAY' AND DATE_FORMAT(v.pay_time, 'yyyyMMdd') IN (v.d0, v.d1)
UNION ALL
-- 支付即结算 · 付侧：本方首笔收款入账时，这张票的各笔采购付款一起结转（成本随收入同时确认）；来源单号 / 时间取那笔首笔收款
SELECT 'PAY_SETTLE', v.in_payment_no, v.in_pay_time, v.amt, v.*
FROM pvd v
WHERE v.side = 'OUT' AND v.settle_timing_type = 'PAY' AND DATE_FORMAT(v.in_pay_time, 'yyyyMMdd') IN (v.d0, v.d1);

-- ============ 第 4 步 · 出行：按归属规则落到报表列，写服务表（列与离线逐列同名同义） ============
INSERT INTO dwd.dwd_fin_merchant_order_fund_r_di (
    merchant_tenant_id, fund_event_id, travel_date, adjust_batch_no, event_time, report_code,
    measure_code, fee_type_name, event_amt, balance_effect_amt, ticket_net_qty, confirm_ticket_qty,
    source_type, source_no, payment_no, order_group_no, order_no, ticket_no,
    spu_id, sku_id, channel_type, seller_staff_id, sale_point_code, payer_tenant_id,
    payer_type, payee_tenant_id, payee_type, sale_unit_price_amt, buy_unit_price_amt, receive_pay_method_type,
    pay_pay_method_type, settle_timing_type, orig_travel_date, adjust_row_qty, etl_time
)
SELECT
    r.merchant_tenant_id,
    -- 主键：来源单号 + 支付记录号 + 票 + 本方 + 报表 + 列（与离线同一格式）
    CONCAT_WS(':', r.source_no, r.payment_no, r.ticket_no, CAST(r.merchant_tenant_id AS STRING), rl.report_code, rl.measure_code) AS fund_event_id,
    DATE_FORMAT(r.event_time, 'yyyyMMdd')                          AS travel_date,          -- 按资金动作发生日
    'NONE'                                                         AS adjust_batch_no,      -- 实时只有正常行
    DATE_FORMAT(r.event_time, 'yyyy-MM-dd HH:mm:ss')               AS event_time,
    rl.report_code,                                                                         -- 报表、列、费用类型都由归属规则给出
    rl.measure_code,
    rl.fee_type_name,
    r.event_amt,                                                                            -- 金额（正数）
    CAST(r.event_amt * rl.sign_qty AS DECIMAL(18, 6))              AS balance_effect_amt,   -- 对本报表余额的影响（带符号）
    -- 票数只记在首笔那一行：收 / 付 +1，退 / 退回 −1，结转不改票数；确认票数 = 确认收入 / 成本那一行 +1
    IF(r.main_flag = 1, CASE WHEN rl.measure_code IN ('RECEIVE', 'PAY') THEN 1
                             WHEN rl.measure_code IN ('REFUND', 'RETURN') THEN -1 ELSE 0 END, 0) AS ticket_net_qty,
    IF(r.main_flag = 1 AND rl.measure_code = 'CONFIRM', 1, 0)      AS confirm_ticket_qty,
    r.source_type,
    r.source_no,
    r.payment_no,                                                                           -- 本行这一笔支付记录号（组合支付各笔不同）
    r.order_group_no,
    r.order_no,
    r.ticket_no,
    r.spu_id,
    r.sku_id,
    r.channel_type,
    r.seller_staff_id,
    r.sale_point_code,
    -- 收侧维度：收侧行取本行那一笔；付侧行取本方首笔收款（没有收款时为空）
    IF(r.side = 'IN', r.counterparty_id, r.payer_tenant_id)        AS payer_tenant_id,
    IF(r.side = 'IN', r.counterparty_type, r.payer_type)           AS payer_type,
    -- 付侧维度：付侧行取本行那一笔；收侧行取本方首笔采购付款（自营票没有，记 0）
    COALESCE(IF(r.side = 'OUT', r.counterparty_id, r.payee_tenant_id), 0) AS payee_tenant_id,
    r.payee_type,
    r.sale_unit_price_amt,
    r.buy_unit_price_amt,
    IF(r.side = 'IN', r.pay_method_type, r.receive_pay_method_type) AS receive_pay_method_type,
    IF(r.side = 'OUT', r.pay_method_type, r.pay_pay_method_type)   AS pay_pay_method_type,
    r.settle_timing_type,
    DATE_FORMAT(r.event_time, 'yyyyMMdd')                          AS orig_travel_date,     -- 原业务日期 = 发生日
    1                                                              AS adjust_row_qty,       -- 正常行行存在数 = 1
    r.etl_time
FROM act r
JOIN rule_ctx rl ON rl.trig_id = r.trig_id AND rl.source_type = r.source_type AND rl.direction_type = r.side;
