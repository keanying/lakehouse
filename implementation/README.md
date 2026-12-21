# implementation（实施）

数据平台建设的实施方案材料：建设规划、技术方案、里程碑，以及过程中需要留存的图和文档。双击 [index.html](index.html) 按阅读顺序浏览；总入口在仓库根目录 [../index.html](../index.html)。

| 文件 | 内容 |
|---|---|
| [01_需求理解与方案框架.md](01_需求理解与方案框架.md) | 「即席分析 / 实时计算 / 自定义指标 / 开放查询 / 支持票付通 3.0 数据应用」的拆解，与 2.0 离线改造、3.0 离线和实时 0→1 的关系，方案目录与待确认信息 |
| [02_数据流架构.md](02_数据流架构.md) | 数据流架构图（Mermaid，GitHub 可直接渲染）与说明、待定事项 |
| [03_实施架构与流程.html](03_实施架构与流程.html) | 实施架构、日常运行、研发上线、阶段与输出（HTML 为图示版，双击打开） |
| [04_技术方案与里程碑.html](04_技术方案与里程碑.html) | 技术方案、研发方式（AI 辅助）、3 人分工、里程碑甘特图与节点交付、前提与风险 |
| [05_里程碑与排期.html](05_里程碑与排期.html) | 里程碑时间轴、三人排期明细（带进度条）、分工、研发方式、前提与风险；内容同在线表格 https://claude.ai/artifact/UWt4BYK9ic2uDyf2G5abS1 |
| [技术方案/](技术方案/00_总览.md) | 分部分技术方案：总览 + 15 份（环境、数据集成、3.0 离线 / 实时、服务层、财务报表、PDQ、2.0 改造、PDT、PDD、PDS、BI、研发流程、运维监控、双版本查询验收） |
| [PDT](产品技术方案/01_PDT标签中心.md) · [PDD](产品技术方案/02_PDD数据服务.md) · [PDQ](产品技术方案/03_PDQ即席自助.md) | 三个核心服务的详细产品技术方案：01 PDT 标签中心、02 PDD 数据服务、03 PDQ 即席自助 |

在线白板（可协作编辑，可导出 PNG）：https://claude.ai/artifact/BJLXYtKSGk6HW8G5ogfUG5

依据：`architecture/AI＋数据平台_总体架构图.html`、`3.0/`、`2.0/` 下的字典、SQL 与设计文档。

- [UI页面清单.md](UI页面清单.md)：PDQ / PDT / PDD 23 个页面 + 工作台（共 24 页）与闭环演示路线
- [ui-mock/](ui-mock/README.md)：UI Mock 源文件（24 页画布页面、每页源码与生成脚本）；[打开本地交互版](ui-mock/index.html)
- [index.html](index.html)：方案阅读器，双击打开；首页给出阅读顺序，左侧目录可读全部 MD 并下载原文。由 `build_index.py` 生成，文档改动后运行 `python3 build_index.py`
- `mermaid.min.js`（含 `mermaid.LICENSE`）：阅读器离线渲染流程图用，勿删
- `check_reader.py`：阅读器回归测试（Playwright + Chrome）；`check_contract.py`：核对 2.0 / 3.0 字典与 StarRocks 视图
