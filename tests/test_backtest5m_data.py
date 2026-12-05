from __future__ import annotations

import ast
import sqlite3
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_backtest5m_helpers import (  # noqa: E402
    SCHEMA,
    daily_series,
    default_bundle,
    intraday_series,
    write_cache,
)

from finhub.backtest5m import data  # noqa: E402

PACKAGE_DIR = Path(__file__).resolve().parents[1] / "src" / "finhub" / "backtest5m"


@pytest.fixture(autouse=True)
def isolate_cache_env(monkeypatch):
    """每个测试都不得读到开发者机器上的真实缓存。"""
    monkeypatch.setenv(data.ENV_CACHE, str(Path(__file__).parent / "_missing.sqlite3"))


# ---------------------------------------------------------------------------
# 代码归一化
# ---------------------------------------------------------------------------

@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("600000", "sh.600000"),
        ("sh600000", "sh.600000"),
        ("SH.600000", "sh.600000"),
        ("sh.600000", "sh.600000"),
        ("600000.SH", "sh.600000"),
        ("000001", "sz.000001"),
        ("sz000001", "sz.000001"),
        ("300888", "sz.300888"),
        ("002541", "sz.002541"),
        (" 601398 ", "sh.601398"),
    ],
)
def test_normalize_code_variants(raw, expected):
    assert data.normalize_code(raw) == expected


def test_normalize_code_cb_sh_and_bj_92():
    """裸 11xxxx 归沪市可转债，92xxxx 归北交所并按不支持 bj 报错。"""
    from finhub.backtest5m import service

    assert data.normalize_code("113050") == "sh.113050"
    assert data.normalize_code("110059") == "sh.110059"
    assert data.normalize_code("sh113050") == "sh.113050"
    assert data.normalize_code("113050.SH") == "sh.113050"
    # 深市可转债仍归 sz，不能被沪市号段误伤。
    assert data.normalize_code("128001") == "sz.128001"
    assert data.normalize_code("123001") == "sz.123001"

    with pytest.raises(data.CodeFormatError, match="bj"):
        data.normalize_code("920001")
    with pytest.raises(data.CodeFormatError, match="bj"):
        data.normalize_code("bj920001")

    # 与 service 的交易规则解析号段保持一致（bj 仅交易规则允许，缓存读取拒绝）。
    assert service._canonical_trade_rule_code("113050") == data.normalize_code("113050")
    assert service._canonical_trade_rule_code("920001") == "bj.920001"


def test_normalize_code_rejects_invalid_and_bj():
    with pytest.raises(data.CodeFormatError):
        data.normalize_code("abc")
    with pytest.raises(data.CodeFormatError):
        data.normalize_code("12345")
    with pytest.raises(data.CodeFormatError):
        data.normalize_code("bj430047")


# ---------------------------------------------------------------------------
# 读取
# ---------------------------------------------------------------------------

def test_load_bars_filters_and_sorts(tmp_path, monkeypatch):
    db, _daily, _bars = default_bundle(tmp_path / "cache.sqlite3")
    monkeypatch.setenv(data.ENV_CACHE, str(db))

    bars = data.load_bars("600000", "5", "2024-04-02", "2024-04-04")
    assert bars
    assert all("2024-04-02" <= bar["trading_day"] <= "2024-04-04" for bar in bars)
    assert [bar["timestamp"] for bar in bars] == sorted(
        bar["timestamp"] for bar in bars
    )
    assert len({bar["trading_day"] for bar in bars}) == 3
    assert len(bars) == 3 * 48
    assert bars[0]["close"] > 0
    assert bars[0]["date"] == bars[0]["trading_day"]

    daily = data.load_bars("sh.600000", "d")
    assert len(daily) == 160
    assert daily == sorted(daily, key=lambda item: item["timestamp"])


def test_load_bars_rejects_bad_frequency_and_dates(tmp_path, monkeypatch):
    db, _daily, _bars = default_bundle(tmp_path / "cache.sqlite3")
    monkeypatch.setenv(data.ENV_CACHE, str(db))
    with pytest.raises(ValueError, match="不支持的周期"):
        data.load_bars("600000", "15")
    with pytest.raises(ValueError, match="YYYY-MM-DD"):
        data.load_bars("600000", "5", "2024/01/01")
    with pytest.raises(ValueError, match="不能晚于"):
        data.load_bars("600000", "5", "2024-05-01", "2024-04-01")


def test_list_available_codes_min_bars(tmp_path, monkeypatch):
    long_daily = daily_series(53)
    long_bars = intraday_series(long_daily)
    short_daily = daily_series(7, start_index=53, code="sz.000001")
    short_bars = intraday_series(short_daily, code="sz.000001")
    db = write_cache(
        tmp_path / "cache.sqlite3",
        daily_bars=[],
        bars_5m=long_bars + short_bars,
    )
    monkeypatch.setenv(data.ENV_CACHE, str(db))

    assert data.list_available_codes(min_bars=2000) == ["sh.600000"]
    assert data.list_available_codes(min_bars=300) == ["sh.600000", "sz.000001"]

    coverage = data.code_coverage(min_bars=2000)
    assert len(coverage) == 1
    item = coverage[0]
    assert item["code"] == "sh.600000"
    assert item["start"] == "2024-01-02"
    assert item["end"] == long_daily[-1]["trading_day"]
    assert item["bars_5m"] == len(long_bars)
    assert item["bars_daily"] == 0


def test_missing_cache_has_clear_error(tmp_path, monkeypatch):
    missing = tmp_path / "nope.sqlite3"
    monkeypatch.setenv(data.ENV_CACHE, str(missing))
    with pytest.raises(data.IntradayDataError, match="缓存不存在"):
        data.load_bars("600000", "5")
    with pytest.raises(data.IntradayDataError, match="缓存不存在"):
        data.list_available_codes()
    status = data.database_status()
    assert status["exists"] is False
    assert "缓存不存在" in status["error"]


def test_bad_schema_has_clear_error(tmp_path, monkeypatch):
    bad = tmp_path / "bad.sqlite3"
    conn = sqlite3.connect(bad)
    conn.execute("CREATE TABLE other (x INTEGER)")
    conn.commit()
    conn.close()
    monkeypatch.setenv(data.ENV_CACHE, str(bad))
    with pytest.raises(data.IntradayDataError, match="缺少 bars 表"):
        data.load_bars("600000", "5")


# ---------------------------------------------------------------------------
# 独立性
# ---------------------------------------------------------------------------

def _import_roots(node: ast.AST) -> list[str]:
    if isinstance(node, ast.Import):
        return [alias.name.split(".")[0] for alias in node.names]
    if isinstance(node, ast.ImportFrom):
        if node.level:
            return []  # 相对导入只指向本包
        return [(node.module or "").split(".")[0]]
    return []


def test_package_has_no_forbidden_imports():
    """顶层只允许标准库 + pydantic/fastapi/starlette。

    可选依赖（optuna / quantstats / pandas / numpy）允许**在函数内部延迟导入**，
    保证未安装这些包时 backtest5m 仍可独立导入；任何 finhub.* 导入都禁止。
    """
    allowed = set(sys.stdlib_module_names) | {"pydantic", "fastapi", "starlette"}
    optional = {"optuna", "quantstats", "pandas", "numpy"}
    offenders: list[str] = []
    for file_path in sorted(PACKAGE_DIR.glob("*.py")):
        tree = ast.parse(file_path.read_text(encoding="utf-8"))
        top_level = {id(node) for node in tree.body}
        for node in ast.walk(tree):
            if not isinstance(node, (ast.Import, ast.ImportFrom)):
                continue
            for root in _import_roots(node):
                if root == "finhub":
                    offenders.append(f"{file_path.name}: import {root}（禁止跨包耦合）")
                elif root not in allowed:
                    is_top = id(node) in top_level
                    if is_top or root not in optional:
                        offenders.append(
                            f"{file_path.name}: import {root}"
                            f"{'（顶层）' if is_top else '（必须在函数内延迟导入）'}"
                        )
    assert offenders == [], (
        "backtest5m 顶层只允许标准库 + pydantic/fastapi；可选依赖必须延迟导入："
        f"{offenders}"
    )


# ---------------------------------------------------------------------------
# load_bars_with_adjustflag：复权标记与单连接语义
# ---------------------------------------------------------------------------

def _write_adjustflag_bars(path: Path, rows: list[tuple]) -> Path:
    """按生产表结构写入指定 (code, frequency, adjustflag, ...) 行。"""
    conn = sqlite3.connect(path)
    try:
        conn.executescript(SCHEMA)
        conn.executemany(
            "INSERT INTO bars (code, frequency, adjustflag, timestamp, trading_day,"
            " open, high, low, close, volume, amount)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            rows,
        )
        conn.commit()
    finally:
        conn.close()
    return path


def test_load_bars_with_adjustflag_empty_table_raises_clear_error(
    tmp_path, monkeypatch
):
    """空库（有表无行）与旧 load_bars 一样给出可诊断错误，不返回伪造 flag。"""
    empty = write_cache(tmp_path / "empty.sqlite3", daily_bars=[], bars_5m=[])
    monkeypatch.setenv(data.ENV_CACHE, str(empty))
    with pytest.raises(data.IntradayDataError, match="缓存中没有"):
        data.load_bars_with_adjustflag("600000", "5")
    with pytest.raises(data.IntradayDataError, match="缓存中没有"):
        data.load_bars("600000", "5")


def test_load_bars_with_adjustflag_unknown_code_raises_clear_error(
    tmp_path, monkeypatch
):
    """无匹配标的/周期时错误信息应包含归一化代码与提示，而不是空 flag。"""
    db, _daily, _bars = default_bundle(tmp_path / "cache.sqlite3")
    monkeypatch.setenv(data.ENV_CACHE, str(db))
    with pytest.raises(data.IntradayDataError, match=r"没有 sz\.000001 的 5 分钟数据"):
        data.load_bars_with_adjustflag("000001", "5")
    with pytest.raises(data.IntradayDataError, match=r"没有 sz\.000001 的.*日线数据"):
        data.load_bars_with_adjustflag("000001", "d")


def test_load_bars_with_adjustflag_returns_flag_when_date_range_empty(
    tmp_path, monkeypatch
):
    """区间内无 bar 时仍返回已选复权标记，供结果组装回显。"""
    db, _daily, _bars = default_bundle(tmp_path / "cache.sqlite3")
    monkeypatch.setenv(data.ENV_CACHE, str(db))

    bars, flag = data.load_bars_with_adjustflag(
        "600000", "5", "2030-01-01", "2030-01-02"
    )
    assert bars == []
    assert flag == "2"

    daily, daily_flag = data.load_bars_with_adjustflag("600000", "d", "2030-01-01")
    assert daily == []
    assert daily_flag == "2"


def test_load_bars_with_adjustflag_falls_back_to_only_cached_flag(
    tmp_path, monkeypatch
):
    """缓存只有 adjustflag='1' 时返回 '1' 并读取对应行，不能硬编码为 '2'。"""
    db = _write_adjustflag_bars(
        tmp_path / "only_one.sqlite3",
        [
            (
                "sh.600000",
                "5",
                "1",
                "2024-01-02 09:35:00",
                "2024-01-02",
                10.0,
                10.5,
                9.5,
                10.1,
                1000.0,
                10_000.0,
            )
        ],
    )
    monkeypatch.setenv(data.ENV_CACHE, str(db))

    bars, flag = data.load_bars_with_adjustflag("600000", "5")
    assert flag == "1"
    assert len(bars) == 1
    assert bars[0]["close"] == 10.1
    assert data.adjustflag_for("600000", "5") == "1"


def test_load_bars_with_adjustflag_prefers_front_adjusted_rows(tmp_path, monkeypatch):
    """同时存在 '1' / '2' 时优先 '2'，且只返回该复权标记对应的 bar。"""
    db = _write_adjustflag_bars(
        tmp_path / "both_flags.sqlite3",
        [
            (
                "sh.600000",
                "5",
                "1",
                "2024-01-02 09:35:00",
                "2024-01-02",
                10.0,
                10.5,
                9.5,
                10.1,
                1000.0,
                10_000.0,
            ),
            (
                "sh.600000",
                "5",
                "2",
                "2024-01-02 09:35:00",
                "2024-01-02",
                20.0,
                20.5,
                19.5,
                20.1,
                1000.0,
                20_000.0,
            ),
            (
                "sh.600000",
                "5",
                "3",
                "2024-01-02 09:35:00",
                "2024-01-02",
                30.0,
                30.5,
                29.5,
                30.1,
                1000.0,
                30_000.0,
            ),
        ],
    )
    monkeypatch.setenv(data.ENV_CACHE, str(db))

    bars, flag = data.load_bars_with_adjustflag("600000", "5")
    assert flag == "2"
    assert [bar["close"] for bar in bars] == [20.1]


def test_load_bars_with_adjustflag_opens_single_connection(
    tmp_path, monkeypatch
):
    """复权标记选择与 bar 读取共用一次只读连接，且不再调用 adjustflag_for。"""
    db, _daily, _bars = default_bundle(tmp_path / "cache.sqlite3")
    opens: list[Path] = []
    real_open = data._open_readonly

    def open_spy(path):
        opens.append(path)
        return real_open(path)

    def fail_adjustflag(*_args, **_kwargs):
        raise AssertionError("load_bars_with_adjustflag 不应重复调用 adjustflag_for")

    monkeypatch.setattr(data, "_open_readonly", open_spy)
    monkeypatch.setattr(data, "adjustflag_for", fail_adjustflag)

    bars, flag = data.load_bars_with_adjustflag("600000", "5", path=db)
    assert bars and flag == "2"
    assert len(opens) == 1
