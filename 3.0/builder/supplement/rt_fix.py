"""实时（Flink）加工逻辑的两类修正。

1. 关联离线明细表 → 改为维表查找（lookup join）
   自动生成时，实时明细关联「票 / 聚合单 / 权益」写成了普通 JOIN 离线 DWD 表并带 travel_date = '${bizdate}'：
   - 流任务里没有 ${bizdate}，这一行要么报错，要么一直停在某一天；
   - 离线表是 T+1，今天新下的订单 / 新出的票在离线表里查不到，实时明细的 SKU、卖家、渠道会大面积为空。
   改为 FOR SYSTEM_TIME AS OF a.proc_time 查业务库只读从库（JDBC 维表，缓存 10 分钟，查不到时重试 3 次 × 2 秒，
   覆盖主从延迟），SPU 再查 SKU 维表。

2. 会变状态的实时明细按「变更日」分区
   实时表只保留今日 + 昨日分区，按创建日分区时：几天前冻结、今天核销解冻的记录要写进已过期的分区，直接丢失；
   今天成功的退款如果是昨天之前发起的，也落不到今天。改为按 update_time 的日期分区（主键含 travel_date），
   当天有变更的记录都在当天分区，取数方再按业务时间（解冻时间 / 退款完成时间 / 支付时间）过滤。
"""
import re

from supplement.flow import sub

# 业务库 JDBC 维表（Flink catalog：pft_order = pft-order 库只读从库）
LKP = "LOOKUP('table'='{al}', 'retry-predicate'='lookup_miss', 'retry-strategy'='fixed_delay', 'fixed-delay'='2s', 'max-attempts'='3')"
NOTE = '业务库只读从库 JDBC 维表，缓存 10 分钟；刚下的单主从延迟查不到时重试'

JOIN_RE = re.compile(
    r"LEFT JOIN dwd\.(dwd_ord_ticket_di|dwd_ord_order_group_di|dwd_ord_entitlement_di) (j\d+)[^\n]*\n"
    r"\s*ON \2\.(\w+) = a\.(\w+)[^\n]*\n"
    r"\s*AND \2\.travel_date = '\$\{bizdate\}'[^\n;]*?(;?)[ \t]*(?:--[^\n]*)?(?=\n|$)")

# 变更日分区（取数方按业务时间过滤）
CHANGE_DAY = ('dwd_fin_frozen_r_di', 'dwd_fin_payment_r_di')

FIXED = []


def _ticket(al, key, end, sel):
    t, s = al + 't', al + 's'
    out = [f"LEFT JOIN pft_order.t_ticket FOR SYSTEM_TIME AS OF a.proc_time AS {t}   -- 票 → 子单号（{NOTE}）",
           f"  ON {t}.ticket_no = a.{key}",
           f"LEFT JOIN pft_order.t_order FOR SYSTEM_TIME AS OF a.proc_time AS {al}   -- 子单：卖家、SKU、单价、游玩日期",
           f"  ON {al}.order_no = {t}.order_no"]
    if f'{al}.spu_id' in sel:
        out += [f"LEFT JOIN dim.dim_prd_sku_zip FOR SYSTEM_TIME AS OF a.proc_time AS {s}   -- SKU 维表取 SPU",
                f"  ON {s}.sku_id = {al}.sku_id"]
    return '\n'.join(out) + end, {f'{al}.spu_id': f'{s}.spu_id', f'{al}.play_date': f"GET_JSON_OBJECT({al}.sale_dims, '$.date')",
                                  f'{al}.unit_price_amt': f'ROUND({al}.unit_price / 100, 6)'}


def _group(al, key, end, sel):
    return (f"LEFT JOIN pft_order.t_order_group FOR SYSTEM_TIME AS OF a.proc_time AS {al}   -- 聚合单：卖家、入口渠道（{NOTE}）\n"
            f"  ON {al}.order_group_no = a.{key}{end}"), {}


def _ent(al, key, end, sel):
    return (f"LEFT JOIN pft_order.t_entitlement FOR SYSTEM_TIME AS OF a.proc_time AS {al}   -- 权益：类型、最大可用次数（{NOTE}）\n"
            f"  ON {al}.entitlement_no = a.{key}{end}"), {f'{al}.max_qty': f"CAST(GET_JSON_OBJECT({al}.entitlement_detail, '$.maxCount') AS INT)"}


MAKE = {'dwd_ord_ticket_di': _ticket, 'dwd_ord_order_group_di': _group, 'dwd_ord_entitlement_di': _ent}


def apply(etl):
    for t, e in etl.items():
        s = e.get('sql') or ''
        if e.get('kind') != 'flink' and not str(e.get('path', '')).startswith('sql/flink'):
            continue
        if "travel_date = '${bizdate}'" not in s:
            continue
        sel = s
        repl = {}
        hints = []

        def one(m):
            tbl, al, fk, key, end = m.groups()
            txt, r = MAKE[tbl](al, key, end, sel)
            repl.update(r)
            hints.append(al + 't' if tbl == 'dwd_ord_ticket_di' else al)
            return txt
        s2 = JOIN_RE.sub(one, s)
        assert "'${bizdate}'" not in s2, (t, '流任务里仍有 ${bizdate}')
        for a, b in repl.items():
            s2 = re.sub(re.escape(a) + r'\b', b, s2)
        if hints:   # 查找重试提示放在 SELECT 关键字后
            s2 = re.sub(r'\bSELECT\b', 'SELECT /*+ ' + ', '.join(LKP.format(al=h) for h in hints) + ' */', s2, count=1)
        e['sql'] = s2
        FIXED.append(t)
    for t in CHANGE_DAY:
        sub(etl, t, "DATE_FORMAT(a.create_time, 'yyyyMMdd')", "DATE_FORMAT(a.update_time, 'yyyyMMdd')")
    return FIXED
