#!/usr/bin/env python3
"""从 Excel 生成单文件静态页面 dist/index.html，并输出核对报告 docs/核对报告.md
用法: pip install openpyxl && python3 build.py [Excel路径]
"""
import re
import sys, json, datetime, pathlib

ROOT = pathlib.Path(__file__).parent            # 3.0/builder：构建代码
BASE = ROOT.parent                              # 3.0：input/ → builder/ → dist/、sql/、docs/
DOCS = BASE / 'docs'
DIST = BASE / 'dist'
SHEETS = ['分层汇总', '表清单', '字段清单', '调度工作流', '质量规则', 'DWS口径', 'ADS业务指标', '总线矩阵', '质量体检', '待确认事项']


def cell(c):
    if c is None: return ''
    if isinstance(c, (datetime.date, datetime.datetime)): return c.isoformat()
    return c


def load_sheets(xlsx):
    import openpyxl
    wb = openpyxl.load_workbook(xlsx, data_only=True, read_only=True)
    out = {}
    for name in SHEETS:
        if name not in wb.sheetnames:
            continue
        rows = [[cell(c) for c in r] for r in wb[name].iter_rows(values_only=True)]
        hdr = rows[0]; n = len(hdr)
        while n and hdr[n - 1] == '': n -= 1
        out[name] = {'cols': hdr[:n], 'rows': [r[:n] for r in rows[1:] if any(x != '' for x in r[:n])]}
    return out


def main():
    import checks, ads_model, etl_gen, shutil, source_tables
    xlsx = pathlib.Path(sys.argv[1] if len(sys.argv) > 1 else next((BASE / 'input').glob('*.xlsx')))
    data = load_sheets(xlsx)
    import copy
    raw = copy.deepcopy(data)            # 客户原版（页面「改造前」对照用）
    from supplement import fin_report   # 3.0 财务报表补齐（客户 Excel 不改，生成时追加）
    fin_etl, fin_new = fin_report.apply(data)
    from supplement import naming       # 字段按应用属性命名：同名不同义的字段改名（小时表 *_1h_* → *_hour_*）
    print('  naming: 改名字段', naming.apply(data))
    from supplement import etl_fix
    dict_fixed = etl_fix.fix_dict(data)   # 客户字典里的字段定义错误（编码被标成金额）
    from supplement import grain        # 分层调整：交易汇总粒度阶梯（字典层）+ 同粒度明细合并（生成后）
    grain.add_ladder(data)
    from supplement import precision    # 金额精度：和钱相关字段统一 DECIMAL(18,6)
    precision.fix_types(data)
    res = checks.run(data, DOCS / 'source')
    model = ads_model.build(data, res)
    data2, changed = ads_model.apply_to_dictionary(data, model, res)
    precision.fix_types(data2)            # 指标模型新生成的 ADS 字段（金额 / 均价 / 客单价等）同样按金额精度
    res['mclass'].update(model.pop('mclass_extra', {}))   # 新登记的位图口径
    etl = etl_gen.generate(data2, model)
    D2 = etl_gen.Dict(data2)
    for t, e in fin_etl.items():   # 财务报表新增表用手写加工逻辑，逐行补字段中文注释（与自动生成的表同一套注释规则）；全手写注释的不动
        etl[t] = e if t in fin_report.HAND else {**e, 'sql': etl_gen.annotate(e['sql'], t, D2)}
    # 自动生成里的「待确认」占位字段：按表补齐口径（行级替换 / 补关联 / 整表手写）
    for msg in etl_fix.apply(etl, D2, etl_gen.annotate):
        print('  etl_fix:', msg)
    # 分层调整：订单级汇总补齐状态行的子单属性；同粒度明细合并（加工逻辑组装、读旧表处加类型过滤、全部产物改名）
    grain.patch_ladder(etl)
    grain.merge(etl, D2)
    grain.patch_readers(etl)
    grain.apply_dict(data2, grain.PENDING)
    data2, res, model = grain.rename(data2), grain.rename(res), grain.rename(model)
    etl = {grain.rename(k): grain.rename(v) for k, v in etl.items()}
    fin_new = [grain.rename(t) for t in fin_new]
    fin_report.override(etl, etl_gen.Dict(data2))   # 合并后的资金流水明细换成手写加工逻辑
    from supplement import realtime     # 实时只算今日：分区只留两天、登记离线定版表、物化视图分区存活期
    realtime.apply(data2)
    print('  realtime: 服务表与离线逐字段对齐', realtime.align(data2, etl))
    realtime.mv_ttl(etl)
    from supplement import rt_fix       # 实时：关联离线明细改为业务库维表查找；会变状态的实时明细按变更日分区
    print('  rt_fix: 流任务关联离线表改为维表查找', rt_fix.apply(etl))
    from supplement import flow         # 数据流收敛：无环、只读下层、同层最多一跳（同层只读基础表）
    for msg in flow.apply(etl):
        print('  flow:', msg)
    from supplement import dwd_fix      # 明细层：子单关联聚合单最新版本、支付 / 取消时间按状态事件、敏感字段哈希 / 掩码
    print('  dwd_fix:', dwd_fix.apply(etl))
    dwd_fix.apply_dict(data2)
    flow_rep = flow.lineage(data2, etl)   # 上游表 / 下游表、字段上游按加工逻辑实际读的表重算，并校验无环 / 不回读 / 同层一跳
    print('  flow: 无环、无回读、同层最多一跳；最长链路', flow_rep['depth'], '层；同层引用', flow_rep['same'], '处；字段上游重指', flow_rep['fields'], '个', '；调度补节点', flow_rep['sched_added'])
    from supplement import modelcheck   # 模型检测：循环依赖、链路过长、模型冗余、指标冗余（2.0 同一套）
    print('  模型检测：', modelcheck.attach(res, modelcheck.run(data2)))
    from supplement import fin_page     # 页面「财务报表」：原型 → 交互 → 表怎么出 → 查 ADS 的 SQL
    fin = fin_page.build(data2, etl)
    D2 = etl_gen.Dict(data2)
    from supplement import flinkfix     # Flink 方言：整数除法、Hive 函数、拉链维表只取当前版本
    print('  flinkfix:', flinkfix.apply(etl))
    # 排版：超长行拆成一列一行，再逐行补字段中文注释（只改空白与注释，SQL 不变）
    import sqlfmt
    for t, e in etl.items():
        if e.get('sql') and t not in fin_report.HAND:
            e['sql'] = etl_gen.annotate(sqlfmt.fmt(e['sql']), t, D2)
    # 财务报表链路（报表服务直接查的明细服务表 / 快照及其上游闭包，不含 ODS）：仍没注释的行按结构补注释（读哪张表、关联 / 过滤条件、汇总、占位列等）
    from supplement import sqlcmt
    chain, todo = set(), [t for t in etl if t.startswith(('dwd_fin_merchant_order_fund', 'dwd_fin_fund_flow', 'dws_fin_merchant_unsettled', 'dws_fin_account_balance'))]
    while todo:
        t = todo.pop()
        if t in chain or t.startswith('ods_') or t not in D2.t:
            continue
        chain.add(t)
        todo += [x.strip().split('.')[-1] for x in re.split(r'[、,，]', D2.t[t]['up']) if x.strip()]
    print('  sqlcmt: 财务链路', len(chain), '张表补注释', sqlcmt.apply(etl, sorted(chain - fin_report.HAND), D2), '行')
    pcols = precision.fix_types(data2)        # 改名后的字典：每张表的金额 / 价格列（统一 DECIMAL(18,6)），加工逻辑里的 DECIMAL(18,2)、ROUND(…, 2) 同步改为 6 位
    for t, e in etl.items():
        if not t.startswith('ods_'):          # ODS 保持业务库原类型
            e['sql'] = precision.fix_sql(e.get('sql'), pcols.get(t, set()))
    for t, x in fin_report.sr_dims(data2).items():   # 维表服务副本（StarRocks 建表 + 同步）：挂在 Hive 维表的加工逻辑下一并展示
        etl[t]['sr'] = x
    for t, (ddl, sync, cn) in fin_report.sr_serve(data2).items():   # 明细服务表物理设计（StarRocks 建表）：按最终字典生成
        e = etl[t]
        if e['kind'] == 'starrocks':   # 订单资金明细：建表放在实时任务（②）之前
            i = e['sql'].index('-- ② 实时')
            e['sql'] = e['sql'][:i] + ddl + '\n' + e['sql'][i:]
        elif e['kind'] == 'flink':     # 资金流水：Flink 写入，建表 + T+1 同步单独一个 StarRocks 文件，挂在 Flink 加工逻辑下
            e['sr'] = {'sql': fin_report.hdr(f'dwd.{t}（StarRocks 服务表）', cn,
                                              ['今日由 Flink 实时写入（sql/flink/' + t + '.sql）；历史由离线 T+1 整日覆盖；两种写入同一表结构'],
                                              ['报表服务只查本表；分区裁剪 travel_date，排序键前缀 merchant_tenant_id + report_code']) + '\n' + ddl
                       + '\n-- ② 实时写入：Flink 作业 flink_job_fin_report（sql/flink/' + t + '.sql），StarRocks 连接器按主键写入今日分区\n\n' + sync,
                       'path': f'sql/starrocks/{t}.sql', 'kind': 'starrocks'}
        else:                          # 日终快照：Hive 加工，StarRocks 同名副本（建表 + T+1 同步）挂在 Hive 加工逻辑下，同维表服务副本
            e['sr'] = {'sql': fin_report.hdr(f'{t.split("_")[0]}.{t}（StarRocks 服务副本）', cn,
                                              ['Hive 快照是唯一加工源；本表是 T+1 同步出的只读副本，列与 Hive 同名同义，报表服务只读本表（期初起点）'],
                                              ['报表服务按登记取一个日分区，排序键前缀走索引']) + '\n' + ddl + '\n' + sync,
                       'path': f'sql/starrocks/{t}.sql', 'kind': 'starrocks'}
    tdi ={c: i for i, c in enumerate(data2['待确认事项']['cols'])}
    n0 = max(int(r[tdi['序号']]) for r in data2['待确认事项']['rows'] if str(r[tdi['序号']]).isdigit())
    for k, (cat, q, how, imp) in enumerate(etl_fix.TODO, 1):
        r = [''] * len(tdi)
        for kk, v in (('序号', n0 + k), ('类别', cat), ('问题', q), ('当前处理 / 建议', how), ('影响', imp)):
            r[tdi[kk]] = v
        data2['待确认事项']['rows'].append(r)
    data2['待确认事项'] = grain.rename(data2['待确认事项'])     # 生成阶段追加的待确认事项同样改名
    for t, note in dict_fixed.items():
        changed[t] = (changed[t] + '；' if t in changed else '') + note
    for t in fin_new:
        changed.setdefault(t, '新增表（3.0 财务报表）')
    changed = grain.rename(changed)
    for t, note in grain.CHANGED.items():
        changed[t] = (changed[t] + '；' if t in changed and note not in changed[t] else '') + note
    model.pop('_int')
    sql_root = BASE / 'sql'
    if sql_root.exists():
        shutil.rmtree(sql_root)
    for t, e in etl.items():
        f = BASE / e['path']
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(e['sql'] + '\n', encoding='utf-8')
        if e.get('sr'):
            f = BASE / e['sr']['path']
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text(e['sr']['sql'].strip('\n') + '\n', encoding='utf-8')
    # 字典只有一份现行版：生成时的修正直接进字典，页面不再区分「改造前 / 改造后」（changed 为空 → 不显示改造标识）
    orig = {'changed': {}, '表清单': {'cols': raw['表清单']['cols'], 'rows': []}, 'ADS业务指标': raw['ADS业务指标']}
    for sh in data2.values():   # 备注里的「【改造】」「【新增 · 3.0 财务报表】」标签去掉，只留内容（字典就是现行版，没有改造前后之分）
        for r in sh['rows']:
            for i, v in enumerate(r):
                if isinstance(v, str) and '【' in v:
                    r[i] = re.sub(r'^[；;]\s*', '', re.sub(r'【(改造|新增 · 3\.0 财务报表)】', '', v)).strip()
    cur = checks.run(data2, DOCS / 'source')   # 核对对象 = 现行字典（含全部修正），不再核对初版
    for k in ('findings', 'verify', 'summary'):
        res[k] = cur[k]
    meta = {'xlsx': xlsx.name, 'built': datetime.date.today().isoformat(), 'dict2': xlsx.name, 'dict2Label': '数仓字典（Excel）'}
    js = lambda o: json.dumps(o, ensure_ascii=False, separators=(',', ':')).replace('</', '<\\/')
    tpl = (ROOT / 'templates' / 'template.html').read_text(encoding='utf-8')
    cal = etl_gen.date_calendar()   # 区间解析演示的节假日与 dim_opr_holiday_period_f 同源
    d10 = lambda x: f'{x[:4]}-{x[4:6]}-{x[6:]}'
    hol = {}
    for r in cal['holiday_rows']:
        hol.setdefault(r[1], []).append([r[3], r[2], d10(r[4]), d10(r[5])])
    src = source_tables.build(DOCS / 'source', data2)   # 业务库原始表（ODS 上游）
    html = tpl.replace('__LEGACY__', 'null').replace('__SRC__', js(src)).replace('__HOL__', js(hol)).replace('__DATA__', js(data2)).replace('__ORIG__', js(orig)).replace('__CHECKS__', js(res)).replace('__META__', js(meta)).replace('__ADS__', js(model)).replace('__ETL__', js(etl)).replace('__FIN__', js(fin)).replace('/*__FINSQL__*/', (ROOT / 'templates' / 'finsql.js').read_text(encoding='utf-8'))
    (DIST).mkdir(exist_ok=True)
    (DIST / 'index.html').write_text(html, encoding='utf-8')
    DOCS.mkdir(exist_ok=True)
    (DOCS / '核对报告.md').write_text(checks.to_markdown(res, xlsx.name), encoding='utf-8')
    print('OK ->', DIST / 'index.html', {k: len(v['rows']) for k, v in raw.items()})
    n = ads_model.to_xlsx(model, DIST / 'ADS指标体系.xlsx', xlsx.name)
    out = DIST / xlsx.name   # 现行字典：与 input 同名，内容为全部修正之后的版本
    fcols = ['约束 / 默认值' if c == '加工 / 来源' else c for c in data2['字段清单']['cols']]
    ads_model.dict_xlsx({**data2, '业务库表': {'cols': data2['表清单']['cols'], 'rows': src['tables']},
                         '业务库字段': {'cols': fcols, 'rows': src['fields']}}, {}, out, plain=True)
    print('业务库表：', len(src['tables']), '张，', len(src['fields']), '个字段')
    print('字典 ->', out.name)
    import collections
    tot = collections.Counter()
    for e in etl.values():
        tot.update(e['stats'])
    print('加工逻辑：', len(etl), '张表 ->', sql_root, dict(tot))
    print('核对：', res['summary'])
    print('ADS 指标体系：', model['summary'], '业务指标行', n, '字段冲突', len(model['problems']), '口径与上游不符', len(model['suspect']))
    for x in model['suspect']:
        print('   口径与上游不符', x)


if __name__ == '__main__':
    sys.path.insert(0, str(ROOT))
    main()
