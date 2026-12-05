"""``MatrixHeatmapChart`` 原生 SVG 重写的分支回归测试。

组件本身依赖 React/DOM，无法在只装 Python 依赖的 CI 中直接渲染；因此把
数值、色阶、布局、选中与标签可见性抽到无依赖的 ``matrixHeatmapModel.js``，
由 ``node --test`` 验证真实分支（空库、空值、零值、自相关对角、min===max、
重复值 rank、深/浅主题、密集行列布局）。Node 缺失时跳过，静态接线用例仍执行。
"""
from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
FRONTEND = ROOT / "frontend"
CHART = FRONTEND / "src" / "components" / "charts" / "MatrixHeatmapChart.tsx"
MODEL = FRONTEND / "src" / "components" / "charts" / "matrixHeatmapModel.js"
NODE_TEST = FRONTEND / "tests" / "matrixHeatmapModel.test.mjs"

NODE = shutil.which("node")


def test_native_svg_chart_wires_pure_model_and_helpers():
    source = CHART.read_text(encoding="utf-8")
    assert MODEL.is_file(), "缺少可测试的 matrixHeatmapModel.js"
    assert "./matrixHeatmapModel.js" in source, "热力图应复用纯模型，避免逻辑只存在于 JSX 中"
    for helper in (
        "collectMatrix(",
        "computeLayout(",
        "cellStyle(",
        "isCellSelected(",
        "shouldShowCellLabel(",
        "hasMatrixData(",
    ):
        assert helper in source, f"MatrixHeatmapChart 未使用纯函数 {helper}"
    # 原生 SVG 的关键交互与主题契约。
    assert "<svg" in source and "role=\"img\"" in source
    assert 'strokeDasharray="3 3"' in source, "缺少悬停十字虚线"
    assert "data-axis-col" in source and "data-axis-row" in source, "缺少整行/整列高亮标签"
    assert "colorScale" in source and "symmetricSelect" in source and "hideZeroLabel" in source
    assert "resolvedDark" in source, "矩阵需适配深/浅主题"
    assert "StateEmpty" in source and "暂无热力图数据" in source, "空库应保留空态"


def test_native_svg_chart_empty_and_rank_contracts_in_model():
    source = MODEL.read_text(encoding="utf-8")
    assert "hasMatrixData(xs, ys, values)" in CHART.read_text(encoding="utf-8")
    assert "pool.sort((a, b) => a - b)" in source
    assert "pool.indexOf(value) + pool.lastIndexOf(value)" in source, "重复值 rank 应取首末索引均值"
    assert "colorScale === 'rank'" in source
    assert "xi === yi" in source and "#334155" in source, "自相关对角线应有独立颜色"
    assert "isZero && colorScale === 'rank'" in source, "rank 零值应留白"
    assert "Math.max(model.max - model.min, 1e-6)" in source, "min===max 不得除零"


@pytest.mark.skipif(NODE is None, reason="未安装 node，跳过 MatrixHeatmapChart 纯模型行为测试")
def test_matrix_heatmap_model_branches_via_node():
    completed = subprocess.run(
        [NODE, "--test", str(NODE_TEST)],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=120,
        check=False,
    )
    assert completed.returncode == 0, (
        "MatrixHeatmapChart 纯模型测试失败：\n"
        f"stdout={completed.stdout}\nstderr={completed.stderr}"
    )
    assert "# fail 0" in completed.stdout

