"""#/wiki 前端交互契约：路由、?term= 定位、搜索/筛选与零外链守卫。

这些用例与 tests/test_wiki_page.py 分工：本文件聚焦"页面怎么被路由和操作"，
后者聚焦"百科内容与源码阈值是否一致"。两者都不启动浏览器，保持 CI 离线可跑。
"""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
WEB = ROOT / "src" / "finhub" / "web"
PAGE = WEB / "static" / "js" / "pages" / "wiki.js"
INDEX = WEB / "index.html"
MAIN = WEB / "static" / "js" / "main.js"
ROUTER = WEB / "static" / "js" / "router.js"
CSS = WEB / "static" / "css" / "app.css"


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def test_wiki_is_seventh_top_level_nav_entry():
    index = _read(INDEX)
    nav = re.findall(r'<a href="#/([a-z]+)" data-route="([a-z]+)"', index)
    assert [route for route, _ in nav] == [
        "overview", "screener", "grid", "track", "overlap", "wiki", "ops",
    ]
    assert len(nav) == 7


def test_wiki_route_mount_contract():
    main = _read(MAIN)
    assert "wikiPage.mount" in main
    assert "export function mount" in _read(PAGE)
    assert "wiki: '网格百科'" in _read(ROUTER)


def test_term_and_section_query_params_are_honored():
    page = _read(PAGE)
    assert "ctx.params.term" in page
    assert "ctx.params.section" in page
    # 空 term 不报错；非法 term 显示可恢复提示而不是抛异常
    assert "String((ctx && ctx.params && ctx.params.term) || '').trim()" in page
    assert "if (requestedTerm)" in page
    assert "未找到术语" in page
    assert "showTermNotice" in page
    # 命中后滚动并高亮对应术语卡片
    assert "is-highlight" in page
    assert "scrollIntoView" in page
    assert "requestAnimationFrame" in page


def test_empty_term_renders_full_glossary_without_notice():
    page = _read(PAGE)
    assert "const requestedTerm = String((ctx && ctx.params && ctx.params.term) || '').trim()" in page
    assert "if (requestedTerm) {" in page
    assert "} else {\n    renderGlossary();\n  }" in page
    assert "if (requestedTerm && !highlighted) showTermNotice(requestedTerm)" in page


def test_invalid_term_shows_recoverable_notice_instead_of_throwing():
    page = _read(PAGE)
    assert "if (requestedTerm && !highlighted) showTermNotice(requestedTerm)" in page
    assert "notice.hidden = false" in page
    assert "未找到术语" in page
    assert "#/wiki" in page  # 提示里给出回到全部术语的出口
    # 非法 term 不应触发未捕获异常或中断挂载
    assert "throw new Error" not in page


def test_valid_term_prefills_search_and_highlights_matching_card():
    page = _read(PAGE)
    assert "const highlighted = requestedTerm ? findGlossary(requestedTerm) : null" in page
    assert "state.query = requestedTerm" in page
    assert "searchInput.value = requestedTerm" in page
    assert "state.highlight = highlighted ? highlighted.id : null" in page
    assert "termRow(item, item.id === state.highlight)" in page
    assert "termTarget" in page and "scrollToNode(termTarget)" in page


def test_search_and_category_filter_render_from_one_data_source():
    page = _read(PAGE)
    assert "const GLOSSARY = [" in page
    assert "const CATEGORIES = [" in page
    # 搜索框 / chips / 列表 / 计数四个 DOM 锚点
    for dom_id in ("wiki-search", "wiki-categories", "wiki-glossary-list", "wiki-count"):
        assert f'id="{dom_id}"' in page
    # 单一 renderGlossary() 同时处理关键词与分类，避免两套过滤逻辑漂移
    assert page.count("function renderGlossary()") == 1
    assert "state.category !== 'all' && item.cat !== state.category" in page
    assert "glossaryHaystack(item).includes(key)" in page
    assert "updateChips()" in page
    assert "aria-live" in page


def test_empty_search_result_has_recoverable_state():
    page = _read(PAGE)
    assert "没有匹配的术语" in page
    assert "试试更短的关键词" in page
    assert "wiki-empty" in page


def test_wiki_does_not_reintroduce_external_assets_or_inline_events():
    page = _read(PAGE)
    assert not re.search(r"https?://", page)
    assert "onclick=" not in page
    assert "onchange=" not in page
    assert "oninput=" not in page
    assert "addEventListener" in page


def test_wiki_has_responsive_styles_and_theme_variables():
    css = _read(CSS)
    for selector in (
        ".wiki-layout", ".wiki-toc", ".wiki-flow", ".wiki-section",
        ".wiki-formula", ".wiki-table", ".wiki-term", ".wiki-search-input",
    ):
        assert selector in css, f"app.css 缺少 {selector}"
    assert "@media (max-width: 1100px)" in css
    assert "@media (max-width: 760px)" in css
    assert "var(--accent)" in css and "var(--surface-2)" in css


def test_wiki_links_only_to_registered_hash_routes():
    page = _read(PAGE)
    hrefs = {href.split("?", 1)[0] for href in re.findall(r"href=\"(#[^\"]+)\"", page)}
    allowed = {
        "#/overview", "#/screener", "#/grid", "#/backtest",
        "#/track", "#/overlap", "#/wiki", "#/ops",
    }
    assert hrefs <= allowed, f"存在未注册路由链接：{sorted(hrefs - allowed)}"
    assert "#/screener" in hrefs and "#/grid" in hrefs
    assert "'#/ops'" in page and "'#/track'" in page
