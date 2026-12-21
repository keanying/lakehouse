# implementation/

> L2 | Parent: ../AGENTS.md

- README.md 说明方案阅读顺序。
- 01_需求理解与方案框架.md 对齐需求与模块边界。
- 02_数据流架构.md 连接两版来源、分层与服务。
- 03_实施架构与流程.md 说明部署、调用、环境、运行与阶段。
- 03_实施架构与流程.html 展示部署与交互。
- 04_技术方案与里程碑.html 图示版（原样式）：里程碑甘特、节点与门禁、技术方案、分工、风险。
- 04_技术方案与里程碑.md 文字版：技术路线、里程碑门禁、任务分解、容量；计划表由 build_plan.py 生成。
- 05_里程碑与排期.html 排期图示（原样式），正文由 build_plan.py 生成，文件头与 CSS 保留。
- 06_方案审查意见.md 记录审查发现与处理。
- build_plan.py 排期唯一数据源。
- 技术方案/ 唯一一套技术方案，00 – 15 统一 11 节，含 PDT、PDD、PDQ 详细方案。
- 开发手册/ PDT、PDD、PDQ 的开发手册：开工准备、建表、接口、任务卡、测试用例与上线清单。
- UI页面清单.md 对照原型与演示路线。
- ui-mock/ 从同一份页面定义生成画布和本地入口。
- build_index.py 打包 Markdown。同名方案仅展示 HTML 入口。首页为需求与方案对应、阅读顺序、字典与架构；正文按节分页，开头说明收进「!」，长表折叠。服务卡片只放根目录总入口。
- mermaid.min.js 提供 Mermaid 11.17.2 离线渲染。仅图表页加载。
- mermaid.LICENSE 保留 Mermaid 的 MIT 许可。
- index.html 是方案阅读器（生成物）。支持图表缩放和全屏。文档与原文用独立锚点。下载使用内嵌 UTF-8 文本。
- check_reader.py 用 Chrome 和 Playwright 验证离线与 HTTP 阅读。
- check_contract.py 读取双版本构建结果，核对指标和视图。

[PROTOCOL]: Update this header on change, then check AGENTS.md
