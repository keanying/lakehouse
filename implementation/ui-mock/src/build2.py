# [INPUT]: NAV、parts 页面片段和本地预览脚本。
# [OUTPUT]: 画布页面和可双击的本地原型。
# [POS]: 统一注入响应式分组导航、本机存储和可展开说明。
# [PROTOCOL]: Update this header on change, then check AGENTS.md
import sys, os, re
from itertools import count

from pathlib import Path
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NAV = [
    (None, [('Main', '工作台')]),
    ('PDQ 即席自助', [('PdqHome', '查询首页'), ('PdqMetric', '指标查询'), ('PdqDataset', '数据集浏览'), ('PdqSql', 'SQL 查询'), ('PdqAsk', '智能问数'), ('PdqMine', '我的查询')]),
    ('PDT 标签中心', [('PdtMetrics', '指标目录'), ('PdtEdit', '新建指标'), ('PdtReview', '评审台'), ('PdtElements', '元素管理'), ('PdtSynonym', '同义词'), ('PdtFeedback', '问题反馈'), ('PdtLineage', '血缘追溯'), ('PdtTags', '标签目录'), ('PdtTagEdit', '标签定义'), ('PdtCrowd', '人群圈选'), ('PdtCrowdPkg', '人群包')]),
    ('PDD 数据服务', [('PddDatasets', '数据集'), ('PddApis', 'API 管理'), ('PddPublish', 'API 编辑'), ('PddApps', '应用管理'), ('PddStats', '调用统计'), ('PddAudit', '审计查询')]),
]

CSS = r"""*{box-sizing:border-box}
:focus-visible{outline:3px solid #1644bf;outline-offset:3px}
:disabled{cursor:not-allowed}
.card{background:#fff;border:1px solid #e5ebf5;border-radius:10px;padding:16px;box-sizing:border-box;min-width:0}
.ttl{margin:0;font-size:14px;font-weight:600;color:#243450;display:flex;align-items:center;gap:6px}
.btn{height:32px;padding:0 14px;border-radius:6px;border:1px solid #becada;background:#fff;font:inherit;font-size:13px;color:#435370;cursor:pointer;display:inline-flex;align-items:center;gap:6px;text-decoration:none;box-sizing:border-box;white-space:nowrap}
.btn.pri{background:#1d4ed8;border-color:#1d4ed8;color:#fff}
.chip{height:28px;padding:0 12px;border-radius:999px;border:1px solid #becada;background:#fff;font:inherit;font-size:12px;color:#435370;cursor:pointer;display:inline-flex;align-items:center;gap:4px;white-space:nowrap}
.chip.on{border-color:#1d4ed8;background:#eef2ff;color:#1d4ed8}
.st{display:inline-block;padding:0 8px;border-radius:4px;font-size:12px;line-height:20px;white-space:nowrap}
.ok{background:#e8f7ef;color:#137a4b}.wa{background:#fff4e5;color:#a35200}.ba{background:#fdecec;color:#b42318}.in{background:#eef2ff;color:#1d4ed8}.mu{background:#f1f4fa;color:#5b6b85}
.inp{height:34px;padding:0 10px;border:1px solid #8494ad;border-radius:6px;font:inherit;font-size:13px;color:#243450;background:#fff;box-sizing:border-box;min-width:0}
.t{width:100%;border-collapse:separate;border-spacing:0;overflow:clip;font-size:13px}
.t th,.t td{padding:10px 12px;border-bottom:1px solid #eef2f8;text-align:left;font-weight:400;color:#243450}
.t thead th{background:#f7f9fd;color:#5b6b85;font-weight:600;font-size:12px}
.t tbody tr:last-child td,.t tbody tr:last-child th{border-bottom:0}
.code{margin:0;padding:12px 14px;background:#f7f9fd;border:1px solid #eef2f8;border-radius:8px;color:#243450;font:12px/1.7 Consolas,'JetBrains Mono',monospace;white-space:pre;overflow-x:auto}
.mut{color:#5b6b85}.num{text-align:right;font-variant-numeric:tabular-nums}.up{color:#137a4b}.dn{color:#b42318}.mono{font-family:Consolas,monospace;font-size:12px}
.tabs{display:inline-flex;gap:2px;padding:3px;background:#f1f4fa;border-radius:8px}
.tabs button,.tabs a{border:0;background:none;padding:4px 12px;border-radius:6px;font:inherit;font-size:13px;color:#5b6b85;cursor:pointer;text-decoration:none}
.tabs .on{background:#fff;color:#1d4ed8;box-shadow:0 1px 2px rgba(36,52,80,.1)}
.toast{position:fixed;top:14px;left:50%;transform:translateX(-50%);z-index:50;background:#243450;color:#fff;padding:8px 16px;border-radius:8px;font-size:13px;box-shadow:0 6px 20px rgba(36,52,80,.25)}
.ck{cursor:pointer}.ck:hover td,.ck:hover th{background:#f9fbff}.rs td,.rs th{background:#f0f5ff !important}
.btn[disabled]{opacity:.45;cursor:not-allowed}.lk{color:#1d4ed8;text-decoration:none;cursor:pointer;background:none;border:0;font:inherit;padding:0}
body{margin:0;background:#f5f7fb;color:#162943}
.shell{display:grid;grid-template-columns:196px minmax(0,1fr);min-height:100vh;font:14px/1.55 "PingFang SC","Microsoft YaHei","Noto Sans SC",system-ui,sans-serif}
.nav{background:#fff;border-right:1px solid #e3e8ef;position:sticky;top:0;height:100vh;overflow:auto;scrollbar-width:thin;padding:16px 12px}
.brand{font-size:16px;font-weight:700;display:flex;align-items:center;gap:9px;margin:2px 6px 20px}
.brand i{display:flex;gap:3px;align-items:end;justify-content:center;background:#1d4ed8;border-radius:9px;width:30px;height:30px;padding:7px 6px}
.brand i:before,.brand i:after,.brand b{content:"";display:block;width:4px;height:9px;background:white;border-radius:3px}
.brand b{height:16px}.brand i:after{height:12px}
.nav a{display:flex;align-items:center;gap:10px;padding:7px 12px;border-radius:7px;font-size:14px;color:#40516b;text-decoration:none}
.nav a:hover,.li:hover{background:#f5f8ff}.nav a.on{background:#eaf0ff;color:#1747bd;font-weight:600}
.nav a.on:after{content:"";width:6px;aspect-ratio:1;background:currentColor;border-radius:50%;margin-left:auto}
.nav summary{display:flex;align-items:center;justify-content:space-between;font-size:12px;color:#566985;cursor:pointer;padding:12px 10px 8px;list-style:none;font-weight:600}
.nav summary::-webkit-details-marker{display:none}
.nav summary:after{content:"";border:solid currentColor;border-width:0 1.5px 1.5px 0;width:6px;height:6px;transform:rotate(-45deg)}
.nav details[open]>summary:after{transform:rotate(45deg)}
.nav-menu>summary{display:none}
.nav .nav-block{margin-top:8px;border-top:1px solid #eef1f7}
.nav .nav-block a{padding-left:20px}
.shell main{width:100%;max-width:1680px;margin:0 auto;min-width:0;padding:24px 28px;display:flex;flex-direction:column;gap:18px}
.shell main>header,.actions,.row,.between,.heading{display:flex;flex-wrap:wrap;align-items:center;gap:10px}
.shell main>header,.between{justify-content:space-between}
.shell main>header{row-gap:12px;margin-bottom:2px}
.heading h1{margin:0;font-size:23px;line-height:1.4;letter-spacing:-.4px}
.crumb{color:#5b6b85;font-size:12px;margin-bottom:3px}
.sandbox{display:inline-flex;align-items:center;font-size:12px;line-height:1.4;color:#5b6b85;gap:2px}
.actions{gap:8px}
.tip{width:24px;height:24px;padding:0;display:inline-grid;place-items:center;border:0;background:none;cursor:help;vertical-align:middle;flex:none}
.tip span{display:grid;place-items:center;border-radius:50%;width:16px;height:16px;border:1.4px solid currentColor;color:#526990;font:700 12px/1 system-ui;background:#fff}
.tip:hover span,.tip[aria-expanded="true"] span{color:#fff;background:#1d4ed8;border-color:#1d4ed8}
.hint{position:fixed;inset:auto;margin:0;left:var(--hx,12px);top:var(--hy,60px);z-index:1000;width:min(296px,calc(100vw - 24px));max-height:calc(100vh - 32px);overflow:auto;padding:13px 15px;border:1px solid #dae2ef;border-radius:10px;box-shadow:0 6px 26px #1b355326;background:#fff;color:#384e6b;font:400 13px/1.65 "Microsoft YaHei",system-ui,sans-serif;white-space:normal;overflow-wrap:anywhere;text-align:left}
.hint strong{display:block;color:#162943;font-size:14px;margin-bottom:4px}
.hint:not([data-shown]){display:none}
.hint:popover-open{display:block}
details.fold summary{cursor:pointer;color:#314c78;font-size:14px;font-weight:600}
details.fold[open] summary{margin-bottom:12px}
.scope{color:#506382;font-size:13px;display:inline-flex;gap:4px;align-items:center}
.note{font-size:13px;padding:9px 12px;background:#fff5de;color:#8c4903;border-radius:7px}
.empty{color:#596b86;font-size:13px;text-align:center;padding:20px 10px}
.form-head{display:flex;align-items:center;gap:6px;color:#243450;font-size:14px;font-weight:600;margin:0}
.kpi b{letter-spacing:-.65px}
.t .num{text-align:right}
.t th,.t td{vertical-align:middle}
.t td.mono,.dl dd,.mono{overflow-wrap:anywhere}
.record-list{container-type:inline-size}
@container(max-width:600px){
.record-list .t{display:block;min-width:0!important}
.record-list .t thead{position:absolute;clip-path:inset(50%);width:1px;height:1px;overflow:hidden;white-space:nowrap}
.record-list .t thead tr{display:table-row}
.record-list .t tbody{display:block}
.record-list .t tr{display:grid;gap:5px 10px;align-items:center;padding:11px 12px;border-top:1px solid #edf1f8}
.record-list .t tr:hover{background:#f9fbff}.record-list .t tr.rs{background:#f0f5ff}
.record-list .t tr>*{border:0;padding:0;font-size:12px;color:#52647f;min-width:0}
.record-list .t .lk{text-align:left;max-width:100%;overflow-wrap:anywhere}
.record-list .t .record-name{color:#162943;font-size:14px;font-weight:600}
}
.shell .tabs{max-width:100%;flex-wrap:wrap;align-items:center}
.tabs .on{font-weight:600}
.shell .btn:not([disabled]):hover,.shell .chip:not(.on):hover{background:#f2f6ff;color:#1644bf;border-color:#8aa4e5}
.shell .btn.pri:not([disabled]):hover{background:#153ea8;color:white}
button,.btn,.chip,a{touch-action:manipulation}
input[type=checkbox],input[type=radio]{accent-color:#1d4ed8}
.shell .card{box-shadow:0 2px 4px #142a5204}
.shell .toast{max-width:calc(100vw - 24px);width:max-content}
.row small{font-size:12px;color:#5b6b85}
@media(max-width:1040px){.shell{grid-template-columns:166px minmax(0,1fr)}.shell main{padding:18px}.nav{padding:14px 8px}.brand{font-size:14px}}
@media(max-width:820px){
.shell{display:block}.nav{position:relative;height:auto;padding:12px 14px;border:0;border-bottom:1px solid #e3e8ef}
.brand{margin:0}.nav a,.nav summary{font-size:14px;padding:8px;min-height:38px}
.nav-menu>summary{display:flex;position:absolute;right:14px;top:7px;gap:10px;padding:7px 13px;color:#1747bd;background:#f0f5ff;border-radius:7px}
.nav-menu>a{margin-top:12px}.nav .nav-block{margin-top:2px}
.nav .nav-block a{display:inline-flex;padding:8px 10px}
.shell main{padding:16px;gap:14px}.shell main>div,.shell main>section,.shell main>aside{max-width:100%}
.shell .card{max-width:100%;overflow-x:auto}.shell main :is(section,aside,fieldset){min-width:0}
}
@media(max-width:560px){
.shell main{padding:12px}.shell .card{padding:12px}.shell .heading h1{font-size:21px}
.shell .actions:empty{display:none}.shell .actions:not(:has(>.scope:only-child)){flex:1 1 100%}.shell main :is(div,header)[style*="display: flex"]{flex-wrap:wrap}
.shell main>div[style*="repeat(auto-fit"]{grid-template-columns:minmax(0,1fr)!important}
.shell .inp{max-width:100%}.shell main .btn{padding:0 10px}.shell .actions .btn.pri{margin-left:auto}
}
@media(pointer:coarse){.shell .btn,.shell .chip,.shell .tip,.shell .tabs button,.shell .nav a,.shell .nav summary{min-height:40px}.shell .tip{width:35px}.shell .inp{font-size:16px}}"""



COMMON = """componentDidMount() {
this._h = () => this.setState({ db: this.mLoad() });
this._h();
if (this.restore) this.restore(this.mLoad());
window.addEventListener('storage', this._h);
}
componentWillUnmount() {
window.removeEventListener('storage', this._h);
clearTimeout(this.confirmTimer);
clearTimeout(this._t);
}
mLoad() {
try { return JSON.parse(localStorage.getItem('pft_mock_v2') || '{}'); } catch (e) { return {}; }
}
mSave(patch) {
const d = Object.assign(this.mLoad(), patch);
try { localStorage.setItem('pft_mock_v2', JSON.stringify(d)); } catch (e) { this.mToast('本地存储不可用，未保存'); return false; }
this.setState({ db: d });
return true;
}
mDb() {
return (this.state && this.state.db) || {};
}
mToast(t) {
this.setState({ toast: t });
clearTimeout(this._t);
this._t = setTimeout(() => this.setState({ toast: '' }), 2600);
}
mS(def) {
return Object.assign({}, def, this.state || {});
}
renderVals() {
const v = this.vals() || {};
v.toast = (this.state && this.state.toast) || '';
return v;
}
"""


def nav_html(active):
    out = ['<div class="brand"><i aria-hidden="true"><b></b></i>票付通数据平台</div>',
           '<details class="nav-menu" open><summary>菜单</summary>']
    for group, items in NAV:
        if group:
            key, label = group.split(' ', 1)
            expanded = ' open' if active in dict(items) or (active == 'Main' and key == 'PDQ') else ''
            out.append(f'<details class="nav-block"{expanded}><summary>{label} · {key}</summary>')
        for f, label in items:
            cls = ' class="on" aria-current="page"' if f == active else ''
            out.append(f'<a{cls} href="{f}.dc.html">{label}</a>')
        if group:
            out.append('</details>')
    out.append('</details>')
    return '\n'.join(out)


def help_buttons(html):
    # 保留提示位置。按钮和说明成对出现，避免悬停提示被滚动容器截断。
    ids = count(1)

    def button(match):
        title, note = match.groups()
        title = title or '查看说明'
        key = f'help-{next(ids)}'
        return (f'<button type="button" class="tip" aria-label="{title}" aria-expanded="false" '
                f'aria-controls="{key}" popovertarget="{key}"><span aria-hidden="true">!</span></button>'
                f'<span id="{key}" class="hint" popover="auto" role="note"><strong>{title}</strong>{note}</span>')

    return re.sub(r'<span class="tip"(?: data-label="([^"]*)")? title="([^"]*)">!</span>', button, html)


def build(name):
    raw = open(f'{ROOT}/src/parts/{name}.html', encoding='utf-8').read().replace('\n===\n===\n', '\n===\n\n===\n')
    head, _, rest = raw.partition('\n===\n')
    meta = dict(l.split(':', 1) for l in head.strip().split('\n') if ':' in l)
    title = meta['TITLE'].strip()
    crumb = meta.get('CRUMB', '').strip()
    h = meta.get('H', '1080').strip()
    parts = rest.split('\n===\n')
    css = parts[0].strip()
    body = parts[1].strip() if len(parts) > 1 else ''
    script = parts[2].strip() if len(parts) > 2 else "class Component extends DCLogic {\nvals() {\nreturn {};\n}\n}"
    script = script.replace('renderVals()', 'vals()', 1)
    script = script.replace('class Component extends DCLogic {', 'class Component extends DCLogic {\n' + COMMON, 1)
    if name in {'Main', 'PdqMetric', 'PdqAsk', 'PdqHome', 'PdqSql', 'PddApis'}:
        trade = (Path(ROOT) / 'src/trade.js').read_text(encoding='utf-8')
        methods = trade.split('class Trade extends DCLogic {', 1)[1].rsplit('}', 1)[0]
        script = script.replace('class Component extends DCLogic {', 'class Component extends DCLogic {' + methods, 1)
    actions = meta.get('ACTIONS', '').strip()
    crumb_html = f'<div class="crumb">{crumb}</div>' if crumb else ''
    html = f'''<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<title>{title}</title>
<script src="./support.js"></script>
</head>
<body>
<x-dc>
<helmet>
<style>
{CSS}
{css}
</style>
</helmet>
<div class="shell">
<nav class="nav" aria-label="主菜单">
{nav_html(name)}
</nav>
<main>
<header>
<div>{crumb_html}<div class="heading"><h1>{title}</h1><span class="sandbox">演示<span class="tip" data-label="演示环境" title="数据日期为 2026 年 12 月 20 日。商户、金额和审批均为模拟数据。操作仅保存在当前浏览器，不会访问生产服务。">!</span></span></div></div>
<div class="actions">{actions}</div>
</header>
<sc-if value="{{{{toast}}}}" hint-placeholder-val="{{{{ false }}}}"><div class="toast" role="status">{{{{toast}}}}</div></sc-if>
{body}
</main>
</div>
</x-dc>
<script type="text/x-dc" data-dc-script data-props='{{"$preview":{{"width":1440,"height":{h}}}}}'>
{script}
</script>
</body>
</html>
'''
    html = help_buttons(html)
    open(f'{ROOT}/pages/{name}.dc.html', 'w', encoding='utf-8').write(html)
    return len(html)


if __name__ == '__main__':
    for n in sys.argv[1:] or [n for _, group in NAV for n, _ in group]:
        print(n, build(n))
    from preview import bundle
    bundle(Path(ROOT), NAV)
