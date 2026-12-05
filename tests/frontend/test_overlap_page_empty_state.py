"""``#/overlap`` 前端空态契约（Issue #120）。

项目前端是原生 ES Modules（不是 Vue）；锁定 ``overlap.js`` 先读取
``/overlap/indices`` 的 ``has_sync``，空库时展示「尚未同步指数重叠数据」
与 ``#/ops`` 同步入口，而不是继续请求 matrix/pairs 制造 503 红字错误态；
真实接口异常仍保留「矩阵加载失败」「重叠对比加载失败」与重试按钮。
"""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OVERLAP_PAGE = ROOT / "src" / "finhub" / "web" / "static" / "js" / "pages" / "overlap.js"


def _function_body(source: str, start: str, end: str) -> str:
    begin = source.index(start)
    return source[begin:source.index(end, begin)]


def test_overlap_empty_state_uses_has_sync_and_guides_to_ops():
    source = OVERLAP_PAGE.read_text(encoding="utf-8")

    # 空态判定与引导入口。
    assert "has_sync === false" in source, "overlap 页未使用 has_sync 空态标志"
    assert "function notSynced()" in source
    assert "尚未同步指数重叠数据" in source
    assert "前往数据与任务" in source
    assert "action: 'goto-ops'" in source
    assert "location.hash = '#/ops'" in source
    assert "action: 'reload-overlap'" in source
    assert "重新加载" in source

    # 空库不再请求 matrix/pairs：两个 loader 入口都有 notSynced 短路。
    matrix_body = _function_body(source, "async function loadMatrix()", "async function loadPair()")
    pair_body = _function_body(source, "async function loadPair()", "async function loadMembers()")
    assert "if (notSynced())" in matrix_body
    assert "if (notSynced())" in pair_body

    # 启动顺序：必须先 await loadIndices，再决定是否加载矩阵/对比。
    assert "loadIndices();\n  loadMatrix();\n  loadPair();" not in source
    assert "bootstrap();" in source
    bootstrap = _function_body(source, "async function bootstrap()", "function reloadOverlap()")
    assert bootstrap.index("await loadIndices()") < bootstrap.index(
        "Promise.all([loadMatrix(), loadPair()])"
    )
    # 空态分支显式返回，不会落入后续 matrix/pairs 请求。
    assert bootstrap.index("if (notSynced())") < bootstrap.index(
        "Promise.all([loadMatrix(), loadPair()])"
    )

    # 真实故障仍渲染红色错误态与重试，不伪装成空态。
    assert "矩阵加载失败" in source
    assert "重叠对比加载失败" in source


def test_overlap_empty_state_branch_priority():
    source = OVERLAP_PAGE.read_text(encoding="utf-8")

    matrix_render = _function_body(source, "function renderMatrix()", "function renderDetail()")
    detail_render = _function_body(source, "function renderDetail()", "function renderBreakdown()")

    # 错误态/加载态优先于空态；空态优先于「暂无矩阵数据」兜底。
    assert matrix_render.index("state.matrixError") < matrix_render.index("if (notSynced())")
    assert matrix_render.index("state.matrixLoading") < matrix_render.index("if (notSynced())")
    assert matrix_render.index("if (notSynced())") < matrix_render.index(
        "if (!state.matrix || !state.matrix.codes.length)"
    )
    assert detail_render.index("state.pairError") < detail_render.index("if (notSynced())")
    assert detail_render.index("state.pairLoading") < detail_render.index("if (notSynced())")
    assert detail_render.index("if (notSynced())") < detail_render.index("if (!state.pair) {")

    # 索引接口自身失败时不能误判为空库。
    not_synced = _function_body(source, "function notSynced()", "function syncEmptyState()")
    assert "state.indicesError" in not_synced
    assert "state.indicesReady" in not_synced
