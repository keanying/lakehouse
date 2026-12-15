/* FINSQL · 财务报表查询动态拼装（报表服务按界面状态现场拼 SQL；页面「查询 SQL」与对数测试共用这一份）
 * build(meta, st) → {sql, total?, params, prep}：prep = 前置查询（按顺序执行，结果并入 params 后再执行 sql / total）
 *   meta：报表元数据（构建时由 fin_page.py 生成：类型、报表编码、可用维度、列、ADS / 明细表）
 *   st：界面状态
 *     view    'sum' 汇总 | 'count' 行数预估 | 'detail' 明细页 | 'drill' 点金额下钻 | 'snap' 点期初 / 期末下钻
 *     dims    已选维度，按界面顺序（拖动排序即改顺序）；'date' 表示日期；顺序决定前端小计层次与位置（4.5）
 *     grain   'day' | 'month'；d1 / d2 统计周期 yyyyMMdd；单日时日期降为筛选条件、不占维度层（4.5 日期特例）
 *     filters 明细页筛选：{维度ID: 值, fee_type, kw, dir, account_no, fee_item_type, cp_type, cp_id}
 *     drill   {col: 被点的列, row: null（合计行）| {维度ID: 值, date: 该行时间桶}}，小计行只带上层维度
 *     page / size 明细分页
 * 规则：期间值桶内相加；期初 / 期末是时点值，只取桶首日前一天 / 桶末日的日终余额，任何层级都不跨天相加（5.7）
 * 分工：SQL 只出「汇总明细」（所选维度 × 时间桶，一行一个组合，带维度 ID 与名称）和「明细」；
 *       小计 / 合计不在 SQL 里做，由前端拿到汇总明细后自己汇总（参考实现 subtotals()，对数测试用的也是它）
 */
(function (root) {
  'use strict';
  // 时间桶：按日 = 当天；按月 = 日期维度表的「所在自然月第一天」，与周期首日取大（周期内的部分月）。
  // 日期归属一律查日期维度表 dim_opr_date_f（cal CTE），代码里不算日期
  const BKT = (x, g) => g === 'month' ? 'cal.bkt' : x;
  const MONTH = st => useDate(st) && st.grain === 'month';
  // 只查服务表（*_r_di）：今日分区实时每分钟重算，历史分区由离线 T+1 同步覆盖，两表结构一致，不再按水位分段拼接
  const seg = (off, rt, cols, where) => `    SELECT ${cols}\n    FROM ${rt || off}   -- 服务表：今日实时 + 历史 T+1 覆盖\n    WHERE ${where}`;
  const J = (a, s) => a.join(s === undefined ? ', ' : s);
  const LIKE = v => String(v).replace(/[\\%_]/g, '\\$&');   // 模糊匹配：用户输入里的 % _ \ 按字面匹配
  const IND = (t, n) => t.split('\n').map(l => ' '.repeat(n) + l).join('\n');
  const NL = ',\n       ';

  /* ---------- 日期 ---------- */
  const toD = s => new Date(Date.UTC(+s.slice(0, 4), +s.slice(4, 6) - 1, +s.slice(6, 8)));
  const fromD = d => d.toISOString().slice(0, 10).replace(/-/g, '');
  const useDate = st => st.dims.includes('date') && st.d1 !== st.d2;

  /* ---------- 维度 ---------- */
  // 枚举码 → 中文：查枚举码表 dim_opr_dict_f（平台字典），代码里不写码值对照。
  // 字典类型编码待确认：业务库 t_sys_dict 文档只举例了 product_type / verify_type / id_type，以下按同样命名，上线前与业务库核对
  const DICT_TYPE = {channel_type: 'channel_type', receive_pay_method_type: 'pay_method', pay_pay_method_type: 'pay_method', sale_point_code: 'sale_point'};
  /* 维度 ID → 名称。汇总后再关联（名称不参与分组）；维表先在 CTE 里裁剪：只取当前版本分区、只取本次结果里出现的 ID，
   * 过滤条件写在 CTE 的 WHERE 里（分区裁剪 + 运行时过滤下推），ON 里只留等值键。
   * idsFrom：取 ID 的结果集（汇总明细 / 明细汇总结果，行数远小于明细表） */
  function names(meta, dims, src, idsFrom) {
    const sel = [], js = [], ctes = [];
    dims.forEach((c, i) => {
      const d = meta.dimInfo[c] || {n: c}, col = `${src}.${c}`;
      let e, why;
      if (d.nm) {
        const [t, k, n] = d.nm, al = 'n' + i;
        ctes.push(`${al} AS (   -- ${d.n}名称：维表服务副本只取当前版本（该维表最近就绪分区 :${dtp(t)}、end_date = 9999-12-31），且只取本次结果里出现的 ID
    SELECT ${k}, ${n}
    FROM ${t}
    WHERE travel_date = :${dtp(t)} AND end_date = '9999-12-31'
      AND ${k} IN (SELECT ${c} FROM ${idsFrom})
)`);
        js.push(`LEFT JOIN ${al} ON ${al}.${k} = ${col}   -- ${d.n}名称（维表已在 CTE 里裁剪）`);
        e = `COALESCE(${d.zero ? `IF(${col} = 0, '${d.zero}', NULL), ` : ''}${al}.${n}, IF(${col} IS NULL, '—', CONCAT(CAST(${col} AS STRING), '（维表未匹配）')))`;
        why = `${d.n}：维表名称${d.zero ? `；ID = 0 显示「${d.zero}」` : ''}；无值显示「—」（4.5）；维表里找不到的 ID 原样显示并标「维表未匹配」`;
      } else if (DICT_TYPE[c]) {
        const al = 'n' + i;
        ctes.push(`${al} AS (   -- ${d.n}名称：枚举码表（字典类型 ${DICT_TYPE[c]}，平台级、启用中），且只取本次结果里出现的编码
    SELECT dict_code, dict_name
    FROM ${DICT}
    WHERE dict_type_code = '${DICT_TYPE[c]}' AND scope_type = 'PLATFORM' AND dict_status = 'ACTIVE'
      AND dict_code IN (SELECT ${c} FROM ${idsFrom})
)`);
        js.push(`LEFT JOIN ${al} ON ${al}.dict_code = ${col}   -- ${d.n}名称（码表已在 CTE 里裁剪）`);
        e = `COALESCE(${al}.dict_name, CAST(${col} AS STRING), '—')`;
        why = `${d.n}：枚举码表名称；码表没有的编码原样显示；无值显示「—」（4.5）`;
      } else {
        e = `COALESCE(CAST(${col} AS STRING), '—')`;
        why = `${d.n}：原值；无值显示「—」（4.5）`;
      }
      sel.push(`${e} AS ${c}_name   -- ${why}`);
    });
    return [sel, js, ctes];
  }
  const MAXROWS = 5000;   // 汇总明细兜底上限：行数预估 > 1000 时界面已提示减少维度（4.5）；SQL 多取 1 行，超限时服务端不回传（前端要拿全部行才能算对小计 / 合计）
  const LIM = `\nLIMIT ${MAXROWS + 1};   -- 多取 1 行判断是否超过 ${MAXROWS} 行：超限时服务端不回传、提示减少维度（截断后前端算出的小计 / 合计会错）`;
  function plan(meta, st) {           // 维度顺序 → 汇总明细的分组键（前端按同一顺序出小计）
    const U = useDate(st);
    const allowed = new Set(meta.dims);
    st.dims.forEach(d => { if (d !== 'date' && !allowed.has(d)) throw new Error(`维度 ${d} 不在 ${meta.name} 的可用维度内（4.3）`); });
    const dims = st.dims.filter(d => d !== 'date');
    const keys = st.dims.filter(d => d !== 'date' || U).map(d => d === 'date' ? 'bkt' : d);
    return {U, B: U ? x => BKT(x, st.grain) : () => ':d1', dims, keys};
  }
  // 逗号要放在行尾注释之前，否则「-- 说明」会把逗号注释掉
  const JC = (a, ind) => a.map((x, i) => {
    if (i === a.length - 1) return x;
    const k = x.lastIndexOf('   -- ');
    return k >= 0 && !x.slice(k).includes('\n') ? x.slice(0, k) + ',' + x.slice(k) : x + ',';
  }).join('\n' + ind);
  const JCall = (a, ind) => a.map(x => { const k = x.lastIndexOf('   -- '); return k >= 0 && !x.slice(k).includes('\n') ? x.slice(0, k) + ',' + x.slice(k) : x + ','; }).join('\n' + ind);   // 每项都带逗号（后面还有列）
  const head = (meta, st, what) => /明细页|清单/.test(what) ? `-- ${meta.name} · ${what}｜${st.d1} ~ ${st.d2}` : `-- ${meta.name} · ${what}｜维度：${st.dims.map(d => d === 'date' ? '日期' : meta.dimInfo[d].n).join(' › ') || '无'}` +
    `｜${st.grain === 'month' ? '按月' : '按日'}｜${st.d1} ~ ${st.d2}${st.dims.includes('date') && st.d1 === st.d2 ? '（单日：日期降为筛选条件）' : ''}`;
  // 汇总明细的键列：时间桶 + 维度 ID（前端下钻、算小计都按 ID；名称另出 *_name 列）
  const outKeys = (meta, st, dims, a) => (useDate(st) ? [`${a}.bkt AS stat_date   -- 时间桶首日（按月 = 当月 1 号与周期首日取大）`] : [])
    .concat(dims.map(d => `${a}.${d}   -- ${(meta.dimInfo[d] || {n: d}).n}（ID / 编码，下钻带回）`));
  const params = st => ({mid: st.mid, d1: st.d1, d2: st.d2, grain: st.grain});   // 其余（维表分区 / 快照日 / 下钻桶首末日）由前置查询从数仓取

  /* ---------- 取数源：OLAP（StarRocks）里只放通用的明细服务表 + 日终快照，汇总 / 明细都从这里现场查，不为报表定制 ADS ---------- */
  const FACT = 'dwd.dwd_fin_merchant_order_fund_r_di';    // 订单资金明细服务表：今日实时 + 历史 T+1 覆盖（与离线 _di 同结构）
  const SNAP = 'dws.dws_fin_merchant_unsettled_df';     // 在途快照（按票）：T+1 同步，期初起点
  const FLOW = 'dwd.dwd_fin_fund_flow_r_di';              // 资金流水明细服务表：今日实时 + 历史 T+1 覆盖
  const ASNAP = 'dws.dws_fin_account_balance_df';       // 账户余额日快照：T+1 同步，期初起点
  // 维表：一律查 StarRocks 维表服务副本（与 Hive 同名同结构的内表，离线质检通过后同步），不经 hive_catalog 读外表
  const ADIM = 'dim.dim_fin_account_df';                 // 账户维度：账本 → 所属商户（分区维表，取 :dt_dim_fin_account_df）
  const DDIM = 'dim.dim_opr_date_f';                     // 日期维度（1 行 = 1 天，date_no = yyyyMMdd）：时间桶清单、日期归属哪个桶（不分区全量）
  const DICT = 'dim.dim_opr_dict_f';                     // 枚举码表：编码 → 中文名称（显示用；不分区全量）
  const TDIM = 'dim.dim_sup_tenant_zip';                 // 商户维度：余额明细「对方商户」名称
  const CLS = 'dim.dim_fin_period_close_f';              // 会计期间关账（StarRocks）：已关期间只读，关账后的更正以「以前期间调整」行过账到当期
  const RDY = 'dim.dim_opr_data_ready_f';               // 数据就绪登记表（StarRocks）：调度在「质检通过 → 同步完成」后登记（表, 业务日期）可用；重跑中标 STALE
  /* 前置查询（prep）：执行主 SQL 之前，按顺序先查，结果按列名并入参数，主 SQL 里只出现常量（分区裁剪可静态生效）。
   * 服务端约定：逐条 bind(prep.sql, 当前参数) → 取第 1 行 → 每列写回参数；need = true 且取到空值时报 prep.err，不再执行主 SQL */
  const PREP = (out, sql, why, need, err) => ({out, sql, why, need: !!need, err: err || ''});
  const dtp = t => 'dt_' + t.split('.').pop();              // 分区维表的分区参数：每张维表各取自己最近就绪的分区（各表保留个数有限，不能取共同日期）
  const lastReady = (tbl, as, cond) => `SELECT COALESCE(MAX(biz_date), '00000000') AS ${as}   -- 没有登记：从明细第一天累计\nFROM ${RDY}\nWHERE table_name = '${tbl}' AND ready_status = 'READY'${cond ? ' AND ' + cond : ''}`;
  /* ---------- 报表列：取自报表列定义表（代码里不写「哪一列 = 哪些归属列编码」） ----------
   * 报表服务拼 SQL 之前按报表取一次列定义（colQuery），按表的 etl_time 版本缓存；页面里嵌的 meta.colRows 是同一份行，转换都走 colsFrom。
   * 一列 = 若干归属列编码（measure_code）。订单报表：列值 = 这些编码的 balance_effect_amt 合计，正负号只由归属规则 sign_qty 决定
   * （本期退 / 转实收为负）；资金报表（余额 / 费用收支）：列值 = 这些编码的资金流水 change_amt，按方向只取流入 / 只取流出（取正），* = 报表范围内全部流水。
   * 「期初 + 各期间列 = 期末」由构造保证（其中项 ITEM 是某期间列的拆分，不参与）；质检保证每个编码恰好挂在一个期间列上。 */
  const COLDEF = 'dim.dim_fin_report_column_f';
  const RESERVED = new Set(['bkt', 'open_amt', 'close_amt', 'chg_amt', 'amt', 'stat_date', 'first_bkt', 'last_bkt', 'row_type', 'est_rows']);   // 拼装用的内部列名
  function colQuery(codes) {
    if (!Array.isArray(codes) || !codes.length || codes.some(c => !/^[A-Z][A-Z_]{0,31}$/.test(c))) throw new Error('报表编码不合法');
    return `SELECT report_code, column_code, column_name, column_type, measure_code, direction_type, sort_no   -- 报表列定义：启用的列，按列顺序\nFROM ${COLDEF}\n` +
      `WHERE report_code IN (${J(codes.map(c => `'${c}'`))}) AND column_status = 'ACTIVE'\nORDER BY report_code, sort_no, column_code, measure_code`;
  }
  // 列定义行 → 列：[{rc 报表, n 返回字段名, label, kind open / sum / close / item, dir 方向 IN / OUT / 空, mc 归属列编码}]。
  // 字段名、编码会拼进 SQL：按白名单格式校验，不合法整张报表拒绝出数
  function colsFrom(rows) {
    if (!Array.isArray(rows) || !rows.length) throw new Error('报表未配置列（报表列定义表无启用的列）');
    const K = {OPEN: 'open', PERIOD: 'sum', CLOSE: 'close', ITEM: 'item'}, by = new Map();
    [...rows].sort((a, b) => a.report_code < b.report_code ? -1 : a.report_code > b.report_code ? 1 : (+a.sort_no) - (+b.sort_no)).forEach(r => {
      const rc = String(r.report_code), n = String(r.column_code), m = r.measure_code ? String(r.measure_code) : '', d = r.direction_type ? String(r.direction_type) : '';
      if (!/^[A-Z][A-Z_]{0,31}$/.test(rc) || !/^[a-z][a-z0-9_]{0,62}$/.test(n) || RESERVED.has(n) || !K[r.column_type] ||
          (m && !/^(\*|[A-Z][A-Z0-9_]{0,31})$/.test(m)) || !/^(IN|OUT)?$/.test(d))
        throw new Error(`报表列定义不合法：${rc}.${n}`);
      const key = rc + '.' + n;
      let c = by.get(key);
      if (!c) by.set(key, c = {rc, n, label: String(r.column_name), kind: K[r.column_type], dir: d, mc: []});
      else if (c.kind !== K[r.column_type] || c.label !== String(r.column_name) || c.dir !== d) throw new Error(`报表列定义不一致：${key}`);
      if (c.kind === 'sum' || c.kind === 'item' ? !m : (m || d)) throw new Error(`报表列定义不合法：${key}（期间列 / 其中项须有归属列编码，期初 / 期末不带编码和方向）`);
      if (m) {
        if (c.mc.includes(m) || (c.mc.length && (m === '*' || c.mc.includes('*')))) throw new Error(`报表列定义不合法：${key}（编码重复，或 * 与具体编码混用）`);
        c.mc.push(m);
      }
    });
    const out = [...by.values()], per = out.filter(c => c.kind === 'sum');
    // 同一报表的期间列不能重复计数：同一编码只能落在一个期间列；* = 全部流水，与同方向（或不分方向）的其它期间列互斥。其中项是拆分，不在此列
    per.forEach((a, i) => per.slice(i + 1).forEach(b => {
      if (a.rc !== b.rc || (a.dir && b.dir && a.dir !== b.dir)) return;
      const hit = a.mc.includes('*') || b.mc.includes('*') ? '*' : a.mc.find(x => b.mc.includes(x));
      if (hit) throw new Error(`归属列编码 ${hit} 同时挂在 ${a.n} 和 ${b.n} 上（会重复计数）`);
    }));
    return out;
  }
  // 资金报表的列：按列定义从资金流水 change_amt 取数（条件 = 编码 + 方向；OUT 取正数）
  const fcond = (c, a) => J([c.mc.includes('*') ? '' : `${a || ''}measure_code IN (${inList(c.mc)})`, c.dir === 'IN' ? `${a || ''}change_amt > 0` : c.dir === 'OUT' ? `${a || ''}change_amt < 0` : ''].filter(Boolean), ' AND ') || 'TRUE';
  const fexpr = c => { const w = fcond(c); return w === 'TRUE' ? (c.dir === 'OUT' ? '-change_amt' : 'change_amt') : `IF(${w}, ${c.dir === 'OUT' ? '-change_amt' : 'change_amt'}, 0)`; };
  const fdesc = c => `${c.label}（列定义：${c.mc.includes('*') ? '全部流水' : J(c.mc, ' + ')}${c.dir === 'IN' ? '，只取流入' : c.dir === 'OUT' ? '，只取流出并取正' : ''}）`;
  const CC = new WeakMap();
  const ocols = meta => { if (!CC.has(meta)) CC.set(meta, colsFrom(meta.colRows)); return CC.get(meta); };
  const inList = a => J(a.map(x => `'${x}'`));
  const PRE = "'00000000'";   // 「期初起点」桶：快照 + 快照日之后、周期首日之前的变动

  // cal：日期维度表里周期内的每一天 → 所属时间桶首日；只在按日期拆分时需要
  const calCte = st => !useDate(st) ? '' :
    `cal AS (   -- 日期维度：周期内每一天 → 所属时间桶首日（${st.grain === 'month' ? '按月 = 所在自然月第一天，与周期首日取大' : '按日 = 当天'}）\n` +
    `    SELECT date_no, ${st.grain === 'month' ? "month_start_date, GREATEST(REPLACE(month_start_date, '-', ''), :d1)" : 'date_no'} AS bkt\n    FROM ${DDIM}\n    WHERE date_no BETWEEN :d1 AND :d2\n),\n`;
  const calJoin = (st, a, left) => MONTH(st) ? `\n    ${left ? 'LEFT JOIN' : 'JOIN'} cal ON cal.date_no = ${a}.travel_date   -- 日期归属的时间桶（日期维度表）` : '';
  // dd：时间桶清单（没有发生的桶也要有一行，余额才能顺延）
  const ddCte = st => useDate(st)
    ? `dd AS (   -- 时间桶清单：取自日期维度表（cal）\n    SELECT DISTINCT bkt FROM cal\n)`
    : `dd AS (   -- 时间桶清单：不按日期拆分，整段周期一个桶\n    SELECT :d1 AS bkt\n)`;
  // 周期首 / 末桶随汇总明细一起回传：前端算日期方向的小计 / 合计时，期初取首桶、期末取末桶（不在前端推算日期）
  const bktCols = st => useDate(st) ? ['(SELECT MIN(bkt) FROM dd) AS first_bkt   -- 周期首桶（前端汇总期初用）', '(SELECT MAX(bkt) FROM dd) AS last_bkt   -- 周期末桶（前端汇总期末用）'] : [];
  const CUM = keys => `OVER (${keys.length ? `PARTITION BY ${J(keys)} ` : ''}ORDER BY bkt ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW)`;

  /* 时点值（期初 / 期末）通用取法：期初起点 = 快照（:snap_dt 日终）+ 快照日之后到周期首日前的变动；每个桶的期末 = 起点 + 截至该桶的累计变动。
   * :snap_dt 由前置查询从就绪登记表取：该快照早于周期首日的最近一个 READY 日期（保留策略、重跑中的日期都由登记表体现，代码不推算）。
   * 每个组合在每个桶都补一行（没有发生的桶余额顺延），最后去掉全为 0 的行。
   *   keys：组合键（所选维度，未结转差额另加 report_code）；sums：[列, 表达式, 说明]（期间值，只算周期内）；chg：余额变动表达式
   *   src：明细 SELECT（含 travel_date、keys、sums 用到的列，取 snap_dt 之后到周期末日）；snap：快照 SELECT（产出 keys + amt） */
  /* 下钻：被点行覆盖哪些天，一律落成常量 :b1（桶首日）/ :b2（桶末日）。按日 = 当天；没按日期拆分 / 合计行 = 整个周期；
   * 按月 = 前置查询从日期维度表取「:r_date 所在自然月」在周期内的首日 / 末日（不在周期内取不到 → 报错，不出空结果）。
   * 返回 {prep, cond(col)：落在该桶内, upTo(col)：截至该桶末日（期末用）, before(col)：早于该桶首日（期初用）} */
  function drillSpan(st, row, p) {
    const sp = {prep: [], cond: c => `${c} BETWEEN :b1 AND :b2`, upTo: c => `${c} <= :b2`, before: c => `${c} < :b1`, txt: ':b1 ~ :b2'};
    if (!(useDate(st) && row.date !== undefined && row.date !== null)) { p.b1 = st.d1; p.b2 = st.d2; sp.txt = '整个周期'; return sp; }
    if (st.grain !== 'month') {
      if (row.date < st.d1 || row.date > st.d2) throw new Error('下钻日期不在统计周期内');
      p.b1 = p.b2 = row.date; sp.txt = '该日'; return sp;
    }
    p.r_date = row.date;   // 带回的日期：汇总明细的 stat_date，或该月任意一天
    sp.prep.push(PREP(['b1', 'b2'], `SELECT MIN(date_no) AS b1, MAX(date_no) AS b2   -- 被点的月桶在周期内的首日 / 末日\nFROM ${DDIM}\nWHERE date_no BETWEEN :d1 AND :d2\n  AND month_start_date = (SELECT month_start_date FROM ${DDIM} WHERE date_no = :r_date)`,
      '被点行的时间桶（日期维度表）', true, '下钻日期不在统计周期内'));
    sp.txt = ':r_date 所在的月桶';
    return sp;
  }
  function ledger(st, keys, sums, chg, src, snap, srcCmt, snapCmt) {
    const B = useDate(st) ? x => BKT(x, st.grain) : () => ':d1';
    const kc = keys.length ? J(keys) + ', ' : '';
    const zs = sums.map(() => '0').join(', ');
    const p = `p AS (   -- ② 按时间桶 × 组合汇总：期间值只算周期内；余额变动全算（周期首日之前的记到起点桶 ${PRE}）\n` +
      `    SELECT IF(travel_date < :d1, ${PRE}, ${B('travel_date')}) AS bkt, ${kc}${JC(sums.map(([c, e, l]) => `SUM(IF(travel_date >= :d1, ${e}, 0)) AS ${c}   -- ${l}`).concat([`SUM(${chg}) AS chg_amt   -- 余额变动`]), '           ')}\n` +
      `    FROM f${calJoin(st, 'f', true)}\n    GROUP BY IF(travel_date < :d1, ${PRE}, ${B('travel_date')})${keys.length ? ', ' + J(keys) : ''}\n)`;
    const s = `s AS (   -- ③ 期初起点：${snapCmt}\n${snap}\n)`;
    const k = keys.length ? `k AS (   -- 出现过的组合（快照里有余额的 + 周期内有发生的）\n    SELECT DISTINCT ${J(keys)} FROM (SELECT ${J(keys)} FROM p UNION ALL SELECT ${J(keys)} FROM s) t\n)` : '';
    const cols = ['bkt'].concat(keys, sums.map(x => x[0]), ['chg_amt']);
    const q = `q AS (   -- ④ 补齐：每个组合在每个桶都有一行，没有发生的桶余额顺延\n    SELECT ${J(['bkt'].concat(keys, sums.map(x => `SUM(${x[0]}) AS ${x[0]}`), ['SUM(chg_amt) AS chg_amt']))}\n    FROM (\n` +
      `        SELECT ${J(cols)} FROM p\n        UNION ALL\n        SELECT ${PRE}, ${kc}${zs}${zs ? ', ' : ''}amt FROM s\n        UNION ALL\n` +
      `        SELECT dd.bkt, ${keys.map(c => 'k.' + c + ', ').join('')}${zs}${zs ? ', ' : ''}0 FROM ${keys.length ? 'k CROSS JOIN dd' : 'dd'}\n    ) u\n    GROUP BY ${J(['bkt'].concat(keys))}\n)`;
    const x = `x AS (   -- ⑤ 期末 = 截至该桶的累计（含起点）；期初 = 期末 − 本桶变动；去掉全为 0 的行\n    SELECT ${J(['bkt'].concat(keys, sums.map(x => x[0])))}, open_amt, close_amt\n    FROM (\n` +
      `        SELECT ${J(['bkt'].concat(keys, sums.map(x => x[0])))},\n               SUM(chg_amt) ${CUM(keys)} - chg_amt AS open_amt,\n               SUM(chg_amt) ${CUM(keys)} AS close_amt\n        FROM q\n    ) c\n` +
      `    WHERE bkt <> ${PRE}\n      AND (${sums.map(x => `${x[0]} <> 0`).concat(['open_amt <> 0', 'close_amt <> 0']).join(' OR ')})\n)`;
    return `WITH ${calCte(st)}f AS (   -- ① ${srcCmt}\n${src}\n),\n${p},\n${s},\n${ddCte(st)},\n${k ? k + ',\n' : ''}${q},\n${x}`;
  }

  /* ---------- 订单报表（预收 / 预付 / 确认收入 / 确认成本）：从订单资金明细现场汇总 ---------- */
  function orderSum(meta, st, count) {
    const {U, B, dims, keys} = plan(meta, st);
    const cols = ocols(meta).filter(c => c.rc === meta.code);
    if (!cols.length) throw new Error(`${meta.name} 未配置列`);
    if (cols.some(c => c.dir || c.kind === 'item' || c.mc.includes('*'))) throw new Error(`${meta.name}：订单报表的列不带方向 / 其中项 / *（符号由归属规则决定）`);
    const snap = cols.some(c => c.kind !== 'sum');
    // 期间列：所含归属列编码的余额影响合计（带符号，与期初 / 期末同一口径）
    const sums = cols.filter(c => c.kind === 'sum').map(c => [c.n, `IF(measure_code IN (${inList(c.mc)}), balance_effect_amt, 0)`, `${c.label}（列定义：${J(c.mc, ' + ')}）`]);
    let w;
    if (snap) {
      w = ledger(st, dims, sums, 'balance_effect_amt',
        `    SELECT travel_date, ${dims.length ? J(dims) + ', ' : ''}measure_code, balance_effect_amt\n    FROM ${FACT}   -- 明细服务表：今日实时 + 历史 T+1 覆盖\n` +
        `    WHERE merchant_tenant_id = :mid AND report_code = '${meta.code}' AND travel_date > :snap_dt AND travel_date <= :d2`,
        `    SELECT ${dims.length ? J(dims) + ', ' : ''}SUM(unsettled_amt) AS amt\n    FROM ${SNAP}\n    WHERE travel_date = :snap_dt AND merchant_tenant_id = :mid AND report_code = '${meta.code}'${dims.length ? `\n    GROUP BY ${J(dims)}` : ''}`,
        '订单资金明细：本方商户 × 本报表，从快照次日取到周期末日（起点之后的余额变动也要加上）',
        '在途快照 :snap_dt 日终（按票）按所选维度汇总');
    } else {
      w = `WITH ${calCte(st)}f AS (   -- ① 订单资金明细：本方商户 × 本报表 × 统计周期，只取所选维度列\n    SELECT travel_date, ${dims.length ? J(dims) + ', ' : ''}measure_code, balance_effect_amt\n    FROM ${FACT}   -- 明细服务表：今日实时 + 历史 T+1 覆盖\n` +
        `    WHERE merchant_tenant_id = :mid AND report_code = '${meta.code}' AND travel_date BETWEEN :d1 AND :d2\n),\n` +
        `x AS (   -- ② 按时间桶 × 所选维度汇总 = 汇总明细\n    SELECT ${U ? B('travel_date') : ':d1'} AS bkt, ${dims.length ? J(dims) + ', ' : ''}${J(sums.map(([c, e]) => `SUM(${e}) AS ${c}`))}\n    FROM f${calJoin(st, 'f')}\n` +
        ((U || dims.length) ? `    GROUP BY ${J((U ? [B('travel_date')] : []).concat(dims))}\n` : '') + `    HAVING SUM(ABS(balance_effect_amt)) > 0   -- 全为 0 的组合不出行\n)`;
    }
    if (count) return {sql: `${head(meta, st, '行数预估（选维度时实时预估，> 1000 行提示减少维度，4.5）')}\n${w}\nSELECT COUNT(*) AS est_rows FROM (SELECT DISTINCT ${keys.length ? J(keys) : '1 AS one'} FROM x) t;`, params: params(st)};
    const met = cols.map(c => c.kind === 'open' ? `x.open_amt AS ${c.n}   -- ${c.label}：该桶首日前一天日终（时点值）`
      : c.kind === 'close' ? `x.close_amt AS ${c.n}   -- ${c.label}：该桶末日日终（时点值）`
      : `x.${c.n}   -- ${c.label}（${J(c.mc, ' + ')}，带符号）`);
    const [sel, js, nc] = names(meta, dims, 'x', 'x');
    const sql = `${head(meta, st, '汇总明细（小计 / 合计由前端汇总）')}\n${w}${nc.length ? ',\n' + J(nc, ',\n') : ''}\n` +
      `SELECT ${JC(outKeys(meta, st, dims, 'x').concat(sel, met, snap ? bktCols(st) : []), '       ')}\nFROM x\n${J(js, '\n')}${js.length ? '\n' : ''}`.replace(/\n$/, '') + (keys.length ? LIM : ';');
    return {sql, params: params(st)};
  }


  function orderFlows(meta, st, mode) {   // 明细页 / 金额下钻 / 期初期末下钻：三处列完全一致，一行 = 一笔业务流水 × 子单
    const dims = meta.detDims || meta.dims, p = Object.assign(params(st), {offset: ((st.page || 1) - 1) * (st.size || 20), page_size: st.size || 20});
    const qty = 'ticket_net_qty';   // 票数：售票 +、退款 −、核销不改变票数（3.4）
    const cols = `event_time, report_code, measure_code, fee_type_name, source_no, order_group_no, order_no, ticket_no, ${J(dims)}, balance_effect_amt, ${qty}, adjust_batch_no, orig_travel_date, travel_date`;
    const wh = [], notes = [], prep = [];
    let range = 'travel_date BETWEEN :d1 AND :d2', pre = '', join = '';
    if (mode === 'detail') {
      const F = st.filters || {};
      dims.forEach(c => { if (F[c] !== undefined && F[c] !== '') { wh.push(`f.${c} = :f_${c}`); p['f_' + c] = F[c]; } });
      if (F.fee_type) { wh.push('f.fee_type_name = :f_fee_type'); p.f_fee_type = F.fee_type; }
      if (F.kw) { wh.push('(f.order_no LIKE :kw OR f.source_no LIKE :kw OR f.order_group_no LIKE :kw)   -- 订单号 / 流水号，模糊匹配'); p.kw = '%' + LIKE(F.kw) + '%'; }
    } else {
      const D = st.drill, col = ocols(meta).find(c => c.n === D.col && c.rc === meta.code);
      if (!col) throw new Error('未知列 ' + D.col);
      const row = D.row || {}, U = useDate(st);
      const rowDims = Object.keys(row).filter(k => k !== 'date');
      const okDims = new Set(dims.concat(meta.dims));
      rowDims.forEach(c => { if (!okDims.has(c)) throw new Error(`下钻维度 ${c} 不在 ${meta.name} 的可用维度内`); });   // 键名会拼进 SQL，只认白名单
      if (row.date !== undefined && !/^\d{8}$/.test(String(row.date))) throw new Error('下钻日期不是 yyyyMMdd');
      rowDims.forEach(c => { wh.push(row[c] === null ? `f.${c} IS NULL` : `f.${c} = :r_${c}`); if (row[c] !== null) p['r_' + c] = row[c]; });
      const sp = drillSpan(st, row, p);
      prep.push(...sp.prep);
      if (mode === 'drill') {
        wh.unshift(`f.measure_code IN (${inList(col.mc)})   -- 被点的列：${col.label}（列定义表）`);
        range = sp.cond('travel_date');
        notes.push(`-- 下钻：${col.label}｜${D.row ? '该行维度' : '合计行（不带维度）'}｜${sp.txt}；抽屉合计 = 被点的数（7.6 #3）`);
      } else {
        const open = col.kind === 'open';
        const cut = c => open ? sp.before(c) : sp.upTo(c);   // 期初 = 桶首日前一天日终；期末 = 桶末日日终
        notes.push(`-- 下钻：${col.label} = ${open ? '桶首日前一天' : '桶末日'}日终仍在途的票，截至该日的全部资金动作；已核销 / 已退完的票正负相抵为 0 不列出；合计 = 被点的数`);
        const rf = rowDims.map(c => row[c] === null ? `\n      AND ${c} IS NULL` : `\n      AND ${c} = :r_${c}`).join('');
        prep.push(PREP(['ds_dt'], lastReady(SNAP, 'ds_dt', `biz_date ${open ? '< :b1' : '<= :b2'}`), `起点快照日：在途快照${open ? '早于桶首日' : '不晚于桶末日'}的最近一个就绪分区`));
        pre = 'WITH ' +
          `t AS (   -- 截止日日终在途的票 = 起点快照里的在途 + 快照之后到截止日的变动，按票相加不为 0${rowDims.length ? '；带该行维度' : ''}\n` +
          `    SELECT ticket_no, MIN(first_event_date) AS first_event_date\n    FROM (\n        SELECT ticket_no, unsettled_amt AS amt, first_event_date\n        FROM ${SNAP}\n` +
          `        WHERE travel_date = :ds_dt AND merchant_tenant_id = :mid AND report_code = '${meta.code}'${rf.replace(/\n {6}/g, '\n          ')}\n        UNION ALL\n` +
          `        SELECT ticket_no, balance_effect_amt, travel_date\n        FROM ${FACT}\n        WHERE travel_date > :ds_dt AND ${cut('travel_date')} AND merchant_tenant_id = :mid AND report_code = '${meta.code}'${rf.replace(/\n {6}/g, '\n          ')}\n` +
          `    ) u\n    GROUP BY ticket_no\n    HAVING SUM(amt) <> 0\n),\n`;
        range = `travel_date >= (SELECT MIN(first_event_date) FROM t) AND ${cut('travel_date')}`;
        join = '\n    JOIN t ON t.ticket_no = f.ticket_no';
        wh.length = 0;   // 维度已在 t 上过滤
      }
    }
    const [sel, js, nc] = names(meta, dims, 'g', 'g', 0);
    const g = `${pre}${pre ? '' : 'WITH '}g AS (   -- 明细是「票 × 资金动作」粒度，按业务流水 × 报表列 × 子单汇成一行（票数、金额相加）\n    SELECT MIN(f.event_time) AS event_time, f.source_no, f.measure_code, f.order_no, f.adjust_batch_no, MIN(f.orig_travel_date) AS orig_travel_date, ANY_VALUE(f.fee_type_name) AS fee_type_name, ANY_VALUE(f.order_group_no) AS order_group_no, ${J(dims.map(c => `ANY_VALUE(f.${c}) AS ${c}`))},\n` +
      `           SUM(f.${qty}) AS ticket_qty,   -- 票数\n           SUM(f.balance_effect_amt) AS amt\n    FROM (\n${IND(seg('dwd.' + meta.det[0], 'dwd.' + meta.det[1], cols, `merchant_tenant_id = :mid AND report_code = '${meta.code}' AND ${range}`), 4)}\n    ) f${join}\n` +
      (wh.length ? `    WHERE ${J(wh, '\n      AND ')}\n` : '') + `    GROUP BY f.source_no, f.measure_code, f.order_no, f.adjust_batch_no   -- 其余列在同一子单上取值相同，用 ANY_VALUE，分组键窄；以前期间调整单独成行\n)`;
    const what = {detail: '明细页', drill: '点金额下钻', snap: '点期初 / 期末下钻'}[mode];
    const sql = `${head(meta, st, what)}\n${notes.join('\n')}${notes.length ? '\n' : ''}${g}${nc.length ? ',\n' + J(nc, ',\n') : ''}\nSELECT g.event_time AS trade_time,     -- 交易时间\n       ${JCall(sel, '       ')}\n` +
      `       IF(g.adjust_batch_no = 'NONE', g.fee_type_name, CONCAT(g.fee_type_name, '（以前期间调整 ', g.orig_travel_date, '）')) AS fee_type,   -- 费用类型：付款 / 退款 / 结算；关账后更正标出原日期\n       g.source_no AS biz_flow_no,        -- 业务流水号（可复制）\n       g.order_group_no AS biz_order_no,  -- 业务订单号\n` +
      `       g.order_no AS rel_order_no,        -- 关联订单号\n       g.ticket_qty,                      -- 票数\n       g.amt                              -- 金额（带符号）\nFROM g\n${J(js, '\n')}\nORDER BY g.event_time DESC, g.source_no, g.measure_code, g.order_no, g.adjust_batch_no   -- 与分组键一致，翻页稳定不重不漏\nLIMIT :page_size OFFSET :offset;`;
    const total = `${g}\nSELECT COUNT(*) AS row_cnt, SUM(ticket_qty) AS ticket_qty, SUM(amt) AS amt FROM g;   -- 合计行与导出用全量，不随翻页（7.6 #6）`;
    return {sql, total, params: p, prep};
  }

  /* ---------- 资金报表（余额 / 费用收支） ---------- */
  function fundCols(meta) {   // 资金报表的列：列定义表里该报表的列（meta.code = BALANCE / EXPENSE）
    const cols = ocols(meta).filter(c => c.rc === meta.code);
    if (!cols.some(c => c.kind === 'sum')) throw new Error(`${meta.name} 未配置期间列`);
    if (meta.type === 'expense' && cols.some(c => c.kind === 'open' || c.kind === 'close')) throw new Error('费用收支报表没有期初 / 期末');
    return cols;
  }
  // 费用收支净额 = 各期间列按方向相加（流入 +、流出 −；不分方向的列按带符号值）
  const netOf = (cols, a) => J(cols.filter(c => c.kind === 'sum').map((c, i) => (c.dir === 'OUT' ? ' - ' : i ? ' + ' : '') + a + c.n), '').replace(/^ \+ /, '');
  function fundSum(meta, st, count) {
    const {U, B, dims, keys} = plan(meta, st);
    const cols = fundCols(meta), pc = cols.filter(c => c.kind === 'sum' || c.kind === 'item');
    if (meta.type === 'expense') {
      const fee = dims.includes('fee_item_type');
      const x = `WITH ${calCte(st)}f AS (   -- ① 资金流水明细：本方商户、归属「费用收支」的流水 × 统计周期\n    SELECT travel_date, flow_type, fee_type_name, measure_code, change_amt\n    FROM ${FLOW}   -- 明细服务表：今日实时 + 历史 T+1 覆盖\n` +
        `    WHERE merchant_tenant_id = :mid AND report_code = 'EXPENSE' AND travel_date BETWEEN :d1 AND :d2\n),\n` +
        `x AS (   -- ② 按时间桶 × 所选维度（费用项）汇总 = 汇总明细；各列取法来自列定义表\n    SELECT ${U ? B('travel_date') : ':d1'} AS bkt,\n${fee ? '           flow_type AS fee_item_type,   -- 费用项\n           MAX(fee_type_name) AS fee_item_name,   -- 费用项名称\n' : ''}` +
        `${JC(pc.map(c => `SUM(${fexpr(c)}) AS ${c.n}   -- ${fdesc(c)}`), '           ').replace(/^/, '           ')}\n    FROM f${calJoin(st, 'f')}` +
        `${U || fee ? `\n    GROUP BY ${J((U ? [B('travel_date')] : []).concat(fee ? ['flow_type'] : []))}` : ''}\n)`;
      if (count) return {sql: `${head(meta, st, '行数预估')}\n${x}\nSELECT COUNT(*) AS est_rows FROM (SELECT DISTINCT ${keys.length ? J(keys) : '1 AS one'} FROM x) t;`, params: params(st)};
      return {sql: `${head(meta, st, '汇总明细（小计 / 合计由前端汇总）')}\n${x}\nSELECT ${JC(outKeys(meta, st, dims, 'x').concat(fee ? ['COALESCE(x.fee_item_name, x.fee_item_type) AS fee_item_name   -- 费用项名称；无名称时显示编码'] : [],
        pc.map(c => `x.${c.n}   -- ${c.label}`), [`${netOf(cols, 'x.')} AS expense_net_amt   -- 费用收支净额 = 收 − 支（本行派生）`]), '       ')}\nFROM x` + (keys.length ? LIM : ';'), params: params(st)};
    }
    // 余额：期间列 / 其中项按列定义取；期初 / 期末 = 快照 + 本方账本全部流水累计（ledger）
    const sums = pc.map(c => [c.n, fexpr(c), fdesc(c)]);
    const ak = dims.includes('account_no') ? ['account_no'] : [];
    const myAcc = `account_no IN (SELECT account_no FROM ${ADIM} WHERE travel_date = :${dtp(ADIM)} AND subject_id = :mid)   -- 本方商户的账本`;
    const w = ledger(st, ak, sums, 'change_amt',
      `    SELECT travel_date, ${ak.length ? 'account_no, ' : ''}measure_code, change_amt\n    FROM ${FLOW}   -- 明细服务表：今日实时 + 历史 T+1 覆盖\n` +
      `    WHERE merchant_tenant_id = :mid AND report_code IS NOT NULL AND travel_date > :snap_dt AND travel_date <= :d2   -- report_code 非空 = 商户 / 分销商账户的流水（余额报表范围 = 本方账本全部流水）`,
      `    SELECT ${ak.length ? 'account_no, ' : ''}SUM(closing_balance_amt) AS amt\n    FROM ${ASNAP}\n    WHERE travel_date = :snap_dt\n` +
      `      AND ${myAcc}${ak.length ? '\n    GROUP BY account_no' : ''}`,
      '资金流水明细：本方商户账本的流水，从快照次日取到周期末日',
      '账户余额日快照 :snap_dt 日终（期末余额）');
    if (count) return {sql: `${head(meta, st, '行数预估')}\n${w}\nSELECT COUNT(*) AS est_rows FROM (SELECT DISTINCT ${keys.length ? J(keys) : '1 AS one'} FROM x) t;`, params: params(st)};
    const met = cols.map(c => c.kind === 'open' ? `x.open_amt AS ${c.n}   -- ${c.label}（时点值）` : c.kind === 'close' ? `x.close_amt AS ${c.n}   -- ${c.label}（时点值）` : `x.${c.n}   -- ${c.label}`);
    return {sql: `${head(meta, st, '汇总明细（小计 / 合计由前端汇总）')}\n${w}\nSELECT ${JC(outKeys(meta, st, ak, 'x').concat(met, bktCols(st)), '       ')}\nFROM x` + (keys.length ? LIM : ';') +
      `\n-- 勾稽：每行 期初 + 各期间列（流入为正、流出为负）= 期末（质量规则「勾稽 3」）；其中项是拆分，不参与`, params: params(st)};
  }


  function fundFlows(meta, st, mode) {
    const exp = meta.type === 'expense', p = Object.assign(params(st), {offset: ((st.page || 1) - 1) * (st.size || 20), page_size: st.size || 20});
    const cols = 'flow_time, account_no, flow_type, fee_type_name, report_code, measure_code, counterparty_tenant_id, counterparty_type, related_no, biz_order_no, flow_no, change_amt, balance_after_amt, travel_date';
    const wh = [exp ? "f.report_code = 'EXPENSE'" : 'f.report_code IS NOT NULL   -- 与汇总同口径：本方账本的全部流水（含待归类，余额要连续）'];
    const prep = [];
    let range = 'travel_date BETWEEN :d1 AND :d2', note = '', carry = false;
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
      if (F.kw) { wh.push('(f.flow_no LIKE :kw OR f.biz_order_no LIKE :kw OR f.related_no LIKE :kw)'); p.kw = '%' + LIKE(F.kw) + '%'; }
    } else {
      const D = st.drill, row = D.row || {}, U = useDate(st);
      const sp = drillSpan(st, row, p);
      prep.push(...sp.prep);
      if (row.account_no !== undefined) { wh.push('f.account_no = :r_account_no'); p.r_account_no = row.account_no; }
      if (row.fee_item_type !== undefined) { wh.push('f.flow_type = :r_fee_item_type'); p.r_fee_item_type = row.fee_item_type; }
      const col = fundCols(meta).find(c => c.n === D.col);
      if (!col && D.col !== 'expense_net_amt') throw new Error('未知列 ' + D.col);
      if (mode === 'snap') {
        if (!col || (col.kind !== 'open' && col.kind !== 'close')) throw new Error('期初 / 期末下钻只支持时点列');
        const open = col.kind === 'open';
        const cut = c => open ? sp.before(c) : sp.upTo(c);   // 期初 = 桶首日前一天日终；期末 = 桶末日日终
        prep.push(PREP(['ds_dt'], lastReady(ASNAP, 'ds_dt', `biz_date ${open ? '< :b1' : '<= :b2'}`), `起点快照日：账户余额快照${open ? '早于桶首日' : '不晚于桶末日'}的最近一个就绪分区`));
        range = `travel_date > :ds_dt AND ${cut('travel_date')}`;
        carry = true;
        note = `-- 下钻：该账本${open ? '桶首日前一天' : '桶末日'}日终余额 = 起点账户快照结转一行 + 快照之后到截止日的流水；不扫全部历史；合计 = 被点的数`;
      } else {
        if (col && col.kind !== 'sum' && col.kind !== 'item') throw new Error('金额下钻只支持期间列 / 其中项');
        // 与汇总列的取法同一份列定义：编码 + 方向；费用收支净额 = 全部费用收支流水
        wh.push((col ? fcond(col, 'f.') : 'TRUE') + '   -- 被点的列：' + (col ? fdesc(col) : '费用收支净额（全部费用收支流水）'));
        range = sp.cond('travel_date');
        note = `-- 下钻：${D.col}｜${D.row ? '该行维度' : '合计行'}｜${sp.txt}；抽屉合计 = 被点的数`;
      }
    }
    const cf = carry ? `\n        UNION ALL   -- 上期结转：起点账户快照（:ds_dt 日终）的余额记一行\n        SELECT CONCAT(b.travel_date, ' 23:59:59'), b.account_no, 'CARRY_FORWARD', '上期结转', 'BALANCE', 'CARRY_FORWARD', NULL, 'SELF', NULL, NULL, NULL, b.closing_balance_amt, b.closing_balance_amt, b.travel_date\n` +
      `        FROM ${ASNAP} b\n        WHERE b.travel_date = :ds_dt\n          AND b.account_no IN (SELECT account_no FROM ${ADIM} WHERE travel_date = :${dtp(ADIM)} AND subject_id = :mid)` : '';
    const f = `    SELECT *\n    FROM (\n${IND(seg('dwd.' + meta.det[0], 'dwd.' + meta.det[1], cols, `merchant_tenant_id = :mid AND ${range}`), 4)}${cf}\n    ) f\n    WHERE ${J(wh, '\n      AND ')}`;
    const sql = `${head(meta, st, {detail: '明细页', drill: '点金额下钻', snap: '点期初 / 期末下钻'}[mode])}\n${note}${note ? '\n' : ''}WITH g AS (\n${f}\n)\n` +
      `SELECT g.flow_time AS trade_time,   -- 交易时间\n       g.fee_type_name AS fee_type,   -- 费用类型\n       g.account_no,   -- 所属账本\n` +
      `       COALESCE(CASE g.counterparty_type WHEN 'CUSTOMER' THEN '散客' WHEN 'BANK' THEN '银行' WHEN 'PLATFORM' THEN '平台' WHEN 'SELF' THEN '本方' END, t.tenant_name, CAST(g.counterparty_tenant_id AS STRING)) AS counterparty_name,   -- 对方商户\n` +
      `       g.flow_no AS biz_flow_no,   -- 业务流水号\n       g.biz_order_no,   -- 业务订单号\n       g.related_no AS rel_order_no,   -- 关联订单号\n       g.change_amt AS amt,                 -- 变动金额（带符号）\n       g.balance_after_amt AS snap_balance  -- 余额：这笔之后的账户余额（快照值，5.7）\n` +
      `FROM g\nLEFT JOIN ${TDIM} t   -- 对方商户名称\n       ON t.tenant_id = g.counterparty_tenant_id AND t.travel_date = :${dtp(TDIM)} AND t.end_date = '9999-12-31'\n` +
      `ORDER BY g.flow_time DESC, g.flow_no\nLIMIT :page_size OFFSET :offset;`;
    const total = `WITH g AS (\n${f}\n)\nSELECT COUNT(*) AS row_cnt, SUM(change_amt) AS amt FROM g;`;
    return {sql, total, params: p, prep};
  }

  /* ---------- 汇总分析（二期，派生，不落表）：同样从订单资金明细 / 资金流水现场算 ---------- */
  function deriv(meta, st, count) {
    const {U, B, dims, keys} = plan(meta, st);
    const [sel, js, nc] = names(meta, dims, 'y', 'y');
    const ncs = nc.length ? ',\n' + J(nc, ',\n') : '';
    const lim = keys.length ? LIM : ';';
    const pv = (rc, col, as, l) => `SUM(IF(report_code = '${rc}', ${col}, 0)) AS ${as}   -- ${l}`;
    const yG = `    FROM x\n    GROUP BY ${J(['bkt'].concat(dims))}`;
    const dc = dims.length ? J(dims) + ', ' : '';
    if (meta.type === 'diff') {
      const w = ledger(st, ['report_code'].concat(dims), [], 'balance_effect_amt',
        `    SELECT travel_date, report_code, ${dc}balance_effect_amt\n    FROM ${FACT}   -- 明细服务表：今日实时 + 历史 T+1 覆盖\n` +
        `    WHERE merchant_tenant_id = :mid AND report_code IN ('ADV_RECEIPT', 'ADV_PAYMENT') AND travel_date > :snap_dt AND travel_date <= :d2`,
        `    SELECT report_code, ${dc}SUM(unsettled_amt) AS amt\n    FROM ${SNAP}\n    WHERE travel_date = :snap_dt AND merchant_tenant_id = :mid AND report_code IN ('ADV_RECEIPT', 'ADV_PAYMENT')\n    GROUP BY report_code${dims.length ? ', ' + J(dims) : ''}`,
        '订单资金明细：预收 + 预付两张报表的余额变动，从快照次日取到周期末日', '在途快照 :snap_dt 日终（按票）按报表 × 所选维度汇总');
      if (count) return {sql: `${head(meta, st, '行数预估')}\n${w}\nSELECT COUNT(*) AS est_rows FROM (SELECT DISTINCT ${keys.length ? J(keys) : '1 AS one'} FROM x) t;`, params: params(st)};
      return {sql: `${head(meta, st, '汇总明细（未结转差额 = 期末预收 − 期末预付，3.7；小计 / 合计由前端汇总）')}\n${w},\ny AS (   -- 报表编码转成列：一行一个 时间桶 × 所选维度\n    SELECT ${JC(['bkt'].concat(dims, [pv('ADV_RECEIPT', 'close_amt', 'adv_receipt_close_amt', '期末预收'), pv('ADV_PAYMENT', 'close_amt', 'adv_payment_close_amt', '期末预付')]), '           ')}\n${yG}\n)${ncs}\n` +
        `SELECT ${JC(outKeys(meta, st, dims, 'y').concat(sel, ['y.adv_receipt_close_amt   -- 期末预收（时点值）', 'y.adv_payment_close_amt   -- 期末预付（时点值）', 'y.adv_receipt_close_amt - y.adv_payment_close_amt AS unsettled_diff_amt   -- 未结转差额 = 期末预收 − 期末预付（勾稽 4）'], bktCols(st)), '       ')}\nFROM y\n${J(js, '\n')}${js.length ? '\n' : ''}`.replace(/\n$/, '') + lim, params: params(st)};
    }
    // 确认收入 / 确认成本 = 两张报表各自期间列的合计（期间列含哪些归属列编码取列定义表）
    const pm = rc => { const m = ocols(meta).filter(c => c.rc === rc && c.kind === 'sum').flatMap(c => c.mc); if (!m.length) throw new Error(`${rc} 未配置期间列`); return `(report_code = '${rc}' AND measure_code IN (${inList(m)}))`; };
    const w = `WITH ${calCte(st)}f AS (   -- ① 订单资金明细：确认收入 + 确认成本报表的期间列（列定义表）× 统计周期\n    SELECT travel_date, report_code, ${dc}balance_effect_amt\n    FROM ${FACT}   -- 明细服务表：今日实时 + 历史 T+1 覆盖\n` +
      `    WHERE merchant_tenant_id = :mid AND report_code IN ('REVENUE', 'COST') AND travel_date BETWEEN :d1 AND :d2\n      AND (${pm('REVENUE')} OR ${pm('COST')})\n),\n` +
      `x AS (   -- ② 按时间桶 × 报表 × 所选维度汇总\n    SELECT ${U ? B('travel_date') : ':d1'} AS bkt, report_code, ${dc}SUM(balance_effect_amt) AS confirm_amt\n    FROM f${calJoin(st, 'f')}\n    GROUP BY ${J((U ? [B('travel_date')] : []).concat(['report_code'], dims))}\n),\n` +
      `fb AS (   -- 费用收支净额：资金流水里归属「费用收支」的流水按时间桶相加（收为正、支为负，3.8）\n    SELECT ${U ? B('travel_date') : ':d1'} AS bkt, SUM(change_amt) AS expense_net_amt\n    FROM ${FLOW} f${calJoin(st, 'f')}\n` +
      `    WHERE merchant_tenant_id = :mid AND report_code = 'EXPENSE' AND travel_date BETWEEN :d1 AND :d2${U ? `\n    GROUP BY ${B('travel_date')}` : ''}\n)`;
    if (count) return {sql: `${head(meta, st, '行数预估')}\n${w}\nSELECT COUNT(*) AS est_rows FROM (SELECT DISTINCT ${keys.length ? J(keys) : '1 AS one'} FROM x) t;`, params: params(st)};
    // 两类行一起回传（row_type）：ORDER = 订单维度的汇总明细；EXPENSE = 费用收支净额（只有时间桶，没有订单维度，4.3）。
    // 前端算小计 / 合计时，只在订单维度全部汇总掉的行（或没选订单维度）上挂费用，算净利 / 净利率
    const nul = n => Array(n).fill('NULL');
    const ordCols = outKeys(meta, st, dims, 'y').concat(sel, ['y.revenue_confirm_amt   -- 确认收入', 'y.cost_confirm_amt   -- 确认成本',
      'y.revenue_confirm_amt - y.cost_confirm_amt AS gross_profit_amt   -- 订单毛利（勾稽 5）', '(y.revenue_confirm_amt - y.cost_confirm_amt) / NULLIF(y.revenue_confirm_amt, 0) AS gross_margin_rate   -- 毛利率；确认收入为 0 时为空',
      'CAST(NULL AS DECIMAL(18,6)) AS expense_net_amt   -- 费用收支净额：见 EXPENSE 行'].concat(['net_profit_amt   -- 净利：前端在订单维度全汇总的行上算 = 毛利 + 费用收支净额', 'net_margin_rate   -- 净利率：同上，÷ 确认收入'].map(x => 'CAST(NULL AS DECIMAL(18,6)) AS ' + x)));
    const feeCols = (U ? ['fb.bkt AS stat_date'] : []).concat(nul(dims.length * 2), nul(4), ['fb.expense_net_amt   -- 费用收支净额（收为正、支为负）'], nul(2));
    return {sql: `${head(meta, st, '汇总明细（订单毛利 = 确认收入 − 确认成本；净利 = 订单毛利 + 费用收支净额，3.8；小计 / 合计由前端汇总）')}\n${w},\n` +
      `y AS (   -- 报表编码转成列：一行一个 时间桶 × 所选订单维度\n    SELECT ${JC(['bkt'].concat(dims, [pv('REVENUE', 'confirm_amt', 'revenue_confirm_amt', '确认收入'), pv('COST', 'confirm_amt', 'cost_confirm_amt', '确认成本')]), '           ')}\n${yG}\n)${ncs}\n` +
      `SELECT ${JC(["'ORDER' AS row_type   -- 订单维度汇总明细"].concat(ordCols), '       ')}\nFROM y\n${J(js, '\n')}${js.length ? '\n' : ''}` +
      `UNION ALL\nSELECT ${JC(["'EXPENSE' AS row_type   -- 费用收支净额（按时间桶）"].concat(feeCols), '       ')}\nFROM fb` + lim, params: params(st)};
  }


  /* ---------- 前端汇总（参考实现）：拿汇总明细算小计 / 合计 ----------
   * SQL 只回汇总明细（一行 = 时间桶 × 所选维度）；小计 / 合计由前端按维度顺序逐层汇总，规则：
   *   期间值（本期收、流入、确认收入…）：直接相加
   *   时点值（期初 / 期末）：按日期汇总掉的层级不跨天相加——期初只加「首桶」那些行，期末只加「末桶」那些行（5.7）；
   *                          其余层级（按产品等汇总）直接相加
   *   派生值（毛利、毛利率、净额、未结转差额）：用汇总后的值重新算，不对比率求和
   *   毛利与净利：费用收支没有订单维度，只挂在订单维度全部汇总掉的行（或没选订单维度时的每一行）
   * 输入 rows：汇总明细（SQL 结果）；返回按维度顺序排好的行（明细行后跟各层小计，最后是合计），
   * 每行带 lvl（与 GROUPING_ID 同义：0 = 汇总明细行，全 1 = 合计）、g_<维度>（1 = 该维度已汇总掉）。 */
  function measures(meta) {        // [列, 类型 sum / open / close]
    if (meta.type === 'order' || meta.type === 'balance' || meta.type === 'expense') return columns(meta).map(c => [c.n, c.kind]);
    if (meta.type === 'diff') return [['adv_receipt_close_amt', 'close'], ['adv_payment_close_amt', 'close']];
    if (meta.type === 'profit') return [['revenue_confirm_amt', 'sum'], ['cost_confirm_amt', 'sum']];
    return [];
  }
  const nz = v => v === null || v === undefined ? 0 : +v;
  const div = (a, b) => b ? a / b : null;
  function derive(meta, r) {         // 派生列：小计 / 合计行上用汇总后的值重算
    if (meta.type === 'expense') r.expense_net_amt = nz(r.expense_income_amt) - nz(r.expense_out_amt);
    if (meta.type === 'diff') r.unsettled_diff_amt = nz(r.adv_receipt_close_amt) - nz(r.adv_payment_close_amt);
    if (meta.type === 'profit') {
      r.gross_profit_amt = nz(r.revenue_confirm_amt) - nz(r.cost_confirm_amt);
      r.gross_margin_rate = div(r.gross_profit_amt, nz(r.revenue_confirm_amt));
      r.net_profit_amt = r.expense_net_amt === null || r.expense_net_amt === undefined ? null : r.gross_profit_amt + nz(r.expense_net_amt);
      r.net_margin_rate = r.net_profit_amt === null ? null : div(r.net_profit_amt, nz(r.revenue_confirm_amt));
    }
    return r;
  }
  function subtotals(meta, st, rows) {
    st = Object.assign({dims: ['date'], grain: 'day'}, st);
    const U = useDate(st), dims = st.dims.filter(d => d !== 'date');
    const keys = st.dims.filter(d => d !== 'date' || U).map(d => d === 'date' ? 'stat_date' : d);
    const n = keys.length, ms = measures(meta);
    // 首 / 末桶取 SQL 回传的 first_bkt / last_bkt（来自日期维度表的桶清单），前端不推算日期
    const first = rows.length ? rows[0].first_bkt : null, last = rows.length ? rows[0].last_bkt : null;
    const fees = meta.type === 'profit' ? rows.filter(r => r.row_type === 'EXPENSE') : [];
    const data = meta.type === 'profit' ? rows.filter(r => r.row_type !== 'EXPENSE') : rows.slice();
    const label = k => k === 'stat_date' ? 'stat_date' : (data.length && (k + '_name') in data[0]) ? k + '_name' : k === 'fee_item_type' ? 'fee_item_name' : k;
    const fee = (r, L) => {          // 费用收支净额：订单维度全部汇总掉才挂
      if (meta.type !== 'profit') return;
      const allOrd = dims.every(d => keys.indexOf(d) >= L);
      if (!allOrd) { r.expense_net_amt = null; return; }
      const dateOn = U && keys.indexOf('stat_date') < L;
      r.expense_net_amt = fees.filter(f => !dateOn || f.stat_date === r.stat_date).reduce((a, f) => a + nz(f.expense_net_amt), 0);
    };
    const cmp = (a, b) => a === b ? 0 : a === null || a === undefined ? -1 : b === null || b === undefined ? 1 : (typeof a === 'number' && typeof b === 'number' ? a - b : String(a) < String(b) ? -1 : 1);
    const agg = (grp, L) => {        // 前 L 个键保留、其余汇总掉
      const r = {lvl: (1 << (n - L)) - 1};
      keys.forEach((k, i) => {
        r['g_' + k] = i >= L ? 1 : 0;
        r[k] = i >= L ? null : grp[0][k];
        if (label(k) !== k) r[label(k)] = i >= L ? (L === 0 ? '合计' : '小计') : grp[0][label(k)];
        else if (i >= L && k !== 'stat_date') r[k] = L === 0 ? '合计' : '小计';
      });
      const dateGone = U && keys.indexOf('stat_date') >= L;
      ms.forEach(([c, kind]) => {
        const use = !dateGone || kind === 'sum' ? grp : grp.filter(x => x.stat_date === (kind === 'open' ? first : last));
        r[c] = use.reduce((a, x) => a + nz(x[c]), 0);
      });
      fee(r, L);
      return derive(meta, r);
    };
    const out = [];
    const walk = (grp, depth) => {
      if (depth === n) { grp.forEach(x => { const r = Object.assign({lvl: 0}, x); keys.forEach(k => { r['g_' + k] = 0; }); fee(r, n); out.push(derive(meta, r)); }); return; }
      const k = keys[depth], m = new Map();
      grp.slice().sort((a, b) => cmp(a[k], b[k])).forEach(x => { const v = JSON.stringify(x[k] === undefined ? null : x[k]); if (!m.has(v)) m.set(v, []); m.get(v).push(x); });
      m.forEach(g => { walk(g, depth + 1); if (depth + 1 < n) out.push(agg(g, depth + 1)); });
    };
    if (!data.length) return [];
    walk(data, 0);
    if (n) out.push(agg(data, 0));
    return out;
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

  /* 前置查询的公共部分：主 SQL 用到哪些「随数据就绪而变」的参数，就从数仓取哪些，顺序即执行顺序 */
  function commonPrep(o) {
    const all = o.sql + '\n' + (o.total || ''), out = [];
    const dts = [...new Set(all.match(/:dt_dim_\w+/g) || [])].map(x => x.slice(1)).sort();
    if (dts.length) {   // 分区维表：用到的每张维表各取自己在登记表里最近 READY 的分区（服务副本只保留最近几个就绪分区，所以不取共同日期）
      out.push(PREP(dts, 'SELECT ' + dts.map((k, i) => `${i ? '       ' : ''}MAX(IF(table_name = 'dim.${k.slice(3)}', biz_date, NULL)) AS ${k}${i < dts.length - 1 ? ',' : ''}` +
        (i ? '' : '   -- 每张维表各取自己最近 READY 的分区；从未就绪的取到空，报错')).join('\n') +
        `\nFROM ${RDY}\nWHERE table_name IN (${J(dts.map(k => `'dim.${k.slice(3)}'`))}) AND ready_status = 'READY'`,
        '维表分区：所用每张维表各自最近就绪的分区', true, '维表未就绪，请稍后再查'));
    }
    const m = all.match(/FROM (\S+)\s*\n\s*WHERE travel_date = :snap_dt/);
    if (m) out.push(PREP(['snap_dt'], lastReady(m[1], 'snap_dt', 'biz_date < :d1'), '期初起点快照日：早于周期首日的最近一个就绪分区'));
    const rt = [...new Set(all.match(/\bdwd\.dwd_\w+_r_(?:di|df|min)\b/g) || [])].sort();
    if (rt.length) out.push(PREP(['final_dt'], `SELECT MIN(biz_date) AS final_dt   -- 离线定版至：该日及以前是 T+1 定版数据，之后是今日实时（页面「数据截至」）\nFROM (\n    SELECT table_name, MAX(biz_date) AS biz_date\n    FROM ${RDY}\n` +
      `    WHERE table_name IN (${J(rt.map(t => `'${t}'`))}) AND ready_status = 'READY'\n    GROUP BY table_name\n) t`, '离线定版至（仅展示，不进主 SQL）'));
    if (rt.length) out.push(PREP(['closed_to'], `SELECT MAX(period_end_date) AS closed_to   -- 已关账至：该日及以前为已关期间，数据只读（页面标注；更正以「以前期间调整」计入当期）\nFROM ${CLS}\n` +
      `WHERE table_name IN (${J(rt.map(t => `'${t}'`))}) AND close_status = 'CLOSED'`, '已关账至（仅展示，不进主 SQL）'));
    return out;
  }

  function build(meta, st) {
    const o = build0(meta, st);
    o.prep = commonPrep(o).concat(o.prep || []);
    o.sql = fmt(o.sql);
    if (o.total) o.total = fmt(o.total);
    o.prep.forEach(x => { x.sql = fmt(x.sql); });
    return o;
  }

  /* 前置查询结果并入参数（服务端 / 测试共用）：row = 该条前置查询的第 1 行；need 且为空时报错，不执行主 SQL */
  function applyPrep(x, row, p) {
    x.out.forEach(k => {
      const v = row ? row[k] : null;
      if (x.need && (v === null || v === undefined)) throw new Error(x.err || `${k} 取不到`);
      p[k] = v === undefined ? null : v;
    });
    return p;
  }

  function build0(meta, st) {
    st = Object.assign({dims: ['date'], grain: 'day', view: 'sum', filters: {}}, st);
    if (st.grain !== 'day' && st.grain !== 'month') throw new Error('时间粒度只有按日 / 按月（7.6）');
    // 日期一律校验成合法的 yyyyMMdd 再进 SQL（会写进注释、时间桶清单，不能带任何其它字符）
    const okD = x => typeof x === 'string' && /^\d{8}$/.test(x) && fromD(toD(x)) === x;
    ['d1', 'd2'].forEach(k => { if (st[k] !== undefined && st[k] !== null && !okD(st[k])) throw new Error(`${k} 不是合法日期（yyyyMMdd）`); });
    if (!okD(st.d1) || !okD(st.d2)) throw new Error('统计周期必填（yyyyMMdd）');
    if (st.d1 > st.d2) throw new Error('开始日期不能晚于结束日期');
    if (!Array.isArray(st.dims) || st.dims.some(d => typeof d !== 'string')) throw new Error('维度格式不对');
    if (meta.type === 'unclassified') return {sql: `-- 待归类资金流水异常清单（5.5）：资金流水明细里没命中归属规则的流水；补规则后重跑当日即回归正常报表\nSELECT flow_time AS trade_time,   -- 交易时间\n       flow_no,   -- 流水号\n       account_no,   -- 账本\n       flow_type,   -- 流水类型\n       fee_item_code,   -- 费用项\n       frozen_event_type,   -- 冻结事件（解冻流水）\n       change_amt,   -- 变动金额\n       related_no   -- 关联业务号\nFROM ${FLOW}   -- 明细服务表：今日实时 + 历史 T+1 覆盖\nWHERE merchant_tenant_id = :mid AND report_code = 'UNCLASSIFIED' AND travel_date BETWEEN :d1 AND :d2\nORDER BY flow_time DESC, flow_no   -- 加流水号，翻页稳定\nLIMIT :page_size OFFSET :offset;`, total: `SELECT COUNT(*) AS row_cnt, SUM(change_amt) AS amt\nFROM ${FLOW}\nWHERE merchant_tenant_id = :mid AND report_code = 'UNCLASSIFIED' AND travel_date BETWEEN :d1 AND :d2;`,
      params: Object.assign(params(st), {page_size: st.size || 20, offset: ((st.page || 1) - 1) * (st.size || 20)})};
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
      return a + (v === null || v === undefined ? 'NULL' : typeof v === 'number' ? String(v) : `'${String(v).replace(/\\/g, '\\\\').replace(/'/g, "''")}'`);   // 反斜杠先转义（StarRocks 按 MySQL 规则把 \\ 当转义符）
    });
  }

  /* 界面用：可点的列、可切的视图、默认维度 */
  function columns(meta) {
    if (meta.type === 'order') return ocols(meta).filter(c => c.rc === meta.code).map(c => ({n: c.n, label: c.label, kind: c.kind}));
    if (meta.type === 'balance' || meta.type === 'expense')   // 列定义表的列；其中项按期间值汇总；费用收支净额是本行派生
      return fundCols(meta).map(c => ({n: c.n, label: c.label, kind: c.kind === 'item' ? 'sum' : c.kind}))
        .concat(meta.type === 'expense' ? [{n: 'expense_net_amt', label: '费用收支净额', kind: 'sum'}] : []);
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

  const api = {build, bind, applyPrep, colQuery, colsFrom, columns, views, defaults, VIEWN, detailCols, detailFilters, dimName, subtotals, measures, MAXROWS};
  if (typeof module !== 'undefined' && module.exports) module.exports = api; else root.FINSQL = api;
})(typeof window !== 'undefined' ? window : this);
