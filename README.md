# lakehouse

PFT3.0 数仓（文旅票务）资料与数仓字典展示页。按版本分目录：`3.0/`（PFT3.0 新系统）、`2.0/`（客户现有 DataWorks 旧数仓）。

## 统一入口

三层入口，双击即用，离线分享时保留目录结构：

1. [项目主页](index.html)：总入口。PDT / PDD / PDQ 各有「查看方案」「进入原型」，另有两版数仓建设、实施方案、架构与排期。
2. [实施方案](implementation/index.html)：方案阅读器，首页给出阅读顺序，左侧目录读全部方案。
3. [工作台](implementation/ui-mock/index.html)：24 页离线交互原型，顶部可回项目主页和实施方案。字典页从左上角标志返回。

查看[双版本指标与查询验收](implementation/技术方案/15_双版本指标与查询验收.md)，了解版本冲突、实时降级与回滚规则。
在仓库根目录运行 `python implementation/check_contract.py` 与 `node implementation/ui-mock/src/test_mock.cjs` 核对本地构建结果。

## 打开字典页

`3.0/dist/index.html` 是单文件静态页，双击用浏览器打开即可，也可以放到任意静态服务器。

| 模块 | 内容 |
|---|---|
| 总览 | 分层、业务域分布与前缀、修饰词；核对结论入口与两个 Excel 下载 |
| 表清单 / 字段 | 已按改造后的字典展示：ADS 保持日粒度，按周期写死的指标列合并为日字段（762 列 → 326 列；比率存分子分母、去重存位图）；6 张 DWS 补去重位图列；新增时间表 dim_opr_period_f 和节假日区间表，日期维表补 7 个字段。表清单最前面是「业务库」（85 张 MySQL 原始表，ODS 的上游：字段、主键/唯一键、原始 DDL，并与 ODS 表互相链接）；表清单可「只看改造」；「字段」是全部分层表字段的唯一入口（粒度键黄色标出，可按分层 / 类别筛选） |
| 指标口径 | ① 口径字典（234 个口径，含 167 个原子指标）→ ② ADS 指标清单 → ③ 业务指标（ADS 指标 × 适用统计周期，26,523 条，每条带取数 SQL） |
| ADS 指标体系 | ADS 只存日数据，查询时关联时间表按统计周期汇总：当日、本周/上周、本月/上月、本季/上季、本半年/上半年度、本年/上年度、近7/30/90日、近半年、近1年、节假日、自定义区间；派生出本期值、日均、上期值、环比、去年同期值、同比、周同比、占比。含方案、时间表、派生方式、基础指标、日粒度 DDL 与查询模板，完整清单导出为 `3.0/dist/ADS指标体系.xlsx` |
| 表详情 ·「加工逻辑」 | 每张 DWD / DIM / DWS / ADS 表（含实时）的加工 SQL，按字段清单的「加工 / 来源」「上游字段」生成；标注直接翻译 / 规则翻译 / 待确认字段数，可一键定位待确认行 |
| 调度与治理 | 调度工作流、质量规则、总线矩阵、待确认事项（客户「质量体检」页并入核对报告逐条复核） |
| 核对报告 | 对客户交付字典的自动核对结果（同时输出 [`3.0/docs/核对报告.md`](3.0/docs/核对报告.md)），逐条复核客户「质量体检」自评；「改造版复核」用同一套规则核对改造后的字典，列出仍需客户决定的项 |

## 客户现有 DataWorks 治理（2.0/）

客户旧系统（`2.0/input/DATAWORKS.zip`，1,498 个节点，已按 `2.0/input/exclude.txt` 排除全网舆情链路）的现状诊断与按 PFT3.0 标准重构的统一数仓：`2.0/docs/问题清单.md`（31 类问题）、`2.0/dist/index.html`（标准化数仓字典页，含旧表 → 标准表映射）。详见 [`2.0/README.md`](2.0/README.md)。

## 目录

两个版本采用同一套工程结构：`input/` 输入（只读）→ `builder/` 构建代码 → `dist/`、`sql/`、`docs/` 产物；`tools/` 放独立工具。

```
index.html            项目主页（总入口：服务方案与原型、两版数仓、实施方案、架构与排期）
3.0/                  PFT3.0 新系统
  input/              客户交付的 Excel（PFT3.0_数仓分层表清单与指标字典.xlsx）
  builder/            构建代码：python3 3.0/builder/build.py
    build.py          读 Excel → 生成 dist/、sql/、docs/核对报告.md
    checks.py         核对规则（命名规范、源库 DDL 对照、血缘/口径/ADS 交叉校验、指标聚合方式分类）
    etl_gen.py        加工逻辑生成（DWD/DIM 行级加工与拉链、DWS/ADS 多来源汇总、实时 Flink / StarRocks）
    ads_model.py      ADS 指标体系生成（统计周期、派生方式、业务指标清单、改造后 DDL/ETL、Excel 导出）
    source_tables.py  业务库原始表（从 docs/source/pft-arch-02-database.md 解析，ODS 的上游）
    sqlfmt.py         SQL 排版与注释
    supplement/       生成时的补充与调整（财务报表、口径修正、粒度合并、价格精度、实时范围）
    templates/        页面模板（客户原版基础上扩展；2.0 页面共用）
  dist/               构建产物：index.html、*_改造版.xlsx、ADS指标体系.xlsx
  sql/                加工脚本（dwd/ dim/ dws/ ads/：Spark SQL；flink/：实时 DWD / DWS；starrocks/：实时 ADS 物化视图）
  docs/               standards/ 数仓命名规范、数据流规范；source/ 业务系统设计文档；核对报告.md（构建时生成）
  tools/dim_date/     日期维表与节假日区间生成脚本
2.0/                  客户现有 DataWorks 旧数仓（结构同上，详见 2.0/README.md）
  input/              DATAWORKS.zip 导出包、业务库 DDL、排除范围
  builder/            诊断（audit.py）与标准化重构（build.py）；config/ 码表配置、cache/ 旧口径缓存
  dist/               标准化字典页与 Excel；audit/ 诊断明细 CSV
  sql/                标准化加工逻辑
  docs/               问题清单、行业报告取数方案
  tools/              ddl_tool 业务库 DDL 补齐、report_demo 行业报告演示稿
```

## 更新数据

```bash
pip install openpyxl
```

```bash
python3 3.0/builder/build.py
```

```bash
python3 2.0/builder/build.py
```

换新版 Excel 时把文件路径作为参数传入；工作表名和表头需与现有 Excel 一致。核对针对客户原版 Excel 运行，页面与改造版 Excel 展示改造后的结果，每次构建都会重新生成。

## 改造版字典（3.0/dist/*_改造版.xlsx）

在客户原 Excel 基础上的改动，改动行标黄，第一页「改造说明」逐表列出：

- **ADS**：按周期写死的列合并为日字段；指标字典按查询指标登记，另登记 160 个分子 / 分母 / 位图存储字段；「来源 DWS」取实际上游表；
- **DWS**：去重类补 `*_bitmap` 列，SUM 上卷改 BITMAP_UNION；口径字典补登记 5 个位图口径，修正落地表登记错误（A082 / A083）；
- **DIM**：新增 `dim_opr_period_f`、`dim_opr_holiday_period_f`，`dim_opr_date_f` 补 7 个字段；
- **字典一致性**（核对报告里客户原有的问题）：189 张离线表补登记分区字段 `travel_date`；按字段级血缘补全 132 处「上游表」并同步「下游表」；补齐上游字段缺字段名的 6 处；
- **质量规则**：ADS 改造表上引用旧周期字段的规则，能对应到日字段的改写 88 条、对应不上的删除 96 条，按新结构补 66 条（日字段非负、分子 ≤ 分母、波动、时间表完整性等）；
- **调度**：年调度加入节假日区间表与统计周期时间表（含质检节点）；**待确认事项**补 7 项改造相关事项；
- **业务库表 / 业务库字段**（新增工作表）：ODS 上游的 85 张 MySQL 业务表及 1,222 个字段（类型、类别、注释、约束 / 默认值），「下游表」列出接入的 ODS 表。

用同一套核对规则复核改造版：原版 11 类问题，改造版剩 3 类（两份设计文档字段不一致、1 个字段命名、时间字段用 STRING），都需要客户决定，未擅自修改。

## 日期维表数据（3.0/tools/dim_date）

`3.0/tools/dim_date/gen_dim_opr_date_f.py` 生成 `dim.dim_opr_date_f`（1 行 = 1 天）和 `dim.dim_opr_holiday_period_f`（节假日放假区间）的数据，只用 Python 标准库：

```bash
python3 3.0/tools/dim_date/gen_dim_opr_date_f.py
```

```bash
python3 3.0/tools/dim_date/gen_dim_opr_date_f.py --start 2023-01-01 --end 2028-12-31 --out 3.0/tools/dim_date/output
```

- 默认范围：今年往前 3 年的 1 月 1 日 ~ 往后 2 年的 12 月 31 日（当前为 2023-01-01 ~ 2028-12-31，2,192 天）；
- 输出 `output/` 下 CSV 和 Spark SQL（`INSERT OVERWRITE … FROM VALUES`，与 `3.0/sql/dim/dim_opr_date_f.sql`、`3.0/sql/dim/dim_opr_holiday_period_f.sql` 相同，年调度直接执行）；
- 节假日：国务院办公厅 2022–2027 年放假安排（放假区间含相连周末、调休上班日）；未公布的年份（目前 2028）按《全国年节及纪念日放假办法》估算法定假日（逢周末顺延补休，不含调休上班），国务院每年 11 月前后公布次年安排后补进脚本 `HOLIDAYS` 重跑；
- 农历：内置香港天文台《公历与农历日期对照表》2019–2036 年每个农历月初一，逐日与天文台对照表核对一致；
- 同比对齐日：假期内取去年同一假期第 N 天，其余取 364 天前（同星期）；
- 寒暑假、旺淡季是运营配置，默认规则（暑假 7–8 月；寒假 = 春节前 21 天 ~ 正月十五；法定节假日与暑假为旺季，11–3 月其余日期为淡季）在脚本 `vacation_type()` / `season_type()` 里，按实际业务修改。

字典页的「区间解析演示」和 `3.0/sql/dim/` 下的两个脚本都从这个脚本取数据，节假日只维护一处。

## 加工逻辑说明

`3.0/sql/` 下的脚本由 `3.0/builder/etl_gen.py` 生成（日期维表与节假日区间由上面的脚本生成），同一份字典每次生成结果一致，每个文件开头写明粒度、来源和字段翻译情况：

- **直接翻译**：加工说明是「表.字段 / 改名 / ÷100 / 按键关联」，原样转成 SQL；
- **规则翻译**：前后差（LAG）、JSON 展开、状态变更时间、聚合 where 条件、修饰词条件（如 渠道类型=小程序 → `channel_type='MP'`）等；
- **待确认**：加工说明是业务描述（递归层级、证件号映射、定价规则计算等）或引用了上游不存在的字段，SQL 里该行带 `-- 待确认：原说明`，给出可运行的占位写法，上线前需人工补齐。

脚本结构（不写嵌套子查询，每一步是一个有名字的 WITH 逻辑块，便于阅读和修改）：

- **DWD / DIM**：主表一个块（ODS 增量拆成 `xxx_rn` 编号 → `xxx_latest` 取最新两步）、每张关联表一个块（`xxx_latest` / `xxx_dim` / `xxx_cur` 当前版本 / `xxx_hist` 历史版本 / `xxx_count` 预聚合），最后 `INSERT … SELECT … FROM 主表块 LEFT JOIN 关联块`；拉链表再接 `src` → `src_hash` → `his` 三块做闭链 / 开链；
- **DWS / ADS**：每个来源一个 `src_xxx` 预聚合块 → `all_src` UNION ALL 合并 → （需要补维度名称时）`merged` 汇总 → 关联 `xxx_cur` 维度块输出；
- **性能**：每个块只读用到的列、先过滤分区再关联；被关联的 ODS 增量表先按主键去重（避免关联后行数翻倍）；码表 / 配置类小维表加 `/*+ BROADCAST(...) */`；多来源先预聚合再 UNION ALL，不用多表 FULL JOIN；单一来源不再做第二次聚合；
- 实时 DWD 的 Flink SQL 保持单层（维表时态关联 `FOR SYSTEM_TIME AS OF` 需要直接引用表）。

参数：`${bizdate}`（YYYYMMDD）、`${bizdate_dash}`（yyyy-MM-dd）、`${bizdate_prev}` / `${bizdate_prev_dash}`（前一天），周报 / 月报用 `${last_week_*}` / `${last_month_*}`。
全部脚本已用 sqlglot 做过三项检查：语法（Spark / StarRocks 方言；Flink 专有语法替换后检查）；最外层输出列的名称和顺序与字段清单一致（INSERT 按位置写入）；以字段清单为表结构，逐个校验脚本引用的每一列都真实存在。
统计周期时间表 `dim_opr_period_f` 的 SQL 已在 DuckDB 上用 2024–2026 年日期实际执行，17,536 行非节假日周期与 Python 区间算法逐行一致。
日期维表与节假日区间的 SQL 同样在 DuckDB 上执行过，结果与 CSV 逐行一致。
