"""HTTP 客户端：超时、有限重试、退避、最小间隔、熔断、日志脱敏。

所有外部请求都经过这里。禁止把 api_key、token、预签名串写进日志或异常信息：
URL 与文本在落日志/进异常前统一走 :func:`redact_url` / :func:`redact_text`。
"""
from __future__ import annotations

import logging
import random
import re
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Callable
from urllib.parse import parse_qsl, quote, urlsplit, urlunsplit

import requests

from ..errors import SourceError, SourceRateLimited

log = logging.getLogger(__name__)

_SENSITIVE_PARAMS = frozenset({
    "key",
    "api_key",
    "apikey",
    "x-api-key",
    "token",
    "access_token",
    "refresh_token",
    "sign",
    "signature",
    "secret",
    "password",
    "x-amz-signature",
    "x-amz-credential",
    "x-amz-security-token",
})

_SENSITIVE_TEXT_RE = re.compile(
    r"(?i)\b("
    r"api[_-]?key|x-api-key|access[_-]?token|refresh[_-]?token|token|"
    r"signature|sign|secret|password|x-amz-signature"
    r")="
    r"[^&\s'\"<>]+"
)


def redact_url(url: str) -> str:
    """去掉查询串中的敏感值，其余原样保留；解析失败时只返回占位符。"""
    try:
        parts = urlsplit(url)
    except ValueError:
        return "<invalid-url>"
    if not parts.query:
        return urlunsplit((parts.scheme, parts.netloc, parts.path, "", parts.fragment))
    pairs = []
    for key, value in parse_qsl(parts.query, keep_blank_values=True):
        if key.lower() in _SENSITIVE_PARAMS:
            pairs.append(f"{key}=***")
        else:
            pairs.append(f"{key}={quote(str(value), safe='')}")
    return urlunsplit((parts.scheme, parts.netloc, parts.path, "&".join(pairs), parts.fragment))


def redact_text(message: str) -> str:
    """把自由文本里的 ``api_key=...`` 一类片段替换为 ``***``。"""
    if not message:
        return ""
    return _SENSITIVE_TEXT_RE.sub(lambda m: f"{m.group(1)}=***", str(message))


@dataclass
class RetryPolicy:
    attempts: int = 3
    base_delay: float = 0.8
    max_delay: float = 8.0
    retry_status: tuple[int, ...] = (408, 425, 429, 500, 502, 503, 504)


@dataclass
class CircuitBreaker:
    """最小熔断器：连续失败达到阈值后，冷却期内直接拒绝请求。"""

    failure_threshold: int = 5
    cooldown_seconds: float = 60.0
    _failures: int = 0
    _opened_at: float | None = None
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False, compare=False)
    _clock: Callable[[], float] = field(default=time.monotonic, repr=False, compare=False)

    def allow(self) -> bool:
        with self._lock:
            if self._opened_at is None:
                return True
            if self._clock() - self._opened_at >= self.cooldown_seconds:
                # 半开：放行一次探测；失败会立刻重新打开。
                self._opened_at = None
                self._failures = max(self.failure_threshold - 1, 0)
                return True
            return False

    def success(self) -> None:
        with self._lock:
            self._failures = 0
            self._opened_at = None

    def failure(self) -> None:
        with self._lock:
            self._failures += 1
            if self._failures >= self.failure_threshold:
                self._opened_at = self._clock()

    @property
    def is_open(self) -> bool:
        with self._lock:
            if self._opened_at is None:
                return False
            return (self._clock() - self._opened_at) < self.cooldown_seconds


def backoff_delay(attempt: int, policy: RetryPolicy) -> float:
    """第 ``attempt`` 次失败后的等待时间：指数增长、上限封顶、带随机抖动。"""
    index = max(int(attempt), 1)
    ceiling = max(policy.base_delay, policy.max_delay)
    base = min(ceiling, policy.base_delay * (2 ** (index - 1)))
    return base * random.uniform(0.5, 1.0)


class HttpClient:
    """requests.Session 的薄封装，供所有数据源共用。"""

    def __init__(
        self,
        *,
        timeout: float = 12.0,
        user_agent: str = "finhub/1.0",
        retry: RetryPolicy | None = None,
        min_interval: float = 0.0,
        breaker: CircuitBreaker | None = None,
        session: Any | None = None,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
        max_concurrency: int = 0,
    ) -> None:
        self.timeout = timeout
        self.user_agent = user_agent
        self.retry = retry or RetryPolicy()
        self.min_interval = max(float(min_interval), 0.0)
        self.breaker = breaker or CircuitBreaker()
        self._session = session or requests.Session()
        self._sleep = sleep
        self._clock = clock
        self._last_request_at: float | None = None
        self._throttle_lock = threading.Lock()
        self._semaphore = threading.BoundedSemaphore(max_concurrency) if max_concurrency > 0 else None
        try:
            self._session.headers.setdefault("User-Agent", user_agent)
        except AttributeError:  # 测试里的假 Session 可能只有 request()
            pass

    # ---------------------------------------------------------------- 公开方法
    def get_text(
        self,
        url: str,
        *,
        params: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
        encoding: str | None = None,
    ) -> str:
        response = self._request("GET", url, params=params, headers=headers)
        if encoding:
            response.encoding = encoding
        return response.text

    def get_json(
        self,
        url: str,
        *,
        params: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
    ) -> Any:
        response = self._request("GET", url, params=params, headers=headers)
        return self._decode_json(response, url)

    def post_json(
        self,
        url: str,
        payload: dict[str, Any],
        *,
        headers: dict[str, str] | None = None,
    ) -> Any:
        response = self._request("POST", url, json_body=payload, headers=headers)
        return self._decode_json(response, url)

    def close(self) -> None:
        try:
            self._session.close()
        except AttributeError:
            pass

    def __enter__(self) -> "HttpClient":
        return self

    def __exit__(self, *_exc_info: object) -> None:
        self.close()

    # ---------------------------------------------------------------- 内部实现
    @staticmethod
    def _decode_json(response: Any, url: str) -> Any:
        try:
            return response.json()
        except ValueError as exc:
            raise SourceError("上游响应不是合法 JSON", detail=redact_url(url)) from exc

    def _throttle(self) -> None:
        if self.min_interval <= 0.0:
            return
        with self._throttle_lock:
            now = self._clock()
            if self._last_request_at is not None:
                wait = self.min_interval - (now - self._last_request_at)
                if wait > 0.0:
                    self._sleep(wait)
                    now = self._clock()
            self._last_request_at = now

    def _send(
        self,
        method: str,
        url: str,
        *,
        params: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
        json_body: Any = None,
    ) -> Any:
        kwargs: dict[str, Any] = {
            "params": params,
            "headers": headers,
            "timeout": self.timeout,
        }
        if json_body is not None:
            kwargs["json"] = json_body
        if self._semaphore is not None:
            with self._semaphore:
                return self._session.request(method, url, **kwargs)
        return self._session.request(method, url, **kwargs)

    def _request(
        self,
        method: str,
        url: str,
        *,
        params: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
        json_body: Any = None,
    ) -> Any:
        if not self.breaker.allow():
            raise SourceError("上游熔断打开，本次跳过", detail=redact_url(url))

        safe_url = redact_url(url)
        request_headers = {"User-Agent": self.user_agent}
        if headers:
            request_headers.update(headers)
        self._throttle()

        attempts = max(int(self.retry.attempts), 1)
        last_error: str = ""
        last_status: int | None = None
        for attempt in range(1, attempts + 1):
            try:
                response = self._send(
                    method, url, params=params, headers=request_headers, json_body=json_body
                )
            except (requests.Timeout, TimeoutError) as exc:
                last_error = f"超时：{type(exc).__name__}"
                log.warning("http %s %s attempt=%d/%d %s", method, safe_url, attempt, attempts, last_error)
                if attempt < attempts:
                    self._sleep(backoff_delay(attempt, self.retry))
                    continue
                break
            except requests.ConnectionError as exc:
                last_error = f"网络错误：{type(exc).__name__}"
                log.warning("http %s %s attempt=%d/%d %s", method, safe_url, attempt, attempts, last_error)
                if attempt < attempts:
                    self._sleep(backoff_delay(attempt, self.retry))
                    continue
                break
            except requests.RequestException as exc:
                # 无效 URL、重定向过多等：重试没有意义。
                raise SourceError(
                    f"请求失败：{type(exc).__name__}",
                    detail=redact_url(url),
                ) from exc
            except OSError as exc:
                last_error = f"网络错误：{type(exc).__name__}"
                log.warning("http %s %s attempt=%d/%d %s", method, safe_url, attempt, attempts, last_error)
                if attempt < attempts:
                    self._sleep(backoff_delay(attempt, self.retry))
                    continue
                break

            status = int(getattr(response, "status_code", 0) or 0)
            last_status = status
            if status in self.retry.retry_status:
                last_error = f"HTTP {status}"
                log.warning(
                    "http %s %s attempt=%d/%d status=%d", method, safe_url, attempt, attempts, status
                )
                if attempt < attempts:
                    delay = backoff_delay(attempt, self.retry)
                    retry_after = self._retry_after(response)
                    if retry_after is not None:
                        delay = min(retry_after, self.retry.max_delay)
                    self._sleep(delay)
                    continue
                break
            if status >= 400:
                # 4xx 多为参数/权限问题，重试无意义，也不应算作上游故障。
                raise SourceError(f"上游返回 HTTP {status}", detail=redact_url(url))
            self.breaker.success()
            log.debug("http %s %s status=%d", method, safe_url, status)
            return response

        self.breaker.failure()
        if last_status == 429:
            raise SourceRateLimited("上游限流（重试后仍失败）", detail=redact_url(url))
        raise SourceError(
            f"请求重试 {attempts} 次后仍失败：{last_error or '未知错误'}",
            detail=redact_url(url),
        )

    @staticmethod
    def _retry_after(response: Any) -> float | None:
        try:
            raw = (getattr(response, "headers", {}) or {}).get("Retry-After")
        except Exception:  # pragma: no cover - 防御假响应
            return None
        if not raw:
            return None
        try:
            return max(float(raw), 0.0)
        except (TypeError, ValueError):
            return None
