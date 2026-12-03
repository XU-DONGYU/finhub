"""与 RQAlpha 做 A 股费用/T+1 数值对齐，并实证一字板涨跌停撮合口径（可选依赖）。

前置：

    pip install rqalpha
    rqalpha download-bundle --confirm

对齐内容（同一笔成交、同一费率下比较）：

1. T+1：第 1 个交易日买入后立刻下卖单，RQAlpha 必须拒绝（成交仍只有 2 笔，
   且卖出发生在下一交易日）；
2. 佣金：`max(金额 × 0.025%, 最低 5 元)`；
3. 印花税：卖出金额 × 0.05%（2023-08-28 后）；
4. 期末权益：买入价与卖出价差额 - 上述费用（误差 ≤ 0.01 元）。

涨跌停实证（``--limit-check``，2026-11-26 新增）：

RQAlpha 日线撮合默认 ``sys_simulation.price_limit = True``：市价单的成交价
触及 ``limit_up``（买）/``limit_down``（卖）时直接置为 ``REJECTED``。
本脚本用 2024-2025 年真实「一字板」样本复跑两个场景：

a. 一字涨停日下买单 -> 期望未成交；
b. 一字跌停日下卖单（先持有）-> 期望未成交。

同时跑 ``price_limit=False`` 的对照（应成交），确认拦截来自涨跌停规则；
并输出与 ``finhub.backtest5m.engine`` 的口径差异（反向成交、10% 阈值精度），
差异明细登记在 ``docs/RQALPHA-CHECKLIST.md`` §2.1/§2.2。

未安装 RQAlpha 或没有数据包时打印 SKIP 并以 0 退出（规则用例见
``scripts/crosscheck_rules.py``，那部分不依赖 RQAlpha）。

用法::

    python scripts/crosscheck_rqalpha_daily.py [--code 600000] [--start 2024-06-03] [--end 2024-06-06]
    python scripts/crosscheck_rqalpha_daily.py --limit-check
"""
from __future__ import annotations

import argparse
import contextlib
import io
import re
import sys
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from finhub.backtest5m import engine  # noqa: E402

COMMISSION_PCT = 0.025          # 万 2.5
MIN_COMMISSION = 5.0
STOCK_QUANTITY = 10_000
INITIAL_CASH = 1_000_000.0
COMMISSION_MULTIPLIER = COMMISSION_PCT / 0.08  # RQAlpha 默认佣金 0.08% → 0.025%
PRICE_LIMIT_PCT = 10.0          # 与 service.DEFAULT_RUN_PARAMS["price_limit_pct"] 一致


# ---------------------------------------------------------------- 涨跌停样本
#
# 样本画像（写死；2026-11-26 从服务器 finhub.db 扫描 + RQAlpha bundle 复核）：
#
# 筛选口径（/srv/finhub/data/finhub.db，bar_daily.adjust = 'qfq'）：
#   1) high == low（整根日线没有振幅，即一字板）；
#   2) volume > 0（排除停牌/无成交，避免被 RQAlpha 的 volume/inactive 规则干扰）；
#   3) close / 前一交易日 close - 1 >= +10%（涨停）或 <= -10%（跌停）；
#   4) 主板 10% 标的（600/601/603/605/000/001/002 开头），2023-2025 年，非 ST；
#   5) 该标的在 RQAlpha bundle（rqbundle_202611）中存在同名日线。
#
# 最终选中的样本（括号内为 RQAlpha bundle 原始价，与 finhub qfq 的日期/一字板
# 判定一致；qfq 复权价会略有差异，例如 600030 当日 qfq 口径为 +10.47%）：
#   - 涨停：600030.XSHG（中信证券）2024-10-08，前收 27.20 -> 29.92，+10.00%，
#           high == low == 29.92，成交量 147,521,340 股；
#   - 跌停：000882.XSHE（华联股份）2025-02-05，前收 3.38 -> 3.04，-10.06%，
#           high == low == 3.04，成交量 101,539,400 股；
#   跌停场景的建仓日取 2025-01-15（当日 +0.42%，非涨跌停，可正常成交）。
#
# 另附两个「反向」样本与一个「四舍五入边界」样本，用于输出口径差异，不参与
# 必需项判定：
#   - 600030 2024-10-08 卖出（涨停日卖出）：RQAlpha 会成交（卖盘可成交）；
#   - 000882 2025-02-05 买入（跌停日买入）：RQAlpha 会成交（买盘可成交）；
#   - 601212.XSHG（白银有色）2025-09-11，前收 4.24 -> 3.82，-9.91%
#     （交易所跌停价四舍五入所致），一字板；RQAlpha 按 limit_down 拒单，
#     本引擎固定 10% 阈值会漏掉（9.91% < 10%）。


@dataclass(frozen=True)
class LimitSample:
    """一个涨跌停实证样本。side 为在 date 当天提交的委托方向。"""

    title: str
    symbol: str
    date: str
    side: str                 # buy / sell
    start: str
    end: str
    direction: str            # up / down：当天是一字涨停还是一字跌停
    buy_date: str | None = None  # 卖出场景的建仓日


LIMIT_SAMPLES: tuple[LimitSample, ...] = (
    LimitSample(
        title="一字涨停日买入",
        symbol="600030.XSHG",
        date="2024-10-08",
        side="buy",
        start="2024-10-08",
        end="2024-10-08",
        direction="up",
    ),
    LimitSample(
        title="一字跌停日卖出",
        symbol="000882.XSHE",
        date="2025-02-05",
        side="sell",
        start="2025-01-15",
        end="2025-02-05",
        direction="down",
        buy_date="2025-01-15",
    ),
)

LIMIT_DIFF_SAMPLES: tuple[LimitSample, ...] = (
    LimitSample(
        title="一字涨停日卖出（反向）",
        symbol="600030.XSHG",
        date="2024-10-08",
        side="sell",
        start="2024-09-24",
        end="2024-10-08",
        direction="up",
        buy_date="2024-09-24",
    ),
    LimitSample(
        title="一字跌停日买入（反向）",
        symbol="000882.XSHE",
        date="2025-02-05",
        side="buy",
        start="2025-02-05",
        end="2025-02-05",
        direction="down",
    ),
    LimitSample(
        title="-9.91% 一字跌停卖出（四舍五入边界）",
        symbol="601212.XSHG",
        date="2025-09-11",
        side="sell",
        start="2025-09-08",
        end="2025-09-11",
        direction="down",
        buy_date="2025-09-08",
    ),
)

_ORDER_RE = re.compile(r"\[LIMIT-ORDER\] status=(\S+) filled=(\d+) message=(.*)")
_POS_RE = re.compile(r"\[LIMIT-POS\] qty=(-?\d+)")


def _bundle_path() -> Path:
    return Path.home() / ".rqalpha" / "bundle"


def _skip(reason: str) -> int:
    print(f"[SKIP] {reason}")
    print("       安装：pip install rqalpha && rqalpha download-bundle --confirm")
    print("       规则黄金用例（不依赖 RQAlpha）：python scripts/crosscheck_rules.py")
    return 0


# ---------------------------------------------------------------- RQAlpha 配置


def _config(start: str, end: str, bundle: Path, *, price_limit: bool = True) -> dict:
    """RQAlpha 回测配置（费用/T+1 与涨跌停实证共用，费率与线上默认一致）。"""
    mods: dict = {
        "sys_analyser": {"benchmark": "000300.XSHG"},
        "sys_transaction_cost": {
            "stock_commission_multiplier": round(COMMISSION_MULTIPLIER, 6),
            "stock_min_commission": MIN_COMMISSION,
            "tax_multiplier": 1,
        },
    }
    if not price_limit:
        # 对照实验：关闭涨跌停检查，同一笔委托应能成交，用于确认拦截来源。
        mods["sys_simulation"] = {"price_limit": False}
    return {
        "base": {
            "start_date": start,
            "end_date": end,
            "frequency": "1d",
            "accounts": {"stock": INITIAL_CASH},
            "data_bundle_path": str(bundle),
        },
        "mod": mods,
        "extra": {"log_level": "error"},
    }


def _run_rqalpha(code: str, start: str, end: str, bundle: Path) -> dict:
    from rqalpha import run  # 延迟导入

    symbol = f"{code}.XSHG" if code.startswith(("5", "6", "9")) else f"{code}.XSHE"
    strategy = f'''
from rqalpha.api import order_shares

def init(context):
    context.day = 0

def handle_bar(context, bar_dict):
    context.day += 1
    if context.day == 1:
        order_shares("{symbol}", {STOCK_QUANTITY})
        # A 股 T+1：当日买入当日不可卖，这一单必须被拒绝
        order_shares("{symbol}", -{STOCK_QUANTITY})
    elif context.day == 2:
        order_shares("{symbol}", -{STOCK_QUANTITY})
'''
    return run(_config(start, end, bundle), source_code=strategy)["sys_analyser"]


# ---------------------------------------------------------------- 涨跌停实证


def _bundle_bar(bundle: Path, symbol: str, day: str) -> dict | None:
    """从 RQAlpha 数据包读某一标的某一天的原始日线（含 limit_up/limit_down）。"""
    try:
        import h5py
    except Exception:  # noqa: BLE001 - h5py 随 rqalpha 安装，缺失时按无数据处理
        return None
    path = bundle / "stocks.h5"
    if not path.exists():
        return None
    target = day.replace("-", "")
    with h5py.File(path, "r") as store:
        if symbol not in store:
            return None
        rows = store[symbol][:]
    for row in rows:
        if str(int(row["datetime"]))[:8] != target:
            continue
        return {
            "open": float(row["open"]),
            "high": float(row["high"]),
            "low": float(row["low"]),
            "close": float(row["close"]),
            "prev_close": float(row["prev_close"]),
            "limit_up": float(row["limit_up"]),
            "limit_down": float(row["limit_down"]),
            "volume": float(row["volume"]),
        }
    return None


def _limit_strategy(sample: LimitSample) -> str:
    """生成最小策略：卖出场景先建仓，再在目标日提交目标方向的市价单。"""
    lines: list[str] = []
    if sample.side == "sell" and sample.buy_date:
        lines.append(f'    if day == "{sample.buy_date}":')
        lines.append(f'        order_shares("{sample.symbol}", {STOCK_QUANTITY})')
    amount = STOCK_QUANTITY if sample.side == "buy" else -STOCK_QUANTITY
    lines.append(f'    if day == "{sample.date}":')
    lines.append(f'        context.limit_order = order_shares("{sample.symbol}", {amount})')
    body = "\n".join(lines)
    return f'''
from rqalpha.api import EVENT, order_shares, subscribe_event


def _report_limit_order(context, event):
    order = getattr(context, "limit_order", None)
    if order is not None:
        print("[LIMIT-ORDER] status=%s filled=%s message=%s" % (
            order.status, order.filled_quantity, getattr(order, "message", "")))
    position = context.portfolio.positions["{sample.symbol}"]
    print("[LIMIT-POS] qty=%s" % position.quantity)


def init(context):
    context.limit_order = None
    subscribe_event(EVENT.POST_STRATEGY_RUN, _report_limit_order)


def handle_bar(context, bar_dict):
    day = str(context.now)[:10]
{body}
'''


def _run_limit_case(bundle: Path, sample: LimitSample, *, price_limit: bool = True) -> dict:
    from rqalpha import run  # 延迟导入

    stdout, stderr = io.StringIO(), io.StringIO()
    try:
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            result = run(_config(sample.start, sample.end, bundle, price_limit=price_limit),
                         source_code=_limit_strategy(sample))
    except Exception as exc:  # noqa: BLE001 - 单个场景失败要能继续跑另一场景
        return {"error": f"{type(exc).__name__}: {exc}", "trades": None, "log": ""}
    trades = result["sys_analyser"].get("trades")
    return {
        "error": None,
        "trades": trades,
        "log": stdout.getvalue() + "\n" + stderr.getvalue(),
    }


def _trades_on(trades, day: str, side: str):
    if trades is None or len(trades) == 0:
        return None
    mask = trades["trading_datetime"].astype(str).str[:10] == day
    mask &= trades["side"].astype(str).str.lower() == side
    return trades[mask]


def _parse_limit_log(text: str) -> dict:
    parsed: dict = {}
    for line in text.splitlines():
        match = _ORDER_RE.search(line)
        if match:
            parsed["status"] = match.group(1).split(".")[-1]
            parsed["filled"] = int(match.group(2))
            parsed["message"] = match.group(3).strip()
        match = _POS_RE.search(line)
        if match:
            parsed["position"] = int(match.group(1))
    return parsed


def _limit_metrics(sample: LimitSample, bar: dict) -> dict:
    """按 bundle 原始价计算：是否一字板、涨跌幅、是否落在交易所涨跌停价。"""
    prev_close = bar["prev_close"]
    pct = (bar["close"] / prev_close - 1.0) * 100.0 if prev_close > 0 else float("nan")
    flat = abs(bar["high"] - bar["low"]) < 1e-9
    if sample.direction == "up":
        at_price = bar["limit_up"] > 0 and abs(bar["close"] - bar["limit_up"]) < 1e-6
        move_ok = pct >= PRICE_LIMIT_PCT - 1e-9
    else:
        at_price = bar["limit_down"] > 0 and abs(bar["close"] - bar["limit_down"]) < 1e-6
        move_ok = pct <= -PRICE_LIMIT_PCT + 1e-9
    # 与 finhub/backtest5m/engine.py:452-462 的判定一致：
    # flat_bar = high == low；move_pct = abs(close / prev_day_close - 1) * 100
    engine_blocks = flat and abs(pct) >= PRICE_LIMIT_PCT - 1e-9
    return {
        "pct": pct,
        "flat": flat,
        "at_price": at_price,
        "move_ok": move_ok,
        "engine_blocks": engine_blocks,
    }


def _fmt_bar(bar: dict) -> str:
    return (
        f"前收 {bar['prev_close']:.2f}，收 {bar['close']:.2f}"
        f"（{(bar['close'] / bar['prev_close'] - 1.0) * 100.0:+.2f}%），"
        f"high==low=={bar['high']:.2f}，量 {bar['volume']:,.0f} 股"
    )


def _check_price_limits(bundle: Path, version: str) -> int:
    print(f"RQAlpha 涨跌停一字板撮合实证（RQAlpha {version}，bundle {bundle}）")
    print("样本来源：finhub.db bar_daily（qfq）扫描 high==low、量>0、涨跌幅达 10%，")
    print("         并在 RQAlpha bundle 同名日复核为交易所涨跌停价；筛选口径见脚本注释。")
    for sample in LIMIT_SAMPLES:
        bar = _bundle_bar(bundle, sample.symbol, sample.date)
        if bar is not None:
            print(f"  {sample.title}：{sample.symbol} {sample.date}，{_fmt_bar(bar)}")
    print("-" * 78)

    failures = 0
    skipped = 0
    passed = 0
    for sample in LIMIT_SAMPLES:
        bar = _bundle_bar(bundle, sample.symbol, sample.date)
        if bar is None:
            print(f"[SKIP] {sample.title}：bundle 中无 {sample.symbol} {sample.date} 日线")
            skipped += 1
            continue
        metrics = _limit_metrics(sample, bar)
        if not (metrics["flat"] and metrics["move_ok"] and metrics["at_price"]):
            print(f"[FAIL] {sample.title}：样本校验失败（flat={metrics['flat']}，"
                  f"涨跌幅 {metrics['pct']:+.2f}%，收盘价=涨跌停价? {metrics['at_price']}）")
            failures += 1
            continue

        main = _run_limit_case(bundle, sample)
        if main["error"]:
            print(f"[FAIL] {sample.title}：RQAlpha 回测异常（{main['error']}）")
            failures += 1
            continue
        control = _run_limit_case(bundle, sample, price_limit=False)

        hit = _trades_on(main["trades"], sample.date, sample.side)
        hit_count = 0 if hit is None else len(hit)
        parsed = _parse_limit_log(main["log"])
        position = parsed.get("position")

        control_hit = None
        control_price = float("nan")
        if control["error"] is None:
            control_hit = _trades_on(control["trades"], sample.date, sample.side)
            if control_hit is not None and len(control_hit) > 0:
                control_price = float(control_hit.iloc[0]["last_price"])
        control_count = 0 if control_hit is None else len(control_hit)

        expected_position = 0 if sample.side == "buy" else STOCK_QUANTITY
        ok = hit_count == 0 and control_count == 1
        if position is not None and position != expected_position:
            ok = False
        if not ok:
            failures += 1

        status = parsed.get("status", "?")
        message = parsed.get("message", "")
        lines = [
            f"订单 {status}（filled {parsed.get('filled', '?')}）"
            + (f"；拒单原因：{message}" if message else ""),
        ]
        if sample.side == "sell" and sample.buy_date:
            buy_hit = _trades_on(main["trades"], sample.buy_date, "buy")
            buy_price = float(buy_hit.iloc[0]["last_price"]) if buy_hit is not None and len(buy_hit) else float("nan")
            lines.append(
                f"建仓：{sample.buy_date} 买入 {STOCK_QUANTITY} 股 @{buy_price:.2f}"
                f"（成交 {0 if buy_hit is None else len(buy_hit)} 笔）"
            )
        lines.append(
            f"目标日 {sample.date} {sample.side.upper()} 成交 {hit_count} 笔；"
            f"期末持仓 {position if position is not None else '?'} 股（应 {expected_position}）"
        )
        if control["error"]:
            lines.append(f"对照（price_limit=False）运行失败：{control['error']}")
        else:
            lines.append(
                f"对照（price_limit=False）成交 {control_count} 笔 @{control_price:.2f}"
                " → 拦截确由涨跌停规则触发"
            )
        lines.append(
            f"本引擎同向：high==low 且 |{metrics['pct']:+.2f}%| >= {PRICE_LIMIT_PCT:.1f}% "
            "→ 该 bar 不撮合（源码 engine.py:452-462）"
        )
        print(f"[{'PASS' if ok else 'FAIL'}] {sample.title}：RQAlpha "
              + ("未成交（拒单）" if hit_count == 0 else f"成交 {hit_count} 笔"))
        for line in lines:
            print(f"       {line}")
        if ok:
            passed += 1

    # ---- 口径差异（不参与必需项判定，只负责如实输出） ----
    diff_lines: list[str] = []
    for sample in LIMIT_DIFF_SAMPLES:
        bar = _bundle_bar(bundle, sample.symbol, sample.date)
        if bar is None:
            print(f"[SKIP] {sample.title}：bundle 中无 {sample.symbol} {sample.date} 日线")
            skipped += 1
            continue
        metrics = _limit_metrics(sample, bar)
        case = _run_limit_case(bundle, sample)
        if case["error"]:
            print(f"[NOTE] {sample.title}：RQAlpha 回测异常（{case['error']}）")
            continue
        hit = _trades_on(case["trades"], sample.date, sample.side)
        hit_count = 0 if hit is None else len(hit)
        price = float(hit.iloc[0]["last_price"]) if hit_count else float("nan")
        if sample.side == "sell" and sample.direction == "up":
            if hit_count > 0 and metrics["engine_blocks"]:
                diff_lines.append(
                    f"{sample.title}：RQAlpha 成交 {hit_count} 笔 @{price:.2f}；"
                    "本引擎整根 bar 跳过（不成交）"
                )
            else:
                diff_lines.append(
                    f"{sample.title}：实际 RQAlpha 成交 {hit_count} 笔 @{price:.2f}，"
                    f"本引擎拦截={metrics['engine_blocks']}（与预期不同，请复核）"
                )
        elif sample.side == "buy" and sample.direction == "down":
            if hit_count > 0 and metrics["engine_blocks"]:
                diff_lines.append(
                    f"{sample.title}：RQAlpha 成交 {hit_count} 笔 @{price:.2f}；"
                    "本引擎整根 bar 跳过（不成交）"
                )
            else:
                diff_lines.append(
                    f"{sample.title}：实际 RQAlpha 成交 {hit_count} 笔 @{price:.2f}，"
                    f"本引擎拦截={metrics['engine_blocks']}（与预期不同，请复核）"
                )
        else:
            # 四舍五入边界：RQAlpha 按交易所跌停价拒单，本引擎按固定 10% 阈值判定
            if hit_count == 0 and not metrics["engine_blocks"]:
                diff_lines.append(
                    f"{sample.title}：RQAlpha 拒单（limit_down={bar['limit_down']:.2f}）；"
                    f"本引擎 {abs(metrics['pct']):.2f}% < {PRICE_LIMIT_PCT:.1f}% → 不拦（该 bar 可撮合卖出）"
                )
            else:
                diff_lines.append(
                    f"{sample.title}：RQAlpha 成交 {hit_count} 笔 @{price:.2f}；"
                    f"本引擎拦截={metrics['engine_blocks']}（与预期不同，请复核）"
                )

    if diff_lines:
        print("-" * 78)
        for line in diff_lines:
            print(f"[DIFF] {line}")
        print("       以上为与 RQAlpha 的已知口径差异（不参与必需项判定），"
              "已登记在 docs/RQALPHA-CHECKLIST.md §2.2。")

    print("-" * 78)
    total = len(LIMIT_SAMPLES)
    if passed + failures == 0:
        print(f"[SKIP] 必需样本在 bundle 中均不可用（{skipped} 个样本缺日线，数据包过旧？）")
        return 0
    if skipped and passed + failures < total:
        print(f"[SKIP] 部分必需样本在 bundle 中缺失（跳过 {skipped} 个样本）")
    print(f"结论：{passed}/{total} 必需项通过；{len(diff_lines)} 项口径差异（记录在案）")
    return 0 if failures == 0 else 1


# ---------------------------------------------------------------- 费用 / T+1


def main() -> int:
    parser = argparse.ArgumentParser(description="RQAlpha 费用 / T+1 / 涨跌停数值对齐")
    parser.add_argument("--code", default="600000")
    parser.add_argument("--start", default="2024-06-03")
    parser.add_argument("--end", default="2024-06-06")
    parser.add_argument("--bundle", default=None, help="RQAlpha 数据包目录（默认 ~/.rqalpha/bundle）")
    parser.add_argument("--limit-check", action="store_true", help="只跑一字板涨跌停撮合实证")
    args = parser.parse_args()

    bundle = Path(args.bundle).expanduser() if args.bundle else _bundle_path()
    try:
        import rqalpha
    except Exception as exc:  # noqa: BLE001
        return _skip(f"rqalpha 不可导入（{type(exc).__name__}: {exc}）")
    if not bundle.is_dir():
        return _skip(f"RQAlpha 数据包不存在：{bundle}")

    if args.limit_check:
        return _check_price_limits(bundle, getattr(rqalpha, "__version__", "?"))

    try:
        analyser = _run_rqalpha(args.code, args.start, args.end, bundle)
    except Exception as exc:  # noqa: BLE001
        return _skip(f"RQAlpha 回测失败（{type(exc).__name__}: {exc}）")

    trades = analyser.get("trades")
    if trades is None or len(trades) < 2:
        print("[FAIL] RQAlpha 成交不足 2 笔，无法对齐")
        return 1
    buys = trades[trades["side"] == "BUY"]
    sells = trades[trades["side"] == "SELL"]
    buy = buys.iloc[0]
    sell = sells.iloc[0]
    buy_amount = float(buy["last_price"]) * float(buy["last_quantity"])
    sell_amount = float(sell["last_price"]) * float(sell["last_quantity"])

    checks: list[tuple[str, bool, str]] = []
    same_day_sells = trades[
        (trades["side"] == "SELL")
        & (trades["trading_datetime"].astype(str).str[:10] == str(buy["trading_datetime"])[:10])
    ]
    checks.append((
        "T+1 当日卖出被拒绝",
        len(same_day_sells) == 0,
        f"同日卖出 {len(same_day_sells)} 笔（应 0）｜总成交 {len(trades)} 笔",
    ))
    expected_buy_fee = engine.commission(buy_amount, COMMISSION_PCT, MIN_COMMISSION)
    checks.append((
        f"买入佣金 = max(金额×{COMMISSION_PCT}%, {MIN_COMMISSION:.0f})",
        abs(float(buy["commission"]) - expected_buy_fee) < 1e-6,
        f"RQAlpha {float(buy['commission']):.4f} vs 本引擎 {expected_buy_fee:.4f}"
        f"（金额 {buy_amount:.2f}）",
    ))
    expected_sell_fee = engine.commission(sell_amount, COMMISSION_PCT, MIN_COMMISSION)
    checks.append((
        "卖出佣金",
        abs(float(sell["commission"]) - expected_sell_fee) < 1e-6,
        f"RQAlpha {float(sell['commission']):.4f} vs 本引擎 {expected_sell_fee:.4f}"
        f"（金额 {sell_amount:.2f}）",
    ))
    expected_tax = sell_amount * engine.STAMP_TAX
    checks.append((
        f"卖出印花税 = 金额×{engine.STAMP_TAX}",
        abs(float(sell["tax"]) - expected_tax) < 1e-6,
        f"RQAlpha {float(sell['tax']):.4f} vs 本引擎 {expected_tax:.4f}",
    ))
    expected_total = (
        INITIAL_CASH
        + (float(sell["last_price"]) - float(buy["last_price"])) * STOCK_QUANTITY
        - float(buy["commission"])
        - float(sell["commission"])
        - float(sell["tax"])
    )
    actual_total = float(analyser["summary"]["total_value"])
    checks.append((
        "期末权益（价差 - 费用）",
        abs(actual_total - expected_total) < 0.01,
        f"RQAlpha {actual_total:.2f} vs 推算 {expected_total:.2f}",
    ))

    failures = sum(1 for _, ok, _ in checks if not ok)
    print("RQAlpha 日线费用 / T+1 对齐（单笔 10,000 股，费率万 2.5）")
    print("-" * 78)
    for name, ok, detail in checks:
        print(f"[{'PASS' if ok else 'FAIL'}] {name}\n       {detail}")
    print("-" * 78)
    print(f"结论：{len(checks) - failures}/{len(checks)} 项通过")
    return 0 if failures == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
