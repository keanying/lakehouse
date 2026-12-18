"""金额精度：和钱相关的字段（金额 / 单价 / 余额 / 授信额度等）统一 DECIMAL(18,6)，保留 6 位小数；ODS 保持业务库原类型（分，BIGINT）。

钱 = 字段名以 _amt 结尾（金额、余额、额度、比率的金额分子分母），或含 price（单价 / 标价 / 结算价 / 均价等），
另有字段名不含 price、实为单价的：分销链每张票每一级的售价 / 结算价、套餐订购价格、客单价。
字典改类型（DDL 随字典生成）；加工逻辑里：DECIMAL(18,2) 一律改为 DECIMAL(18,6)（工程里的 DECIMAL(18,2) 都用于金额），
产出这些列的选择项（可能跨多行）里 ROUND(…, 2) 改为 ROUND(…, 6)——分转元除以 100 后保留 6 位，不在中间层截成分。
比率（DECIMAL(20,6)）、汇率（DECIMAL(12,6)）、时长等非金额小数不动。
"""
import re

PRICE = 'DECIMAL(18,6)'
EXTRA = {('dwd_trf_distribution_settle_di', 'sale_amt'), ('dwd_trf_distribution_settle_di', 'settle_amt'),
         ('dwd_opr_package_subscription_di', 'package_amt')}


def is_price(table, col):
    """和钱相关（名字保留 is_price 供旧调用）"""
    t, c = str(table).split('.')[-1], str(col).lower()
    return c.endswith('_amt') or 'price' in c or c.startswith('per_customer_') or (t, c) in EXTRA


def fix_types(data):
    """字典（字段清单）：非 ODS 的金额 / 价格字段类型改为 DECIMAL(18,6)；返回 {表: {列}}"""
    F = data['字段清单']
    fi = {c: i for i, c in enumerate(F['cols'])}
    out = {}
    for r in F['rows']:
        if 'ODS' in str(r[fi['分层']]) or not str(r[fi['类型']]).upper().startswith('DECIMAL'):
            continue
        if is_price(r[fi['表名（库.表）']], r[fi['字段名']]):
            r[fi['类型']] = PRICE
            out.setdefault(str(r[fi['表名（库.表）']]).split('.')[-1], set()).add(r[fi['字段名']])
    return out


def _round6(lines, a, b):
    """选择项 [a, b] 行内的 ROUND(…, 2) → ROUND(…, 6)：按括号配对找到 ROUND 自己的最后一个参数，只改它（不碰 SUBSTR 等的参数）"""
    code = [l.split('--', 1)[0] for l in lines[a:b + 1]]
    txt = '\n'.join(code)
    edits = []
    for m in re.finditer(r'\bROUND\(', txt, re.I):
        depth, last_comma = 1, None
        for j in range(m.end(), len(txt)):
            ch = txt[j]
            if ch == '(':
                depth += 1
            elif ch == ')':
                depth -= 1
                if depth == 0:
                    if last_comma is not None and txt[last_comma + 1:j].strip() == '2':
                        edits.append((last_comma + 1, j))
                    break
            elif ch == ',' and depth == 1:
                last_comma = j
    for x, y in sorted(edits, reverse=True):
        txt = txt[:x] + ' 6' + txt[y:]
    new = txt.split('\n')
    for k, l in enumerate(new):
        orig = lines[a + k]
        lines[a + k] = l + (orig[len(orig.split('--', 1)[0]):] if '--' in orig else '')


def fix_sql(sql, cols):
    """全文 DECIMAL(18,2) → DECIMAL(18,6)；产出金额列的选择项里 ROUND(…, 2) → ROUND(…, 6)；选择项边界 = 同一括号层级的行尾逗号"""
    if not sql:
        return sql
    lines = [re.sub(r'DECIMAL\(18,\s*2\)', PRICE, l.split('--', 1)[0]) + (l[len(l.split('--', 1)[0]):]) for l in sql.split('\n')]
    if not cols:
        return '\n'.join(lines)
    start, depth, item_depth = 0, 0, 0
    for i, line in enumerate(lines):
        code = re.sub(r"'[^']*'", "''", line.split('--', 1)[0])
        st = code.strip()
        if i == start:
            item_depth = depth
        if re.match(r'(SELECT|FROM|WITH|WHERE|GROUP BY|UNION)\b', st, re.I) or re.match(r'\w+ AS \(\s*$', st):
            start, item_depth = i, depth
        depth += code.count('(') - code.count(')')
        m = re.search(r'\bAS\s+(\w+)\s*,?\s*$', code)
        if m and m.group(1).lower() in cols and depth == item_depth:
            for k in range(start, i + 1):
                if 'DECIMAL(18,2)' in lines[k].split('--', 1)[0]:
                    lines[k] = lines[k].replace('DECIMAL(18,2)', PRICE)
            _round6(lines, start, i)
        if depth <= item_depth and (re.search(r',\s*$', code) or re.search(r'SELECT\s*$|AS \(\s*$', st)):
            start = i + 1
    return '\n'.join(lines)
