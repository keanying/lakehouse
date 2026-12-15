// 报表列定义 → 列（finsql.colsFrom）的校验：列编码会作为字段名拼进 SQL，定义不合法时整张报表拒绝出数
//   node cols_test.js   → 打印 cols ok
const F = require('../../templates/finsql.js');
const assert = require('assert');
const R = (column_code, column_type, measure_code, column_name, sort_no, report_code = 'ADV_RECEIPT', direction_type = '') => ({report_code, column_code, column_name, column_type, measure_code, sort_no, direction_type});
const ok = [R('adv_receipt_close_amt', 'CLOSE', '', '期末预收', 5), R('adv_receipt_open_amt', 'OPEN', '', '期初预收', 1),
  R('adv_receipt_net_amt', 'PERIOD', 'REFUND', '本期净收', 2), R('adv_receipt_net_amt', 'PERIOD', 'RECEIVE', '本期净收', 2)];
const c = F.colsFrom(ok);
assert.deepStrictEqual(c.map(x => [x.n, x.kind, x.mc]), [['adv_receipt_open_amt', 'open', []], ['adv_receipt_net_amt', 'sum', ['REFUND', 'RECEIVE']], ['adv_receipt_close_amt', 'close', []]]);   // 按顺序；一列多个编码
const bad = (rows, re) => assert.throws(() => F.colsFrom(rows), re);
bad([], /未配置列/);
bad([R("x_amt) AS y, (SELECT 1", 'PERIOD', 'RECEIVE', 'x', 1)], /不合法/);                    // 字段名注入
bad([R('open_amt', 'OPEN', '', '期初', 1)], /不合法/);                                          // 与拼装内部列名冲突
bad([R('a_amt', 'PERIOD', "RECEIVE') OR ('1", 'a', 1)], /不合法/);                              // 编码注入
bad([R('a_amt', 'SUM', 'RECEIVE', 'a', 1)], /不合法/);                                          // 列类型不在枚举
bad([R('a_amt', 'PERIOD', '', 'a', 1)], /期间列 \/ 其中项须有归属列编码/);
bad([R('a_amt', 'OPEN', 'RECEIVE', 'a', 1)], /期初 \/ 期末不带/);
bad([R('a_amt', 'PERIOD', 'RECEIVE', 'a', 1), R('b_amt', 'PERIOD', 'RECEIVE', 'b', 2)], /重复计数/);   // 一个编码挂两列
bad([R('a_amt', 'PERIOD', 'RECEIVE', 'a', 1), R('a_amt', 'PERIOD', 'REFUND', '另一个名字', 1)], /不一致/);
assert.ok(F.colsFrom([R('a_amt', 'PERIOD', 'CONFIRM', 'a', 1, 'REVENUE'), R('b_amt', 'PERIOD', 'CONFIRM', 'b', 1, 'COST')]).length === 2);   // 不同报表可用同一编码
// 资金报表：方向 IN / OUT、* = 全部流水、其中项 ITEM（拆分，不参与重复计数校验）
const B = (n, t, m, l, o, d) => R(n, t, m, l, o, 'BALANCE', d);
const bc = F.colsFrom([B('in_amt', 'PERIOD', '*', '流入', 2, 'IN'), B('out_amt', 'PERIOD', '*', '流出', 3, 'OUT'), B('open_x', 'OPEN', '', '期初', 1, ''),
  B('rc_amt', 'ITEM', 'RECHARGE', '其中充值', 5, 'IN')]);
assert.deepStrictEqual(bc.map(x => [x.n, x.kind, x.dir, x.mc]), [['open_x', 'open', '', []], ['in_amt', 'sum', 'IN', ['*']], ['out_amt', 'sum', 'OUT', ['*']], ['rc_amt', 'item', 'IN', ['RECHARGE']]]);
bad([B('in_amt', 'PERIOD', '*', '流入', 2, 'IN'), B('x_amt', 'PERIOD', 'RECHARGE', '充值', 3, 'IN')], /重复计数/);    // * 已含全部流入
bad([B('in_amt', 'PERIOD', '*', '流入', 2, 'IN'), B('x_amt', 'PERIOD', 'RECHARGE', '充值', 3, '')], /重复计数/);      // 不分方向的列与 * 流入重叠
bad([B('in_amt', 'PERIOD', '*', '流入', 2, 'IN'), B('in_amt', 'PERIOD', 'RECHARGE', '流入', 2, 'IN')], /\* 与具体编码混用/);
bad([B('in_amt', 'PERIOD', '*', '流入', 2, 'SIDE')], /不合法/);                                    // 方向不在枚举
bad([B('o_amt', 'OPEN', '', '期初', 1, 'IN')], /期初 \/ 期末不带/);                                // 时点列不带方向
bad([B('in_amt', 'PERIOD', '*', '流入', 2, 'IN'), B('in_amt', 'PERIOD', '*', '流入', 2, 'OUT')], /不一致/);
assert.throws(() => F.colQuery(["ADV_RECEIPT' OR '1"]), /不合法/);
assert.ok(/report_code IN \('REVENUE', 'COST'\) AND column_status = 'ACTIVE'/.test(F.colQuery(['REVENUE', 'COST']).replace(/\s+/g, ' ')));
console.log('cols ok');
