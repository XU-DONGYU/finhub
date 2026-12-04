"""`#/backtest` 页面静态结构断言：涨跌停阈值 / 绩效报告 / TPE 参数搜索。

只读前端源文件，不启动浏览器、不 mock 网络请求；这些断言用于在 CI 中快速
发现「新能力接线被删 / 内联事件回流 / 外链与绝对路径混入 / 新增类缺失」这类
前端回归。真实交互与接口联调由浏览器 / 后端测试覆盖。
"""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "src" / "finhub" / "web"
PAGE = WEB / "static" / "js" / "pages" / "backtest.js"
API = WEB / "static" / "js" / "api.js"
CSS = WEB / "static" / "css" / "app.css"


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


# ---------------------------------------------------------------------------
# 涨跌停阈值
# ---------------------------------------------------------------------------

def test_price_limit_inputs_in_all_three_forms():
    page = _read(PAGE)
    for field_id in ("bt-price-limit", "bt-plateau-price-limit", "bt-opt-price-limit"):
        assert f'id="{field_id}"' in page, f"缺少涨跌停阈值输入框 {field_id}"
        pattern = re.compile(
            r'id="' + re.escape(field_id) + r'"[^>]*type="number" min="0" max="50" step="1"'
        )
        assert pattern.search(page), f"{field_id} 应为 0–50、步长 1 的数字输入"

    # 三个 POST payload 只在用户填写时携带 price_limit_pct；留空交给后端按板块取默认。
    assert page.count("...optionalPriceLimit(value('") == 3, \
        "单次 / 高原 / 搜索的 payload 都应在填写时才携带 price_limit_pct"
    assert "function optionalPriceLimit(raw)" in page
    assert "textValue === '' ? {} : { price_limit_pct: Number(textValue) }" in page
    assert "price_limit_pct: ''" in page, "本地默认应留空，不能硬编码 9.9"
    assert "price_limit_pct: 9.9" not in page
    assert "留空=按板块自动" in page
    assert page.count("payload.price_limit_pct != null") == 3, \
        "三个表单都应在填写时校验涨跌停阈值范围"


# ---------------------------------------------------------------------------
# 绩效报告
# ---------------------------------------------------------------------------

def test_report_engine_and_panel_are_wired():
    page = _read(PAGE)
    api_js = _read(API)

    # api.js：POST + 同源相对下载 URL
    assert re.search(
        r"backtest5mReport\(payload, options\) \{\s*return post\('backtest5m/report', payload, \{ timeoutMs: 180000",
        api_js,
    )
    assert "backtest5mReportUrl(fileName) {" in api_js
    assert "API_BASE + '/backtest5m/report/'" in api_js
    assert "encodeURIComponent(String(fileName" in api_js

    # 三种引擎选项 + 生成按钮
    for option in ("['builtin', '内置（自包含）']", "['quantstats'", "['auto'"):
        assert option in page, f"缺少报告引擎选项 {option}"
    assert 'data-action="bt-report-run"' in page
    assert "id=\"bt-report-submit\"" in page
    assert "id=\"bt-report-engine\"" in page
    assert "id=\"bt-report-max-trades\"" in page

    # 调用 report 接口时复用最近一次单次回测参数，并带取消信号
    assert "api.backtest5mReport(payload, { signal: ctx.signal })" in page
    assert "{ ...basePayload, engine, title: null, max_trades: maxTrades }" in page

    # 结果区展示生成时间 / 引擎 / 大小 / warnings，并给出同源打开链接
    assert "stamp(data.generated_at)" in page
    assert "formatBytes(firstNum(data, ['bytes']))" in page
    assert "engineLabel(usedEngine)" in page
    assert "arr(data.warnings)" in page
    assert "'<li>' + esc(String(item)) + '</li>'" in page, "warnings 必须逐条 esc"
    assert "api.backtest5mReportUrl(fileName)" in page
    assert 'href="' in page and "esc(href)" in page
    assert 'target="_blank" rel="noopener"' in page
    assert "打开报告" in page

    # 请求中 / 失败态：禁用按钮、可操作提示、重试恢复
    assert "'生成中…'" in page
    assert "loading ? ' disabled' : ''" in page
    assert "stateError(" in page and "'bt-report', '绩效报告生成失败'" in page
    assert "key === 'bt-report'" in page
    assert "quantstats 引擎不可用或生成失败" in page


# ---------------------------------------------------------------------------
# TPE 参数搜索
# ---------------------------------------------------------------------------

def test_tpe_optimize_form_and_result_sections():
    page = _read(PAGE)
    api_js = _read(API)

    assert re.search(
        r"backtest5mOptimize\(payload, options\) \{\s*return post\('backtest5m/optimize', payload, \{ timeoutMs: 900000",
        api_js,
    )
    assert "id=\"bt-optimize-form\"" in page
    assert "id=\"bt-optimize-result\"" in page
    assert "id=\"bt-optimize-submit\"" in page
    assert "api.backtest5mOptimize(payload, { signal: ctx.signal })" in page
    # 采样器下拉：TPE / 网格穷举
    assert '<option value="tpe">TPE（贝叶斯）</option>' in page
    assert '<option value="grid">网格穷举（确定性）</option>' in page
    # 关键字段
    for field_id in (
        "bt-opt-k-start", "bt-opt-k-end", "bt-opt-k-step", "bt-opt-stops",
        "bt-opt-in-ratio", "bt-opt-min-oos", "bt-opt-trials", "bt-opt-seed",
        "bt-opt-startup", "bt-opt-sampler", "bt-opt-compare", "bt-opt-primary",
    ):
        assert f'id="{field_id}"' in page, f"参数搜索缺少字段 {field_id}"
    # payload 契约字段
    for key in (
        "n_trials:", "seed:", "sampler:", "startup_trials:", "compare_grid:",
        "stop_losses:", "in_sample_ratio:", "min_oos_days:", "primary_metric:",
    ):
        assert key in page, f"参数搜索 payload 缺少 {key}"

    # 结果区：统计 / 最优参数 / 样本内外 / 网格对照 / 前 5 trials
    for label in (
        "搜索统计", "请求 / 实际评估", "离散网格点数", "搜索耗时", "回退说明",
        "样本内最优参数", "样本内 vs 样本外", "与网格穷举对照", "前 5 个 trial",
        "是否命中同一最优", "穷举最优参数", "fallback_reason",
    ):
        assert label in page, f"参数搜索结果区缺少 {label}"
    assert "metricsCompareTable(obj(best.in_sample_metrics), obj(best.oos_metrics))" in page
    assert "optimizeTrialsTable(data.top, primary)" in page
    assert "baselineCompareBody(data.baseline_grid, primary)" in page

    # loading / 禁用 / 重试
    assert "'搜索中…'" in page
    assert "optimizeSubmit.disabled = true" in page
    assert "optimizeSubmit.disabled = false" in page
    assert "'bt-optimize', '参数搜索失败'" in page
    assert "key === 'bt-optimize'" in page


# ---------------------------------------------------------------------------
# 参数高原扫描方式（grid / tpe）
# ---------------------------------------------------------------------------

def test_plateau_scan_mode_controls_payload_and_stats():
    page = _read(PAGE)
    css = _read(CSS)

    # 扫描方式下拉 + TPE 三个数字输入及范围
    assert 'id="bt-plateau-sampler"' in page
    assert '<option value="grid">穷举（热力图完整）</option>' in page
    assert '<option value="tpe">贝叶斯采样（更快）</option>' in page
    for field_id, ranges in (
        ("bt-plateau-trials", 'min="1" max="500" step="1"'),
        ("bt-plateau-seed", 'min="0" step="1"'),
        ("bt-plateau-startup", 'min="1" max="200" step="1"'),
    ):
        pattern = re.compile(r'id="' + re.escape(field_id) + r'"[^>]*' + re.escape(ranges))
        assert pattern.search(page), f"{field_id} 缺少范围 {ranges}"

    # payload 字段
    for key in (
        "sampler: value('bt-plateau-sampler')",
        "n_trials: asNum('bt-plateau-trials')",
        "seed: asNum('bt-plateau-seed')",
        "startup_trials: asNum('bt-plateau-startup')",
    ):
        assert key in page, f"参数高原 payload 缺少 {key}"

    # 默认值来自 options.defaults.plateau，另有本地 fallback
    assert "firstValue(plateauSource, ['sampler'])" in page
    for key in ("n_trials", "seed", "startup_trials"):
        assert f"firstNum(plateauSource, ['{key}'])" in page
    for fallback in ("plateau_sampler: 'tpe'", "plateau_n_trials: 24",
                     "plateau_seed: 42", "plateau_startup_trials: 8"):
        assert fallback in page

    # 校验文案（范围与整数）
    for message in (
        "扫描方式只能是穷举（grid）或贝叶斯采样（tpe）",
        "TPE 搜索预算 n_trials 需为 1–500 的整数",
        "随机种子需为 0–2147483647 的整数",
        "启动随机试验数需为 1–200 的整数",
    ):
        assert message in page, f"参数高原缺少校验：{message}"

    # 结果区：搜索统计 / 覆盖度 / 加速比 / 稀疏说明
    assert "function plateauSearchStats(" in page
    assert "const searchStats = plateauSearchStats(summary, config);" in page
    assert "searchStats.html" in page
    for label in ("搜索统计", "扫描方式", "n_trials（仅 TPE 生效）", "离散网格点数（k × 止损）",
                  "实际评估次数", "全网格评估量（窗口 × 网格点数）", "加速比（相对全网格）",
                  "热力图覆盖", "cells_total", "cells_evaluated", "speedup_vs_grid"):
        assert label in page, f"参数高原结果区缺少 {label}"
    assert "TPE 只回测被采样组合，热力图可能不完整；需要完整热力图请用穷举。" in page
    assert ".metric-caption.is-warn" in css, "稀疏热力图提示缺少醒目样式"

    # fold 表：search 行显示 strategy / evaluated，并用 tooltip 展示回退原因
    assert "rows.some((row) => isObj(row.search))" in page
    assert "'本次选参搜索'" in page
    assert "search.fallback_reason" in page
    assert "esc(tip)" in page


# ---------------------------------------------------------------------------
# 绩效报告默认 auto
# ---------------------------------------------------------------------------

def test_report_default_engine_is_auto():
    page = _read(PAGE)
    assert "report_engine: 'auto'" in page, "DEFAULTS.report_engine 应改为 auto"
    assert "engine: DEFAULTS.report_engine" in page
    assert "requested: DEFAULTS.report_engine" in page
    assert "function reportPanelHtml({ engine = 'auto'" in page
    # 下拉顺序：auto → builtin → quantstats
    auto = page.index("['auto', '自动（优先 quantstats）']")
    builtin = page.index("['builtin', '内置（自包含）']")
    quantstats = page.index("['quantstats', 'quantstats（需后端安装）']")
    assert auto < builtin < quantstats, "报告引擎下拉应把「自动（优先 quantstats）」放第一"
    assert "(key === engine ? ' selected' : '')" in page, "默认选中应由 engine 状态驱动"
    # 文案：auto 优先 quantstats，未安装时回退内置
    assert "默认 auto：优先 quantstats" in page
    assert "已自动回退内置自包含引擎" in page
    assert "auto 优先 quantstats" in page
    assert "未安装或生成失败时自动回退内置" in page



# ---------------------------------------------------------------------------
# 安全与风格约束
# ---------------------------------------------------------------------------

def test_new_interactions_use_events_and_escape_dynamic_text():
    page = _read(PAGE)
    # 禁止内联事件；新交互全部通过 addEventListener 委托
    assert not re.search(r"""\son(?:click|change|submit|input)\s*=""", page, re.IGNORECASE)
    for listener in ("root.addEventListener('click'", "root.addEventListener('submit'",
                     "root.addEventListener('change'", "runForm.addEventListener('submit'"):
        assert listener in page, f"缺少事件绑定 {listener}"
    # POST 均带路由取消信号
    assert page.count("{ signal: ctx.signal }") >= 7, "所有 POST/GET 都应带 ctx.signal 取消机制"
    # 动态文本 esc（报告 warnings / 参数文本 / 旁路对照）
    assert "esc(String(item))" in page
    assert "esc(optimizeParamsText(row.params))" in page
    assert "esc(value)" in page
    # 禁止外链 / 绝对资源路径 / 动态执行
    assert "http://" not in page and "https://" not in page
    assert "eval(" not in page and "new Function(" not in page
    assert "onclick" not in page


def test_new_css_classes_exist_and_do_not_overflow():
    css = _read(CSS)
    for selector in (".bt-report-controls", ".bt-report-meta", ".bt-report-actions", ".bt-check-field"):
        assert selector in css, f"app.css 缺少 {selector}"
    # 报告文件名可能很长：允许换行，避免移动端横向溢出
    assert "overflow-wrap: anywhere" in css
    assert "grid-template-columns: repeat(auto-fit, minmax(180px, 220px))" in css
    assert "min-width: 0" in css  # 现有表单栅格仍靠 min-width:0 防溢出


def test_page_copy_mentions_new_capabilities_without_promising_returns():
    page = _read(PAGE)
    # #29：页面只读本地缓存，不再承诺首次运行自动补数
    assert "只读本地缓存" in page
    assert "不会在首次运行时自动联网补数" in page
    assert "backtest5mEnsure" not in page
    assert "涨跌停过滤" in page or "涨跌停阈值" in page
    assert "绩效 HTML 报告" in page or "生成绩效报告" in page
    assert "TPE" in page and "optuna" in page
    assert "不代表未来收益" in page
    assert "保证收益" not in page and "稳定盈利" not in page
