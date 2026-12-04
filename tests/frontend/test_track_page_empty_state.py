"""``#/track`` 前端空态静态断言（Issue #74）。

项目前端是原生 ES Modules（不是 Vue）；锁定 ``track.js`` 在空库时使用
``has_sync`` 空态标志并给出 ``#/ops`` 同步入口，而不是直接把 503 渲染成
「主力数据加载失败」。
"""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TRACK_PAGE = ROOT / "src" / "finhub" / "web" / "static" / "js" / "pages" / "track.js"


def test_track_empty_state_uses_has_sync_flag():
    source = TRACK_PAGE.read_text(encoding="utf-8")
    assert "has_sync === false" in source, "track 页未使用 has_sync 空态标志"
    assert "has_data === false" in source, "track 页缺少 #76 兼容别名 has_data"
    assert "尚未同步主力追踪数据" in source
    assert "前往数据与任务" in source
    assert "location.hash = '#/ops'" in source
    # 真正的接口异常仍保留错误文案，空库与异常不能混为一谈。
    assert "主力数据加载失败" in source
