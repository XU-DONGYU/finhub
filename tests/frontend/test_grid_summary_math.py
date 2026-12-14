"""`#/grid` 总结看板纯函数单测（Node 真实执行 TypeScript 源码）。

``frontend/src/lib/gridSummary.ts`` 不依赖 React / ECharts / 浏览器 API，
Node 22+ 可直接执行其 TypeScript 源码。这里真实运行等比档位、底仓格数、
资金估算、可转债手数与最低佣金侵蚀判定，避免只对静态文案做断言。
"""
from __future__ import annotations

import json
import math
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SUMMARY_TS = ROOT / "frontend" / "src" / "lib" / "gridSummary.ts"
NODE = shutil.which("node")

pytestmark = pytest.mark.skipif(NODE is None, reason="本机未安装 Node.js，跳过前端纯函数运行测试")


def _run_node(payload: dict) -> dict:
    script = f"""
import {{
  buildGeometricLevels,
  summarizeGrid,
  minFeeErosion,
  lotSizeForCode,
  singleLotAmount,
}} from {json.dumps(SUMMARY_TS.as_uri())};
const payload = {json.dumps(payload, ensure_ascii=False)};
const out = {{ summaries: {{}}, warnings: {{}}, lotSizes: {{}}, lotAmounts: {{}} }};
for (const [key, value] of Object.entries(payload.summaries || {{}})) {{
  out.summaries[key] = summarizeGrid(value);
}}
for (const [key, value] of Object.entries(payload.warnings || {{}})) {{
  out.warnings[key] = minFeeErosion(value);
}}
for (const code of payload.lotCodes || []) out.lotSizes[code] = lotSizeForCode(code);
for (const [key, value] of Object.entries(payload.lotAmounts || {{}})) {{
  out.lotAmounts[key] = singleLotAmount(value.code, value.price);
}}
if (payload.levels) {{
  out.levels = buildGeometricLevels(payload.levels.lower, payload.levels.upper, payload.levels.gapPct);
}}
process.stdout.write(JSON.stringify(out));
"""
    proc = subprocess.run(
        [NODE, "--input-type=module", "-e", script],
        capture_output=True,
        text=True,
        timeout=60,
    )
    if proc.returncode != 0:
        stderr = proc.stderr or ""
        if "ERR_UNKNOWN_FILE_EXTENSION" in stderr or "Unknown file extension" in stderr:
            pytest.skip("当前 Node 版本不支持直接执行 TypeScript 源文件")
        pytest.fail(f"Node 执行 gridSummary.ts 失败：\n{stderr}")
    return json.loads(proc.stdout)


def _expected_capital(levels: list[float], lot_size: int, fee_pct: float, min_fee: float, transfer_pct: float) -> float:
    total = 0.0
    for level in levels:
        amount = level * lot_size
        total += amount + max(amount * fee_pct / 100.0, min_fee) + amount * transfer_pct / 100.0
    return total


def test_geometric_levels_base_grids_and_capital_estimate():
    base = {
        "code": "600000",
        "lower": 10.0,
        "upper": 20.0,
        "currentPrice": 14.0,
        "gapPct": 25.0,
        "feePct": 0.025,
        "minFee": 5.0,
        "transferFeePct": 0.001,
    }
    out = _run_node(
        {
            "levels": {"lower": 10.0, "upper": 20.0, "gapPct": 25.0},
            "summaries": {
                "geometric": base,
                "backtest": {
                    **base,
                    "backtest": {"buyLevels": 6, "capitalRequired": 4321.5},
                },
                "backtest_levels": {
                    **base,
                    "currentPrice": 12.5,
                    "backtest": {
                        "buyLevels": 3,
                        "capitalRequired": 2500.0,
                        "levels": [10.0, 11.0, 12.0, 13.0, 14.0],
                    },
                },
            },
        }
    )

    # 精确等比档位：10 × 1.25^i，最高档 20 只卖不买。
    assert out["levels"] == [10.0, 12.5, 15.625, 19.531, 20.0]
    geo = out["summaries"]["geometric"]
    assert geo["buyLevels"] == [10.0, 12.5, 15.625, 19.531]
    assert geo["gridCount"] == 4
    assert geo["gridSource"] == "geometric"

    # 底仓 = 买档中 level >= 当前价（14）的档位数：15.625、19.531。
    assert geo["baseGrids"] == 2
    expected = _expected_capital(geo["buyLevels"], 100, 0.025, 5.0, 0.001)
    assert math.isclose(geo["estCapital"], expected, rel_tol=1e-12)
    assert expected > 4 * 1000  # 含每档最低佣金 5 元，不是线性中值近似

    # 已运行 5m 回测时，优先复用 buy_levels / capital_required。
    bt = out["summaries"]["backtest"]
    assert bt["gridCount"] == 6
    assert bt["gridSource"] == "backtest"
    assert bt["estCapital"] == 4321.5
    assert bt["capitalSource"] == "backtest"

    # 回测返回 levels 时，底仓按回测档位而非重新构造的档位计算。
    bt_levels = out["summaries"]["backtest_levels"]
    assert bt_levels["levels"] == [10.0, 11.0, 12.0, 13.0, 14.0]
    assert bt_levels["baseGrids"] == 1  # 买档 [10,11,12,13] 中仅 13 >= 12.5
    assert bt_levels["gridCount"] == 3  # 回测 buy_levels 优先
    assert bt_levels["estCapital"] == 2500.0


def test_cb_lot_size_10_vs_stock_etf_100():
    base = {
        "lower": 100.0,
        "upper": 120.0,
        "currentPrice": 105.0,
        "gapPct": 10.0,
        "feePct": 0.025,
        "transferFeePct": 0.0,
    }
    out = _run_node(
        {
            "lotCodes": ["113001", "123456", "sh.110001", "600000", "510300", "159915"],
            "lotAmounts": {
                "cb": {"code": "113001", "price": 105.0},
                "stock": {"code": "600000", "price": 105.0},
            },
            "summaries": {
                "cb": {**base, "code": "113001", "minFee": 1.0},
                "stock": {**base, "code": "600000", "minFee": 5.0, "transferFeePct": 0.001},
                "etf": {**base, "code": "510300", "minFee": 1.0},
            },
        }
    )

    assert out["lotSizes"] == {
        "113001": 10,
        "123456": 10,
        "sh.110001": 10,
        "600000": 100,
        "510300": 100,
        "159915": 100,
    }
    assert out["lotAmounts"]["cb"] == 1050.0
    assert out["lotAmounts"]["stock"] == 10500.0

    cb = out["summaries"]["cb"]
    assert cb["lotSize"] == 10
    assert cb["buyLevels"] == [100.0, 110.0]
    assert cb["gridCount"] == 2
    assert cb["baseGrids"] == 1  # 110 >= 105
    # 100×10 + max(1000×0.025%, 1) + 110×10 + max(1100×0.025%, 1) = 2102
    assert cb["estCapital"] == pytest.approx(2102.0)

    stock = out["summaries"]["stock"]
    assert stock["lotSize"] == 100
    assert stock["estCapital"] == pytest.approx(
        _expected_capital(stock["buyLevels"], 100, 0.025, 5.0, 0.001)
    )
    # 同样档位下 A 股 100 股/手的资金占用是转债 10 张/手的约 10 倍。
    assert stock["estCapital"] > cb["estCapital"] * 9
    assert out["summaries"]["etf"]["lotSize"] == 100


def test_min_fee_erosion_warning_threshold_and_rates():
    out = _run_node(
        {
            "warnings": {
                "etf_low": {
                    "code": "510300",
                    "currentPrice": 4.0,
                    "feePct": 0.025,
                    "minFee": 1.0,
                    "stampTaxPct": 0.0,
                    "transferFeePct": 0.0,
                },
                "stock_low": {
                    "code": "600000",
                    "currentPrice": 20.0,
                    "feePct": 0.025,
                    "minFee": 5.0,
                    "stampTaxPct": 0.05,
                    "transferFeePct": 0.001,
                },
                "cb_low": {
                    "code": "113001",
                    "currentPrice": 100.0,
                    "feePct": 0.025,
                    "minFee": 1.0,
                    "stampTaxPct": 0.0,
                    "transferFeePct": 0.0,
                },
                "min_fee_zero": {
                    "code": "510300",
                    "currentPrice": 4.0,
                    "feePct": 0.025,
                    "minFee": 0.0,
                    "stampTaxPct": 0.0,
                    "transferFeePct": 0.0,
                },
                "threshold_equal": {
                    "code": "510300",
                    "currentPrice": 40.0,
                    "feePct": 0.025,
                    "minFee": 1.0,
                    "stampTaxPct": 0.0,
                    "transferFeePct": 0.0,
                },
                "price_high": {
                    "code": "510300",
                    "currentPrice": 100.0,
                    "feePct": 0.025,
                    "minFee": 1.0,
                    "stampTaxPct": 0.0,
                    "transferFeePct": 0.0,
                },
                "no_price": {
                    "code": "510300",
                    "currentPrice": None,
                    "feePct": 0.025,
                    "minFee": 1.0,
                    "stampTaxPct": 0.0,
                    "transferFeePct": 0.0,
                },
            }
        }
    )

    etf = out["warnings"]["etf_low"]
    assert etf["lotSize"] == 100
    assert etf["lotCost"] == pytest.approx(400.0)
    # 触发门槛 = min_fee / (fee_pct / 100)；4000 元 / 100 股 = 40 元/股。
    assert etf["thresholdAmount"] == pytest.approx(4000.0)
    assert etf["thresholdPrice"] == pytest.approx(40.0)
    assert etf["actualOneWayFeePct"] == pytest.approx(0.25)
    assert etf["roundTripCostPct"] == pytest.approx(0.5)
    assert etf["suggestedLots"] == 10
    assert etf["suggestedGapPct"] == pytest.approx(0.65)

    stock = out["warnings"]["stock_low"]
    assert stock["lotCost"] == pytest.approx(2000.0)
    assert stock["thresholdAmount"] == pytest.approx(20000.0)
    assert stock["thresholdPrice"] == pytest.approx(200.0)
    assert stock["actualOneWayFeePct"] == pytest.approx(0.25)
    # 双边佣金 0.5% + 印花税 0.05% + 双边过户费 0.002%
    assert stock["roundTripCostPct"] == pytest.approx(0.552)
    assert stock["suggestedGapPct"] == pytest.approx(0.702)
    assert stock["suggestedLots"] == 10

    cb = out["warnings"]["cb_low"]
    assert cb["lotSize"] == 10
    assert cb["thresholdAmount"] == pytest.approx(4000.0)
    assert cb["thresholdPrice"] == pytest.approx(400.0)
    assert cb["actualOneWayFeePct"] == pytest.approx(0.1)
    assert cb["roundTripCostPct"] == pytest.approx(0.2)
    assert cb["suggestedLots"] == 4

    # 兼容旧调用（省略 gapPct 时保持 severity="warn"、gapPct=None）
    assert etf["gapPct"] is None
    assert etf["severity"] == "warn"
    assert etf["roundTripCostAmount"] == pytest.approx(2.0)

    # min_fee=0、恰好达到门槛、价格足够高或没有现价时都不显示警示。
    assert out["warnings"]["min_fee_zero"] is None
    assert out["warnings"]["threshold_equal"] is None
    assert out["warnings"]["price_high"] is None
    assert out["warnings"]["no_price"] is None


def test_min_fee_erosion_severity_grading_and_cost_breakdown():
    """传入 gapPct 时：格距充分覆盖（成本占格距 ≤ 15%）降级为 info；真侵蚀保持 warn。"""
    out = _run_node(
        {
            "warnings": {
                # 鸿路钢构真实场景：18.55 元 × 100 股 = 1855 元，费率 0.00854%，最低 1 元，格距 3.12%
                "covered_gap": {
                    "code": "002541",
                    "currentPrice": 18.55,
                    "feePct": 0.00854,
                    "minFee": 1.0,
                    "stampTaxPct": 0.05,
                    "transferFeePct": 0.001,
                    "gapPct": 3.12,
                },
                # 窄格距真侵蚀：10 元 × 100 股 = 1000 元，最低 5 元，往返 10.52 元（1.052%），格距仅 1.0%
                "narrow_erosion": {
                    "code": "600000",
                    "currentPrice": 10.0,
                    "feePct": 0.025,
                    "minFee": 5.0,
                    "stampTaxPct": 0.05,
                    "transferFeePct": 0.001,
                    "gapPct": 1.0,
                },
            }
        }
    )

    covered = out["warnings"]["covered_gap"]
    assert covered["severity"] == "info"
    assert covered["rawOneWayCommission"] == pytest.approx(1855.0 * 0.0000854, rel=1e-6)
    # 往返成本 = 1*2 + 1855*(0.05% + 0.002%) ≈ 2.9646 元
    assert covered["roundTripCostAmount"] == pytest.approx(2.9646, rel=1e-3)
    assert covered["costToGapRatioPct"] == pytest.approx(5.12, abs=0.15)
    assert covered["coverMultiple"] > 19.0
    assert covered["grossProfitAmount"] == pytest.approx(1855.0 * 0.0312, rel=1e-6)

    narrow = out["warnings"]["narrow_erosion"]
    assert narrow["severity"] == "warn"
    assert narrow["roundTripCostPct"] == pytest.approx(1.052, rel=1e-3)
    assert narrow["costToGapRatioPct"] > 100.0
    assert narrow["coverMultiple"] < 1.0
