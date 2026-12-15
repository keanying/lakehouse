/* FINSQL · 财务报表查询动态拼装（报表服务按界面状态现场拼 SQL；页面「查询 SQL」与对数测试共用这一份）
 * build(meta, st) → {sql, total?, params}
 *   meta：报表元数据（构建时由 fin_page.py 生成：类型、报表编码、可用维度、列、ADS / 明细表）
 *   st：界面状态
 *     view    'sum' 汇总 | 'count' 行数预估 | 'detail' 明细页 | 'drill' 点金额下钻 | 'snap' 点期初 / 期末下钻
 *     dims    已选维度，按界面顺序（拖动排序即改顺序）；'date' 表示日期；顺序决定 ROLLUP 层次与小计位置（4.5）
 *     grain   'day' | 'month'；d1 / d2 统计周期 yyyyMMdd；单日时日期降为筛选条件、不占维度层（4.5 日期特例）
 *     filters 明细页筛选：{维度ID: 值, fee_type, kw, dir, account_no, fee_item_type, cp_type, cp_id}
 *     drill   {col: 被点的列, row: null（合计行）| {维度ID: 值, date: 该行时间桶}}，小计行只带上层维度
 *     page / size 明细分页
 * 规则：期间值桶内相加；期初 / 期末是时点值，只取桶首日前一天 / 桶末日的日终余额，任何层级都不跨天相加（5.7）
 */
(function (root) {
  'use strict';
  // 时间桶：粒度在拼装时已知，直接拼最简表达式（按日 = 当天；按月 = 当月 1 号，与周期首日取大），不在每行上做日期函数
  const BKT = (x, g) => g === 'month' ? `GREATEST(CONCAT(LEFT(${x}, 6), '01'), :d1)` : x;
  const MEND = "DAYOFMONTH(DATE_ADD(STR_TO_DATE(travel_date, '%Y%m%d'), INTERVAL 1 DAY)) = 1";   // 当天是月末
  const NXT = "DATE_FORMAT(DATE_ADD(STR_TO_DATE(travel_date, '%Y%m%d'), INTERVAL 1 DAY), '%Y%m%d')";
  // 只查服务表（*_rt）：今日分区实时每分钟重算，历史分区由离线 T+1 同步覆盖，两表结构一致，不再按水位分段拼接
  const seg = (off, rt, cols, where) => `    SELECT ${cols}\n    FROM ${rt || off}   -- 服务表：今日实时 + 历史 T+1 覆盖\n    WHERE ${where}`;
  const J = (a, s) => a.join(s === undefined ? ', ' : s);
  const IND = (t, n) => t.split('\n').map(l => ' '.repeat(n) + l).join('\n');
  const NL = ',\n       ';

  /* ---------- 日期 ---------- */
  const toD = s => new Date(Date.UTC(+s.slice(0, 4), +s.slice(4, 6) - 1, +s.slice(6, 8)));
  const fromD = d => d.toISOString().slice(0, 10).replace(/-/g, '');
  const addDays = (s, n) => { const d = toD(s); d.setUTCDate(d.getUTCDate() + n); return fromD(d); };
  function bucket(s, st) {            // 该行时间桶的 [首日, 末日]，与统计周期取交集
    let a = s, b = s;
    if (st.grain === 'month') {
      const d = toD(s);
      a = fromD(new Date(Date.UTC(d.getUTCFullYear(), d.getUTCMonth(), 1)));
      b = fromD(new Date(Date.UTC(d.getUTCFullYear(), d.getUTCMonth() + 1, 0)));
    }
    return [a < st.d1 ? st.d1 : a, b > st.d2 ? st.d2 : b];
  }
  const useDate = st => st.dims.includes('date') && st.d1 !== st.d2;

  /* ---------- 维度 ---------- */
  // 枚举码 → 中文（报表服务显示用）；未列出的编码原样显示，不留空
  const ENUM = {
    channel_type: [`WHEN {c} LIKE 'MP%' THEN '小程序' WHEN {c} = 'OFFLINE' THEN '窗口' WHEN {c} = 'H5' THEN 'H5' WHEN {c} LIKE 'API%' THEN 'OTA' WHEN {c} LIKE 'PC%' THEN '后台代下'`,
      '下单渠道：MP* 小程序 / OFFLINE 窗口 / H5 / API* OTA / PC* 后台代下；待确认：以业务库渠道枚举为准，未列出的编码原样显示'],
    receive_pay_method_type: [null, '收款支付方式：BALANCE 余额 / WECHAT 微信 / ALIPAY 支付宝 / CREDIT 授信 / OFFLINE 线下 / ZERO_FEE 0 元单；其他编码原样显示'],
    pay_pay_method_type: [null, '付款支付方式：同收款支付方式枚举；其他编码原样显示'],
    sale_point_code: [`WHEN {c} = 'UNSET' THEN '未区分站点'`, "售票站点：待确认——业务库订单暂无站点字段，ETL 统一记 UNSET，显示「未区分站点」"],
  };
  const PAYM = `WHEN {c} = 'BALANCE' THEN '余额' WHEN {c} = 'WECHAT' THEN '微信' WHEN {c} = 'ALIPAY' THEN '支付宝' WHEN {c} = 'CREDIT' THEN '授信' WHEN {c} = 'OFFLINE' THEN '线下' WHEN {c} = 'ZERO_FEE' THEN '0 元单'`;
  /* 维度 ID → 名称。汇总后再关联（名称不参与分组）；维表先在 CTE 里裁剪：只取当前版本分区、只取本次结果里出现的 ID，
   * 过滤条件写在 CTE 的 WHERE 里（分区裁剪 + 运行时过滤下推），ON 里只留等值键。
   * idsFrom：取 ID 的结果集（预聚合 / 明细汇总结果，行数远小于 ADS）；nk：ROLLUP 键个数（> 0 时小计 / 合计行显示「小计」「合计」） */
  function names(meta, dims, src, idsFrom, nk) {
    const sel = [], js = [], ctes = [];
    dims.forEach((c, i) => {
      const d = meta.dimInfo[c] || {n: c}, col = `${src}.${c}`;
      let e, why;
      if (d.nm) {
        const [t, k, n] = d.nm, al = 'n' + i;
        ctes.push(`${al} AS (   -- ${d.n}名称：维表只取当前版本（:dim_dt 分区、end_date = 9999-12-31），且只取本次结果里出现的 ID
    SELECT ${k}, ${n}
    FROM ${t}
    WHERE travel_date = :dim_dt AND end_date = '9999-12-31'
      AND ${k} IN (SELECT ${c} FROM ${idsFrom})
)`);
        js.push(`LEFT JOIN ${al} ON ${al}.${k} = ${col}   -- ${d.n}名称（维表已在 CTE 里裁剪）`);
        e = `COALESCE(${d.zero ? `IF(${col} = 0, '${d.zero}', NULL), ` : ''}${al}.${n}, IF(${col} IS NULL, '—', CONCAT(CAST(${col} AS STRING), '（维表未匹配）')))`;
        why = `${d.n}：维表名称${d.zero ? `；ID = 0 显示「${d.zero}」` : ''}；无值显示「—」（4.5）；维表里找不到的 ID 原样显示并标「维表未匹配」`;
      } else {
        const [w, note] = ENUM[c] || [null, null];
        const ws = (w || (/pay_method_type$/.test(c) ? PAYM : '')).replace(/\{c\}/g, col);
        e = ws ? `CASE WHEN ${col} IS NULL THEN '—' ${ws} ELSE CAST(${col} AS STRING) END` : `COALESCE(CAST(${col} AS STRING), '—')`;
        why = (note || `${d.n}：原值`) + '；无值显示「—」（4.5）';
      }
      if (nk) e = `IF(${src}.g_${c} = 1, IF(${src}.lvl = ${2 ** nk - 1}, '合计', '小计'), ${e})`, why = '小计 / 合计行显示「小计」「合计」；' + why;
      sel.push(`${e} AS ${c}_name   -- ${why}`);
    });
    return [sel, js, ctes];
  }
  // ③ 预聚合：ROLLUP 会把每行输入复制 n + 1 份（StarRocks REPEAT / Spark Expand），先按「所选维度 + 时间桶」聚合到最细一层，再 ROLLUP
  function preagg(keys, extra, sums, from) {
    const g = keys.concat(extra);
    return `a AS (   -- ③ 先按所选维度 + 时间桶预聚合（ROLLUP 的输入从 ADS 行数降到组合数）\n    SELECT ${J(g.concat(sums.map(c => `SUM(${c}) AS ${c}`)))}\n    FROM ${from}\n    GROUP BY ${J(g)}\n)`;
  }
  const MAXROWS = 5000;   // 汇总结果兜底上限：行数预估 > 1000 时界面已提示减少维度（4.5），这里防止误选导致全量排序 / 回传
  function plan(meta, st) {           // 维度顺序 → ROLLUP 键
    const U = useDate(st);
    const allowed = new Set(meta.dims);
    st.dims.forEach(d => { if (d !== 'date' && !allowed.has(d)) throw new Error(`维度 ${d} 不在 ${meta.name} 的可用维度内（4.3）`); });
    const dims = st.dims.filter(d => d !== 'date');
    const keys = st.dims.filter(d => d !== 'date' || U).map(d => d === 'date' ? 'bkt' : d);
    const M = st.grain === 'month';
    return {U, B: U ? x => BKT(x, st.grain) : () => ':d1', dims, keys,
      endC: U ? (M ? `(travel_date = :d2 OR ${MEND})` : '') : 'travel_date = :d2',               // 桶末日：取期末
      startC: U ? (M ? `(travel_date = :d0 OR ${MEND}) AND travel_date < :d2` : 'travel_date < :d2') : 'travel_date = :d0'};   // 次日是桶首日：取期初

  }
  // 逗号要放在行尾注释之前，否则「-- 说明」会把逗号注释掉
  const JC = (a, ind) => a.map((x, i) => {
    if (i === a.length - 1) return x;
    const k = x.lastIndexOf('   -- ');
    return k >= 0 && !x.slice(k).includes('\n') ? x.slice(0, k) + ',' + x.slice(k) : x + ',';
  }).join('\n' + ind);
  const JCall = (a, ind) => a.map(x => { const k = x.lastIndexOf('   -- '); return k >= 0 && !x.slice(k).includes('\n') ? x.slice(0, k) + ',' + x.slice(k) : x + ','; }).join('\n' + ind);   // 每项都带逗号（后面还有列）
  function rollup(keys, metrics, from) {   // 每层小计 + 合计；小计排在组末（4.5 小计跟随）
    const ind = '           ';
    if (!keys.length) return `    SELECT ${JC(metrics.concat(['0 AS lvl']), ind)}\n    FROM ${from}`;
    return `    SELECT ${JC([J(keys)].concat(metrics, keys.map(k => `GROUPING(${k}) AS g_${k}`), [`GROUPING_ID(${J(keys)}) AS lvl   -- 0 = 明细行；全为 1 = 合计`]), ind)}\n` +
      `    FROM ${from}\n    GROUP BY ROLLUP(${J(keys)})`;
  }
  const orderBy = (keys, a) => keys.length ? `ORDER BY ${J(keys.map(k => `${a}.g_${k}, ${a}.${k}`))}` : '';
  const head = (meta, st, what) => /明细页|清单/.test(what) ? `-- ${meta.name} · ${what}｜${st.d1} ~ ${st.d2}` : `-- ${meta.name} · ${what}｜维度：${st.dims.map(d => d === 'date' ? '日期' : meta.dimInfo[d].n).join(' › ') || '无'}` +
    `｜${st.grain === 'month' ? '按月' : '按日'}｜${st.d1} ~ ${st.d2}${st.dims.includes('date') && st.d1 === st.d2 ? '（单日：日期降为筛选条件）' : ''}`;
  const params = st => ({mid: st.mid, d1: st.d1, d2: st.d2, grain: st.grain,
    dim_dt: st.dimDt || st.fixed,          // 维表最新分区（拉链表当前版本所在分区，正常为昨天）
    d0: addDays(st.d1, -1),                 // 周期首日前一天（取期初）；服务端算好再传，分区裁剪只认常量
    d2b: bucket(st.d2, st)[0]});            // 末日所在时间桶（合计行取期末）

  /* ---------- 订单报表（预收 / 预付 / 确认收入 / 确认成本） ---------- */
  function orderSum(meta, st, count) {
    const {U, B, dims, keys, endC, startC} = plan(meta, st);
    const snap = meta.cols.some(c => c.kind !== 'sum');
    const meas = [...new Set(meta.cols.flatMap(c => c.expr.replace(/-/g, '').split('+').filter(Boolean)))];
    const dc = dims.length ? J(dims) + ', ' : '';
    const zs = meas.map(() => '0').join(', ');
    let x = `    SELECT ${B('travel_date')} AS bkt, ${dc}${J(meas)}${snap ? `, 0 AS open_amt, ${endC ? `IF(${endC}, close_amt, 0)` : 'close_amt'} AS close_amt   -- 期末：桶末日的日终余额` : ''}\n    FROM base\n    WHERE travel_date BETWEEN :d1 AND :d2`;
    if (snap) x += `\n    UNION ALL   -- 期初：每个时间桶首日前一天的日终余额，记到该桶\n    SELECT ${NXT}, ${dc}${zs}, close_amt, 0\n    FROM base\n    WHERE ${startC}`;
    const w = `    WITH base AS (   -- ① 取数：本方商户 × 本报表；期初多取周期首日前一天\n${seg(meta.ads[0], meta.ads[1], `travel_date, ${dc}${J(meas.concat(snap ? ['close_amt'] : []))}`,
      `merchant_tenant_id = :mid AND report_code = '${meta.code}' AND travel_date BETWEEN ${snap ? ':d0' : ':d1'} AND :d2`)}\n),\nx AS (   -- ② 落时间桶${snap ? '：期间值取周期内每天；时点值只取桶首日前一天（期初）和桶末日（期末）' : ''}\n${x}\n)`.replace(/^ {4}WITH/, 'WITH');
    if (count) return {sql: `${head(meta, st, '行数预估（选维度时实时预估，> 1000 行提示减少维度，4.5）')}\n${w}\nSELECT COUNT(*) AS est_rows FROM (SELECT DISTINCT ${keys.length ? J(keys) : '1 AS one'} FROM x) t;`, params: params(st)};
    const met = meta.cols.map(c => {
      if (c.kind === 'open') return (U ? 'IF(GROUPING(bkt) = 1, SUM(IF(bkt = :d1, open_amt, 0)), SUM(open_amt))' : 'SUM(open_amt)') + ` AS ${c.n}   -- ${c.label}`;
      if (c.kind === 'close') return (U ? `IF(GROUPING(bkt) = 1, SUM(IF(bkt = :d2b, close_amt, 0)), SUM(close_amt))` : 'SUM(close_amt)') + ` AS ${c.n}   -- ${c.label}`;
      return J(c.expr.split('+').map(t => (t[0] === '-' ? '-' : '') + `SUM(${t.replace('-', '')})`), ' + ') + ` AS ${c.n}   -- ${c.label}`;
    });
    const pa = keys.length ? preagg(keys, [], meas.concat(snap ? ['open_amt', 'close_amt'] : []), 'x') : '';
    const [sel, js, nc] = names(meta, dims, 'r', pa ? 'a' : 'x', keys.length);
    const sql = `${head(meta, st, '汇总页')}\n${w},\n${pa ? pa + ',\n' : ''}r AS (   -- ④ 按所选维度（界面顺序）ROLLUP，每层出小计\n${rollup(keys, met, pa ? 'a' : 'x')}\n)${nc.length ? ',\n' + J(nc, ',\n') : ''}\n` +
      `SELECT ${JC(['r.lvl   -- 层级：0 = 明细行；全为 1 = 合计'].concat(U ? ['r.bkt AS stat_date   -- 时间桶首日（按月 = 当月 1 号与周期首日取大）'] : [], sel, meta.cols.map(c => `r.${c.n}   -- ${c.label}`)), '       ')}\nFROM r\n${J(js, '\n')}${js.length ? '\n' : ''}${orderBy(keys, 'r')}${keys.length ? `\nLIMIT ${MAXROWS};   -- 兜底上限（行数预估 > 1000 已提示减少维度）；ORDER BY 只排汇总后的结果（≤ 组合数），配合 LIMIT 为 Top-N 排序` : ';'}`;
    return {sql, params: params(st)};
  }

  function orderFlows(meta, st, mode) {   // 明细页 / 金额下钻 / 期初期末下钻：三处列完全一致，一行 = 一笔业务流水 × 子单
    const dims = meta.detDims || meta.dims, p = Object.assign(params(st), {offset: ((st.page || 1) - 1) * (st.size || 20), page_size: st.size || 20});
    const qty = 'ticket_net_qty';   // 票数：售票 +、退款 −、核销不改变票数（3.4）
    const cols = `event_time, report_code, measure_code, fee_type_name, source_no, order_group_no, order_no, ticket_no, ${J(dims)}, balance_effect_amt, ${qty}, travel_date`;
    const wh = [], notes = [];
    let range = 'travel_date BETWEEN :d1 AND :d2', pre = '', join = '';
    if (mode === 'detail') {
      const F = st.filters || {};
      dims.forEach(c => { if (F[c] !== undefined && F[c] !== '') { wh.push(`f.${c} = :f_${c}`); p['f_' + c] = F[c]; } });
      if (F.fee_type) { wh.push('f.fee_type_name = :f_fee_type'); p.f_fee_type = F.fee_type; }
      if (F.kw) { wh.push('(f.order_no LIKE :kw OR f.source_no LIKE :kw OR f.order_group_no LIKE :kw)   -- 订单号 / 流水号，模糊匹配'); p.kw = '%' + F.kw + '%'; }
    } else {
      const D = st.drill, col = meta.cols.find(c => c.n === D.col);
      if (!col) throw new Error('未知列 ' + D.col);
      const row = D.row || {}, U = useDate(st);
      const rowDims = Object.keys(row).filter(k => k !== 'date');
      rowDims.forEach(c => { wh.push(row[c] === null ? `f.${c} IS NULL` : `f.${c} = :r_${c}`); if (row[c] !== null) p['r_' + c] = row[c]; });
      const [b1, b2] = U && row.date ? bucket(row.date, st) : [st.d1, st.d2];
      if (mode === 'drill') {
        wh.unshift(`f.measure_code IN (${J(col.mc.map(x => `'${x}'`))})   -- 被点的列：${col.label}`);
        range = 'travel_date BETWEEN :b1 AND :b2'; p.b1 = b1; p.b2 = b2;
        notes.push(`-- 下钻：${col.label}｜${D.row ? '该行维度' : '合计行（不带维度）'}｜${b1} ~ ${b2}；抽屉合计 = 被点的数（7.6 #3）`);
      } else {
        p.snap_date = col.kind === 'open' ? addDays(b1, -1) : b2;
        notes.push(`-- 下钻：${col.label} = :snap_date 日终仍在途的票，截至该日的全部资金动作；已核销 / 已退完的票正负相抵为 0 不列出；合计 = 被点的数`);
        pre = `WITH t AS (   -- :snap_date 日终在途的票（在途快照）${rowDims.length ? '，带该行维度' : ''}\n    SELECT DISTINCT ticket_no, first_event_date\n    FROM dws.dws_fin_merchant_unsettled_df\n` +
          `    WHERE travel_date = :snap_date AND merchant_tenant_id = :mid AND report_code = '${meta.code}'${rowDims.map(c => row[c] === null ? `\n      AND ${c} IS NULL` : `\n      AND ${c} = :r_${c}`).join('')}\n),\n`;
        range = 'travel_date BETWEEN (SELECT MIN(first_event_date) FROM t) AND :snap_date';
        join = '\n    JOIN t ON t.ticket_no = f.ticket_no';
        wh.length = 0;   // 维度已在 t 上过滤
      }
    }
    const [sel, js, nc] = names(meta, dims, 'g', 'g', 0);
    const g = `${pre}${pre ? '' : 'WITH '}g AS (   -- 明细是「票 × 资金动作」粒度，按业务流水 × 报表列 × 子单汇成一行（票数、金额相加）\n    SELECT MIN(f.event_time) AS event_time, f.source_no, f.order_no, ANY_VALUE(f.fee_type_name) AS fee_type_name, ANY_VALUE(f.order_group_no) AS order_group_no, ${J(dims.map(c => `ANY_VALUE(f.${c}) AS ${c}`))},\n` +
      `           SUM(f.${qty}) AS ticket_qty,   -- 票数\n           SUM(f.balance_effect_amt) AS amt\n    FROM (\n${IND(seg('dwd.' + meta.det[0], 'dwd.' + meta.det[1], cols, `merchant_tenant_id = :mid AND report_code = '${meta.code}' AND ${range}`), 4)}\n    ) f${join}\n` +
      (wh.length ? `    WHERE ${J(wh, '\n      AND ')}\n` : '') + `    GROUP BY f.source_no, f.measure_code, f.order_no   -- 其余列在同一子单上取值相同，用 ANY_VALUE，分组键窄\n)`;
    const what = {detail: '明细页', drill: '点金额下钻', snap: '点期初 / 期末下钻'}[mode];
    const sql = `${head(meta, st, what)}\n${notes.join('\n')}${notes.length ? '\n' : ''}${g}${nc.length ? ',\n' + J(nc, ',\n') : ''}\nSELECT g.event_time AS trade_time,     -- 交易时间\n       ${JCall(sel, '       ')}\n` +
      `       g.fee_type_name AS fee_type,       -- 费用类型：付款 / 退款 / 结算\n       g.source_no AS biz_flow_no,        -- 业务流水号（可复制）\n       g.order_group_no AS biz_order_no,  -- 业务订单号\n` +
      `       g.order_no AS rel_order_no,        -- 关联订单号\n       g.ticket_qty,                      -- 票数\n       g.amt                              -- 金额（带符号）\nFROM g\n${J(js, '\n')}\nORDER BY g.event_time DESC, g.source_no, g.order_no\nLIMIT :page_size OFFSET :offset;`;
    const total = `${g}\nSELECT COUNT(*) AS row_cnt, SUM(ticket_qty) AS ticket_qty, SUM(amt) AS amt FROM g;   -- 合计行与导出用全量，不随翻页（7.6 #6）`;
    return {sql, total, params: p};
  }

  /* ---------- 资金报表（余额 / 费用收支） ---------- */
  function fundSum(meta, st, count) {
    const {U, B, dims, keys} = plan(meta, st);
    if (meta.type === 'expense') {
      const x = `WITH base AS (\n${seg(meta.ads[0], meta.ads[1], 'travel_date, fee_item_type, fee_item_name, expense_income_amt, expense_out_amt', 'merchant_tenant_id = :mid AND travel_date BETWEEN :d1 AND :d2')}\n),\n` +
        `x AS (SELECT ${B('travel_date')} AS bkt, fee_item_type, fee_item_name, expense_income_amt, expense_out_amt FROM base)`;
      if (count) return {sql: `${head(meta, st, '行数预估')}\n${x}\nSELECT COUNT(*) AS est_rows FROM (SELECT DISTINCT ${keys.length ? J(keys) : '1 AS one'} FROM x) t;`, params: params(st)};
      const met = ['SUM(expense_income_amt) AS expense_income_amt   -- 费用收入', 'SUM(expense_out_amt) AS expense_out_amt   -- 费用支出',
        'SUM(expense_income_amt) - SUM(expense_out_amt) AS expense_net_amt   -- 费用收支净额 = 收 − 支（派生）'].concat(dims.includes('fee_item_type') ? ['MAX(fee_item_name) AS fee_item_name'] : []);
      return {sql: `${head(meta, st, '汇总页')}\n${x},\nr AS (\n${rollup(keys, met, 'x')}\n)\nSELECT r.lvl${U ? ', r.bkt AS stat_date' : ''}${dims.includes('fee_item_type') ? ', r.fee_item_type, IF(r.g_fee_item_type = 1, NULL, r.fee_item_name) AS fee_item_name' : ''}, r.expense_income_amt, r.expense_out_amt, r.expense_net_amt\nFROM r\n${orderBy(keys, 'r')};`, params: params(st)};
    }
    const x = `WITH base AS (\n${seg(meta.ads[0], meta.ads[1], 'travel_date, account_no, balance_open_amt, balance_in_amt, balance_out_amt, balance_close_amt, recharge_amt, withdraw_amt', 'merchant_tenant_id = :mid AND travel_date BETWEEN :d1 AND :d2')}\n),\n` +
      `x AS (   -- 今天某账本没有流水时实时表不出行：期初 / 期末取桶内第一个 / 最后一个有数的日子（2026-11-30 确认）\n    SELECT ${B('travel_date')} AS bkt, account_no, travel_date, balance_open_amt, balance_in_amt, balance_out_amt, balance_close_amt, recharge_amt, withdraw_amt,\n` +
      `           ROW_NUMBER() OVER (PARTITION BY ${B('travel_date')}, account_no ORDER BY travel_date) AS rn_first,\n           ROW_NUMBER() OVER (PARTITION BY ${B('travel_date')}, account_no ORDER BY travel_date DESC) AS rn_last,\n` +
      `           ROW_NUMBER() OVER (PARTITION BY account_no ORDER BY travel_date) AS rn_p_first,\n           ROW_NUMBER() OVER (PARTITION BY account_no ORDER BY travel_date DESC) AS rn_p_last\n    FROM base\n)`;
    if (count) return {sql: `${head(meta, st, '行数预估')}\n${x}\nSELECT COUNT(*) AS est_rows FROM (SELECT DISTINCT ${keys.length ? J(keys) : '1 AS one'} FROM x) t;`, params: params(st)};
    const met = [
      (U ? 'IF(GROUPING(bkt) = 1, SUM(IF(rn_p_first = 1, balance_open_amt, 0)), SUM(IF(rn_first = 1, balance_open_amt, 0)))' : 'SUM(IF(rn_first = 1, balance_open_amt, 0))') + ' AS balance_open_amt   -- 期初（时点值）',
      'SUM(balance_in_amt) AS balance_in_amt   -- 资金流入', 'SUM(balance_out_amt) AS balance_out_amt   -- 资金流出',
      (U ? 'IF(GROUPING(bkt) = 1, SUM(IF(rn_p_last = 1, balance_close_amt, 0)), SUM(IF(rn_last = 1, balance_close_amt, 0)))' : 'SUM(IF(rn_last = 1, balance_close_amt, 0))') + ' AS balance_close_amt   -- 期末（时点值）',
      'SUM(recharge_amt) AS recharge_amt', 'SUM(withdraw_amt) AS withdraw_amt   -- 其中充值 / 提现（下钻构成）'];
    return {sql: `${head(meta, st, '汇总页')}\n${x},\nr AS (\n${rollup(keys, met, 'x')}\n)\nSELECT r.lvl${U ? ', r.bkt AS stat_date' : ''}${dims.includes('account_no') ? ', r.account_no' : ''}, ` +
      `r.balance_open_amt, r.balance_in_amt, r.balance_out_amt, r.balance_close_amt, r.recharge_amt, r.withdraw_amt\nFROM r\n${orderBy(keys, 'r')};\n-- 勾稽：每行 期初 + 流入 − 流出 = 期末（质量规则「勾稽 3」）`, params: params(st)};
  }

  function fundFlows(meta, st, mode) {
    const exp = meta.type === 'expense', p = Object.assign(params(st), {offset: ((st.page || 1) - 1) * (st.size || 20), page_size: st.size || 20});
    const cols = 'flow_time, account_no, flow_type, fee_type_name, report_code, counterparty_tenant_id, counterparty_type, related_no, biz_order_no, flow_no, change_amt, balance_after_amt, travel_date';
    const wh = [`f.report_code IN (${exp ? "'EXPENSE'" : "'BALANCE', 'EXPENSE'"})`];
    let range = 'travel_date BETWEEN :d1 AND :d2', note = '';
    if (mode === 'detail') {
      const F = st.filters || {};
      if (F.account_no) { wh.push('f.account_no = :f_account_no'); p.f_account_no = F.account_no; }
      if (F.fee_item_type) { wh.push('f.flow_type = :f_fee_item_type'); p.f_fee_item_type = F.fee_item_type; }
      if (F.fee_type) { wh.push('f.fee_type_name = :f_fee_type'); p.f_fee_type = F.fee_type; }
      if (F.cp_type) {   // 对方商户：银行 / 平台没有商户ID，只按类型
        wh.push('f.counterparty_type = :f_cp_type' + (F.cp_id === null || F.cp_id === undefined ? '' : ' AND f.counterparty_tenant_id = :f_cp_id'));
        p.f_cp_type = F.cp_type; if (F.cp_id !== null && F.cp_id !== undefined) p.f_cp_id = F.cp_id;
      }
      if (F.dir) wh.push(F.dir === 'in' ? 'f.change_amt > 0   -- 收支方向：流入' : 'f.change_amt < 0   -- 收支方向：支出');
      if (F.kw) { wh.push('(f.flow_no LIKE :kw OR f.biz_order_no LIKE :kw OR f.related_no LIKE :kw)'); p.kw = '%' + F.kw + '%'; }
    } else {
      const D = st.drill, row = D.row || {}, U = useDate(st);
      const [b1, b2] = U && row.date ? bucket(row.date, st) : [st.d1, st.d2];
      if (row.account_no !== undefined) { wh.push('f.account_no = :r_account_no'); p.r_account_no = row.account_no; }
      if (row.fee_item_type !== undefined) { wh.push('f.flow_type = :r_fee_item_type'); p.r_fee_item_type = row.fee_item_type; }
      if (mode === 'snap') {
        p.snap_date = D.col === 'balance_open_amt' ? addDays(b1, -1) : b2;
        range = 'travel_date <= :snap_date';
        note = '-- 下钻：该账本截至 :snap_date 的全部余额流水（原型：期初 = 首日前累计、期末 = 截至末日累计）；最近一笔的快照余额 = 被点的数';
      } else {
        const M = {balance_in_amt: 'f.change_amt > 0', balance_out_amt: 'f.change_amt < 0', expense_income_amt: 'f.change_amt > 0', expense_out_amt: 'f.change_amt < 0',
          recharge_amt: "f.flow_type = 'RECHARGE' AND f.change_amt > 0", withdraw_amt: "f.flow_type = 'WITHDRAW'", expense_net_amt: 'TRUE'}[D.col];
        if (!M) throw new Error('未知列 ' + D.col);
        wh.push(M + '   -- 被点的列：' + D.col);
        range = 'travel_date BETWEEN :b1 AND :b2'; p.b1 = b1; p.b2 = b2;
        note = `-- 下钻：${D.col}｜${D.row ? '该行维度' : '合计行'}｜${b1} ~ ${b2}；抽屉合计 = 被点的数`;
      }
    }
    const f = `    SELECT *\n    FROM (\n${IND(seg('dwd.' + meta.det[0], 'dwd.' + meta.det[1], cols, `merchant_tenant_id = :mid AND ${range}`), 4)}\n    ) f\n    WHERE ${J(wh, '\n      AND ')}`;
    const sql = `${head(meta, st, {detail: '明细页', drill: '点金额下钻', snap: '点期初 / 期末下钻'}[mode])}\n${note}${note ? '\n' : ''}WITH g AS (\n${f}\n)\n` +
      `SELECT g.flow_time AS trade_time,   -- 交易时间\n       g.fee_type_name AS fee_type,   -- 费用类型\n       g.account_no,   -- 所属账本\n` +
      `       COALESCE(CASE g.counterparty_type WHEN 'CUSTOMER' THEN '散客' WHEN 'BANK' THEN '银行' WHEN 'PLATFORM' THEN '平台' WHEN 'SELF' THEN '本方' END, t.tenant_name, CAST(g.counterparty_tenant_id AS STRING)) AS counterparty_name,   -- 对方商户\n` +
      `       g.flow_no AS biz_flow_no,   -- 业务流水号\n       g.biz_order_no,   -- 业务订单号\n       g.related_no AS rel_order_no,   -- 关联订单号\n       g.change_amt AS amt,                 -- 变动金额（带符号）\n       g.balance_after_amt AS snap_balance  -- 余额：这笔之后的账户余额（快照值，5.7）\n` +
      `FROM g\nLEFT JOIN hive_catalog.dim.dim_sup_tenant_zip t   -- 对方商户名称\n       ON t.tenant_id = g.counterparty_tenant_id AND t.travel_date = :dim_dt AND t.end_date = '9999-12-31'\n` +
      `ORDER BY g.flow_time DESC, g.flow_no\nLIMIT :page_size OFFSET :offset;`;
    const total = `WITH g AS (\n${f}\n)\nSELECT COUNT(*) AS row_cnt, SUM(change_amt) AS amt FROM g;`;
    return {sql, total, params: p};
  }

  /* ---------- 汇总分析（二期，派生，不落表） ---------- */
  function deriv(meta, st, count) {
    const {U, B, dims, keys, endC} = plan(meta, st);
    const dc = dims.length ? J(dims) + ', ' : '';
    const pa = (extra, sums) => keys.length ? preagg(keys, extra, sums, 'x') + ',\n' : '';
    const src = keys.length ? 'a' : 'x';
    const [sel, js, nc] = names(meta, dims, 'y', src, keys.length);
    const ncs = nc.length ? ',\n' + J(nc, ',\n') : '';
    const lim = keys.length ? `\nLIMIT ${MAXROWS};   -- 兜底上限（行数预估 > 1000 已提示减少维度）` : ';';
    if (meta.type === 'diff') {
      const w = `WITH base AS (\n${seg(meta.ads[0], meta.ads[1], `travel_date, report_code, ${dc}close_amt`, "merchant_tenant_id = :mid AND report_code IN ('ADV_RECEIPT', 'ADV_PAYMENT') AND travel_date BETWEEN :d1 AND :d2")}\n),\n` +
        `x AS (   -- 只取每个时间桶末日的日终余额（时点值）\n    SELECT ${B('travel_date')} AS bkt, report_code, ${dc}close_amt\n    FROM base${endC ? `\n    WHERE ${endC}` : ''}\n)`;
      if (count) return {sql: `${head(meta, st, '行数预估')}\n${w}\nSELECT COUNT(*) AS est_rows FROM (SELECT DISTINCT ${keys.length ? J(keys) : '1 AS one'} FROM x) t;`, params: params(st)};
      const pick = rc => U ? `IF(GROUPING(bkt) = 1, SUM(IF(bkt = :d2b AND report_code = '${rc}', close_amt, 0)), SUM(IF(report_code = '${rc}', close_amt, 0)))` : `SUM(IF(report_code = '${rc}', close_amt, 0))`;
      return {sql: `${head(meta, st, '汇总页（未结转差额 = 期末预收 − 期末预付，3.7）')}\n${w},\n${pa(['report_code'], ['close_amt'])}y AS (   -- ④ 按所选维度 ROLLUP\n${rollup(keys, [pick('ADV_RECEIPT') + ' AS adv_receipt_close_amt   -- 期末预收', pick('ADV_PAYMENT') + ' AS adv_payment_close_amt   -- 期末预付'], src)}\n)${ncs}\n` +
        `SELECT ${JC(['y.lvl   -- 层级：0 = 明细行；全为 1 = 合计'].concat(U ? ['y.bkt AS stat_date   -- 时间桶首日'] : [], sel, ['y.adv_receipt_close_amt   -- 期末预收', 'y.adv_payment_close_amt   -- 期末预付', 'y.adv_receipt_close_amt - y.adv_payment_close_amt AS unsettled_diff_amt   -- 未结转差额 = 期末预收 − 期末预付（勾稽 4）']), '       ')}\nFROM y\n${J(js, '\n')}${js.length ? '\n' : ''}${orderBy(keys, 'y')}${lim}`, params: params(st)};
    }
    const w = `WITH base AS (\n${seg(meta.ads[0], meta.ads[1], `travel_date, report_code, ${dc}confirm_amt`, "merchant_tenant_id = :mid AND report_code IN ('REVENUE', 'COST') AND travel_date BETWEEN :d1 AND :d2")}\n),\n` +
      `fee AS (   -- 费用收支净额取自费用收支报表（3.8）\n${seg(meta.fee[0], meta.fee[1], 'travel_date, expense_income_amt, expense_out_amt', 'merchant_tenant_id = :mid AND travel_date BETWEEN :d1 AND :d2')}\n),\n` +
      `fb AS (SELECT ${B('travel_date')} AS bkt, SUM(expense_income_amt) - SUM(expense_out_amt) AS expense_net_amt FROM fee GROUP BY 1),\nx AS (SELECT ${B('travel_date')} AS bkt, report_code, ${dc}confirm_amt FROM base)`;
    if (count) return {sql: `${head(meta, st, '行数预估')}\n${w}\nSELECT COUNT(*) AS est_rows FROM (SELECT DISTINCT ${keys.length ? J(keys) : '1 AS one'} FROM x) t;`, params: params(st)};
    const gAll = dims.length ? `GROUPING_ID(${J(dims)}) = ${2 ** dims.length - 1}` : 'TRUE';
    const met = ["SUM(IF(report_code = 'REVENUE', confirm_amt, 0)) AS revenue_confirm_amt   -- 确认收入", "SUM(IF(report_code = 'COST', confirm_amt, 0)) AS cost_confirm_amt   -- 确认成本",
      `${gAll} AS g_all`].concat(U ? ['GROUPING(bkt) AS g_bkt0'] : []);
    const fee = U ? 'IF(r.g_bkt0 = 1, (SELECT SUM(expense_net_amt) FROM fb), fb.expense_net_amt)' : '(SELECT SUM(expense_net_amt) FROM fb)';
    return {sql: `${head(meta, st, '汇总页（订单毛利 = 确认收入 − 确认成本；净利 = 订单毛利 + 费用收支净额，3.8）')}\n` +
      `-- 费用没有订单维度（4.3）：净利 / 净利率只在各订单维度都汇总的行有值，其余行为空（界面「—」）\n${w},\n${pa(['report_code'], ['confirm_amt'])}r AS (   -- ④ 按所选维度 ROLLUP\n${rollup(keys, met, src)}\n),\n` +
      `y AS (   -- 费用收支净额只挂在订单维度全汇总的行（g_all）；其余行为 NULL：费用没有订单维度，拆不到产品 / 票种等（4.3），界面显示「—」\n    SELECT r.*, IF(r.g_all, COALESCE(${fee}, 0), NULL) AS expense_net_amt FROM r${U ? ' LEFT JOIN fb ON fb.bkt = r.bkt' : ''}\n)${ncs}\n` +
      `SELECT ${JCall(['y.lvl   -- 层级：0 = 明细行；全为 1 = 合计'].concat(U ? ['y.bkt AS stat_date   -- 时间桶首日'] : [], sel, ['y.revenue_confirm_amt   -- 确认收入', 'y.cost_confirm_amt   -- 确认成本']), '       ')}\n` +
      `       y.revenue_confirm_amt - y.cost_confirm_amt AS gross_profit_amt,   -- 订单毛利（勾稽 5）\n       (y.revenue_confirm_amt - y.cost_confirm_amt) / NULLIF(y.revenue_confirm_amt, 0) AS gross_margin_rate,   -- 毛利率；确认收入为 0 时为空\n` +
      `       y.expense_net_amt,   -- 费用收支净额：只在订单维度全汇总行有值，其余行 NULL（费用无订单维度，4.3）\n       y.revenue_confirm_amt - y.cost_confirm_amt + y.expense_net_amt AS net_profit_amt,   -- 净利 = 毛利 + 费用收支净额；同上，非全汇总行为空\n` +
      `       (y.revenue_confirm_amt - y.cost_confirm_amt + y.expense_net_amt) / NULLIF(y.revenue_confirm_amt, 0) AS net_margin_rate   -- 净利率；确认收入为 0 时为空（除数为 0 无意义）\nFROM y\n${J(js, '\n')}${js.length ? '\n' : ''}${orderBy(keys, 'y')}${lim}`, params: params(st)};
  }

  /* ---------- 格式化：SELECT 一列一行（纯列名按宽度折行）、WHERE 按 AND 分行、行尾注释对齐 ---------- */
  const W = x => { let w = 0; for (const ch of x) w += ch.charCodeAt(0) > 0x2e80 ? 2 : 1; return w; };
  function splitTop(x, sep) {          // 只在括号外、引号外切分
    const out = []; let d = 0, q = false, st = 0;
    for (let i = 0; i < x.length; i++) {
      const c = x[i];
      if (c === "'") { q = !q; continue; }
      if (q) continue;
      if (c === '(') d++; else if (c === ')') d--;
      else if (d === 0 && x.startsWith(sep, i)) { out.push(x.slice(st, i)); st = i + sep.length; i += sep.length - 1; }
    }
    out.push(x.slice(st));
    return out;
  }
  function cut(line) {                 // 代码 | 行尾注释
    let q = false;
    for (let i = 0; i < line.length - 1; i++) {
      const c = line[i];
      if (c === "'") q = !q;
      else if (!q && c === '-' && line[i + 1] === '-') return [line.slice(0, i).replace(/\s+$/, ''), line.slice(i)];
    }
    return [line, ''];
  }
  function fmt(sql) {
    const rows = [];
    for (const line of sql.split('\n')) {
      const [code, cm] = cut(line);
      let m = code.match(/^(\s*)(SELECT(?: DISTINCT)?) (.+)$/);
      if (m) {
        let body = m[3], tail = '', from = '';
        if (body.endsWith(',')) { tail = ','; body = body.slice(0, -1); }
        const fp = splitTop(body, ' FROM ');
        if (fp.length === 2) { body = fp[0]; from = 'FROM ' + fp[1]; }
        const items = splitTop(body, ', ').map(t => t.trim());
        const pad = m[1] + ' '.repeat(m[2].length + 1);
        if (items.length > 1 && items.every(t => /^[\w.]+$/.test(t))) {        // 纯列名：按 100 列宽折行
          let cur = m[1] + m[2] + ' ';
          items.forEach((t, i) => {
            const piece = t + (i < items.length - 1 ? ',' : tail);
            if (cur.trim() !== m[2] && W(cur) + W(piece) > 100) { rows.push([cur.replace(/\s+$/, ''), '']); cur = pad; }
            cur += piece + ' ';
          });
          rows.push([cur.replace(/\s+$/, ''), from ? '' : cm]);
        } else if (items.length > 1) {
          items.forEach((t, i) => rows.push([(i ? pad : m[1] + m[2] + ' ') + t + (i < items.length - 1 ? ',' : tail), i === items.length - 1 && !from ? cm : '']));
        } else rows.push([m[1] + m[2] + ' ' + body + tail, from ? '' : cm]);
        if (from) rows.push([m[1] + from, cm]);
        continue;
      }
      m = code.match(/^(\s*)WHERE (.+)$/);
      if (m) {
        const raw = splitTop(m[2], ' AND '), parts = [];
        raw.forEach(t => { const last = parts[parts.length - 1]; if (last !== undefined && /\bBETWEEN\b/.test(last) && splitTop(last, ' AND ').length === 1 && !/\bBETWEEN\b.*\bAND\b/.test(last)) parts[parts.length - 1] = last + ' AND ' + t; else parts.push(t); });
        parts.forEach((t, i) => rows.push([(i ? m[1] + '  AND ' : m[1] + 'WHERE ') + t, i === parts.length - 1 ? cm : '']));
        continue;
      }
      rows.push([code, cm]);
    }
    // 连续带注释的行，注释对齐到同一列（过长的行不参与）
    const out = [];
    for (let i = 0; i < rows.length;) {
      if (!(rows[i][1] && rows[i][0].trim())) { out.push(rows[i][1] && !rows[i][0].trim() ? rows[i][0] + rows[i][1] : rows[i][0]); i++; continue; }
      let j = i; while (j < rows.length && rows[j][1] && rows[j][0].trim()) j++;
      const ws = rows.slice(i, j).map(r => W(r[0])).filter(w => w <= 88), col = Math.max(...ws, 0) + 3;
      for (let k = i; k < j; k++) { const w = W(rows[k][0]); out.push(rows[k][0] + ' '.repeat(w <= 88 ? col - w : 3) + rows[k][1]); }
      i = j;
    }
    return out.join('\n');
  }

  function build(meta, st) {
    const o = build0(meta, st);
    o.sql = fmt(o.sql);
    if (o.total) o.total = fmt(o.total);
    return o;
  }

  function build0(meta, st) {
    st = Object.assign({dims: ['date'], grain: 'day', view: 'sum', filters: {}}, st);
    if (st.grain !== 'day' && st.grain !== 'month') throw new Error('时间粒度只有按日 / 按月（7.6）');
    if (meta.type === 'unclassified') return {sql: `-- 待归类资金流水异常清单（5.5）：只有 T+1，补规则后重跑当日即回归正常报表\nSELECT flow_time AS trade_time, flow_no, account_no, flow_type, fee_item_code, frozen_event_type, change_amt, related_no\nFROM ads.ads_fin_unclassified_flow_di\nWHERE merchant_tenant_id = :mid AND travel_date BETWEEN :d1 AND :d2\nORDER BY flow_time DESC\nLIMIT :page_size OFFSET :offset;`, params: Object.assign(params(st), {page_size: st.size || 20, offset: 0})};
    const v = st.view;
    if (meta.type === 'order') return v === 'sum' || v === 'count' ? orderSum(meta, st, v === 'count') : orderFlows(meta, st, v);
    if (meta.type === 'balance' || meta.type === 'expense') return v === 'sum' || v === 'count' ? fundSum(meta, st, v === 'count') : fundFlows(meta, st, v);
    if (v !== 'sum' && v !== 'count') throw new Error('汇总分析为派生报表，下钻走对应基础报表');
    return deriv(meta, st, v === 'count');
  }

  /* 把参数代入成可直接执行的 SQL（导出 / 测试用；线上走预编译参数） */
  function bind(sql, p) {
    return sql.replace(/(^|[^:\w']):([a-z_][a-z0-9_]*)\b/g, (m, a, k) => {
      if (!(k in p)) return m;
      const v = p[k];
      return a + (v === null || v === undefined ? 'NULL' : typeof v === 'number' ? String(v) : `'${String(v).replace(/'/g, "''")}'`);
    });
  }

  /* 界面用：可点的列、可切的视图、默认维度 */
  function columns(meta) {
    if (meta.type === 'order') return meta.cols.map(c => ({n: c.n, label: c.label, kind: c.kind}));
    if (meta.type === 'balance') return [['balance_open_amt', '期初余额', 'open'], ['balance_in_amt', '资金流入', 'sum'], ['balance_out_amt', '资金流出', 'sum'],
      ['balance_close_amt', '期末余额', 'close'], ['recharge_amt', '其中充值', 'sum'], ['withdraw_amt', '其中提现', 'sum']].map(([n, label, kind]) => ({n, label, kind}));
    if (meta.type === 'expense') return [['expense_income_amt', '费用收入'], ['expense_out_amt', '费用支出'], ['expense_net_amt', '费用收支净额']].map(([n, label]) => ({n, label, kind: 'sum'}));
    return [];
  }
  const VIEWN = {sum: '汇总页', count: '行数预估', detail: '明细页', drill: '点金额下钻', snap: '点期初 / 期末下钻', list: '清单'};
  function views(meta) {
    if (meta.type === 'unclassified') return ['list'];
    if (meta.type === 'diff' || meta.type === 'profit') return ['sum', 'count'];
    const v = ['sum', 'count', 'detail', 'drill'];
    return columns(meta).some(c => c.kind !== 'sum') ? v.concat(['snap']) : v;
  }
  const defaults = meta => meta.type === 'unclassified' ? [] : ['date'].concat(meta.dims.slice(0, 1));

  /* 明细页：固定列、固定筛选（与原型一致） */
  const short = n => n.replace(/（.*?）/g, '');
  function detailCols(meta) {
    if (meta.type === 'order') return ['交易时间'].concat((meta.detDims || meta.dims).map(d => short(meta.dimInfo[d].n)), ['费用类型', '业务流水号', '业务订单号', '关联订单号', '票数', '金额']);
    if (meta.type === 'balance' || meta.type === 'expense') return ['交易时间', '费用类型', '所属账本', '对方商户', '业务流水号', '业务订单号', '关联订单号', '变动金额', '余额'];
    return [];
  }
  function detailFilters(meta) {   // k：筛选键；v：示例值（代入参数时用）
    if (meta.type === 'order') return (meta.detDims || meta.dims).filter(d => !/_unit_price_amt$/.test(d))
      .map(d => ({k: d, n: short(meta.dimInfo[d].n), v: /_id$/.test(d) ? 101 : '示例值'}))
      .concat([{k: 'fee_type', n: '费用类型', v: '付款'}, {k: 'kw', n: '订单号 / 流水号', v: 'OG2611'}]);
    if (meta.type === 'balance') return [{k: 'account_no', n: '账本', v: '示例账本'}, {k: 'fee_type', n: '费用类型', v: '结算'},
      {k: 'cp', n: '对方商户', v: 101}, {k: 'dir', n: '收支方向', v: 'in'}, {k: 'kw', n: '订单号 / 流水号', v: 'OG2611'}];
    if (meta.type === 'expense') return [{k: 'fee_item_type', n: '费用项', v: 'APP_PACKAGE'}, {k: 'fee_type', n: '费用类型', v: '应用套餐购买'}, {k: 'kw', n: '订单号 / 流水号', v: 'OG2611'}];
    return [];
  }
  const dimName = (meta, d) => d === 'date' ? '日期' : short((meta.dimInfo[d] || {}).n || d);

  const api = {build, bind, bucket, addDays, columns, views, defaults, VIEWN, detailCols, detailFilters, dimName};
  if (typeof module !== 'undefined' && module.exports) module.exports = api; else root.FINSQL = api;
})(typeof window !== 'undefined' ? window : this);
