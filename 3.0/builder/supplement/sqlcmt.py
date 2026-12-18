"""财务报表链路的加工逻辑：没有注释的行补注释（逻辑加注释，2026-12）。

在 etl_gen.annotate（字段中文名）之后执行，只给仍没有注释的行补：
- FROM / JOIN：读哪张表（中文名）、内关联 / 左关联的含义；读上一步 CTE 时写明
- WHERE / AND：分区裁剪（当日 / 近 N 天 / 今日窗口）、关联条件、过滤条件
- GROUP BY / HAVING / UNION / ORDER BY / 定时任务 / 动态覆盖等结构行
- SELECT 列表里的裸列（一行一列或一行多列）：按全字典同名字段的中文名
- 多分支 UNION 里补 0 / 补空的占位值：写明「本段不产出该列」
函数参数跨行时，续行属于上一行的表达式，由表达式所在行的注释说明，不重复加。
"""
import re

CTE = {
    'tk0': '票明细按票号取最新一版', 'tk': '票 + 聚合单内分摊权重', 'pay0': '支付记录按支付单号取最新一版', 'pay': '支付记录落到票',
    'side': '本方 × 票 的收侧 / 付侧支付信息', 'dims': '订单维度', 'ref': '当日成功退款落到票', 'ev': '当日资金动作', 'verify': '当日核销解冻',
    'rows_': '资金动作汇总（含核销 / 支付即结算）', 'd': '当日期间值与余额变动', 'dd': '要输出的日期', 'y': '余额起点 / 期初', 'u': '各部分对齐后合并',
    'res': '结果（列名与离线一致）', 'o': '订单报表各列', 'b': '余额报表各列', 'k': '当天出现过的商户', 'f': '本方账户流水', 'm': '流水 + 冻结事件',
    'hit': '命中的归属规则（取最具体一条）', 'pin': '入账流水的付款方', 'pout': '出账流水的收款方', 'bd': '商户账户行的报表归属', 'ff': '全部账户流水',
    'today': '当日变动', 'prev': '昨日在途快照', 'p': '按报表展开的期间值', 'c': '日终在途余额', 'base': '取数', 'x': '落时间桶',
    'r': '汇总结果', 'fe': '冻结记录', 'fund_flow_rn': '流水去重编号', 'fund_flow_latest': '流水最新一版', 'account_dim': '账户维度', 'all_src': '各来源合并',
    't': '在途票', 'g': '明细汇成一行', 'q': '内层结果', 'st': '收款当天的结算时点配置', 'sn': '最新结算时点配置', 'rt': '退款票',
}
GLOSS = {
    'amt': '金额（分摊到票后）', 'side': '本方这一侧：IN 收款 / OUT 付款', 'paid_dt': '首次支付成功日', 'w': '分摊权重', 'chg_amt': '余额当日变动',
    'in_pay_time': '收侧支付时间', 'out_pay_time': '付侧支付时间', 'in_amt': '本期收 / 本期付', 'out_amt': '本期退 / 本期退回', 'trans_amt': '转实收 / 转实付',
    'confirm_amt': '确认收入 / 确认成本', 'close_amt': '日终余额', 'party_type': '对方类型', 'paid_flag': '是否已支付', 'refund_w': '退款分摊权重',
    'frozen_event_type': '冻结事件（解冻流水）', 'direction_type': '方向（相对本方商户）', 'rn': '去重序号（1 = 最新）', 'pay_status': '支付状态',
}
PAY_METHOD = {'BALANCE': '余额', 'WECHAT': '微信', 'ALIPAY': '支付宝', 'CREDIT': '授信', 'OFFLINE': '线下', 'ZERO_FEE': '0 元单'}
KW = ('SELECT', 'FROM', 'WHERE', 'AND', 'OR', 'ON', 'JOIN', 'LEFT', 'RIGHT', 'FULL', 'INNER', 'CROSS', 'GROUP', 'ORDER', 'HAVING', 'UNION', 'LIMIT', 'WITH',
      'INSERT', 'SUBMIT', 'SCHEDULE', 'PROPERTIES', 'AS', 'SET', 'CASE', 'WHEN', 'THEN', 'ELSE', 'END', 'LATERAL')


def _cut(line):
    q = False
    for i in range(len(line) - 1):
        c = line[i]
        if c == "'":
            q = not q
        elif not q and c == '-' and line[i + 1] == '-':
            return line[:i].rstrip(), line[i:]
    return line.rstrip(), ''


def _tbl(name, D):
    n = name.split('.')[-1]
    cn = D.t.get(n, {}).get('cn', '')
    ext = 'Hive 外表' if name.startswith('hive_catalog.') else ''
    if cn:
        return f'{ext}「{cn}」'
    if n in CTE:
        return f'上一步 {n}（{CTE[n]}）'
    if '.' not in name:
        return f'上一步 {n}'
    return f'{ext}{n}'


def _where(c):
    rs = [r for r in (_where1(x) for x in re.split(r'\s+AND\s+', c)) if r]
    rs = [r for r in dict.fromkeys(rs) if r != '过滤条件'] or ['过滤条件']
    return '；'.join(rs)


def _where1(c):
    s = re.sub(r'^(WHERE|AND|OR|ON)\s+', '', c.strip(), flags=re.I)
    s0 = c.strip()
    if re.search(r"orig_travel_date < .*INTERVAL 10 MINUTE", s):
        return '原业务日期早于本次重算窗口 = 之前已记过账（窗口内的行正在重算，不算）'
    if re.search(r"INTERVAL 10 MINUTE", s):
        return '只处理今日（零点后 10 分钟内含昨日收尾）'
    m = re.search(r'INTERVAL (\d+) DAY', s) or re.search(r"TO_DATE\('\$\{bizdate\}', 'yyyyMMdd'\), (\d+)\)", s)
    if 'travel_date >=' in s and m:
        return '分区裁剪：只扫昨日 + 今日' if m.group(1) == '1' else f'分区裁剪：只扫近 {m.group(1)} 天'
    if re.search(r"travel_date = '\$\{bizdate\}'", s):
        return '只取当日分区'
    if re.search(r"travel_date = DATE_FORMAT\(DATE_SUB\(TO_DATE\('\$\{bizdate\}'", s):
        return '只取昨日分区'
    if "travel_date <= '${bizdate}'" in s:
        return '累计口径：截至统计日的全部分区'
    if re.search(r'\b\w+\.\w+ = \w+\.\w+', s) and not re.search(r"'", s):
        return '关联条件'
    if re.search(r'\bIS NOT NULL\b', s):
        return '只取有值的行'
    if re.search(r'\bIS NULL\b', s):
        return '只取该列为空的行（前面的关联没匹配上 / 尚无值）'
    if s0.upper().startswith('ON ') and "'" in s:
        return '关联条件（含筛选）'
    if re.search(r'NOT IN \(SELECT', s, re.I):
        return '排除子查询里已有的键'
    if re.search(r'IN \(SELECT', s, re.I):
        return '只取子查询里出现的键'
    if re.search(r'\brn = 1\b', s):
        return '每个键只留最新一版'
    if re.search(r'_status\b', s):
        return '按状态过滤'
    if re.search(r'report_code', s):
        return '按报表归属过滤'
    return '过滤条件'


def _nm(n, gcm):
    return GLOSS.get(n) or gcm.get(n) or n


def _cols(c, gcm):
    body = re.sub(r'/\*.*?\*/', '', c)
    body = re.sub(r'^\s*(SELECT( DISTINCT)?\s+)', '', body).rstrip(',').strip()
    parts = [p.strip() for p in body.split(',') if p.strip()]
    if not parts:
        return None
    names = []
    for p in parts:
        m = re.fullmatch(r'(?:\w+\.)?(\w+|\*)(?:\s+AS\s+(\w+))?', p)
        if not m:
            return None
        n = m.group(2) or m.group(1)
        names.append('全部列' if n == '*' else _nm(n, gcm))
    return '、'.join(dict.fromkeys(names))


def enrich(sql, t, D, gcm):
    if not sql:
        return sql
    out, stack = [], []          # 括号栈：'s' 结构（CTE / 子查询 / 列清单），'e' 表达式
    union_pad = False
    for line in sql.split('\n'):
        code, cm = _cut(line)
        st = code.strip()
        depth_e = sum(1 for x in stack if x == 'e')
        new = ''
        if st and not cm and not st.startswith('/*'):
            u = st.upper()
            if depth_e > 0 and not re.match(r'(AND|OR|WHERE)\b', u):
                pass                                                   # 表达式续行：由表达式所在行说明
            elif u in ('SELECT', 'SELECT DISTINCT'):
                pass                                                   # 单独一行的 SELECT：列由下面各行说明
            elif re.match(r'(?:LEFT |RIGHT |FULL |INNER |CROSS )?(?:OUTER )?JOIN\b', u):
                m = re.search(r'JOIN\s*(\(?)\s*([\w.]+)?', st)
                kind = '全关联：两边没匹配上都保留' if u.startswith('FULL') else '左关联：没匹配上也保留' if u.startswith('LEFT') else '交叉展开' if u.startswith('CROSS') else '内关联：只保留匹配上的'
                if m and m.group(1) == '(':
                    new = f'关联子查询（{kind}）'
                elif m:
                    new = f'关联{_tbl(m.group(2), D)}（{kind}）'
            elif u.startswith('FROM '):
                m = re.match(r'FROM\s+(\(?)\s*([\w.]+)?', st)
                if m and m.group(1) == '(':
                    new = '读子查询结果'
                elif m and m.group(2) and m.group(2).upper() == 'VALUES':
                    new = '内嵌数据行（逐行列出）'
                elif m and m.group(2):
                    w = re.search(r'\bWHERE\b(.*)', st)
                    new = '读' + _tbl(m.group(2), D) + ('；' + _where(w.group(1).strip()) if w else '')
            elif re.match(r'(WHERE|AND|OR|ON)\b', u):
                new = _where(st)
            elif u.startswith('GROUP BY'):
                new = '按粒度键汇总'
            elif u.startswith('HAVING'):
                new = '去掉各列全为 0 的组合'
            elif u.startswith('ORDER BY'):
                new = '排序'
            elif u in ('UNION ALL', 'UNION') or u.startswith('UNION ALL SELECT') or u.startswith('UNION SELECT'):
                new = '上下两段按列对齐合并' + ('' if 'ALL' in u else '（去重）')
            elif u.startswith('SUBMIT TASK'):
                new = 'StarRocks 定时任务（实时服务表重算）'
            elif u.startswith('SCHEDULE EVERY'):
                new = '每分钟执行一次'
            elif u == 'AS':
                new = '任务内容'
            elif u.startswith('INSERT OVERWRITE') or u.startswith('INSERT INTO'):
                new = '写入目标表（列清单与离线表一致）' if st.endswith('(') else '写入目标表'
            elif u.startswith('SET DYNAMIC_OVERWRITE'):
                new = '动态覆盖：只替换结果涉及的日分区'
            elif re.fullmatch(r'(\w+) AS \(', st):
                n = st.split()[0]
                new = CTE.get(n, '中间结果') if n not in ('res',) else CTE['res']
            elif re.fullmatch(r'WITH (\w+) AS \(', st):
                n = st.split()[1]
                new = CTE.get(n, '中间结果')
            elif re.fullmatch(r"(?:0|NULL|CAST\((?:0|NULL) AS [\w(),]+\)|'[^']*'|0\.0+),?", st):
                new = '本段不产出该列：补 0 / 补空对齐' if st.rstrip(',') in ('0', 'NULL') or st.startswith('CAST(') else '本段固定取值'
            elif re.match(r'SELECT\s+/\*\+\s*BROADCAST', u):
                new = 'BROADCAST 提示：小表广播到各节点，避免大表 shuffle'
            elif re.match(r"SELECT\s+'(\w+)'", st):
                lit = re.match(r"SELECT\s+'(\w+)'", st).group(1)
                fm = re.search(r'\bFROM\s+([\w.]+)', st)
                new = f'本段来源 = {lit}：各列按 UNION 列顺序对齐' + ('；读' + _tbl(fm.group(1), D) if fm else '')
            elif re.match(r'\)\s*\w*\s+WHERE\b', st):
                new = '子查询结果再过滤：' + _where(re.search(r'WHERE\b(.*)', st).group(1).strip())
            elif re.match(r'(SELECT\s+\*|\w+\.\*)', st) and not re.search(r'\bFROM\b', st):
                new = '取全部列'
            elif re.fullmatch(r"\('(\w+)'\)(?: AS \w+\(\w+\))?,?", st):
                v = re.match(r"\('(\w+)'\)", st).group(1)
                new = '枚举值：' + PAY_METHOD.get(v, v)
            elif re.search(r'\bFROM VALUES\b', u):
                new = '固定枚举清单（逐行列出）'
            elif re.search(r'\bFROM\s+([\w.]+)', st) and not re.match(r'\)', st):
                m = re.search(r'\bFROM\s+([\w.]+)', st)
                w = re.search(r'\bWHERE\b(.*)', st)
                new = '读' + _tbl(m.group(1), D) + ('；' + _where(w.group(1).strip()) if w else '')
            elif re.search(r'\bAS (\w+),?$', st):
                new = _nm(re.search(r'\bAS (\w+),?$', st).group(1), gcm)
            else:
                c = _cols(st, gcm)
                if c:
                    new = c
            if not new and re.match(r'SELECT\b', u) and st.endswith(','):
                c = _cols(st, gcm)
                new = c or ''
        # 括号栈
        q = False
        i = 0
        while i < len(code):
            ch = code[i]
            if ch == "'":
                q = not q
            elif not q and ch == '(':
                before = code[:i].rstrip().upper()
                structural = (before.endswith(' AS') or before.endswith('FROM') or before.endswith('JOIN') or before.endswith(' IN') and code[i + 1:].lstrip().upper().startswith('SELECT')
                              or before.endswith('WITH') or before == '' and not stack or re.search(r'INSERT (OVERWRITE|INTO) [\w.]+$', before) or before.endswith('UNION ALL')
                              or code[i + 1:].lstrip().upper().startswith(('SELECT', 'WITH')))
                stack.append('s' if structural else 'e')
            elif not q and ch == ')':
                if stack:
                    stack.pop()
            i += 1
        out.append(code + '   -- ' + new if new else line)
    return '\n'.join(out)


def apply(etl, tables, D):
    """只处理财务报表链路上的表；返回补了注释的行数"""
    gcm = getattr(D, '_gcm', {})
    n = 0
    for t in tables:
        e = etl.get(t)
        if not e or not e.get('sql'):
            continue
        before = sum(1 for l in e['sql'].split('\n') if '--' in l)
        e['sql'] = enrich(e['sql'], t, D, gcm)
        n += sum(1 for l in e['sql'].split('\n') if '--' in l) - before
    return n
