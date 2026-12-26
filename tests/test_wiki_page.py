"""静态校验 #/wiki「网格百科」页面：路由、六章、3 幅 SVG、公式与术语检索。

本文件不启动浏览器、不访问网络，只读本地源码/文档，保证页面内容与
``docs/product/WIKI_SPEC.md`` 的核心口径不漂移。
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
from functools import lru_cache
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "src" / "finhub" / "web"
INDEX = WEB / "index.html"
FE_SRC = ROOT / "frontend" / "src"
APP_TSX = FE_SRC / "App.tsx"
APP_SHELL = FE_SRC / "components" / "layout" / "AppShell.tsx"
WIKI_PAGE = FE_SRC / "pages" / "WikiPage.tsx"
WIKI_DATA = FE_SRC / "data" / "wikiData.js"
CSS = FE_SRC / "index.css"
TOKENS_CSS = FE_SRC / "styles" / "tokens.css"

ARCHITECTURE = ROOT / "docs" / "technical" / "ARCHITECTURE.md"
TECH_ARCHITECTURE = ROOT / "docs" / "technical" / "TECH-ARCHITECTURE.md"
README = ROOT / "README.md"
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
    assert WIKI_PAGE.is_file(), "缺少 WikiPage.tsx"
    assert WIKI_DATA.is_file(), "缺少 wikiData.js"
    assert "export function WikiPage" in _read(WIKI_PAGE), "WikiPage.tsx 未导出 WikiPage"
    app_tsx = _read(APP_TSX)
    assert 'path="/wiki"' in app_tsx, "App.tsx 未注册 /wiki 路由"
    assert "WikiPage" in app_tsx
    assert "wiki: '网格百科'" in app_tsx, "ROUTE_TITLES 缺少 wiki 标题"
    shell = _read(APP_SHELL)
    assert "path: '/wiki'" in shell
    assert "网格百科" in shell
    assert INDEX.is_file()


def test_wiki_renders_six_chapters_in_logic_order():
    page = _read(WIKI_PAGE)
    for index in range(1, 7):
        assert f'id="sec-{index}"' in page, f"缺少第 {index} 章锚点"
    for title in CHAPTER_TITLES:
        assert title in page, f"缺少章节标题：{title}"
    positions = [page.index(f'id="sec-{index}"') for index in range(1, 7)]
    assert positions == sorted(positions), "六章未按逻辑顺序渲染"


def test_wiki_contains_three_native_svg_diagrams():
    page = _read(WIKI_PAGE)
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
    combined = _read(WIKI_PAGE) + "\n" + _read(WIKI_DATA)
    for token in (
        "242", "243", "252", "plateau_score", "Σmin", "C_w", "Jaccard", "MAD",
        "pct_250", "median_atr", "60d_hl", "min_fee", "TTM Squeeze", "BOLL",
        "Keltner", "vol_of_vol", "P99", "z-score", "ADX", "ATR", "ADF", "Hurst",
        "OU", "Sharpe", "Sortino", "Calmar", "MDD", "PF", "L1", "L2",
        "backtest5m", "run_plateau", "round_trip_cost", "cost_cover",
    ):
        assert token in combined, f"缺少核心公式/口径标识：{token}"
    assert "std(log(close_t / close_{t−1}), ddof=1) × √242" in combined, "242 年化波动公式缺失"
    assert "mean(metric) − stdev(metric)" in combined, "plateau_score 公式缺失"


def test_wiki_glossary_covers_all_core_abbreviations():
    data = _read(WIKI_DATA)
    page = _read(WIKI_PAGE)
    for term in CORE_ABBREVIATIONS:
        assert term in data, f"术语表缺少核心缩写：{term}"
    for term in OFFICIAL_GLOSSARY_TERMS:
        assert term in data, f"WIKI_SPEC 术语表缺少：{term}"
    for term_id in CORE_TERM_IDS:
        assert f"id: '{term_id}'" in data, f"术语表缺少稳定 id：{term_id}"
    assert data.count("id: '") >= 79, "术语表词条数量不足 79"
    assert "aliases:" in data and "modules:" in data
    assert "data-term=" in page and "term-${item.id}" in page


def test_wiki_search_filter_and_deep_link_logic():
    page = _read(WIKI_PAGE)
    data = _read(WIKI_DATA)
    for token in (
        "wiki-search", "wiki-module-filters", "wiki-glossary", "data-wiki-module",
        "filterGlossary", "aria-pressed", "清除条件",
    ):
        assert token in page, f"缺少搜索/筛选实现：{token}"
    for token in ("termSearchText", "normalizeQuery", "filterGlossary", "resolveTermId", "resolveSectionId"):
        assert token in data, f"wikiData 缺少纯函数：{token}"
    for label in ("全部", "网格筛选", "网格构建", "5分钟回测", "ETF重叠", "主力追踪", "运维与风控"):
        assert label in data, f"模块筛选缺少标签：{label}"
    assert "termSearchText(item).includes(key)" in data
    assert "filterGlossary(query, activeModule, GLOSSARY)" in page
    assert "searchParams.get('term')" in page and "searchParams.get('section')" in page
    assert "is-target" in page
    assert "scrollIntoView" in page
    for alias in ("ch1", "chapter-1", "sec-1", "sec-6", "glossary"):
        assert alias in data, f"section 别名缺失：{alias}"


def test_wiki_is_pure_frontend_without_api_calls():
    for src in (_read(WIKI_PAGE), _read(WIKI_DATA)):
        assert "@/lib/api" not in src
        assert "api." not in src.replace("api/app.py", "").replace("api/routers/ops.py", "")
        assert "fetch(" not in src
        assert "await " not in src


def test_wiki_css_exists_and_supports_target_highlight():
    css = _read(CSS)
    tokens = _read(TOKENS_CSS)
    page = _read(WIKI_PAGE)
    for selector in (
        ".wiki-chapter.is-target",
        ".wiki-term.is-target",
        ".wiki-svg",
    ):
        assert selector in css, f"缺少样式：{selector}"
    for marker in ("wiki-page", "wiki-hero", "wiki-glossary", "wiki-term", "wiki-module-chip"):
        assert marker in page
    assert "--surface" in tokens and "--accent" in tokens, "tokens.css 应提供主题变量"
    assert "lg:" in page, "WikiPage 应具备响应式断点布局"


def test_docs_reference_wiki_page_and_nav():
    architecture = _read(ARCHITECTURE)
    assert "网格百科" in architecture and "#/wiki" in architecture
    assert "WikiPage.tsx" in architecture
    user_guide = _read(USER_GUIDE)
    assert "网格百科" in user_guide and "#/wiki" in user_guide
    assert "八大" in user_guide or "8 个" in user_guide or "八个" in user_guide
    assert WIKI_SPEC.is_file(), "缺少 docs/product/WIKI_SPEC.md"
    spec = _read(WIKI_SPEC)
    for token in ("第一章", "第六章", "Σmin", "plateau_score", "CSRF", "SSRF", "63"):
        assert token in spec, f"WIKI_SPEC 缺少口径：{token}"
    for term in OFFICIAL_GLOSSARY_TERMS:
        assert term in spec, f"WIKI_SPEC 总表缺少术语：{term}"


NODE = shutil.which("node")


@lru_cache(maxsize=1)
def _wiki_probe() -> dict:
    """在 Node 可用时直接导入 wikiData.js 的纯函数，验证真实检索/定位行为。

    页面本身不依赖 Node；CI 未安装 node 时跳过行为用例，静态结构用例仍会执行。
    """
    if not NODE:
        pytest.skip("未安装 node，跳过 wikiData.js 纯函数行为测试")
    script = """
import {
  GLOSSARY,
  CHAPTERS,
  MODULES,
  filterGlossary,
  resolveSectionId,
  resolveTermId,
} from %s;

const sectionCases = [
  'sec-1', 'ch1', ' chapter-1 ', 'CH2', 'chapter-3', '4',
  'chapter-6', 'glossary', 'terms', 'sec-9', 'chapter-9', 'bogus', '', '   ',
];
const termCases = [
  'ADF', ' adf ', 'adf_p', '回撤', '夏普', 'Σmin', 'ttm squeeze',
  'chapter-1', '不存在', '',
];
const moduleIds = MODULES.filter((item) => item.id !== 'all').map((item) => item.id);
const probe = {
  glossaryCount: GLOSSARY.length,
  glossaryIds: GLOSSARY.map((item) => item.id),
  chapterIds: CHAPTERS.map((item) => item.sec),
  moduleIds,
  sections: Object.fromEntries(sectionCases.map((value) => [value, resolveSectionId(value)])),
  terms: Object.fromEntries(termCases.map((value) => [value, resolveTermId(value)])),
  allCount: filterGlossary('', 'all').length,
  blankCount: filterGlossary('   ', 'all').length,
  adfLower: filterGlossary('adf', 'all').map((item) => item.id),
  adfUpper: filterGlossary('ADF', 'all').map((item) => item.id),
  chinese: filterGlossary('回撤', 'all').map((item) => item.id),
  sigma: filterGlossary('Σmin', 'all').map((item) => item.id),
  missing: filterGlossary('zzz-no-such-term', 'all').map((item) => item.id),
  moduleCounts: Object.fromEntries(moduleIds.map((id) => [id, filterGlossary('', id).length])),
  moduleMembershipOk: moduleIds.every((id) => filterGlossary('', id).every(
    (item) => (item.modules || [item.module]).includes(id),
  )),
  invalidModule: filterGlossary('ADF', 'no-such-module').map((item) => item.id),
  combined: {
    backtestDrawdown: filterGlossary('回撤', 'backtest').map((item) => item.id),
    screenerDrawdown: filterGlossary('回撤', 'screener').map((item) => item.id),
    adfScreener: filterGlossary('ADF', 'screener').map((item) => item.id),
  },
  fieldsOk: GLOSSARY.every(
    (item) => item.id && item.term && item.definition && item.source && Array.isArray(item.modules),
  ),
};
process.stdout.write(JSON.stringify(probe));
""" % json.dumps(WIKI_DATA.resolve().as_uri())
    completed = subprocess.run(
        [NODE, "--input-type=module", "-e", script],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=60,
        check=False,
    )
    assert completed.returncode == 0, (
        "node 导入 wikiData.js 失败：\n"
        f"stdout={completed.stdout}\nstderr={completed.stderr}"
    )
    return json.loads(completed.stdout)


def test_wiki_resolvers_cover_aliases_and_invalid_values():
    probe = _wiki_probe()
    assert probe["chapterIds"] == [f"sec-{index}" for index in range(1, 7)]
    assert probe["sections"] == {
        "sec-1": "sec-1",
        "ch1": "sec-1",
        " chapter-1 ": "sec-1",
        "CH2": "sec-2",
        "chapter-3": "sec-3",
        "4": "sec-4",
        "chapter-6": "sec-6",
        "glossary": "sec-6",
        "terms": "sec-6",
        "sec-9": None,
        "chapter-9": None,
        "bogus": None,
        "": None,
        "   ": None,
    }
    assert probe["terms"] == {
        "ADF": "adf",
        " adf ": "adf",
        "adf_p": "adf",
        "回撤": "mdd",
        "夏普": "sharpe",
        "Σmin": "sigma-min",
        "ttm squeeze": "ttm-squeeze",
        "chapter-1": None,
        "不存在": None,
        "": None,
    }


def test_wiki_glossary_filter_matches_case_chinese_and_modules():
    probe = _wiki_probe()
    assert probe["glossaryCount"] >= 79
    assert len(probe["glossaryIds"]) == len(set(probe["glossaryIds"])), "词条 id 必须唯一"
    assert set(CORE_TERM_IDS).issubset(probe["glossaryIds"])
    assert probe["fieldsOk"], "每个词条都应有 id/term/definition/source/modules"
    assert probe["allCount"] == probe["glossaryCount"]
    assert probe["blankCount"] == probe["glossaryCount"]
    assert probe["adfLower"] == probe["adfUpper"], "搜索应大小写不敏感"
    assert "adf" in probe["adfLower"], "搜索 ADF 应命中 ADF 词条"
    assert "mdd" in probe["chinese"], "中文关键词「回撤」应命中 MDD"
    assert probe["sigma"] == ["sigma-min"], "符号 Σmin 应命中稳定 id"
    assert probe["missing"] == [], "无匹配时应返回空列表"
    assert probe["invalidModule"] == [], "非法模块不应抛错，应返回空列表"
    assert all(count > 0 for count in probe["moduleCounts"].values()), "每个模块标签都应有词条"
    assert probe["moduleMembershipOk"], "模块过滤不得返回不属于该模块的词条"
    combined = probe["combined"]
    assert "mdd" in combined["backtestDrawdown"]
    assert "mdd" not in combined["screenerDrawdown"], "关键词 + 标签应同时生效"
    assert "adf" in combined["adfScreener"], "关键词 + 标签组合应命中 ADF"


def test_unknown_route_falls_back_to_overview():
    app_tsx = _read(APP_TSX)
    assert '<Route path="*" element={<Navigate to="/overview" replace />} />' in app_tsx
    assert 'path="/wiki"' in app_tsx
    assert 'path="/backtest"' in app_tsx, "#/backtest 兼容入口丢失"


def test_route_count_docs_are_consistent():
    readme = _read(README)
    user_guide = _read(USER_GUIDE)
    architecture = _read(ARCHITECTURE)
    tech = _read(TECH_ARCHITECTURE)
    for name, text in {
        "README.md": readme,
        "USER_GUIDE.md": user_guide,
        "ARCHITECTURE.md": architecture,
        "TECH-ARCHITECTURE.md": tech,
    }.items():
        assert "9 条" in text and "Hash 路由" in text, f"{name} 未写明 9 条 Hash 路由口径"
        assert ("8 个" in text or "八个" in text or "八大" in text), f"{name} 未写明 8 个主导航入口"
        assert "八页 Hash 路由" not in text, f"{name} 仍在使用与导航表冲突的「八页」口径"
    assert "#/backtest" in tech and "兼容入口" in tech
    assert "WikiPage.tsx" in architecture and "tests/test_wiki_page.py" in architecture


QUANT_RESEARCH_TERM_IDS = [
    "hypothesis", "universe", "t-plus-0", "core-position-swing",
    "survivorship-bias", "baseline", "benchmark", "explicit-costs",
    "backtest", "walk-forward", "ablation-study", "overfitting",
    "data-snooping", "cagr", "recovery-duration", "win-rate-payoff",
    "alpha-beta", "information-ratio", "fee-to-gross-profit",
    "regime-attribution", "paper-trading", "reconciliation", "kill-switch",
]


def test_wiki_includes_quant_research_glossary_and_no_pii():
    data = _read(WIKI_DATA)
    page = _read(WIKI_PAGE)
    assert "量化研究" in data
    assert "wiki-term-tip" in page and "实战提示" in page

    # 隐私与纯前端防泄漏校验
    for label, src in (("wikiData.js", data), ("WikiPage.tsx", page)):
        for forbidden in (
            "C:\\Users", "D:\\", "127.0.0.1", "http://", "https://",
            "002541", "鸿路", "万0.854", "国盛",
        ):
            assert forbidden not in src, f"{label} 包含禁用敏感或外链标识：{forbidden}"

    probe = _wiki_probe()
    assert "research" in probe["moduleIds"]
    assert probe["glossaryCount"] >= 102
    assert set(QUANT_RESEARCH_TERM_IDS).issubset(probe["glossaryIds"])

    # 验证新增词条的检索与定位行为
    if NODE:
        script = """
import { filterGlossary, resolveTermId } from %s;
process.stdout.write(JSON.stringify({
  ablation: filterGlossary('消融实验', 'research').map((item) => item.id),
  surv: resolveTermId('幸存者偏差'),
  cagr: resolveTermId('CAGR'),
}));
""" % json.dumps(WIKI_DATA.resolve().as_uri())
        completed = subprocess.run(
            [NODE, "--input-type=module", "-e", script],
            cwd=str(ROOT),
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=60,
            check=False,
        )
        assert completed.returncode == 0, completed.stderr
        res = json.loads(completed.stdout)
        assert "ablation-study" in res["ablation"]
        assert res["surv"] == "survivorship-bias"
        assert res["cagr"] == "cagr"
