"""线程安全 TTL 缓存（cache-aside）。"""
from __future__ import annotations

import threading
import time
from typing import Any, Callable, Hashable


class TTLCache:
    def __init__(self, maxsize: int = 2048):
        self._data: dict[Hashable, tuple[float, Any]] = {}
        self._lock = threading.Lock()
        self.maxsize = maxsize

    def get(self, key: Hashable) -> Any | None:
        with self._lock:
            item = self._data.get(key)
            if not item:
                return None
            expires, value = item
            if expires and expires < time.monotonic():
                self._data.pop(key, None)
                return None
            return value

    def set(self, key: Hashable, value: Any, ttl: float) -> None:
        with self._lock:
            if len(self._data) >= self.maxsize:
                now = time.monotonic()
                self._data = {k: v for k, v in self._data.items() if not v[0] or v[0] > now}
                if len(self._data) >= self.maxsize:
                    self._data.pop(next(iter(self._data)), None)
            self._data[key] = (time.monotonic() + ttl if ttl else 0.0, value)

    def get_or_set(self, key: Hashable, ttl: float, factory: Callable[[], Any]) -> Any:
        value = self.get(key)
        if value is not None:
            return value
        value = factory()
        self.set(key, value, ttl)
        return value

    def clear(self) -> None:
        with self._lock:
            self._data.clear()
