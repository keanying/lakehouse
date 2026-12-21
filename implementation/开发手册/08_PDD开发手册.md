# PDD 数据服务 · 开发手册

| 负责 | 时间 | 里程碑 |
|---|---|---|
| 一期 C · 二期 B | 2 – 3 月一期 · 5 月切 PDT · 7 – 8 月二期 | M3 M6 M8 |

> 本篇回答「怎么做」：开工前要拿到什么、工程怎么建、表怎么建、每一步写什么代码、做到什么算完。「做什么、为什么」见 [08 PDD 数据服务](../技术方案/08_PDD数据服务.md)。任务编号与 [排期](../04_技术方案与里程碑.md) 一致。

## 1 开工准备

### 1.1 前置条件（缺一项就先去要）

| # | 要什么 | 找谁 | 最晚 | 没有时的替代 |
|---|---|---|---|---|
| 1 | StarRocks 服务只读账号 `sr_svc`、即席账号 `sr_adhoc`（绑资源组 `pdd_adhoc`） | B | 2 月第 1 周 | 用测试库 |
| 2 | 首批 12 张 ADS 服务副本 + `dim_opr_period_f`、`dim_opr_data_ready_f`、`dim_sup_tenant_zip` 副本（见 05 §5.5） | B（B6） | 2 月第 2 周 | 先用测试库手工导入 3 天数据 |
| 3 | 指标元数据导出 `metrics.json`（PDD-02 自己做，脚本放 `3.0/builder/`） | C | 2 月第 1 周 | — |
| 4 | 3.0 Keycloak 的 realm、JWKS 地址、令牌里的租户 / 景区 / 角色声明名 | 3.0 身份组 | 2 月第 1 周 | 本地自签令牌 |
| 5 | MySQL 库 `pdd`、Redis、Nacos 命名空间、K8s 命名空间与流水线 | 运维 | 2 月第 1 周 | 本地 docker-compose |
| 6 | 3.0 后端工程脚手架（统一返回、错误码、网关接入规范） | 3.0 架构组 | 2 月第 1 周 | 按本手册 2.3 先写 |

### 1.2 开工第一周

| 天 | 做什么 | 产出 |
|---|---|---|
| 1 | 建仓库与模块（2.2）；本地起 MySQL、Redis；连上测试 StarRocks | 能启动的空服务 + `/actuator/health` |
| 2 | 建表（3 节）；写 `metrics.json` 导出脚本跑通一次 | 表与 26,523 条组合的 JSON |
| 3 | 写数据集配置（4.2）并加载；`GET /pdd/v1/datasets` 返回 12 个 | 元数据可查 |
| 4 | 周期解析 + 就绪检查（5.3 5.4）单测 | 单测通过 |
| 5 | 用 5.6 的样例请求手工拼出 SQL 并在 StarRocks 跑通 | 第一条端到端结果 |

## 2 工程

### 2.1 技术栈（与 3.0 一致）

| 项 | 选型 |
|---|---|
| 运行时 | Java 21 + Spring Boot 3.x |
| 数据访问 | MyBatis（MySQL 元数据）；StarRocks 用 JDBC（`mysql-connector-j`）+ HikariCP，两个连接池：`sr-svc`、`sr-adhoc` |
| 缓存 / 限流 | Redis Cluster + Redisson |
| 配置 / 注册 | Nacos 3.x |
| 认证 | Keycloak JWT（网关已校验，服务内再验签名与声明） |
| SQL 解析 | JSqlParser 5.x（只读校验、改写）；解析不了的语法直接拒绝 |
| 消息 | RocketMQ 5.x（订阅 `pdt.metric.changed`，5 月起） |

### 2.2 仓库结构

```text
pdd/
├── pdd-common      统一返回、错误码、traceId、JSON 工具
├── pdd-meta        数据集、指标元数据源（MetricSource 接口 + 两个实现）
├── pdd-engine      指标查询：Validator → ScopeResolver → SourceSelector → PeriodResolver
│                   → ReadyChecker → Router → SqlBuilder → Executor → Deriver → Assembler
├── pdd-sqlgw       SQL 网关：Parser → ReadonlyValidator → MacroExpander → ScopeRewriter → CostChecker
├── pdd-scope       PDS SDK（一期内置）：ScopeResolver、范围缓存
├── pdd-audit       查询日志异步写、导出任务
├── pdd-api         二期：数据服务 API（项目、版本、发布、网关路由）
├── pdd-app         二期：应用、签名、限流、计量
└── pdd-web         Controller、全局异常、鉴权过滤器
```

### 2.3 统一约定

- 返回：`{"code": 0, "message": "ok", "data": {}, "meta": {}, "traceId": ""}`；错误码见 08 §5.8。
- 每个请求生成 `queryId`（`q_` + 雪花 ID），写入日志与返回。
- 金额按 `DECIMAL(18,6)` 计算，返回时按指标精度舍入。
- 所有 StarRocks 查询加 `/*+ SET_VAR(query_timeout=30) */`；即席 SQL 走 `sr-adhoc` 连接池。

### 2.4 配置项（Nacos `pdd.yaml`）

```yaml
pdd:
  metric-source: DICT_EXPORT        # 5 月改为 PDT
  metric-export-path: oss://pft-dw/pdd/metrics/3.0/demo-v1.json
  dataset-config: classpath:datasets.yaml
  starrocks:
    svc: {url: jdbc:mysql://sr-fe:9030/ads, user: sr_svc, pool: 20}
    adhoc: {url: jdbc:mysql://sr-fe:9030/ads, user: sr_adhoc, pool: 5}
  limits: {max-range-days: 400, max-rows: 10000, sql-timeout-s: 30, max-scan-partitions: 400}
  cache: {ttl-s: 300, today-ttl-s: 60}
  pds: {mode: BUILTIN, cache-ttl-s: 300}
```

## 3 建表

库 `pdd`，字符集 `utf8mb4`。一期 4 张，二期 7 张。

```sql
-- 一期
CREATE TABLE pdd_dataset (
  dataset_code     VARCHAR(64)  NOT NULL PRIMARY KEY COMMENT '逻辑表编码，如 trade_overview（对外写作 ds.trade_overview）',
  dataset_name     VARCHAR(128) NOT NULL,
  theme            VARCHAR(32)  NOT NULL COMMENT '主题：交易 / 核销 / 财务 / 客户 / 分销 / 运营',
  offline_object   VARCHAR(128) NOT NULL COMMENT '离线服务副本，如 ads.ads_ord_tenant_trade_overview_di',
  realtime_object  VARCHAR(128)     NULL COMMENT '今日对象，如 ads.ads_view_ord_tenant_trade_overview_r_di',
  ready_table      VARCHAR(128) NOT NULL COMMENT '就绪登记用的表名',
  time_field       VARCHAR(64)  NOT NULL DEFAULT 'travel_date',
  grain_dims       JSON         NOT NULL COMMENT '["seller_tenant_id"]',
  scope_field      VARCHAR(64)      NULL COMMENT '行级范围字段，如 seller_tenant_id',
  scope_type       VARCHAR(16)      NULL COMMENT 'TENANT / DISTRIBUTOR / ORG',
  max_range_days   INT          NOT NULL DEFAULT 400,
  owner_id         BIGINT       NOT NULL,
  status           VARCHAR(16)  NOT NULL DEFAULT 'DRAFT' COMMENT 'DRAFT / PUBLISHED / OFFLINE',
  version          INT          NOT NULL DEFAULT 1,
  created_at       DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at       DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP
) COMMENT '数据集（逻辑表）';

CREATE TABLE pdd_dataset_field (
  dataset_code     VARCHAR(64)  NOT NULL,
  field_name       VARCHAR(64)  NOT NULL COMMENT '逻辑字段名，对外可见',
  physical_expr    VARCHAR(255) NOT NULL COMMENT '物理列或表达式，如 pay_amt；渠道行转列用白名单表达式',
  field_label      VARCHAR(128) NOT NULL,
  data_type        VARCHAR(32)  NOT NULL,
  role             VARCHAR(16)  NOT NULL COMMENT 'DIM / MEASURE / TIME / ATTR',
  label_of         VARCHAR(64)      NULL COMMENT 'ATTR 字段对应的 DIM，如 seller_tenant_name → seller_tenant_id',
  live_expr        VARCHAR(255)     NULL COMMENT '今日对象中的对应列；为空表示不支持实时',
  sensitive_level  TINYINT      NOT NULL DEFAULT 0 COMMENT '0 公开 … 3 不可见',
  sort_no          INT          NOT NULL DEFAULT 0,
  PRIMARY KEY (dataset_code, field_name)
) COMMENT '数据集字段';

CREATE TABLE pdd_query_log (
  query_id         VARCHAR(32)  NOT NULL,
  created_at       DATETIME(3)  NOT NULL,
  caller_type      VARCHAR(8)   NOT NULL COMMENT 'USER / APP',
  caller_id        VARCHAR(64)  NOT NULL,
  app_key          VARCHAR(64)      NULL,
  entry            VARCHAR(8)   NOT NULL COMMENT 'PDQ / API / BI / AGENT',
  request_type     VARCHAR(16)  NOT NULL COMMENT 'METRIC / DATASET / SQL / TEMPLATE / CROWD',
  sql_source       VARCHAR(8)       NULL COMMENT 'MANUAL / AI',
  caliber          VARCHAR(16)      NULL COMMENT 'CERTIFIED / CUSTOM',
  object_codes     VARCHAR(512)     NULL,
  params           JSON             NULL COMMENT '敏感值已掩码',
  raw_sql          TEXT             NULL,
  sql_fingerprint  CHAR(32)         NULL,
  sql_text         VARCHAR(4096)    NULL COMMENT '执行 SQL，截断 4 KB',
  scope            JSON             NULL COMMENT '范围摘要',
  data_as_of       VARCHAR(10)      NULL,
  cache_hit        TINYINT      NOT NULL DEFAULT 0,
  row_count        INT              NULL,
  duration_ms      INT              NULL,
  status           VARCHAR(16)  NOT NULL COMMENT 'OK / REJECTED / FAILED / TIMEOUT / CANCELLED',
  error_code       INT              NULL,
  PRIMARY KEY (query_id, created_at),
  KEY idx_caller (caller_id, created_at),
  KEY idx_status (status, created_at)
) COMMENT '查询审计，按天分区，保留 180 天'
PARTITION BY RANGE COLUMNS (created_at) (PARTITION p20270201 VALUES LESS THAN ('2027-02-02'));

CREATE TABLE pdd_export_job (
  job_id           VARCHAR(32)  NOT NULL PRIMARY KEY,
  query_id         VARCHAR(32)  NOT NULL,
  caller_id        VARCHAR(64)  NOT NULL,
  status           VARCHAR(16)  NOT NULL COMMENT 'QUEUED / RUNNING / DONE / FAILED',
  row_count        INT              NULL,
  file_url         VARCHAR(512)     NULL,
  expire_at        DATETIME         NULL,
  created_at       DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP,
  KEY idx_caller (caller_id, created_at)
) COMMENT '异步导出';

-- 二期
CREATE TABLE pdd_api_project (
  project_code VARCHAR(32) NOT NULL PRIMARY KEY COMMENT '进入调用路径 /pdd/v1/data/{project}/…',
  project_name VARCHAR(64) NOT NULL, owner_id BIGINT NOT NULL, description VARCHAR(255) NULL
);
CREATE TABLE pdd_api (
  api_code VARCHAR(64) NOT NULL PRIMARY KEY, project_code VARCHAR(32) NOT NULL,
  api_name VARCHAR(128) NOT NULL, url_path VARCHAR(128) NOT NULL, method VARCHAR(8) NOT NULL DEFAULT 'POST',
  api_type VARCHAR(16) NOT NULL COMMENT 'METRIC / DATASET / SQL', dataset_code VARCHAR(64) NULL,
  metric_request JSON NULL, sql_template TEXT NULL, params_schema JSON NOT NULL, result_schema JSON NOT NULL,
  cache_ttl INT NOT NULL DEFAULT 300, rate_limit_qps INT NOT NULL DEFAULT 20, timeout_s INT NOT NULL DEFAULT 10,
  max_rows INT NOT NULL DEFAULT 1000, version INT NOT NULL DEFAULT 1,
  status VARCHAR(16) NOT NULL DEFAULT 'DRAFT' COMMENT 'DRAFT / PENDING / APPROVED / ONLINE / OFFLINE',
  origin VARCHAR(8) NOT NULL DEFAULT 'PDD' COMMENT 'PDD / PDT', owner_id BIGINT NOT NULL, approved_by BIGINT NULL,
  updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  UNIQUE KEY uk_path (project_code, url_path, method)
);
CREATE TABLE pdd_api_metric (
  api_code VARCHAR(64) NOT NULL, metric_id BIGINT NOT NULL, source_version VARCHAR(16) NOT NULL,
  bind_mode VARCHAR(8) NOT NULL COMMENT 'LATEST / PINNED', metric_version INT NULL, alias VARCHAR(64) NULL,
  PRIMARY KEY (api_code, metric_id)
);
CREATE TABLE pdd_api_release (
  release_id BIGINT AUTO_INCREMENT PRIMARY KEY, api_code VARCHAR(64) NOT NULL, snapshot JSON NOT NULL,
  env VARCHAR(8) NOT NULL COMMENT 'PRE / PROD', diff JSON NULL, status VARCHAR(16) NOT NULL,
  approved_by BIGINT NULL, created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP, KEY idx_api (api_code)
);
CREATE TABLE pdd_app (
  app_key VARCHAR(64) NOT NULL PRIMARY KEY, app_name VARCHAR(128) NOT NULL,
  app_type VARCHAR(16) NOT NULL COMMENT 'INTERNAL / EXTERNAL', owner_id BIGINT NOT NULL, channel_id BIGINT NULL,
  secret_cipher VARCHAR(512) NOT NULL COMMENT 'KMS 加密', ip_whitelist VARCHAR(1024) NULL,
  rate_limit_qps INT NOT NULL DEFAULT 20, daily_quota INT NOT NULL DEFAULT 100000, status VARCHAR(16) NOT NULL
);
CREATE TABLE pdd_app_grant (
  app_key VARCHAR(64) NOT NULL, object_type VARCHAR(16) NOT NULL COMMENT 'DATASET / API / METRIC',
  object_code VARCHAR(64) NOT NULL, data_scope JSON NOT NULL, granted_by BIGINT NOT NULL, expire_at DATETIME NULL,
  PRIMARY KEY (app_key, object_type, object_code)
);
CREATE TABLE pdd_usage_daily (
  stat_date DATE NOT NULL, app_key VARCHAR(64) NOT NULL, api_code VARCHAR(64) NOT NULL,
  call_qty INT NOT NULL, error_qty INT NOT NULL, row_qty BIGINT NOT NULL, p95_ms INT NOT NULL,
  PRIMARY KEY (stat_date, app_key, api_code)
);
```

## 4 元数据

### 4.1 指标导出 `metrics.json`（一期元数据源）

脚本：`3.0/builder/export_metrics.py`，复用 `ads_model.build()` 的结果，不重写口径逻辑。每条记录：

```json
{
  "sourceVersion": "3.0",
  "dictionaryRelease": "demo-v1",
  "code": "A007",
  "name": "支付金额（GMV）",
  "aggKind": "additive",
  "unit": "元",
  "precision": 2,
  "bizDefinition": "支付成功子单的成交金额，不扣退款",
  "sources": [
    {"dataset": "trade_overview", "valueExpr": "{C}pay_amt", "liveColumn": "pay_today_amt", "grainDims": ["seller_tenant_id"], "priority": 1},
    {"dataset": "channel_sales", "valueExpr": "{C}pay_amt", "liveColumn": null, "grainDims": ["seller_tenant_id", "channel_type"], "priority": 2}
  ],
  "allowedPeriods": ["D1", "WTD", "LW", "MTD", "LM", "QTD", "LQ", "HTD", "LH", "YTD", "LY", "N7", "N30", "N90", "N180", "N365", "HOL", "CUS"],
  "allowedDerives": ["VAL", "AVG", "PREV", "MOM", "LYV", "YOY", "WOW", "SHR"],
  "fingerprint": "sha256:…"
}
```

字段来源：`aggKind` = combo 的 `kind`；`valueExpr` = combo 的 `expr`；`grainDims` = `model['dims'][ADS 表]`；名称与口径取 DWS 口径表。`MetricSource` 接口：

```java
public interface MetricSource {
    MetricDef get(String sourceVersion, String code);          // 找不到抛 40401
    List<MetricDef> list(String sourceVersion, String keyword);
    String release();                                           // 当前发布号，进缓存键
}
// 一期 DictExportMetricSource：启动时加载 JSON 到内存；5 月 PdtMetricSource：调 GET /pdt/v1/metrics/{code}，本地缓存 + 订阅变更清缓存
```

### 4.2 首批数据集配置 `datasets.yaml`

```yaml
- code: trade_overview
  name: 商户经营概览
  theme: 交易
  offline: ads.ads_ord_tenant_trade_overview_di
  realtime: ads.ads_view_ord_tenant_trade_overview_r_di
  ready: ads.ads_ord_tenant_trade_overview_di
  grain: [seller_tenant_id]
  scope: {field: seller_tenant_id, type: TENANT}
  fields:
    - {name: seller_tenant_id, role: DIM, type: BIGINT, label: 卖家租户ID}
    - {name: seller_tenant_name, role: ATTR, labelOf: seller_tenant_id, expr: "t.tenant_name", join: tenant}
    - {name: pay_amt, role: MEASURE, type: DECIMAL, label: 支付金额, live: pay_today_amt}
    - {name: pay_buyer_bitmap, role: MEASURE, type: BITMAP, label: 支付买家位图}
- code: channel_sales
  name: 渠道销售结构
  offline: ads.ads_ord_channel_sales_structure_di
  grain: [seller_tenant_id, channel_type]
  unpivot:                              # 五列转渠道行，白名单
    dim: channel_type
    columns: {MP: mp_pay_amt, H5: h5_pay_amt, PC: pc_pay_amt, OFFLINE: offline_pay_amt, API: api_pay_amt}
```

其余 10 张按 05 §5.5 清单补齐：`sku_rank`、`refund_analysis`、`verify_flow_hrs`、`play_date_booking`、`tourist_portrait`、`customer_growth`、`pay_method`、`distributor_rank`、`platform_overview`、`stock_sellout`。启动时校验：配置的每个物理列在 StarRocks `information_schema.columns` 中存在，否则启动失败。

## 5 指标查询引擎

请求与返回格式见 08 §5.7。处理链（每一步一个类，单测独立）：

| # | 类 | 输入 → 输出 | 失败 |
|---|---|---|---|
| 1 | `RequestValidator` | 请求 → 合法请求；指标 ≤ 20、维度 ≤ 5、limit ≤ 10,000 | 40001 |
| 2 | `ScopeResolver` | 令牌 → `Scope{tenantIds, distributorIds, allRows}` | 40301 |
| 3 | `SourceSelector` | 指标 × 维度 → 每个指标选一个来源数据集 | 42201 / 42202 |
| 4 | `PeriodResolver` | 周期 + 截止日 → 本期 / 上期 / 同期区间 | 40001 |
| 5 | `ReadyChecker` | 数据集 + 区间 → 可读区间、`dataAsOf`、`delayed` | DATA_NOT_READY |
| 6 | `Router` | 是否并入今日实时 | — |
| 7 | `SqlBuilder` | 计划 → SQL（每个来源一条） | — |
| 8 | `Executor` | SQL → 行；查缓存、超时、取消 | 50401 |
| 9 | `Deriver` | 本期 / 上期 / 同期值 → 派生列 | — |
| 10 | `Assembler` | 合并多来源、补名称列、排序、截断 | — |

### 5.1 来源选择

1. 对每个指标取 `sources`，按 `priority` 升序。
2. 选第一个 `grainDims ⊇ 请求维度` 且已发布的数据集。
3. 都不满足 → 42202，返回可用维度组合。
4. 多个指标落在同一数据集时合成一条 SQL；落在不同数据集时各出一条，`Assembler` 按维度键合并。

### 5.2 区间（读 `dim_opr_period_f`）

```sql
SELECT start_date_no, end_date_no, prev_start_date_no, prev_end_date_no,
       ly_start_date_no, ly_end_date_no, wow_date_no, scan_start_date_no, period_day_qty
FROM dim.dim_opr_period_f
WHERE anchor_date_no = ? AND period_type_code = ?          -- HOL 另加 holiday_period_code = ?
```

`CUS` 不查表：本期 = 前端起止；上期 = 等长前移；同期 = 去年同日。结果缓存到第二天 00:05。

### 5.3 就绪检查

```sql
SELECT table_name, MAX(biz_date) AS last_ready
FROM dim.dim_opr_data_ready_f
WHERE table_name IN (?, ?) AND ready_status = 'READY'
GROUP BY table_name;
-- 固定区间再查：区间内每一天都 READY（COUNT = 天数），否则 DATA_NOT_READY
```

| 情况 | 处理 |
|---|---|
| 相对周期（MTD、N7 等） | 截止日 = min(请求截止日, 各表 last_ready)；截止日变了则 `delayed=true` 并重新解析区间 |
| 固定周期（CUS、LM、HOL 已结束） | 区间内有一天不是 READY → 返回 `DATA_NOT_READY`，不改区间 |
| 维表 | 取 `dim_sup_tenant_zip` 的 last_ready 作为关联分区 |

### 5.4 实时路由

`asOf = TODAY` 且同时满足才并入今日：昨天 READY；所有请求指标的来源字段有 `live`；指标 `aggKind` 不是 `distinct`（去重只到离线截止日，`reason = DISTINCT_OFFLINE_ONLY`）。并入时，离线 SQL 截到昨天，另查今日对象，在 `Assembler` 相加。

### 5.5 SQL 生成规则

| aggKind | 本期列表达式（`{R}` = 区间条件） |
|---|---|
| additive / once | `SUM(CASE WHEN {R} THEN col END)` |
| distinct | `BITMAP_UNION_COUNT(CASE WHEN {R} THEN col_bitmap END)` |
| pct / avg | `SUM(CASE WHEN {R} THEN num END) / NULLIF(SUM(CASE WHEN {R} THEN den END), 0)` |
| snapshot | `SUM(CASE WHEN a.travel_date = {区间末日} THEN col END)` |

上期、同期把 `{R}` 换成对应区间。行级范围在内层 `WHERE` 注入，先于聚合。名称列在外层关联维表 READY 分区。

### 5.6 完整样例

请求：A007（支付金额）、A008（支付买家数），本月，按商户，含环比同比，截止 2027-03-15，用户可见商户 1001、1002。

```sql
SELECT x.seller_tenant_id, t.tenant_name AS seller_tenant_name,
       x.a007_cur,
       (x.a007_cur - x.a007_prev) * 100 / NULLIF(x.a007_prev, 0) AS a007_mom,
       (x.a007_cur - x.a007_ly)   * 100 / NULLIF(x.a007_ly, 0)   AS a007_yoy,
       x.a008_cur
FROM (
  SELECT a.seller_tenant_id,
         SUM(CASE WHEN a.travel_date BETWEEN p.start_date_no      AND p.end_date_no      THEN a.pay_amt END) AS a007_cur,
         SUM(CASE WHEN a.travel_date BETWEEN p.prev_start_date_no AND p.prev_end_date_no THEN a.pay_amt END) AS a007_prev,
         SUM(CASE WHEN a.travel_date BETWEEN p.ly_start_date_no   AND p.ly_end_date_no   THEN a.pay_amt END) AS a007_ly,
         BITMAP_UNION_COUNT(CASE WHEN a.travel_date BETWEEN p.start_date_no AND p.end_date_no THEN a.pay_buyer_bitmap END) AS a008_cur
  FROM ads.ads_ord_tenant_trade_overview_di a
  JOIN dim.dim_opr_period_f p
    ON p.anchor_date_no = '20270314' AND p.period_type_code = 'MTD'   -- 截止日已按 READY 退到 14 日
  WHERE a.travel_date BETWEEN p.scan_start_date_no AND p.end_date_no
    AND a.seller_tenant_id IN (1001, 1002)                            -- 范围注入
  GROUP BY a.seller_tenant_id
) x
LEFT JOIN dim.dim_sup_tenant_zip t
  ON t.tenant_id = x.seller_tenant_id AND t.travel_date = '20270314'  -- 维表 READY 日
ORDER BY x.a007_cur DESC
LIMIT 100;
```

返回 `meta`：`dataAsOf = 2027-03-14`、`delayed = true`、`reason = DISTINCT_OFFLINE_ONLY`（A008 不并今日）。

### 5.7 派生计算（`Deriver`）

| 派生 | 公式 |
|---|---|
| VAL | 本期 |
| AVG | 本期 / `period_day_qty`（只对 additive / once） |
| PREV / LYV | 上期值 / 同期值 |
| MOM / YOY | (本期 − 上期) × 100 / 上期；上期为 0 或空 → NULL |
| WOW | 仅 D1：(T − T−7) × 100 / T−7 |
| SHR | 本行本期 / 全部行本期合计 × 100（在结果集上算） |
| pct 类的环比 | 改为差值：本期 − 上期（百分点） |

### 5.8 缓存与保护

- 缓存键：`sha256(规范化请求 + 范围摘要 + 指标发布号 + 各表 last_ready)`；读缓存前仍做鉴权。
- 跨度 > `max-range-days`、预估分区 > `max-scan-partitions` → 42203。
- 同一用户并发 ≤ 3；结果 > `max-rows` 截断并 `truncated = true`，提示走导出。

## 6 SQL 网关（PDQ 自写 / AI 写 SQL）

| # | 步骤 | 规则 | 失败 |
|---|---|---|---|
| 1 | 解析 | JSqlParser 解析为单条语句 | 42204 |
| 2 | 只读校验 | 只允许 `SELECT` / `WITH`；禁 `INTO`、`OUTFILE`、DDL、DML、`SET`、多语句；函数白名单 | 42204 |
| 3 | 表与字段 | 只能引用 `ds.*` 逻辑表与登记字段；敏感级 ≥ 2 的字段拒绝 | 40302 |
| 4 | 宏展开 | `{{metric:A007}}` → 按 5.5 展开；`{{period:MTD}}` → `travel_date BETWEEN 'x' AND 'y'` | 42201 |
| 5 | 时间条件 | 每个逻辑表必须带 `travel_date` 条件（宏或显式） | 42205 |
| 6 | 范围改写 | 每个 `ds.x` 替换为 `(SELECT … FROM 物理表 WHERE 范围) ds_x` | — |
| 7 | 成本检查 | `EXPLAIN` 取扫描分区数；> 上限拒绝；自动补 `LIMIT 10000` | 42203 |
| 8 | 执行 | `sr-adhoc` 连接池，超时 30 秒，可取消 | 50401 |
| 9 | 口径标识 | 只用了宏与认证指标 → CERTIFIED，否则 CUSTOM | — |

改写样例：

```sql
-- 用户写
SELECT seller_tenant_id, {{metric:A007}} AS pay_amt
FROM ds.trade_overview WHERE {{period:MTD}} GROUP BY seller_tenant_id;

-- 网关执行
SELECT seller_tenant_id, SUM(pay_amt) AS pay_amt
FROM (SELECT * FROM ads.ads_ord_tenant_trade_overview_di
      WHERE seller_tenant_id IN (1001, 1002)) ds_trade_overview
WHERE travel_date BETWEEN '20270301' AND '20270314'
GROUP BY seller_tenant_id
LIMIT 10000;
```

## 7 任务卡

### PDD-01 工程骨架（C · 2 天 · C4）

- **做**：按 2.2 建多模块工程；统一返回、错误码、traceId 过滤器；Keycloak JWT 解析；健康检查；流水线部署到测试环境。
- **完成标准**：测试环境 `GET /actuator/health` 为 UP；带 3.0 令牌访问 `/pdd/v1/ping` 返回用户 ID 与租户。

### PDD-02 指标导出与元数据源（C · 2 天 · C4）

- **做**：写 `3.0/builder/export_metrics.py`（4.1）；实现 `DictExportMetricSource`；`GET /pdd/v1/metrics?keyword=`。
- **完成标准**：导出 3.0 全部组合；A007、A008、A016 定义与字典一致；指纹不变时重跑结果完全相同。

### PDD-03 数据集与字段（C · 1.5 天 · C4）

- **做**：建一期 4 张表；加载 `datasets.yaml`；启动时校验物理列；`GET /pdd/v1/datasets`、`/{code}` 按权限过滤字段。
- **完成标准**：12 个数据集可查；故意写错一个列名时服务启动失败并指出列名。

### PDD-04 周期与就绪（C · 2 天 · C4）

- **做**：`PeriodResolver`、`ReadyChecker`（5.2 5.3）。
- **完成标准**：单测覆盖 18 种周期；把某表最新日标 STALE，相对周期退一天、固定周期返回 DATA_NOT_READY。

### PDD-05 来源选择与 SQL 生成（C · 4 天 · C4）

- **做**：`SourceSelector`、`SqlBuilder`（5.1 5.5），四种 aggKind，范围注入，名称列关联，渠道行转列。
- **完成标准**：5.6 样例生成的 SQL 与文中一致（空白除外）；10 个回归样例的结果与 `ads_model.query_sql()` 生成的 SQL 结果一致。

### PDD-06 执行、派生、组装与审计（C · 3.5 天 · C4）

- **做**：`Executor`（超时、取消）、`Deriver`、`Assembler`、`pdd_query_log` 异步写；`POST /pdd/v1/metrics/query`、`/datasets/{code}/query`。
- **完成标准**：A007 + A008 本月按商户端到端返回，金额与手工 SQL 一致；审计表有记录，敏感参数已掩码。

### PDD-07 实时路由、缓存与保护（C · 3 天 · C5）

- **做**：5.4、5.8；Redis 缓存；并发与跨度限制。
- **完成标准**：今日支付后 1 分钟内 A007 含今日；A008 不含今日且 `reason` 正确；同请求第二次命中缓存；跨度 401 天返回 42203。

### PDD-08 SQL 网关（C · 4 天 · C5）

- **做**：第 6 节全部步骤；`/pdd/v1/sql/schema`、`/sql/validate`、`/sql/query`、取消。
- **完成标准**：8.2 的 SQL 用例全部按期望通过或拒绝；6 节改写样例结果正确。

### PDD-09 异步导出（C · 1.5 天 · C5）

- **做**：`/pdd/v1/exports`；后台线程分页拉取写 CSV 到 OSS，签名链接 24 小时过期；下载前复验权限。
- **完成标准**：10 万行导出 1 分钟内完成；撤销授权后下载链接失效。

### PDD-10 PDS 最小实现（C · 2.5 天 · C6）

- **做**：`ScopeResolver` 从令牌声明取租户 / 景区；配置表兜底；`decide` 缓存 5 分钟；审计记录拒绝。
- **完成标准**：11 §9 越权用例全部拦截。

### PDD-11 PDQ 联调与一期上线（C · 含在 C5）

- **做**：按 PDQ 手册的接口清单逐个联调；压测（指标查询 50 QPS，P95 ≤ 2 秒）；上线检查清单（9 节）。
- **完成标准**：M3 门禁中 PDD 相关项全部通过。

### PDD-12 元数据源切到 PDT（C · 5 月 · C11）

- **做**：实现 `PdtMetricSource`；订阅 `pdt.metric.changed` 清缓存；配置 `metric-source: PDT` 灰度。
- **完成标准**：切换前后 20 个回归请求结果一致；PDT 新认证一个版本后，下一次查询使用新版本。

### PDD-13 数据服务 API（B · 20 天 · B12）

- **做**：二期 7 张表；API 管理接口与状态机（草稿 → 审核中 → 待上线 → 已上线 → 已下线）；指标 API（复用引擎）、数据集 API、SQL 模板 API（走网关）；`/pdd/v1/data/{project}/{path}` 路由；`/apis/from-metrics`；版本与发布快照；圈选计数。参考 `keanying/dynamic-api-system` 的模板引擎、参数校验、缓存与发布。
- **完成标准**：原型「指标 → 数据服务 → 业务调用」路线在真实服务上走通；已上线 API 修改后必须发新版本。

### PDD-14 应用接入与计量（B · 10 天 · B13）

- **做**：应用、AppKey / Secret（KMS 加密）、HMAC-SHA256 签名与 5 分钟时间窗、IP 白名单、Redis 令牌桶限流、日配额、`pdd_usage_daily` 汇总、管理端。
- **完成标准**：签名错、超时间窗、超配额分别返回 40102 / 40102 / 42902；调用统计页数字与审计表一致。

### PDD-15 完整 PDS 与开放平台迁移（B · 20 天 · B14 B15）

- **做**：接入 11 的完整关口；按 08 §10 的迁移步骤逐个迁移现有接口。
- **完成标准**：外部应用全部经 PDD；老接口提前 30 天通知后下线。

## 8 测试用例

### 8.1 指标查询

| # | 场景 | 期望 |
|---|---|---|
| Q1 | A007 本月按商户 | 与手工 SQL 一致 |
| Q2 | A008 跨两天同一买家 | 只计 1 人 |
| Q3 | A007 + A008 含今日 | A007 含今日；A008 截到昨天，`reason = DISTINCT_OFFLINE_ONLY` |
| Q4 | 按渠道查 A008 | 42202（渠道表无买家位图），不静默丢筛选 |
| Q5 | 某表最新日 STALE，查 N7 | 截止日退一天，`delayed = true` |
| Q6 | 查上月，月中某日 STALE | DATA_NOT_READY |
| Q7 | 用户只能看 1001，筛选 1002 | 空结果，不报错 |
| Q8 | 上期为 0 | 环比为 NULL |
| Q9 | 跨度 401 天 | 42203 |
| Q10 | 同请求连续两次 | 第二次 `cacheHit = true` |

### 8.2 SQL 网关

| # | SQL | 期望 |
|---|---|---|
| S1 | `SELECT … FROM ds.trade_overview WHERE {{period:MTD}}` | 通过，CERTIFIED |
| S2 | 无时间条件 | 42205 |
| S3 | `DELETE …` / `SELECT … INTO OUTFILE` | 42204 |
| S4 | 引用物理表 `ads.ads_…` | 40302 |
| S5 | 两条语句 `;` 分隔 | 42204 |
| S6 | 引用敏感级 3 字段 | 40302 |
| S7 | `{{metric:A008}}` 用在渠道表 | 42201，提示可用的表 |
| S8 | 扫描超过 400 分区 | 42203 |
| S9 | 无 LIMIT | 自动补 `LIMIT 10000` |
| S10 | 运行中取消 | 状态 CANCELLED，StarRocks 查询被 kill |

## 9 上线清单

- [ ] 12 个数据集的物理列校验通过，就绪登记每天有记录
- [ ] 8.1、8.2 用例全部通过；越权用例（11 §9）全部拦截
- [ ] 压测：指标查询 50 QPS、P95 ≤ 2 秒；SQL 网关 5 并发不影响报表服务
- [ ] 审计日志完整，敏感参数已掩码
- [ ] 告警：错误率 > 1%、P95 超阈值、即席资源组排队（接入 14）
- [ ] 回退：上一镜像可一键回滚；`metric-source` 可切回 `DICT_EXPORT`
