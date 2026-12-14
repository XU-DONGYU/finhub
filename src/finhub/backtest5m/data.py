"""只读 5 分钟 / 日线行情缓存（独立于 finhub.core 等模块）。

数据表结构（task-7 约定）：:

    CREATE TABLE bars (
        code TEXT, frequency TEXT, adjustflag TEXT,
        timestamp TEXT, trading_day TEXT,
        open REAL, high REAL, low REAL, close REAL,
        volume REAL, amount REAL,
        PRIMARY KEY (code, frequency, adjustflag, timestamp)
    );

``code`` 形如 ``sh.600000``；``frequency`` 取值 ``"5"`` 或 ``"d"``。
模块只以 ``mode=ro`` 打开 SQLite，不建表、不写库、不联网。
缓存路径优先取环境变量 ``FINHUB_INTRADAY_CACHE``，否则使用项目根目录下的
``data/intraday.sqlite3``。
"""
from __future__ import annotations

import os
import re
import sqlite3
from pathlib import Path
from typing import Any

from . import _engine_c  # type: ignore[attr-defined]

ENV_CACHE = "FINHUB_INTRADAY_CACHE"
DEFAULT_RELATIVE = Path("data") / "intraday.sqlite3"
SUPPORTED_FREQUENCIES: tuple[str, ...] = ("5", "d")
_REQUIRED_COLUMNS = (
    "code",
    "frequency",
    "adjustflag",
    "timestamp",
    "trading_day",
    "open",
    "high",
    "low",
    "close",
    "volume",
    "amount",
)
_CODE_RE = re.compile(
    r"^(?:(?P<prefix1>sh|sz|bj)[.\-]?)?(?P<digits>\d{6})(?:[.\-]?(?P<prefix2>sh|sz|bj))?$"
)
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


class IntradayDataError(ValueError):
    """缓存缺失、表结构异常或数据不足。"""


class CodeFormatError(ValueError):
    """证券代码无法归一化。"""


def project_root() -> Path:
    """返回项目根目录（``src/finhub/backtest5m/data.py`` 的上四级）。"""
    return Path(__file__).resolve().parents[3]


def cache_path() -> Path:
    """解析缓存路径：环境变量优先，否则项目根目录 ``data/intraday.sqlite3``。

    同时兼容从项目根目录以外的 cwd 启动：先看 cwd/data，再看项目根/data。
    不创建目录或文件。
    """
    raw = os.environ.get(ENV_CACHE, "").strip()
    if raw:
        return Path(raw).expanduser().resolve()
    cwd_candidate = (Path.cwd() / DEFAULT_RELATIVE).resolve()
    root_candidate = (project_root() / DEFAULT_RELATIVE).resolve()
    if cwd_candidate.exists():
        return cwd_candidate
    if root_candidate.exists():
        return root_candidate
    return root_candidate


def infer_bare_prefix(digits: str) -> str:
    """按 6 位裸代码号段推断交易所前缀（与 service 交易规则解析共用）。

    - ``4/8/92`` → ``bj``（北交所；``92`` 是 2024 年后的新号段）；
    - ``5/6/9/11/7`` → ``sh``（沪市股票/ETF、沪市可转债、新股配售）；
    - 其余（``0/1/2/3``、``12`` 深市可转债、``15/16`` 深市 ETF）→ ``sz``。
    """
    if digits.startswith(("4", "8", "92")):
        return "bj"
    if digits.startswith(("6", "5", "9", "11", "7")):
        return "sh"
    return "sz"


def normalize_code(code: str | int) -> str:
    """把 ``600000`` / ``sh600000`` / ``sh.600000`` / ``600000.SH`` 归一为 ``sh.600000``。"""
    text = str(code or "").strip().lower()
    match = _CODE_RE.match(text)
    if not match:
        raise CodeFormatError(
            f"证券代码格式错误：{code!r}；支持 600000 / sh600000 / sh.600000 / 600000.SH"
        )
    prefix = match.group("prefix1") or match.group("prefix2")
    digits = match.group("digits")
    if prefix is None:
        prefix = infer_bare_prefix(digits)
    if prefix == "bj":
        # 当前 BaoStock 缓存只有沪深；显式报错而不是悄悄落到别的市场
        raise CodeFormatError("当前 5 分钟缓存只覆盖沪深股票（sh/sz），不支持 bj 代码")
    return f"{prefix}.{digits}"


def _open_readonly(path: Path) -> sqlite3.Connection:
    target = path.expanduser().resolve()
    if not target.exists():
        raise IntradayDataError(
            f"5 分钟行情缓存不存在：{target}。"
            f"请把 intraday.sqlite3 放到 data/ 下，或用环境变量 {ENV_CACHE} 指定路径。"
        )
    try:
        conn = sqlite3.connect(f"{target.as_uri()}?mode=ro", uri=True, timeout=20)
    except sqlite3.Error as exc:  # pragma: no cover - 极端文件系统错误
        raise IntradayDataError(f"无法以只读方式打开行情缓存 {target}：{exc}") from exc
    try:
        tables = {
            row[0]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall()
        }
    except sqlite3.Error as exc:
        conn.close()
        raise IntradayDataError(f"行情缓存 {target} 不是可读的 SQLite 文件：{exc}") from exc
    if "bars" not in tables:
        conn.close()
        raise IntradayDataError(f"行情缓存 {target} 缺少 bars 表")
    columns = {
        row[1] for row in conn.execute("PRAGMA table_info(bars)").fetchall()
    }
    missing = [name for name in _REQUIRED_COLUMNS if name not in columns]
    if missing:
        conn.close()
        raise IntradayDataError(
            f"行情缓存 {target} 的 bars 表缺少字段：{', '.join(missing)}"
        )
    return conn


def _validate_date(value: str | None, label: str) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    if not _DATE_RE.match(text):
        raise ValueError(f"{label} 必须是 YYYY-MM-DD，收到：{value!r}")
    return text


def _adjustflag(conn: sqlite3.Connection, code: str, frequency: str) -> str:
    rows = conn.execute(
        "SELECT adjustflag, COUNT(*) AS n FROM bars "
        "WHERE code=? AND frequency=? GROUP BY adjustflag "
        "ORDER BY CASE adjustflag WHEN '2' THEN 0 WHEN '1' THEN 1 ELSE 2 END, n DESC",
        (code, frequency),
    ).fetchall()
    if not rows:
        label = "5 分钟" if frequency == "5" else "日线"
        cached = [
            row[0]
            for row in conn.execute(
                "SELECT DISTINCT code FROM bars WHERE frequency='5' "
                "ORDER BY code LIMIT 20"
            ).fetchall()
        ]
        hint = f"已缓存标的：{', '.join(cached)}" if cached else "缓存中没有任何 5 分钟数据"
        raise IntradayDataError(
            f"缓存中没有 {code} 的 {label}数据；{hint}"
        )
    return str(rows[0][0])


def adjustflag_for(code: str, frequency: str, *, path: str | Path | None = None) -> str:
    """返回该标的/周期实际使用的复权标记（缓存里通常为 ``"2"`` 前复权）。"""
    normalized = normalize_code(code)
    if frequency not in SUPPORTED_FREQUENCIES:
        raise ValueError(f"不支持的周期：{frequency!r}，只支持 {'/'.join(SUPPORTED_FREQUENCIES)}")
    conn = _open_readonly(Path(path) if path is not None else cache_path())
    try:
        return _adjustflag(conn, normalized, frequency)
    finally:
        conn.close()


def load_bars(
    code: str,
    frequency: str,
    start: str | None = None,
    end: str | None = None,
    *,
    path: str | Path | None = None,
) -> list[dict[str, Any]]:
    """按 ``trading_day`` 区间读取 K 线，返回按 timestamp 升序的 dict 列表。

    - ``frequency`` 只接受 ``"5"`` 与 ``"d"``；
    - ``start`` / ``end`` 为可选闭区间（``YYYY-MM-DD``）；
    - 自动选择该标的/周期在缓存中的复权标记；
    - 非法价格行（close<=0 或 high<low）会被跳过而不是伪造。
    """
    bars, _flag = _load_bars_with_flag(code, frequency, start, end, path=path)
    return bars


def load_bars_with_adjustflag(
    code: str,
    frequency: str,
    start: str | None = None,
    end: str | None = None,
    *,
    path: str | Path | None = None,
) -> tuple[list[dict[str, Any]], str]:
    """读取 K 线并同时返回本次实际使用的复权标记（单次打开只读连接）。

    参数高原 / 参数搜索的结果组装需要回显 5m 与日线复权标记；此前在
    ``_load_series`` 读完行情后又调用两次 :func:`adjustflag_for`，会重复打开
    同一个 SQLite。本函数把「选复权标记 + 读 bar」合并为一次连接。
    """
    return _load_bars_with_flag(code, frequency, start, end, path=path)


def load_raw_bars_with_adjustflag(
    code: str,
    frequency: str,
    start: str | None = None,
    end: str | None = None,
    *,
    path: str | Path | None = None,
) -> tuple[list[tuple[Any, ...]], str]:
    """返回原始 SQLite 行元组与复权标记，供零中间字典 C99 快路径使用。"""
    if frequency not in SUPPORTED_FREQUENCIES:
        raise ValueError(
            f"不支持的周期：{frequency!r}，只支持 {'/'.join(SUPPORTED_FREQUENCIES)}"
        )
    normalized = normalize_code(code)
    start_day = _validate_date(start, "start")
    end_day = _validate_date(end, "end")
    if start_day and end_day and start_day > end_day:
        raise ValueError(f"start（{start_day}）不能晚于 end（{end_day}）")

    conn = _open_readonly(Path(path) if path is not None else cache_path())
    try:
        flag = _adjustflag(conn, normalized, frequency)
        sql = (
            "SELECT timestamp, trading_day, open, high, low, close, volume, amount "
            "FROM bars WHERE code=? AND frequency=? AND adjustflag=?"
        )
        params: list[Any] = [normalized, frequency, flag]
        if start_day:
            sql += " AND trading_day >= ?"
            params.append(start_day)
        if end_day:
            sql += " AND trading_day <= ?"
            params.append(end_day)
        sql += " ORDER BY timestamp"
        rows = conn.execute(sql, params).fetchall()
    finally:
        conn.close()
    return rows, flag


def load_plateau_raw_bundle(
    code: str,
    start: str | None = None,
    end: str | None = None,
    *,
    path: str | Path | None = None,
    min_bars_5m: int = 0,
) -> tuple[list[tuple[Any, ...]], str, list[dict[str, Any]], str]:
    """单次只读连接同时读取 5 分钟原始行与全量日线字典列表，减少 SQLite 重复建连开销。"""
    normalized = normalize_code(code)
    start_day = _validate_date(start, "start")
    end_day = _validate_date(end, "end")
    if start_day and end_day and start_day > end_day:
        raise ValueError(f"start（{start_day}）不能晚于 end（{end_day}）")

    conn = _open_readonly(Path(path) if path is not None else cache_path())
    try:
        flag_5m = _adjustflag(conn, normalized, "5")
        sql_5m = (
            "SELECT timestamp, trading_day, open, high, low, close, volume, amount "
            "FROM bars WHERE code=? AND frequency='5' AND adjustflag=?"
        )
        params_5m: list[Any] = [normalized, flag_5m]
        if start_day:
            sql_5m += " AND trading_day >= ?"
            params_5m.append(start_day)
        if end_day:
            sql_5m += " AND trading_day <= ?"
            params_5m.append(end_day)
        sql_5m += " ORDER BY timestamp"
        rows_5m = conn.execute(sql_5m, params_5m).fetchall()
        if int(min_bars_5m) > 0 and len(rows_5m) < int(min_bars_5m):
            return rows_5m, flag_5m, [], ""

        flag_daily = _adjustflag(conn, normalized, "d")
        rows_daily = conn.execute(
            "SELECT timestamp, trading_day, open, high, low, close, volume, amount "
            "FROM bars WHERE code=? AND frequency='d' AND adjustflag=? "
            "ORDER BY timestamp",
            (normalized, flag_daily),
        ).fetchall()
    finally:
        conn.close()
    return rows_5m, flag_5m, _engine_c.rows_to_bar_dicts_c(rows_daily), flag_daily


def _load_bars_with_flag(
    code: str,
    frequency: str,
    start: str | None,
    end: str | None,
    *,
    path: str | Path | None,
) -> tuple[list[dict[str, Any]], str]:
    rows, flag = load_raw_bars_with_adjustflag(code, frequency, start, end, path=path)
    return _engine_c.rows_to_bar_dicts_c(rows), flag


_ORIG_LOAD_BARS_WITH_FLAG = load_bars_with_adjustflag
_ORIG_LOAD_RAW_BARS_WITH_FLAG = load_raw_bars_with_adjustflag


def list_available_codes(
    min_bars: int = 2000, *, path: str | Path | None = None
) -> list[str]:
    """列出 5 分钟 bar 数不少于 ``min_bars`` 的标的（归一化代码，按代码排序）。"""
    if int(min_bars) < 0:
        raise ValueError("min_bars 不能为负数")
    conn = _open_readonly(Path(path) if path is not None else cache_path())
    try:
        rows = conn.execute(
            "SELECT code, COUNT(*) AS n FROM bars WHERE frequency='5' "
            "GROUP BY code HAVING n >= ? ORDER BY code",
            (int(min_bars),),
        ).fetchall()
    finally:
        conn.close()
    out: list[str] = []
    for raw_code, _count in rows:
        try:
            normalized = normalize_code(raw_code)
        except CodeFormatError:
            continue
        if normalized not in out:
            out.append(normalized)
    return out


def code_coverage(
    min_bars: int = 2000, *, path: str | Path | None = None
) -> list[dict[str, Any]]:
    """返回可用标的的覆盖信息（5m / 日线 bar 数、起止日期），供 options 使用。"""
    if int(min_bars) < 0:
        raise ValueError("min_bars 不能为负数")
    conn = _open_readonly(Path(path) if path is not None else cache_path())
    try:
        rows = conn.execute(
            "SELECT code, frequency, COUNT(*) AS n, "
            "MIN(trading_day) AS d0, MAX(trading_day) AS d1 "
            "FROM bars WHERE frequency IN ('5','d') "
            "GROUP BY code, frequency ORDER BY code"
        ).fetchall()
    finally:
        conn.close()

    stats: dict[str, dict[str, Any]] = {}
    for raw_code, frequency, count, first_day, last_day in rows:
        try:
            normalized = normalize_code(raw_code)
        except CodeFormatError:
            continue
        item = stats.setdefault(
            normalized,
            {
                "code": normalized,
                "name": normalized,
                "start": None,
                "end": None,
                "bars_5m": 0,
                "bars_daily": 0,
            },
        )
        if frequency == "5":
            item["bars_5m"] = int(count)
            item["start"] = str(first_day or "")
            item["end"] = str(last_day or "")
        elif frequency == "d":
            item["bars_daily"] = int(count)

    items = [
        item
        for item in stats.values()
        if item["bars_5m"] >= int(min_bars)
    ]
    items.sort(key=lambda item: (-int(item["bars_5m"]), str(item["code"])))
    return items


def database_status(*, path: str | Path | None = None) -> dict[str, Any]:
    """缓存状态快照（不抛异常），供 options 在无缓存时友好降级。"""
    target = Path(path) if path is not None else cache_path()
    status: dict[str, Any] = {
        "path": str(target),
        "exists": target.exists(),
        "size_bytes": target.stat().st_size if target.exists() else 0,
        "codes": [],
        "error": None,
    }
    try:
        status["codes"] = code_coverage(min_bars=1, path=target)
    except (IntradayDataError, ValueError, sqlite3.Error) as exc:
        status["error"] = str(exc)
    return status


def code_watermark(
    code: str, *, path: str | Path | None = None
) -> tuple[Any, ...]:
    """返回单标的在只读缓存中的轻量水位指纹（用于结果缓存自动失效）。

    单次只读连接，仅聚合 5 分钟与日线的行数及首尾时间戳；写入新 bar 后指纹必变。
    """
    normalized = normalize_code(code)
    target = (Path(path) if path is not None else cache_path()).expanduser().resolve()
    conn = _open_readonly(target)
    try:
        rows = conn.execute(
            "SELECT frequency, adjustflag, COUNT(*), MIN(timestamp), MAX(timestamp) "
            "FROM bars WHERE code=? AND frequency IN ('5','d') "
            "GROUP BY frequency, adjustflag ORDER BY frequency, adjustflag",
            (normalized,),
        ).fetchall()
    finally:
        conn.close()
    return (
        str(target),
        tuple(
            (str(freq), str(flag), int(cnt), str(t0 or ""), str(t1 or ""))
            for freq, flag, cnt, t0, t1 in rows
        ),
    )
