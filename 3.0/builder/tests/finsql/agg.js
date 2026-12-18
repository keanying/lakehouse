// 读 [{id, meta, st, rows}]（汇总明细 SQL 的执行结果）→ 用 finsql.js 的 subtotals()（前端汇总参考实现）补小计 / 合计
const F = require(require('path').join(__dirname, '../../templates/finsql.js'));
const fs = require('fs');
const out = {};
for (const r of JSON.parse(fs.readFileSync(process.argv[2]))) out[r.id] = F.subtotals(r.meta, r.st, r.rows);
fs.writeFileSync(process.argv[3], JSON.stringify(out));
