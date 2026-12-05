"""主页 3D 地形等高线主视觉的行为与接线回归（PR #148 QA 返工）。

React/Canvas 无法在只装 Python 依赖的 CI 中真实渲染，因此把回归曲面、配色插值、
DPR 画布尺寸与监听器生命周期抽到无依赖的 ``reversionKeyVisualModel.js``，
由 ``node --test`` 覆盖真实数值/绘制行为；本文件再做静态接线断言，确保组件确实
复用该模型，并把 44 层等高线、无刻度、左下角排版等验收点锁住。
"""
from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
FRONTEND = ROOT / "frontend"
HERO = FRONTEND / "src" / "components" / "home" / "ReversionKeyVisual.tsx"
MODEL = FRONTEND / "src" / "components" / "home" / "reversionKeyVisualModel.js"
MODEL_DTS = FRONTEND / "src" / "components" / "home" / "reversionKeyVisualModel.d.ts"
NODE_TEST = FRONTEND / "tests" / "reversionKeyVisual.test.mjs"
ARCH = ROOT / "docs" / "technical" / "ARCHITECTURE.md"

NODE = shutil.which("node")


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def test_component_delegates_canvas_math_to_testable_model():
    source = _read(HERO)

    assert "from './reversionKeyVisualModel.js'" in source
    assert "renderTopography" in source and "attachCanvasResize" in source
    for helper in ("function surfaceZ", "function lerpColor", "function getPalette"):
        assert helper not in source, f"{helper} 应放在纯模型模块中，组件只负责接线"

    # 主题切换时 effect 先清理旧监听再重建，避免 ResizeObserver 重复注册。
    assert "return attachCanvasResize(canvas, draw);" in source
    assert "}, [resolvedDark]);" in source
    assert "new ResizeObserver" not in source
    assert "addEventListener('resize'" not in source


def test_component_renders_full_bleed_topo_without_ticks_or_labels():
    source = _read(HERO)

    assert 'aria-label="reversion 均值回归地形等高线主视觉"' in source
    assert 'id="topographic-canvas"' in source
    assert '<canvas' in source and '<svg' not in source
    assert "h-[calc(100dvh-56px)]" in source and "min-h-[540px]" in source
    assert "absolute bottom-10 left-6" in source
    assert "进入工作台" in source and 'to="/overview"' in source

    # Stitch 1A-2：彻底移除坐标刻度线、±σ 标签与 SVG 文本。
    for removed in ("SIGMA_BANDS", "+3σ", "μ = 0", "<text", "strokeDasharray"):
        assert removed not in source, f"主视觉不应再包含坐标刻度/标签：{removed}"


def test_model_exports_bounded_surface_palette_and_render_contract():
    model = _read(MODEL)
    dts = _read(MODEL_DTS)

    for constant in (
        "export const MERIDIANS = 24;",
        "export const CONTOUR_ROWS = 44;",
        "export const CONTOUR_COLS = 160;",
        "export const SURFACE_Z_BOUND = 1.26;",
    ):
        assert constant in model, f"主视觉模型缺少常量：{constant}"
    for fn in ("getPalette", "surfaceZ", "lerpColor", "renderTopography", "attachCanvasResize"):
        assert f"export function {fn}" in model, f"主视觉模型缺少 {fn}"
        assert f"function {fn}" in dts, f".d.ts 缺少 {fn} 声明"
    assert "Math.max(0, Math.min(1, t))" in model, "lerpColor 必须钳制 t"
    assert "if (!ctx) return;" in model
    assert "if (!w || !h) return;" in model
    assert "Math.min(" in model and "devicePixelRatio" in model, "DPR 需要封顶"
    assert MODEL_DTS.is_file() and "HTMLCanvasElement" in dts


def test_architecture_documents_canvas_model_and_regression_coverage():
    arch = _read(ARCH)

    assert "44 层钴蓝—板岩灰回归波场" in arch
    assert "reversionKeyVisualModel" in arch
    assert "reversionKeyVisual.test.mjs" in arch
    assert "node --test" in arch


@pytest.mark.skipif(NODE is None, reason="未安装 node，跳过主视觉 Canvas 纯模型测试")
def test_reversion_key_visual_model_behaviour_via_node():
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
        "主视觉纯模型测试失败：\n"
        f"stdout={completed.stdout}\nstderr={completed.stderr}"
    )
    assert "# fail 0" in completed.stdout
    assert re.search(r"# pass 8\b", completed.stdout), completed.stdout
