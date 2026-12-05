"""``#/overlap`` 空态静态断言（Issue #120）。

空库必须渲染「尚未同步指数重叠数据」并引导 ``#/ops``；已同步但无重叠仍是
「暂无矩阵数据 / 暂无重叠数据」；真正的接口异常继续走错误态，三者不能混用。
"""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OVERLAP_PAGE = (
    ROOT / "src" / "finhub" / "web" / "static" / "js" / "pages" / "overlap.js"
)


def test_overlap_empty_state_uses_has_sync_flag():
    source = OVERLAP_PAGE.read_text(encoding="utf-8")

    assert "has_sync !== false" in source, "overlap 页未归一化 has_sync 空态标志"
    assert "state.hasSync === false" in source, "overlap 页未使用 has_sync 空态标志"
    assert "尚未同步指数重叠数据" in source
    assert "前往数据与任务" in source
    assert "location.hash = '#/ops'" in source
    # 已同步但无重叠与真实故障必须保留各自文案。
    assert "暂无矩阵数据" in source
    assert "暂无重叠数据" in source
    assert "矩阵加载失败" in source
    assert "重叠对比加载失败" in source
