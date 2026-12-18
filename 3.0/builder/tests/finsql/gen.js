// 对数测试用的报表服务替身：与线上一样「先跑前置查询 → 结果并入参数 → 再跑主 SQL」，拼装 / 代入 / 并参都走 finsql.js
//   node gen.js build in.json out.json   in = [{id, meta, st}]            → [{id, sql, total, params, prep}] | [{id, err}]
//   node gen.js bind  in.json out.json   in = [{id, params, apply?, sql, total?}]
//        apply = {x: 上一条前置查询, row: 它的第 1 行}：先并入参数（need 且为空 → err），再把 sql / total 代入参数
const F = require(require('path').join(__dirname, '../../templates/finsql.js'));
const fs = require('fs');
const [mode, src, dst] = process.argv.slice(2);
const items = JSON.parse(fs.readFileSync(src));
const out = items.map(r => {
  try {
    if (mode === 'build') { const q = F.build(r.meta, r.st); return {id: r.id, sql: q.sql, total: q.total || null, params: q.params, prep: q.prep}; }
    if (mode !== 'bind') throw new Error('mode = build | bind');
    const p = Object.assign({}, r.params);
    if (r.apply) F.applyPrep(r.apply.x, r.apply.row, p);
    return {id: r.id, params: p, sql: F.bind(r.sql, p), total: r.total ? F.bind(r.total, p) : null};
  } catch (e) { return {id: r.id, err: e.message}; }
});
fs.writeFileSync(dst, JSON.stringify(out));
