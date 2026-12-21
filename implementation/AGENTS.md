# implementation/

> L2 | Parent: ../AGENTS.md

- README.md 说明方案阅读顺序。
- 01_需求理解与方案框架.md 对齐需求与模块边界。
- 02_数据流架构.md 连接两版来源、分层与服务。
- 03_实施架构与流程.md 说明实施图。
- 03_实施架构与流程.html 展示部署与交互。
- 04_技术方案与里程碑.md 定义人员和验收节点。
- 04_技术方案与里程碑.html 展示实施排期与技术选择。
- 05_里程碑与排期.html 展示排期明细。
- 技术方案/ 定义分层方案与发布验收。
- 产品技术方案/ 定义 PDT、PDD、PDQ 的接口与交互。
- UI页面清单.md 对照原型与演示路线。
- ui-mock/ 从同一份页面定义生成画布和本地入口。
- build_index.py 打包 Markdown。同名方案仅展示 HTML 入口。并列展示各服务的方案和原型，连接双版本数仓字典、工作台和独立图表。
- mermaid.min.js 提供 Mermaid 11.17.2 离线渲染。仅图表页加载。
- mermaid.LICENSE 保留 Mermaid 的 MIT 许可。
- index.html 支持图表缩放和全屏。按版本聚合数仓建设入口。文档与原文用独立锚点。下载使用内嵌 UTF-8 文本。
- check_reader.py 用 Chrome 和 Playwright 验证离线与 HTTP 阅读。
- check_contract.py 读取双版本构建结果，核对指标和视图。

[PROTOCOL]: Update this header on change, then check AGENTS.md
