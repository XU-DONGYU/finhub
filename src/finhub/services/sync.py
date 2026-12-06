"""同步管线：拉取实时行情、重算筛选、重建 ETF 追踪与龙虎榜。"""
from __future__ import annotations

import datetime as dt
import logging
from concurrent.futures import ThreadPoolExecutor, as_completed

from ..api.deps import get_registry
from ..db.connection import Database
from ..db.repositories import Repos
from . import market as market_service, screening, tracking

log = logging.getLogger(__name__)


def sync_live_bars(db: Database, repos: Repos, *,
                   assets: tuple[str, ...] = ("stock", "etf", "cb", "us_etf"),
                   days: int = 10, workers: int = 8) -> dict:
    """用腾讯行情补齐 ETF / 可转债 / 美股 ETF 的最近日 K。

    旧 screener 对这三类资产的日 K 偶有滞后；腾讯日 K 不带成交额，
    新交易日按 volume×close 估算 amount（仅用于流动性排序，并在 source 标注 est）。
    """
    registry = get_registry()
    out: dict[str, dict] = {}
    today = dt.date.today().isoformat()
    for asset in assets:
        infos = repos.instrument.list_by_asset(asset)
        if not infos:
            continue
        with db.read() as conn:
            latest_map = {int(r["instrument_id"]): r["d"]
                          for r in conn.execute(
                              """SELECT instrument_id, MAX(date) AS d FROM bar_daily
                                 WHERE adjust=? GROUP BY instrument_id""",
                              ("none" if asset == "cb" else "qfq",))}
        targets = [it for it in infos if (latest_map.get(int(it["id"])) or "") < today]
        adjust = "none" if asset == "cb" else "qfq"
        ok = failed = skipped = inserted = 0

        def fetch(info: dict):
            try:
                bars = registry.bars(info["code"], days, asset=asset, adjust=adjust)
                return info, bars, None
            except Exception as exc:  # noqa: BLE001
                return info, [], exc

        with ThreadPoolExecutor(max_workers=workers) as pool:
            futures = [pool.submit(fetch, info) for info in targets]
            for fut in as_completed(futures):
                info, bars, exc = fut.result()
                if exc is not None:
                    failed += 1
                    continue
                if not bars:
                    skipped += 1
                    continue
                payload = []
                for b in bars:
                    amount = b.amount
                    if not amount and b.volume and b.close:
                        amount = round(b.volume * b.close, 2)  # 估算成交额
                    payload.append({"date": b.date, "open": b.open, "high": b.high,
                                    "low": b.low, "close": b.close,
                                    "volume": b.volume, "amount": amount})
                inserted += repos.bar.insert_ignore_many(int(info["id"]), payload,
                                                         adjust=adjust,
                                                         source=f"tencent:est_amount")
                ok += 1
        out[asset] = {"total": len(infos), "fetched": ok, "failed": failed,
                      "skipped": skipped, "rows": inserted}
        if inserted:
            try:
                with db.read() as conn:
                    newest = conn.execute(
                        """SELECT MAX(b.date) FROM bar_daily b JOIN instrument i
                           ON i.id=b.instrument_id WHERE i.asset=? AND b.adjust=?""",
                        (asset, adjust)).fetchone()[0]
                repos.ops.set_source(f"tencent:bars:{asset}", f"腾讯日K {asset}",
                                     kind="market", data_date=newest, ok=True)
            except Exception:  # noqa: BLE001
                pass
    try:
        out["index_close"] = tracking.sync_index_closes_and_calendar(repos, days=30)
    except Exception as exc:  # noqa: BLE001
        out["index_close"] = {"error": str(exc)}
    if "stock" in assets:
        try:
            out["stock_caps"] = sync_stock_caps(db, repos, workers=workers)
        except Exception as exc:  # noqa: BLE001
            out["stock_caps"] = {"error": str(exc)}
    if out.get("stock", {}).get("rows", 0) > 0:
        market_service.invalidate_compare_cache()
    return out


def sync_stock_caps(db: Database, repos: Repos, *, workers: int = 8) -> dict:
    """批量拉取全市场活跃 A 股总市值与反推总股本，持久化到 stock_cap。"""
    stocks = repos.instrument.list_stocks_for_compare()
    if not stocks:
        return {"total": 0, "updated": 0, "failed_batches": 0}
    by_code = {str(it["code"]): int(it["id"]) for it in stocks}
    codes = list(by_code.keys())
    chunks = [codes[i : i + 60] for i in range(0, len(codes), 60)]

    registry = get_registry()
    today = dt.date.today().isoformat()
    cap_rows: list[dict] = []
    failed_batches = 0

    def _fetch_chunk(batch: list[str]):
        return registry.quotes(batch, "stock")

    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = [pool.submit(_fetch_chunk, chunk) for chunk in chunks]
        for fut in as_completed(futures):
            try:
                quotes = fut.result()
            except Exception:  # noqa: BLE001
                failed_batches += 1
                continue
            for q in quotes:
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
