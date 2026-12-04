"""客户端 POST 退避：只重试 429/5xx/超时，尊重 ``Retry-After``。

这是**调用方**（运维脚本、离线批量任务）的工具，不是服务端数据源客户端；
服务端内部的 HTTP 重试仍由 :mod:`finhub.sources.http` 负责，两者互不依赖。

口径（与 ``docs/product/PRD.md`` §3.1、``docs/product/USER_GUIDE.md`` 一致）：

- 只重试 ``429``、``5xx`` 和超时；``400/403/404/409`` 等 4xx 立即返回；
- 有 ``Retry-After`` 时等待 ``min(30, Retry-After) + 0~0.5s`` 抖动；
- 没有该响应头时按 ``1s → 2s → 4s → 8s`` 指数退避，单次上限 ``30s``，
  同样加 ``0~0.5s`` 抖动；
- 最多尝试 5 次（含首次请求），即最多 4 次退避；达到上限后返回最后一个
  HTTP 响应（超时则抛出最后一次超时异常）。

调用方可用 ``session``、``sleep``、``jitter`` 注入替身，便于离线单测，不需要
真实网络或真实等待。
"""
from __future__ import annotations

import math
import random
import time
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from typing import Any, Callable, Mapping

import requests

MAX_ATTEMPTS = 5
BASE_DELAY = 1.0
MAX_DELAY = 30.0
JITTER_MAX = 0.5

#: 429 + 所有 5xx；4xx 中只有 429 属于可重试的限流。
RETRY_STATUSES = frozenset({429, *range(500, 600)})

Sleep = Callable[[float], None]
Jitter = Callable[[], float]


def is_retryable_status(status: Any) -> bool:
    """``status`` 是否属于可重试的 HTTP 状态（429 或 5xx）。"""
    try:
        code = int(status)
    except (TypeError, ValueError):
        return False
    return code == 429 or 500 <= code <= 599


def parse_retry_after(
    value: Any, *, now: datetime | None = None
) -> float | None:
    """把 ``Retry-After`` 解析为秒数；支持秒数与 HTTP-date，非法值返回 ``None``。

    HTTP-date 按 RFC 7231 解析（例如 ``Wed, 21 Oct 2015 07:28:00 GMT``）。
    返回值不小于 0；时区缺失时按 UTC 处理。
    """
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    try:
        seconds = float(text)
    except (TypeError, ValueError):
        seconds = None
    if seconds is not None:
        if not math.isfinite(seconds):
            return None
        return max(seconds, 0.0)
    try:
        parsed = parsedate_to_datetime(text)
    except (TypeError, ValueError, OverflowError):
        return None
    if parsed is None:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None:
        current = current.replace(tzinfo=timezone.utc)
    return max((parsed - current).total_seconds(), 0.0)


def backoff_delay(
    attempt: int,
    *,
    retry_after: float | None = None,
    jitter: float | None = None,
) -> float:
    """第 ``attempt`` 次失败后的等待秒数（``attempt`` 从 1 开始）。

    - ``retry_after`` 存在时以它为准，并封顶 ``MAX_DELAY``；
    - 否则 ``BASE_DELAY * 2 ** (attempt - 1)``，同样封顶；
    - ``jitter`` 显式传入时直接使用（会被限制在 ``0~JITTER_MAX``），
      未传入时使用 ``random.uniform(0, JITTER_MAX)``。
    """
    index = max(int(attempt), 1)
    if retry_after is None:
        base = min(MAX_DELAY, BASE_DELAY * (2 ** (index - 1)))
    else:
        base = min(MAX_DELAY, max(float(retry_after), 0.0))
    extra = random.uniform(0.0, JITTER_MAX) if jitter is None else float(jitter)
    return base + min(max(extra, 0.0), JITTER_MAX)


def _header(headers: Any, name: str) -> Any:
    if not isinstance(headers, Mapping):
        return None
    return headers.get(name)


def post_with_backoff(
    url: str,
    payload: Any,
    *,
    attempts: int = MAX_ATTEMPTS,
    timeout: float = 600.0,
    headers: Mapping[str, str] | None = None,
    session: Any | None = None,
    sleep: Sleep | None = None,
    jitter: Jitter | None = None,
) -> Any:
    """POST JSON，按 429/5xx/超时退避重试，返回 ``requests.Response``。

    :param attempts: 最多尝试次数（含首次），会被限制在 ``1~MAX_ATTEMPTS``。
    :param session: 具备 ``post(url, json=..., timeout=..., headers=...)`` 的对象；
                    默认使用 :mod:`requests` 模块。
    :param sleep: 等待函数；默认 :func:`time.sleep`，测试可注入记录器。
    :param jitter: 返回 ``0~0.5`` 秒抖动的无参函数；默认 ``random.uniform``。
    :raises requests.Timeout: 所有尝试均超时。
    :raises requests.RequestException: 非超时的请求异常（如非法 URL）。
    """
    total = max(1, min(int(attempts), MAX_ATTEMPTS))
    sleep_fn: Sleep = sleep or time.sleep
    jitter_fn: Jitter = jitter or (lambda: random.uniform(0.0, JITTER_MAX))
    client = session or requests

    for attempt in range(1, total + 1):
        request_kwargs: dict[str, Any] = {"json": payload, "timeout": timeout}
        if headers is not None:
            request_kwargs["headers"] = headers
        try:
            response = client.post(url, **request_kwargs)
        except (requests.Timeout, TimeoutError):
            if attempt >= total:
                raise
            sleep_fn(backoff_delay(attempt, jitter=jitter_fn()))
            continue

        if not is_retryable_status(getattr(response, "status_code", 0)):
            return response
        if attempt >= total:
            return response

        retry_after = parse_retry_after(_header(getattr(response, "headers", None), "Retry-After"))
        sleep_fn(
            backoff_delay(
                attempt, retry_after=retry_after, jitter=jitter_fn()
            )
        )

    # 循环一定会 return 或 raise；保留兜底让类型检查器满意。
    raise RuntimeError("post_with_backoff 未产生响应")  # pragma: no cover
