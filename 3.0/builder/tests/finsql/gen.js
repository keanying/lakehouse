// 读 requests.json：[{id, meta, st}] → 用 finsql.js 拼 SQL 并代入参数
const F = require(require('path').join(__dirname, '../../templates/finsql.js'));
const fs = require('fs');
const reqs = JSON.parse(fs.readFileSync(process.argv[2]));
const out = reqs.map(r => {
  try {
    const q = F.build(r.meta, r.st);
    return {id: r.id, sql: F.bind(q.sql, q.params), total: q.total ? F.bind(q.total, q.params) : null};
  } catch (e) { return {id: r.id, err: e.message}; }
});
fs.writeFileSync(process.argv[3], JSON.stringify(out));
