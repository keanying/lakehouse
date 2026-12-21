# 票付通数仓字典与实施方案

Python 3.12 + openpyxl 3.1.5 + Node.js 22 + 原生 HTML、CSS、JavaScript。

- index.html 是项目总入口（手写）。按服务连接方案与原型，另列两版数仓、实施方案和架构排期。配色与阅读器、原型一致。
- README.md 给出构建与核对方法。
- 2.0/ 保留 DataWorks 旧链路盘点与标准化字典。
- 3.0/ 从业务字典生成加工 SQL 和服务层设计。
- architecture/ 存放总体架构资料。
- implementation/ 维护实施方案、产品定义、验收和原型。

构建前检查目标目录。3.0 构建会重建 sql/。
输入文件与生成物分开维护。变更后核对相应模块地图。
[PROTOCOL]: Update this header on change, then check AGENTS.md
