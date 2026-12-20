import sys, os, re, json

import os
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NAV = [
    (None, [('Main', '总览')]),
    ('PDQ 即席自助', [('PdqHome', '首页'), ('PdqMetric', '指标查询'), ('PdqDataset', '数据集浏览'), ('PdqSql', 'SQL 查询'), ('PdqAsk', '智能问数'), ('PdqMine', '我的')]),
    ('PDT 标签中心', [('PdtMetrics', '指标目录'), ('PdtEdit', '新建指标'), ('PdtReview', '评审台'), ('PdtElements', '元素管理'), ('PdtSynonym', '同义词'), ('PdtFeedback', '回流待办'), ('PdtLineage', '血缘追溯'), ('PdtTags', '标签目录'), ('PdtTagEdit', '标签定义'), ('PdtCrowd', '人群圈选'), ('PdtCrowdPkg', '人群包')]),
    ('PDD 数据服务', [('PddDatasets', '数据集'), ('PddApis', 'API 管理'), ('PddPublish', 'API 编辑'), ('PddApps', '应用管理'), ('PddStats', '调用统计'), ('PddAudit', '审计查询')]),
]

CSS = r"""body{margin:0;background:#f5f7fb}
.nav a{display:block;padding:6px 12px;border-radius:6px;color:#435370;text-decoration:none;font-size:13px}
.nav a:hover{background:#f1f4fa}.nav a.on{background:#eef2ff;color:#2c65f5;font-weight:600}
.nav h3{margin:12px 12px 4px;font-size:11px;font-weight:600;color:#5b6b85}
.card{background:#fff;border:1px solid #e5ebf5;border-radius:10px;padding:16px;box-sizing:border-box;min-width:0}
.ttl{margin:0;font-size:14px;font-weight:600;color:#243450;display:flex;align-items:center;gap:6px}
.btn{height:32px;padding:0 14px;border-radius:6px;border:1px solid #dce4f3;background:#fff;font:inherit;font-size:13px;color:#435370;cursor:pointer;display:inline-flex;align-items:center;gap:6px;text-decoration:none;box-sizing:border-box;white-space:nowrap}
.btn.pri{background:#2c65f5;border-color:#2c65f5;color:#fff}
.chip{height:28px;padding:0 12px;border-radius:999px;border:1px solid #dce4f3;background:#fff;font:inherit;font-size:12px;color:#435370;cursor:pointer;display:inline-flex;align-items:center;gap:4px;white-space:nowrap}
.chip.on{border-color:#2c65f5;background:#eef2ff;color:#2c65f5}
.st{display:inline-block;padding:0 8px;border-radius:4px;font-size:12px;line-height:20px;white-space:nowrap}
.ok{background:#e8f7ef;color:#137a4b}.wa{background:#fff4e5;color:#a35200}.ba{background:#fdecec;color:#b42318}.in{background:#eef2ff;color:#2c65f5}.mu{background:#f1f4fa;color:#5b6b85}
.tip{display:inline-flex;align-items:center;justify-content:center;width:15px;height:15px;border-radius:50%;border:1px solid #9aa8bf;color:#5b6b85;font-size:10px;font-weight:700;cursor:help;flex:none}
.inp{height:32px;padding:0 10px;border:1px solid #dce4f3;border-radius:6px;font:inherit;font-size:13px;color:#243450;background:#fff;box-sizing:border-box;min-width:0}
.t{width:100%;border-collapse:separate;border-spacing:0;overflow:clip;font-size:13px}
.t th,.t td{padding:10px 12px;border-bottom:1px solid #eef2f8;text-align:left;font-weight:400;color:#243450}
.t thead th{background:#f7f9fd;color:#5b6b85;font-weight:600;font-size:12px}
.t tbody tr:last-child td,.t tbody tr:last-child th{border-bottom:0}
.code{margin:0;padding:12px 14px;background:#f7f9fd;border:1px solid #eef2f8;border-radius:8px;color:#243450;font:12px/1.7 Consolas,'JetBrains Mono',monospace;white-space:pre;overflow-x:auto}
.mut{color:#5b6b85}.num{text-align:right;font-variant-numeric:tabular-nums}.up{color:#137a4b}.dn{color:#b42318}.mono{font-family:Consolas,monospace;font-size:12px}
.tabs{display:inline-flex;gap:2px;padding:3px;background:#f1f4fa;border-radius:8px}
.tabs button,.tabs a{border:0;background:none;padding:4px 12px;border-radius:6px;font:inherit;font-size:13px;color:#5b6b85;cursor:pointer;text-decoration:none}
.tabs .on{background:#fff;color:#2c65f5;box-shadow:0 1px 2px rgba(36,52,80,.1)}
.toast{position:fixed;top:14px;left:50%;transform:translateX(-50%);z-index:50;background:#243450;color:#fff;padding:8px 16px;border-radius:8px;font-size:13px;box-shadow:0 6px 20px rgba(36,52,80,.25)}
.ck{cursor:pointer}.ck:hover td,.ck:hover th{background:#f9fbff}.rs td,.rs th{background:#f0f5ff !important}
.btn[disabled]{opacity:.45;cursor:not-allowed}.lk{color:#2c65f5;text-decoration:none;cursor:pointer;background:none;border:0;font:inherit;padding:0}"""



COMMON = """componentDidMount() {
this._h = () => this.setState({ db: this.mLoad() });
this._h();
window.addEventListener('storage', this._h);
}
componentWillUnmount() {
window.removeEventListener('storage', this._h);
clearTimeout(this._t);
}
mLoad() {
try { return JSON.parse(localStorage.getItem('pft_mock_v1') || '{}'); } catch (e) { return {}; }
}
mSave(patch) {
const d = Object.assign(this.mLoad(), patch);
try { localStorage.setItem('pft_mock_v1', JSON.stringify(d)); } catch (e) {}
this.setState({ db: d });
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
    out = ['<div style="display: flex; align-items: center; gap: 8px; padding: 4px 12px 10px"><span style="width: 24px; height: 24px; border-radius: 6px; background: #2c65f5; color: #fff; font-size: 13px; font-weight: 700; display: inline-flex; align-items: center; justify-content: center">P</span><strong style="font-size: 15px">票付通数据平台</strong></div>']
    for group, items in NAV:
        if group:
            out.append(f'<h3>{group}</h3>')
        for f, label in items:
            cls = ' class="on"' if f == active else ''
            out.append(f'<a{cls} href="{f}.dc.html">{label}</a>')
    return '\n'.join(out)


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
    actions = meta.get('ACTIONS', '').strip()
    crumb_html = f'<div style="font-size: 12px; color: #5b6b85">{crumb}</div>' if crumb else ''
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
<div style="min-height: 100vh; display: flex; flex-wrap: wrap; font-family: 'PingFang SC','Microsoft YaHei','Noto Sans SC',system-ui,sans-serif; color: #243450">
<aside class="nav" aria-label="主菜单" style="flex: 1 1 190px; background: #fff; border-right: 1px solid #e5ebf5; padding: 16px 10px; box-sizing: border-box">
{nav_html(name)}
</aside>
<main style="flex: 999 1 560px; min-width: 0; padding: 20px 24px; box-sizing: border-box; display: flex; flex-direction: column; gap: 16px">
<header style="display: flex; flex-wrap: wrap; justify-content: space-between; align-items: flex-end; gap: 12px">
<div>{crumb_html}<h1 style="margin: 2px 0 0; font-size: 20px">{title}</h1></div>
<div style="display: flex; flex-wrap: wrap; align-items: center; gap: 8px">{actions}</div>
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
    open(f'{ROOT}/pages/{name}.dc.html', 'w', encoding='utf-8').write(html)
    return len(html)


if __name__ == '__main__':
    for n in sys.argv[1:]:
        print(n, build(n))
