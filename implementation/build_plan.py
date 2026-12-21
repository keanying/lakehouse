#!/usr/bin/env python3
# [INPUT]: 本文件内的里程碑、任务分解、容量、节假日与决策数据。
# [OUTPUT]: 05_里程碑与排期.html 的正文（沿用原页面样式，保留文件头与 CSS）；04_技术方案与里程碑.md 中 plan:begin / plan:end 之间的表格。
# [POS]: 排期唯一数据源。改排期只改这里，再运行 python3 build_plan.py。
# [PROTOCOL]: Update this header on change, then check AGENTS.md
"""生成排期图示与里程碑表。用法：在 implementation 目录下运行 python3 build_plan.py"""
import html
import os
import re

HERE = os.path.dirname(os.path.abspath(__file__))

MONTHS = [12, 1, 2, 3, 4, 5, 6, 7, 8]
# 每人每月可用人周：扣除法定假日与春节值守（开工在 12 月下旬）
CAPACITY = {12: 1.5, 1: 4.0, 2: 2.5, 3: 4.5, 4: 4.0, 5: 3.5, 6: 4.3, 7: 4.5, 8: 4.5}
PHASES = [('一期', [12, 1, 2, 3]), ('后续', [4, 5, 6, 7, 8])]

PEOPLE = {
    'A': '离线（PDG · 2.0 改造 · BI）',
    'B': '实时与服务层（PDE · StarRocks · PDD 二期 · PDS）',
    'C': '服务应用（报表服务 · PDD 一期 · PDQ · PDT）',
}

FREEZE = [
    ('元旦', '1/1 – 1/3'),
    ('春节', '2/5 – 2/13（1/31、2/14 调休上班，只值守）'),
    ('清明', '4/3 – 4/5'),
    ('劳动节', '5/1 – 5/5（5/8 调休上班）'),
    ('端午', '6/9'),
]

# 里程碑：编号、名称、时间（月）、显示时间、交付、门禁（不满足不进入下一阶段）
MILESTONES = [
    ('M0', '开工就绪', 12, '12 月',
     '环境与账号可用；财务链路 ODS 同步与 CDC 打通，1 张财务表端到端跑到 StarRocks；三张共用时间维表上线',
     'D1 离线同步工具、D2 报表服务归属、D3 3.0 产品报表负责方、D4 服务技术栈已定；财务口径缺口（字典待确认 28–37）有研发书面答复；StarRocks ≥ 3.4'),
    ('M1', '财务链路跑通', 1, '1 月',
     '财务离线链路日跑；订单资金实时作业上线；11 张维表服务副本、4 张财务服务表与就绪登记；报表服务联调',
     '离线连续 5 天无人工干预；今日实时与离线逐列一致；finsql 回归全部通过'),
    ('M2', '财务报表试运行', 2, '年前',
     '5 张财务报表交付 3.0 试运行；春节值守',
     '生产（或测试库）对数差异为零或已归因；春节前 3 个工作日封版；值守表与回退方案就位'),
    ('M3', '一期验收', 3, '3 月',
     '3.0 离线 227 张、实时 54 张、服务层全部上线；PDD 一期与 PDQ 一期（指标查询、受控 SQL）开放；财务报表转正式',
     '强质检全部通过且日调度连续 5 天无干预；STALE 演练通过；越权与重复计数用例全部拦截；1 月账（2 月 3 日关账）对数通过'),
    ('M4', '2.0 新链路并行', 4, '4 月',
     '2.0 ODS 170 张改增量同步；DIM 26 / DWD 30 与旧任务并行日跑',
     '同步对账误差 ≤ 0.1%；敏感字段不落明文；新链路连续 5 天日跑'),
    ('M5', '2.0 对数签认', 5, '5 月',
     '2.0 DWS 17 / ADS 22 并行；新旧 ADS 逐指标对数',
     '差异逐项归因（旧系统缺陷 / 口径修正 / 漏同步），业务签认'),
    ('M6', 'PDT 指标中心上线', 5, '5 月',
     '双版本字典导入、评审认证、自定义指标、血缘；PDD / PDQ 元数据源切到 PDT',
     '同一指标在 PDQ、PDD、BI 结果一致；未认证指标不可查'),
    ('M7', '2.0 下游切换', 6, '6 月',
     '消费清单 187 项切到服务层；第一批旧任务与回流下线',
     '切换后连续两周无断数；下游负责人逐项签字'),
    ('M8', '全部完成', 8, '8 月',
     'PDD 二期（数据服务 API、应用接入、计量）与完整 PDS；PDT 首批标签与人群圈选；BI 与 3.0 其余产品报表接入；2.0 旧任务全部下线',
     '外部应用只经 PDD；越权用例全部拒绝；圈选人数与明细 SQL 一致；旧表映射逐项闭环'),
]

# 任务：编号、负责人、名称、起止月、人周、前置、里程碑、方案
WBS = [
    # ---------- 一期 ----------
    ('A1', 'A', '环境：DataWorks 开发 / 生产空间、18 个业务库数据源、Hive 五层 + tmp、三张共用时间维表', 12, 12, 1.0, '—', 'M0', '01'),
    ('A2', 'A', '财务链路 ODS 32 张离线同步与质检（订单、支付、冻结、退款、账户、资金流水、租户、产品等）', 12, 1, 1.0, 'A1 · D1', 'M0', '02'),
    ('A3', 'A', '财务离线：DIM 18 张（财务 7 张与租户、SPU、SKU、员工、渠道等）、DWD 9 张、两张日终快照', 1, 1, 3.0, 'A2', 'M1', '03 · 06'),
    ('A4', 'A', '财务对数、回归、关账与重述演练', 1, 2, 1.0, 'A3 · C2', 'M2', '06'),
    ('A5', 'A', '3.0 其余 DIM 26 / DWD 29 与质检节点', 2, 3, 2.5, 'B4', 'M3', '03'),
    ('A6', 'A', '3.0 DWS 32 / ADS 30、周 / 月 / 年 / 关账 / 补数工作流', 3, 3, 2.5, 'A5', 'M3', '03'),
    ('A7', 'A', '离线待确认清零（86 处），口径书面结论回写字典', 1, 3, 0.5, '业务答复', 'M3', '03'),
    ('A8', 'A', '一期对数：ODS 对账、DWD 抽样、ADS 对字典 SQL', 3, 3, 1.0, 'A6', 'M3', '03 · 15'),
    ('B1', 'B', 'Flink 空间、StarRocks 四层库与三类账号、CDC 账号与 binlog、server-id 分配', 12, 12, 1.0, '—', 'M0', '01 · 04'),
    ('B2', 'B', '财务实时：资金流水、订单资金 2 个作业；11 张维表服务副本与 4 张财务服务表的同步、就绪登记', 1, 1, 3.0, 'B1 · A3', 'M1', '04 · 05 · 06'),
    ('B3', 'B', '春节保障：压测、降级与回退演练、值守表', 1, 2, 0.5, 'B2', 'M2', '14'),
    ('B4', 'B', '3.0 其余 ODS 49 张离线同步与对账质检（从 A 移入）', 2, 2, 1.0, 'A1', 'M3', '02'),
    ('B5', 'B', '3.0 其余实时：16 张 CDC 源表、24 段 SQL 按字典合并为 5 个作业', 2, 3, 2.5, 'B1', 'M3', '04'),
    ('B6', 'B', 'PDD 首批 ADS 服务副本（约 12 张）与时间表同步、就绪登记', 2, 3, 1.5, 'A6', 'M3', '05 · 08'),
    ('B7', 'B', '10 个物化视图上线、11 个实时 / 离线对账节点、监控告警', 3, 3, 1.5, 'B5', 'M3', '05 · 14'),
    ('C1', 'C', '报表服务技术方案、测试环境、部署归属确认', 12, 12, 1.0, 'D2', 'M0', '06'),
    ('C2', 'C', '报表服务：finsql 服务化、列定义、前置查询、关账重述、导出', 1, 1, 3.0, 'C1', 'M1', '06'),
    ('C3', 'C', '财务对数与 3.0 试运行支持', 1, 2, 1.0, 'C2', 'M2', '06'),
    ('C4', 'C', 'PDD 一期引擎：元数据源（字典导出）、校验、来源选择、周期区间、离线 SQL 生成、执行审计', 2, 3, 3.0, 'B6', 'M3', '08'),
    ('C5', 'C', 'PDD SQL 网关、实时路由、缓存与保护、异步导出', 3, 3, 2.0, 'C4', 'M3', '08'),
    ('C6', 'C', 'PDS 最小实现：租户 / 景区行级过滤、审计', 3, 3, 0.5, 'C4', 'M3', '11'),
    ('C7', 'C', 'PDQ 一期：即席查询模板改造、接登录与 PDD、指标查询页、收藏分享导出验权', 2, 3, 2.0, 'C4', 'M3', '09'),
    # ---------- 后续 ----------
    ('A9', 'A', '2.0 业务库 DDL 补齐，待确认清零（DIM 102 / DWD 73 / DWS 8）', 4, 4, 1.5, '客户 DDL', 'M4', '10'),
    ('A10', 'A', '2.0 ODS 170 张改增量同步、读端脱敏、分表合并', 4, 4, 2.0, 'A9', 'M4', '10 · 02'),
    ('A11', 'A', '2.0 DIM 26 / DWD 30 新链路并行', 4, 5, 3.0, 'A10', 'M4', '10'),
    ('A12', 'A', '2.0 DWS 17 / ADS 22 并行', 5, 5, 2.0, 'A11', 'M5', '10'),
    ('A13', 'A', '2.0 新旧对数与差异归因、签认', 5, 6, 2.5, 'A12', 'M5', '10 · 15'),
    ('A14', 'A', '2.0 下游切换（消费清单 187 项）', 6, 6, 3.0, 'A13 · B8', 'M7', '10'),
    ('A15', 'A', '旧 Hive 表下线（合并 625 / 下线 63 / 改名 12 / 项目专用 3）', 7, 8, 2.5, 'A14', 'M8', '10'),
    ('A16', 'A', '数易BI 接入：核心看板、节假日大屏改读视图与数据集', 7, 8, 2.0, 'A14', 'M8', '12'),
    ('A17', 'A', '3.0 其余产品报表接口', 8, 8, 1.5, 'D3', 'M8', '12'),
    ('B8', 'B', '2.0 服务层：ADS 服务副本、对外视图、就绪登记', 4, 5, 2.0, 'A11', 'M5', '05 · 10'),
    ('B9', 'B', '2.0 回流改造 173 张：改读服务视图或 PDD 数据集，新旧并行', 5, 6, 3.0, 'B8', 'M7', '10'),
    ('B10', 'B', '2.0 切换值守与回流下线', 6, 6, 2.0, 'B9', 'M7', '10 · 14'),
    ('B11', 'B', '实时去重改位图（今日买家数）', 6, 6, 1.0, '—', '—', '04'),
    ('B12', 'B', 'PDD 二期：数据服务 API（模板、参数、生命周期、指标 API 对接 PDT）', 7, 7, 4.0, 'C11', 'M8', '08'),
    ('B13', 'B', '应用接入：签名、限流、计量、管理端', 7, 8, 2.0, 'B12', 'M8', '08'),
    ('B14', 'B', 'PDS 完整：申请审批、字段脱敏、审计查询，覆盖 PDD / PDQ / PDT / BI', 8, 8, 2.5, 'B13', 'M8', '11'),
    ('B15', 'B', '数据开放平台迁移：盘点、映射、并行、切换', 8, 8, 1.5, 'B12', 'M8', '08'),
    ('B16', 'B', '支援 PDT：标签位图同步到 StarRocks', 7, 7, 1.0, 'C14', 'M8', '07'),
    ('C8', 'C', 'PDT 元数据模型、双版本字典导入（口径、血缘、键、总线矩阵）', 4, 4, 2.0, 'M3', 'M6', '07 · 15'),
    ('C9', 'C', 'PDT 指标目录与详情、指标 / 字段溯源、表关联、元素、同义词', 4, 4, 2.0, 'C8', 'M6', '07'),
    ('C10', 'C', 'PDT 评审认证、版本、自定义指标、变更通知、影响分析', 5, 5, 2.0, 'C9', 'M6', '07'),
    ('C11', 'C', '口径宏与 /sql-context；PDD / PDQ 切到 PDT；生成 API 草稿', 5, 5, 1.5, 'C10', 'M6', '07 · 08'),
    ('C12', 'C', 'PDQ AI 写 SQL 内测与评测集', 4, 5, 1.0, 'C9', '—', '09'),
    ('C13', 'C', '游客身份归并、统一游客 ID', 6, 6, 2.0, 'M6', 'M8', '07'),
    ('C14', 'C', '标签定义、规则编译、DataWorks 任务生成', 6, 7, 3.0, 'C13', 'M8', '07'),
    ('C15', 'C', '圈选预估、人群包', 7, 7, 2.5, 'B16', 'M8', '07'),
    ('C16', 'C', '画像、首批标签上线、回流处理', 8, 8, 2.5, 'C15', 'M8', '07'),
]

CRITICAL = [
    '年前：A1 / B1 → A2 → A3 → B2 → C2 → A4 · C3 → M2。任一环节晚一周，M2 只能用测试库数据试运行。',
    '一期：B4 → A5 → A6 → B6 → C4 → C5 → C7 → M3。PDD 依赖首批 ADS 服务副本，A6 晚则 PDQ 只能开放离线明细。',
    '后续：A9 → A10 → A11 → A12 → A13 → A14 → M7。2.0 DDL 由客户提供，4 月初未到位则整体顺延。',
    'PDT：C8 → C9 → C10 → C11 → M6 → B12（指标 API）→ M8。',
]

DECISIONS = [
    ('D1', '3.0 离线同步工具', 'M0', '建议 DataWorks 数据集成（与 2.0 一致，不依赖 binlog 保留期）；Flink CDC 只用于 18 张实时表'),
    ('D2', '财务报表服务归属', 'M0', '数据侧提供；若归业务研发 data-pipeline，C2 改为接口联调，C 提前进入 PDD'),
    ('D3', '3.0 产品内报表负责方与技术', 'M0', '数据侧 StarRocks 视图 + PDD；data-pipeline 的 ES 方案只保留 ≤ 2s 的事务查询'),
    ('D4', 'PDT / PDD / PDQ 后端技术栈', 'M0', '与 3.0 微服务一致，注册 Nacos；PDQ 前端先沿用模板原生 JS'),
    ('D5', '大模型平台与额度', 'M3', '与智能体平台共用；一期 AI 写 SQL 只内测'),
    ('D6', '关账粒度', 'M1', '平台统一自然月，每月 3 日 06:00 关上月'),
    ('D7', '智能问数负责人', 'M6', '本期不排；9 月起另排人，或增加 1 人'),
]


def month_label(m):
    return f'{m} 月'


def span(s, e):
    return month_label(s) if s == e else f'{month_label(s)} – {month_label(e)}'


def load():
    rows = {}
    for p in PEOPLE:
        for name, months in PHASES:
            cap = sum(CAPACITY[m] for m in months)
            plan = 0.0
            for t in WBS:
                if t[1] != p:
                    continue
                ms = MONTHS[MONTHS.index(t[3]):MONTHS.index(t[4]) + 1]
                share = sum(1 for m in ms if m in months) / len(ms)
                plan += t[5] * share
            rows[(p, name)] = (round(plan, 1), round(cap, 1))
    return rows


def md_tables():
    out = ['### 里程碑与门禁', '', '| 节点 | 时间 | 交付 | 门禁（不满足不进入下一阶段） |', '|---|---|---|---|']
    out += [f'| {m[0]} {m[1]} | {m[3]} | {m[4]} | {m[5]} |' for m in MILESTONES]
    out += ['', '### 任务分解', '', '人周按 AI 辅助开发估算，含开发、联调与对数，不含值守。', '',
            '| 编号 | 负责 | 任务 | 时间 | 人周 | 前置 | 里程碑 | 方案 |', '|---|---|---|---|---|---|---|---|']
    out += [f'| {t[0]} | {t[1]} | {t[2]} | {span(t[3], t[4])} | {t[5]:g} | {t[6]} | {t[7]} | {t[8]} |' for t in WBS]
    out += ['', '### 容量核算', '', '| 人 | 主线 | 一期 计划 / 可用 | 后续 计划 / 可用 |', '|---|---|---|---|']
    ld = load()
    for p, desc in PEOPLE.items():
        a, b = ld[(p, '一期')], ld[(p, '后续')]
        out.append(f'| {p} | {desc} | {a[0]:g} / {a[1]:g} | {b[0]:g} / {b[1]:g} |')
    out += ['', '每人每月可用人周：' + '、'.join(f'{m} 月 {CAPACITY[m]:g}' for m in MONTHS) + '。',
            '', '### 关键路径', '']
    out += [f'{i}. {c}' for i, c in enumerate(CRITICAL, 1)]
    out += ['', '### 节假日冻结', '', '假期前 2 个工作日起至假期结束只值守、不上线。', '', '| 假期 | 日期 |', '|---|---|']
    out += [f'| {a} | {b} |' for a, b in FREEZE]
    out += ['', '### 待决策', '', '| 编号 | 事项 | 最晚 | 建议 |', '|---|---|---|---|']
    out += [f'| {d[0]} | {d[1]} | {d[2]} | {d[3]} |' for d in DECISIONS]
    return '\n'.join(out)


# 排期明细（按人、按阶段的粗粒度行，用于 05 页面；细项见 WBS）
ROWS = {
    'A': [
        (12, 12, '12 月', True, 'DataWorks 空间、18 个业务库数据源、共用时间维表；财务链路 ODS 32 张同步'),
        (1, 1, '1 月 – 年前', True, '财务离线：DIM 18、DWD 9、两张日终快照；财务对数、关账与重述演练'),
        (2, 3, '2 – 3 月', False, '3.0 其余 DIM 26 / DWD 29 / DWS 32 / ADS 30、调度与质检，待确认清零，一期对数'),
        (4, 4, '4 月', False, '2.0 DDL 补齐、ODS 170 张增量同步、DIM / DWD 新链路并行'),
        (5, 5, '5 月', False, '2.0 DWS / ADS 并行，新旧对数与签认'),
        (6, 6, '6 月', False, '2.0 下游切换（消费清单 187 项）'),
        (7, 8, '7 – 8 月', False, '旧 Hive 表下线；数易BI 与 3.0 其余产品报表接入'),
    ],
    'B': [
        (12, 12, '12 月', True, 'Flink、StarRocks 环境与账号，CDC 连通'),
        (1, 1, '1 月 – 年前', True, '资金流水、订单资金实时作业；11 张维表副本与财务服务表、就绪登记；春节压测与值守'),
        (2, 3, '2 – 3 月', False, '3.0 其余 ODS 49 张同步、其余实时 5 个作业；PDD 首批 ADS 副本；物化视图、对账与监控'),
        (4, 5, '4 – 5 月', False, '2.0 服务副本与视图；回流改造并行'),
        (6, 6, '6 月', False, '2.0 切换值守与回流下线；实时去重改位图'),
        (7, 8, '7 – 8 月', False, 'PDD 二期：数据服务 API、应用接入与计量；完整 PDS；数据开放平台迁移'),
    ],
    'C': [
        (12, 12, '12 月', True, '报表服务方案与测试环境'),
        (1, 1, '1 月 – 年前', True, '报表服务部署：finsql、列定义、关账重述；财务对数与试运行'),
        (2, 3, '2 – 3 月', False, 'PDD 一期：查询引擎、SQL 网关、最小权限 → PDQ 一期：指标查询、受控 SQL'),
        (4, 5, '4 – 5 月', False, 'PDT 指标中心：字典导入、血缘、认证、自定义指标；PDD / PDQ 切到 PDT；AI 写 SQL 内测'),
        (6, 8, '6 – 8 月', False, 'PDT 标签：身份归并、标签计算、位图圈选、人群包'),
    ],
}
ROLE = {'A': '离线', 'B': '实时 + 服务层', 'C': '服务应用'}
DUTY = {
    'A': ('财务离线链路 → 3.0 其余离线', '2.0 改造主力，最后接 BI'),
    'B': ('财务实时与服务层 → 3.0 其余 ODS 与实时、PDD 首批副本', '2.0 服务层与回流 → PDD 二期、完整 PDS'),
    'C': ('财务报表服务 → PDD 一期 + PDQ 一期', 'PDT 指标中心 → 标签与人群圈选'),
}
RISKS = [
    ('交付优先级', '财务报表年前在 3.0 试运行，其余内容同步推进'),
    ('开工时间', '12 月下旬开工，开工时间变动则整体平移'),
    ('3.0 生产数据', '财务报表试运行的前提是 3.0 已有生产数据，否则测试库跑通即算技术完成'),
    ('人力负荷', 'A、C 一期满负荷（12.5 / 12.5 人周），M3 前不接新需求'),
    ('待决策', 'D1 离线同步工具、D2 报表服务归属、D3 3.0 产品报表负责方、D4 技术栈须在 M0 前定'),
    ('高峰期冻结', '元旦、春节、清明、劳动节、端午：假期前 2 个工作日起只值守、不上线'),
    ('排期依据', '49 项任务逐项估人周：计划 93.5 / 可用 99.9，明细见《技术方案与里程碑》'),
]
# 里程碑在时间轴上的位置（%）与样式
DOTS = {'M0': (5.556, 'start'), 'M1': (16.111, ''), 'M2': (21.667, 'fin'), 'M3': (40.0, 'key'), 'M4': (51.111, ''),
        'M5': (59.0, ''), 'M6': (65.5, ''), 'M7': (73.333, ''), 'M8': (95.556, 'end')}
P1 = ('M0', 'M1', 'M2', 'M3')


def esc(s):
    return html.escape(str(s))


def pct(m):
    return MONTHS.index(m) * 100 / len(MONTHS)


def mini(s, e, cls):
    w = 100 / len(MONTHS)
    gl = ''.join(f'<i class="gl" style="left:{w * k:.3f}%"></i>' for k in range(1, len(MONTHS)))
    span = (MONTHS.index(e) - MONTHS.index(s) + 1) * w
    return f'<td class="mini"><div class="mt">{gl}<i class="mb{cls}" style="left:{pct(s):.3f}%;width:{span:.3f}%"></i></div></td>'


def phase(first):
    return '<span class="pill p1">一期</span>' if first else '<span class="pill p2">后续</span>'


def body():
    w = 100 / len(MONTHS)
    ticks = ''.join(f'<i class="tk" style="left:{i * w:.3f}%;width:{w:.3f}%"><span>{m} 月</span></i>' for i, m in enumerate(MONTHS))
    dots = []
    for i, m in enumerate(MILESTONES):
        left, kind = DOTS[m[0]]
        cls = {'fin': 'fin', 'key': 'key'}.get(kind, '') + (' up' if i % 2 == 0 else ' dn')
        cls += {'start': ' start', 'end': ' end'}.get(kind, '')
        dots.append(f'<div class="dot {cls}" style="left:{left:.3f}%"><i></i><div class="lb"><b>{m[0]} {esc(m[1])}</b><span>{m[3]}</span></div></div>')
    ms = []
    for m in MILESTONES:
        cls = 'fin' if m[0] == 'M2' else 'key' if m[0] == 'M3' else ''
        ms.append(f'<tr class="{cls}"><td><b>{m[0]}</b> {esc(m[1])}</td><td class="num">{m[3]}</td><td>{phase(m[0] in P1)}</td><td>{esc(m[4])}</td><td>{esc(m[5])}</td></tr>')
    mh = ''.join(f'<span style="left:{i * w:.3f}%;width:{w:.3f}%">{m}月</span>' for i, m in enumerate(MONTHS))
    grps = []
    for p, rows in ROWS.items():
        trs = []
        for st, en, lab, fin, txt in rows:
            first = MONTHS.index(st) < 4
            tag = '<span class="ftag">财务</span>' if fin else ''
            cls = ' f' if fin else ('' if first else ' m2')
            trs.append(f'<tr><td class="num">{lab}</td><td>{phase(first)}</td><td>{tag}{esc(txt)}</td>{mini(st, en, cls)}</tr>')
        grps.append(f'<div class="grp"><div class="gh"><span class="who">{p}</span><b>{ROLE[p]}</b></div>\n'
                    '<table class="st"><colgroup><col style="width:110px"><col style="width:64px"><col><col style="width:38%"></colgroup>\n'
                    f'<tr><th>时间</th><th>阶段</th><th>工作内容</th><th><div class="mh">{mh}</div></th></tr>{"".join(trs)}</table></div>')
    cards = ''.join(f'<div class="card"><div class="ch"><span class="who">{p}</span><b>{ROLE[p]}</b></div><div class="kv"><span>一期</span>{esc(DUTY[p][0])}</div><div class="kv"><span>后续</span>{esc(DUTY[p][1])}</div></div>' for p in ROLE)
    risks = ''.join(f'<div class="risk"><b>{a}</b><span>{esc(b)}</span></div>' for a, b in RISKS)
    out = [
        '<body>\n<div class="page">',
        '<a href="../index.html" style="color:#174dbf;display:inline-block;margin-bottom:10px">← 项目主页</a>',
        '<h1>里程碑与排期</h1>',
        '<p class="lead">3 人 · AI 辅助开发 · <b>财务报表年前交付 3.0 使用</b> · 核心：数据服务（PDQ + PDD）与 PDT 标签中心</p>',
        '<div class="kpis"><div class="kpi"><span>开工</span><b>12 月</b></div><div class="kpi fin"><span>财务报表投入使用</span><b>年前</b></div><div class="kpi"><span>一期验收</span><b>3 月</b></div><div class="kpi"><span>全部完成</span><b>8 月</b></div><div class="kpi"><span>人员</span><b>3 人</b></div></div>',
        '<h2><i></i>里程碑</h2>',
        f'<div class="box"><div class="tl"><div class="track"><i class="ph1" style="width:{4 * w:.3f}%"></i>{ticks}</div>{"".join(dots)}</div>'
        '<div class="tl-leg"><span><i class="lg1"></i>一期 12 – 3 月</span><span><i class="lg2"></i>后续 4 – 8 月</span><span><i class="lgo"></i>M2 财务报表年前投入使用</span><span><i class="lgk"></i>M3 一期验收</span></div></div>',
        f'<div class="box" style="margin-top:12px"><table><tr><th>节点</th><th>时间</th><th>阶段</th><th>交付</th><th>门禁（不满足不进入下一阶段）</th></tr>{"".join(ms)}</table></div>',
        '<h2><i></i>排期明细</h2>',
        f'<div class="box">{"".join(grps)}</div>',
        '<h2><i></i>分工</h2>',
        f'<div class="cards">{cards}</div>',
        '<h2><i></i>研发方式</h2>',
        '<div class="cards"><div class="card"><div class="ch"><b>人</b></div><p>口径确认、对数签认、上线决策</p></div>'
        '<div class="card"><div class="ch"><b>AI</b></div><p>补全「待确认」字段的 SQL（3.0 离线 86 处、实时 11 处，2.0 183 个字段）；生成 DataWorks 节点、调度与质检配置、对数脚本；编写报表服务、PDD、PDQ、PDT 代码</p></div>'
        '<div class="card"><div class="ch"><b>上线前检查</b></div><p>SQL 语法与输出列校验、数据流三条规则、财务报表回归测试、每层对数报告，全部通过才上线</p></div></div>',
        '<h2><i></i>前提与风险</h2>',
        f'<div class="box"><div class="risks">{risks}</div></div>',
        '</div></body></html>\n',
    ]
    return '\n'.join(out)


def main():
    page = os.path.join(HERE, '05_里程碑与排期.html')
    with open(page, encoding='utf-8') as f:
        head = f.read().split('<body', 1)[0]
    with open(page, 'w', encoding='utf-8') as f:
        f.write(head + body())
    md = os.path.join(HERE, '04_技术方案与里程碑.md')
    with open(md, encoding='utf-8') as f:
        text = f.read()
    block = '<!-- plan:begin（由 build_plan.py 生成，勿手改） -->\n' + md_tables() + '\n<!-- plan:end -->'
    text, n = re.subn(r'<!-- plan:begin.*?<!-- plan:end -->', lambda _: block, text, flags=re.S)
    if n != 1:
        raise SystemExit('04_技术方案与里程碑.md 缺少 plan:begin / plan:end 标记')
    with open(md, 'w', encoding='utf-8') as f:
        f.write(text)
    ld = load()
    for (p, n_), (a, b) in ld.items():
        print(f'{p} {n_}: {a:g} / {b:g}')


if __name__ == '__main__':
    main()
