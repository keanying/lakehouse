# PDT 标签中心 · 开发手册

| 负责 | 时间 | 里程碑 |
|---|---|---|
| C（B 支援位图同步） | 4 – 5 月指标中心 · 6 – 8 月标签与人群 | M6 M8 |

> 本篇回答「怎么做」。「做什么、为什么」见 [07 PDT 标签中心](../技术方案/07_PDT标签中心.md)。管理端页面以原型为准（指标目录、新建指标、评审台、元素管理、同义词、血缘追溯、标签目录、标签定义、人群圈选、人群包）。

## 1 开工准备

### 1.1 前置条件

| # | 要什么 | 找谁 | 最晚 | 没有时的替代 |
|---|---|---|---|---|
| 1 | 3.0、2.0 字典工作簿当前发布版（`3.0/dist/`、`2.0/dist/`） | A | 4 月第 1 周 | — |
| 2 | PDD 一期在线（PDT 的试算、圈选都调 PDD） | C 自己（M3） | 4 月 | 试算先直连测试 StarRocks |
| 3 | MySQL 库 `pdt`、Redis、Nacos、RocketMQ topic `pdt.metric.changed` | 运维 | 4 月第 1 周 | 本地 docker-compose；变更事件先写表轮询 |
| 4 | 3.0 Keycloak 角色：`pdt_admin`、`metric_owner`、`metric_reviewer` | 3.0 身份组 | 4 月第 1 周 | 本地配置用户角色 |
| 5 | DataWorks OpenAPI 的 AK 与工作空间（标签任务用） | A / 运维 | 6 月第 1 周 | 先生成 SQL 文件人工建节点 |
| 6 | 首批标签清单（≤ 10 个）与业务负责人 | 业务 | 5 月底 | 用营销短信人群、年卡、复购三类起步 |

### 1.2 开工第一周（4 月）

| 天 | 做什么 | 产出 |
|---|---|---|
| 1 | 建工程与管理端脚手架；建表（3 节） | 空服务可启动 |
| 2 | 写 `export_pdt.py` 导出 3.0 字典 JSON | `pdt_import_3.0_<发布号>.json` |
| 3 | 导入接口落库（只建待评审记录） | 234 个口径、指标来源、元素入库 |
| 4 | 指标目录列表与详情接口 | 原型「指标目录」可接真数据 |
| 5 | 导入 2.0 字典，验证同码不同义的两条都能追溯 | 15 §6 样本 1 通过 |

## 2 工程

### 2.1 技术栈

与 PDD 相同（Java 21 + Spring Boot 3.x、MyBatis、MySQL 8.4、Redis、Nacos、RocketMQ、Keycloak）。管理端与 3.0 前端框架一致，页面结构按原型。

### 2.2 仓库结构

```text
pdt/
├── pdt-common     统一返回、错误码、审计字段
├── pdt-meta       指标、来源、版本、元素（维度 / 修饰词 / 周期 / 派生）、同义词
├── pdt-review     评审流、状态机、版本差异
├── pdt-import     字典 JSON 导入、指纹、候选版本
├── pdt-lineage    表、字段、血缘边、关联关系、路径查找、影响分析
├── pdt-macro      口径宏定义、/sql-context
├── pdt-notify     变更事件发布、API 负责人通知
├── pdt-tag        标签定义、规则编译、DataWorks 任务生成、覆盖率回写
├── pdt-crowd      人群条件、位图表达式、人群包版本（执行调 PDD）
├── pdt-web        Controller
└── pdt-admin-ui   管理端前端
```

## 3 建表

库 `pdt`。指标域 11 张（4 月建），血缘 5 张（4 月建），标签与人群 5 张（6 月建）。

```sql
CREATE TABLE pdt_metric (
  metric_id          BIGINT       NOT NULL PRIMARY KEY COMMENT '稳定 ID，雪花',
  metric_code        VARCHAR(64)  NOT NULL COMMENT 'A007 / M0001-D1-VAL / U000001 / S000001',
  source_version     VARCHAR(16)  NOT NULL COMMENT '2.0 / 3.0 / PDT（自定义）',
  dictionary_release VARCHAR(64)      NULL,
  metric_name        VARCHAR(128) NOT NULL,
  metric_type        VARCHAR(16)  NOT NULL COMMENT 'ATOMIC / DERIVED / COMPOSITE / SQL',
  domain_code        VARCHAR(16)  NOT NULL,
  biz_definition     TEXT         NOT NULL,
  formula_desc       TEXT             NULL,
  agg_kind           VARCHAR(16)  NOT NULL COMMENT 'additive / once / distinct / pct / avg / snapshot',
  unit               VARCHAR(16)  NOT NULL,
  precision_num      TINYINT      NOT NULL DEFAULT 2,
  time_caliber       VARCHAR(128)     NULL,
  atomic_code        VARCHAR(32)      NULL,
  modifier_codes     JSON             NULL,
  period_code        VARCHAR(16)      NULL,
  derive_code        VARCHAR(16)      NULL,
  expression         TEXT             NULL COMMENT '复合：{A007} / {A008}',
  sql_template       TEXT             NULL COMMENT 'SQL 指标，只引用 ds.* 与口径宏',
  origin             VARCHAR(16)  NOT NULL COMMENT 'DICT / MANUAL / PDQ_SQL',
  fingerprint        CHAR(71)         NULL COMMENT 'sha256:…，字典导入去重',
  owner_id           BIGINT       NOT NULL,
  status             VARCHAR(16)  NOT NULL DEFAULT 'DRAFT' COMMENT 'DRAFT / REVIEW / CERTIFIED / OFFLINE',
  current_version    INT          NOT NULL DEFAULT 0 COMMENT '0 = 从未认证',
  created_at         DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at         DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  UNIQUE KEY uk_code (source_version, metric_code),
  KEY idx_status (status, domain_code)
);
CREATE TABLE pdt_metric_source (
  metric_id BIGINT NOT NULL, dataset_code VARCHAR(64) NOT NULL, value_expr VARCHAR(512) NOT NULL,
  live_column VARCHAR(64) NULL, grain_dims JSON NOT NULL, priority INT NOT NULL DEFAULT 1,
  PRIMARY KEY (metric_id, dataset_code)
);
CREATE TABLE pdt_metric_version (
  metric_id BIGINT NOT NULL, version INT NOT NULL, definition_json JSON NOT NULL, change_note VARCHAR(512) NULL,
  changed_by BIGINT NOT NULL, certified_by BIGINT NULL, certified_at DATETIME NULL,
  PRIMARY KEY (metric_id, version)
);
CREATE TABLE pdt_metric_scope (
  metric_id BIGINT NOT NULL, scope_type VARCHAR(8) NOT NULL COMMENT 'DIM / PERIOD / DERIVE', scope_code VARCHAR(64) NOT NULL,
  PRIMARY KEY (metric_id, scope_type, scope_code)
);
CREATE TABLE pdt_dimension (
  dim_code VARCHAR(64) NOT NULL PRIMARY KEY, dim_name VARCHAR(64) NOT NULL, data_type VARCHAR(32) NOT NULL,
  label_column VARCHAR(64) NULL, permission_field VARCHAR(16) NULL, dim_table VARCHAR(128) NULL, description VARCHAR(255) NULL
);
CREATE TABLE pdt_modifier (
  modifier_code VARCHAR(16) NOT NULL PRIMARY KEY, modifier_name VARCHAR(64) NOT NULL, dim_code VARCHAR(64) NOT NULL,
  operator VARCHAR(8) NOT NULL, `values` JSON NOT NULL, filter_expr VARCHAR(512) NOT NULL
);
CREATE TABLE pdt_period (period_code VARCHAR(8) NOT NULL PRIMARY KEY, period_name VARCHAR(32) NOT NULL, rule_desc VARCHAR(128) NOT NULL, sort_no INT NOT NULL);
CREATE TABLE pdt_derive (derive_code VARCHAR(8) NOT NULL PRIMARY KEY, derive_name VARCHAR(32) NOT NULL, formula VARCHAR(128) NOT NULL, applies_to VARCHAR(64) NOT NULL);
CREATE TABLE pdt_synonym (
  id BIGINT AUTO_INCREMENT PRIMARY KEY, word VARCHAR(64) NOT NULL, target_type VARCHAR(16) NOT NULL,
  target_code VARCHAR(64) NOT NULL, weight DECIMAL(4,2) NOT NULL DEFAULT 1.00, created_by BIGINT NOT NULL,
  UNIQUE KEY uk_word (word, target_type, target_code)
);
CREATE TABLE pdt_review (
  id BIGINT AUTO_INCREMENT PRIMARY KEY, object_type VARCHAR(16) NOT NULL, object_code VARCHAR(64) NOT NULL,
  version INT NOT NULL, action VARCHAR(16) NOT NULL COMMENT 'SUBMIT / APPROVE / REJECT / OFFLINE',
  operator_id BIGINT NOT NULL, comment VARCHAR(512) NULL, created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  KEY idx_obj (object_type, object_code)
);
CREATE TABLE pdt_import_batch (
  batch_id BIGINT AUTO_INCREMENT PRIMARY KEY, source_version VARCHAR(16) NOT NULL, dictionary_release VARCHAR(64) NOT NULL,
  file_sha256 CHAR(64) NOT NULL, created_qty INT NOT NULL, changed_qty INT NOT NULL, skipped_qty INT NOT NULL,
  status VARCHAR(16) NOT NULL, operator_id BIGINT NOT NULL, created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  UNIQUE KEY uk_release (source_version, dictionary_release)
);

-- 血缘
CREATE TABLE pdt_table (
  table_name VARCHAR(128) NOT NULL PRIMARY KEY, system VARCHAR(8) NOT NULL, layer VARCHAR(8) NOT NULL,
  domain VARCHAR(16) NULL, cn_name VARCHAR(128) NOT NULL, grain VARCHAR(255) NULL, partition_col VARCHAR(32) NULL, source_desc VARCHAR(255) NULL
);
CREATE TABLE pdt_column (
  table_name VARCHAR(128) NOT NULL, column_name VARCHAR(64) NOT NULL, data_type VARCHAR(32) NOT NULL,
  column_kind VARCHAR(16) NOT NULL COMMENT '主键 / 业务主键 / 外键 / 粒度键 / 度量 / 指标 / 维度属性 / 时间 / 拉链',
  cn_name VARCHAR(128) NULL, comment VARCHAR(512) NULL, sensitive_level TINYINT NOT NULL DEFAULT 0,
  PRIMARY KEY (table_name, column_name)
);
CREATE TABLE pdt_lineage_edge (
  id BIGINT AUTO_INCREMENT PRIMARY KEY, from_table VARCHAR(128) NOT NULL, from_column VARCHAR(64) NOT NULL,
  to_table VARCHAR(128) NOT NULL, to_column VARCHAR(64) NOT NULL, transform_desc VARCHAR(512) NULL,
  transform_kind VARCHAR(16) NOT NULL, source VARCHAR(16) NOT NULL, version INT NOT NULL DEFAULT 1,
  KEY idx_to (to_table, to_column), KEY idx_from (from_table, from_column)
);
CREATE TABLE pdt_join_relation (
  rel_id BIGINT AUTO_INCREMENT PRIMARY KEY, left_table VARCHAR(128) NOT NULL, left_columns VARCHAR(255) NOT NULL,
  right_table VARCHAR(128) NOT NULL, right_columns VARCHAR(255) NOT NULL, cardinality VARCHAR(8) NOT NULL,
  zip_condition VARCHAR(255) NULL, partition_aligned TINYINT NOT NULL DEFAULT 0, hit_rate DECIMAL(5,2) NULL,
  status VARCHAR(16) NOT NULL DEFAULT 'ACTIVE', source VARCHAR(16) NOT NULL,
  KEY idx_left (left_table), KEY idx_right (right_table)
);
CREATE TABLE pdt_object_usage (
  object_type VARCHAR(16) NOT NULL, object_code VARCHAR(64) NOT NULL, table_name VARCHAR(128) NOT NULL, column_name VARCHAR(64) NOT NULL,
  PRIMARY KEY (object_type, object_code, table_name, column_name), KEY idx_col (table_name, column_name)
);

-- 标签与人群（6 月）
CREATE TABLE pdt_tag (
  tag_code VARCHAR(16) NOT NULL PRIMARY KEY, tag_name VARCHAR(64) NOT NULL, object_type VARCHAR(16) NOT NULL,
  tag_type VARCHAR(16) NOT NULL, value_type VARCHAR(8) NOT NULL, rule_json JSON NOT NULL, compiled_sql TEXT NULL,
  refresh_cron VARCHAR(32) NOT NULL DEFAULT 'DAILY', dw_node_id VARCHAR(64) NULL, owner_id BIGINT NOT NULL,
  status VARCHAR(16) NOT NULL DEFAULT 'DRAFT', current_version INT NOT NULL DEFAULT 0,
  coverage_rate DECIMAL(6,2) NULL, last_refresh_date VARCHAR(8) NULL
);
CREATE TABLE pdt_tag_value (
  tag_code VARCHAR(16) NOT NULL, value_code VARCHAR(32) NOT NULL, value_name VARCHAR(64) NOT NULL,
  condition_json JSON NULL, sort_no INT NOT NULL, PRIMARY KEY (tag_code, value_code)
);
CREATE TABLE pdt_crowd (
  crowd_code VARCHAR(16) NOT NULL PRIMARY KEY, crowd_name VARCHAR(64) NOT NULL, object_type VARCHAR(16) NOT NULL,
  condition_json JSON NOT NULL, refresh_mode VARCHAR(8) NOT NULL, owner_id BIGINT NOT NULL, status VARCHAR(16) NOT NULL
);
CREATE TABLE pdt_crowd_snapshot (
  crowd_code VARCHAR(16) NOT NULL, version INT NOT NULL, biz_date VARCHAR(8) NOT NULL,
  object_count BIGINT NOT NULL, created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP, PRIMARY KEY (crowd_code, version)
);
CREATE TABLE pdt_feedback (
  feedback_id BIGINT AUTO_INCREMENT PRIMARY KEY, source VARCHAR(8) NOT NULL, question VARCHAR(512) NULL,
  parsed_params JSON NULL, query_id VARCHAR(32) NULL, rating VARCHAR(4) NULL, comment VARCHAR(512) NULL,
  status VARCHAR(16) NOT NULL DEFAULT 'OPEN', handler_id BIGINT NULL, resolution VARCHAR(512) NULL,
  created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
);
```

## 4 字典导入

### 4.1 工作表 → 表

| 字典工作表 | 列 | 写入 |
|---|---|---|
| DWS口径（3.0 234 行） | 口径编码、中文名、口径类型、业务域、业务口径、计算公式、单位、时间口径、精度 | `pdt_metric`（ATOMIC / 计算 → COMPOSITE / 派生 → DERIVED） |
| ADS业务指标 + `ads_model.build()` | combo 的 ADS 表、列、`kind`、`expr`、粒度维度 | `pdt_metric_source`、`pdt_metric_scope` |
| 分层汇总的统计周期、修饰词 | 周期编码与规则、修饰词取值 | `pdt_period`、`pdt_modifier`；派生方式取 `ads_model.DERIVS` |
| 表清单 | 表名、分层、业务域、中文名、粒度 | `pdt_table` |
| 字段清单（4,654 行） | 字段名、类型、字段类别、注释、上游字段 | `pdt_column`；上游字段拆成多条 `pdt_lineage_edge` |
| 总线矩阵 | 表 × 维度 | `pdt_join_relation`（事实 → 维度 N:1，拉链表带有效期条件） |

### 4.2 导出脚本 `3.0/builder/export_pdt.py`

```text
输入：dist/*.xlsx、ads_model.build() 的 model
输出：{"sourceVersion","dictionaryRelease","metrics":[…],"sources":[…],"periods":[…],"modifiers":[…],
       "tables":[…],"columns":[…],"edges":[…],"relations":[…]}
指纹：sha256( unit | timeCaliber | aggKind | formula | sorted(grainDims) | sorted(sources.valueExpr) | distinctKey )
```

2.0 用 `2.0/builder/` 同样产出一份，`sourceVersion = 2.0`。

### 4.3 导入接口 `POST /pdt/v1/import/dictionary`

1. 同 `(sourceVersion, dictionaryRelease)` 已导入且文件哈希相同 → 直接返回上次结果；哈希不同 → 40902 拒绝（发布号内容不可变）。
2. 逐条按 `(source_version, metric_code)` 找已有记录：不存在 → 新建 DRAFT；指纹相同 → 跳过；指纹不同 → 生成候选版本（DRAFT），旧认证版本继续生效。
3. 表、字段、血缘边、关联关系按发布号整体替换（`source = DICT` 的行），`MANUAL` 的行保留。
4. 写 `pdt_import_batch`，返回新建 / 变化 / 跳过数量。

## 5 核心逻辑

### 5.1 状态机与版本

| 当前 | 动作 | 结果 | 条件 |
|---|---|---|---|
| DRAFT | submit | REVIEW | 必填项齐全；复合 / SQL 指标引用的都已认证 |
| REVIEW | approve | CERTIFIED，`current_version + 1`，写 `pdt_metric_version`，发变更事件 | 审批人 ≠ 提交人 |
| REVIEW | reject | DRAFT | 必填意见 |
| CERTIFIED | edit | 新建 DRAFT 候选，旧版继续生效 | — |
| CERTIFIED | offline | OFFLINE | 没有 ONLINE 状态的 PDD API 引用 |

### 5.2 新建派生指标（原型「新建指标」四步）

1. 选原子指标 → 带出 `agg_kind`、单位、来源。
2. 选修饰词 → 每个来源的 `value_expr` 改为条件表达式：`{C}pay_amt` + `channel_type = 'MP'` → `CASE WHEN channel_type = 'MP' THEN {C}pay_amt END`；来源表没有该维度时剔除该来源，全部剔除则 42201。
3. 选周期与派生方式（可留空，调用时指定）。
4. 试算：组装 PDD 指标查询请求（最近 7 天、按第一个粒度维度、前 10 行）调 PDD，页面展示结果与生成的 SQL。

### 5.3 血缘与关联

```sql
-- 字段上游，深度 ≤ 6
WITH RECURSIVE up AS (
  SELECT from_table, from_column, to_table, to_column, transform_desc, 1 AS depth
  FROM pdt_lineage_edge WHERE to_table = ? AND to_column = ?
  UNION ALL
  SELECT e.from_table, e.from_column, e.to_table, e.to_column, e.transform_desc, up.depth + 1
  FROM pdt_lineage_edge e JOIN up ON e.to_table = up.from_table AND e.to_column = up.from_column
  WHERE up.depth < 6
)
SELECT * FROM up;
```

- 关联路径：以 `pdt_join_relation`（ACTIVE）为边做广度优先，最多 3 跳，返回最短路径与 JOIN 片段；拉链表自动带 `t.<业务日期> BETWEEN d.start_date AND d.end_date`，两边都有 `travel_date` 时加分区相等。
- 影响分析：字段下游递归 + `pdt_object_usage` 找到指标、数据集、API、报表及负责人。

### 5.4 变更事件

```json
// RocketMQ topic: pdt.metric.changed
{"metricId": 10007, "code": "A007", "sourceVersion": "3.0", "version": 4, "action": "CERTIFIED", "changedAt": "2027-05-12T10:00:00+08:00"}
```

消费方：PDD 清缓存并刷新元数据；PDQ 刷新目录；PDD 二期按 `pdd_api_metric.bind_mode` 处理 API（LATEST 自动切换并通知调用方，PINNED 标「口径有新版本」）。

### 5.5 `/sql-context`

1. 同义词精确匹配描述中的词 → 指标、修饰词候选。
2. 名称与口径做关键词检索（一期先用 MySQL 全文索引，不上向量库），取前 30 个指标。
3. 每个指标取可用逻辑表，按出现次数选 ≤ 5 张；表与字段调 PDD `/sql/schema` 按用户权限过滤。
4. 附 2 – 3 条同主题的认证 SQL 示例。返回结构见 07 §5.10.2。

### 5.6 标签规则编译（6 月）

规则 `visit_day_qty(N90) >= 2 AND holds_annual_card = true` 编译为：

```sql
INSERT OVERWRITE TABLE dws.dws_cus_tag_value_df PARTITION (travel_date = '${bizdate}', tag_code = 'TP0001')
SELECT m.person_id, 'Y' AS tag_value
FROM (
  SELECT p.person_id, COUNT(DISTINCT t.travel_date) AS visit_day_qty
  FROM dws.dws_cus_customer_trade_di t
  JOIN dim.dim_cus_person_id_map_df p ON p.identity_key = t.buyer_customer_id AND p.travel_date = '${bizdate}'
  WHERE t.travel_date BETWEEN '${bizdate_n90_start}' AND '${bizdate}' AND t.verify_qty > 0
  GROUP BY p.person_id
) m
JOIN dws.dws_cus_customer_lifetime_df l ON l.person_id = m.person_id AND l.travel_date = '${bizdate}'
WHERE m.visit_day_qty >= 2 AND l.holds_annual_card = 1;
```

字段以实际 DWS 为准，编译器按 `pdt_metric_source` 找对象粒度来源；找不到对象粒度来源的指标不能用于标签（提交时拦截）。任务生成器调 DataWorks OpenAPI 创建节点，上游依赖 = 所用表的 `dq.` 节点；节点 ID 回写 `pdt_tag.dw_node_id`。

### 5.7 人群圈选（7 月）

条件 JSON → 位图表达式树 → 交给 PDD `/pdd/v1/crowds/count` 执行（07 §5.8 示例 SQL）。保存时调 PDD 写 `ads_cus_crowd_bitmap_df` 新版本并记 `pdt_crowd_snapshot`。计数先限制在调用方可见范围，再按小样本阈值抑制。

## 6 接口

完整清单见 07 §5.12。一期必须先做的 8 个（PDD、PDQ 依赖）：

| 方法 | 路径 | 调用方 | 任务 |
|---|---|---|---|
| GET | `/pdt/v1/metrics`、`/pdt/v1/metrics/{code}` | PDD、PDQ | PDT-03 |
| GET | `/pdt/v1/elements/{type}` | PDD、PDQ | PDT-04 |
| GET | `/pdt/v1/synonyms?word=` | PDQ | PDT-04 |
| GET | `/pdt/v1/macros` | PDD | PDT-07 |
| GET | `/pdt/v1/sql-context` | PDQ | PDT-07 |
| POST | `/pdt/v1/metrics/from-sql` | PDQ | PDT-07 |
| POST | `/pdt/v1/feedback` | PDQ | PDT-07 |

## 7 任务卡

### PDT-01 工程、建表、导出脚本（C · 4 天 · C8）

- **做**：2.2 工程；3 节指标域与血缘表；`export_pdt.py`（4.2）。
- **完成标准**：3.0、2.0 各导出一份 JSON；同发布号重跑文件哈希不变。

### PDT-02 字典导入（C · 6 天 · C8）

- **做**：4.3 导入接口；指纹去重；候选版本；导入批次记录。
- **完成标准**：3.0 导入 234 个口径与全部来源；2.0 同批导入；两版 M0001-D1-VAL 各自可追溯；同发布号改内容再导入被拒绝。

### PDT-03 指标目录与详情（C · 4 天 · C9）

- **做**：目录（关键词含同义词、业务域、数据域、状态、分页）、详情（口径、公式、来源、可用维度与周期、被哪些 API 使用）；原型「指标目录」接真数据。
- **完成标准**：搜「成交额」能找到 A007；详情与字典一致。

### PDT-04 元素与同义词（C · 2 天 · C9）

- **做**：维度、修饰词、周期、派生方式的增删改查；同义词（冲突标记：同一词指向两个指标时标红）。
- **完成标准**：原型「元素管理」「同义词」两页可用。

### PDT-05 血缘与关联（C · 4 天 · C9）

- **做**：5.3 的四个查询；原型「血缘追溯」接真数据（溯源链、字段详情、键、可关联表、生成 JOIN、找路径）。
- **完成标准**：A007 能追到 `pft-order.t_payment_record`；两张表的关联路径与 JOIN 片段可直接在 StarRocks 执行。

### PDT-06 评审、版本、自定义指标（C · 10 天 · C10）

- **做**：5.1 状态机；评审台（待我评审、字段级差异、影响范围）；新建指标四步与试算（5.2）；变更事件（5.4）。
- **完成标准**：新建「小程序支付金额」派生指标 → 试算结果与手写 SQL 一致 → 评审通过 → PDD 下一次查询用新版本。

### PDT-07 口径宏、SQL 上下文、口径升级，切换 PDD / PDQ（C · 7.5 天 · C11）

- **做**：`/macros`、`/sql-context`（5.5）、`/metrics/from-sql`；配合 PDD-12、PDQ 切换元数据源；从勾选指标生成 PDD API 草稿。
- **完成标准**：M6 门禁通过：同一指标在 PDQ、PDD、BI 结果一致，未认证指标不可查。

### PDT-08 身份归并（C · 10 天 · C13）

- **做**：`dim_cus_person_id_map_df` 的加工 SQL（07 §5.7：身份键图、连通分量、ID 稳定）交 A 的调度；PDT 侧只读。
- **完成标准**：同一游客的证件哈希、手机号哈希、unionid 合并为一个 ID；连续两天 ID 不变。

### PDT-09 标签定义与任务生成（C · 15 天 · C14）

- **做**：标签目录、标签定义页；规则编译（5.6）；DataWorks 任务生成；覆盖率回写。
- **完成标准**：首批标签每天产出，覆盖率在目录可见。

### PDT-10 位图同步（B · 5 天 · B16）

- **做**：标签值 → `ads_cus_tag_bitmap_df`（StarRocks BITMAP），登记就绪；验证 Hive 位图到 StarRocks 的转换方式。
- **完成标准**：位图人数与 Hive 明细 `COUNT(DISTINCT)` 一致。

### PDT-11 人群圈选与人群包（C · 12.5 天 · C15）

- **做**：人群圈选页（且 / 或 / 排除、预估人数）、人群包与版本（5.7）。
- **完成标准**：调换条件顺序人数不变；空条件、非法分档、无权限标签被拦截。

### PDT-12 画像、回流与首批标签上线（C · 12.5 天 · C16）

- **做**：画像分布；问题反馈页（补同义词 / 修口径 / 不处理）；首批 ≤ 10 个标签上线。
- **完成标准**：M8 中 PDT 相关门禁通过。

## 8 测试用例

| # | 场景 | 期望 |
|---|---|---|
| T1 | 两版 M0001-D1-VAL 同批导入 | 两条都能追溯，查询必须带 sourceVersion |
| T2 | 同发布号内容被改后再导入 | 拒绝 |
| T3 | 字典口径单位变化后导入 | 生成候选版本，旧认证版继续生效 |
| T4 | 提交人自己审批 | 拒绝 |
| T5 | 下线被 ONLINE API 引用的指标 | 拒绝并列出 API |
| T6 | 复合指标引用未认证指标 | 42202 |
| T7 | 搜同义词「流水」 | 返回多个候选并带权重 |
| T8 | A007 上游追溯 | 到源库字段，每跳有加工口径 |
| T9 | 拉链维表关联 | JOIN 片段带有效期条件 |
| T10 | 认证新版本 | 1 分钟内 PDD 缓存失效 |
| T11 | 圈选条件调换顺序 | 人数不变 |
| T12 | 圈选人数低于阈值 | 结果被抑制 |

## 9 上线清单

- [ ] 3.0、2.0 字典导入完成，候选版本已评审，首批认证目录由业务签认
- [ ] PDD、PDQ 已切到 PDT 元数据源，20 个回归请求结果一致
- [ ] 变更事件链路演练：认证 → PDD 清缓存 → PDQ 刷新
- [ ] 8 节用例全部通过
- [ ] 回退：PDD 可切回字典导出元数据源
