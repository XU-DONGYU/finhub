"""同步管线：拉取实时行情、补齐真实成交额、重算筛选、重建 ETF 追踪与龙虎榜。"""
from __future__ import annotations

import datetime as dt
import logging
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any, Sequence

from ..api.deps import get_registry
from ..db.connection import Database
from ..db.repositories import Repos, now_iso
from ..errors import SourceRateLimited
from . import market as market_service, screening, tracking

log = logging.getLogger(__name__)

_QUOTE_BATCH = 60
_FUYAO_BARS_BATCH = 10


def _fetch_quote_map(
    registry: Any,
    codes: Sequence[str],
    asset: str,
    *,
    workers: int = 8,
) -> tuple[dict[str, Any], int]:
    """分批并发拉取实时快照，按代码索引；单批失败不阻断其余批次。"""
    clean_codes = [str(c) for c in codes if str(c).strip()]
    if not clean_codes:
        return {}, 0
    chunks = [clean_codes[i : i + _QUOTE_BATCH] for i in range(0, len(clean_codes), _QUOTE_BATCH)]
    by_code: dict[str, Any] = {}
    failed_batches = 0

    def _fetch(batch: list[str]):
        return registry.quotes(batch, asset)

    with ThreadPoolExecutor(max_workers=max(1, int(workers))) as pool:
        futures = [pool.submit(_fetch, chunk) for chunk in chunks]
        for fut in as_completed(futures):
            try:
                quotes = fut.result() or []
            except Exception:  # noqa: BLE001
                failed_batches += 1
                continue
            for q in quotes:
                code = getattr(q, "code", None)
                if code:
                    by_code[str(code)] = q
    return by_code, failed_batches


def _quote_date(quote: Any) -> str:
    ts = str(getattr(quote, "ts", "") or "")
    return ts[:10] if len(ts) >= 10 else ""


def backfill_real_amounts(
    db: Database,
    repos: Repos,
    *,
    assets: tuple[str, ...] = ("stock", "etf"),
    lookback_days: int = 30,
    max_symbols: int = 600,
    workers: int = 2,
    registry: Any | None = None,
) -> dict[str, Any]:
    """利用 fuyao bars_batch 回补近 N 天内仍为估算成交额（tencent:est_amount）的日 K。"""
    reg = registry or get_registry()
    fuyao = getattr(reg, "sources", {}).get("fuyao")
    if fuyao is None or not getattr(fuyao, "enabled", False) or not callable(getattr(fuyao, "bars_batch", None)):
        return {"skipped": "fuyao disabled", "checked": 0, "upgraded_rows": 0}

    targets = repos.bar.list_est_amount_instruments(
        assets,
        lookback_days=lookback_days,
        limit=max_symbols,
    )
    if not targets:
        return {"checked": 0, "upgraded_rows": 0, "failed_batches": 0, "rate_limited": False}

    by_asset: dict[str, list[dict[str, Any]]] = {}
    for item in targets:
        by_asset.setdefault(str(item["asset"]), []).append(item)

    upgraded_rows = 0
    failed_batches = 0
    rate_limited = False
    newest_date: str | None = None
    max_workers = max(1, int(workers))

    for asset, group in by_asset.items():
        if rate_limited:
            break
        batches = [group[i : i + _FUYAO_BARS_BATCH] for i in range(0, len(group), _FUYAO_BARS_BATCH)]
        with ThreadPoolExecutor(max_workers=max_workers) as pool:
            for start in range(0, len(batches), max_workers):
                if rate_limited:
                    break
                wave = batches[start : start + max_workers]
                fut_map = {
                    pool.submit(
                        fuyao.bars_batch,
                        [str(it["code"]) for it in batch],
                        max(int(lookback_days), 1),
                        asset=asset,
                        adjust="qfq",
                    ): batch
                    for batch in wave
                }
                for fut in as_completed(fut_map):
                    batch = fut_map[fut]
                    by_code = {str(it["code"]): it for it in batch}
                    try:
                        bars_by_code = fut.result() or {}
                    except SourceRateLimited:
                        rate_limited = True
                        failed_batches += 1
                        continue
                    except Exception:  # noqa: BLE001
                        failed_batches += 1
                        continue
                    for code, bars in bars_by_code.items():
                        info = by_code.get(str(code))
                        if info is None or not bars:
                            continue
                        payload = []
                        for b in bars:
                            amt = getattr(b, "amount", None)
                            if amt is None or float(amt) <= 0:
                                continue
                            b_date = str(getattr(b, "date", "") or "")[:10]
                            if not b_date:
                                continue
                            if newest_date is None or b_date > newest_date:
                                newest_date = b_date
                            payload.append({
                                "date": b_date,
                                "open": b.open,
                                "high": b.high,
                                "low": b.low,
                                "close": b.close,
                                "volume": b.volume,
                                "amount": float(amt),
                                "source": getattr(b, "source", "") or "fuyao",
                            })
                        if payload:
                            upgraded_rows += repos.bar.upsert_prefer_real_many(
                                int(info["id"]),
                                payload,
                                adjust="qfq",
                                source="fuyao",
                            )

    if upgraded_rows > 0 and newest_date:
        try:
            repos.ops.set_source(
                "fuyao:bars:backfill",
                "浮摇真实成交额补齐",
                kind="market",
                data_date=newest_date,
                ok=True,
            )
        except Exception:  # noqa: BLE001
            pass

    return {
        "checked": len(targets),
        "upgraded_rows": upgraded_rows,
        "failed_batches": failed_batches,
        "rate_limited": rate_limited,
    }


def sync_live_bars(
    db: Database,
    repos: Repos,
    *,
    assets: tuple[str, ...] = ("stock", "etf", "cb", "us_etf"),
    days: int = 10,
    workers: int = 8,
    backfill_est_days: int = 30,
    backfill_max_symbols: int = 600,
) -> dict:
    """独立增量同步最近日 K 与真实成交额（不依赖旧系统数据库回填）。

    - 对 stock / etf / cb 先批量拉取实时快照，当日若已有真实成交额则优先写入（source 标为 `<src>:quote`）；
    - 拉取日 K 时若适配器自身返回真实成交额则原样保留，仅在历史无快照日才按 volume×close 估算（`tencent:est_amount`）；
    - `upsert_prefer_real_many` 保证估算行绝不覆盖已有真实成交额，并在末尾调用 `backfill_real_amounts` 补齐近 N 天遗留估算行。
    """
    registry = get_registry()
    out: dict[str, dict] = {}
    today = dt.date.today().isoformat()
    stock_quotes: dict[str, Any] | None = None

    for asset in assets:
        infos = repos.instrument.list_by_asset(asset)
        if not infos:
            continue
        adjust = "none" if asset == "cb" else "qfq"
        with db.read() as conn:
            latest_map = {
                int(r["instrument_id"]): r["d"]
                for r in conn.execute(
                    """SELECT instrument_id, MAX(date) AS d FROM bar_daily
                       WHERE adjust=? GROUP BY instrument_id""",
                    (adjust,),
                )
            }

        quote_map: dict[str, Any] = {}
        if asset in ("stock", "etf", "cb"):
            quote_map, _q_failed = _fetch_quote_map(
                registry,
                [str(it["code"]) for it in infos],
                asset,
                workers=workers,
            )
            if asset == "stock":
                stock_quotes = quote_map

        upgrade_rows: list[tuple[int, str, str, float, str]] = []
        if quote_map:
            for it in infos:
                iid = int(it["id"])
                q = quote_map.get(str(it["code"]))
                if q is None:
                    continue
                q_date = _quote_date(q)
                q_amt = getattr(q, "amount", None)
                if q_date and q_amt is not None and float(q_amt) > 0 and latest_map.get(iid) == q_date:
                    q_src = f"{getattr(q, 'source', '') or 'tencent'}:quote"
                    upgrade_rows.append((iid, q_date, adjust, float(q_amt), q_src))
        quote_upgraded = repos.bar.upgrade_est_amounts(upgrade_rows) if upgrade_rows else 0

        targets = [it for it in infos if (latest_map.get(int(it["id"])) or "") < today]
        ok = failed = skipped = inserted = 0

        def fetch(info: dict):
            try:
                bars = registry.bars(info["code"], days, asset=asset, adjust=adjust)
                return info, bars, None
            except Exception as exc:  # noqa: BLE001
                return info, [], exc

        with ThreadPoolExecutor(max_workers=max(1, int(workers))) as pool:
            futures = [pool.submit(fetch, info) for info in targets]
            for fut in as_completed(futures):
                info, bars, exc = fut.result()
                if exc is not None:
                    failed += 1
                    continue
                if not bars:
                    skipped += 1
                    continue
                q = quote_map.get(str(info["code"]))
                q_date = _quote_date(q) if q is not None else ""
                q_amt = getattr(q, "amount", None) if q is not None else None
                q_src = f"{getattr(q, 'source', '') or 'tencent'}:quote" if q is not None else ""

                payload = []
                for b in bars:
                    raw_amount = getattr(b, "amount", None)
                    bar_src = str(getattr(b, "source", "") or "tencent")
                    if raw_amount is not None and float(raw_amount) > 0:
                        amount = float(raw_amount)
                        row_source = bar_src
                    elif q is not None and q_date == b.date and q_amt is not None and float(q_amt) > 0:
                        amount = float(q_amt)
                        row_source = q_src
                    elif b.volume and b.close:
                        amount = round(float(b.volume) * float(b.close), 2)
                        row_source = "tencent:est_amount"
                    else:
                        amount = 0.0
                        row_source = bar_src
                    payload.append({
                        "date": b.date,
                        "open": b.open,
                        "high": b.high,
                        "low": b.low,
                        "close": b.close,
                        "volume": b.volume,
                        "amount": amount,
                        "source": row_source,
                    })
                inserted += repos.bar.upsert_prefer_real_many(
                    int(info["id"]),
                    payload,
                    adjust=adjust,
                    source="tencent:est_amount",
                )
                ok += 1

        out[asset] = {
            "total": len(infos),
            "fetched": ok,
            "failed": failed,
            "skipped": skipped,
            "rows": inserted,
            "quote_upgraded": quote_upgraded,
        }
        if inserted or quote_upgraded:
            try:
                with db.read() as conn:
                    newest = conn.execute(
                        """SELECT MAX(b.date) FROM bar_daily b JOIN instrument i
                           ON i.id=b.instrument_id WHERE i.asset=? AND b.adjust=?""",
                        (asset, adjust),
                    ).fetchone()[0]
                repos.ops.set_source(
                    f"tencent:bars:{asset}",
                    f"日K同步 {asset}",
                    kind="market",
                    data_date=newest,
                    ok=True,
                )
            except Exception:  # noqa: BLE001
                pass

    try:
        out["index_close"] = tracking.sync_index_closes_and_calendar(repos, days=30)
    except Exception as exc:  # noqa: BLE001
        out["index_close"] = {"error": str(exc)}
    if "stock" in assets:
        try:
            out["stock_caps"] = sync_stock_caps(db, repos, workers=workers, stock_quotes=stock_quotes)
        except Exception as exc:  # noqa: BLE001
            out["stock_caps"] = {"error": str(exc)}
    if backfill_est_days > 0 and any(a in ("stock", "etf") for a in assets):
        try:
            out["amount_backfill"] = backfill_real_amounts(
                db,
                repos,
                assets=tuple(a for a in assets if a in ("stock", "etf")),
                lookback_days=backfill_est_days,
                max_symbols=backfill_max_symbols,
                registry=registry,
            )
        except Exception as exc:  # noqa: BLE001
            out["amount_backfill"] = {"error": str(exc)}
    if (
        out.get("stock", {}).get("rows", 0) > 0
        or out.get("stock", {}).get("quote_upgraded", 0) > 0
        or (out.get("amount_backfill") or {}).get("upgraded_rows", 0) > 0
    ):
        market_service.invalidate_compare_cache()
    return out


def sync_stock_caps(
    db: Database,
    repos: Repos,
    *,
    workers: int = 8,
    stock_quotes: dict[str, Any] | None = None,
) -> dict:
    """批量拉取全市场活跃 A 股总市值与反推总股本，持久化到 stock_cap。"""
    stocks = repos.instrument.list_stocks_for_compare()
    if not stocks:
        return {"total": 0, "updated": 0, "failed_batches": 0}
    by_code = {str(it["code"]): int(it["id"]) for it in stocks}

    if stock_quotes is not None:
        quote_items = list(stock_quotes.values())
        failed_batches = 0
    else:
        registry = get_registry()
        fetched_map, failed_batches = _fetch_quote_map(
            registry,
            list(by_code.keys()),
            "stock",
            workers=workers,
        )
        quote_items = list(fetched_map.values())

    today = dt.date.today().isoformat()
    cap_rows: list[dict] = []
    for q in quote_items:
        mv = getattr(q, "total_mv", None)
        if mv is None or float(mv) <= 0.0:
            continue
        iid = by_code.get(str(q.code))
        if iid is None:
            continue
        price = getattr(q, "price", None)
        prev_close = getattr(q, "prev_close", None)
        ref_price = float(price) if (price and float(price) > 0.0) else (
            float(prev_close) if (prev_close and float(prev_close) > 0.0) else None
        )
        total_shares = (float(mv) / ref_price) if (ref_price and ref_price > 0.0) else None
        cap_rows.append({
            "instrument_id": iid,
            "total_shares": total_shares,
            "total_mv": float(mv),
            "float_mv": float(q.float_mv) if getattr(q, "float_mv", None) else None,
            "ref_price": ref_price,
            "as_of": today,
            "source": getattr(q, "source", "") or "tencent",
        })

    updated = repos.instrument.upsert_stock_caps(cap_rows)
    if updated > 0:
        market_service.invalidate_compare_cache()
    return {"total": len(stocks), "updated": updated, "failed_batches": failed_batches}


def sync_all(db: Database, repos: Repos, *, do_screen: bool = True, do_track: bool = True,
             do_dragon: bool = True) -> dict:
    out: dict = {}
    if do_screen:
        try:
            out["live_bars"] = sync_live_bars(db, repos)
            out["screen"] = screening.run_screen(repos, trigger="sync")
        except Exception as exc:  # noqa: BLE001
            out["screen"] = {"error": str(exc)}
    if do_track:
        try:
            out["track_data"] = tracking.sync_track_data(repos)
            out["overlap_weights"] = tracking.sync_overlap_weights(repos)
            out["track"] = tracking.rebuild_all(repos)
        except Exception as exc:  # noqa: BLE001
            out["track"] = {"error": str(exc)}
    if do_dragon:
        try:
            out["dragon"] = tracking.dragon_tiger_sync(repos)
        except Exception as exc:  # noqa: BLE001
            out["dragon"] = {"error": str(exc)}
    try:
        market_service.invalidate_compare_cache()
        market_service.compare_market_json_bytes(repos)
    except Exception:  # noqa: BLE001
        log.debug("warm compare cache skipped", exc_info=True)
    return out


def sync_universe(
    repos: Repos,
    *,
    assets: tuple[str, ...] = ("stock", "etf"),
    registry: Any | None = None,
) -> dict[str, Any]:
    """定期刷新 A 股与 ETF 标的目录，使新上市标的可进入后续增量同步。"""
    reg = registry or get_registry()
    out: dict[str, dict[str, Any]] = {}
    total_upserted = 0
    total_added = 0

    for asset in assets:
        existing_codes = {
            str(it["code"])
            for it in repos.instrument.list_by_asset(asset, active_only=False)
            if it.get("code")
        }
        try:
            items = reg.universe(asset) or []
        except Exception as exc:  # noqa: BLE001
            out[asset] = {"fetched": 0, "upserted": 0, "added": 0, "error": str(exc)}
            continue

        rows: list[dict[str, Any]] = []
        for item in items:
            code = str(getattr(item, "code", "") or "").strip()
            name = str(getattr(item, "name", "") or "").strip()
            if not code or not name:
                continue
            rows.append({
                "asset": asset,
                "code": code,
                "name": name,
                "exchange": getattr(item, "exchange", None),
                "market": getattr(item, "market", None),
                "listing_date": getattr(item, "listing_date", None),
                "sector": getattr(item, "sector", None),
                "is_st": bool(getattr(item, "is_st", False)),
                "is_active": True,
            })

        upserted = repos.instrument.upsert_many(rows) if rows else 0
        added = sum(1 for r in rows if r["code"] not in existing_codes)
        total_upserted += upserted
        total_added += added
        out[asset] = {"fetched": len(items), "upserted": upserted, "added": added}

    if total_upserted > 0:
        try:
            repos.ops.set_source(
                "fuyao:universe",
                "标的目录同步 (stock/etf)",
                kind="market",
                data_date=dt.date.today().isoformat(),
                ok=True,
            )
            repos.ops.set_meta("last_universe_sync", now_iso())
        except Exception:  # noqa: BLE001
            log.debug("record universe source status failed", exc_info=True)

    return {
        "ok": total_upserted > 0,
        "assets": out,
        "total_upserted": total_upserted,
        "total_added": total_added,
    }
