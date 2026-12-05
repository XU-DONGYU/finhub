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


def _matching_brace(source: str, brace_index: int) -> int:
    """返回与 ``brace_index`` 处 ``{`` 配对的 ``}`` 下标。

    跳过字符串、模板字符串与注释里的花括号，避免函数体被内部文本截断。
    """
    depth = 0
    quote: str | None = None
    escaped = False
    index = brace_index
    while index < len(source):
        char = source[index]
        if quote is not None:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == quote:
                quote = None
            index += 1
            continue
        if char in "'\"`":
            quote = char
        elif char == "/" and index + 1 < len(source) and source[index + 1] == "/":
            newline = source.find("\n", index)
            index = len(source) if newline < 0 else newline
            continue
        elif char == "/" and index + 1 < len(source) and source[index + 1] == "*":
            end = source.find("*/", index + 2)
            assert end >= 0, "JS 块注释未闭合"
            index = end + 2
            continue
        elif char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                return index
        index += 1
    raise AssertionError(f"未找到与下标 {brace_index} 配对的右花括号")


def _function_body(source: str, signature: str) -> str:
    """按函数签名 + 花括号配对提取完整函数体。

    比固定 ``source.index(end_anchor)`` 更稳健：函数体内即使出现下一个
    函数签名的字符串也不会被误截断。
    """
    begin = source.index(signature)
    brace = source.index("{", begin)
    return source[begin:_matching_brace(source, brace) + 1]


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

    # 空库不再请求 matrix/pairs：两个 loader 入口都有 notSynced 短路，
    # 且短路必须发生在 seq 自增之前，避免空库刷新污染后续重试逻辑。
    matrix_body = _function_body(source, "  async function loadMatrix()")
    pair_body = _function_body(source, "  async function loadPair()")
    assert "if (notSynced())" in matrix_body
    assert "if (notSynced())" in pair_body
    assert matrix_body.index("if (notSynced())") < matrix_body.index("++state.matrixSeq")
    assert pair_body.index("if (notSynced())") < pair_body.index("++state.pairSeq")

    # 启动顺序：必须先 await loadIndices，再决定是否加载矩阵/对比。
    assert "loadIndices();\n  loadMatrix();\n  loadPair();" not in source
    assert "bootstrap();" in source
    bootstrap = _function_body(source, "  async function bootstrap()")
    assert bootstrap.index("await loadIndices()") < bootstrap.index(
        "Promise.all([loadMatrix(), loadPair()])"
    )
    # 空态分支显式返回，不会落入后续 matrix/pairs 请求。
    assert bootstrap.index("if (notSynced())") < bootstrap.index(
        "Promise.all([loadMatrix(), loadPair()])"
    )
    # reloadOverlap() 复用 bootstrap()，必须重置 hasSync/indicesReady，
    # 否则从「已同步」切回空库后会残留 hasSync=true 误发 matrix/pairs 请求。
    reset_prefix = bootstrap[: bootstrap.index("await loadIndices()")]
    assert "state.hasSync = null" in reset_prefix
    assert "state.indicesReady = false" in reset_prefix

    # 索引接口自身失败时必须把 indicesReady 置回 false，不能误判为空库。
    load_indices = _function_body(source, "  async function loadIndices()")
    catch_at = load_indices.index("catch (error)")
    catch_body = load_indices[
        catch_at : _matching_brace(load_indices, load_indices.index("{", catch_at)) + 1
    ]
    assert "state.indicesReady = false" in catch_body

    # 旧后端没有 has_sync 时保持 null，走 dates/weight_date 兜底，兼容灰度/回滚。
    normalize = _function_body(source, "function normalizeIndices(data)")
    assert "data.has_sync === true ? true" in normalize
    assert "data.has_sync === false ? false : null" in normalize
    not_synced = _function_body(source, "  function notSynced()")
    assert "state.hasSync === true" in not_synced
    assert "state.hasSync === false" in not_synced
    assert "!state.dates.length && !state.weightDate" in not_synced

    # 真实故障仍渲染红色错误态与重试，不伪装成空态。
    assert "矩阵加载失败" in source
    assert "重叠对比加载失败" in source


def test_overlap_empty_state_branch_priority():
    source = OVERLAP_PAGE.read_text(encoding="utf-8")

    matrix_render = _function_body(source, "  function renderMatrix()")
    detail_render = _function_body(source, "  function renderDetail()")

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
    not_synced = _function_body(source, "  function notSynced()")
    assert "state.indicesError" in not_synced
    assert "state.indicesReady" in not_synced
