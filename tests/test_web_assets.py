"""静态检查：React/Vite 前端源码与离线构建产物存在、相对资源可解析、无外链 CDN、无内联事件、导航与核心契约完备。

这些检查不启动浏览器、不访问网络，只读本地文件，适合在 CI 中快速发现
「构建产物缺失 / 路由或页面被删 / 误引 CDN 或内联脚本」这类前端回归。
"""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "src" / "finhub" / "web"
INDEX = WEB / "index.html"
ASSETS_DIR = WEB / "static" / "assets"

FRONTEND = ROOT / "frontend"
FE_SRC = FRONTEND / "src"
FE_PAGES = FE_SRC / "pages"
FE_COMPONENTS = FE_SRC / "components"
FE_INDEX = FRONTEND / "index.html"
CSS = FE_SRC / "index.css"
TOKENS_CSS = FE_SRC / "styles" / "tokens.css"
API_TS = FE_SRC / "lib" / "api.ts"
MEMORY_TS = FE_SRC / "lib" / "memory.ts"
APP_TSX = FE_SRC / "App.tsx"
APP_SHELL_TSX = FE_SRC / "components" / "layout" / "AppShell.tsx"
GRID_CHART_TSX = FE_SRC / "components" / "charts" / "GridLadderChart.tsx"
DATA_TABLE_TSX = FE_SRC / "components" / "ui" / "DataTable.tsx"

ROUTES = ["overview", "compare", "screener", "grid", "backtest", "track", "overlap", "ops", "wiki"]
NAV_ROUTES = ["overview", "compare", "screener", "grid", "track", "overlap", "ops", "wiki"]
PAGE_FILES = [
    FE_PAGES / "OverviewPage.tsx",
    FE_PAGES / "ComparePage.tsx",
    FE_PAGES / "ScreenerPage.tsx",
    FE_PAGES / "GridPage.tsx",
    FE_PAGES / "BacktestWorkspace.tsx",
    FE_PAGES / "TrackPage.tsx",
    FE_PAGES / "OverlapPage.tsx",
    FE_PAGES / "OpsPage.tsx",
    FE_PAGES / "WikiPage.tsx",
    FE_SRC / "data" / "wikiData.js",
]

CDN_MARKERS = (
    "cdn.jsdelivr.net",
    "unpkg.com",
    "fonts.googleapis.com",
    "fonts.gstatic.com",
    "cdnjs.cloudflare.com",
)

# 第三方打包依赖（React / Remix Router / ECharts / ZRender）可能包含 XML 命名空间或错误说明 URL，
# 但绝不允许出现静态资源 CDN、外部字体或外部 API 请求域名。
ALLOWED_VENDOR_URL_PREFIXES = (
    "http://www.w3.org/",
    "http://localhost",
    "https://reactjs.org/",
    "https://reactrouter.com/",
    "https://github.com/ecomfe/zrender",
    "https://github.com/ungap/",
)


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _read_bundle(page_path: Path, component_dir: Path | None = None) -> str:
    parts = [_read(page_path)]
    if component_dir is not None and component_dir.is_dir():
        for path in sorted(component_dir.rglob("*")):
            if path.is_file() and path.suffix in {".ts", ".tsx"}:
                parts.append(_read(path))
    return "\n".join(parts)


def _built_text_files() -> list[Path]:
    files = [INDEX]
    if ASSETS_DIR.is_dir():
        files.extend(sorted(ASSETS_DIR.glob("*.js")))
        files.extend(sorted(ASSETS_DIR.glob("*.css")))
    return [p for p in files if p.is_file()]


def _frontend_source_files() -> list[Path]:
    files = [FE_INDEX, CSS, TOKENS_CSS]
    for pattern in ("*.ts", "*.tsx", "*.js", "*.css"):
        files.extend(sorted(FE_SRC.rglob(pattern)))
    return [p for p in files if p.is_file()]


def test_index_and_assets_exist():
    assert INDEX.is_file(), "缺少 src/finhub/web/index.html"
    assert ASSETS_DIR.is_dir(), "缺少 src/finhub/web/static/assets 目录"
    js_files = list(ASSETS_DIR.glob("*.js"))
    css_files = list(ASSETS_DIR.glob("*.css"))
    woff2_files = list(ASSETS_DIR.glob("*.woff2"))
    assert js_files, "构建产物缺少 JS bundle"
    assert css_files, "构建产物缺少 CSS bundle"
    assert woff2_files, "构建产物缺少离线打包的本地字体 (.woff2)"
    assert 1 <= len(woff2_files) <= 4, f"只应打包 Latin 子集 woff2 字体，实际 {len(woff2_files)} 个"
    assert not list(ASSETS_DIR.glob("*.woff")), "不应打包旧版 .woff 字体"
    assert all("latin" in p.name and "latin-ext" not in p.name for p in woff2_files), "不应包含非 latin 多语种字体子集"

    for path in [APP_TSX, FE_SRC / "main.tsx", API_TS, MEMORY_TS, APP_SHELL_TSX, GRID_CHART_TSX]:
        assert path.is_file(), f"缺少核心前端源码 {path.name}"
    for path in PAGE_FILES:
        assert path.is_file(), f"缺少页面源码 {path.name}"


def test_index_references_relative_assets():
    html = _read(INDEX)
    assert "./static/assets/" in html
    assert 'type="module"' in html
    assert 'name="csrf-token"' in html or "__CSRF_TOKEN__" in html, "缺少 CSRF token 注入占位"
    # 静态资源与 API 都必须相对路径，部署在 /hub/ 时才能正确解析
    assert not re.search(r'(?:src|href)="/', html), "index.html 中存在绝对资源路径"


def test_index_module_and_css_exist():
    html = _read(INDEX)
    refs = re.findall(r'(?:src|href)="([^"]+\.(?:js|css))"', html)
    assert refs, "index.html 未引用任何静态 JS/CSS 资源"
    for rel in refs:
        target = (WEB / rel).resolve()
        assert target.is_file(), f"index.html 引用的资源不存在：{rel}"


def test_no_external_urls_or_cdn():
    # 1. 所有前端源代码、模板与 built index/CSS 不得出现任何 http(s) 外链与 CDN。
    source_offenders = []
    for path in [*_frontend_source_files(), INDEX, *ASSETS_DIR.glob("*.css")]:
        text = _read(path)
        assert "data:font/" not in text, f"{path.name} 包含 base64 内联字体（会被 CSP font-src 'self' 拦截）"
        if re.search(r"https?://", text):
            source_offenders.append(str(path.relative_to(ROOT)))
        for marker in CDN_MARKERS:
            if marker in text:
                source_offenders.append(f"{path.relative_to(ROOT)} ({marker})")
    assert not source_offenders, "前端源码或 CSS 不应引用外链资源：" + ", ".join(sorted(set(source_offenders)))

    # 2. 构建产物 JS 不得包含任何 CDN 与未登记外部 URL。
    url_re = re.compile(r"https?://[^\s'\"`<>)]+")
    js_offenders = []
    for path in ASSETS_DIR.glob("*.js"):
        text = _read(path)
        for marker in CDN_MARKERS:
            if marker in text:
                js_offenders.append(f"{path.name} ({marker})")
        for url in url_re.findall(text):
            if not url.startswith(ALLOWED_VENDOR_URL_PREFIXES):
                js_offenders.append(f"{path.name}: {url}")
    assert not js_offenders, "前端构建 JS 存在异常外链：" + ", ".join(sorted(set(js_offenders)))


def test_no_inline_event_handlers_or_scripts():
    pattern = re.compile(r"""<[^>]+\son[a-z]+\s*=\s*["']""", re.IGNORECASE)
    html = _read(INDEX)
    assert not pattern.search(html), "index.html 存在内联事件处理器"
    # 不得有未带 src 的内联 <script>（会违反 CSP script-src 'self'）
    assert not re.search(r"<script(?![^>]*\bsrc=)[^>]*>", html, re.IGNORECASE), "index.html 存在内联 script"


def test_all_routes_registered_and_linked():
    app_tsx = _read(APP_TSX)
    for route in ROUTES:
        assert f'path="/{route}"' in app_tsx, f"App.tsx 未注册路由 /{route}"
    shell_tsx = _read(APP_SHELL_TSX)
    for route in NAV_ROUTES:
        assert f"path: '/{route}'" in shell_tsx, f"AppShell 导航缺少 /{route}"
    assert "网格百科" in shell_tsx, "AppShell 导航缺少「网格百科」入口文案"


def test_nav_primary_and_secondary_grouping():
    shell_tsx = _read(APP_SHELL_TSX)
    primary_match = re.search(
        r"export const PRIMARY_NAV_ITEMS: readonly NavRouteItem\[\] = \[(.*?)\];",
        shell_tsx,
        re.DOTALL,
    )
    secondary_match = re.search(
        r"export const SECONDARY_NAV_ITEMS: readonly NavRouteItem\[\] = \[(.*?)\];",
        shell_tsx,
        re.DOTALL,
    )
    assert primary_match, "未找到 PRIMARY_NAV_ITEMS 定义"
    assert secondary_match, "未找到 SECONDARY_NAV_ITEMS 定义"
    primary_keys = re.findall(r"key:\s*'([^']+)'", primary_match.group(1))
    secondary_keys = re.findall(r"key:\s*'([^']+)'", secondary_match.group(1))
    assert primary_keys == ["overview", "screener", "grid"]
    assert "compare" not in primary_keys and "track" not in primary_keys
    assert secondary_keys == ["compare", "track", "juejin", "overlap", "wiki"]


def test_pages_export_components():
    for path in PAGE_FILES:
        if path.suffix in {".js", ".ts"}:
            continue
        stem = path.stem
        text = _read(path)
        assert f"export function {stem}" in text, f"{path.name} 未导出 {stem} 组件"


def test_api_uses_relative_base():
    api = _read(API_TS)
    assert "const API_BASE = 'api/v1'" in api
    assert "http://" not in api and "https://" not in api
    assert "X-CSRF-Token" in api


def test_no_build_dependencies_in_page():
    html = _read(INDEX)
    assert "node_modules" not in html
    assert "{{" not in html.replace("{{CSRF_TOKEN}}", ""), "index.html 存在未处理的模板变量"


def test_router_parses_query_params():
    app_tsx = _read(APP_TSX)
    grid_tsx = _read(FE_PAGES / "GridPage.tsx")
    wiki_tsx = _read(FE_PAGES / "WikiPage.tsx")
    assert "HashRouter" in app_tsx, "App.tsx 应使用 HashRouter"
    assert "useSearchParams" in grid_tsx, "GridPage 需要解析 #/grid?code=... 查询参数"
    assert "useSearchParams" in wiki_tsx, "WikiPage 需要解析 #/wiki?term=... 查询参数"
    assert "backtest: '网格分析 · 5 分钟回测'" in app_tsx, "ROUTE_TITLES 缺少 backtest 标题"


def test_grid_page_integrates_backtest_and_grouped_inputs():
    grid_tsx = _read_bundle(FE_PAGES / "GridPage.tsx", FE_COMPONENTS / "grid")
    assert "BacktestWorkspace" in grid_tsx
    assert 'id="grid-form"' in grid_tsx
    assert 'id="grid-5m-workspace"' in grid_tsx
    assert 'id="grid-summary"' in grid_tsx
    assert "screenerItems" in grid_tsx


def test_grid_summary_geometric_and_min_fee_guard():
    """总结看板：精确等比档位 + 5m 回测优先 + 最低佣金侵蚀警示 + 文档/构建产物同步。"""
    grid_tsx = _read_bundle(FE_PAGES / "GridPage.tsx", FE_COMPONENTS / "grid")
    summary_tsx = _read(FE_COMPONENTS / "grid" / "GridSummarySection.tsx")
    summary_ts = _read(FE_SRC / "lib" / "gridSummary.ts")
    guide = _read(ROOT / "docs" / "product" / "USER_GUIDE.md")
    architecture = _read(ROOT / "docs" / "technical" / "ARCHITECTURE.md")

    # 1) GridPage 必须消费纯计算模块，不再使用线性比例 / 算术中值估算。
    assert "from '@/lib/gridSummary'" in grid_tsx
    assert "summarizeGrid(" in grid_tsx
    assert "minFeeErosion(" in grid_tsx
    assert "buy_levels" in grid_tsx and "capital_required" in grid_tsx
    assert "(effUpper - curPrice) / (effUpper - effLower)" not in grid_tsx, "底仓不应再按线性比例估算"
    assert "((effLower + effUpper) / 2)" not in grid_tsx, "资金不应再按算术中值估算"

    # 2) 纯函数口径：等比档位、最高档不买、可转债 10 张/手、最低佣金门槛。
    for token in ("buildGeometricLevels", "summarizeGrid", "minFeeErosion", "lotSizeForCode"):
        assert f"export function {token}" in summary_ts, f"gridSummary.ts 缺少纯函数 {token}"
    assert "(1 + gap)" in summary_ts or "1 + gap" in summary_ts
    assert "MAX_LEVELS" in summary_ts
    assert "'cb'" in summary_ts and "LOT_SIZE_CB = 10" in summary_ts
    assert "LOT_SIZE_STOCK_ETF = 100" in summary_ts

    # 3) 警示必须位于 #grid-summary 内，且仅在触发时渲染。
    summary_start = summary_tsx.index('id="grid-summary"')
    summary_block = summary_tsx[summary_start:]
    assert "最低佣金侵蚀警示" in summary_block
    assert '<InlineNotice tone={feeWarning.severity}' in summary_block
    assert "{feeWarning && (" in summary_block
    for label in ("触发门槛", "实际单边佣金率", "双边总成本率", "含卖出印花税与双边过户费", "每格手数", "网格间距 k"):
        assert label in summary_block, f"最低佣金警示缺少口径：{label}"

    # 4) 构建产物包含同一警示文案，且仍无外链 CDN（离线资产）。
    built_js = "\n".join(_read(path) for path in sorted(ASSETS_DIR.glob("*.js")))
    for label in ("最低佣金侵蚀警示", "触发门槛", "双边总成本率", "精确等比档位"):
        assert label in built_js, f"构建产物缺少看板文案：{label}"
    for marker in CDN_MARKERS:
        assert marker not in built_js, f"构建产物出现外链 CDN：{marker}"

    # 5) 用户手册与架构说明同步。
    for label in ("精确等比档位", "最低佣金侵蚀实时警示", "双边总成本率", "10 张/手", "capital_required"):
        assert label in guide, f"USER_GUIDE §4 缺少：{label}"
    for label in ("gridSummary.ts", "buildGeometricLevels", "minFeeErosion", "capital_required"):
        assert label in architecture, f"ARCHITECTURE §7 缺少：{label}"


def test_backtest_page_is_independent_and_uses_contract():
    page = _read_bundle(FE_PAGES / "BacktestWorkspace.tsx", FE_COMPONENTS / "backtest")
    api_ts = _read(API_TS)
    for endpoint in ("backtest5mOptions", "backtest5mRun", "backtest5mPlateau"):
        assert endpoint in api_ts, f"api.ts 缺少 {endpoint}"
    for call in ("api.backtest5mOptions(", "api.backtest5mRun(", "api.backtest5mPlateau("):
        assert call in page, f"BacktestWorkspace 未调用 {call}"
    # 独立组件：不反向 import GridPage，避免循环依赖与状态耦合
    assert "GridPage" not in page
    assert "export function BacktestWorkspace" in page


def test_screener_empty_state_distinguishes_never_screened():
    """空库（initdb 后未筛选）不能渲染成「没有符合条件的标的」。"""
    page = _read_bundle(FE_PAGES / "ScreenerPage.tsx", FE_COMPONENTS / "screener")
    assert "has_run" in page, "ScreenerPage 需要消费后端筛选运行状态 has_run"
    assert "尚未执行筛选" in page
    assert "没有符合条件的标的" in page
    assert "has_run === true" in page
    assert "这不等于「市场上没有合格标的」" in page
    router = _read(ROOT / "src" / "finhub" / "api" / "routers" / "screener.py")
    assert "screening.assets_overview(repos)" in router
    assert "screening.list_items_payload(" in router
    service = _read(ROOT / "src" / "finhub" / "services" / "screening.py")
    assert service.count("screen_has_run(repos)") >= 2


def test_backtest_page_price_limit_report_and_tpe():
    """本轮新增能力的前端接线：涨跌停阈值 / 绩效报告 / TPE 参数搜索。"""
    page = _read_bundle(FE_PAGES / "BacktestWorkspace.tsx", FE_COMPONENTS / "backtest")
    api_ts = _read(API_TS)

    assert re.search(
        r"backtest5mReport\(payload[^)]*\)\s*\{[^}]*return post\('backtest5m/report', payload, \{ timeoutMs: 180000",
        api_ts,
        re.DOTALL,
    ), "api.ts backtest5mReport 应 POST backtest5m/report 且超时 180000"
    assert re.search(
        r"backtest5mOptimize\(payload[^)]*\)\s*\{[^}]*return post\('backtest5m/optimize', payload, \{ timeoutMs: 900000",
        api_ts,
        re.DOTALL,
    ), "api.ts backtest5mOptimize 应 POST backtest5m/optimize 且超时 900000"
    assert "backtest5mReportUrl(" in api_ts
    assert "/backtest5m/report/" in api_ts and "encodeURIComponent" in api_ts

    for call in ("api.backtest5mReport(", "api.backtest5mOptimize(", "api.backtest5mReportUrl("):
        assert call in page, f"BacktestWorkspace 未调用 {call}"
    assert 'id="bt-price-limit"' in page, "单次回测缺少涨跌停阈值输入"
    assert 'id="bt-plateau-price-limit"' in page, "参数高原缺少涨跌停阈值输入"
    assert 'id="bt-opt-price-limit"' in page, "参数搜索缺少涨跌停阈值输入"
    assert page.count("price_limit_pct: asOptionalNum(") == 3, "三个 POST body 都应携带 price_limit_pct"

    for label in ("生成绩效报告", "打开报告", "内置（自包含）", "quantstats", "warnings", "bt-report-engine"):
        assert label in page, f"BacktestWorkspace 缺少绩效报告文案/控件：{label}"
    assert 'target="_blank"' in page and 'rel="noopener"' in page, "报告链接应新窗口打开且带 rel=noopener"

    for label in ("参数搜索（TPE）", "startup_trials", "compare_grid", "fallback_reason",
                  "baseline_grid", "matched_tpe_best", "n_trials", "sampler", "seed"):
        assert label in page, f"BacktestWorkspace 缺少参数搜索字段/文案：{label}"

    for label in ("优先读取本地缓存", "按需", "backtest5m/ensure", "涨跌停", "optuna",
                  "不代表未来收益"):
        assert label in page, f"BacktestWorkspace 缺少说明文案：{label}"
    assert "api.backtest5mEnsure(" in page
    assert "backtest5mEnsure(" in _read(API_TS)


def test_backtest_workspace_min_fee_surcharge_warning():
    """单次回测结果区展示费率佣金 vs 最低佣金差额，并按 surcharge 渲染警示。"""
    page = _read_bundle(FE_PAGES / "BacktestWorkspace.tsx", FE_COMPONENTS / "backtest")
    for key in (
        "rate_commission",
        "min_fee_surcharge",
        "min_fee_trades",
        "min_fee_surcharge_pct",
    ):
        assert key in page, f"BacktestWorkspace 未消费费用拆解字段 {key}"

    assert 'id="bt-fee-breakdown"' in page
    assert "按费率佣金 vs 最低佣金差额" in page
    assert "minFeeSurcharge != null && minFeeSurcharge > 0" in page, \
        "仅当 min_fee_surcharge > 0 时渲染最低佣金侵蚀警示"
    assert '<InlineNotice tone="warn">' in page
    for label in ("最低佣金侵蚀", "补足差额", "占总费用", "提高单格金额", "减少格数"):
        assert label in page, f"最低佣金警示缺少文案：{label}"

    built = "\n".join(_read(path) for path in sorted(ASSETS_DIR.glob("*.js")))
    assert "min_fee_surcharge" in built, "构建产物未包含最低佣金补足差额字段"
    assert "rate_commission" in built


def test_backtest_plateau_sampler_and_report_auto_defaults():
    """参数高原扫描方式（grid/tpe）与报告默认引擎 auto 的前端接线。"""
    page = _read_bundle(FE_PAGES / "BacktestWorkspace.tsx", FE_COMPONENTS / "backtest")

    for field_id in ("bt-plateau-sampler", "bt-plateau-trials", "bt-plateau-seed", "bt-plateau-startup"):
        assert f'id="{field_id}"' in page, f"参数高原缺少字段 {field_id}"
    assert "穷举（热力图完整）" in page
    assert "贝叶斯采样（更快）" in page
    for option in ('min="1" max="500" step="1"', 'min="0" step="1"', 'min="1" max="200" step="1"'):
        assert option in page, f"参数高原 TPE 输入缺少范围 {option}"

    for key in (
        "sampler: pSampler || DEFAULTS.plateau_sampler",
        "n_trials: Number(pTrials)",
        "seed: Number(pSeed)",
        "startup_trials: Number(pStartup)",
    ):
        assert key in page, f"参数高原 payload 缺少 {key}"
    assert "firstValue(pSrc, ['sampler'])" in page
    for key in ("n_trials", "seed", "startup_trials"):
        assert f"firstNum(pSrc, ['{key}'])" in page, f"参数高原默认值缺少 {key}"
    for fallback in ("plateau_sampler: 'auto'", "plateau_n_trials: 24",
                     "plateau_seed: 42", "plateau_startup_trials: 8"):
        assert fallback in page, f"参数高原本地默认值缺少 {fallback}"

    for label in ("搜索统计", "扫描方式", "n_trials（仅 TPE 生效）",
                  "实际评估次数", "全网格评估量（窗口 × 网格点数）", "加速比（相对全网格）",
                  "热力图覆盖", "cells_evaluated", "cells_total", "speedup_vs_grid",
                  "TPE 只回测被采样组合，热力图可能不完整；需要完整热力图请用穷举。",
                  "本次选参搜索", "fallback_reason"):
        assert label in page, f"参数高原结果区缺少 {label}"
    assert "自动（≤1000 组合全穷举，推荐）" in page
    assert 'id="bt-plateau-max-gap-pct"' in page
    assert 'id="bt-heatmap-scale-row"' in page
    assert "gap_capped" in page

    assert "report_engine: 'builtin'" in page
    assert page.index("['builtin', '内置（自包含，默认）']") < page.index("['auto', '自动（优先 quantstats）']"), \
        "报告引擎下拉应把 builtin 放第一"
    assert "默认内置（自包含）引擎" in page
    assert "自动回退内置" in page
    assert 'id="bt-advanced-verify"' in page
    assert "heavy_backtest_enabled" in page


def test_screener_column_tips_match_metric_units():
    """表头提示必须与后端公式 / 表格百分数展示同口径。"""
    page = _read_bundle(FE_PAGES / "ScreenerPage.tsx", FE_COMPONENTS / "screener")
    slope_tip = re.search(r"slope_ann:\s*'([^']*)'", page)
    assert slope_tip, "ScreenerPage 缺少 slope_ann 表头提示"
    assert "× 242" in slope_tip.group(1), "趋势斜率应按 A_SHARE_YEAR_DAYS=242 年化"
    assert "× 250" not in slope_tip.group(1), "趋势斜率提示不得再写 × 250"

    ch_tip = re.search(r"ch_width:\s*'([^']*)'", page)
    assert ch_tip, "ScreenerPage 缺少 ch_width 表头提示"
    assert "15%–50%" in ch_tip.group(1), "通道宽度提示应使用百分数区间 15%–50%"
    assert "0.15–0.50" not in ch_tip.group(1), "通道宽度提示不得混用小数区间"
    assert "pctField(r, 'ch_width', 2)" in page, "通道宽度列按百分数渲染，提示需保持同单位"

    config_src = _read(ROOT / "src" / "finhub" / "core" / "screen_config.py")
    assert "A_SHARE_YEAR_DAYS = 242" in config_src, "ScreenerPage 的 242 需与后端常量一致"


def test_screener_has_full_columns_and_header_info():
    page = _read_bundle(FE_PAGES / "ScreenerPage.tsx", FE_COMPONENTS / "screener")
    table_tsx = _read(DATA_TABLE_TSX)
    assert "SORT_KEYS" in page and "suspend_ratio" in page, "筛选页缺少 sort 白名单字段"
    assert "tip:" in page and "aria-label=" in table_tsx, "筛选页缺少表头指标解释弹窗"
    assert "navigate('/grid?code=" in page, "行分析按钮应通过 navigate 跳转"
    for label in ("ADF p", "Hurst", "通道宽度", "穿越次数", "趋势斜率", "停牌占比", "操作"):
        assert label in page, f"筛选表头缺少列：{label}"
    assert "percentValue" in page and "pctField" in page, "百分数字段应统一走 pct() 格式化"


def test_input_memory_module_and_url_code_priority():
    memory = _read(MEMORY_TS)
    assert "finhub.memory.v1" in memory, "输入记忆 key 应带 finhub.memory.v1 前缀"
    assert "localStorage" in memory
    assert "csrf" in memory.lower() and "password" in memory.lower(), "记忆模块应跳过 CSRF / 密码类控件"
    grid = _read_bundle(FE_PAGES / "GridPage.tsx", FE_COMPONENTS / "grid")
    assert "saveValue" in grid and "useSearchParams" in grid and "safeCode" in grid, "网格页应支持输入记忆与 URL code 优先级"
    for field_id in ("g-code", "g-fee", "g-min-fee", "g-stamp-tax", "g-transfer-fee", "g-lower", "g-upper", "g-stop"):
        assert f'id="{field_id}"' in grid, f"网格表单缺少字段 {field_id}"


def test_grid_overlay_uses_kline_tail_and_has_fallback():
    charts = _read(GRID_CHART_TSX)
    assert "klines" in charts and "收盘价" in charts, "档位图缺少 120 日收盘价叠加"
    assert "主" in charts and "辅" in charts, "主/辅助网格档位线缺失"
    assert "现价" in charts, "现价横线缺失"
    assert "120" in charts
    assert "等位阶梯图" in charts


def test_grid_page_embedded_5m_backtest():
    grid = _read(FE_PAGES / "GridPage.tsx")
    bt = _read(FE_PAGES / "BacktestWorkspace.tsx")
    api_ts = _read(API_TS)
    assert "<BacktestWorkspace" in grid, "网格分析页缺少整合的 5 分钟回测工作台"
    assert "getSharedParams" in grid and "getSharedParams" in bt
    assert "backtest5mRun(" in api_ts
    assert "来自参数高原锁定" in grid and "来自 TPE 参数搜索" in grid


def test_plateau_error_copy_no_baostock_disabled_wording():
    sources = "\n".join(_read(path) for path in _frontend_source_files())
    assert "服务器未启用 BaoStock" not in sources
    assert "缓存缺少该标的" in sources, "参数高原错误提示应说明缓存缺失与按需补数"
    assert "按需" in sources and "backtest5mEnsure" in sources


def test_screener_table_numeric_alignment():
    table_tsx = _read(DATA_TABLE_TSX)
    screener_tsx = _read_bundle(FE_PAGES / "ScreenerPage.tsx", FE_COMPONENTS / "screener")
    assert "font-mono" in table_tsx or "tabular-nums" in _read(CSS), "表格数值列应使用等宽对齐"
    assert "align: 'right'" not in screener_tsx and "align: 'center'" not in screener_tsx, "筛选表格全列应左对齐"


def test_desktop_topbar_removed_mobile_menu_kept():
    shell_tsx = _read(APP_SHELL_TSX)
    assert 'id="datebar"' not in shell_tsx, "桌面端顶部日期与跳转栏应已移除"
    assert "代码跳转" not in shell_tsx, "顶部代码跳转框应已移除"
    assert "打开导航菜单" in shell_tsx and "lg:hidden" in shell_tsx, "移动端侧边栏抽屉触发按钮应保留"


def test_section_card_header_mobile_wrap_guard():
    card_tsx = _read(FE_SRC / "components" / "ui" / "Card.tsx")
    assert "min-w-[180px]" in card_tsx, "SectionCard 标题栏需保留最小宽度阈值，避免窄屏下操作区把标题挤成单字竖排"
    assert "max-w-full" in card_tsx, "SectionCard actions 容器需限制 max-w-full 支持窄屏折行"


def test_portfolio_backtest_ui_built_assets_and_zero_cdn():
    """Stage B3：重叠页组合回测入口、ECharts 联合净值与离线构建产物。"""
    page = _read(FE_PAGES / "OverlapPage.tsx")
    chart = _read(FE_SRC / "components" / "charts" / "PortfolioEquityChart.tsx")
    api_ts = _read(API_TS)

    for field_id in ("ov-portfolio", "ov-portfolio-run", "ov-portfolio-capital",
                     "ov-portfolio-codes"):
        assert f'id="{field_id}"' in page, f"组合回测面板缺少字段 {field_id}"
    assert "data-portfolio-code=" in page
    assert "data-portfolio-weight=" in page
    for endpoint in ("portfolioEtfOptions", "portfolioBacktest"):
        assert endpoint in api_ts, f"api.ts 缺少 {endpoint}"
    assert "portfolio/etf-options" in api_ts and "portfolio/backtest" in api_ts
    for wording in ("低重叠 ETF 组合回测", "组合联合净值", "ETF 印花税 0", "无未来函数"):
        assert wording in page or wording in chart, f"缺少组合回测文案/口径：{wording}"
    assert "PortfolioEquityChart" in page, "组合回测面板未接入 ECharts 联合净值图"
    assert "BaseEChart" in chart and ("单腿" in chart or "legs.map" in chart)
    assert "归一化净值" in chart

    built = "\n".join(_read(path) for path in _built_text_files() if path.suffix == ".js")
    for marker in ("低重叠 ETF 组合回测", "组合联合净值", "portfolio/backtest", "ov-portfolio"):
        assert marker in built, f"src/finhub/web 构建产物缺少组合回测交互：{marker}"
    # 零外链 CSP 合规由 test_no_external_urls_or_cdn 统一锁定；这里额外确认新产物无 CDN。
    assert not any(marker in built for marker in CDN_MARKERS)


def test_backtest_page_reanchor_controls():
    """Stage B2：单次回测页支持可选移网参数与移网次数/换手成本展示。"""
    page = _read_bundle(FE_PAGES / "BacktestWorkspace.tsx", FE_COMPONENTS / "backtest")

    # 单次回测使用字面 id；另外两个页签复用带前缀的同一组控件。
    for field_id in ("bt-reanchor-mode", "bt-reanchor-days", "bt-reanchor-cooldown"):
        assert f'id="{field_id}"' in page, f"缺少移网参数控件 {field_id}"
    for prefix in ("bt-plateau-reanchor", "bt-opt-reanchor"):
        assert f"renderReanchorFields('{prefix}')" in page, f"缺少 {prefix} 移网控件"
    for label in ("移网模式", "滚动再锚定", "移网触发连续天数", "移网冷却交易日"):
        assert label in page, f"移网表单缺少中文标签：{label}"

    # 三个 POST body 都携带移网参数；breakout 时清空手动上下限，避免与后端互斥规则冲突。
    assert page.count("reanchor_mode: reanchorMode") == 1
    assert page.count("reanchor_days: Number(reanchorDays)") == 1
    assert page.count("reanchor_cooldown_days: Number(reanchorCooldown)") == 1
    assert "withReanchor(mergeShared" in page
    assert "lower: null, upper: null" in page
    assert "动态移网模式下请留空区间上下限" in page

    # 结果区展示移网次数、换手成交额、换手费用与事件列表。
    assert 'id="bt-reanchor-summary"' in page
    for key in ("reanchor_count", "reanchor_fees", "reanchor_turnover", "reanchor_events"):
        assert key in page, f"结果区未消费移网诊断字段 {key}"
    for label in ("移网次数", "移网换手成交额", "移网换手费用", "移网事件"):
        assert label in page, f"移网结果区缺少文案：{label}"
    assert "移网平旧仓" in page and "移网建新底仓" in page

    # 离线构建产物包含同一组控件/文案，且不引入外链 CDN。
    built = "\n".join(_read(path) for path in sorted(ASSETS_DIR.glob("*.js")))
    for marker in ("bt-reanchor-mode", "移网模式", "移网次数", "移网换手费用", "reanchor_count"):
        assert marker in built, f"src/finhub/web 构建产物缺少移网能力：{marker}"
    assert not any(marker in built for marker in CDN_MARKERS)


def test_mobile_theme_toggle_and_color_scheme_sync():
    """移动端日/夜间模式切换：防强制暗色 (only light)、meta 同步、旧版 WebView 兜底与抽屉三态控件。"""
    theme_tsx = _read(FE_SRC / "hooks" / "useTheme.tsx")
    tokens_css = _read(TOKENS_CSS)
    shell_tsx = _read(APP_SHELL_TSX)

    for marker in (
        'meta[name="color-scheme"]',
        "only light",
        'meta[name="theme-color"]',
        "root.classList.toggle('light'",
        "root.classList.toggle('dark'",
        "addListener",
        "visibilitychange",
        "pageshow",
        "'storage'",
    ):
        assert marker in theme_tsx, f"useTheme.tsx 缺少移动端主题同步逻辑：{marker}"

    for marker in (
        "color-scheme: light dark;",
        "html.light",
        "color-scheme: only light;",
        "html:not(.light)",
        "html.dark",
    ):
        assert marker in tokens_css, f"tokens.css 缺少主题样式规则：{marker}"

    for marker in (
        'id="theme-toggle"',
        "touch-manipulation",
        "外观主题",
        "跟随系统",
        "浅色",
        "深色",
    ):
        assert marker in shell_tsx, f"AppShell.tsx 缺少移动端主题切换控件：{marker}"

    built_js = "\n".join(_read(path) for path in sorted(ASSETS_DIR.glob("*.js")))
    built_css = "\n".join(_read(path) for path in sorted(ASSETS_DIR.glob("*.css")))
    assert "only light" in built_js and "外观主题" in built_js, "构建产物 JS 未包含最新移动端主题切换逻辑"
    assert "only light" in built_css, "构建产物 CSS 未包含 only light 防强制暗色规则"
