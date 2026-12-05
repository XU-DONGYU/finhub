"""指数重叠空态契约（Issue #120）。

``has_sync`` 区分三种状态，避免把「尚未同步」误报成 503：

* 空库（无任何权重 / 重叠物化）→ ``has_sync=false`` + 空数组；
* 已同步权重但未物化重叠 → ``has_sync=true`` + 空数组；
* 真实读库/上游故障 → 继续抛 ``DataUnavailableError``（503），不返回 has_sync。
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
    db = get_db()
    db.init()
    return get_repos()


def _seed_weights(repos):
    repos.track.replace_index_weights(
        "000300",
        "2026-10-30",
        [("600000", "浦发银行", None, 0.6, None),
         ("000001", "平安银行", None, 0.4, None)],
    )
    repos.track.replace_index_weights(
        "000905",
        "2026-10-30",
        [("600000", "浦发银行", None, 0.5, None),
         ("002541", "鸿路钢构", None, 0.5, None)],
    )


def test_overlap_indices_empty_db_has_sync_false(repos):
    from finhub.services import tracking

    payload = tracking.overlap_indices(repos)

    assert payload["has_sync"] is False
    assert payload["weight_date"] is None
    assert payload["dates"] == []
    assert payload["indices"]


def test_overlap_pair_empty_db_returns_200_contract(repos):
    from finhub.services import tracking

    payload = tracking.overlap_pair(repos, "000300", "000905")

    assert payload["has_sync"] is False
    assert payload["weight_date"] is None
    assert payload["a"] == "000300" and payload["b"] == "000905"
    assert payload["pairs"] == []
    assert payload["metrics"] is None


def test_overlap_matrix_empty_db_returns_empty_matrix(repos):
    from finhub.services import tracking

    payload = tracking.overlap_matrix(repos, "smin")

    assert payload["has_sync"] is False
    assert payload["weight_date"] is None
    assert payload["mode"] == "smin"
    assert payload["codes"] == [] and payload["values"] == []


def test_overlap_synced_but_no_pairs_has_sync_true(repos):
    from finhub.services import tracking

    _seed_weights(repos)

    indices = tracking.overlap_indices(repos)
    assert indices["has_sync"] is True
    assert indices["dates"] == ["2026-10-30"]
    assert indices["weight_date"] == "2026-10-30"

    pair = tracking.overlap_pair(repos, "000300", "000905")
    assert pair["has_sync"] is True
    assert pair["weight_date"] == "2026-10-30"
    assert pair["pairs"] == []
    assert pair["metrics"] is None

    matrix = tracking.overlap_matrix(repos, "smin")
    assert matrix["has_sync"] is True
    assert matrix["weight_date"] == "2026-10-30"
    assert matrix["codes"] == [] and matrix["values"] == []


def test_overlap_unknown_index_stays_404_when_synced(repos):
    from finhub.errors import NotFoundError
    from finhub.services import tracking

    _seed_weights(repos)

    with pytest.raises(NotFoundError):
        tracking.overlap_pair(repos, "000300", "999999")
