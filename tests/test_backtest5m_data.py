from __future__ import annotations

import ast
import sqlite3
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_backtest5m_helpers import (  # noqa: E402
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


@pytest.mark.parametrize(
    ("digits", "expected"),
    [
        ("113050", "sh"),
        ("110059", "sh"),
        ("128001", "sz"),
        ("123001", "sz"),
        ("700001", "sh"),
        ("900001", "sh"),
        ("920001", "bj"),
        ("830799", "bj"),
        ("430047", "bj"),
    ],
)
def test_infer_bare_prefix_boundaries(digits, expected):
    """裸代码号段边界：7/9 沪市兜底，92 必须先于 9 判为北交所。"""
    assert data.infer_bare_prefix(digits) == expected


def test_infer_bare_prefix_92_before_9():
    # 92 同时匹配 9；短路顺序错误会把北交所误判为沪市。
    assert data.infer_bare_prefix("920001") == "bj"
    assert data.infer_bare_prefix("900001") == "sh"
    assert data.infer_bare_prefix("700001") == "sh"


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
