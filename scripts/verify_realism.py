#!/usr/bin/env python3
"""5 分钟回测「现实规则 + 计算自洽」硬断言脚本。

用途：在已启动服务、且本地 ``intraday.sqlite3`` 仿真实缓存可用的沙箱里，
分别对 A 股（默认 ``600000``）与 ETF（默认 ``510300``）执行一次
``POST /backtest5m/run``，核验：

- 资产类型、印花税、每边过户费、Tick、T+1、涨跌停阈值；
- ``total_fees >= 0``、交易笔数非负、``rounds <= min(buy_count, sell_count)``；
- 零成交时收益必须为 0；有成交时费用必须为正；
- 空代码请求必须返回 HTTP 400。

任何一条不满足都以非 0 退出，而不是只打印结果。该脚本只做 HTTP 调用，
不 import ``finhub.backtest5m``、不写缓存；可在虚拟用户 workflow 的沙箱中
直接运行，替代 ``curl | python -c 'print(...)' || true`` 式假绿断言。

用法::

    python scripts/verify_realism.py
    python scripts/verify_realism.py --base-url http://127.0.0.1:18200/api/v1

退出码：``0`` 全部通过；``1`` 任一硬断言失败；``2`` HTTP/JSON 契约错误。
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path
from typing import Any, Mapping

import requests

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:  # 允许从仓库根目录直接运行，无需先 pip install -e .
    sys.path.insert(0, str(SRC))

DEFAULT_BASE_URL = "http://127.0.0.1:8200/api/v1"
DEFAULT_STOCK = "600000"
DEFAULT_ETF = "510300"
DEFAULT_TIMEOUT = 120.0

EXPECTED_RULES: dict[str, dict[str, float | int | str]] = {
    "stock": {
        "asset": "stock",
        "stamp_tax_rate": 0.0005,
        "transfer_fee_pct": 0.001,
        "tick_size": 0.01,
        "t_plus": 1,
        "price_limit_pct": 9.9,
    },
    "etf": {
        "asset": "etf",
        "stamp_tax_rate": 0.0,
        "transfer_fee_pct": 0.0,
        "tick_size": 0.001,
        "t_plus": 1,
        "price_limit_pct": 9.9,
    },
}

REQUIRED_SUMMARY_KEYS = (
    "asset",
    "stamp_tax_rate",
    "transfer_fee_pct",
    "tick_size",
    "t_plus",
    "price_limit_pct",
    "total_fees",
    "return_pct",
    "max_drawdown_pct",
    "buy_count",
    "sell_count",
    "rounds",
    "skipped_buys",
    "limit_locked_bars",
)


class RealismError(AssertionError):
    """现实规则或响应契约不满足。"""


class ContractError(RealismError):
    """HTTP/JSON 契约错误（与业务断言失败区分退出码）。"""


def _body(response: Any) -> dict[str, Any]:
    try:
        payload = response.json()
    except Exception as exc:  # noqa: BLE001 - 非 JSON 统一转契约错误
        raise ContractError(f"响应不是合法 JSON：{exc}") from exc
    if not isinstance(payload, dict):
        raise ContractError("响应 JSON 顶层必须是对象")
    return payload


def _summary(payload: Mapping[str, Any]) -> dict[str, Any]:
    """兼容 ``{ok,data:{summary}}`` 与直接 ``{summary}`` 两种响应。"""
    candidates: list[Any] = [payload.get("summary")]
    data = payload.get("data")
    if isinstance(data, Mapping):
        candidates.append(data.get("summary"))
    for candidate in candidates:
        if isinstance(candidate, Mapping) and candidate:
            return dict(candidate)
    raise ContractError("响应缺少 summary 对象")


def _number(summary: Mapping[str, Any], key: str) -> float:
    if key not in summary:
        raise RealismError(f"summary 缺少字段 {key}")
    raw = summary[key]
    try:
        value = float(raw)
    except (TypeError, ValueError) as exc:
        raise RealismError(f"summary.{key} 不是数字：{raw!r}") from exc
    if not math.isfinite(value):
        raise RealismError(f"summary.{key} 不是有限数值：{raw!r}")
    return value


def verify_summary(summary: Mapping[str, Any], expected_asset: str) -> None:
    """对单个回测 summary 做硬断言；失败抛 :class:`RealismError`。"""
    expected = EXPECTED_RULES.get(expected_asset)
    if expected is None:
        raise RealismError(f"未知资产类型：{expected_asset}")
    missing = [key for key in REQUIRED_SUMMARY_KEYS if key not in summary]
    if missing:
        raise RealismError("summary 缺少现实规则字段：" + ", ".join(missing))

    errors: list[str] = []
    for key, wanted in expected.items():
        actual = summary[key]
        if isinstance(wanted, str):
            if actual != wanted:
                errors.append(f"{key}={actual!r}，期望 {wanted!r}")
        elif isinstance(wanted, int):
            if int(actual) != wanted:
                errors.append(f"{key}={actual!r}，期望 {wanted}")
        else:
            if not math.isclose(float(actual), float(wanted), rel_tol=0.0, abs_tol=1e-12):
                errors.append(f"{key}={actual!r}，期望 {wanted}")

    try:
        total_fees = _number(summary, "total_fees")
        return_pct = _number(summary, "return_pct")
        max_drawdown_pct = _number(summary, "max_drawdown_pct")
        buy_count = _number(summary, "buy_count")
        sell_count = _number(summary, "sell_count")
        rounds = _number(summary, "rounds")
        skipped_buys = _number(summary, "skipped_buys")
        limit_locked_bars = _number(summary, "limit_locked_bars")
    except RealismError as exc:
        errors.append(str(exc))
    else:
        if total_fees < 0:
            errors.append(f"total_fees={total_fees}，不能为负")
        if buy_count < 0 or sell_count < 0 or rounds < 0 or skipped_buys < 0:
            errors.append("buy_count/sell_count/rounds/skipped_buys 不能为负")
        if limit_locked_bars < 0:
            errors.append("limit_locked_bars 不能为负")
        if rounds > min(buy_count, sell_count):
            errors.append(
                f"rounds={rounds} > min(buy_count={buy_count}, sell_count={sell_count})"
            )
        if not 0.0 <= max_drawdown_pct <= 100.0:
            errors.append(f"max_drawdown_pct={max_drawdown_pct}，应在 0~100")
        if buy_count == 0 and sell_count == 0:
            if abs(return_pct) > 1e-12:
                errors.append(f"零成交时 return_pct={return_pct}，应为 0")
            if abs(total_fees) > 1e-12:
                errors.append(f"零成交时 total_fees={total_fees}，应为 0")
        elif total_fees <= 0:
            errors.append(f"有成交时 total_fees={total_fees}，应大于 0")

    if errors:
        raise RealismError("；".join(errors))


def _run_payload(code: str, *, k: float = 0.7) -> dict[str, Any]:
    return {
        "code": code,
        "k": k,
        "fee": 0.025,
        "min_fee": 5.0,
        "slippage_pct": 0.0,
        "price_limit_pct": None,
    }


def fetch_run(
    base_url: str,
    code: str,
    *,
    session: Any = requests,
    timeout: float = DEFAULT_TIMEOUT,
    k: float = 0.7,
) -> dict[str, Any]:
    """调用 ``POST /backtest5m/run`` 并返回解包后的 data/summary 载荷。"""
    response = session.post(
        f"{base_url.rstrip('/')}/backtest5m/run",
        json=_run_payload(code, k=k),
        timeout=timeout,
    )
    status = int(getattr(response, "status_code", 0) or 0)
    if not 200 <= status < 300:
        raise ContractError(f"POST /backtest5m/run({code}) 返回 HTTP {status}")
    payload = _body(response)
    data = payload.get("data")
    if isinstance(data, Mapping):
        return dict(data)
    return payload


def verify_empty_code(
    base_url: str,
    *,
    session: Any = requests,
    timeout: float = DEFAULT_TIMEOUT,
) -> None:
    """空代码是明确的 400 边界，不能被 5xx/200 静默吞掉。"""
    response = session.post(
        f"{base_url.rstrip('/')}/backtest5m/run",
        json={"code": ""},
        timeout=timeout,
    )
    status = int(getattr(response, "status_code", 0) or 0)
    if status != 400:
        raise ContractError(f"空代码请求返回 HTTP {status}，期望 400")


def verify_all(
    base_url: str,
    *,
    stock: str = DEFAULT_STOCK,
    etf: str = DEFAULT_ETF,
    session: Any = requests,
    timeout: float = DEFAULT_TIMEOUT,
) -> list[dict[str, Any]]:
    """依次核验 A 股、ETF 与空代码边界，返回两份 summary 供调用方打印。"""
    stock_summary = _summary(fetch_run(base_url, stock, session=session, timeout=timeout))
    verify_summary(stock_summary, "stock")
    etf_summary = _summary(fetch_run(base_url, etf, session=session, timeout=timeout))
    verify_summary(etf_summary, "etf")
    verify_empty_code(base_url, session=session, timeout=timeout)
    return [stock_summary, etf_summary]


def main(argv: list[str] | None = None, *, session: Any = requests) -> int:
    parser = argparse.ArgumentParser(description="5 分钟回测现实规则硬断言")
    parser.add_argument("--base-url", default=DEFAULT_BASE_URL)
    parser.add_argument("--stock", default=DEFAULT_STOCK)
    parser.add_argument("--etf", default=DEFAULT_ETF)
    parser.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT)
    args = parser.parse_args(argv)
    try:
        summaries = verify_all(
            args.base_url,
            stock=args.stock,
            etf=args.etf,
            session=session,
            timeout=args.timeout,
        )
    except ContractError as exc:
        print(f"[FAIL] 契约错误：{exc}", file=sys.stderr)
        return 2
    except RealismError as exc:
        print(f"[FAIL] 现实规则断言失败：{exc}", file=sys.stderr)
        return 1
    for summary in summaries:
        print(
            "[OK] "
            + json.dumps(
                {
                    key: summary.get(key)
                    for key in (
                        "code",
                        "asset",
                        "stamp_tax_rate",
                        "transfer_fee_pct",
                        "tick_size",
                        "t_plus",
                        "price_limit_pct",
                        "return_pct",
                        "annual_pct",
                        "max_drawdown_pct",
                        "total_fees",
                        "buy_count",
                        "sell_count",
                        "rounds",
                        "skipped_buys",
                        "limit_locked_bars",
                    )
                    if key in summary
                },
                ensure_ascii=False,
            )
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
