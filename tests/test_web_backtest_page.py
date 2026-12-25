"""`#/backtest` / `BacktestWorkspace.tsx` 静态结构断言：涨跌停阈值 / 绩效报告 / TPE 参数搜索。

只读前端源文件，不启动浏览器、不 mock 网络请求；这些断言用于在 CI 中快速
发现「新能力接线被删 / 内联事件或外链混入 / 校验逻辑缺失」这类前端回归。
真实交互与接口联调由浏览器 / 后端测试覆盖。
"""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FRONTEND = ROOT / "frontend" / "src"
PAGE = FRONTEND / "pages" / "BacktestWorkspace.tsx"
BACKTEST_COMPONENTS = FRONTEND / "components" / "backtest"
API = FRONTEND / "lib" / "api.ts"
CSS = FRONTEND / "index.css"


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _read_page_bundle() -> str:
    parts = [_read(PAGE)]
    if BACKTEST_COMPONENTS.is_dir():
        for path in sorted(BACKTEST_COMPONENTS.rglob("*")):
            if path.is_file() and path.suffix in {".ts", ".tsx"}:
                parts.append(_read(path))
    return "\n".join(parts)


# ---------------------------------------------------------------------------
# 涨跌停阈值
# ---------------------------------------------------------------------------

def test_price_limit_inputs_in_all_three_forms():
    page = _read_page_bundle()
    for field_id in ("bt-price-limit", "bt-plateau-price-limit", "bt-opt-price-limit"):
        assert f'id="{field_id}"' in page, f"缺少涨跌停阈值输入框 {field_id}"
        pattern = re.compile(
            r'id="' + re.escape(field_id) + r'"[^>]*type="number"\s+min="0"\s+max="50"\s+step="1"'
        )
        assert pattern.search(page), f"{field_id} 应为 0–50、步长 1 的数字输入"

    # 三个 POST payload 都带 price_limit_pct，且留空时按标的自动推导。
    assert page.count("price_limit_pct: asOptionalNum(") == 3, "单次 / 高原 / 搜索的 payload 都应带 price_limit_pct"
    assert "price_limit_pct: null" in page, "本地默认涨跌停阈值应为 null（按标的自动）"
    assert page.count("p.price_limit_pct != null && (!isNum(p.price_limit_pct)") == 3 or (
        page.count("p.price_limit_pct < 0 || p.price_limit_pct > 50") == 3
    ), "三个表单都应校验涨跌停阈值范围"


# ---------------------------------------------------------------------------
# 绩效报告
# ---------------------------------------------------------------------------

def test_report_engine_and_panel_are_wired():
    page = _read_page_bundle()
    api_ts = _read(API)

    assert re.search(
        r"backtest5mReport\(payload[^)]*\)\s*\{[^}]*return post\('backtest5m/report', payload, \{ timeoutMs: 180000",
        api_ts,
        re.DOTALL,
    )
    assert "backtest5mReportUrl(" in api_ts
    assert "API_BASE + '/backtest5m/report/'" in api_ts
    assert "encodeURIComponent(String(fileName" in api_ts

    for option in ("['builtin', '内置（自包含，默认）']", "['quantstats'", "['auto'"):
        assert option in page, f"缺少报告引擎选项 {option}"
    assert 'id="bt-report-submit"' in page
    assert 'id="bt-report-engine"' in page
    assert 'id="bt-report-max-trades"' in page

    assert "api.backtest5mReport(payload" in page
    assert "...runState.payload" in page
    assert "engine: reportState.engine" in page
    assert "title: null" in page
    assert "max_trades: reportState.maxTrades" in page

    assert "stamp(reportState.data.generated_at)" in page
    assert "formatBytes(firstNum(reportState.data, ['bytes']))" in page
    assert "REPORT_ENGINE_LABELS" in page
    assert "arr(reportState.data.warnings)" in page
    assert "api.backtest5mReportUrl(String(reportState.data.file_name))" in page
    assert 'target="_blank"' in page and 'rel="noopener"' in page
    assert "打开报告" in page

    assert "生成中…" in page
    assert "disabled={reportState.loading}" in page
    assert 'title="绩效报告生成失败"' in page
    assert "quantstats 引擎不可用或生成失败" in page


# ---------------------------------------------------------------------------
# TPE 参数搜索
# ---------------------------------------------------------------------------

def test_tpe_optimize_form_and_result_sections():
    page = _read_page_bundle()
    api_ts = _read(API)

    assert re.search(
        r"backtest5mOptimize\(payload[^)]*\)\s*\{[^}]*return post\('backtest5m/optimize', payload, \{ timeoutMs: 900000",
        api_ts,
        re.DOTALL,
    )
    assert 'id="bt-optimize-form"' in page
    assert 'id="bt-optimize-submit"' in page
    assert "api.backtest5mOptimize(payload" in page
    assert "TPE（贝叶斯）" in page
    assert "网格穷举（确定性）" in page
    for field_id in (
        "bt-opt-k-start", "bt-opt-k-end", "bt-opt-k-step", "bt-opt-stops",
        "bt-opt-in-ratio", "bt-opt-min-oos", "bt-opt-trials", "bt-opt-seed",
        "bt-opt-startup", "bt-opt-sampler", "bt-opt-compare", "bt-opt-primary",
    ):
        assert f'id="{field_id}"' in page, f"参数搜索缺少字段 {field_id}"
    for key in (
        "n_trials:", "seed:", "sampler:", "startup_trials:", "compare_grid:",
        "stop_losses:", "in_sample_ratio:", "min_oos_days:", "primary_metric:",
    ):
        assert key in page, f"参数搜索 payload 缺少 {key}"

    for label in (
        "搜索统计", "请求 / 实际评估", "离散网格点数", "搜索耗时", "回退说明",
        "样本内主指标", "最优参数格距", "样本内 vs 样本外指标对照", "与网格穷举对照", "前 5 个 trial",
        "是否命中同一最优", "穷举最优参数", "fallback_reason",
    ):
        assert label in page, f"参数搜索结果区缺少 {label}"
    assert "in_sample_metrics" in page and "oos_metrics" in page
    assert "baseline_grid" in page

    assert "搜索中…" in page
    assert "disabled={optimizeState.loading || !heavyEnabled}" in page
    assert 'title="参数搜索失败"' in page


# ---------------------------------------------------------------------------
# 参数高原扫描方式（grid / tpe）
# ---------------------------------------------------------------------------

def test_plateau_scan_mode_controls_payload_and_stats():
    page = _read_page_bundle()

    assert 'id="bt-plateau-sampler"' in page
    assert "穷举（热力图完整）" in page
    assert "贝叶斯采样（更快）" in page
    for field_id, ranges in (
        ("bt-plateau-trials", 'min="1" max="500" step="1"'),
        ("bt-plateau-seed", 'min="0" step="1"'),
        ("bt-plateau-startup", 'min="1" max="200" step="1"'),
    ):
        pattern = re.compile(r'id="' + re.escape(field_id) + r'"[^>]*' + re.escape(ranges))
        assert pattern.search(page), f"{field_id} 缺少范围 {ranges}"

    for key in (
        "sampler: pSampler || DEFAULTS.plateau_sampler",
        "n_trials: Number(pTrials)",
        "seed: Number(pSeed)",
        "startup_trials: Number(pStartup)",
    ):
        assert key in page, f"参数高原 payload 缺少 {key}"

    assert "firstValue(pSrc, ['sampler'])" in page
    for key in ("n_trials", "seed", "startup_trials"):
        assert f"firstNum(pSrc, ['{key}'])" in page
    for fallback in ("plateau_sampler: 'auto'", "plateau_n_trials: 24",
                     "plateau_seed: 42", "plateau_startup_trials: 8"):
        assert fallback in page

    for message in (
        "扫描方式只能是自动（auto）、穷举（grid）或贝叶斯采样（tpe）",
        "TPE 搜索预算 n_trials 需为 1–500 的整数",
        "随机种子需为 0–2147483647 的整数",
        "启动随机试验数需为 1–200 的整数",
    ):
        assert message in page, f"参数高原缺少校验：{message}"

    for label in ("搜索统计", "扫描方式", "n_trials（仅 TPE 生效）", "离散网格点数（k × 止损）",
                  "实际评估次数", "全网格评估量（窗口 × 网格点数）", "加速比（相对全网格）",
                  "热力图覆盖", "cells_total", "cells_evaluated", "speedup_vs_grid"):
        assert label in page, f"参数高原结果区缺少 {label}"
    assert "TPE 只回测被采样组合，热力图可能不完整；需要完整热力图请用穷举。" in page
    for control_id in ("bt-max-gap-pct", "bt-plateau-max-gap-pct", "bt-opt-max-gap-pct",
                       "bt-heatmap-scale-continuous", "bt-heatmap-scale-row"):
        assert f'id="{control_id}"' in page, f"缺少控件 {control_id}"
    assert "max_gap_pct: Number(maxGapPct)" in page
    assert "colorScale={heatmapScale}" in page
    assert "gap_capped_k_count" in page

    assert "folds.some((r) => isObj(r.search))" in page
    assert "本次选参搜索" in page
    assert "fallback_reason" in page


# ---------------------------------------------------------------------------
# 绩效报告默认 auto
# ---------------------------------------------------------------------------

def test_report_default_engine_is_builtin_and_heavy_folded():
    page = _read_page_bundle()
    assert "report_engine: 'builtin'" in page, "DEFAULTS.report_engine 应改为 builtin"
    assert "engine: DEFAULTS.report_engine" in page
    assert "requested: DEFAULTS.report_engine" in page
    builtin = page.index("['builtin', '内置（自包含，默认）']")
    auto = page.index("['auto', '自动（优先 quantstats）']")
    quantstats = page.index("['quantstats', 'quantstats（需后端开启）']")
    assert builtin < auto < quantstats, "报告引擎下拉应把「内置（自包含，默认）」放第一"
    assert "默认内置（自包含）引擎" in page
    assert "已自动回退内置自包含引擎" in page
    assert "auto / quantstats" in page
    assert "未安装或生成失败时自动回退内置" in page
    assert 'id="bt-advanced-verify"' in page
    assert "heavy_backtest_enabled" in page


# ---------------------------------------------------------------------------
# 安全与风格约束
# ---------------------------------------------------------------------------

def test_new_interactions_use_safe_react_and_no_external_urls():
    page = _read_page_bundle()
    # 禁止危险动态执行或 HTML 字符串直插
    assert "dangerouslySetInnerHTML" not in page
    assert "eval(" not in page and "new Function(" not in page
    assert "http://" not in page and "https://" not in page
    # 关键异步请求携带 AbortSignal
    assert page.count("signal") >= 6
    assert "overflow-x-auto" in _read(FRONTEND / "components" / "ui" / "DataTable.tsx")
    assert len(_read(CSS)) > 0


def test_page_copy_mentions_new_capabilities_without_promising_returns():
    page = _read_page_bundle()
    api_ts = _read(API)
    assert "优先读取本地缓存" in page
    assert "按需" in page and "backtest5m/ensure" in page
    assert "api.backtest5mEnsure(" in page and "backtest5mEnsure(" in api_ts
    assert "涨跌停过滤" in page or "涨跌停阈值" in page
    assert "绩效 HTML 报告" in page or "生成绩效报告" in page
    assert "TPE" in page and "optuna" in page
    assert "不代表未来收益" in page
    assert "保证收益" not in page and "稳定盈利" not in page
