# 07 PDT 标签中心

| 负责 | 时间 | 阶段 | 里程碑 | 任务 | 上游 | 下游 |
|---|---|---|---|---|---|---|
| C（B 支援位图同步） | 4 – 5 月指标中心 · 6 – 8 月标签与人群圈选 | 后续（一期用字典导出口径） | M6 M8 | C8 – C11 C13 – C16 B16 | 03 字典 · 05 | 08 09 12 |

> 原「产品技术方案」已并入本篇。标「建议」的是方案设计，标「待定」的需开工前确认。依据：`architecture/AI＋数据平台_总体架构图.html`、3.0 字典、`3.0/builder/ads_model.py`。

## 1 概述

### 1.1 定位

PDT 在架构出口层，位于 PDS 权限关口之下，与 PDK（知识服务）、PDD（数据服务）并列。它为 PDD、PDQ、数易BI、智能体平台提供**口径**：

- 指标是什么、怎么算、能按哪些维度和周期看；
- 标签是什么、给谁打、怎么算；
- 同一个词在所有地方指同一个东西（统一口径）。

PDT 不直接对外查数。所有查询都由 PDD 按 PDT 的定义生成 SQL 并执行；用户在 PDQ 自写或让 AI 写的 SQL，通过 PDT 提供的**口径宏**引用认证口径，常用的自定义 SQL 可以提交评审，升级为认证口径。

### 1.2 目标

| 阶段 | 目标 | 衡量 |
|---|---|---|
| 第一年 | 核心指标认证，统一口径；首批标签与人群圈选可用 | 认证指标覆盖核心看板；PDQ / BI / 接口同指标结果一致 |
| 第二年 | 游客身份归并、标签体系、人群圈选全面推广 | 标签覆盖营销主要场景 |
| 第三年 | 景区自定义指标，标签复用 | 自定义指标占比、标签复用率 |

### 1.3 范围

| 做 | 不做 |
|---|---|
| 指标：定义、认证、版本、血缘、同义词 | 对外取数接口（PDD） |
| 维度、修饰词、统计周期、派生方式的统一管理 | 页面查数、问数（PDQ） |
| 标签：定义、计算任务生成、质量监控 | 权限规则（PDS） |
| 人群：圈选条件、人群包版本 | 数据加工本身（PDG / PDE 执行 PDT 生成的任务） |
| 回流：问答评价、口径纠错的处理 | 营销触达（只提供人群包） |
| SQL 口径：口径宏定义、AI 写 SQL 的上下文、自定义 SQL 的口径升级 | SQL 的校验与执行（PDD） |

---

## 2 用户与场景

| 角色 | 典型场景 |
|---|---|
| 数仓工程师 | 把字典口径导入、维护 SQL 模板、处理口径纠错 |
| 指标负责人（业务 / 财务） | 评审指标定义，签字认证；维护同义词 |
| 业务分析 / 运营 | 在认证指标上组合自定义指标；定义标签与人群 |
| 营销 | 圈选人群、导出人群包 |
| 下游系统（PDD、PDQ、BI、智能体平台） | 读取指标、标签目录与定义 |

---

## 3 功能清单

| 模块 | 功能 | 优先级 | 期次 |
|---|---|---|---|
| 指标目录 | 按主题树浏览、关键词 / 同义词搜索、查看定义 | P0 | 4 – 5 月 |
| 血缘追溯 | 指标溯源到源库字段；点字段看上下游与加工口径；表的主键 / 外键与可关联表、关联条件；两表关联路径 | P0 | 4 – 5 月 |
| 影响分析 | 字段或表变更时，列出受影响的下游表、指标、API、报表 | P1 | 5 月 |
| 生成数据服务 API | 指标目录多选指标，或新建自定义指标认证后，一键生成 PDD 指标 API 草稿（带指标、共同维度与周期），在 PDD 配置发布后给业务调用 | P0 | 7 月（随 PDD 二期） |
| 指标定义 | 原子指标、派生指标、复合指标的新建与编辑 | P0 | 4 – 5 月 |
| 评审认证 | 提交、评审、认证、下线；版本对比 | P0 | 4 – 5 月 |
| 元素管理 | 维度、修饰词、统计周期、派生方式 | P0 | 4 – 5 月 |
| 字典导入 | 从 3.0 / 2.0 字典导入口径、ADS 指标 | P0 | 4 – 5 月 |
| 同义词 | 词 → 指标 / 维度 / 修饰词 | P0 | 4 – 5 月 |
| 自定义指标 | 业务在认证原子指标上组合派生指标 | P1 | 4 – 5 月 |
| 回流处理 | 问答评价、口径纠错的待办与处理记录 | P1 | 5 月起 |
| 口径宏 | `{{metric:…}}`、`{{period:…}}` 的定义与展开规则（一期由 PDD 按字典导出实现，5 月起读 PDT） | P0 | 4 – 5 月 |
| SQL 上下文 | 给 AI 写 SQL 的逻辑表说明、口径宏、维度、示例 SQL | P0 | 4 – 5 月 |
| 口径升级 | PDQ 提交的自定义 SQL → 自定义指标 / SQL 指标，走评审认证 | P1 | 5 月起 |
| 变更通知 | 口径变更推送给 PDD（清缓存）、BI（提示） | P1 | 4 – 5 月 |
| 身份归并 | 统一游客 ID 映射 | P0 | 6 – 8 月 |
| 标签定义 | 属性、规则、统计标签；值域定义 | P0 | 6 – 8 月 |
| 标签计算 | 生成 DataWorks 任务、同步位图、覆盖率监控 | P0 | 6 – 8 月 |
| 人群圈选 | 条件组合、预估人数、保存人群包 | P0 | 6 – 8 月 |
| 画像 | 人群分布（客源地、年龄段、性别等） | P1 | 6 – 8 月 |
| 实时标签 | 当日入园等 | P2 | 第二年 |
| 景区自定义指标 | 景区在自己范围内定义指标 | P2 | 第三年 |

---

## 4 产品设计

### 4.1 指标模型

```
派生指标 = 原子指标 + 修饰词（筛选） + 维度 + 统计周期 + 派生方式
复合指标 = 指标之间的运算（如 客单价 = 支付金额 ÷ 支付买家数）
SQL 指标 = 用 SQL 定义的口径（PDT 模型表达不了时使用），只能引用逻辑表与口径宏
```

**原子指标**：业务过程的度量，来自字典「DWS 口径」。示例：

| 编码 | 英文名 | 名称 | 公式 | 单位 | 时间口径 |
|---|---|---|---|---|---|
| A007 | `pay_amt` | 支付金额（GMV） | SUM(单价 × 购买数量)；子单已支付；不扣退款 | 元 | 支付成功时间 |
| A008 | `pay_buyer_qty` | 支付买家数 | COUNT(DISTINCT 买家 ID)；剔除匿名与租户代下单占位买家 | 人 | 支付成功时间 |

**聚合类型**（决定跨天怎么汇总，取自 `ads_model.py`）：

| 类型 | 含义 | 跨区间汇总 |
|---|---|---|
| additive | 可加 | SUM(日值) |
| once | 一次性事件 | SUM(日值) |
| distinct | 去重 | BITMAP_UNION_COUNT(日位图) |
| pct | 比率（%） | SUM(日分子) ÷ SUM(日分母) |
| avg | 均值 / 比值 | SUM(日分子) ÷ SUM(日分母或位图计数) |
| snapshot | 快照 | 取区间末日的值 |

**统计周期**（18 种，取自 `ads_model.py`，时间表 `dim_opr_period_f` 预置 17 种，自定义由调用方传起止日）：

| 编码 | 名称 | 本期区间 | 环比基期 | 同比基期 |
|---|---|---|---|---|
| D1 | 当日 | [T, T] | 前一日 | 去年同日 |
| WTD / LW | 本周 / 上周 | [本周一, T] / 上周整周 | 上周同期 / 上上周 | 去年同周 |
| MTD / LM | 本月 / 上月 | [本月 1 日, T] / 上月整月 | 上月同期 / 上上月 | 去年同月 |
| QTD / LQ | 本季 / 上季 | — | — | 去年同季 |
| HTD / LH | 本半年 / 上半年度 | — | — | 去年同半年 |
| YTD / LY | 本年 / 上年度 | [1 月 1 日, T] / 去年整年 | 去年同期 / 前年 | — |
| N7 / N30 / N90 / N180 / N365 | 近 N 日 | [T − N + 1, T] | 前 N 天 | 去年同期 |
| HOL | 节假日 | 假期首日至 min(末日, T) | 节前同等天数 | 去年同一假期 |
| CUS | 自定义 | 调用方传入 | 前一等长区间 | 去年同期 |

**派生方式**（11 种）：

| 编码 | 名称 | 计算 | 适用 |
|---|---|---|---|
| VAL | 本期值 | 按聚合类型汇总 | 全部 |
| AVG | 日均值 | 本期值 ÷ 区间天数 | 可加、一次性、快照；多日周期 |
| PREV | 上期值 | 环比基期汇总 | 全部 |
| MOM | 环比增长率 | (本期 − 上期) × 100 ÷ 上期，上期为 0 时为空 | 非比率 |
| MOMD | 环比变化 | 本期率 − 上期率（百分点） | 比率 |
| LYV | 去年同期值 | 同比基期汇总 | 全部 |
| YOY | 同比增长率 | (本期 − 去年同期) × 100 ÷ 去年同期 | 非比率 |
| YOYD | 同比变化 | 本期率 − 去年同期率（百分点） | 比率 |
| WOW | 周同比增长率 | (当日 − 上周同日) × 100 ÷ 上周同日 | 仅 D1 |
| WOWD | 周同比变化 | 当日率 − 上周同日率 | 比率，仅 D1 |
| SHR | 占比 | 带修饰词的本期值 × 100 ÷ 不带修饰词的本期值 | 可加、一次性、去重 |

**修饰词**：业务上的筛选条件，落为维度上的过滤。示例：渠道类型 = 小程序 → `channel_type = 'MP'`。

**编码规则（建议）**

| 对象 | 规则 | 示例 |
|---|---|---|
| 原子指标 | 沿用字典 A 编码 | A007 |
| 字典生成的业务指标 | 在来源版本内按 m、period、d 展开，共 26,523 个 | 3.0 的 M0001-D1-VAL 当日支付金额 |
| 自定义派生 / 复合指标 | U + 6 位序号 | U000001 |
| SQL 指标 | S + 6 位序号 | S000001 |
| 维度 | 小写英文，与 ADS 列名一致 | `seller_tenant_id` |
| 修饰词 | M + 3 位序号 | M001 渠道类型 = 小程序 |
| 标签 | T + 对象缩写 + 4 位序号 | TP0001（游客标签） |
| 人群包 | CR + 6 位序号 | CR000001 |

### 4.2 生命周期

```
草稿 ──提交──▶ 评审中 ──通过──▶ 已认证 ──下线申请──▶ 已下线
  ▲              │驳回                │修改
  └──────────────┘                    └──▶ 新版本草稿（旧版本继续生效，直到新版本认证）
```

- 只有「已认证」对 PDD、PDQ、BI 可见；
- 修改已认证指标会生成新版本草稿，认证后替换；旧版本保留，可按版本号查询；
- 下线前列出依赖方（看板、接口、标签），通知后才可下线。

### 4.3 页面

| 页面 | 主要内容 |
|---|---|
| 指标目录 | 左：主题树（交易、核销、财务、客户、商户、库存、营销、运营、渠道，对应命名规范的业务域）；中：列表（编码、名称、类型、状态、负责人），可多选；顶部搜索支持同义词；选中后「生成数据服务 API」 |
| 指标详情 | 基本信息、业务口径、公式、可用维度、可用周期、可用派生、来源表与列、血缘（点开进入血缘追溯）、版本历史、被谁使用 |
| 血缘追溯 | 从指标或任意表.字段进入；上方溯源链（ADS → DWS → DWD → ODS → 源库，选中字段高亮）；下方左：字段详情（加工口径、上游、下游）；下方右：所在表的键与可关联表（关联条件、基数、拉链条件、命中率），可生成 JOIN 片段；顶部切换上游 / 下游 / 影响分析、层数 |
| 新建 / 编辑指标 | 原子：选来源表与列、聚合类型、时间口径；派生：选原子指标 → 修饰词 → 周期 → 派生方式，实时预览名称与样例结果（调 PDD 试算）；复合：表达式编辑器，只能引用已认证指标 |
| 评审台 | 待我评审列表；版本差异对比（字段级）；通过 / 驳回 + 意见 |
| 元素管理 | 维度、修饰词、周期、派生方式的维护 |
| 同义词 | 词条列表、批量导入、冲突检测（一个词指向多个对象时提示） |
| 回流待办 | 来自 PDQ 的点踩、纠错；处理：补同义词 / 修口径 / 不处理（附原因） |
| 标签目录 / 详情 | 同指标目录；详情增加值域、覆盖率、更新时间、计算任务状态 |
| 标签定义 | 选对象 → 选类型 → 配规则（见 5.6）→ 预览覆盖人数 → 提交评审 |
| 人群圈选 | 条件画布：标签条件按「且 / 或 / 非」组合，实时预估人数；保存为人群包；查看画像分布 |
| 人群包 | 版本列表（日期、人数）、更新方式（一次性 / 每日）、导出与授权记录 |

---

## 5 技术方案

### 5.1 架构

```
                    PDT 管理端（Web）
                           │
  ┌──────────────── pdt-service ────────────────┐
  │ 指标管理 · 元素管理 · 同义词 · 评审 · 版本     │
  │ 标签管理 · 人群管理 · 回流 · 变更通知          │
  │ 任务生成器（标签 / 人群 → DataWorks 节点）    │
  └──────┬─────────────┬──────────────┬─────────┘
         │             │              │
     MySQL 元数据   DataWorks OpenAPI   消息（变更事件）
                       │                    │
             Hive 标签值 → StarRocks 位图    PDD 清缓存 / BI 提示
                                             
  读取方：PDD（定义、SQL 模板）· PDQ（目录、同义词）· BI · 智能体平台
```

- 服务形态（建议）：与 3.0 微服务技术栈一致，注册与配置走 Nacos，经统一网关对外；
- 依赖：MySQL（元数据）、Redis（目录缓存）、DataWorks OpenAPI（创建与发布节点）、StarRocks（位图表）、消息队列（变更事件，用 3.0 已有的消息总线）。

### 5.2 数据模型（MySQL 元数据，建议）

**pdt_metric 指标**

| 字段 | 类型 | 说明 |
|---|---|---|
| metric_id | BIGINT PK | PDT 分配的稳定 ID |
| metric_code | VARCHAR(64) | A007 / M0001-D1-VAL / U000001 |
| source_version | VARCHAR(16) | 2.0 或 3.0，联合发布号、对象类型和编码唯一 |
| dictionary_release | VARCHAR(64) | 不可变字典发布号 |
| metric_name | VARCHAR(128) | 支付金额（GMV） |
| metric_type | VARCHAR(16) | ATOMIC / DERIVED / COMPOSITE / SQL |
| domain_code | VARCHAR(16) | ord / fin / cus …（命名规范的业务域） |
| biz_definition | TEXT | 业务口径 |
| formula_desc | TEXT | 公式说明（展示） |
| agg_kind | VARCHAR(16) | additive / once / distinct / pct / avg / snapshot |
| unit | VARCHAR(16) | 元 / 人 / 张 / % |
| precision_num | TINYINT | 小数位 |
| time_caliber | VARCHAR(128) | 支付成功时间（pay_time） |
| atomic_code | VARCHAR(32) | 派生指标的原子指标 |
| modifier_codes | JSON | 派生指标的修饰词 |
| period_code | VARCHAR(16) | 派生指标固定周期（可空：调用时指定） |
| derive_code | VARCHAR(16) | 派生指标固定派生方式（可空） |
| expression | TEXT | 复合指标表达式，如 `{A007} / {A008}` |
| sql_template | TEXT | SQL 指标的定义：只引用逻辑表 `ds.*` 与口径宏，带 `{{period}}` 占位；由 PDD 校验后执行 |
| origin | VARCHAR(16) | DICT（字典导入）/ MANUAL（管理端）/ PDQ_SQL（PDQ 提交） |
| owner_id | BIGINT | 负责人 |
| status | VARCHAR(16) | DRAFT / REVIEW / CERTIFIED / OFFLINE |
| current_version | INT | 当前生效版本 |
| created_at / updated_at | DATETIME | — |

**pdt_metric_source 指标来源（一个原子指标可落在多张 ADS 表）**

| 字段 | 类型 | 说明 |
|---|---|---|
| metric_id | BIGINT | 关联不可变指标 ID |
| dataset_code | VARCHAR(64) | PDD 数据集编码，如 `ads_ord_tenant_trade_overview` |
| value_expr | TEXT | 日值表达式：`{C}pay_amt`；去重 `{C}pay_buyer_bitmap`；比率 `{C}num / {C}den` |
| grain_dims | JSON | 该表粒度维度，如 `["seller_tenant_id"]` |
| priority | INT | 同粒度多个来源时的优先级 |

**pdt_metric_version 版本**：metric_id、version、definition_json（完整定义快照）、change_note、changed_by、certified_by、certified_at。

**pdt_metric_scope 可用范围**：metric_id、scope_type（DIM / PERIOD / DERIVE）、scope_code。

**pdt_dimension 维度**：dim_code、dim_name、data_type、label_column（名称列，如 `seller_tenant_name`）、permission_field（TENANT / DISTRIBUTOR / ORG / 空）、dim_table（如 `dim_sup_tenant_zip`）、description。

**pdt_modifier 修饰词**：modifier_code、modifier_name、dim_code、operator、values（JSON）、filter_expr（生成好的条件，如 `channel_type = 'MP'`）。

**pdt_period 周期** / **pdt_derive 派生方式**：初始化自 `ads_model.py` 的 PERIODS 与 DERIVS，字段与 4.1 表一致。

**pdt_synonym 同义词**：word、target_type（METRIC / DIM / MODIFIER / TAG）、target_code、weight、created_by。唯一键（word, target_type, target_code）。

**pdt_review 评审记录**：object_type、object_code、version、action（SUBMIT / APPROVE / REJECT / OFFLINE）、operator_id、comment、created_at。

**血缘与关联**：`pdt_table`、`pdt_column`、`pdt_lineage_edge`、`pdt_join_relation`、`pdt_object_usage`，见 5.11.4。

**pdt_feedback 回流**：feedback_id、source（PDQ / BI）、question、parsed_params（JSON）、query_id（对应 PDD 审计）、rating（UP / DOWN）、comment、status（OPEN / FIXED / REJECTED）、handler_id、resolution、created_at。

**pdt_tag 标签**：tag_code、tag_name、object_type（PERSON / TENANT / SKU / DISTRIBUTOR）、tag_type（ATTR / RULE / STAT / REALTIME）、value_type（ENUM / BOOL / RANGE）、rule_json、compiled_sql、refresh_cron、owner_id、status、current_version、coverage_rate、last_refresh_date。

**pdt_tag_value 标签值域**：tag_code、value_code、value_name、condition_json（RANGE / STAT 型的分档条件）、sort_no。

**pdt_crowd 人群**：crowd_code、crowd_name、object_type、condition_json、refresh_mode（ONCE / DAILY）、owner_id、status。

**pdt_crowd_snapshot 人群包版本**：crowd_code、version、biz_date、object_count、sr_table、created_at。

### 5.3 数仓侧表（建议，命名按 `数仓命名规范.md`，开工时定稿）

| 表 | 层 | 粒度 | 说明 |
|---|---|---|---|
| `dim_cus_person_id_map_df` | DIM | 1 行 = 1 个身份键 | 身份键（证件哈希、手机号哈希、unionid、3.0 globalCustomerId）→ 统一游客 ID（BIGINT，位图需要整数） |
| `dws_cus_tag_value_df` | DWS | 对象 × 标签 × 日 | 标签值，Hive 按 `travel_date` 分区 |
| `ads_cus_tag_bitmap_df` | ADS（StarRocks） | 标签 × 值 × 日 | `object_bitmap BITMAP`，每个「标签 = 值」一行 |
| `ads_cus_crowd_bitmap_df` | ADS（StarRocks） | 人群包 × 版本 | 人群包位图 |

### 5.4 指标定义对外格式

PDD 在来源版本和发布号下读取已认证定义。`GET /pdt/v1/metrics/{code}` 解析稳定 ID，返回以下结构。示例发布号仅用于验收。

```json
{
  "metricId": "10007",
  "sourceVersion": "3.0",
  "dictionaryRelease": "demo-v1",
  "code": "A007",
  "name": "支付金额（GMV）",
  "type": "ATOMIC",
  "domain": "ord",
  "aggKind": "additive",
  "unit": "元",
  "precision": 2,
  "timeCaliber": "支付成功时间（pay_time）",
  "bizDefinition": "支付成功子单的成交金额，不扣退款",
  "sources": [
    {"dataset":"ds.trade_overview","offline":"ads_ord_tenant_trade_overview_di","valueExpr":"{C}pay_amt","liveColumn":"pay_today_amt","grainDims":["seller_tenant_id"],"priority":1},
    {"dataset":"ds.channel_sales","offline":"ads_ord_channel_sales_structure_di","valueExpr":"{C}pay_amt","liveColumn":null,"grainDims":["seller_tenant_id","channel_type"],"priority":2}
  ],
  "allowedDims": ["seller_tenant_id", "channel_type"],
  "allowedPeriods": ["D1","WTD","LW","MTD","LM","QTD","LQ","HTD","LH","YTD","LY","N7","N30","N90","N180","N365","HOL","CUS"],
  "allowedDerives": ["VAL","AVG","PREV","MOM","LYV","YOY","WOW","SHR"],
  "status": "CERTIFIED",
  "version": 3,
  "synonyms": ["GMV", "成交额", "支付额"]
}
```

`{C}` 标记区间条件。渠道为逻辑维度，按白名单把 `mp_pay_amt` 等列转行。A008 只登记离线商户来源。版本、权限与降级遵循[双版本指标与查询验收](../技术方案/15_双版本指标与查询验收.md)。

### 5.5 字典导入

1. 读现行 DWS 口径。保留原子、计算、派生三类及来源系统和发布号。
2. 读 `ads_model.py` 的 ADS 指标体系 → 每个原子指标落在哪些 ADS 表的哪一列、聚合类型、粒度维度 → `pdt_metric_source`；
3. 按 ADS.fields 的 m、pers、d 展开本地业务编码，核对公式和来源字段。
4. 读字段清单的上游字段 → 血缘；
5. 导入只生成待评审记录。指纹一致时跳过，变化时产生候选版本。双人复核后发布，旧版可查。

导入脚本放在 builder 中（AI 完成），输出 JSON，由 pdt-service 的导入接口落库。

### 5.6 标签规则与计算

**规则格式**（rule_json）

```json
{
  "object": "PERSON",
  "logic": "AND",
  "conditions": [
    {"kind": "METRIC", "metric": "visit_day_qty", "period": "N90", "op": ">=", "value": 2},
    {"kind": "ATTR", "field": "holds_annual_card", "op": "=", "value": true}
  ]
}
```

- `METRIC` 条件：对象粒度的指标（来自 `dws_cus_customer_lifetime_df`、`dws_cus_customer_trade_di` 等对象粒度 DWS）在某周期内的值；
- `ATTR` 条件：对象属性（客源省、年龄段、性别来自证件前缀，年卡来自订单）；
- 值域型标签（RANGE / STAT）在 `pdt_tag_value` 中按档位定义。

**编译与调度**

1. 规则编译为 Spark SQL，输出（object_id, tag_code, tag_value）写 `dws_cus_tag_value_df` 当日分区；
2. 任务生成器调 DataWorks OpenAPI 创建节点，上游依赖为所用 DWS 表的质检节点，挂日调度；
3. 同步节点把当日标签值按「标签 = 值」聚合为位图写入 StarRocks `ads_cus_tag_bitmap_df`，并登记 `dim_opr_data_ready_f`；
4. 回写 `pdt_tag.coverage_rate`、`last_refresh_date`。

**位图写入**：Hive 侧位图与 3.0 共用一套 UDF（`TO_BITMAP / BITMAP_UNION`），同步时转换为 StarRocks BITMAP；转换方式在环境就绪后验证（待定）。

### 5.7 身份归并

| 步骤 | 做法 |
|---|---|
| 身份键 | 证件号哈希、手机号哈希（ODS 已脱敏为「前缀 + SHA256」，取 `#` 后部分）、微信 unionid、3.0 `Person.globalCustomerId` |
| 规则 | 3.0 设计：租户内按 unionid / 支付宝 ID / 证件号收敛；跨租户以票务 `persons[]` / `globalCustomerId` 为锚点（`pft-hld-overview.md`） |
| 算法 | 身份键构成图，连通分量即同一游客；每日增量合并 |
| ID 稳定 | 已分配的统一游客 ID 不变；两个 ID 合并时保留较小者，另一个记映射，位图重算 |
| 产出 | `dim_cus_person_id_map_df` |

### 5.8 人群圈选

```
条件（标签 = 值 的且 / 或 / 非组合）
  → PDT 校验条件、展开为位图表达式
  → PDD 执行：BITMAP_AND / BITMAP_OR / BITMAP_ANDNOT 后 BITMAP_COUNT，秒级返回人数
  → 保存：写 ads_cus_crowd_bitmap_df 一个版本，记 pdt_crowd_snapshot
  → 使用：营销等下游经 PDD 接口按版本取（计数、分页取 ID，受 PDS 权限与审计约束）
```

示例 SQL（由 PDD 生成执行）：

```sql
SELECT BITMAP_COUNT(BITMAP_AND(a.object_bitmap, b.object_bitmap)) AS person_qty
FROM ads.ads_cus_tag_bitmap_df a
JOIN ads.ads_cus_tag_bitmap_df b
  ON a.travel_date = b.travel_date
WHERE a.travel_date = :ready_date
  AND a.tag_code = 'TP0001' AND a.tag_value = 'Y'
  AND b.tag_code = 'TP0002' AND b.tag_value = 'Y';
```

### 5.9 变更通知

指标认证、下线、新版本生效时发事件 `pdt.metric.changed`（code、version、action）：
- PDD 清该指标相关缓存，下次按新版本生成 SQL；
- PDQ 刷新目录缓存；
- BI 标记使用该指标的看板为「口径已变更」。

指标被 PDD 数据服务 API 引用时（`pdd_api_metric`），变更通知同时发给 API 负责人：「跟随最新」的 API 自动切到新口径并通知调用方；「固定版本」的 API 标「口径有新版本」待确认。指标下线前必须先处理引用它的 API。

### 5.10 SQL 口径

#### 5.10.1 口径宏

| 宏 | 展开规则（由 PDD 执行，规则由 PDT 定义） |
|---|---|
| `{{metric:CODE}}` | 取该指标在当前逻辑表上的来源映射（`pdt_metric_source`），按聚合类型展开：additive / once → `SUM(col)`；distinct → `BITMAP_UNION_COUNT(col_bitmap)`；pct / avg → `SUM(num) / NULLIF(SUM(den), 0)`；snapshot → 区间末日取值。当前表不是该指标来源时报错并提示可用的表 |
| `{{metric:CODE:MOD}}` | 带修饰词，如 `{{metric:A007:M001}}` = 小程序渠道的支付金额，展开为条件聚合 |
| `{{period:CODE}}` | 按截止日与 `dim_opr_period_f` 展开为 `travel_date BETWEEN 起 AND 止` |
| `{{period:CUS:起:止}}` | 自定义区间 |

宏只覆盖可加、去重、比率、快照四类安全聚合；派生（环比、同比）在 SQL 中由用户自行组合，或用指标查询。

#### 5.10.2 给 AI 写 SQL 的上下文

`GET /pdt/v1/sql-context?q=<描述>&user=<令牌>` 返回：

```json
{
  "tables": [{"name": "ds.ads_ord_tenant_trade_overview", "desc": "商户经营概览，粒度：日 × 商户",
              "fields": [{"name": "seller_tenant_id", "role": "DIM", "desc": "卖家租户ID"}, {"name": "travel_date", "role": "TIME"}]}],
  "metrics": [{"code": "A007", "name": "支付金额（GMV）", "definition": "支付成功子单成交金额，不扣退款",
               "macro": "{{metric:A007}}", "availableOn": ["ds.ads_ord_tenant_trade_overview", "ds.ads_ord_channel_sales_structure"]}],
  "modifiers": [{"code": "M001", "name": "渠道类型 = 小程序", "macro": "{{metric:<CODE>:M001}}"}],
  "periods": [{"code": "MTD", "name": "本月", "macro": "{{period:MTD}}"}],
  "examples": [{"question": "本月各商户 GMV", "sql": "SELECT seller_tenant_id, {{metric:A007}} AS pay_amt FROM ds.ads_ord_tenant_trade_overview WHERE {{period:MTD}} GROUP BY seller_tenant_id LIMIT 100"}]
}
```

- 表与字段来自 PDD 并按调用方权限过滤；指标、修饰词、周期、示例来自 PDT；
- 召回：同义词精确匹配 + 名称 / 口径的向量检索，表不超过 5 张、指标不超过 30 个，控制提示词长度；
- 示例 SQL 来自认证的 SQL 指标与人工维护的样例，按主题挑选 2 – 3 条。

#### 5.10.3 口径升级

```
PDQ「我的 SQL」→ 提交
  → PDT 判断：能用模型表达（原子 + 修饰词 + 维度 + 周期 / 指标运算）→ 转成自定义派生 / 复合指标（U 编码）
              表达不了 → 保存为 SQL 指标（S 编码），sql_template = 去掉具体日期、换成 {{period}} 占位的 SQL
              结果是一张明细表而不是一个数 → 转给 PDD 作为数据集（视图）评审
  → 评审：口径负责人核对定义、样例结果
  → 认证：进入指标目录，PDQ 显示为「认证口径」，PDD 可按定义执行
```

### 5.11 血缘追溯与关联关系

搜到指标后，能一路追到它从哪来、经过哪些加工；点任意字段，看它的上下游，以及这张表能和哪些表关联、用什么键关联。

#### 5.11.1 能做什么

| 能力 | 说明 |
|---|---|
| 指标溯源 | 指标 → ADS 字段 → DWS → DWD → ODS → 源库表.字段，每一跳显示加工口径（改名、÷100 转元、汇总、条件） |
| 字段溯源 | 点任意表的任意字段，向上追到源库、向下追到 ADS / 指标 / PDD API / 报表；可选层数 |
| 表关联 | 选一张表，列出它的主键、业务主键、外键、粒度键，以及每个外键能关联的维表 / 事实表、关联条件、基数、拉链条件 |
| 关联路径 | 给两张表，找出最短的关联路径（如 `dwd_ord_order_di` → `dim_prd_sku_zip` → `dim_prd_spu_zip`），并生成 JOIN 片段 |
| 影响分析 | 某字段或某张表要改，列出受影响的下游表、指标、API、报表及负责人 |
| 给 PDQ 用 | SQL 查询页写 JOIN 时，按关联关系补全关联条件；数据资源栏里点字段可看溯源 |

#### 5.11.2 数据从哪来

| 内容 | 来源 | 说明 |
|---|---|---|
| 字段血缘 | 3.0 字典「字段清单」的「上游字段」「加工 / 来源」；构建时 `flow.py` 按加工 SQL 实际读的表重算 | 以 SQL 为准，已校验无环、只读下层、同层一跳 |
| 表血缘 | 字典「表清单」的上游表 / 下游表 | 与字段血缘互相校验 |
| 键 | 字典「字段清单」的「字段类别」：主键 182、业务主键 151、外键 444、粒度键 227、退化维度 202、拉链 14 | 外键的目标表取自字段注释「关联 dim_xxx」，取不到的列为待确认 |
| 一致性维度 | 字典「总线矩阵」 | 哪些事实表共用同一维度，用来推荐跨事实表关联 |
| 指标到字段 | ADS 业务指标的「ADS 表 · 字段名」、DWS 口径的「落地 DWS 表」 | 指标溯源的起点 |
| 下游使用 | PDD 数据集与 API 的字段引用、BI 报表登记 | 影响分析的终点 |
| 关联质量 | 质量规则中的外键命中率（如 `dwd_ord_order_di.sku_id` 在 `dim_prd_sku_zip` 的命中率） | 显示在关联关系旁，命中率低的标黄 |

2.0 的血缘取自 2.0 字典与重构映射表（703 张 Hive 表、173 张回流表），格式一致，2.0 切换前同时可查。

#### 5.11.3 关联关系的规则

| 项 | 规则 |
|---|---|
| 关联条件 | 外键 = 目标表主键；目标表是拉链表（`_zip`）时自动加 `t.<业务日期> BETWEEN d.start_date AND d.end_date`，否则取 `end_date = '9999-12-31'` 的当前版本（页面上让用户选「历史口径 / 当前口径」） |
| 基数 | 事实 → 维度为 N:1；同粒度事实之间按粒度键 1:1；明细 → 汇总不推荐直接关联（会重复计算），页面提示 |
| 分区 | 两边都有 `travel_date` 时，关联条件带上分区相等，避免全表扫描 |
| 可关联判断 | 只有「主键 / 业务主键 / 粒度键 ← 外键」登记过的关系才标「可关联」；其余同名字段只提示「同名字段，未登记关系」 |
| 维护 | 字典导入时自动生成；管理端可补充或停用一条关系，改动进版本记录 |

#### 5.11.4 数据模型（MySQL，建议）

| 表 | 主要字段 |
|---|---|
| pdt_table | table_name（库.表）、layer、domain、cn_name、grain、partition_col、source_desc、owner、system（3.0 / 2.0） |
| pdt_column | table_name、column_name、data_type、column_kind（主键 / 业务主键 / 外键 / 粒度键 / 度量 / 指标 / 维度属性 / 时间 / 拉链 …）、cn_name、comment、sensitive_level |
| pdt_lineage_edge | from_table、from_column、to_table、to_column、transform_desc（加工口径）、transform_kind（RENAME / CAST / AGG / EXPR / FILTER / JOIN_ATTR）、source（DICT / SQL_PARSE / MANUAL）、version |
| pdt_join_relation | rel_id、left_table、left_columns、right_table、right_columns、cardinality（N:1 / 1:1）、zip_condition、partition_aligned、hit_rate、status（ACTIVE / DISABLED / PENDING）、source |
| pdt_object_usage | object_type（METRIC / DATASET / API / REPORT）、object_code、table_name、column_name |

原 `pdt_lineage` 表由 `pdt_lineage_edge` + `pdt_object_usage` 代替。数据量：字段约 4,700、边约 1 万，MySQL 递归查询（CTE）够用，不引入图数据库。

#### 5.11.5 页面

见 4.3「血缘追溯」。布局：上方是溯源链（按分层从左到右排列的表卡片，每张卡片列出相关字段，选中的字段高亮，连线表示字段上下游）；下方左侧是选中字段的详情（加工口径、上游、下游）；右侧是所在表的键与可关联表。顶部可切换「上游 / 下游 / 影响分析」和层数。

### 5.12 接口

| 方法 | 路径 | 说明 | 调用方 |
|---|---|---|---|
| GET | `/pdt/v1/metrics` | 目录：`keyword`（含同义词）、`domain`、`status`、分页 | PDQ、BI、智能体平台 |
| GET | `/pdt/v1/metrics/{code}` | 定义（5.4 结构），可带 `version` | PDD、PDQ |
| GET | `/pdt/v1/metrics/{code}/lineage` | 指标溯源：指标 → ADS 字段 → … → 源库字段，每跳带加工口径 | 管理端、PDQ、BI |
| GET | `/pdt/v1/lineage/columns/{table}.{column}?direction=UP\|DOWN&depth=` | 字段上下游 | 管理端、PDQ |
| GET | `/pdt/v1/tables/{table}/keys` | 表的主键、业务主键、外键、粒度键 | 管理端、PDQ |
| GET | `/pdt/v1/tables/{table}/relations` | 可关联表、关联条件、基数、拉链条件、命中率 | 管理端、PDQ |
| GET | `/pdt/v1/join-path?from=&to=` | 两表最短关联路径与 JOIN 片段 | PDQ |
| GET | `/pdt/v1/impact?table=&column=` | 影响分析：下游表、指标、API、报表及负责人 | 管理端 |
| POST | `/pdt/v1/metrics` | 新建草稿 | 管理端 |
| PUT | `/pdt/v1/metrics/{code}` | 编辑（已认证则生成新版本草稿） | 管理端 |
| POST | `/pdt/v1/metrics/{code}/submit` · `/approve` · `/reject` · `/offline` | 生命周期 | 管理端 |
| GET | `/pdt/v1/elements/{dims\|modifiers\|periods\|derives}` | 元素列表 | PDD、PDQ |
| GET | `/pdt/v1/synonyms?word=` | 同义词解析，返回候选对象及权重 | PDQ |
| POST | `/pdt/v1/import/dictionary` | 字典导入（JSON） | builder |
| GET | `/pdt/v1/tags` · `/pdt/v1/tags/{code}` | 标签目录与定义 | PDD、PDQ |
| POST | `/pdt/v1/tags` 及生命周期接口 | 标签管理 | 管理端 |
| POST | `/pdt/v1/crowds/estimate` | 圈选预估（转 PDD 执行） | 管理端、PDQ |
| POST | `/pdt/v1/crowds` | 保存人群包 | 管理端 |
| GET | `/pdt/v1/crowds/{code}/snapshots` | 人群包版本 | 管理端、营销 |
| POST | `/pdt/v1/feedback` | 回流：问答评价、纠错 | PDQ、BI |
| GET | `/pdt/v1/macros` | 口径宏定义与展开规则（按指标 × 逻辑表） | PDD |
| GET | `/pdt/v1/sql-context` | AI 写 SQL 的上下文（5.10.2） | PDQ |
| POST | `/pdt/v1/metrics/from-sql` | 自定义 SQL 提交口径升级（5.10.3） | PDQ |

统一返回：`{"code": 0, "message": "ok", "data": {...}, "traceId": "..."}`；错误码见 5.13。

### 5.13 错误码（建议）

| 码 | 含义 |
|---|---|
| 0 | 成功 |
| 40001 | 参数不合法 |
| 40401 | 指标 / 标签不存在 |
| 40901 | 编码重复 |
| 40902 | 状态不允许该操作（如编辑评审中的指标） |
| 42201 | 维度 / 周期 / 派生方式不在可用范围 |
| 42202 | 复合指标引用了未认证指标 |
| 42203 | SQL 指标引用了未登记的逻辑表或非口径宏的未认证指标 |
| 50001 | 内部错误 |

---

## 6 权限与安全

- 管理端走 3.0 登录与 RBAC：角色 数仓工程师、指标负责人、业务分析、营销、只读；
- 指标、标签按业务域授权编辑与评审；评审人不能评审自己提交的版本；
- 标签值与人群包只经 PDD 访问，受 PDS 数据范围控制；人群包导出需审批并审计；
- 身份归并全程只用哈希，不落明文。

## 7 非功能

| 项 | 目标（建议） |
|---|---|
| 目录、定义接口 | P95 ≤ 100 ms（Redis 缓存） |
| 圈选预估 | P95 ≤ 3 s（单日位图，≤ 10 个条件） |
| 标签日更 | 日调度完成后 1 小时内登记 READY |
| 可用性 | 读接口 99.9%；管理端 99.5% |
| 容量 | 指标 ≥ 3 万（含 2.6 万 周期组合）、标签 ≥ 500、人群包 ≥ 1,000 |

## 8 监控与运维

接口错误率与耗时；标签任务失败、覆盖率突降（> 20%）、更新延迟；同义词冲突数；回流待办积压。告警接入 14 运维监控。

## 9 测试与验收

| 类别 | 内容 |
|---|---|
| 导入正确性 | 原子指标数、周期组合数与字典一致；抽样定义逐字段核对 |
| 口径一致性 | 同一指标在 PDQ、PDD 接口、BI 结果一致；同一指标用口径宏写的 SQL 与指标查询结果一致 |
| SQL 上下文 | AI 写 SQL 评测集中，上下文召回覆盖期望用到的表与指标 |
| 口径升级 | 三种分流（转自定义指标 / SQL 指标 / 数据集）各有用例 |
| 自定义指标 | 与手写 SQL 结果一致 |
| 生命周期 | 草稿 / 评审 / 认证 / 下线、新版本替换、依赖方提示 |
| 标签 | 覆盖率、规则 SQL 抽样核对；圈选人数与明细 SQL 计数一致 |
| 身份归并 | 构造样例验证合并与 ID 稳定 |
| 权限 | 越权编辑、越权导出被拒 |

## 10 上线计划

一期（2 – 3 月）不单独上线：PDD / PDQ 使用字典导出的指标元数据，格式与 5.4 一致。PDD 读指标定义的接口抽象为「元数据源」，一期读字典导出 JSON，5 月换成读 PDT，接口不变。

| 任务 | 时间 | 人周 | 内容 | 里程碑 |
|---|---|---|---|---|
| C8 | 4 月 | 2.0 | 元数据模型；双版本字典导入（口径、修饰词、周期、ADS 组合、字段血缘、键、总线矩阵），按发布号与定义指纹幂等 | M6 |
| C9 | 4 月 | 2.0 | 指标目录与详情、指标溯源、字段溯源、表关联、元素管理、同义词 | M6 |
| C10 | 5 月 | 2.0 | 评审认证、版本、自定义指标、变更通知；关联路径、影响分析、PDQ SQL 页 JOIN 补全 | M6 |
| C11 | 5 月 | 1.5 | 口径宏与 `/sql-context`、口径升级；PDD / PDQ 元数据源切到 PDT；从指标生成 PDD API 草稿 | M6 |
| C13 | 6 月 | 2.0 | 身份归并、统一游客 ID | M8 |
| C14 | 6 – 7 月 | 3.0 | 标签定义、规则编译、DataWorks 任务生成 | M8 |
| B16 | 7 月 | 1.0 | 标签位图同步到 StarRocks（B 支援） | M8 |
| C15 | 7 月 | 2.5 | 圈选预估、人群包 | M8 |
| C16 | 8 月 | 2.5 | 画像、回流处理；首批标签（≤ 10 个）上线 | M8 |

## 11 风险与待定

| 项 | 说明 |
|---|---|
| 首批标签清单 | 需业务给场景；建议从营销短信人群（2.0 已有 `ads_mkt_sms_audience_di`）、年卡、复购入手 |
| 身份归并规则 | 需与 3.0 身份域对齐，尤其跨租户场景 |
| 位图同步 | Hive UDF 位图到 StarRocks BITMAP 的转换方式需验证 |
| 来源表映射 | 原子指标 → ADS 表 / 列的映射以字典和 `ads_model.py` 为准，导入后抽查 |
| 人员 | C 一人承担 PDT 全部，6 – 8 月同时有标签与圈选，需要时 B 支援位图同步 |
