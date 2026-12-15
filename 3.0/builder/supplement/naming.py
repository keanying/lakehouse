"""字段按应用属性命名（同名不同义治理，模型检测 M05）。

同一个字段名在不同表里口径不同，取数方容易拿错。按字段所属的应用（报表 / 时间窗口）改名，一个名字只对应一个口径：
- 小时表 ads_ord_verify_flow_hrs 的「当小时」指标原名 *_1h_*，与实时看板 ads_ord_realtime_flow_r_min 的「近 1 小时滑动窗口」同名 → 改为 *_hour_*
- 财务域的本期收 / 退 / 付 / 履约收入 / 成本结算在 fin_report 里按报表前缀命名（adv_receipt_* / adv_payment_* / *_confirm_amt），
  不再与订单域的 pay_amt（支付金额）/ refund_amt（退款金额）/ cost_amt（成本金额）同名
在客户字典加载后、生成加工逻辑前改名，下游（ADS 指标体系、质量规则、加工 SQL）自动沿用新名。
"""
import re

# (表, 原字段名) → 新字段名
RENAME = {
    ('ads_ord_verify_flow_hrs', 'verify_person_1h_qty'): 'verify_person_hour_qty',
    ('ads_ord_verify_flow_hrs', 'verify_fail_1h_qty'): 'verify_fail_hour_qty',
    ('ads_ord_verify_flow_hrs', 'verify_fail_1h_rate'): 'verify_fail_hour_rate',
}


def _sn(x):
    return str(x or '').split('.', 1)[-1]


def apply(data):
    by_t = {}
    for (t, o), n in RENAME.items():
        by_t.setdefault(t, {})[o] = n
    done = 0

    def sub_text(v, m):
        s = str(v)
        for o, n in m.items():
            s = re.sub(r'\b' + o + r'\b', n, s)
        return s
    # 字段清单：按表改字段名，注释 / 加工里出现的旧名一并替换
    for sheet, tcol, fcol in (('字段清单', '表名（库.表）', '字段名'), ('ADS业务指标', 'ADS表', '字段名')):
        S = data.get(sheet)
        if not S:
            continue
        ci = {c: i for i, c in enumerate(S['cols'])}
        if tcol not in ci or fcol not in ci:
            continue
        for r in S['rows']:
            m = by_t.get(_sn(r[ci[tcol]]))
            if not m:
                continue
            for i, v in enumerate(r):
                if isinstance(v, str) and any(o in v for o in m):
                    r[i] = sub_text(v, m)
                    done += i == ci[fcol]
    # 质量规则 / 表清单：该表行里出现的旧名
    for sheet, tcol in (('质量规则', '表'), ('表清单', '表名（库.表）')):
        S = data.get(sheet)
        if not S:
            continue
        ci = {c: i for i, c in enumerate(S['cols'])}
        if tcol not in ci:
            continue
        for r in S['rows']:
            m = by_t.get(_sn(r[ci[tcol]]))
            if m:
                for i, v in enumerate(r):
                    if isinstance(v, str) and any(o in v for o in m):
                        r[i] = sub_text(v, m)
    return done
