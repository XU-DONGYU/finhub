"""静态校验 #/wiki「网格百科」页面：路由、六章、3 幅 SVG、公式与术语检索。

本文件不启动浏览器、不访问网络，只读本地源码/文档，保证页面内容与
``docs/product/WIKI_SPEC.md`` 的核心口径不漂移。
"""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "src" / "finhub" / "web"
INDEX = WEB / "index.html"
MAIN = WEB / "static" / "js" / "main.js"
ROUTER = WEB / "static" / "js" / "router.js"
WIKI = WEB / "static" / "js" / "pages" / "wiki.js"
CSS = WEB / "static" / "css" / "app.css"
ARCHITECTURE = ROOT / "docs" / "technical" / "ARCHITECTURE.md"
USER_GUIDE = ROOT / "docs" / "product" / "USER_GUIDE.md"
WIKI_SPEC = ROOT / "docs" / "product" / "WIKI_SPEC.md"

CORE_ABBREVIATIONS = [
    "ADF", "Hurst", "OU", "ATR", "ADX", "TTM Squeeze", "TPE", "IS", "OOS",
    "Sharpe", "Sortino", "Calmar", "MDD", "PF", "Σmin", "C_w", "Jaccard",
    "NAV", "MAD", "L1", "L2", "QFII", "YTM", "ST", "ETF", "CB", "CSRF",
    "WAL", "SSRF",
]

CORE_TERM_IDS = [
    "adf", "hurst", "ou", "atr", "adx", "ttm-squeeze", "tpe", "is", "oos",
    "sharpe", "sortino", "calmar", "mdd", "pf", "sigma-min", "cw", "jaccard",
    "nav", "mad", "l1", "l2", "qfii", "ytm", "st", "etf", "cb", "csrf",
    "wal", "ssrf",
]

# docs/product/WIKI_SPEC.md 第六章总表要求完整录入的术语/缩写。
OFFICIAL_GLOSSARY_TERMS = [
    "ADF", "ADF p", "AIC", "Hurst", "R/S", "RW", "OU", "Half-Life", "AR(1)",
    "ar1_b", "HV", "vol_ann", "ATR", "ATR(14)%", "TR", "ADX", "DMI",
    "+DI", "-DI", "DX", "EMA", "MA", "BOLL", "Keltner", "TTM Squeeze",
    "vol_of_vol", "ch_width", "slope_ann", "P15", "P20", "P50", "P80", "P85",
    "ST", "ETF", "US ETF", "CB", "YTM", "双低", "double_low", "AAA ~ D",
    "T+1", "OHLC", "Tick", "Lot", "qfq", "none", "k", "IS", "OOS",
    "Blind Test", "final_blind_days", "TPE", "plateau_score", "Sharpe",
    "Sortino", "Calmar", "MDD", "max_drawdown_pct", "PF", "profit_factor",
    "exposure_pct", "Σmin", "sigma_min", "C_w", "cw_a_b", "Jaccard",
    "suppressed: small_n", "NAV", "ΔS", "MAD", "z-score", "P99", "L1", "L2",
    "QFII", "API", "JSON", "CSRF", "SQLite", "WAL", "TTL", "RPS", "429",
    "Retry-After", "SSRF", "KPI", "CSV", "BaoStock", "fuyao", "iFinD",
    "csindex",
]

CHAPTER_TITLES = [
    "网格交易本质与前置前提",
    "标的筛选：维度、硬过滤、指标与打分公式",
    "网格构建：三大区间算法、等比档位、费用与诊断指标",
    "5 分钟回测：交易规则、绩效公式与无未来函数寻优",
    "组合分散、主力追踪与系统运维",
    "全站专有名词与缩写总表",
]


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def test_wiki_assets_exist_and_routes_registered():
    assert WIKI.is_file(), "缺少 pages/wiki.js"
    assert re.search(r"export function mount\s*\(", _read(WIKI)), "wiki.js 未导出 mount()"
    assert re.search(r"^\s{2}wiki:\s*\{", _read(MAIN), re.MULTILINE), "main.js 未注册 wiki 路由"
    assert "import * as wikiPage from './pages/wiki.js';" in _read(MAIN)
    assert "wikiPage.mount" in _read(MAIN)
    assert "wiki: '网格百科'" in _read(ROUTER), "router.js 缺少 wiki 标题"
    html = _read(INDEX)
    assert 'href="#/wiki"' in html
    assert 'data-route="wiki"' in html
    assert "网格百科" in html


def test_wiki_renders_six_chapters_in_logic_order():
    page = _read(WIKI)
    for index in range(1, 7):
        assert f'id="sec-{index}"' in page, f"缺少第 {index} 章锚点"
    for title in CHAPTER_TITLES:
        assert title in page, f"缺少章节标题：{title}"
    positions = [page.index(f'id="sec-{index}"') for index in range(1, 7)]
    assert positions == sorted(positions), "六章未按逻辑顺序渲染"


def test_wiki_contains_three_native_svg_diagrams():
    page = _read(WIKI)
    assert page.count("<svg") >= 3, "至少需要 3 幅原生 SVG"
    for title in (
        "等比网格档位与止损示意图",
        "250 日分位箱体与布林/肯特纳挤压示意图",
        "滚动样本内/样本外与 63 日盲测时间轴",
    ):
        assert title in page, f"缺少 SVG 标题：{title}"
    assert page.count('role="img"') >= 3
    assert page.count("viewBox=") >= 3
    assert "high == low" in page or "high==low" in page, "一字板规则未说明"
    assert "stop = lower × (1 − stop_loss%)" in page, "止损公式未标注"
    assert "63" in page and "final_blind_days=63" in page, "63 日盲测未说明"


def test_wiki_contains_core_formula_identifiers():
    page = _read(WIKI)
    for token in (
        "242", "243", "252", "plateau_score", "Σmin", "C_w", "Jaccard", "MAD",
        "pct_250", "median_atr", "60d_hl", "min_fee", "TTM Squeeze", "BOLL",
        "Keltner", "vol_of_vol", "P99", "z-score", "ADX", "ATR", "ADF", "Hurst",
        "OU", "Sharpe", "Sortino", "Calmar", "MDD", "PF", "L1", "L2",
        "backtest5m", "run_plateau", "round_trip_cost", "cost_cover",
    ):
        assert token in page, f"缺少核心公式/口径标识：{token}"
    assert "std(log(close_t / close_{t−1}), ddof=1) × √242" in page, "242 年化波动公式缺失"
    assert "mean(metric) − stdev(metric)" in page, "plateau_score 公式缺失"


def test_wiki_glossary_covers_all_core_abbreviations():
    page = _read(WIKI)
    for term in CORE_ABBREVIATIONS:
        assert term in page, f"术语表缺少核心缩写：{term}"
    for term in OFFICIAL_GLOSSARY_TERMS:
        assert term in page, f"WIKI_SPEC 术语表缺少：{term}"
    for term_id in CORE_TERM_IDS:
        assert f"id: '{term_id}'" in page, f"术语表缺少稳定 id：{term_id}"
        assert f"id=\"term-{term_id}\"" in page or f"id='term-{term_id}'" in page or '"term-' in page
    # 词条总量应显著超过 30 个核心缩写，覆盖方法与全站术语
    assert page.count("id: '") >= 50, "术语表词条数量不足"
    assert "aliases:" in page and "modules:" in page
    assert "data-term=" in page and '"term-' in page


def test_wiki_search_filter_and_deep_link_logic():
    page = _read(WIKI)
    for token in (
        "#wiki-search", "wiki-module-filters", "wiki-glossary", "data-wiki-module",
        "renderGlossary", "applyFilter", "termSearchText", "normalizeQuery",
        "state.query", "state.module", "aria-pressed", "清除条件",
    ):
        assert token in page, f"缺少搜索/筛选实现：{token}"
    for label in ("全部", "网格筛选", "网格构建", "5分钟回测", "ETF重叠", "主力追踪", "运维与风控"):
        assert label in page, f"模块筛选缺少标签：{label}"
    assert ".includes(query)" in page, "搜索未做关键词包含匹配"
    assert "params.term" in page and "params.section" in page, "未消费 term/section 深链参数"
    assert "resolveTermId" in page and "resolveSectionId" in page
    assert "focusTerm" in page and "focusSection" in page
    assert "URLSearchParams" in page, "缺少 hash 查询串解析兜底"
    assert "is-target" in page, "定位后未加高亮样式"
    assert "scrollIntoView" in page, "定位后未滚动到目标"
    for alias in ("ch1", "chapter-1", "sec-1", "sec-6", "glossary"):
        assert alias in page, f"section 别名缺失：{alias}"


def test_wiki_is_pure_frontend_without_api_calls():
    page = _read(WIKI)
    assert "from '../api.js'" not in page
    assert "api." not in page.replace("api/app.py", "").replace("api/routers/ops.py", "")
    assert "fetch(" not in page
    assert "await " not in page
    assert "../format.js" in page, "应只依赖同源 format.js"


def test_wiki_css_exists_and_supports_target_highlight():
    css = _read(CSS)
    for selector in (
        ".wiki-page", ".wiki-hero", ".wiki-chapter", ".wiki-chapter.is-target",
        ".wiki-glossary", ".wiki-term", ".wiki-term.is-target", ".wiki-svg",
        ".wiki-module-chip", ".wiki-formula",
    ):
        assert selector in css, f"缺少样式：{selector}"
    assert "var(--surface)" in css and "var(--accent)" in css, "wiki 样式应使用主题变量"
    assert "@media (max-width: 900px)" in css, "缺少移动端适配"


def test_docs_reference_wiki_page_and_nav():
    architecture = _read(ARCHITECTURE)
    assert "网格百科" in architecture and "#/wiki" in architecture
    assert "wiki.js" in architecture
    user_guide = _read(USER_GUIDE)
    assert "网格百科" in user_guide and "#/wiki" in user_guide
    assert "七大" in user_guide or "7 个" in user_guide or "七个" in user_guide
    assert WIKI_SPEC.is_file(), "缺少 docs/product/WIKI_SPEC.md"
    spec = _read(WIKI_SPEC)
    for token in ("第一章", "第六章", "Σmin", "plateau_score", "CSRF", "SSRF", "63"):
        assert token in spec, f"WIKI_SPEC 缺少口径：{token}"
    for term in OFFICIAL_GLOSSARY_TERMS:
        assert term in spec, f"WIKI_SPEC 总表缺少术语：{term}"
