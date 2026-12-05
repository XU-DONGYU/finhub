"""``#/overlap`` 前端空态契约（Issue #120）。

前端已迁移为 React + TypeScript + TanStack Query；锁定 ``OverlapPage.tsx`` 先读取
``/overlap/indices`` 的 ``has_sync``，空库时展示「尚未同步指数重叠数据」
与 ``#/ops`` 同步入口，而不是继续请求 matrix/pairs 制造 503 红字错误态；
真实接口异常仍保留「矩阵加载失败」「重叠对比加载失败」与重试按钮。
"""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OVERLAP_PAGE = ROOT / "frontend" / "src" / "pages" / "OverlapPage.tsx"


def test_overlap_empty_state_uses_has_sync_and_guides_to_ops():
    source = OVERLAP_PAGE.read_text(encoding="utf-8")

    # 空态判定与引导入口。
    assert "has_sync === false" in source, "overlap 页未使用 has_sync 空态标志"
    assert "const notSynced" in source
    assert "尚未同步指数重叠数据" in source
    assert "前往数据与任务" in source
    assert "navigate('/ops')" in source
    assert "重新加载" in source

    # 空库不再请求 matrix/pairs/members：三个 query 都由 !notSynced 门控。
    assert "enabled: indicesReady && !notSynced" in source
    assert source.count("enabled: indicesReady && !notSynced") >= 3

    # 真实故障仍渲染红色错误态与重试，不伪装成空态。
    assert "矩阵加载失败" in source
    assert "重叠对比加载失败" in source


def test_overlap_empty_state_branch_priority():
    source = OVERLAP_PAGE.read_text(encoding="utf-8")

    # 矩阵区：加载态 / 错误态优先于空态，空态优先于「暂无矩阵数据」兜底。
    matrix_pos = source.index("矩阵加载失败")
    empty_pos = source.index(") : notSynced ?", matrix_pos)
    fallback_pos = source.index("暂无矩阵数据", empty_pos)
    assert matrix_pos < empty_pos < fallback_pos

    # 索引接口自身失败时不能误判为空库（indicesReady 依赖 isSuccess && !isError）。
    assert "const indicesReady = indicesQuery.isSuccess && !indicesQuery.isError;" in source
