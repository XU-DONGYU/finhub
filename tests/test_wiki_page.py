"""#/wiki 网格百科的内容、路由与口径一致性测试。

本文件只读静态资源与 Python 配置，不启动浏览器、不访问网络：
* 保证 6 章正文、至少 3 幅自绘 SVG、60+ 术语与搜索/筛选/锚点交互真实存在；
* 保证术语表里的 242/243、365/730、min_fee、band_mode 等阈值与源码同源，
  防止「百科文案」和「实际计算」再次漂移；
* 保证 #126 / #127 的验收落点可复跑，而不是只靠 PR 描述。
"""
from __future__ import annotations

import re
from pathlib import Path

from finhub.backtest5m.metrics import TRADING_DAYS
from finhub.backtest5m.router import RunRequest
from finhub.core import metrics_canonical, screen_config
from finhub.core import screen_rules as rules

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "src" / "finhub" / "web"
WIKI = WEB / "static" / "js" / "pages" / "wiki.js"
INDEX = WEB / "index.html"
MAIN = WEB / "static" / "js" / "main.js"
ROUTER = WEB / "static" / "js" / "router.js"
SCREENER = WEB / "static" / "js" / "pages" / "screener.js"
TECH = ROOT / "docs" / "technical"
PRODUCT = ROOT / "docs" / "product"

CATEGORY_LABELS = (
    "全部", "网格筛选", "网格构建", "5分钟回测", "ETF重叠", "主力追踪", "运维与风控",
)
ALLOWED_PAGES = {
    "#/overview", "#/screener", "#/grid", "#/backtest",
    "#/track", "#/overlap", "#/wiki", "#/ops",
}


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _glossary_entries() -> list[dict[str, str]]:
    """从 GLOSSARY 常量中提取每个术语的关键字段（不执行 JS）。"""
    text = _read(WIKI)
    start = text.index("const GLOSSARY = [")
    end = text.index("\n];", start)
    block = text[start:end]
    entries = []
    for chunk in re.split(r"\n  \{\n", block)[1:]:
        fields = {}
        for key in ("id", "term", "en", "cat", "zh", "pages", "formula", "aliases"):
            match = re.search(rf"\b{key}: '([^']*)'", chunk)
            if match:
                fields[key] = match.group(1)
            else:
                pages = re.search(rf"\b{key}: \[([^\]]+)\]", chunk)
                if pages:
                    fields[key] = pages.group(1)
        entries.append(fields)
    return entries


def test_wiki_nav_route_and_title_are_registered():
    index = _read(INDEX)
    assert 'href="#/wiki" data-route="wiki"' in index
    assert 'data-route="wiki">网格百科' in index
    # 第 7 个导航入口：wiki 位于 ETF 重叠与数据任务之间
    nav = re.findall(r'<a href="#/([a-z]+)" data-route="', index)
    assert nav == ["overview", "screener", "grid", "track", "overlap", "wiki", "ops"], nav

    main = _read(MAIN)
    assert "import * as wikiPage from './pages/wiki.js';" in main
    assert re.search(r"^\s{2}wiki:\s*\{ title: '网格百科', mount: wikiPage\.mount \},", main, re.M)
    assert "wiki: '网格百科'" in _read(ROUTER)


def test_wiki_is_zero_dependency_and_has_no_inline_handlers():
    page = _read(WIKI)
    assert not re.search(r"https?://", page), "wiki.js 不应包含任何外链"
    for marker in ("cdn.jsdelivr.net", "unpkg.com", "MathJax", "KaTeX", "node_modules"):
        assert marker not in page
    assert not re.search(r"""<[^>]+\son[a-z]+\s*=\s*["']""", page, re.IGNORECASE)
    assert "addEventListener" in page
    assert "from '../api.js'" not in page and "api." not in page, "百科页应纯前端、不请求 API"


def test_six_logical_sections_and_three_self_drawn_svgs():
    page = _read(WIKI)
    for section in ("essence", "screening", "construction", "backtest", "portfolio", "glossary"):
        assert f"id: '{section}'" in page, f"缺少章节 {section}"
    assert page.count("<svg") >= 3, "至少需要 3 幅内置 SVG 原理图"
    assert page.count('viewBox="0 0 720') == 3
    # 三幅图分别覆盖：档位/止损、分位箱体/Squeeze、滚动盲测时间轴
    for marker in ("anchor_price", "TTM Squeeze", "final_blind_days=63", "stop_price"):
        assert marker in page, f"缺少原理图/正文标记：{marker}"
    assert "data-wiki-section" in page and "IntersectionObserver" in page


def test_glossary_has_at_least_sixty_complete_entries():
    entries = _glossary_entries()
    assert len(entries) >= 60, f"术语表只有 {len(entries)} 项"
    ids = [entry.get("id", "") for entry in entries]
    assert all(ids), "存在缺少 id 的术语"
    assert len(ids) == len(set(ids)), "术语 id 必须唯一"
    for entry in entries:
        for key in ("term", "en", "cat", "zh", "pages"):
            assert entry.get(key), f"术语 {entry.get('id')} 缺少 {key}"
        assert entry["cat"] in {"screen", "build", "backtest", "overlap", "track", "ops"}


def test_glossary_category_chips_and_pages_are_consistent():
    page = _read(WIKI)
    for label in CATEGORY_LABELS:
        assert f"label: '{label}'" in page, f"缺少模块筛选 chip：{label}"
    for entry in _glossary_entries():
        pages = re.findall(r"'(#[^']+)'", entry["pages"])
        assert pages, f"术语 {entry['id']} 未关联页面"
        unknown = set(pages) - ALLOWED_PAGES
        assert not unknown, f"术语 {entry['id']} 关联了未注册路由：{sorted(unknown)}"


def test_search_filter_and_term_deeplink_hooks_exist():
    page = _read(WIKI)
    assert 'id="wiki-search"' in page and "type=\"search\"" in page
    assert 'id="wiki-categories"' in page and "data-cat=" in page
    assert 'id="wiki-glossary-list"' in page and 'id="wiki-count"' in page
    assert "addEventListener('input'" in page
    assert "addEventListener('click'" in page
    assert "aria-pressed" in page and "aria-live" in page
    # ?term= / ?section= 解析、未命中提示、自动滚动与高亮
    assert "ctx.params.term" in page and "ctx.params.section" in page
    assert "findGlossary" in page and "scrollToNode" in page
    assert "is-highlight" in page and "未找到术语" in page
    assert "#/wiki?term=" in page


def test_wiki_thresholds_stay_in_sync_with_python_sources():
    page = _read(WIKI)
    # 242 vs 243 是跨页面最容易漂移的口径，直接以源码常量为准
    assert str(metrics_canonical.TRADING_DAYS_PER_YEAR) == "242"
    assert "242" in page and "243" in page
    assert str(TRADING_DAYS) == "243"
    # 上市天数 365/730 与 screen_config 同源
    assert screen_config.THRESHOLDS["stock"]["min_listing_days"] == 730
    assert screen_config.THRESHOLDS["etf"]["min_listing_days"] == 365
    for token in ("730", "365", "1 年", "2 年"):
        assert token in page
    # 最低佣金与 band_mode 默认值以 Pydantic/backtest5m 源码为准
    assert RunRequest.model_fields["min_fee"].default == 5.0
    assert RunRequest.model_fields["band_mode"].default == "60d_hl"
    for token in ("min_fee", "60d_hl", "pct_250", "5 元", "1 元"):
        assert token in page, f"百科缺少默认值说明：{token}"
    # 前端默认值也必须与源码一致：ETF/可转债 min_fee=1，股票 min_fee=5；页面默认 pct_250
    grid_js = _read(WEB / "static" / "js" / "pages" / "grid.js")
    assert "min_fee: 1" in grid_js and "min_fee: 5" in grid_js
    assert '<option value="pct_250" selected>' in grid_js
    # 关键公式与阈值
    for token in (
        "√242", "√243", "15%~50%", "A ≥ 72", "B ≥ 55", "35%", "25%", "20%",
        "range_score", "_ranks", "Σmin", "Jaccard", "MAD", "P99", "L1", "L2",
    ):
        assert token in page, f"百科缺少公式/阈值：{token}"


def test_screener_tooltips_match_source_calculations():
    page = _read(SCREENER)
    assert "× 250" not in page, "screener.js 仍残留 ×250 旧口径"
    assert "0.15–0.50" not in page, "screener.js 仍残留小数区间旧文案"
    assert "× 242" in page
    assert "15%–50%" in page


def test_listing_detail_uses_dynamic_years_instead_of_hardcoded_two_years():
    import datetime as dt

    def detail_for(asset: str, days: int) -> str:
        listing = (dt.date.today() - dt.timedelta(days=days)).isoformat()
        item = {
            "symbol_id": 9, "asset": asset, "code": "510300" if asset == "etf" else "600000",
            "name": "沪深300ETF" if asset == "etf" else "浦发银行",
            "listing_date": listing, "n_days": 800, "close": 10.0, "prev_close": 9.9,
            "change_pct": 0.01, "vol_ann": 0.26, "atr": 0.1, "atr_pct": 0.01,
            "adf_p": 0.02, "hurst": 0.42, "ar1_b": -0.08, "half_life": 8.0,
            "adx": 18.0, "p20": 9.5, "p50": 10.0, "p80": 10.5, "ch_width": 0.2,
            "crossings": 9, "slope_ann": 0.02, "avg_amount": 2.0e8, "turnover": 0.01,
            "limit_ratio": 0.0, "suspend_ratio": 0.0,
        }
        evaluated = rules.evaluate_pool(asset, [item])[0]
        check = next(c for c in evaluated["checks"] if c["name"] == "上市满期")
        return check["detail"]

    assert "（1 年）" in detail_for("etf", 365)
    assert "（2 年）" in detail_for("stock", 730)
    assert "2 年" not in detail_for("etf", 365).replace("（1 年）", "")


def test_technical_and_product_docs_are_synchronized():
    architecture = _read(TECH / "ARCHITECTURE.md")
    assert "#/wiki" in architecture
    assert "网格百科" in architecture
    guide = _read(PRODUCT / "USER_GUIDE.md")
    assert "## 2. 顶部导航与七大功能模块" in guide
    assert "| **网格百科** | `#/wiki` |" in guide
    roadmap = _read(PRODUCT / "ROADMAP.md")
    sprints = re.findall(r"^## Sprint (\d+)", roadmap, re.M)
    assert len(sprints) == len(set(sprints)), f"ROADMAP Sprint 编号重复：{sprints}"
    assert "#126" in roadmap and "#127" in roadmap
