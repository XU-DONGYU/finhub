"""#/track 前端静态契约：单源缺失、旧响应降级与真实错误态必须可区分。

PRD 3.2 要求「不会把缺失数据渲染成 0」，后端以 ``sources`` 标记单源可用性。
本文件不启动浏览器，只对 ``track.js`` 的关键分支做静态断言，防止后续重构
把「数据源未同步」重新退化成 ``0.00 亿元`` 或普通空列表。
"""
from __future__ import annotations

from pathlib import Path

TRACK_JS = (
    Path(__file__).resolve().parents[1]
    / "src"
    / "finhub"
    / "web"
    / "static"
    / "js"
    / "pages"
    / "track.js"
)


def _read_js() -> str:
    return TRACK_JS.read_text(encoding="utf-8")


def _function_block(src: str, name: str) -> str:
    """截取 ``function name(...) {`` 到下一个顶层 ``function`` 之间的源码。"""
    marker = f"function {name}("
    start = src.index(marker)
    next_marker = src.find("\n  function ", start + len(marker))
    return src[start:] if next_marker == -1 else src[start:next_marker]


def test_track_js_uses_sources_for_missing_state():
    src = _read_js()

    # 单源缺失时卡片数值必须走 MISSING，而不是 signedYi(0) 得到的 0.00。
    assert "sourceMissing ? MISSING" in src
    assert "sourceMissing ? '0" not in src
    assert "const netValue = sourceMissing ? MISSING" in src
    assert "const prevValue = sourceMissing ? MISSING" in src
    # 错误态与空态文案必须区分。
    assert "线索加载失败" in src
    assert "明细加载失败" in src


def test_track_js_old_response_without_sources_does_not_report_missing():
    """旧版本/缓存响应缺少 sources 时，不得误报「数据源未同步」。"""
    src = _read_js()
    block = _function_block(src, "sourceFlags")

    assert "if (!raw) return null;" in block
    # 缺失字段按可用处理，只有后端显式 false 才进入缺失分支。
    assert "raw.etf !== false" in block
    assert "raw.dragon !== false" in block
    assert "数据源未同步" in src


def test_track_js_missing_etf_marks_etf_dependent_cards_missing():
    """ETF 来源缺失时，国家队/银行险资卡片必须显示 MISSING 而非 0。"""
    src = _read_js()
    block = _function_block(src, "forceSourceMissing")

    assert "forceId === 'national_team' || forceId === 'bank_insurer'" in block
    assert "return !flags.etf;" in block
    assert "forceId === 'hot_money'" in block
    assert "return !flags.dragon;" in block
    # 旧响应没有 sources（flags 为 null）时不能把卡片误标为缺失。
    assert "if (!flags) return false;" in block


def test_track_js_real_failure_branches_are_distinct_from_empty_state():
    src = _read_js()

    clues = _function_block(src, "renderClues")
    details = _function_block(src, "renderDetails")

    for block, label in ((clues, "线索加载失败"), (details, "明细加载失败")):
        assert "state.error && !state.data" in block
        assert f"stateError(state.error, 'main-force', '{label}')" in block
        # 真实故障分支必须早于「暂无异动线索 / 无记录」空列表兜底。
        error_idx = block.index("state.error && !state.data")
        empty_idx = block.find("当前筛选下暂无异动线索")
        if empty_idx != -1:
            assert error_idx < empty_idx
        if block is details:
            assert error_idx < block.index("const kw = state.search")

    # 空态仍保留同步入口与 CLI 指引，便于用户从 #/ops 恢复。
    assert "尚未同步主力追踪数据" in src
    assert "python -m finhub.cli sync track" in src
