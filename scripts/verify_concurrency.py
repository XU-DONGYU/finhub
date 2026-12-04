#!/usr/bin/env python3
"""空库冷启动 + 4~8 路并发 ``/api/v1/backtest5m/run`` 验证脚本。

脚本只在**调用方**做 HTTP 编排，不 import ``finhub.backtest5m``、不写缓存：

1. 读取 ``GET /backtest5m/options`` 的已缓存标的；
2. 若 ``codes`` 为空，先串行调用一次 ``POST /backtest5m/ensure`` 预热至少 1 个
   标的；``ensure`` 返回非 2xx（含 503 ``DATA_UNAVAILABLE``）时以非 0 退出，
   不进入并发阶段；
3. 用 ``ThreadPoolExecutor`` 发起 4~8 路 ``POST /backtest5m/run``，复用
   :func:`finhub.utils.retry.post_with_backoff` 的 429/5xx/超时退避。

退出码：``0`` 全部成功；``1`` options/ensure 失败或参数错误；``2`` 至少一个
并发 ``/run`` 失败。所有 HTTP 交互都可注入 ``session``，便于离线单测。
"""
from __future__ import annotations

import argparse
import random
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

import requests

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:  # 允许从仓库根目录直接运行，无需先 pip install -e .
    sys.path.insert(0, str(SRC))

from finhub.utils.retry import MAX_ATTEMPTS, post_with_backoff  # noqa: E402

DEFAULT_BASE_URL = "http://127.0.0.1:8200/api/v1"
DEFAULT_ENSURE_CODE = "600000"
DEFAULT_TASKS = 6
DEFAULT_WORKERS = 4
DEFAULT_TIMEOUT = 600.0

#: ``/backtest5m/run`` 的合法 ``k`` 区间（见 docs/technical/API_SPEC.md）。
K_MIN = 0.05
K_MAX = 5.0
K_BASE = 0.5
K_STEP = 0.1
_K_VALUES = tuple(
    round(K_BASE + K_STEP * index, 2)
    for index in range(int(round((K_MAX - K_BASE) / K_STEP)) + 1)
)


class ConcurrencyError(RuntimeError):
    """options/ensure 前置失败或响应结构不符合契约。"""


@dataclass(frozen=True)
class CodeSelection:
    codes: tuple[str, ...]
    ensured: bool


@dataclass(frozen=True)
class RunResult:
    status_code: int
    ok: bool
    payload: Mapping[str, Any]


def _body(response: Any) -> dict[str, Any]:
    try:
        payload = response.json()
    except Exception as exc:  # noqa: BLE001 - 响应不是 JSON 时统一转成领域错误
        raise ConcurrencyError(f"响应不是合法 JSON：{exc}") from exc
    if not isinstance(payload, dict):
        raise ConcurrencyError("响应 JSON 顶层必须是对象")
    return payload


def _error_message(response: Any) -> str:
    try:
        payload = response.json()
    except Exception:  # noqa: BLE001
        return str(getattr(response, "text", "") or "")[:300]
    error = payload.get("error") if isinstance(payload, dict) else None
    if isinstance(error, dict):
        code = str(error.get("code") or "")
        message = str(error.get("message") or "")
        if code and message:
            return f"{code}: {message}"
        return message or code
    return str(error or "")


def _require_success(response: Any, step: str) -> dict[str, Any]:
    status = int(getattr(response, "status_code", 0) or 0)
    if not 200 <= status < 300:
        message = _error_message(response)
        suffix = f"：{message}" if message else ""
        raise ConcurrencyError(f"{step} 返回 HTTP {status}{suffix}")
    return _body(response)


def _data(payload: Mapping[str, Any]) -> dict[str, Any]:
    data = payload.get("data")
    return data if isinstance(data, dict) else {}


def load_codes(
    base_url: str,
    *,
    session: Any = requests,
    timeout: float = 15.0,
) -> list[str]:
    """读取 ``/backtest5m/options`` 中已达 ``min_bars_5m`` 的代码列表。"""
    response = session.get(f"{base_url}/backtest5m/options", timeout=timeout)
    payload = _require_success(response, "GET /backtest5m/options")
    raw = _data(payload).get("codes") or []
    codes: list[str] = []
    for item in raw:
        if isinstance(item, str):
            code = item.strip()
        elif isinstance(item, Mapping):
            code = str(item.get("code") or "").strip()
        else:
            code = ""
        if code:
            codes.append(code)
    return codes


def ensure_one(
    base_url: str,
    code: str,
    *,
    session: Any = requests,
    attempts: int = MAX_ATTEMPTS,
    timeout: float = DEFAULT_TIMEOUT,
    sleep: Callable[[float], None] | None = None,
    jitter: Callable[[], float] | None = None,
) -> str:
    """串行预热一个标的；非 2xx 抛 :class:`ConcurrencyError`。"""
    response = post_with_backoff(
        f"{base_url}/backtest5m/ensure",
        {"code": code},
        attempts=attempts,
        timeout=timeout,
        session=session,
        sleep=sleep,
        jitter=jitter,
    )
    payload = _require_success(response, f"POST /backtest5m/ensure({code})")
    ensured = str(_data(payload).get("code") or code)
    return ensured


def resolve_codes(
    base_url: str,
    *,
    ensure_code: str = DEFAULT_ENSURE_CODE,
    session: Any = requests,
    attempts: int = MAX_ATTEMPTS,
    timeout: float = DEFAULT_TIMEOUT,
    sleep: Callable[[float], None] | None = None,
    jitter: Callable[[], float] | None = None,
) -> CodeSelection:
    """读取缓存标的；空缓存时先 ``ensure`` 至少 1 个代码。"""
    codes = load_codes(base_url, session=session)
    if codes:
        return CodeSelection(codes=tuple(codes), ensured=False)
    ensured = ensure_one(
        base_url,
        ensure_code,
        session=session,
        attempts=attempts,
        timeout=timeout,
        sleep=sleep,
        jitter=jitter,
    )
    return CodeSelection(codes=(ensured,), ensured=True)


def _task_k(index: int) -> float:
    """返回循环使用的合法 ``k``，避免任务数增大后越界被 API 判 400。"""
    k = _K_VALUES[index % len(_K_VALUES)]
    if not K_MIN <= k <= K_MAX:  # pragma: no cover - 常量表自身已保证
        raise ConcurrencyError(f"生成的 k={k} 超出 /run 合法区间 {K_MIN}~{K_MAX}")
    return k


def build_tasks(codes: Sequence[str], task_count: int = DEFAULT_TASKS) -> list[dict[str, Any]]:
    """构造单次回测任务；同一代码可传不同 ``k`` 值，避免依赖多个缓存标的。"""
    if not codes:
        raise ConcurrencyError("没有可用于并发验证的缓存标的")
    if task_count < 1:
        raise ConcurrencyError("task_count 必须 >= 1")
    return [
        {
            "code": codes[index % len(codes)],
            "k": _task_k(index),
            "stop_loss_pct": 5.0,
        }
        for index in range(task_count)
    ]


def _failed_result(exc: Exception) -> RunResult:
    """把并发阶段异常收敛成单个失败结果，而不是误判为前置失败。"""
    return RunResult(
        status_code=0,
        ok=False,
        payload={
            "ok": False,
            "error": {"code": "REQUEST_FAILED", "message": str(exc)},
        },
    )


def run_concurrently(
    base_url: str,
    tasks: Sequence[Mapping[str, Any]],
    *,
    workers: int = DEFAULT_WORKERS,
    session: Any = requests,
    attempts: int = MAX_ATTEMPTS,
    timeout: float = DEFAULT_TIMEOUT,
    sleep: Callable[[float], None] | None = None,
    jitter: Callable[[], float] | None = None,
) -> list[RunResult]:
    """并发发起 ``/backtest5m/run``，返回每个任务的状态与响应体。"""
    if workers < 1:
        raise ConcurrencyError("workers 必须 >= 1")

    def submit(payload: Mapping[str, Any]) -> RunResult:
        try:
            response = post_with_backoff(
                f"{base_url}/backtest5m/run",
                dict(payload),
                attempts=attempts,
                timeout=timeout,
                session=session,
                sleep=sleep,
                jitter=jitter,
            )
            status = int(getattr(response, "status_code", 0) or 0)
            payload_obj = _body(response)
        except (requests.RequestException, ConcurrencyError) as exc:
            # 请求已经进入并发阶段；连接拒绝/超时/非法 JSON 应计入失败数，
            # 由 main 返回 2，而不是落到前置失败分支返回 1。
            return _failed_result(exc)
        return RunResult(
            status_code=status,
            ok=200 <= status < 300 and bool(payload_obj.get("ok")),
            payload=payload_obj,
        )

    results: list[RunResult] = []
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = [pool.submit(submit, task) for task in tasks]
        for future in as_completed(futures):
            try:
                results.append(future.result())
            except (requests.RequestException, ConcurrencyError) as exc:
                results.append(_failed_result(exc))
    return results


def _positive_int(value: str) -> int:
    try:
        parsed = int(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("必须是整数") from exc
    if parsed < 1:
        raise argparse.ArgumentTypeError("必须 >= 1")
    return parsed


def _attempts(value: str) -> int:
    parsed = _positive_int(value)
    if parsed > MAX_ATTEMPTS:
        raise argparse.ArgumentTypeError(f"最多 {MAX_ATTEMPTS} 次（含首次请求）")
    return parsed


def main(
    argv: Sequence[str] | None = None,
    *,
    session: Any | None = None,
    sleep: Callable[[float], None] | None = None,
    jitter: Callable[[], float] | None = None,
) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--base-url", default=DEFAULT_BASE_URL)
    parser.add_argument("--ensure-code", default=DEFAULT_ENSURE_CODE,
                        help="空缓存时先串行预热的代码（默认 600000）")
    parser.add_argument("--tasks", type=_positive_int, default=DEFAULT_TASKS,
                        help=f"并发任务数（默认 {DEFAULT_TASKS}）")
    parser.add_argument("--workers", type=_positive_int, default=DEFAULT_WORKERS,
                        help=f"并发度（默认 {DEFAULT_WORKERS}，单进程建议 4~8）")
    parser.add_argument("--attempts", type=_attempts, default=MAX_ATTEMPTS,
                        help=f"单个请求最多尝试次数（默认 {MAX_ATTEMPTS}）")
    parser.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT)
    args = parser.parse_args(argv)

    client = session or requests
    sleep_fn = sleep or time.sleep
    jitter_fn = jitter or (lambda: random.uniform(0.0, 0.5))

    try:
        selection = resolve_codes(
            args.base_url,
            ensure_code=args.ensure_code,
            session=client,
            attempts=args.attempts,
            timeout=args.timeout,
            sleep=sleep_fn,
            jitter=jitter_fn,
        )
        print(
            f"缓存标的 {len(selection.codes)} 个"
            + ("（空缓存，已先串行 ensure）" if selection.ensured else ""),
            file=sys.stderr,
        )
        results = run_concurrently(
            args.base_url,
            build_tasks(selection.codes, args.tasks),
            workers=args.workers,
            session=client,
            attempts=args.attempts,
            timeout=args.timeout,
            sleep=sleep_fn,
            jitter=jitter_fn,
        )
    except ConcurrencyError as exc:
        print(f"FAIL: {exc}", file=sys.stderr)
        return 1
    except requests.RequestException as exc:
        print(f"FAIL: 请求异常：{exc}", file=sys.stderr)
        return 1

    failed = [result for result in results if not result.ok]
    for result in results:
        detail = ""
        error = result.payload.get("error")
        if isinstance(error, Mapping):
            detail = f" {error.get('code', '')}: {error.get('message', '')}".rstrip()
        print(f"HTTP {result.status_code} ok={result.ok}{detail}")
    if failed:
        print(f"FAIL: {len(failed)}/{len(results)} 个并发请求失败", file=sys.stderr)
        return 2
    print(f"OK: {len(results)} 个并发请求全部成功")
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
