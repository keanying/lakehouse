// [INPUT]: 3.0 指标白名单、查询周期和商户范围。
// [OUTPUT]: 模拟交易聚合、去重、渠道分组及数据截止日。
// [POS]: 指标、问数、SQL 和 API 预览共用一组样本。
// [PROTOCOL]: Update this header on change, then check AGENTS.md
class Trade extends DCLogic {
mTrade({sel, per = '本月', dim = '商户', f = false, rt = false, tenants = [1001,1002,1003]}) {
  const metrics = {
    A007: ['支付金额', '元', '成交金额，不扣退款'],
    A008: ['支付买家数', '人', '排除占位买家，按买家集合去重'],
    A005: ['支付子单数', '单', '首次变为 PAID 的子单数'],
    A025: ['退款金额', '元', '退款完成的金额'],
    A021: ['核销金额', '元', '成功核销票对应的分摊单价']
  };
  const channel = dim === '渠道类型' || f;
  const payOnly = sel.length === 1 && sel[0] === 'A007';
  const live = rt && payOnly && !channel && !['上月','上周'].includes(per);
  const periods = {
    当日: [354,354], 本周: [348,354], 上周: [341,347], 本月: [335,354],
    上月: [305,334], '近 30 日': [325,354], 本年: [1,354]
  };
  let [start,end] = periods[per];
  if (end === 354 && !live) {
    end--;
    if (['当日','近 30 日'].includes(per)) start--;
  }
  const iso = n => new Date(Date.UTC(2026,0,n)).toISOString().slice(0,10);
  const days = end - start + 1;
  const stores = ['示例景区 A','示例景区 B','示例乐园 C'];
  const channels = ['小程序','H5','PC','线下','API'];
  const names = dim === '商户' ? stores.filter((_,i)=>tenants.includes(1001+i)) : f ? channels.slice(0,1) : channels;
  const bucket = () => ({A007:0,A005:0,A025:0,A021:0,buyers:new Set()});
  const groups = names.map(bucket);
  const total = bucket();
  for (let day=start; day<=end; day++) {
    stores.forEach((name,i)=>{
      if (!tenants.includes(1001+i)) return;
      channels.forEach((ch,j)=>{
        if (f && j !== 0) return;
        const n = (4-i)*(6-j)*(day%7+3);
        const group = groups[names.indexOf(dim === '商户' ? name : ch)];
        for (const b of [group,total]) {
          b.A007 += n * (100 + j);
          b.A005 += n;
          b.A025 += (n % 11) * 100;
          b.A021 += (n - n % 11) * 100;
          if (sel.includes('A008')) {
            for (let k=0; k<n; k++) b.buyers.add((day*97+i*79+j*11+k)%1531);
          }
        }
      });
    });
  }
  const values = b => ({A007:b.A007,A005:b.A005,A025:b.A025,A021:b.A021,A008:b.buyers.size});
  const source = channel ? 'ads_ord_channel_sales_structure_di · 渠道列转行' :
    live ? '离线 + 今日 pay_today_amt' : 'ads_ord_tenant_trade_overview_di';
  const reason = sel.includes('A008') ? '买家按跨日集合去重，仅支持离线商户口径' :
    channel ? '按渠道金额列取数，仅支持离线 A007' :
    !payOnly ? '组合指标统一取离线定版' : live ? '今日实时，往日定版' : '离线定版';
  return {metrics, periods, days, names, live, payOnly, source, reason,
    range: iso(start)+' 至 '+iso(end), asof: iso(end)+(live?' 10:42':' 定版'),
    totals: values(total), items: groups.map(values)};
}
}
