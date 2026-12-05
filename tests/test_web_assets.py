"""静态检查：前端资源存在、模块引用可解析、无外链、无内联事件、七页导航已注册。

这些检查不启动浏览器、不访问网络，只读本地文件，适合在 CI 中快速发现
「页面被删 / 改错 import 路径 / 误引 CDN」这类前端回归。
"""
from __future__ import annotations

import re
from pathlib import Path

WEB = Path(__file__).resolve().parents[1] / "src" / "finhub" / "web"
INDEX = WEB / "index.html"
CSS = WEB / "static" / "css" / "app.css"
JS_DIR = WEB / "static" / "js"
PAGES = JS_DIR / "pages"
ROUTES = ["overview", "screener", "grid", "backtest", "track", "overlap", "ops", "wiki"]
NAV_ROUTES = ["overview", "screener", "grid", "track", "overlap", "ops", "wiki"]
PAGE_FILES = [PAGES / f"{name}.js" for name in ROUTES]


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _all_text_files() -> list[Path]:
    files = [INDEX, CSS]
    files.extend(sorted(JS_DIR.rglob("*.js")))
    return [p for p in files if p.exists()]


def test_index_and_assets_exist():
    assert INDEX.is_file(), "缺少 finhub/finhub/web/index.html"
    assert CSS.is_file(), "缺少 app.css"
    for path in [JS_DIR / "main.js", JS_DIR / "api.js", JS_DIR / "router.js",
                 JS_DIR / "format.js", JS_DIR / "ui.js", JS_DIR / "charts.js"]:
        assert path.is_file(), f"缺少核心模块 {path.name}"
    for path in PAGE_FILES:
        assert path.is_file(), f"缺少页面模块 {path.name}"


def test_index_references_relative_assets():
    html = _read(INDEX)
    assert "static/css/app.css" in html
    assert "static/js/main.js" in html
    assert 'type="module"' in html
    assert 'name="csrf-token"' in html or "__CSRF_TOKEN__" in html, "缺少 CSRF token 注入占位"
    # 静态资源与 API 都必须相对路径，部署在 /hub/ 时才能正确解析
    assert not re.search(r'(?:src|href)="/', html), "index.html 中存在绝对资源路径"


def test_javascript_import_paths_resolve():
    missing: list[str] = []
    for path in sorted(JS_DIR.rglob("*.js")):
        text = _read(path)
        for rel in re.findall(r"""(?:from\s+|import\s*\()['"](\.[^'"]+)['"]""", text):
            target = (path.parent / rel).resolve()
            if not target.exists():
                missing.append(f"{path.relative_to(WEB)} -> {rel}")
    assert not missing, "存在无法解析的相对 import：" + ", ".join(missing)


def test_index_module_and_css_exist():
    html = _read(INDEX)
    for rel in re.findall(r'(?:src|href)="([^"]+\.(?:js|css))"', html):
        target = (WEB / rel).resolve()
        assert target.is_file(), f"index.html 引用的资源不存在：{rel}"


def test_no_external_urls_or_cdn():
    offenders = []
    for path in _all_text_files():
        text = _read(path)
        if re.search(r"https?://", text):
            offenders.append(str(path.relative_to(WEB)))
        for marker in ("cdn.jsdelivr.net", "unpkg.com", "fonts.googleapis.com",
                       "fonts.gstatic.com", "cdnjs.cloudflare.com"):
            if marker in text:
                offenders.append(f"{path.relative_to(WEB)} ({marker})")
    assert not offenders, "前端不应引用外链资源：" + ", ".join(sorted(set(offenders)))


def test_no_inline_event_handlers():
    pattern = re.compile(r"""<[^>]+\son[a-z]+\s*=\s*["']""", re.IGNORECASE)
    offenders = []
    for path in _all_text_files():
        if pattern.search(_read(path)):
            offenders.append(str(path.relative_to(WEB)))
    assert not offenders, "存在内联事件处理器：" + ", ".join(offenders)


def test_all_routes_registered_and_linked():
    main = _read(JS_DIR / "main.js")
    for route in ROUTES:
        assert re.search(rf"^\s{{2}}{route}:\s*\{{", main, re.MULTILINE), f"main.js 未注册路由 {route}"
    html = _read(INDEX)
    for route in NAV_ROUTES:
        assert f'href="#/{route}"' in html, f"index.html 导航缺少 #/{route}"
    assert 'data-route="wiki"' in html, "index.html 导航缺少 wiki 的 data-route"
    assert "网格百科" in html, "index.html 导航缺少「网格百科」入口文案"


def test_pages_export_mount():
    for path in PAGE_FILES:
        text = _read(path)
        assert re.search(r"export function mount\s*\(", text), f"{path.name} 未导出 mount()"


def test_api_uses_relative_base():
    api = _read(JS_DIR / "api.js")
    assert "const API_BASE = 'api/v1'" in api
    assert "http://" not in api and "https://" not in api
    assert "X-CSRF-Token" in api


def test_no_build_dependencies_in_page():
    html = _read(INDEX)
    assert "node_modules" not in html
    assert "{{" not in html.replace("{{CSRF_TOKEN}}", ""), "index.html 存在未处理的模板变量"


def test_router_parses_query_params():
    router = _read(JS_DIR / "router.js")
    assert "currentLocation" in router, "router.js 应导出 currentLocation() 以解析 hash 查询串"
    assert "URLSearchParams" in router, "router.js 需要用 URLSearchParams 解析 #/grid?code=..."
    assert "params:" in router and "params," in router, "ctx 需要暴露 params"
    assert "backtest: '5分钟回测'" in router, "ROUTE_TITLES 缺少 backtest 标题"


def test_grid_page_integrates_backtest_and_grouped_inputs():
    grid_js = _read(PAGES / "grid.js")
    assert "from './backtest.js'" in grid_js
    assert "grid-hero-layout" in grid_js
    assert "grid-sidebar-form" in grid_js
    assert "grid-stock-card" in grid_js
    assert "grid-5m-workspace" in grid_js
    assert "screenerItems" in grid_js


def test_backtest_page_is_independent_and_uses_contract():
    page = _read(PAGES / "backtest.js")
    for endpoint in ("backtest5mOptions", "backtest5mRun", "backtest5mPlateau"):
        assert endpoint in _read(JS_DIR / "api.js"), f"api.js 缺少 {endpoint}"
    for call in ("api.backtest5mOptions(", "api.backtest5mRun(", "api.backtest5mPlateau("):
        assert call in page, f"backtest.js 未调用 {call}"
    # 独立页面：不 import 网格分析页，避免共享 DOM/状态
    assert "pages/grid" not in page and "from './grid.js'" not in page
    assert "export function mount" in page


def test_screener_empty_state_distinguishes_never_screened():
    """空库（initdb 后未筛选）不能渲染成「没有符合条件的标的」。"""
    page = _read(PAGES / "screener.js")
    assert "has_run" in page, "screener.js 需要消费后端筛选运行状态 has_run"
    assert "尚未执行筛选" in page
    assert "没有符合条件的标的" in page
    assert "state.data.has_run === true" in page
    assert "这不等于「市场上没有合格标的」" in page
    # 后端 items 契约必须提供 has_run，前端才可能区分两种空态
    router = _read(Path(__file__).resolve().parents[1] / "src" / "finhub" / "api"
                   / "routers" / "screener.py")
    assert 'screening.screen_has_run(repos)' in router


def test_backtest_page_price_limit_report_and_tpe():
    """本轮新增能力的前端接线：涨跌停阈值 / 绩效报告 / TPE 参数搜索。"""
    page = _read(PAGES / "backtest.js")
    api_js = _read(JS_DIR / "api.js")

    # api.js：三个新方法 + 同源下载 URL，沿用 timeouts / POST 封装
    assert re.search(
        r"backtest5mReport\(payload, options\) \{\s*return post\('backtest5m/report', payload, \{ timeoutMs: 180000",
        api_js,
    ), "api.js backtest5mReport 应 POST backtest5m/report 且超时 180000"
    assert re.search(
        r"backtest5mOptimize\(payload, options\) \{\s*return post\('backtest5m/optimize', payload, \{ timeoutMs: 900000",
        api_js,
    ), "api.js backtest5mOptimize 应 POST backtest5m/optimize 且超时 900000"
    assert "backtest5mReportUrl(fileName)" in api_js
    assert "/backtest5m/report/" in api_js and "encodeURIComponent" in api_js

    # 页面调用与涨跌停阈值字段
    for call in ("api.backtest5mReport(", "api.backtest5mOptimize(", "api.backtest5mReportUrl("):
        assert call in page, f"backtest.js 未调用 {call}"
    assert 'id="bt-price-limit"' in page, "单次回测缺少涨跌停阈值输入"
    assert 'id="bt-plateau-price-limit"' in page, "参数高原缺少涨跌停阈值输入"
    assert 'id="bt-opt-price-limit"' in page, "参数搜索缺少涨跌停阈值输入"
    assert page.count("price_limit_pct: asOptionalNum(") == 3, "三个 POST body 都应携带 price_limit_pct"

    # 绩效报告区块
    for label in ("生成绩效报告", "打开报告", "内置（自包含）", "quantstats", "warnings", "bt-report-engine"):
        assert label in page, f"backtest.js 缺少绩效报告文案/控件：{label}"
    assert 'target="_blank"' in page and 'rel="noopener"' in page, "报告链接应新窗口打开且带 rel=noopener"

    # TPE 参数搜索区块
    for label in ("参数搜索（TPE）", "startup_trials", "compare_grid", "fallback_reason",
                  "baseline_grid", "matched_tpe_best", "n_trials", "sampler", "seed"):
        assert label in page, f"backtest.js 缺少参数搜索字段/文案：{label}"

    # 数据链与限制文案更新，且不承诺收益；#29 后不再承诺自动补数
    for label in ("只读本地缓存", "不会在首次运行时自动联网补数", "涨跌停", "optuna",
                  "不代表未来收益"):
        assert label in page, f"backtest.js 缺少说明文案：{label}"
    assert "backtest5mEnsure" not in page


def test_backtest_plateau_sampler_and_report_auto_defaults():
    """参数高原扫描方式（grid/tpe）与报告默认引擎 auto 的前端接线。"""
    page = _read(PAGES / "backtest.js")

    # 参数高原：扫描方式下拉 + TPE 预算三输入
    for field_id in ("bt-plateau-sampler", "bt-plateau-trials", "bt-plateau-seed", "bt-plateau-startup"):
        assert f'id="{field_id}"' in page, f"参数高原缺少字段 {field_id}"
    assert '<option value="grid">穷举（热力图完整）</option>' in page
    assert '<option value="tpe">贝叶斯采样（更快）</option>' in page
    for option in ('min="1" max="500" step="1"', 'min="0" step="1"', 'min="1" max="200" step="1"'):
        assert option in page, f"参数高原 TPE 输入缺少范围 {option}"

    # payload 字段
    for key in (
        "sampler: value('bt-plateau-sampler')",
        "n_trials: asNum('bt-plateau-trials')",
        "seed: asNum('bt-plateau-seed')",
        "startup_trials: asNum('bt-plateau-startup')",
    ):
        assert key in page, f"参数高原 payload 缺少 {key}"
    # 默认值来自 options.defaults.plateau
    assert "firstValue(plateauSource, ['sampler'])" in page
    for key in ("n_trials", "seed", "startup_trials"):
        assert f"firstNum(plateauSource, ['{key}'])" in page, f"参数高原默认值缺少 {key}"
    for fallback in ("plateau_sampler: 'tpe'", "plateau_n_trials: 24",
                     "plateau_seed: 42", "plateau_startup_trials: 8"):
        assert fallback in page, f"参数高原本地默认值缺少 {fallback}"

    # 结果区：搜索统计、覆盖度、加速比、稀疏热力图说明、fold 搜索列
    for label in ("搜索统计", "扫描方式", "n_trials（仅 TPE 生效）",
                  "实际评估次数", "全网格评估量（窗口 × 网格点数）", "加速比（相对全网格）",
                  "热力图覆盖", "cells_evaluated", "cells_total", "speedup_vs_grid",
                  "TPE 只回测被采样组合，热力图可能不完整；需要完整热力图请用穷举。",
                  "本次选参搜索", "fallback_reason"):
        assert label in page, f"参数高原结果区缺少 {label}"

    # 报告默认引擎 auto，且下拉把自动放第一
    assert "report_engine: 'auto'" in page
    assert page.index("['auto', '自动（优先 quantstats）']") < page.index("['builtin', '内置（自包含）']"), \
        "报告引擎下拉应把 auto 放第一"
    assert "默认 auto：优先 quantstats" in page
    assert "已自动回退内置自包含引擎" in page


def test_screener_column_tips_match_metric_units():
    """表头提示必须与后端公式 / 表格百分数展示同口径。"""
    page = _read(PAGES / "screener.js")
    slope_tip = re.search(r"slope_ann:\s*'([^']*)'", page)
    assert slope_tip, "screener.js 缺少 slope_ann 表头提示"
    assert "× 242" in slope_tip.group(1), "趋势斜率应按 A_SHARE_YEAR_DAYS=242 年化"
    assert "× 250" not in slope_tip.group(1), "趋势斜率提示不得再写 × 250"

    ch_tip = re.search(r"ch_width:\s*'([^']*)'", page)
    assert ch_tip, "screener.js 缺少 ch_width 表头提示"
    assert "15%–50%" in ch_tip.group(1), "通道宽度提示应使用百分数区间 15%–50%"
    assert "0.15–0.50" not in ch_tip.group(1), "通道宽度提示不得混用小数区间"
    assert "pctField(row, 'ch_width', 2)" in page, "通道宽度列按百分数渲染，提示需保持同单位"

    config_src = _read(Path(__file__).resolve().parents[1] / "src" / "finhub"
                       / "core" / "screen_config.py")
    assert "A_SHARE_YEAR_DAYS = 242" in config_src, "screener.js 的 242 需与后端常量一致"


def test_screener_has_full_columns_and_header_info():
    page = _read(PAGES / "screener.js")
    assert "SORT_KEYS" in page and "suspend_ratio" in page, "筛选页缺少 sort 白名单字段"
    assert "th-info" in page and "data-tip-key" in page, "筛选页缺少表头 `ⓘ` 解释按钮"
    assert "data-analyze" in page and "#/grid" not in page, "行分析按钮应通过 ctx.navigate 跳转"
    for label in ("ADF p", "Hurst", "通道宽度", "穿越次数", "趋势斜率", "停牌占比", "操作"):
        assert label in page, f"筛选表头缺少列：{label}"
    assert "percentValue" in page and "pctField" in page, "百分数字段应统一走 pct() 格式化"


def test_input_memory_module_and_url_code_priority():
    memory = _read(JS_DIR / "memory.js")
    assert "finhub.memory.v1" in memory, "输入记忆 key 应带 finhub.memory.v1 前缀"
    assert "localStorage" in memory and "data-no-memory" in memory
    assert "csrf" in memory.lower() and "password" in memory.lower(), "记忆模块应跳过 CSRF / 密码类控件"
    grid = _read(PAGES / "grid.js")
    assert "installMemory" in grid and "pinned" in grid, "网格页应固定 URL code，避免被旧记忆覆盖"
    for field_id in ("g-code", "g-fee", "g-min-fee", "g-stamp-tax", "g-transfer-fee", "g-lower", "g-upper", "g-stop"):
        assert f'id="{field_id}"' in grid, f"网格表单缺少字段 {field_id}"


def test_grid_overlay_uses_kline_tail_and_has_fallback():
    charts = _read(JS_DIR / "charts.js")
    assert "klines" in charts and "ladder-close-line" in charts, "档位图缺少 120 日收盘价叠加"
    assert "ladder-grid-line is-" in charts, "主/辅助网格档位线缺失"
    assert "ladder-price-line" in charts, "现价横线缺失"
    assert "gridLadderOverlay" in charts and "120 日收盘价" in charts
    assert "ladder-grid-line" in _read(CSS), "档位叠加图缺少 CSS"
    # 无 klines 时仍保留旧等位阶梯兜底
    assert "等位阶梯图" in charts


def test_grid_page_embedded_5m_backtest():
    grid = _read(PAGES / "grid.js")
    bt = _read(PAGES / "backtest.js")
    api_js = _read(JS_DIR / "api.js")
    assert "mountBacktest(" in grid, "网格分析页缺少整合的 5 分钟回测工作台"
    assert "getSharedParams" in grid and "getSharedParams" in bt
    assert "backtest5mRun(" in api_js
    assert "来自参数高原锁定" in grid and "来自 TPE 参数搜索" in grid


def test_plateau_error_copy_no_baostock_disabled_wording():
    web_text = "\n".join(_read(path) for path in _all_text_files())
    assert "服务器未启用 BaoStock" not in web_text
    assert "缓存缺少该标的" in web_text, "参数高原错误提示应说明缓存缺失"
    assert "页面不会自动下载" in web_text, "错误提示不得承诺自动补数"
    assert "补充" in web_text and "缓存" in web_text


def test_screener_table_all_cells_centered():
    css = _read(CSS)
    assert ".screener-table th," in css and ".screener-table td," in css
    assert "text-align: center" in css
    assert ".screener-table th .th-label" in css
    assert "justify-content: center" in css

