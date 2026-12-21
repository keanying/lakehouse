# implementation（实施）

数据平台建设的实施方案材料：建设规划、技术方案、里程碑，以及过程中需要留存的图和文档。双击 [index.html](index.html) 按阅读顺序浏览；总入口在仓库根目录 [../index.html](../index.html)。

| 文件 | 内容 |
|---|---|
| [01_需求理解与方案框架.md](01_需求理解与方案框架.md) | 五项能力拆解，与 2.0 改造、3.0 离线和实时 0→1 的关系 |
| [02_数据流架构.md](02_数据流架构.md) | 数据流架构图（Mermaid）与说明 |
| [03_实施架构与流程](03_实施架构与流程.html) | 部署架构、服务调用、环境、日常运行、研发上线、阶段与输出（MD 文字版 + HTML 图示版） |
| [04_技术方案与里程碑](04_技术方案与里程碑.html) | 图示版：里程碑甘特、节点与门禁、技术方案、分工、风险；[文字版](04_技术方案与里程碑.md)含任务分解、容量、关键路径、待决策 |
| [05_里程碑与排期.html](05_里程碑与排期.html) | 里程碑时间轴、节点与门禁、三人排期明细、分工、风险（正文由 `build_plan.py` 生成） |
| [06_方案审查意见.md](06_方案审查意见.md) | 对实施架构、里程碑、排期与各技术方案的审查发现与处理 |
| [技术方案/](技术方案/00_总览.md) | 唯一一套技术方案：00 总览 + 01 – 15，统一 11 节；PDT / PDD / PDQ 详细方案在 07 – 09 |
| [开发手册/](开发手册/08_PDD开发手册.md) | PDT / PDD / PDQ 开发手册：开工准备、工程结构、建表 DDL、接口、任务卡（与排期同编号）、测试用例、上线清单 |

在线白板（可协作编辑，可导出 PNG）：https://claude.ai/artifact/BJLXYtKSGk6HW8G5ogfUG5

依据：`architecture/AI＋数据平台_总体架构图.html`、`3.0/`、`2.0/` 下的字典、SQL 与设计文档。

- [UI页面清单.md](UI页面清单.md)：PDQ / PDT / PDD 23 个页面 + 工作台（共 24 页）与闭环演示路线
- [ui-mock/](ui-mock/README.md)：UI Mock 源文件（24 页画布页面、每页源码与生成脚本）；[打开本地交互版](ui-mock/index.html)
- [index.html](index.html)：方案阅读器，双击打开；首页给出阅读顺序，左侧目录可读全部 MD 并下载原文。由 `build_index.py` 生成，文档改动后运行 `python3 build_index.py`
- `mermaid.min.js`（含 `mermaid.LICENSE`）：阅读器离线渲染流程图用，勿删
- `build_plan.py`：排期唯一数据源，改排期后运行 `python3 build_plan.py`，同时更新 04 文字版的计划表和 05 页面正文；04 图示版手工同步
- `check_reader.py`：阅读器回归测试（Playwright + Chrome）；`check_contract.py`：核对 2.0 / 3.0 字典与 StarRocks 视图
