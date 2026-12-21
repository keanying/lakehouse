# PDQ 即席自助 · 开发手册

| 负责 | 时间 | 里程碑 |
|---|---|---|
| C | 2 – 3 月一期 · 4 – 5 月 AI 写 SQL 内测 · 智能问数待定 | M3 |

> 本篇回答「怎么做」。「做什么、为什么」见 [09 PDQ 即席自助](../技术方案/09_PDQ即席自助.md)。PDQ 不直连 StarRocks：口径来自 PDT（一期为字典导出），数据都经 PDD。页面以原型为准（查询首页、指标查询、数据集浏览、SQL 查询、我的查询）。

## 1 开工准备

### 1.1 前置条件

| # | 要什么 | 找谁 | 最晚 | 没有时的替代 |
|---|---|---|---|---|
| 1 | 即席查询模板 `keanying/hq_data` → `pft_dw/devui/web/query.js`、`query.css` 的副本 | C | 2 月第 1 周 | — |
| 2 | PDD 一期接口（指标查询、数据集查询、SQL schema / validate / query、导出） | C（PDD-06、PDD-08） | 2 月底 | 先用本手册 4 节的返回样例做假数据服务 |
| 3 | 3.0 登录：前端拿令牌的方式、令牌刷新、退出 | 3.0 前端组 | 2 月第 1 周 | 本地自签令牌 |
| 4 | MySQL 库 `pdq`、Redis、Nacos、部署流水线 | 运维 | 2 月第 1 周 | 本地 docker-compose |
| 5 | 大模型网关地址、模型、额度（AI 写 SQL，D5） | 智能体平台组 | 3 月底 | AI 功能隐藏 |

### 1.2 开工第一周（2 月）

| 天 | 做什么 | 产出 |
|---|---|---|
| 1 | 复制模板到 `pdq-web`；后端 `pdq-service` 骨架；建表（3 节） | 页面能打开，后端能启动 |
| 2 | 接 3.0 登录；新增 `pdq-client.js`（统一请求与错误处理） | 未登录跳登录页 |
| 3 | 后端转发 `/pdq/v1/catalog/*` 到 PDD；目录渲染 | 指标目录有真数据 |
| 4 | 指标查询页：条件区 → 请求（5.1） | 能发出第一条查询 |
| 5 | 结果表渲染、数据截至、错误提示 | 端到端出结果 |

## 2 工程

### 2.1 结构

```text
pdq/
├── pdq-web                     前端（从模板复制，原生 JS）
│   ├── query.js / query.css    模板原文件，按 6 节改造
│   ├── pdq-client.js           新增：请求封装、令牌、错误码
│   ├── metric-query.js         新增：指标查询页
│   ├── dataset-browse.js       新增：数据集浏览页
│   ├── home.js / mine.js       新增：查询首页、我的查询
│   └── ai-sql.js               新增（4 月）：AI 输入条
└── pdq-service                 后端（Java 21 + Spring Boot 3.x，可与 PDD 同工程不同模块）
    ├── catalog                 目录：转 PDT / PDD，按权限过滤，缓存 5 分钟
    ├── query                   指标与数据集查询：页面状态 → PDD 请求
    ├── sql                     SQL 页：schema、校验、运行、取消、目录、保存、历史
    ├── userdata                收藏、分享、历史、导出任务
    ├── aisql                   4 月：上下文、提示词、生成、校验修正循环、日志
    └── eval                    评测集与回归
```

### 2.2 约定

- 后端是薄服务：不拼业务 SQL、不判断权限范围，全部交给 PDD；只做页面状态转换、用户数据存取、AI 编排。
- 用户令牌原样透传给 PDD；PDQ 自身只校验登录。
- 前端所有请求经 `pdq-client.js`；错误码映射：401 跳登录、40302 无权限、42204 / 42205 在编辑器标红、42901 限流、50401 超时可重试。

## 3 建表

```sql
CREATE TABLE pdq_query_history (
  id BIGINT AUTO_INCREMENT PRIMARY KEY, user_id VARCHAR(64) NOT NULL,
  query_type VARCHAR(8) NOT NULL COMMENT 'METRIC / DATASET / SQL', query_json JSON NOT NULL,
  pdd_query_id VARCHAR(32) NULL, row_count INT NULL, duration_ms INT NULL,
  created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP, KEY idx_user (user_id, created_at)
) COMMENT '保留 90 天';
CREATE TABLE pdq_favorite (
  id BIGINT AUTO_INCREMENT PRIMARY KEY, user_id VARCHAR(64) NOT NULL, name VARCHAR(64) NOT NULL,
  query_json JSON NOT NULL, sort_no INT NOT NULL DEFAULT 0, created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  KEY idx_user (user_id)
);
CREATE TABLE pdq_share (
  share_id VARCHAR(16) NOT NULL PRIMARY KEY, owner_id VARCHAR(64) NOT NULL, query_json JSON NOT NULL,
  expire_at DATETIME NOT NULL, created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
) COMMENT '只存条件，不存结果；打开时按查看者权限重新查询';
CREATE TABLE pdq_sql_folder (
  id BIGINT AUTO_INCREMENT PRIMARY KEY, owner_id VARCHAR(64) NOT NULL, name VARCHAR(64) NOT NULL,
  parent_id BIGINT NULL, shared TINYINT NOT NULL DEFAULT 0, sort_no INT NOT NULL DEFAULT 0
);
CREATE TABLE pdq_saved_sql (
  id BIGINT AUTO_INCREMENT PRIMARY KEY, user_id VARCHAR(64) NOT NULL, folder_id BIGINT NULL,
  title VARCHAR(128) NOT NULL, sql_text TEXT NOT NULL, params_json JSON NULL,
  source VARCHAR(8) NOT NULL DEFAULT 'MANUAL' COMMENT 'MANUAL / AI', description VARCHAR(512) NULL,
  used_metrics VARCHAR(512) NULL, caliber_flag VARCHAR(16) NULL, last_pdd_query_id VARCHAR(32) NULL,
  promoted_to VARCHAR(64) NULL, updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  KEY idx_user (user_id, folder_id)
);
-- 4 月（AI 写 SQL）
CREATE TABLE pdq_sql_gen_log (
  id BIGINT AUTO_INCREMENT PRIMARY KEY, user_id VARCHAR(64) NOT NULL, mode VARCHAR(8) NOT NULL COMMENT 'GENERATE / EXPLAIN / FIX',
  description VARCHAR(512) NULL COMMENT '已掩码', context_version VARCHAR(64) NULL, generated_sql TEXT NULL,
  fix_rounds TINYINT NOT NULL DEFAULT 0, validate_result JSON NULL, executed TINYINT NOT NULL DEFAULT 0,
  pdd_query_id VARCHAR(32) NULL, rating VARCHAR(4) NULL, llm_ms INT NULL,
  created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP, KEY idx_user (user_id, created_at)
);
CREATE TABLE pdq_eval_case (
  case_id BIGINT AUTO_INCREMENT PRIMARY KEY, question VARCHAR(512) NOT NULL, expected JSON NOT NULL,
  source VARCHAR(16) NOT NULL COMMENT 'BIZ / LOG / MANUAL', tags VARCHAR(128) NULL, enabled TINYINT NOT NULL DEFAULT 1
);
CREATE TABLE pdq_eval_result (
  run_id VARCHAR(32) NOT NULL, case_id BIGINT NOT NULL, actual JSON NULL, passed TINYINT NOT NULL, diff JSON NULL,
  PRIMARY KEY (run_id, case_id)
);
```

问数会话、问答记录等表（`pdq_chat_session`、`pdq_chat_turn`）在智能问数立项后再建，字段见 09 §5.5。

## 4 页面、接口与 PDD 的对应

| 页面 | 前端动作 | PDQ 接口 | 转到 |
|---|---|---|---|
| 查询首页 | 常用指标卡 | `POST /pdq/v1/query/metrics`（今日、近 7 日） | PDD 指标查询 |
| 查询首页 | 收藏、最近查询 | `GET /pdq/v1/favorites`、`/pdq/v1/history` | PDQ 库 |
| 指标查询 | 打开页面 | `GET /pdq/v1/catalog/metrics`、`/catalog/periods` | PDD 元数据（5 月起 PDT） |
| 指标查询 | 查询 | `POST /pdq/v1/query/metrics` | PDD `/metrics/query` |
| 指标查询 | 查看口径 | 目录接口已带口径 | — |
| 指标查询 | 导出 | `POST /pdq/v1/exports` | PDD `/exports` |
| 指标查询 | 收藏 / 分享 | `POST /pdq/v1/favorites`、`/shares` | PDQ 库 |
| 数据集浏览 | 列表 / 明细 | `GET /pdq/v1/catalog/datasets`、`POST /pdq/v1/query/datasets/{code}` | PDD |
| SQL 查询 | 数据资源栏 | `GET /pdq/v1/sql/schema` | PDD `/sql/schema` |
| SQL 查询 | 校验 / 运行 / 停止 | `/pdq/v1/sql/validate`、`/sql/run`、`/sql/run/{id}/cancel` | PDD `/sql/*` |
| SQL 查询 | 目录、保存、历史 | `/pdq/v1/sql/folders`、`/sql/saved`、`/sql/history` | PDQ 库 |
| SQL 查询 | 口径升级 | `POST /pdq/v1/sql/saved/{id}/promote` | PDT `/metrics/from-sql`（5 月） |
| 我的查询 | 历史、收藏、分享、导出任务、我的 SQL | 上述用户数据接口 | PDQ 库 |

## 5 指标查询

### 5.1 页面状态 → PDD 请求

| 页面控件 | 页面状态字段 | PDD 请求字段 | 规则 |
|---|---|---|---|
| 指标（多选 ≤ 20） | `metrics[].code` | `metrics[].code` | 原样 |
| 派生勾选 | `metrics[].derives` | `metrics[].derives` | 默认 `["VAL"]` |
| 周期快捷项 | `period.code` | `period` | HOL 带 `holidayPeriodCode`；CUS 带起止 |
| 截止日 | `anchor` | `asOf` | 默认今天 |
| 含今日实时 | `includeToday` | `asOf` | true → `TODAY`，false → `LATEST_READY` |
| 维度（≤ 5） | `dimensions` | `dimensions` | 只列所有已选指标共同可用的维度 |
| 筛选 | `filters` | `filters` | `{field, op, values}`，op ∈ `= IN BETWEEN` |
| 排序 | `orderBy` | `orderBy` | 默认第一个指标本期值降序 |

请求固定带 `sourceVersion`、`dictionaryRelease`（目录接口返回）与 `limit = 1000`。

### 5.2 结果展示

- 列取 PDD 返回的 `columns`；金额按指标精度、比率加 `%`；环比同比正数绿、负数红。
- 状态条：行数、耗时、`数据截至 {dataAsOf}`；`delayed = true` 时显示黄色提示与 `reason` 的中文说明（`DISTINCT_OFFLINE_ONLY` → 「去重指标只到昨日」）。
- `truncated = true` 时提示「仅显示前 1,000 行，完整数据请导出」。
- 每次查询写 `pdq_query_history`（存页面状态与 `pdd_query_id`）。

### 5.3 收藏与分享

收藏、分享都只存页面状态 JSON。打开分享链接时用查看者自己的令牌重新查询；分享默认 30 天过期。

## 6 SQL 查询页（模板改造）

逐项按 09 §5.4.5 改造清单做，顺序与完成标准：

| 顺序 | 改动 | 完成标准 |
|---|---|---|
| 1 | 新增 `pdq-client.js` | 所有请求带令牌；错误码按 2.2 处理 |
| 2 | `catalog()` 改读 `/sql/schema`，恢复数据资源栏，加「表 / 口径」页签 | 只显示有权限的 `ds.*` 表与字段 |
| 3 | 编辑器补全：表、字段、口径宏（输入 `{{` 触发） | 输入 `{{metric:` 弹出指标列表 |
| 4 | `run()` 改调 `/sql/run`；结果表、状态条（行数、耗时、数据截至、认证 / 自定义口径） | 运行样例 SQL 出真实结果 |
| 5 | 校验失败按返回位置在编辑器标红 | 缺时间条件时提示并定位 |
| 6 | `stopQuery()` 调取消接口 | 运行中点停止，PDD 状态为 CANCELLED |
| 7 | 目录、保存、历史从 localStorage 改后端；首次进入导入本地草稿一次 | 换浏览器后查询还在 |
| 8 | 导出：≤ 1 万行前端 CSV，超过走异步导出 | 10 万行导出可下载 |
| 9 | 工具栏改名与新增「校验」「口径升级」，去掉演示文字 | 页面无演示字样 |

## 7 AI 写 SQL（4 – 5 月内测）

### 7.1 流程

```text
用户描述 → 取上下文（一期：PDD /sql/schema + 指标导出；5 月起 PDT /sql-context）
        → 拼提示词 → 调大模型 → 取出 SQL
        → PDD /sql/validate → 失败则带错误码再调一次，最多修正 2 轮
        → 返回 SQL + 中文说明 + 用到的口径，用户点「放入编辑器」后自己运行
```

### 7.2 提示词骨架

```text
你是票付通数据平台的 SQL 助手。只能使用下面列出的逻辑表、字段和口径宏，写一条 StarRocks SELECT。
规则：必须带时间条件（优先用 {{period:…}}）；指标优先用 {{metric:…}}；不写 DDL/DML；结果加 LIMIT。
表：{tables}
口径：{metrics}
周期：{periods}
示例：{examples}
问题：{description}
只输出 JSON：{"sql": "...", "explain": "...", "usedMetrics": ["A007"]}
```

### 7.3 评测

- 评测集 ≥ 100 条（业务提供 + 一期查询日志反推），每条：问题 → 期望用到的表、指标、周期。
- 指标：校验通过率、口径命中率、执行成功率；每次换模型、改提示词都回归一次，结果写 `pdq_eval_result`。
- 开放条件：口径命中率 ≥ 85%、校验通过率 ≥ 95%，否则只对内测用户开放。

## 8 任务卡

### PDQ-01 模板复制与骨架（C · 1.5 天 · C7）

- **做**：复制模板到 `pdq-web`；`pdq-service` 骨架；建表；接 3.0 登录；`pdq-client.js`。
- **完成标准**：未登录跳登录；登录后页面显示用户名。

### PDQ-02 目录与指标查询页（C · 3 天 · C7）

- **做**：目录接口（转 PDD）；条件区、请求转换（5.1）、结果区（5.2）、历史记录。
- **完成标准**：原型「指标查询」的操作在真服务上可完成；A007 本月按商户结果与 PDD 直接调用一致。

### PDQ-03 数据集浏览与查询首页（C · 1.5 天 · C7）

- **做**：数据集列表、时间与筛选、明细分页、敏感字段脱敏展示；首页指标卡、收藏、最近查询。
- **完成标准**：原型两页接真数据。

### PDQ-04 SQL 查询页改造（C · 3 天 · C7）

- **做**：6 节 9 项。
- **完成标准**：6 节每项完成标准；PDD 8.2 的 SQL 用例在页面上表现正确。

### PDQ-05 收藏、分享、导出与我的查询（C · 1 天 · C7）

- **做**：5.3；导出任务列表；我的 SQL。
- **完成标准**：撤销授权后打开分享与下载均被拒。

### PDQ-06 AI 写 SQL 内测（C · 5 天 · C12）

- **做**：7 节；`ai-sql.js` 输入条（生成 / 解释 / 修正）；生成日志；评测集与回归脚本。
- **完成标准**：评测集跑通并出报告；内测用户可用，其他用户看不到入口。

### PDQ-07 智能问数（待定 · 约 30 天 · D7）

- 负责人到位后按 09 §5.3 实施：同义词与规则解析、大模型抽取槽位、追问、回答模板、评价回流；评测通过后单独验收。

## 9 测试用例

| # | 场景 | 期望 |
|---|---|---|
| U1 | 选 A007 + A008，本月，按商户，含今日 | 金额含今日；买家数提示「去重指标只到昨日」 |
| U2 | 选两个没有共同维度的指标 | 维度下拉为空并提示 |
| U3 | 未勾选含今日实时 | 数据截至昨天 |
| U4 | 结果超过 1,000 行 | 提示导出；导出文件行数完整 |
| U5 | 收藏后改权限再打开 | 按新权限出结果 |
| U6 | 分享给无权限同事 | 打开后无数据或拒绝 |
| U7 | SQL 缺时间条件 | 编辑器标红并提示 |
| U8 | SQL 运行中停止 | 状态变为已停止 |
| U9 | 换浏览器 | 保存的查询与目录仍在 |
| U10 | 令牌过期 | 跳登录，回来后恢复页面状态 |
| U11 | AI 生成的 SQL 校验失败 | 自动修正 ≤ 2 轮，仍失败给出原因 |

## 10 上线清单

- [ ] 5 个页面接真数据；页面无演示字样
- [ ] 9 节用例全部通过；PDD 越权用例在页面上同样被拦截
- [ ] 历史、收藏、分享、导出数据在后端，换浏览器可见
- [ ] SQL 查询只对数据分析角色开放（一期）
- [ ] 告警：PDQ 错误率、PDD 调用超时（接入 14）
- [ ] 回退：前端上一版本可回滚；AI 入口可一键关闭
