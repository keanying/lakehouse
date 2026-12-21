# [INPUT]: 读取 build_index 的清单和已生成的 index.html。
# [OUTPUT]: 检查目录、原文、下载、链接、嵌套列表和架构图。
# [POS]: 阅读器回归测试。运行 python check_reader.py，需要 Playwright 和 Chrome。
# [PROTOCOL]: Update this header on change, then check AGENTS.md
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from urllib.parse import unquote, urlsplit

from playwright.sync_api import sync_playwright

from build_index import collect

ROOT = Path(__file__).resolve().parent
GROUPS, DOCS = collect()
SAMPLE = '01_需求理解与方案框架.md'


class Handler(SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


def check_links(page):
    links = page.locator('a').evaluate_all("links => links.map(a => a.getAttribute('href'))")
    for href in links:
        url = urlsplit(href)
        if href.startswith('#'):
            assert unquote(url.fragment).removeprefix("source/") in DOCS, href
        elif not url.scheme:
            assert (ROOT / unquote(url.path)).is_file(), href
            assert not url.path.endswith('.md'), href
    return len(links)


def check_reader(browser, url):
    page = browser.new_page(offline=url.startswith('file:'), viewport=dict(width=1440, height=900))
    errors = []
    page.on('pageerror', lambda e: errors.append(str(e)))
    page.on('request', lambda r: errors.append(r.url) if urlsplit(r.url).path.endswith('.md') else None)
    page.set_default_timeout(5000)
    page.goto(url.rsplit('/', 2)[0] + '/index.html')
    routes = page.locator('a[href^="implementation/index.html#"]').evaluate_all('aa => aa.map(a => a.href)')
    assert routes
    for route in routes:
        page.goto(route)
        page.wait_for_function('id => main.dataset.id === id', arg=unquote(urlsplit(route).fragment))
    page.goto(url)
    page.wait_for_selector('.home')
    page.set_viewport_size(dict(width=390, height=844))
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth'), '首页'
    page.set_viewport_size(dict(width=1440, height=900))
    page.locator('a[data-link]').first.click()
    page.wait_for_selector('.doc h1')
    page.click('button[data-id=""]')
    page.wait_for_selector('.home')
    assert page.evaluate('DOCS') == DOCS
    links = check_links(page)
    buttons = page.locator('#tree [data-id]')
    ids = buttons.evaluate_all('bs => bs.map(b => b.dataset.id)')
    assert len(ids) == len(set(Path(name).with_suffix('') for name in ids))
    assert len(ids) == sum(len(g['items']) for g in GROUPS)
    for name in ids:
        if name.endswith('.html'):
            page.fill('#q', Path(name).stem.split('_', 1)[1])
            assert page.locator('#tree button').count() == 1, name
            with page.expect_popup() as opened:
                buttons.first.click()
            tab = opened.value
            tab.wait_for_load_state()
            assert unquote(urlsplit(tab.url).path).endswith('/' + name)
            assert len(tab.inner_text('body')) > 80 and '�' not in tab.inner_text('body')
            tab.close()
            page.fill('#q', '')
    for name, text in DOCS.items():
        if name in ids:
            page.locator(f'#tree [data-id="{name}"]').click()
        else:
            page.evaluate('id => location.hash = encodeURIComponent(id)', name)
        page.wait_for_function('id => main.dataset.id === id', arg=name)
        assert page.locator('.doc h1').count(), name
        assert '�' not in page.inner_text('main'), name
        links += check_links(page)
        if name == SAMPLE:
            assert page.evaluate("[...document.querySelectorAll('.doc ol')].filter(o => !o.closest('li')).reduce((n, o) => n + o.children.length, 0)") == 9
            assert page.locator('.doc ol > li > ul > li').count() == 6
            with page.expect_popup() as opened:
                page.get_by_text('新窗口阅读 ↗').click()
            tab = opened.value
            assert '需求理解' in tab.inner_text('.doc h1')
            tab.close()
        if '```mermaid' in text:
            page.wait_for_selector('.diagram svg')
            assert page.locator('.diagram .node').count() >= 22
            for label, width in [('放大', '125%'), ('缩小', '100%'), ('按原始尺寸显示', None), ('适应宽度', '100%')]:
                page.get_by_role('button', name=label, exact=True).click()
                actual = page.locator('.diagram svg').first.evaluate('e => e.style.width')
                assert actual == width if width else float(actual[:-1]) > 100
            for state in ('true', 'false'):
                page.get_by_role('button', name='切换全屏').click()
                page.wait_for_function('Boolean(document.fullscreenElement) === ' + state)
        page.set_viewport_size(dict(width=390, height=844))
        assert page.evaluate('document.documentElement.scrollWidth <= innerWidth'), name
        page.get_by_text('查看原文').click()
        assert page.text_content('.source') == text, name
        assert page.evaluate('document.documentElement.scrollWidth <= innerWidth'), name
        with page.expect_download() as dl:
            page.locator('.download').click()
        assert dl.value.suggested_filename == Path(name).name
        assert dl.value.path().read_bytes() == text.encode('utf-8')
        page.get_by_text('返回阅读').click()
        page.wait_for_selector('.doc h1')
        page.set_viewport_size(dict(width=1440, height=900))
    page.go_back()
    page.wait_for_selector('.source')
    page.go_forward()
    page.wait_for_selector('.doc h1')
    page.set_viewport_size(dict(width=390, height=844))
    page.click('#contents')
    page.fill('#q', '需求理解')
    buttons.first.click()
    page.wait_for_function('id => main.dataset.id === id', arg=SAMPLE)
    assert not page.is_visible('#catalog')
    assert not errors, errors
    page.context.close()
    print(url, len(ids), '个入口', len(DOCS), '篇原文与下载', links, '个链接通过')


if __name__ == '__main__':
    handler = partial(Handler, directory=str(ROOT.parent))
    with ThreadingHTTPServer(('127.0.0.1', 0), handler) as server, sync_playwright() as pw:
        browser = pw.chromium.launch(channel='chrome')
        check_reader(browser, (ROOT / 'index.html').as_uri())
        Thread(target=server.serve_forever, daemon=True).start()
        try:
            check_reader(browser, f'http://127.0.0.1:{server.server_port}/implementation/index.html')
        finally:
            server.shutdown()
            browser.close()
