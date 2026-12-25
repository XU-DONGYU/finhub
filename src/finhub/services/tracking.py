"""主力追踪门面层：按领域拆分为 ``tracking_*`` 子模块，此处保留统一编排与兼容重导出。

子模块之间零互引，全部跨领域依赖与 monkeypatch 钩子（``get_registry``、``track_feeds``、
``rebuild_flow``、``rebuild_overlap`` 等）均在本门面解析并透传。
"""
from __future__ import annotations

import datetime as dt
import logging
from typing import Any

from ..core import etf_flow, main_force, overlap
from ..db.repositories import Repos, now_iso
from ..errors import DataUnavailableError, NotFoundError
from ..parsing.symbols import infer_exchange
from ..runtime import get_registry
from ..sources import track_feeds
from . import (
    tracking_dragon as _dragon,
    tracking_etf as _etf,
    tracking_main_force as _main_force,
    tracking_overlap as _overlap,
)
from .tracking_dragon import (
    _dt_item_change_pct,
    _dt_item_code,
    _dt_item_net_buy,
    _merge_dragon_tiger_day,
    _normalize_dt_item,
    dragon_tiger_payload,
)
from .tracking_etf import (
    GROUP_NAMES,
    TZ8,
    _ensure_tracked_etfs,
    _etf_inputs,
    _share_status,
    _signal_text,
    flow_payload,
    flow_series,
    rebuild_flow,
    signal_payload,
)
from .tracking_main_force import (
    _empty_main_force_payload,
    _index_returns_by_date,
    _source_flags,
)
from .tracking_overlap import (
    INDEX_NAMES,
    MATRIX_CODES,
    _board_dist,
    _board_of,
    overlap_indices,
    overlap_matrix,
    overlap_members,
    overlap_pair,
    rebuild_overlap,
)

log = logging.getLogger(__name__)


def sync_index_closes_and_calendar(
    repos: Repos,
    *,
    days: int = 60,
    registry: Any | None = None,
) -> dict:
    return _etf.sync_index_closes_and_calendar(
        repos,
        days=days,
        registry=registry or get_registry(),
    )


def sync_track_data(
    repos: Repos,
    *,
    lookback_days: int = 20,
    max_backfill_days: int = 35,
    now: dt.datetime | None = None,
    session: Any | None = None,
    registry: Any | None = None,
) -> dict:
    return _etf.sync_track_data(
        repos,
        lookback_days=lookback_days,
        max_backfill_days=max_backfill_days,
        now=now,
        session=session,
        registry=registry or get_registry(),
        feeds=track_feeds,
        sync_index_fn=sync_index_closes_and_calendar,
    )


def sync_overlap_weights(
    repos: Repos,
    codes: tuple[str, ...] = MATRIX_CODES,
    *,
    session: Any | None = None,
) -> dict:
    return _overlap.sync_overlap_weights(
        repos,
        codes=codes,
        session=session,
        feeds=track_feeds,
    )


def rebuild_all(repos: Repos) -> dict:
    flow = rebuild_flow(repos)
    ov = rebuild_overlap(repos)
    from . import regime

    regime.invalidate_regime_cache()
    return {"flow": flow, "overlap": ov}


def dragon_tiger_sync(repos: Repos, trade_date: str | None = None,
                      board_type: str = "all") -> dict:
    return _dragon.dragon_tiger_sync(
        repos,
        trade_date=trade_date,
        board_type=board_type,
        registry=get_registry(),
    )


def track_overview(repos: Repos) -> dict:
    return _main_force.track_overview(repos, flow_payload_fn=flow_payload)


def main_force_payload(repos: Repos, day: str | None = None, days: int = 60) -> dict:
    return _main_force.main_force_payload(
        repos,
        day=day,
        days=days,
        group_names=GROUP_NAMES,
        merge_dragon_tiger_day_fn=_merge_dragon_tiger_day,
        signal_text_fn=_signal_text,
    )


__all__ = [
    "DataUnavailableError",
    "GROUP_NAMES",
    "INDEX_NAMES",
    "MATRIX_CODES",
    "NotFoundError",
    "Repos",
    "TZ8",
    "_board_dist",
    "_board_of",
    "_dt_item_change_pct",
    "_dt_item_code",
    "_dt_item_net_buy",
    "_empty_main_force_payload",
    "_ensure_tracked_etfs",
    "_etf_inputs",
    "_index_returns_by_date",
    "_merge_dragon_tiger_day",
    "_normalize_dt_item",
    "_share_status",
    "_signal_text",
    "_source_flags",
    "dragon_tiger_payload",
    "dragon_tiger_sync",
    "etf_flow",
    "flow_payload",
    "flow_series",
    "get_registry",
    "infer_exchange",
    "log",
    "main_force",
    "main_force_payload",
    "now_iso",
    "overlap",
    "overlap_indices",
    "overlap_matrix",
    "overlap_members",
    "overlap_pair",
    "rebuild_all",
    "rebuild_flow",
    "rebuild_overlap",
    "signal_payload",
    "sync_index_closes_and_calendar",
    "sync_overlap_weights",
    "sync_track_data",
    "track_feeds",
    "track_overview",
]
