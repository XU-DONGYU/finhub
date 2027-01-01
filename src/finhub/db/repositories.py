"""Repository 门面层：按领域拆分为独立模块，此处保留 ``Repos`` 聚合与兼容重导出。

单元工作（Unit of Work）：写操作通过 ``Database.write()`` 的单一事务完成。
"""
from __future__ import annotations

from dataclasses import dataclass

from .common import JSON_FIELDS, PERCENT_FIELDS, dumps, loads, now_iso, row_to_dict
from .juejin_repo import JuejinRepository
from .market_repo import BarRepository, InstrumentRepository, MetricRepository
from .ops_repo import ActiveGridRepository, OpsRepository
from .screen_repo import ScreenRepository
from .track_repo import TrackRepository
from .user_repo import UserRepository


@dataclass
class Repos:
    instrument: InstrumentRepository
    bar: BarRepository
    metric: MetricRepository
    screen: ScreenRepository
    track: TrackRepository
    ops: OpsRepository
    active_grid: ActiveGridRepository | None = None
    juejin: JuejinRepository | None = None
    user: UserRepository | None = None

    def __post_init__(self) -> None:
        if self.active_grid is None and hasattr(self.ops, "db"):
            self.active_grid = ActiveGridRepository(self.ops.db)
        if self.juejin is None and hasattr(self.ops, "db"):
            self.juejin = JuejinRepository(self.ops.db)
        if self.user is None and hasattr(self.ops, "db"):
            self.user = UserRepository(self.ops.db)


__all__ = [
    "ActiveGridRepository",
    "BarRepository",
    "InstrumentRepository",
    "JSON_FIELDS",
    "JuejinRepository",
    "MetricRepository",
    "OpsRepository",
    "PERCENT_FIELDS",
    "Repos",
    "ScreenRepository",
    "TrackRepository",
    "UserRepository",
    "dumps",
    "loads",
    "now_iso",
    "row_to_dict",
]
