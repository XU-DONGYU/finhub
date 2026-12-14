from __future__ import annotations

import re
import sqlite3
import socket
import threading
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Protocol

import requests

from ..config import get_settings
from ..parsing.symbols import infer_asset, normalize_code

TENCENT_MKLINE = "https://ifzq.gtimg.cn/appstock/app/kline/mkline"
EASTMONEY_KLINE = "https://push2his.eastmoney.com/api/qt/stock/kline/get"
EASTMONEY_HEADERS = {
    "User-Agent": "Mozilla/5.0",
    "Referer": "https://quote.eastmoney.com/",
}
BAOSTOCK_SOCKET_TIMEOUT = 30


class NoDataError(RuntimeError):
    """Raised when no intraday or daily bars are available."""


class IntradayDataProvider(Protocol):
    def get_bars(
        self, code: str, frequency: str, start_date: str, end_date: str
    ) -> list[dict]: ...


def normalize_baostock_code(code: str) -> str:
    digits, exchange = normalize_code(code, infer_asset(code))
    if exchange not in {"SH", "SZ"}:
        raise ValueError(f"BaoStock 当前只支持沪深证券，收到：{code}")
    return f"{exchange.lower()}.{digits}"


def _normalize_timestamp(raw: str, trading_day: str) -> str:
    value = (raw or "").strip()
    if len(value) >= 14 and value[:14].isdigit():
        parsed = datetime.strptime(value[:14], "%Y%m%d%H%M%S")
        return parsed.strftime("%Y-%m-%d %H:%M:%S")
    if len(value) >= 10 and value[4] == "-" and value[7] == "-":
        return value[:19]
    return f"{trading_day} 00:00:00"


class _BaoStockSession:
    def __init__(self) -> None:
        self._bs: Any = None
        self._prev_timeout: float | None = None
        self._timeout_changed = False

    def __enter__(self) -> Any:
        try:
            import baostock as bs
        except ImportError as exc:
            raise RuntimeError(
                "baostock 未安装，请先安装项目依赖后再使用 5 分钟数据"
            ) from exc
        # BaoStock 底层使用裸 socket；仅在会话期间临时设置超时并在退出时恢复。
        self._prev_timeout = socket.getdefaulttimeout()
        socket.setdefaulttimeout(BAOSTOCK_SOCKET_TIMEOUT)
        self._timeout_changed = True
        try:
            result = bs.login()
            if result.error_code != "0":
                raise RuntimeError(f"BaoStock 登录失败：{result.error_msg}")
        except Exception:
            socket.setdefaulttimeout(self._prev_timeout)
            self._timeout_changed = False
            raise
        self._bs = bs
        return bs

    def __exit__(self, exc_type: object, exc: object, tb: object) -> None:
        try:
            if self._bs is not None:
                self._bs.logout()
        finally:
            if self._timeout_changed:
                socket.setdefaulttimeout(self._prev_timeout)
                self._timeout_changed = False


_LOGIN_LOCK = threading.Lock()


def _date_chunks(start_date: str, end_date: str, days: int = 365) -> list[tuple[str, str]]:
    """把长区间切成小段，规避 BaoStock 5 分钟长区间偶发的重复/无尽流。"""
    try:
        start = date.fromisoformat(start_date)
        end = date.fromisoformat(end_date)
    except ValueError:
        return [(start_date, end_date)]
    if end < start:
        return []
    chunks: list[tuple[str, str]] = []
    cursor = start
    while cursor <= end:
        chunk_end = min(end, cursor + timedelta(days=days - 1))
        chunks.append((cursor.isoformat(), chunk_end.isoformat()))
        cursor = chunk_end + timedelta(days=1)
    return chunks


class BaoStockProvider:
    """BaoStock implementation for daily and 5-minute bars."""

    def _query_in_session(
        self,
        bs: Any,
        code: str,
        frequency: str,
        start_date: str,
        end_date: str,
        adjustflag: str,
    ) -> list[dict]:
        if frequency not in {"d", "5"}:
            raise ValueError(f"unsupported frequency: {frequency}")
        fields = (
            "date,code,open,high,low,close,volume,amount,adjustflag"
            if frequency == "d"
            else "date,time,code,open,high,low,close,volume,amount,adjustflag"
        )
        ranges = _date_chunks(start_date, end_date) if frequency == "5" else [(start_date, end_date)]
        rows: list[dict] = []
        seen: set[tuple[str, str]] = set()
        for chunk_start, chunk_end in ranges:
            result = bs.query_history_k_data_plus(
                code,
                fields,
                start_date=chunk_start,
                end_date=chunk_end,
                frequency=frequency,
                adjustflag=adjustflag,
            )
            if result.error_code != "0":
                raise RuntimeError(f"BaoStock 查询失败：{result.error_msg}")
            count = 0
            limit = 30_000 if frequency == "5" else 10_000
            while result.next():
                count += 1
                if count > limit:
                    # 某些标的/长区间 BaoStock 会返回重复无尽流；立即中止并让上层降级。
                    raise RuntimeError(
                        f"BaoStock {frequency} 数据异常（单段超过 {limit} 行），已中止")
                row = dict(zip(result.fields, result.get_row_data()))
                if frequency == "5":
                    key = (str(row.get("date") or ""), str(row.get("time") or ""))
                    if key in seen:
                        continue
                    seen.add(key)
                rows.append(row)
        return [bar for bar in (self._parse_row(row, frequency) for row in rows) if bar]

    def get_bars(
        self, code: str, frequency: str, start_date: str, end_date: str
    ) -> list[dict]:
        if frequency not in {"d", "5"}:
            raise ValueError(f"unsupported frequency: {frequency}")
        adjustflag = get_settings().baostock_adjustflag
        with _LOGIN_LOCK, _BaoStockSession() as bs:
            return self._query_in_session(
                bs, code, frequency, start_date, end_date, adjustflag
            )

    def get_bars_multi(
        self,
        code: str,
        queries: list[tuple[str, str, str]],
    ) -> dict[tuple[str, str, str], list[dict]]:
        """在单次 BaoStock 会话内批量查询多个 (frequency, start_date, end_date)。"""
        if not queries:
            return {}
        adjustflag = get_settings().baostock_adjustflag
        results: dict[tuple[str, str, str], list[dict]] = {}
        with _LOGIN_LOCK, _BaoStockSession() as bs:
            for key in queries:
                frequency, start_date, end_date = key
                results[key] = self._query_in_session(
                    bs, code, frequency, start_date, end_date, adjustflag
                )
        return results

    def _parse_row(self, row: dict[str, str], frequency: str) -> dict | None:
        trading_day = (row.get("date") or "").strip()
        close = _to_float(row.get("close"))
        if not trading_day or close <= 0:
            return None
        if frequency == "d":
            timestamp = trading_day
        else:
            raw_time = (row.get("time") or "").strip()
            if not raw_time:
                return None
            timestamp = _normalize_timestamp(raw_time, trading_day)
        return {
            "timestamp": timestamp,
            "trading_day": trading_day,
            "open": _to_float(row.get("open")),
            "high": _to_float(row.get("high")),
            "low": _to_float(row.get("low")),
            "close": close,
            "volume": _to_float(row.get("volume")),
            "amount": _to_float(row.get("amount")),
        }


def _to_float(value: str | None) -> float:
    try:
        return float(value or 0)
    except (TypeError, ValueError):
        return 0.0


class TencentIntradayProvider:
    """腾讯 5 分钟线兜底：只覆盖最近约 320 根（约 6–7 个交易日）。

    历史 5 分钟仍以本地 SQLite 缓存 / BaoStock 为主；这里用于把缓存尾部补到最新，
    避免因为数据源不可用导致整个参数高原无法计算。
    """

    def get_bars(self, code: str, frequency: str, start_date: str, end_date: str) -> list[dict]:
        if frequency != "5":
            return []
        raw = code.replace(".", "") if "." in code else code
        asset = infer_asset(raw)
        digits, exchange = normalize_code(raw, "stock" if asset == "us_etf" else asset)
        symbol = f"{exchange.lower()}{digits}"
        resp = requests.get(
            TENCENT_MKLINE,
            params={"param": f"{symbol},m5,,320"},
            headers={"User-Agent": "Mozilla/5.0", "Referer": "https://gu.qq.com/"},
            timeout=12,
        )
        resp.raise_for_status()
        payload = resp.json()
        node = ((payload.get("data") or {}).get(symbol) or {})
        rows = node.get("m5") or node.get("day") or []
        out: list[dict] = []
        for row in rows:
            try:
                raw_time = str(row[0])
                day = f"{raw_time[0:4]}-{raw_time[4:6]}-{raw_time[6:8]}"
                if not (start_date <= day <= end_date):
                    continue
                timestamp = f"{day} {raw_time[8:10]}:{raw_time[10:12]}:00" if len(raw_time) >= 12 else day
                # 行格式：[时间, 开, 收, 高, 低, 量, {}, 额]
                out.append({
                    "timestamp": timestamp,
                    "trading_day": day,
                    "open": _to_float(row[1]),
                    "close": _to_float(row[2]),
                    "high": _to_float(row[3]),
                    "low": _to_float(row[4]),
                    "volume": _to_float(row[5]),
                    "amount": _to_float(row[7]) if len(row) > 7 else 0.0,
                })
            except (TypeError, ValueError, IndexError):
                continue
        return out


def _eastmoney_secid(code: str) -> str:
    """把 ``600519`` / ``sh600519`` / ``600519.SH`` / ``sh.600519`` 归一为东财 secid。"""
    raw = (code or "").strip()
    cleaned = raw.replace(".", "") if re.match(r"^(?:sh|sz|bj)\.\d{6}$", raw, re.I) else raw
    asset = infer_asset(cleaned)
    digits, exchange = normalize_code(cleaned, "stock" if asset == "us_etf" else asset)
    # 东财 secid 规则：沪市 1.，深市（含北交所）0.。
    return f"{'1' if exchange == 'SH' else '0'}.{digits}"


def _eastmoney_timestamp(raw: str, trading_day: str) -> str:
    """把东财 klines 首列（``2026-11-25 09:35``）补成 ``YYYY-MM-DD HH:MM:SS``。"""
    if len(raw) >= 16 and raw[10] in {" ", "T"}:
        return f"{trading_day} {raw[11:16]}:00"
    return f"{trading_day} 00:00:00"


class EastmoneyIntradayProvider:
    """东方财富 5 分钟线，用于把本地缓存尾部补到最新。

    东财 5 分钟线实测只保留最近约 31 个交易日（约 1488 根；lmt 调到
    6000/10000 也不会更长），比腾讯 m5 的 320 根（约 6–7 个交易日）覆盖更长，
    所以默认链里排在腾讯之前；长历史仍以 BaoStock / 本地 SQLite 缓存为主。

    注意 klines 的行内字段顺序是 **时间,开,收,高,低,量,额,振幅**（开-收-高-低，
    不是常见的 OHLC），必须按位置映射，否则 close/high/low 会整体错位。
    """

    def get_bars(
        self, code: str, frequency: str, start_date: str, end_date: str
    ) -> list[dict]:
        if frequency != "5":
            return []
        resp = requests.get(
            EASTMONEY_KLINE,
            params={
                "secid": _eastmoney_secid(code),
                "fields1": "f1,f2,f3",
                "fields2": "f51,f52,f53,f54,f55,f56,f57,f58",
                "klt": 5,
                "fqt": 1,  # 前复权
                "end": "20500101",
                # 5 分钟线服务端只保留约 31 个交易日，lmt 再大也不会更早。
                "lmt": 5000,
            },
            headers=EASTMONEY_HEADERS,
            timeout=12,
        )
        resp.raise_for_status()
        payload = resp.json()
        if not isinstance(payload, dict):
            return []
        node = payload.get("data")
        rows = node.get("klines") if isinstance(node, dict) else None
        if not isinstance(rows, list) or not rows:
            return []
        out: list[dict] = []
        for row in rows:
            try:
                text = str(row or "").strip()
                parts = text.split(",")
                if len(parts) < 7:
                    continue
                day = parts[0].strip()[:10]
                if len(day) != 10 or day[4] != "-" or day[7] != "-":
                    continue
                if not (start_date <= day <= end_date):
                    continue
                # 字段顺序：时间,开,收,高,低,量(手),额(元),振幅。
                out.append({
                    "timestamp": _eastmoney_timestamp(parts[0].strip(), day),
                    "trading_day": day,
                    "open": _to_float(parts[1]),
                    "close": _to_float(parts[2]),
                    "high": _to_float(parts[3]),
                    "low": _to_float(parts[4]),
                    "volume": _to_float(parts[5]),
                    "amount": _to_float(parts[6]),
                })
            except (TypeError, ValueError, IndexError):
                continue
        return out


class SQLiteIntradayCache:
    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS bars (
                    code TEXT NOT NULL,
                    frequency TEXT NOT NULL,
                    adjustflag TEXT NOT NULL,
                    timestamp TEXT NOT NULL,
                    trading_day TEXT NOT NULL,
                    open REAL NOT NULL,
                    high REAL NOT NULL,
                    low REAL NOT NULL,
                    close REAL NOT NULL,
                    volume REAL NOT NULL,
                    amount REAL NOT NULL,
                    PRIMARY KEY (code, frequency, adjustflag, timestamp)
                );
                CREATE INDEX IF NOT EXISTS idx_bars_day
                    ON bars(code, frequency, adjustflag, trading_day);
                CREATE TABLE IF NOT EXISTS coverage (
                    code TEXT NOT NULL,
                    frequency TEXT NOT NULL,
                    adjustflag TEXT NOT NULL,
                    start_date TEXT NOT NULL,
                    end_date TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    PRIMARY KEY (code, frequency, adjustflag)
                );
                """
            )

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.path, timeout=30)
        conn.execute("PRAGMA journal_mode=WAL")
        return conn

    def coverage(self, code: str, frequency: str, adjustflag: str) -> tuple[str, str] | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT start_date, end_date FROM coverage "
                "WHERE code=? AND frequency=? AND adjustflag=?",
                (code, frequency, adjustflag),
            ).fetchone()
        return (row[0], row[1]) if row else None

    def upsert(self, code: str, frequency: str, adjustflag: str, rows: list[dict]) -> None:
        if not rows:
            return
        with self._lock, self._connect() as conn:
            conn.executemany(
                """
                INSERT OR REPLACE INTO bars
                (code, frequency, adjustflag, timestamp, trading_day,
                 open, high, low, close, volume, amount)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    (
                        code,
                        frequency,
                        adjustflag,
                        row["timestamp"],
                        row["trading_day"],
                        row["open"],
                        row["high"],
                        row["low"],
                        row["close"],
                        row["volume"],
                        row["amount"],
                    )
                    for row in rows
                ],
            )
            days = sorted({row["trading_day"] for row in rows})
            old = conn.execute(
                "SELECT start_date, end_date FROM coverage "
                "WHERE code=? AND frequency=? AND adjustflag=?",
                (code, frequency, adjustflag),
            ).fetchone()
            start = min(days[0], old[0]) if old else days[0]
            end = max(days[-1], old[1]) if old else days[-1]
            conn.execute(
                """
                INSERT OR REPLACE INTO coverage
                (code, frequency, adjustflag, start_date, end_date, updated_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    code,
                    frequency,
                    adjustflag,
                    start,
                    end,
                    datetime.now().isoformat(timespec="seconds"),
                ),
            )

    def query(
        self, code: str, frequency: str, adjustflag: str, start_date: str, end_date: str
    ) -> list[dict]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT timestamp, trading_day, open, high, low, close, volume, amount
                FROM bars
                WHERE code=? AND frequency=? AND adjustflag=?
                  AND trading_day BETWEEN ? AND ?
                ORDER BY timestamp
                """,
                (code, frequency, adjustflag, start_date, end_date),
            ).fetchall()
        return [
            {
                "timestamp": row[0],
                "trading_day": row[1],
                "open": row[2],
                "high": row[3],
                "low": row[4],
                "close": row[5],
                "volume": row[6],
                "amount": row[7],
            }
            for row in rows
        ]

    def clear(self) -> None:
        with self._lock, self._connect() as conn:
            conn.execute("DELETE FROM bars")
            conn.execute("DELETE FROM coverage")


class IntradayRepository:
    """Fetch from provider chain and persist into a local SQLite cache."""

    def __init__(
        self,
        provider: IntradayDataProvider | None = None,
        cache: SQLiteIntradayCache | None = None,
        adjustflag: str | None = None,
        providers: list[IntradayDataProvider] | None = None,
    ) -> None:
        settings = get_settings()
        if providers is not None:
            self.providers = providers
        elif provider is not None:
            self.providers = [provider]
        else:
            # BaoStock 提供长历史；东财 5 分钟线实测覆盖最近约 31 个交易日
            # （约 1488 根），腾讯只补最近 320 根（约 6–7 个交易日），必须排在
            # 后面，避免短期数据把 coverage 尾部顶满后不再拉长历史。东财覆盖
            # 比腾讯长，所以插在腾讯之前、BaoStock 之后。
            if settings.baostock_enabled:
                self.providers = [
                    BaoStockProvider(),
                    EastmoneyIntradayProvider(),
                    TencentIntradayProvider(),
                ]
            else:
                self.providers = [EastmoneyIntradayProvider(), TencentIntradayProvider()]
        self.cache = cache or SQLiteIntradayCache(settings.intraday_cache_path)
        self.adjustflag = adjustflag or settings.baostock_adjustflag

    def cached_codes(self, min_bars: int = 2000) -> list[str]:
        with self.cache._connect() as conn:  # noqa: SLF001 - 同模块内缓存实现
            return [row[0] for row in conn.execute(
                "SELECT code FROM bars WHERE frequency='5' GROUP BY code "
                "HAVING COUNT(*) >= ? ORDER BY code", (min_bars,))]

    def cached_summary(self, code: str) -> dict[str, Any] | None:
        """只读统计某标的本地缓存的 5m / 日线覆盖与 bar 数（不触发联网）。"""
        norm_code = normalize_baostock_code(code)
        with self.cache._connect() as conn:  # noqa: SLF001 - 同模块内缓存实现
            rows = conn.execute(
                "SELECT frequency, COUNT(*), MIN(trading_day), MAX(trading_day) "
                "FROM bars WHERE code=? AND adjustflag=? AND frequency IN ('5','d') "
                "GROUP BY frequency",
                (norm_code, self.adjustflag),
            ).fetchall()
        if not rows:
            return None
        info: dict[str, Any] = {
            "code": norm_code,
            "bars_5m": 0,
            "bars_daily": 0,
            "start": None,
            "end": None,
            "daily_start": None,
            "daily_end": None,
        }
        for freq, cnt, d0, d1 in rows:
            if freq == "5":
                info["bars_5m"] = int(cnt)
                info["start"] = str(d0 or "")
                info["end"] = str(d1 or "")
            elif freq == "d":
                info["bars_daily"] = int(cnt)
                info["daily_start"] = str(d0 or "")
                info["daily_end"] = str(d1 or "")
        return info

    def _missing_ranges(
        self, norm_code: str, frequency: str, start_date: str, end_date: str
    ) -> list[tuple[str, str]]:
        coverage = self.cache.coverage(norm_code, frequency, self.adjustflag)
        ranges: list[tuple[str, str]] = []
        if coverage is None:
            ranges.append((start_date, end_date))
        else:
            start, end = coverage
            if start_date < start:
                ranges.append((start_date, start))
            if end_date > end:
                ranges.append((end, end_date))
        return ranges

    def ensure_symbol(
        self,
        code: str,
        start_5m: str,
        start_daily: str,
        end_date: str,
    ) -> tuple[list[dict], list[dict]]:
        """一次性补齐 5 分钟与日线：BaoStock 优先复用单次登录，失败段逐源兜底。"""
        norm_code = normalize_baostock_code(code)
        ranges_5m = self._missing_ranges(norm_code, "5", start_5m, end_date)
        ranges_d = self._missing_ranges(norm_code, "d", start_daily, end_date)
        queries: list[tuple[str, str, str]] = [
            ("5", s, e) for s, e in ranges_5m
        ] + [("d", s, e) for s, e in ranges_d]

        covered_freqs: set[str] = set()
        if (
            queries
            and self.providers
            and isinstance(self.providers[0], BaoStockProvider)
            and len(queries) > 1
        ):
            primary = self.providers[0]
            try:
                batch = primary.get_bars_multi(norm_code, queries)
            except Exception:  # noqa: BLE001 - 单次登录异常时回退逐频率逐源拉取
                batch = {}
            filled_ranges: set[tuple[str, str, str]] = set()
            for (freq, s, e), rows in batch.items():
                if rows:
                    self.cache.upsert(norm_code, freq, self.adjustflag, rows)
                    filled_ranges.add((freq, s, e))
            if ranges_5m and all(("5", s, e) in filled_ranges for s, e in ranges_5m):
                covered_freqs.add("5")
            if ranges_d and all(("d", s, e) in filled_ranges for s, e in ranges_d):
                covered_freqs.add("d")

        if "5" in covered_freqs:
            bars_5m = self.cache.query(
                norm_code, "5", self.adjustflag, start_5m, end_date
            )
            if not bars_5m:
                bars_5m = self.get_bars(code, "5", start_5m, end_date)
        else:
            bars_5m = self.get_bars(code, "5", start_5m, end_date)

        if "d" in covered_freqs:
            bars_daily = self.cache.query(
                norm_code, "d", self.adjustflag, start_daily, end_date
            )
            if not bars_daily:
                bars_daily = self.get_bars(code, "d", start_daily, end_date)
        else:
            bars_daily = self.get_bars(code, "d", start_daily, end_date)
        return bars_5m, bars_daily

    def get_bars(
        self, code: str, frequency: str, start_date: str, end_date: str
    ) -> list[dict]:
        if frequency not in {"d", "5"}:
            raise ValueError(f"unsupported frequency: {frequency}")
        norm_code = normalize_baostock_code(code)
        ranges = self._missing_ranges(norm_code, frequency, start_date, end_date)
        last_error: Exception | None = None
        for fetch_start, fetch_end in ranges:
            for provider in self.providers:
                try:
                    rows = provider.get_bars(norm_code, frequency, fetch_start, fetch_end)
                except Exception as exc:  # noqa: BLE001 - 单个源失败继续下一个
                    last_error = exc
                    continue
                if rows:
                    self.cache.upsert(norm_code, frequency, self.adjustflag, rows)
                    last_error = None
                    break
        bars = self.cache.query(
            norm_code, frequency, self.adjustflag, start_date, end_date
        )
        if not bars:
            cached = ", ".join(self.cached_codes()[:20])
            hint = f"；已缓存 5 分钟标的：{cached}" if cached else ""
            detail = f"（{type(last_error).__name__}: {last_error}）" if last_error else ""
            raise NoDataError(
                f"{code} 在 {start_date} ~ {end_date} 没有可用 5 分钟数据{detail}{hint}")
        return bars
