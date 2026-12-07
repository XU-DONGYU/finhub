"""市场环境联动前端纯计算与构建产物测试（Node 22+ 执行 TS 源码 + 产物校验）。"""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
REGIME_TS = ROOT / "frontend" / "src" / "lib" / "regimeAdjust.ts"
ASSETS_DIR = ROOT / "src" / "finhub" / "web" / "static" / "assets"
INDEX_HTML = ROOT / "src" / "finhub" / "web" / "index.html"
NODE = shutil.which("node")


def _run_node(payload: dict) -> dict:
    if NODE is None:
        pytest.skip("本机未安装 Node.js，跳过前端纯函数运行测试")
    script = f"""
import {{ applyRegimeToGrid, isRegimeApplicableAsset }} from {json.dumps(REGIME_TS.as_uri())};
const payload = {json.dumps(payload, ensure_ascii=False)};
const out = {{
  applicable: {{}},
  results: {{}},
}};
for (const a of payload.assets || []) {{
  out.applicable[a] = isRegimeApplicableAsset(a);
}}
for (const [key, value] of Object.entries(payload.cases || {{}})) {{
  out.results[key] = applyRegimeToGrid(value);
}}
process.stdout.write(JSON.stringify(out));
"""
    proc = subprocess.run(
        [NODE, "--input-type=module", "-e", script],
        capture_output=True,
        text=True,
        timeout=60,
    )
    if proc.returncode != 0 and (
        "ERR_UNKNOWN_FILE_EXTENSION" in (proc.stderr or "")
        or "Unknown file extension" in (proc.stderr or "")
    ):
        proc = subprocess.run(
            [NODE, "--experimental-strip-types", "--input-type=module", "-e", script],
            capture_output=True,
            text=True,
            timeout=60,
        )
    if proc.returncode != 0:
        stderr = proc.stderr or ""
        if "ERR_UNKNOWN_FILE_EXTENSION" in stderr or "Unknown file extension" in stderr:
            pytest.skip("当前 Node 版本不支持直接执行 TypeScript 源文件")
        pytest.fail(f"Node 执行 regimeAdjust.ts 失败：\n{stderr}")
    return json.loads(proc.stdout)


def test_regime_adjust_ts_math_and_asset_scope():
    raw_levels = [3.80, 3.88, 3.96, 4.04, 4.12, 4.20]
    base_case = {
        "code": "510300",
        "lower": 3.80,
        "upper": 4.20,
        "currentPrice": 4.00,
        "gapPct": 2.0,
        "feePct": 0.025,
        "minFee": 1.0,
        "transferFeePct": 0.0,
        "rawBaseGrids": 3,
        "rawLevels": raw_levels,
        "rawEstCapital": 2000.0,
    }
    res = _run_node(
        {
            "assets": ["stock", "etf", "cb", "us_etf"],
            "cases": {
                "support": {
                    **base_case,
                    "adjustment": {
                        "has_adjustment": True,
                        "lower_shift_pct": 0.0,
                        "upper_shift_pct": 4.0,
                        "base_ratio_scale": 1.25,
                        "gap_scale": 1.0,
                        "note": "上沿 +4%",
                    },
                },
                "overheated": {
                    **base_case,
                    "adjustment": {
                        "has_adjustment": True,
                        "lower_shift_pct": 2.0,
                        "upper_shift_pct": 0.0,
                        "base_ratio_scale": 0.5,
                        "gap_scale": 1.0,
                        "note": "下沿 +2%，底仓减半",
                    },
                },
                "weak": {
                    **base_case,
                    "adjustment": {
                        "has_adjustment": True,
                        "lower_shift_pct": -5.0,
                        "upper_shift_pct": 0.0,
                        "base_ratio_scale": 0.5,
                        "gap_scale": 1.0,
                        "note": "下沿 -5%，底仓减半",
                    },
                },
                "us_etf": {
                    **base_case,
                    "code": "QQQ",
                    "adjustment": {
                        "has_adjustment": True,
                        "lower_shift_pct": -5.0,
                        "upper_shift_pct": 0.0,
                        "base_ratio_scale": 0.5,
                        "gap_scale": 1.0,
                        "note": "不应作用于美股ETF",
                    },
                },
            },
        }
    )

    assert res["applicable"] == {"stock": True, "etf": True, "cb": True, "us_etf": False}

    sup = res["results"]["support"]
    assert sup["applied"] is True
    assert sup["lower"] == pytest.approx(3.80, rel=1e-4)
    assert sup["upper"] == pytest.approx(4.368, rel=1e-4)
    assert sup["baseGrids"] == 4  # round(3 * 1.25) = 4
    assert sum(1 for r in sup["ladderRows"] if r["isBase"]) == 4

    hot = res["results"]["overheated"]
    assert hot["applied"] is True
    assert hot["lower"] == pytest.approx(3.876, rel=1e-4)
    assert hot["upper"] == pytest.approx(4.20, rel=1e-4)
    assert hot["baseGrids"] == 2  # round(3 * 0.5) = 2
    assert sum(1 for r in hot["ladderRows"] if r["isBase"]) == 2

    weak = res["results"]["weak"]
    assert weak["applied"] is True
    assert weak["lower"] == pytest.approx(3.61, rel=1e-4)
    assert weak["upper"] == pytest.approx(4.20, rel=1e-4)
    assert weak["baseGrids"] == 2

    # 美股 ETF 不应触发宏观微调
    assert res["applicable"]["us_etf"] is False
    assert res["results"]["us_etf"]["applied"] is False
    assert res["results"]["us_etf"]["lower"] == 3.80
    assert res["results"]["us_etf"]["upper"] == 4.20


def test_built_web_assets_contain_regime_linkage_and_zero_cdn():
    html = INDEX_HTML.read_text(encoding="utf-8")
    assert "https://" not in html and "http://" not in html
    built_js = "\n".join(p.read_text(encoding="utf-8") for p in sorted(ASSETS_DIR.glob("*.js")))
    for marker in ("market/regime", "应用宏观微调", "市场环境"):
        assert marker in built_js, f"构建产物缺少 P1-3 标志文本：{marker}"
