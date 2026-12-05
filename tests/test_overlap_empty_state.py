"""``#/overlap`` 空库 ``has_sync`` 服务层契约（Issue #120）。

``initdb`` 后尚未生成指数重叠物化结果时，``overlap_indices`` 必须返回
``has_sync: false`` 与原有空字段；同步并重建重叠后又必须为 ``true``。
``has_sync`` 的精确口径是「已有 ``overlap_pair`` 物化结果」，不是「已同步权重」。
``overlap_pair`` / ``overlap_matrix`` 的 404/503 契约保持不变，由
``tests/api/test_overlap_empty_state.py`` 精确断言。
"""
from __future__ import annotations

import pytest


@pytest.fixture()
def repos(tmp_path, monkeypatch):
    monkeypatch.setenv("FINHUB_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("FINHUB_HOME", str(tmp_path))
    from finhub.config import get_settings
    from finhub.api.deps import get_db, get_repos, reset_state

    get_settings.cache_clear()
    reset_state()
    get_db().init()
    return get_repos()


def _seed_overlap(repos) -> None:
    repos.track.save_overlap(
        "2026-10-30",
        [
            {"a": "000300", "b": "000905", "status": "ok", "inter": 3,
             "only_a": 1, "only_b": 1, "cov_a_b": 0.75, "cov_b_a": 0.75,
             "jaccard": 0.6, "sigma_min": 0.5},
        ],
        {"smin": {"codes": ["000300", "000905"], "values": [[1.0, 0.5], [0.5, 1.0]]}},
    )


def test_overlap_indices_reports_has_sync_flag(repos):
    from finhub.services import tracking

    empty = tracking.overlap_indices(repos)

    assert empty["has_sync"] is False
    assert empty["weight_date"] is None
    assert empty["dates"] == []
    assert empty["indices"]
    assert all({"code", "name", "in_matrix"} <= set(row) for row in empty["indices"])
    assert empty["indices"][0]["code"] == "000001"

    _seed_overlap(repos)
    synced = tracking.overlap_indices(repos)

    assert synced["has_sync"] is True
    assert synced["weight_date"] == "2026-10-30"
    assert synced["dates"] == ["2026-10-30"]
    # 只新增布尔字段，原有 indices 列表与顺序保持兼容。
    assert synced["indices"] == empty["indices"]


def test_overlap_indices_has_sync_tracks_materialized_overlap(repos):
    """has_sync 口径是「已有 overlap_pair 物化结果」，不是「已同步权重」。"""
    from finhub.services import tracking

    # 只写入指数权重、尚未 rebuild 重叠时仍视为未生成重叠结果。
    repos.track.replace_index_weights(
        "000300", "2026-10-30", [("600000", "浦发银行", "银行", 1.0, None)]
    )
    assert repos.track.weight_months() == ["2026-10-30"]

    only_weights = tracking.overlap_indices(repos)

    assert only_weights["has_sync"] is False
    assert only_weights["weight_date"] is None
    assert only_weights["dates"] == []

    _seed_overlap(repos)
    assert tracking.overlap_indices(repos)["has_sync"] is True


def test_overlap_pair_and_matrix_keep_missing_data_contract(repos):
    """空库不因 has_sync 改动而放宽 pairs/matrix 的既有错误契约。"""
    from finhub.errors import DataUnavailableError
    from finhub.services import tracking

    with pytest.raises(DataUnavailableError):
        tracking.overlap_pair(repos, "000300", "000905")
    with pytest.raises(DataUnavailableError):
        tracking.overlap_matrix(repos, "smin")


def test_overlap_pair_synced_but_pair_missing_raises_not_found(repos):
    """已同步但目标 pair 不存在时是 404 语义，不是空库 503。"""
    from finhub.errors import NotFoundError
    from finhub.services import tracking

    _seed_overlap(repos)

    with pytest.raises(NotFoundError):
        tracking.overlap_pair(repos, "000016", "000852")
