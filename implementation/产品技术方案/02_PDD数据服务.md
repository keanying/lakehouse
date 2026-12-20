# PDD 数据服务 · 产品技术方案

> 版本 v0.3 · 一期负责人 C（查询能力，2 – 3 月）· 二期负责人 B（开放与调用管理，7 – 8 月）
> 依据：`architecture/AI＋数据平台_总体架构图.html`、`3.0/builder/ads_model.py`、`3.0/sql/starrocks/`、`3.0/builder/templates/finsql.js`、`3.0/docs/source/pft-arch-03-application.md` §4.5.10；数据服务 API 参考 `keanying/dynamic-api-system`
> 标「建议」的是方案设计，标「待定」的需开工前确认。

---

## 1 概述

### 1.1 定位

PDD 在架构出口层，位于 PDS 权限关口之下，是**系统取数的统一接口**。PDQ、数易BI、智能体平台、3.0、景数通、数字大脑、合作方都通过 PDD 取数，所以下面这些事只在 PDD 做一次：

- 按 PDT 口径生成 SQL；对用户自写、AI 写的 SQL 做校验和权限改写；
- 今日读实时、往日读质检通过的离线数据；
- 按调用方的数据范围过滤；
- 限流、计量、审计。

### 1.2 目标

| 阶段 | 目标（架构三年规划） | 衡量 |
|---|---|---|
| 第一年 | 数据集统一；数据开放平台升级 | 一期：PDQ 全部经 PDD 取数；二期：首批对外 API 上线 |
| 第二年 | 对内对外统一出口，调用计量 | 下游不再直连 StarRocks / 业务库 |
| 第三年 | 合作方标准接入，按调用计费 | 计费上线 |

### 1.3 范围

| 做 | 不做 |
|---|---|
| 数据集登记与字段语义 | 指标、标签定义（PDT） |
| 查询引擎：指标查询、数据集查询、SQL 查询、圈选计数 | 页面、问数与 AI 写 SQL（PDQ） |
| 数据 API：发布、版本、下线 | 看板（数易BI） |
| 调用管理：应用、鉴权、限流、计量、审计 | 数据加工（PDG / PDE） |
| 大结果异步导出 | 权限规则维护（PDS，PDD 调用它） |

---

## 2 调用方与场景

| 调用方 | 方式 | 典型场景 |
|---|---|---|
| PDQ | 内部接口 + 用户令牌 | 业务人员自助查询、智能问数、自写 / AI 写 SQL |
| 数易BI | 数据集 / 指标接口，服务账号 | 看板、大屏 |
| 智能体平台 | 指标接口，服务账号 | 智能体取数 |
| 3.0 data-pipeline | 数据集 / 数据服务 API，服务账号 | 3.0 产品内报表（分工待定） |
| 景数通、数字大脑 | 数据服务 API，AppKey | 景区经营数据 |
| 合作方 | 数据服务 API，AppKey + 签名 | 标准数据接口（二期起） |
| PDT | 内部接口 | 自定义指标试算、圈选预估 |

---

## 3 功能清单

| 模块 | 功能 | 优先级 | 期次 |
|---|---|---|---|
| 数据集 | 登记 StarRocks 对象、字段语义、权限字段映射、实时对象映射 | P0 | 一期 |
| 指标查询 | 指标 × 周期 × 维度 × 筛选 × 派生；多指标合并 | P0 | 一期 |
| 数据集查询 | 选字段、筛选、排序、分页 | P0 | 一期 |
| SQL 查询 | 逻辑表、PDT 口径宏展开、只读校验、权限改写、成本检查、执行、口径标识 | P0 | 一期（3 月） |
| 路由 | 今日实时 + 往日 READY；数据截至提示 | P0 | 一期 |
| 权限注入 | 调 PDS 取数据范围，注入过滤；隐藏敏感列 | P0 | 一期（最小）/ 二期（完整） |
| 缓存与保护 | 结果缓存、超时、行数上限、并发上限 | P0 | 一期 |
| 审计 | 每次查询留痕 | P0 | 一期 |
| 异步导出 | 大结果导出为文件 | P1 | 一期 |
| 数据服务 API | 指标 API（从 PDT 指标生成或在 PDD 搜指标）、数据集 API、SQL API；项目分组、参数、缓存、限流；草稿 → 审批 → 上线；预发 → 生产 | P0 | 二期 |
| 应用接入 | 应用注册、授权、AppKey + 签名 | P0 | 二期 |
| 限流计量 | 按应用 / 接口限流；调用量、行数、耗时统计 | P0 | 二期 |
| 圈选计数 | 标签位图运算 | P1 | 二期（随 PDT 标签） |
| 开放平台迁移 | 老接口映射、并行、切换、下线 | P1 | 二期 |
| 管理端 | 数据集、API、应用、调用统计页面 | P1 | 一期（数据集）/ 二期（其余） |
| 计费 | 按调用计费 | P2 | 第三年 |

---

## 4 产品设计（管理端）

| 页面 | 内容 |
|---|---|
| 数据集列表 | 编码、名称、主题、StarRocks 对象、是否有实时对象、负责人、状态 |
| 数据集详情 | 字段表（名称、类型、角色：维度 / 度量 / 时间 / 属性、权限字段、敏感级别）；样例数据；被哪些 API 与指标使用 |
| API 列表 / 详情 | 按项目分组；路径、来源（指标 / 数据集 / SQL）、版本、状态、调用方；参数与返回结构；在线调试（用当前登录人的数据范围） |
| API 编辑与发布 | 来源三选一：选指标（搜 PDT）/ 选数据集 / 写 SQL；自动生成参数；缓存、限流、行数上限；草稿 → 审核中 → 待上线 → 已上线；预发 → 生产差异对比；弃用设置下线日期，自动通知调用方 |
| 应用管理 | 应用信息、AppKey、密钥轮换、IP 白名单、授权的数据集 / API、限流与配额 |
| 调用统计 | 按应用 / 接口的调用量、错误率、P95 耗时、返回行数；Top 慢查询 |
| 审计查询 | 按人、应用、数据集、时间检索调用记录 |

---

## 5 技术方案

### 5.1 架构

```
 调用方 ──▶ 统一网关 ──▶ pdd-service
                          │
   ┌──────────────────────┼─────────────────────────────┐
   │ 接入层：用户令牌 / AppKey 签名校验 → 限流 → 计量     │
   │ 权限层：调 PDS 取数据范围（一期内置模块）            │
   │ 元数据层：数据集（本服务）· 指标（PDT / 一期读导出）  │
   │ 查询引擎：校验 → 选来源 → 定区间 → 路由 → 生成 SQL   │
   │          → 缓存 → 执行 → 派生 → 组装结果             │
   │ SQL 网关：解析 → 只读校验 → 宏展开 → 权限改写 → 成本  │
   │          检查 → 执行（独立资源组）                    │
   │ 审计层：查询日志（异步写）                           │
   └──────────┬───────────────┬───────────────┬──────────┘
          StarRocks         MySQL            Redis
   （ads / dim 服务副本、  （元数据、应用、   （缓存、限流、
     实时视图、位图）        日志）           签名防重放）
```

- 服务形态（建议）：与 3.0 微服务技术栈一致，Nacos 注册与配置、统一网关；无状态，至少 2 副本；
- StarRocks：JDBC（MySQL 协议）连接池，服务只读账号；单独资源组 `pdd`（指标与数据集查询）、`pdd_adhoc`（SQL 查询），与报表服务、ETL 隔离；
- 部署：可与 PDQ 同一工程（模块分开、接口分开），也可独立部署。

### 5.2 依赖的数据（一期前置条件）

| 数据 | 现状 | 一期要做 |
|---|---|---|
| ADS 日粒度表的 StarRocks 服务副本 | `3.0/sql/starrocks/` 目前只有财务服务副本 | 为 PDQ 首批开放的 ADS 表补服务副本：建表、T+1 同步、就绪登记（B 负责，见技术方案 05） |
| `dim_opr_period_f`、`dim_opr_date_f` 服务副本 | Hive 有 | 同步到 StarRocks（不分区，整表替换） |
| 实时视图 | 已有 15 个 `ads_view_*` | 与离线表字段对齐的才开启今日路由 |
| 就绪登记 `dim_opr_data_ready_f` | 已有 | 首批 ADS 副本接入登记 |

### 5.3 元数据

**数据集**：一个数据集对应一个 StarRocks 离线对象，可选一个实时对象。

```json
{
  "code": "ads_ord_tenant_trade_overview",
  "name": "商户经营概览",
  "theme": "交易",
  "offlineObject": "ads.ads_ord_tenant_trade_overview_di",
  "realtimeObject": "ads.ads_view_ord_tenant_trade_overview_r_di",
  "readyTable": "ads.ads_ord_tenant_trade_overview_di",
  "timeField": "travel_date",
  "grainDims": ["seller_tenant_id"],
  "fields": [
    {"name": "seller_tenant_id", "role": "DIM", "type": "BIGINT", "permission": "TENANT"},
    {"name": "seller_tenant_name", "role": "ATTR", "type": "VARCHAR", "labelOf": "seller_tenant_id"},
    {"name": "pay_amt", "role": "MEASURE", "type": "DECIMAL(18,2)"},
    {"name": "pay_buyer_bitmap", "role": "MEASURE", "type": "BITMAP"},
    {"name": "travel_date", "role": "TIME", "type": "VARCHAR"}
  ]
}
```

数据集由 builder 从字典导出初稿，管理端补权限字段与实时映射后发布。

**指标**：一期从 builder 导出的 JSON 读取（格式同 PDT 方案 5.4），5 月起改读 PDT 接口；引擎通过「元数据源」接口取定义，切换不改引擎。

### 5.4 查询引擎

#### 5.4.1 指标查询的处理步骤

```
请求 → ① 校验 → ② 取数据范围 → ③ 选来源表 → ④ 定截止日与区间
     → ⑤ 路由（离线 / 实时）→ ⑥ 生成 SQL → ⑦ 查缓存 → ⑧ 执行
     → ⑨ 派生计算与格式化 → ⑩ 写审计 → 返回
```

| 步骤 | 规则 |
|---|---|
| ① 校验 | 指标已认证；维度、周期、派生方式在指标的可用范围内；筛选字段是数据集字段；单次 ≤ 20 个指标、≤ 5 个维度 |
| ② 数据范围 | 调 PDS，得到 `{filters: {TENANT: [...], DISTRIBUTOR: [...]}, hiddenFields: [...], allRows}`；`allRows=false` 且范围为空时直接返回空结果 |
| ③ 选来源 | 对每个指标，在其 sources 中选「粒度维度 ⊇ 请求维度 ∪ 筛选维度」的来源，取粒度维度最少的（表最小），同等时按 priority；多个指标能落在同一张表的合并为一次查询 |
| ④ 截止日与区间 | 截止日 T：`asOf = TODAY`（默认）时取今天；若某来源无实时对象，或其离线定版日 < 今天 − 1，则 T 退到该来源的离线定版日，并在结果里返回 `dataAsOf` 与 `delayed=true`。区间从 `dim_opr_period_f` 按 (T, 周期) 取本期 / 上期 / 去年同期 / 周同比日；自定义周期由请求传起止日，上期、去年同期按等长规则计算 |
| ⑤ 路由 | 离线定版日 F = `dim_opr_data_ready_f` 中该表最大 READY 日期（前置查询，主键点查）。日期 ≤ F 读离线服务副本；日期 = 今天且有实时对象读实时视图；两段 UNION ALL |
| ⑥ 生成 SQL | 见 5.4.2 |
| ⑦ 缓存 | 见 5.4.6 |
| ⑧ 执行 | 设置 `query_timeout`（PDQ 30 s、API 10 s）；结果行数 > 上限则截断并返回 `truncated=true` |
| ⑨ 派生 | VAL / PREV / LYV 在 SQL 中汇总；MOM / YOY / AVG / SHR / WOW 在外层 SQL 计算（与 `ads_model.query_sql` 一致）；按指标精度格式化 |
| ⑩ 审计 | 异步写查询日志（5.6） |

#### 5.4.2 SQL 生成规则

列表达式：指标来源的 `valueExpr` 中 `{C}col` 按聚合类型和区间展开：

| 聚合类型 | 本期值表达式（区间 [s, e]） |
|---|---|
| additive / once | `SUM(CASE WHEN a.travel_date BETWEEN s AND e THEN a.col END)` |
| distinct | `BITMAP_UNION_COUNT(CASE WHEN a.travel_date BETWEEN s AND e THEN a.col_bitmap END)` |
| pct / avg | `SUM(CASE … a.num END) / NULLIF(SUM(CASE … a.den END), 0)`（分母为位图时用 BITMAP_UNION_COUNT） |
| snapshot | `SUM(CASE WHEN a.travel_date = e THEN a.col END)` |

上期、去年同期把 [s, e] 换成 [prev_start, prev_end]、[ly_start, ly_end]；扫描范围用 `scan_start_date_no` 到 e，只扫需要的分区。

**示例**：本月（MTD）各商户支付金额、环比、同比和支付买家数，今天 2027-03-15，离线定版至 03-14，调用方只能看租户 1001、1002。

```sql
WITH p AS (                                   -- ④ 时间表：截止日 T、周期 MTD
  SELECT start_date_no, end_date_no, period_day_qty,
         prev_start_date_no, prev_end_date_no, ly_start_date_no, ly_end_date_no, scan_start_date_no
  FROM dim.dim_opr_period_f
  WHERE anchor_date_no = '20270315' AND period_type_code = 'MTD'
),
a AS (                                        -- ⑤ 路由：往日离线 + 今日实时
  SELECT travel_date, seller_tenant_id, seller_tenant_name, pay_amt, pay_buyer_bitmap
  FROM ads.ads_ord_tenant_trade_overview_di
  WHERE travel_date BETWEEN (SELECT scan_start_date_no FROM p) AND '20270314'
    AND seller_tenant_id IN (1001, 1002)      -- ② PDS 注入
  UNION ALL
  SELECT travel_date, seller_tenant_id, seller_tenant_name, pay_amt, pay_buyer_bitmap
  FROM ads.ads_view_ord_tenant_trade_overview_r_di
  WHERE travel_date = '20270315'
    AND seller_tenant_id IN (1001, 1002)
),
x AS (                                        -- ⑥ 一次扫描算本期 / 上期 / 去年同期
  SELECT a.seller_tenant_id,
         MAX(a.seller_tenant_name) AS seller_tenant_name,
         SUM(CASE WHEN a.travel_date BETWEEN p.start_date_no AND p.end_date_no THEN a.pay_amt END)            AS pay_amt,
         SUM(CASE WHEN a.travel_date BETWEEN p.prev_start_date_no AND p.prev_end_date_no THEN a.pay_amt END)  AS pay_prev_amt,
         SUM(CASE WHEN a.travel_date BETWEEN p.ly_start_date_no AND p.ly_end_date_no THEN a.pay_amt END)      AS pay_ly_amt,
         BITMAP_UNION_COUNT(CASE WHEN a.travel_date BETWEEN p.start_date_no AND p.end_date_no THEN a.pay_buyer_bitmap END) AS pay_buyer_qty
  FROM a CROSS JOIN p
  GROUP BY a.seller_tenant_id
)
SELECT seller_tenant_id, seller_tenant_name,
       pay_amt,
       (pay_amt - pay_prev_amt) * 100 / NULLIF(pay_prev_amt, 0) AS pay_mom_rate,   -- ⑨ 派生
       (pay_amt - pay_ly_amt)   * 100 / NULLIF(pay_ly_amt, 0)   AS pay_yoy_rate,
       pay_buyer_qty
FROM x
ORDER BY pay_amt DESC
LIMIT 1000;
```

- 去年同期所在分区早于 `scan_start_date_no` 时自动扩大扫描范围（时间表已按 min(本期, 上期, 去年同期) 计算）；
- 维度名称取数据集中 `labelOf` 指向的列；没有名称列的维度关联维表服务副本（当前版本，就绪分区）；
- 筛选条件全部参数化（预编译占位），字段名只来自元数据白名单，不拼接用户输入。

#### 5.4.3 数据集查询

```sql
SELECT <字段白名单>
FROM <离线对象>（必要时 UNION ALL 今日实时对象）
WHERE <时间范围> AND <PDS 注入> AND <筛选（参数化）>
ORDER BY <字段> LIMIT <≤ 1000> OFFSET <n>
```

- 单页 ≤ 1,000 行；深分页（> 10,000）改用「排序键 + 上一页末值」游标；
- 必须带时间范围，跨度上限 366 天（可按数据集配置）；
- 隐藏字段（PDS `hiddenFields`）不出现在 SELECT。

#### 5.4.4 数据服务 API（二期，参考 dynamic-api-system）

把指标、数据集或 SQL 配置成 REST 接口，发布后给各业务调用，不写后端代码。配置方式参考 `keanying/dynamic-api-system`（OneData Portal）：项目分组、可视化配置、SQL 动态模板、参数定义、缓存与限流、草稿 → 审批 → 上线的生命周期、预发 → 生产发布、统一网关。PDD 在它的基础上做三处不同：**API 可以直接从 PDT 指标生成**、**数据权限由 PDS 注入**、**只做只读查询**。

**1）三种 API 来源**

| 来源 | 怎么配 | 运行时 |
|---|---|---|
| 指标 API | 选 PDT 指标（可多选）→ 选可用维度、周期、派生方式 → 自动生成参数与返回结构；不写 SQL | 每次调用按参数组装指标查询请求，走 5.4.1 引擎；口径跟随 PDT |
| 数据集 API | 选数据集 → 选字段、筛选、排序（同 OneData「选表生成 SQL」）→ 生成 SQL 模板 | 按模板渲染，走数据集查询 |
| SQL API | 手写 SQL 模板：只能读逻辑表 `ds.*`，可用 PDT 口径宏 `{{metric:…}}` 与动态模板语法 | 宏展开 + 模板渲染，走 5.4.9 的校验与权限改写 |

不采用 OneData 的 HTML、插件、写入（更新 / 删除 / 同步）类型：数据服务只读，写数据不经 PDD。

**2）从 PDT 生成，或在 PDD 里选指标**

- PDT 指标目录多选指标，或新建自定义指标并认证后，点「生成数据服务 API」，跳到 PDD API 编辑器，已带好指标、共同可用的维度和周期；
- 在 PDD 新建指标 API 时，「选指标」直接搜 PDT 指标目录（名称、编码、同义词），只列已认证、本人有权限的指标；
- API 与指标的关系存 `pdd_api_metric`（API、指标编码、绑定版本）。PDT 口径变更时（5.9 变更通知）：
  - 绑定「跟随最新」的 API 自动用新口径，清缓存，通知调用方；
  - 绑定「固定版本」的 API 标「口径有新版本」，由负责人确认后升级；
  - 指标下线前，PDT 影响分析列出受影响的 API，必须先处理。

**3）参数**

指标 API 的参数自动生成，可删减、改名、设默认值：

| 参数 | 来源 | 说明 |
|---|---|---|
| `period` | 指标共同可用的周期 | 枚举，如 `D1 / MTD / N30 / HOL / CUS`；可固定 |
| `start` / `end` | `period = CUS` 时 | 日期 |
| `asOf` | — | `TODAY`（含今日实时）/ `LATEST_READY` / 日期 |
| 维度筛选 | 选中的维度 | 如 `scenicId`（数组，自动 IN 展开） |
| `derives` | 派生方式 | 可固定为只返回本期值 + 同比 |

数据集 / SQL API 的参数沿用 OneData 规则：`:name` 参数化绑定、`$if(!empty(x))$ … $endif$` 可选条件、`:name|like` 模糊匹配；不开放 `#{}` 文本插值（只允许从字段白名单里选排序字段）。保存时自动补齐 SQL 里用到但未定义的参数。

**4）配置项**（沿用 OneData，按 PDD 调整）

| 项 | 说明 |
|---|---|
| 项目 | 按业务方分组，如 `fin`（财务）、`merchant`（商户后台）、`mp`（小程序）、`trf`（分销）；项目编码进入调用路径 |
| 路径与方法 | 网关地址 `/pdd/v1/data/{项目编码}/{路径}`，同项目下路径 + 方法唯一 |
| 缓存 | TTL、TTL 抖动；指标 API 默认按 5.4.6 规则（离线 24 h、含实时 60 s）；可开预热 |
| 限流、超时、行数上限 | 每个 API 单独设，默认 50 QPS、10 s、1,000 行 |
| 返回结构 | 列名默认用指标英文名，可改别名；带 `meta`（数据截至、口径版本、单位） |
| 责任人 | 默认创建人；上线、下线、删除需责任人或管理员 |

**5）生命周期与发布**（沿用 OneData）

草稿 → 审核中 → 待上线 → 已上线 → 已下线；只有已上线可被调用；已上线只读，改动需下线或出新版本。预发验证通过后提交「发布到生产」，审批时看生产当前与本次的逐项差异；生产上线后锁定。弃用设置下线日期，提前 30 天通知调用方。

**6）调用与权限**

- 调用方是 5.5 的「应用」：内部用 3.0 JWT，外部用 AppKey + HMAC；应用要先被授权到项目或单个 API；
- 每次调用 PDD 按应用绑定的主体（商户、分销商）调 PDS 取数据范围，注入行级过滤；API 配置者无法绕开（与 OneData 只靠项目 Key 不同）；
- 调用记录写 `pdd_query_log`，进入调用统计与审计。

**7）复用与不复用**

可直接复用 OneData 的：SQL 动态模板引擎（`sql_template.py`）、参数定义与校验、缓存与预热、调用日志与监控页、生命周期与审批、预发 → 生产发布与差异对比。需要新做的：指标 API（对接 PDT 与 5.4.1 引擎）、PDS 注入、逻辑表与口径宏、应用签名鉴权。技术栈是否沿用 OneData（Python + FastAPI）与 3.0 技术栈一并确认（待定）。

#### 5.4.5 圈选计数（二期）

接收 PDT 展开的位图表达式（标签 = 值的且 / 或 / 非），生成 `BITMAP_AND / BITMAP_OR / BITMAP_ANDNOT` + `BITMAP_COUNT`，读 `ads_cus_tag_bitmap_df` 最新 READY 日期。人群包取 ID 分页（`BITMAP_TO_ARRAY` + 分页）需单独授权并审计。

#### 5.4.6 缓存

- 键：`sha256(规范化 SQL + 数据范围)`；
- 版本：所涉离线表的 READY 日期向量；查询前先取版本（与 ⑤ 的前置查询同一次），版本变了自然不命中；
- 过期：只含离线数据 24 h；含今日实时数据 60 s；
- 口径变更事件（PDT）到来时按指标清除；
- 存 Redis，单条结果 > 2 MB 不缓存。

#### 5.4.7 保护

| 项 | 值（建议，可按应用配置） |
|---|---|
| 查询超时 | PDQ 30 s；API 10 s |
| 返回行数 | 同步 ≤ 10,000；更多走异步导出（≤ 100 万行） |
| 并发 | 每应用 ≤ 20；全局按 StarRocks 资源组容量 |
| 熔断 | 同一 SQL 指纹 1 分钟内超时 ≥ 3 次，暂停 5 分钟并告警 |
| 扫描量 | EXPLAIN 预估扫描分区数超阈值拒绝，提示缩小区间 |

#### 5.4.8 异步导出

请求 → 建导出任务 → 后台分批执行（每批 5 万行）→ 写 CSV 到对象存储 → 生成有效期 24 h 的下载链接 → 通知调用方。导出同样受 PDS 范围与审计约束；对象存储选型随环境确定（待定）。

#### 5.4.9 SQL 查询（PDQ 自写 / AI 写）

**逻辑表**：每个已发布数据集对外暴露一个逻辑表 `ds.<数据集编码>`，用户 SQL 只能引用逻辑表，不能直接写 StarRocks 物理表。

**处理步骤**

| 步骤 | 规则 |
|---|---|
| ① 解析 | 用支持 StarRocks 方言的 SQL 解析器（建议 Apache Calcite 或 JSqlParser，开工时选定）解析为语法树；解析失败返回错误位置 |
| ② 只读校验 | 只允许单条 SELECT（可含 WITH）；禁止 DDL / DML、`SET`、多语句、`INTO OUTFILE`、外部表函数（如 `FILES()`）、系统库（`information_schema` 等）、会话变量与提示（hint） |
| ③ 表与字段权限 | 表引用必须都是逻辑表，且调用方有数据集权限；字段必须是可见字段（PDS `hiddenFields` 不可用）；`SELECT *` 展开为可见字段列表 |
| ④ 宏展开 | `{{metric:CODE}}`：按 PDT 定义与该逻辑表的来源映射，展开为聚合表达式（可加 `SUM(col)`；去重 `BITMAP_UNION_COUNT(col_bitmap)`；比率 `SUM(num) / NULLIF(SUM(den), 0)`；快照取区间末日）；该表不是此指标来源时报错。`{{period:CODE}}`：按 `dim_opr_period_f` 展开为 `travel_date BETWEEN 起 AND 止`；`{{period:CUS:2027-03-01:2027-03-10}}` 为自定义区间 |
| ⑤ 权限改写 | 每个逻辑表引用替换为一个子查询：离线对象（日期 ≤ 离线定版日）UNION ALL 实时对象（今日，若有），并加上 PDS 行过滤（如 `seller_tenant_id IN (…)`）；改写在语法树上完成，用户的子查询、关联、UNION 都无法绕过 |
| ⑥ 限制 | 最外层强制 `LIMIT`（默认 10,000）；必须有时间条件（作用在逻辑表的时间字段上），否则拒绝 |
| ⑦ 成本检查 | 对改写后的 SQL 执行 EXPLAIN，预估扫描分区数、行数超阈值拒绝，提示缩小区间 |
| ⑧ 执行 | 资源组 `pdd_adhoc`，`query_timeout` 60 s；每用户并发 ≤ 3 |
| ⑨ 口径标识 | 度量全部来自口径宏、只做维度分组与修饰词筛选 → `CERTIFIED`；否则 `CUSTOM`，并返回用到的口径列表 |
| ⑩ 审计 | 原始 SQL、改写后 SQL、来源（MANUAL / AI）、口径标识全部入查询日志 |

**改写示例**

用户 SQL：

```sql
SELECT seller_tenant_id, {{metric:A007}} AS pay_amt
FROM ds.ads_ord_tenant_trade_overview
WHERE {{period:MTD}}
GROUP BY seller_tenant_id
```

PDD 实际执行（今天 2027-03-15，离线定版至 03-14，调用方只能看租户 1001、1002）：

```sql
SELECT seller_tenant_id, SUM(pay_amt) AS pay_amt
FROM (
  SELECT * FROM ads.ads_ord_tenant_trade_overview_di
  WHERE travel_date <= '20270314' AND seller_tenant_id IN (1001, 1002)
  UNION ALL
  SELECT * FROM ads.ads_view_ord_tenant_trade_overview_r_di
  WHERE travel_date = '20270315' AND seller_tenant_id IN (1001, 1002)
) AS ads_ord_tenant_trade_overview
WHERE travel_date BETWEEN '20270301' AND '20270315'
GROUP BY seller_tenant_id
LIMIT 10000
```

（实际改写时 `SELECT *` 展开为可见字段列表，离线与实时对象字段按数据集映射对齐。）

**提供给 AI 写 SQL 的上下文**：`GET /pdd/v1/sql/schema` 返回调用方可见的逻辑表、字段语义与说明；PDT 提供口径宏与示例（见 PDT 方案 5.10）。

### 5.5 接入、鉴权与限流

| 调用方类型 | 认证 | 数据范围 |
|---|---|---|
| 业务人员（经 PDQ） | 3.0 登录令牌（JWT），网关校验 | PDS 按用户的 ABAC 规则 |
| 内部系统 | 服务账号 AppKey + 签名 | 应用授权时配置 |
| 外部合作方 | AppKey + HMAC 签名（复用 3.0 开放平台方案） | 应用授权时配置，按渠道 / 租户绑定 |

**签名**（与 3.0 开放平台一致，`pft-arch-03-application.md` §4.5.10）：

```
请求头：X-PFT-AppKey、X-PFT-Timestamp（毫秒）、X-PFT-Signature
签名：HMAC-SHA256(AppKey + Timestamp + Body, AppSecret)
校验：AppKey → 应用 → IP 白名单 → 时间窗 → 签名
```

3.0 设计中时间窗与防重放留待详细设计；PDD 建议：时间窗 ±5 分钟；增加 `X-PFT-Nonce`，Redis 记录 10 分钟防重放。

**限流**：Redis 令牌桶，键 = 应用 + 接口；超限返回 429 与 `Retry-After`；每日配额超出返回 429 并告警负责人。

**PDS 接口约定**（PDD 调用；一期由 PDD 内置模块实现，读 3.0 身份服务的数据权限规则；二期改调独立 PDS）：

```json
POST /pds/v1/scope/resolve
{"subjectType": "USER", "subjectId": "staff_123", "resource": {"type": "DATASET", "code": "ads_ord_tenant_trade_overview"}}

→ {"allRows": false,
   "filters": {"TENANT": [1001, 1002]},
   "hiddenFields": ["buyer_phone_hash"],
   "expireAt": "2027-03-15T10:05:00"}
```

数据范围在 PDD 内缓存 5 分钟。

### 5.6 数据模型（MySQL，建议）

**pdd_dataset**：dataset_code（PK）、dataset_name、theme、offline_object、realtime_object、ready_table、time_field、grain_dims（JSON）、max_range_days、owner_id、status（DRAFT / PUBLISHED / OFFLINE）、version、created_at、updated_at。

**pdd_dataset_field**：dataset_code、field_name、field_label、data_type、role（DIM / MEASURE / TIME / ATTR）、label_of、permission_type（TENANT / DISTRIBUTOR / ORG / 空）、sensitive_level（0 – 3）、sort_no。

**pdd_api_project**：project_code（PK，进入调用路径）、project_name、owner_id、description。

**pdd_api**：api_code（PK）、project_code、api_name、url_path、method、api_type（METRIC / DATASET / SQL）、dataset_code、metric_request（JSON，指标 API 的固定部分：指标、派生、可选维度）、sql_template、params_schema（JSON）、result_schema（JSON）、cache_ttl、cache_prewarm、rate_limit_qps、timeout_s、max_rows、version、status（DRAFT / PENDING / APPROVED / ONLINE / OFFLINE）、is_locked、deprecate_at、owner_id、approved_by、origin（PDD / PDT）。

**pdd_api_metric**：api_code、metric_code、bind_mode（LATEST / PINNED）、metric_version、alias。

**pdd_api_release**：release_id、api_code、snapshot（JSON）、env（PRE / PROD）、diff（JSON）、status、approved_by、created_at。

**pdd_app**：app_key（PK）、app_name、app_type（INTERNAL / EXTERNAL）、owner_id、channel_id（外部合作方，对应 3.0 `t_channel`）、secret_cipher（加密存储）、ip_whitelist、rate_limit_qps、daily_quota、status。

**pdd_app_grant**：app_key、object_type（DATASET / API / METRIC）、object_code、data_scope（JSON，范围不超过应用所属主体）、granted_by、expire_at。

**pdd_query_log**（按天分区，保留 180 天，并同步进数仓）：query_id、caller_type（USER / APP）、caller_id、app_key、entry（PDQ / API / BI / AGENT）、request_type（METRIC / DATASET / SQL / TEMPLATE / CROWD）、sql_source（MANUAL / AI，SQL 查询时）、raw_sql（SQL 查询的原始 SQL）、caliber（CERTIFIED / CUSTOM）、object_codes、params（JSON，敏感值掩码）、sql_fingerprint、sql_text（截断 4 KB）、scope（JSON）、data_as_of、cache_hit、row_count、duration_ms、status、error_code、created_at。

**pdd_usage_daily**：stat_date、app_key、api_code、call_qty、error_qty、row_qty、p95_ms。

**pdd_export_job**：job_id、query_id、caller_id、status（QUEUED / RUNNING / DONE / FAILED）、row_count、file_url、expire_at。

### 5.7 接口

统一返回：

```json
{"code": 0, "message": "ok", "data": {...}, "meta": {"queryId": "q_...", "dataAsOf": "2027-03-15", "delayed": false, "cacheHit": false, "truncated": false}, "traceId": "..."}
```

**指标查询** `POST /pdd/v1/metrics/query`

```json
{
  "metrics": [
    {"code": "A007", "derives": ["VAL", "MOM", "YOY"]},
    {"code": "A008", "derives": ["VAL"]}
  ],
  "period": {"code": "MTD"},
  "asOf": "TODAY",
  "dimensions": ["seller_tenant_id"],
  "filters": [{"field": "channel_type", "op": "IN", "values": ["MP"]}],
  "orderBy": [{"field": "A007.VAL", "direction": "DESC"}],
  "limit": 100
}
```

- `period` 也可为 `{"code": "CUS", "start": "2027-03-01", "end": "2027-03-10"}` 或 `{"code": "HOL", "holidayPeriodCode": "2027_spring_festival"}`；
- `asOf`：`TODAY` / `LATEST_READY` / 具体日期。

返回：

```json
{
  "columns": [
    {"key": "seller_tenant_id", "label": "卖家租户ID", "type": "DIM"},
    {"key": "seller_tenant_name", "label": "卖家租户名称", "type": "ATTR"},
    {"key": "A007.VAL", "label": "支付金额（GMV）", "unit": "元"},
    {"key": "A007.MOM", "label": "支付金额环比", "unit": "%"},
    {"key": "A007.YOY", "label": "支付金额同比", "unit": "%"},
    {"key": "A008.VAL", "label": "支付买家数", "unit": "人"}
  ],
  "rows": [[1001, "某景区", 128350.00, 12.4, -3.1, 2140]],
  "period": {"code": "MTD", "start": "2027-03-01", "end": "2027-03-15", "prevStart": "2027-02-01", "prevEnd": "2027-02-15", "lyStart": "2026-03-01", "lyEnd": "2026-03-15"},
  "explain": {"metrics": [{"code": "A007", "version": 3, "source": "ads_ord_tenant_trade_overview"}]}
}
```

**数据集查询** `POST /pdd/v1/datasets/{code}/query`：fields、timeRange（start / end）、filters、orderBy、pageSize（≤ 1000）、cursor 或 pageNo。

**数据服务 API（网关）** `GET|POST /pdd/v1/data/{项目编码}/{路径}`：请求体或查询串为参数对象；`X-PDD-Api-Version` 指定版本，缺省用最新上线版。

**API 管理**：`GET/POST /pdd/v1/apis`、`PUT /pdd/v1/apis/{code}`、`POST /pdd/v1/apis/{code}/submit|approve|reject|publish|offline`、`POST /pdd/v1/apis/{code}/release`（发布到生产）、`POST /pdd/v1/apis/{code}/test`（在线测试）、`POST /pdd/v1/apis/from-metrics`（由 PDT 指标生成草稿，入参：指标编码列表、来源 PDT 页面）。

**圈选计数** `POST /pdd/v1/crowds/count`：PDT 展开后的位图表达式。

**异步导出** `POST /pdd/v1/exports` → `jobId`；`GET /pdd/v1/exports/{jobId}`。

**元数据** `GET /pdd/v1/datasets`、`GET /pdd/v1/datasets/{code}`（按调用方权限过滤字段）。

**SQL 查询**

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/pdd/v1/sql/schema` | 调用方可见的逻辑表与字段（名称、类型、语义、说明） |
| POST | `/pdd/v1/sql/validate` | 只校验不执行：返回错误（含位置）、展开后的 SQL、预估扫描量、口径标识 |
| POST | `/pdd/v1/sql/query` | 校验后执行：`{"sql": "...", "source": "MANUAL"}`，返回结果、`meta.caliber`（CERTIFIED / CUSTOM）与 `meta.usedMetrics` |

`/sql/query` 只接受用户令牌（经 PDQ）；外部应用不开放 SQL 查询，只用已上线的数据服务 API。

**管理端**：数据集、API、应用、授权、统计、审计的增删改查（略，按 4 节页面实现）。

### 5.8 错误码（建议）

| 码 | HTTP | 含义 |
|---|---|---|
| 0 | 200 | 成功 |
| 40001 | 400 | 参数不合法 |
| 40101 | 401 | 未认证 / 令牌失效 |
| 40102 | 401 | 签名错误或时间窗外 |
| 40301 | 403 | 无该数据集 / API / 指标权限 |
| 40401 | 404 | 对象不存在或未发布 |
| 42201 | 422 | 维度 / 周期 / 派生方式不在指标可用范围 |
| 42202 | 422 | 没有能覆盖所请求维度的来源表 |
| 42203 | 422 | 时间跨度或预估扫描量超限 |
| 42204 | 422 | SQL 不合法或包含不支持的语句 / 函数 |
| 42205 | 422 | SQL 缺少时间条件 |
| 40302 | 403 | SQL 引用了无权限或未登记的表 / 字段 |
| 42901 | 429 | 限流 |
| 42902 | 429 | 当日配额用尽 |
| 50401 | 504 | 查询超时 |
| 50001 | 500 | 内部错误 |

---

## 6 安全

- 指标与数据集查询的 SQL 只由引擎按元数据生成；字段名来自白名单，值一律参数化；
- 用户 / AI 写的 SQL 必须经过 5.4.9 的解析、只读校验、权限改写与成本检查，只能读逻辑表，行过滤在语法树上强制注入；SQL 查询不对外部应用开放；
- 服务只读账号；StarRocks 分析账号只授视图；
- AppSecret 加密存储，支持轮换（新旧密钥并存 7 天）；
- 审计日志不可删改，同步进数仓；导出、人群取 ID 单独授权并审计；
- 敏感字段：ODS 已脱敏，出口再按 `sensitive_level` 与角色隐藏。

## 7 非功能

| 项 | 目标（建议，开工时按数据量校准） |
|---|---|
| 指标查询 | 缓存命中 P95 ≤ 100 ms；未命中 P95 ≤ 3 s（单指标、≤ 2 维、≤ 1 年区间） |
| 数据集查询 | P95 ≤ 2 s（单页 ≤ 1,000 行） |
| 吞吐 | 一期 ≥ 50 QPS；二期 ≥ 200 QPS（含缓存） |
| 可用性 | 99.9%（不含 StarRocks 故障） |
| 数据新鲜度 | 今日实时延迟随实时链路；往日以 READY 为准 |

## 8 监控与运维

- 接入：QPS、错误率、P95 / P99、限流次数（按应用 / 接口）；
- 引擎：缓存命中率、超时数、熔断次数、Top 慢 SQL 指纹；
- 依赖：StarRocks 资源组水位、PDS / PDT 接口可用性；
- 数据：`delayed=true` 的比例（反映离线延迟）；
- 告警接入运维监控（技术方案 14）。

## 9 测试与验收

| 类别 | 内容 |
|---|---|
| SQL 正确性 | 每种聚合类型 × 周期 × 派生方式组合的金标准用例：与 `ads_model.query_sql` 生成的 SQL、字典「ADS 业务指标」SQL 结果一致 |
| 路由 | 构造离线定版日 = 昨天 / 前天 / 今天无实时三种情况，验证拼接与 `dataAsOf` |
| 来源选择 | 维度组合覆盖与「选最小表」规则 |
| 权限 | 换租户、换应用、隐藏字段、范围为空，全部符合预期 |
| 安全 | SQL 注入用例、签名伪造、重放 |
| SQL 网关 | 多语句、写操作、系统表、物理表直写、越权字段、用子查询 / 关联 / UNION 绕过行过滤、无时间条件、超大扫描，全部被拒或被正确改写；宏展开结果与指标查询一致 |
| 性能 | 按 7 节目标压测；StarRocks 资源组隔离验证 |
| 缓存 | READY 版本变化、口径变更后不返回旧结果 |

## 10 上线计划

| 时间 | 内容 | 负责 |
|---|---|---|
| 2 月 | 引擎骨架：元数据源（读导出）、校验、来源选择、时间表区间、SQL 生成（离线）、执行与审计 | C |
| 2 月 | 首批 ADS 服务副本与时间表同步、就绪登记 | B |
| 3 月 | 实时路由、缓存、保护、PDS 最小实现（按租户过滤）、异步导出；SQL 网关（解析、只读校验、宏展开、权限改写、成本检查）；PDQ 联调；一期上线 | C |
| 5 月 | 元数据源切换到 PDT | C |
| 7 月 | 数据服务 API：复用 dynamic-api-system 的模板引擎、参数、缓存、生命周期与发布；新做指标 API（对接 PDT）、PDS 注入；应用接入与签名、限流计量、管理端 | B |
| 8 月 | 圈选计数、完整 PDS 接入、数据开放平台迁移；二期上线 | B |

**数据开放平台迁移**：盘点现有接口与调用方 → 逐个映射为数据集或数据服务 API → 新老并行，对比返回结果 → 按调用方切换 → 提前 30 天通知后下线老接口。

## 11 风险与待定

| 项 | 说明 |
|---|---|
| ADS 服务副本 | 一期依赖首批 ADS 表在 StarRocks 有副本；表清单需与 PDQ 首批场景一起定 |
| 实时与离线字段对齐 | 只有字段一致的表开启今日路由，其余只到 T − 1 |
| 现有数据开放平台 | 接口与调用方清单待提供 |
| 3.0 产品报表 | 是否由 PDD 承接 data-pipeline 的报表接口，待分工确认 |
| PDS 一期实现 | 依赖 3.0 身份服务的数据权限规则可读；3.0 未上线时先按配置表实现 |
| 技术栈 | 后端语言与框架需与 3.0 团队确认 |
| SQL 解析器 | 需验证对 StarRocks 方言（位图函数、`ANY_VALUE` 等）的覆盖；覆盖不到的语法先拒绝 |
| SQL 查询负载 | 自写 / AI 写 SQL 不可预测，依赖独立资源组与成本检查兜底，一期先只对数据分析角色开放 |
