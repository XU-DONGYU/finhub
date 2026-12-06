"""前端 Treemap 分组纯函数单测。

``frontend/src/components/charts/treemapGroups.ts`` 不依赖 React / ECharts，
Node 22+ 可直接执行其 TypeScript 源码。这里用 Node 真实运行 30% / 70%
折叠、ST 剔除与板块筛选逻辑，避免只对后端同名算法做静态断言。
"""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
GROUPS_TS = ROOT / "frontend" / "src" / "components" / "charts" / "treemapGroups.ts"
NODE = shutil.which("node")

pytestmark = pytest.mark.skipif(NODE is None, reason="本机未安装 Node.js，跳过前端纯函数运行测试")


def _items() -> list[dict]:
    return [
        {
            "code": f"600{i:03d}",
            "name": f"样本{i}",
            "board": "main" if i < 8 else "chinext",
            "board_label": "主板" if i < 8 else "创业板",
            "sector": "银行" if i < 9 else "",
            "is_st": i == 7,
            "start_date": "2026-01-05",
            "end_date": "2026-01-15",
            "start_close": 10.0,
            "end_close": 10.0 + i / 10,
            "return_pct": float(i - 4),
            "end_amount": float((10 - i) * 1000),
            "is_fallback": False,
        }
        for i in range(10)
    ]


def _run_node(items: list[dict]) -> dict:
    script = f"""
import {{ buildTreemapGroups }} from {json.dumps(GROUPS_TS.as_uri())};
const items = {json.dumps(items, ensure_ascii=False)};
const scenarios = {{
  all: buildTreemapGroups(items, {{ groupBy: 'board', excludeSt: false, boardFilter: 'all' }}),
  noSt: buildTreemapGroups(items, {{ groupBy: 'board', excludeSt: true, boardFilter: 'all' }}),
  small: buildTreemapGroups(items.slice(0, 2), {{ groupBy: 'board', excludeSt: false, boardFilter: 'all' }}),
  sector: buildTreemapGroups(items, {{ groupBy: 'sector', excludeSt: false, boardFilter: 'all' }}),
  filtered: buildTreemapGroups(items, {{ groupBy: 'board', excludeSt: false, boardFilter: 'chinext' }}),
  empty: buildTreemapGroups(items, {{ groupBy: 'board', excludeSt: false, boardFilter: 'star' }}),
}};
process.stdout.write(JSON.stringify(scenarios));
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
        pytest.fail(f"Node 执行 treemapGroups.ts 失败：\n{stderr}")
    return json.loads(proc.stdout)


def test_build_treemap_groups_folds_30_70_and_excludes_st():
    out = _run_node(_items())

    all_groups = out["all"]
    assert len(all_groups) == 2
    main = next(g for g in all_groups if g["key"] == "main")
    chinext = next(g for g in all_groups if g["key"] == "chinext")

    assert main["label"] == "主板"
    assert main["count"] == 8
    assert len(main["visibleItems"]) == 3
    assert [it["code"] for it in main["visibleItems"]] == ["600000", "600001", "600002"]
    assert main["otherNode"]["count"] == 5
    assert main["otherNode"]["label"] == "其他（5 只）"
    assert [it["code"] for it in main["otherNode"]["items"]] == [
        "600003",
        "600004",
        "600005",
        "600006",
        "600007",
    ]
    assert main["totalAmount"] == sum((10 - i) * 1000 for i in range(8))
    assert chinext["count"] == 2
    assert len(chinext["visibleItems"]) == 2
    assert chinext["otherNode"] is None

    # 剔除 ST 后主板剩余 7 只：ceil(7 * 0.3) = 3，其余 4 只折叠。
    no_st_main = next(g for g in out["noSt"] if g["key"] == "main")
    assert no_st_main["count"] == 7
    assert len(no_st_main["visibleItems"]) == 3
    assert no_st_main["otherNode"]["count"] == 4

    # 小分组（<= 2 只）全部直出，不生成「其他」。
    small = out["small"]
    assert len(small) == 1
    assert len(small[0]["visibleItems"]) == 2
    assert small[0]["otherNode"] is None

    # 行业分组按 sector 聚合，缺失行业归入「未分类」。
    sector_keys = {g["key"] for g in out["sector"]}
    assert sector_keys == {"银行", "未分类"}
    assert any(g["label"] == "未分类" and g["count"] == 1 for g in out["sector"])

    # 板块筛选与空结果。
    filtered = out["filtered"]
    assert len(filtered) == 1
    assert filtered[0]["key"] == "chinext"
    assert filtered[0]["count"] == 2
    assert out["empty"] == []


def test_build_treemap_groups_prefers_end_market_cap_when_available():
    items = _items()
    # 故意让小成交额的 600005 拥有最大结束日市值
    for idx, it in enumerate(items):
        it["end_market_cap"] = 1e12 if idx == 5 else 1e9
    out = _run_node(items)
    main = next(g for g in out["all"] if g["key"] == "main")
    assert main["areaMetric"] == "market_cap"
    assert main["visibleItems"][0]["code"] == "600005"
    assert main["totalMarketCap"] > 0


def test_build_treemap_groups_uses_start_market_cap_for_return_weighting():
    items = [
        {
            "code": "689009",
            "name": "九号公司",
            "board": "star",
            "board_label": "科创板",
            "sector": "智能出行",
            "is_st": False,
            "start_date": "2026-01-05",
            "end_date": "2026-01-15",
            "start_close": 10.0,
            "end_close": 20.0,
            "return_pct": 100.0,
            "end_amount": 20000.0,
            "start_market_cap": 100e8,
            "end_market_cap": 200e8,
            "is_fallback": False,
        },
        {
            "code": "688001",
            "name": "华兴源创",
            "board": "star",
            "board_label": "科创板",
            "sector": "智能出行",
            "is_st": False,
            "start_date": "2026-01-05",
            "end_date": "2026-01-15",
            "start_close": 10.0,
            "end_close": 5.0,
            "return_pct": -50.0,
            "end_amount": 5000.0,
            "start_market_cap": 100e8,
            "end_market_cap": 50e8,
            "is_fallback": False,
        },
    ]
    out = _run_node(items)
    star = next(g for g in out["all"] if g["key"] == "star")
    assert star["totalMarketCap"] == 250e8
    assert star["avgReturnPct"] == 25.0
