# 05 StarRocks 服务层

| 负责 | 时间 | 阶段 | 里程碑 | 任务 | 上游 | 下游 |
|---|---|---|---|---|---|---|
| B | 1 月财务 · 2 – 3 月 PDD 首批与其余 · 4 – 5 月 2.0 | 一期 / 后续 | M1 M3 M5 | B2 B6 B7 B8 | 03 04 | 06 07 08 09 12 |

## 1 概述

**定位**：唯一对外服务存储。今日读实时，往日读质检通过的离线服务副本；任何时候不读半成品，任何下游不直连 Hive 或业务库。

**目标**：服务表、副本、物化视图、对外视图按清单上线；READY / STALE 协议对报表服务、PDD、BI 统一生效；同步过程中查询不报错、不读到半成品。

| 做 | 不做 |
|---|---|
| 建表、T+1 同步、就绪登记、对外视图、物化视图、保留策略、账号 | 加工（03 04）、查询生成（08） |
| PDD 首批 ADS 服务副本、2.0 服务副本 | BI 看板（12） |

## 2 现状与输入

`3.0/sql/starrocks/` 32 个脚本，每个分 ① 建表 / 视图、② 同步、③ 离线覆盖、④ ⑤ 保留等段落，按 StarRocks ≥ 3.4 编写（列表达式分区、`dynamic_overwrite`、`information_schema.partitions_meta`）。

## 3 对象清单

| 类型 | 对象 | 数量 | 同步 / 刷新 | 批次 |
|---|---|---|---|---|
| 实时服务表 | `dwd_fin_fund_flow_r_di`、`dwd_fin_merchant_order_fund_r_di` | 2 | 今日 Flink 写；T+1 `sync.` 动态覆盖当日分区 | 1 月 |
| 日终快照 | `dws_fin_account_balance_df`、`dws_fin_merchant_unsettled_df` | 2 | T+1 同步 + 登记 | 1 月 |
| 维表服务副本（分区） | 租户、员工、SPU、SKU、渠道、账户、结算时点 | 7 | T+1 当日分区，拉链只取当前版本 | 1 月 |
| 维表服务副本（整表） | 报表归属规则、报表列定义、枚举码表、日期维 | 4 | 整表原子替换，不登记 | 1 月 |
| 服务端自有表 | `dim_opr_data_ready_f`（就绪登记）、`dim_fin_period_close_f`（关账） | 2 | 调度写入 | 1 月 |
| 财务对外视图 | `ads_view_fin_{adv_receipt,adv_payment,revenue,cost,balance}_detail_r_di` | 5 | 视图，不落数据 | 1 月 |
| 实时物化视图 | 实时销售、实时客流、渠道实时、SKU 实时排行、商户实时概览、平台实时大盘、运营监控、风控预警、实时库存、授信预警 | 10 | `REFRESH ASYNC EVERY 1 MINUTE` | 2 – 3 月 |
| 实时表 | 其余实时 DWD 13 张、DWS 11 张 | 24 | Flink 写 | 2 – 3 月 |
| PDD 首批 ADS 副本 | 见 5.5 | 约 12 | T+1 同步 + 登记 | 2 – 3 月 |
| 时间表副本 | `dim_opr_period_f` | 1 | 年调度整表替换 | 2 月 |
| 2.0 服务副本 | 2.0 ADS 22 张与常用维度 | 约 30 | 同上 | 4 – 5 月 |

## 4 总体设计

```
Hive 当日分区 ── dq.<表> 通过 ── sync.<表>（INSERT OVERWRITE，动态覆盖当日分区）── ready.<表>（登记 READY）
                                                                                    │
报表服务 / PDD / BI ── 前置查询：按表名取 READY 日期 ── 只查这些分区 ───────────────┘
重跑：先标 STALE ── 重跑 ── 逐日重新 READY；期间服务自动退回上一个 READY 版本
```

## 5 详细设计

### 5.1 同步

```sql
-- sync.dim_sup_tenant_zip（等 dq.dim_sup_tenant_zip）
SET dynamic_overwrite = true;             -- 只替换结果涉及的分区（StarRocks ≥ 3.4）
INSERT OVERWRITE dim.dim_sup_tenant_zip
SELECT tenant_id, tenant_no, tenant_name, /* … */ travel_date
FROM hive_catalog.dim.dim_sup_tenant_zip
WHERE travel_date = '${bizdate}' AND end_date = '99991231';
```

- `INSERT OVERWRITE` 内部写临时分区再原子替换：同步中、失败都不影响正在跑的查询。
- 写入行数回传给 `ready.<表>`；同步任务只读 Hive 当日分区。
- 低于 3.4 时改按日 RANGE 动态分区 + `INSERT OVERWRITE … PARTITION (p${bizdate})`。

### 5.2 就绪登记

| 字段 | 含义 |
|---|---|
| `table_name` + `biz_date` | 主键：一张表的一天 |
| `ready_status` | READY / STALE |
| `row_qty`、`dq_rule_qty` | 同步行数、通过的阻断级规则数（调度回传，不读业务表） |
| `version_no`、`batch_no` | 登记版本（重跑 > 1）、调度实例 ID |
| `source_table_name`、`publish_time` | 来源离线表、登记时间 |

### 5.3 读取协议（报表服务、PDD、BI 视图一致）

1. **事实表**：相对周期取所有涉及事实表共同连续 READY 的最近日作为锚点；固定区间内任一日非 READY 则返回 `DATA_NOT_READY`，不改写区间。
2. **维表**：按表名取最大 READY 日，再取当前版本（`end_date = 99991231`）；同步时校验业务键唯一。
3. **今日**：仅当昨日完整、实时字段与离线兼容、水位达标时并入今日实时。
4. **前置查询**：每次查询 1 – 4 条，走 `dim_opr_data_ready_f` 主键前缀；结果带 `dataAsOf`。

```sql
-- 相对周期锚点：两张事实表共同的最近 READY 日
SELECT MIN(last_ready) AS anchor_date
FROM (SELECT table_name, MAX(biz_date) AS last_ready
      FROM dim.dim_opr_data_ready_f
      WHERE table_name IN ('ads.ads_ord_tenant_trade_overview_di', 'ads.ads_ord_channel_sales_structure_di')
        AND ready_status = 'READY'
      GROUP BY table_name) t;
```

### 5.4 重跑、补数与保留

| 场景 | 做法 |
|---|---|
| 重跑 / 补数 | 先把该表及依赖它的快照从起始日标 STALE（`dim_opr_data_ready_f.sql` ②），重跑完逐日重新登记 |
| 已关账期间 | 不重跑，走重述：差额过账为调整行（见 06） |
| 保留 | 日快照近 62 天 + 每月末；维表副本最近 N 个 READY 分区；先摘登记，次日再删分区 |

### 5.5 PDD 首批 ADS 服务副本（建议，2 月与 PDQ 首批场景一起定）

| 表 | 支撑场景 |
|---|---|
| `ads_ord_tenant_trade_overview_di` | 商户经营：支付金额、子单、票数、买家数（位图） |
| `ads_ord_channel_sales_structure_di` | 渠道结构（`ds.channel_sales` 五列转渠道行） |
| `ads_ord_sku_sales_rank_di` | SKU 排行 |
| `ads_ord_refund_analysis_di` | 退款分析 |
| `ads_ord_verify_flow_hrs` | 分时客流 |
| `ads_ord_play_date_booking_df` | 未来游玩日预订 |
| `ads_cus_tourist_portrait_di`、`ads_cus_customer_growth_di` | 客源画像、游客增长 |
| `ads_fin_pay_method_di` | 支付方式结构 |
| `ads_trf_distributor_rank_di` | 分销商排行 |
| `ads_sup_platform_overview_di` | 平台大盘 |
| `ads_inv_stock_sellout_df` | 售罄与上座率 |

### 5.6 对外视图与账号

| 账号 | 权限 | 使用方 |
|---|---|---|
| `sr_sync` | 写 `dim dwd dws ads` | DataWorks 同步、Flink |
| `sr_svc` | 只读服务表、副本、登记表 | 报表服务、PDD |
| `sr_bi` | 只读 `ads_view_*` 与 PDD 发布的数据集视图 | 数易BI、分析人员 |

视图口径与报表服务同一份：同一服务表、同一归属规则与列定义，不另写一套。

## 6 质量与安全

- 维表副本与 Hive 行数一致（质检）；副本业务键唯一。
- `dq.dim_opr_data_ready_f`：应登记未登记、登记与实际行数不一致即告警。
- 账号最小权限；视图是 BI 唯一入口，底表不授 `sr_bi`。

## 7 非功能

| 项 | 目标 |
|---|---|
| 同步窗口 | 全部 `sync.` 在 06:00 前完成 |
| 前置查询 | ≤ 20 ms |
| 物化视图刷新 | 1 分钟；刷新耗时 ≤ 20 秒 |
| 查询 | PDD 指标查询 P95 ≤ 2 秒；财务报表汇总 P95 ≤ 3 秒 |

## 8 监控与运维

导入失败、慢查询（> 5 秒）、BE 磁盘与内存水位、物化视图刷新失败、应登记未登记接入 14。

## 9 测试与验收

| 用例 | 期望 |
|---|---|
| 人为把某表最新日标 STALE | 报表服务与 PDD 自动退回上一 READY 日，结果完整，返回 `delayed` |
| 同步中并发查询 | 不报错、不读到半成品 |
| 维表保留 3 天、最新日 STALE | 关联只读前一个 READY 日，每个事实键只匹配一行 |
| 物化视图刷新后核对 | 关联前后行数与金额一致 |
| `sr_bi` 查底表 | 拒绝 |

## 10 开发与上线计划

| 任务 | 时间 | 人周 | 产出 | 里程碑 |
|---|---|---|---|---|
| B2（服务层部分）财务服务表、快照、11 张维表副本、登记、5 个视图 | 1 月 | 含在 B2 | 建表、同步与登记节点 | M1 |
| B6 PDD 首批 ADS 副本与时间表 | 2 – 3 月 | 1.5 | 同步与登记节点 | M3 |
| B7 10 个物化视图、对账与监控 | 3 月 | 1.5 | 上线记录 | M3 |
| B8 2.0 服务副本、视图、登记 | 4 – 5 月 | 2.0 | 同上 | M5 |

## 11 风险与待定

| 项 | 说明 |
|---|---|
| StarRocks 版本 | ≥ 3.4 是前提（M0 门禁） |
| PDD 首批清单 | 与 PDQ 首批场景 2 月初一起定；未纳入的表 PDQ 不可查 |
| 维表个人信息列 | 副本不同步售票员手机号、商户联系电话（字典待确认 24） |
| 资源 | 物化视图与 PDD 即席 SQL 同集群，SQL 网关用独立资源组 `pdd_adhoc` 隔离 |
