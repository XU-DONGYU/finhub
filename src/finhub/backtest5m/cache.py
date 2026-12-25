"""5 分钟回测进程内有界结果缓存与已打包行情缓存。

按标的 SQLite 水位指纹自动失效；缓存容器对象为模块级单例，
通过 :mod:`finhub.backtest5m.service` 重导出后保持共享引用。
不 import ``core`` / ``services`` / ``sources`` / ``web``。
"""
from __future__ import annotations

import json
import threading
from collections import OrderedDict
from collections.abc import Callable, Mapping
from typing import Any

from . import data
from .params import (
    RESULT_CACHE_MAX_ENTRIES,
    SERIES_CACHE_MAX_ENTRIES,
    resolve_optimize_params,
    resolve_plateau_params,
)
from .trade_rules import _apply_resolved_trade_rules, _effective_trade_rules

_RESULT_CACHE_LOCK = threading.Lock()
_RESULT_CACHE: OrderedDict[str, str] = OrderedDict()
_SERIES_CACHE_LOCK = threading.Lock()
_SERIES_CACHE: OrderedDict[tuple[Any, ...], tuple[Any, ...]] = OrderedDict()


def clear_result_cache() -> None:
    """清空进程内重计算结果缓存与已打包行情缓存（供测试或运维调用）。"""
    with _RESULT_CACHE_LOCK:
        _RESULT_CACHE.clear()
    with _SERIES_CACHE_LOCK:
        _SERIES_CACHE.clear()


def _result_cache_key(
    kind: str,
    code: str,
    config: Mapping[str, Any],
    *,
    path: str | None = None,
    watermark: tuple[Any, ...] | None = None,
) -> str | None:
    try:
        normalized = data.normalize_code(code)
        if watermark is None:
            watermark = data.code_watermark(normalized, path=path)
    except Exception:  # noqa: BLE001 - 缓存缺失或代码非法时不走缓存，让主流程报原错
        return None
    canonical = json.dumps(
        {"kind": kind, "code": normalized, "watermark": watermark, "config": config},
        sort_keys=True,
        ensure_ascii=True,
        default=str,
    )
    return canonical


def _cache_get(key: str | None) -> dict[str, Any] | None:
    if not key:
        return None
    with _RESULT_CACHE_LOCK:
        raw_json = _RESULT_CACHE.get(key)
        if raw_json is None:
            return None
        _RESULT_CACHE.move_to_end(key)
    cloned = json.loads(raw_json)
    if isinstance(cloned.get("summary"), dict):
        cloned["summary"]["cache_hit"] = True
    return cloned


def _cache_put(
    key: str | None,
    payload: dict[str, Any],
    *,
    jsonable_fn: Callable[[Any], Any] | None = None,
) -> None:
    if not key:
        return
    try:
        raw_json = json.dumps(payload, allow_nan=False, ensure_ascii=False)
    except ValueError:
        if jsonable_fn is None:
            raise
        raw_json = json.dumps(jsonable_fn(payload), allow_nan=False, ensure_ascii=False)
    with _RESULT_CACHE_LOCK:
        _RESULT_CACHE[key] = raw_json
        _RESULT_CACHE.move_to_end(key)
        while len(_RESULT_CACHE) > RESULT_CACHE_MAX_ENTRIES:
            _RESULT_CACHE.popitem(last=False)


def _series_cache_get(key: tuple[Any, ...] | None) -> tuple[Any, ...] | None:
    if key is None:
        return None
    with _SERIES_CACHE_LOCK:
        hit = _SERIES_CACHE.get(key)
        if hit is not None:
            _SERIES_CACHE.move_to_end(key)
        return hit


def _series_cache_put(key: tuple[Any, ...] | None, value: tuple[Any, ...]) -> None:
    if key is None:
        return
    with _SERIES_CACHE_LOCK:
        _SERIES_CACHE[key] = value
        _SERIES_CACHE.move_to_end(key)
        while len(_SERIES_CACHE) > SERIES_CACHE_MAX_ENTRIES:
            _SERIES_CACHE.popitem(last=False)


def peek_plateau_cache(
    code: str,
    params: Mapping[str, Any] | None = None,
    *,
    path: str | None = None,
) -> dict[str, Any] | None:
    """只读探测参数高原结果缓存，供路由层在抢重计算锁之前实现毫秒级命中。"""
    try:
        config = resolve_plateau_params(params)
        normalized = data.normalize_code(code)
        trade_rules = _effective_trade_rules(normalized, config)
        _apply_resolved_trade_rules(config, trade_rules)
    except ValueError:
        return None
    key = _result_cache_key("plateau", normalized, config, path=path)
    return _cache_get(key)


def peek_optimize_cache(
    code: str,
    params: Mapping[str, Any] | None = None,
    *,
    path: str | None = None,
) -> dict[str, Any] | None:
    """只读探测参数搜索结果缓存，供路由层在抢重计算锁之前实现毫秒级命中。"""
    try:
        config = resolve_optimize_params(params)
        normalized = data.normalize_code(code)
        trade_rules = _effective_trade_rules(normalized, config)
        _apply_resolved_trade_rules(config, trade_rules)
    except ValueError:
        return None
    key = _result_cache_key("optimize", normalized, config, path=path)
    return _cache_get(key)
