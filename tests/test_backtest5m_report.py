"""backtest5m 自包含 HTML 报告测试（离线，全部输出到 tmp_path）。"""
from __future__ import annotations

import sys
import types
from datetime import date, timedelta
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_backtest5m_helpers import default_bundle  # noqa: E402

from finhub.backtest5m import data, report, service  # noqa: E402


def _weekdays(count: int, start: date = date(2024, 1, 2)) -> list[str]:
    days: list[str] = []
    current = start
    while len(days) < count:
        if current.weekday() < 5:
            days.append(current.isoformat())
        current += timedelta(days=1)
    return days


def _trade(
    day: str,
    time_text: str,
    side: str,
    price: float,
    shares: int,
    *,
    pnl: float = 0.0,
    pnl_pct: float | None = None,
) -> dict:
    amount = round(price * shares, 2)
    item: dict = {
        "timestamp": f"{day} {time_text}:00",
        "datetime": f"{day} {time_text}:00",
        "date": day,
        "time": time_text,
        "side": side,
        "price": price,
        "shares": shares,
        "amount": amount,
        "fee": 5.0 if amount > 0 else 0.0,
        "stamp_tax": 0.0,
        "pnl": pnl,
    }
    if pnl_pct is not None:
        item["pnl_pct"] = pnl_pct
    return item


def _synthetic_result(
    *,
    code: str = "sh.600000",
    name: str = "浦发银行",
    days: int = 60,
    trade_count: int = 6,
    total_return_pct: float = 12.34,
) -> dict:
    """构造与 ``run_single`` 同构的合成结果（不读数据库）。"""
    day_list = _weekdays(days)
    equity = []
    for index, day in enumerate(day_list):
        value = 100_000.0 + index * 120.0 + (index % 7) * 55.0
        equity.append(
            {
                "trading_day": day,
                "timestamp": f"{day} 15:00:00",
                "equity": round(value, 2),
                "close": round(20.0 + index * 0.01, 2),
            }
        )

    trades = []
    for index in range(trade_count):
        day = day_list[min(index, len(day_list) - 1)]
        if index % 2 == 0:
            trades.append(_trade(day, "10:35", "buy", 20.0, 100))
        else:
            trades.append(
                _trade(day, "14:00", "sell", 20.5, 100, pnl=123.45, pnl_pct=1.23)
            )

    context = {
        "code": code,
        "name": name,
        "source": "sqlite",
        "start": day_list[0],
        "end": day_list[-1],
        "bars_5m": days * 48,
        "trading_days": days,
        "bars_daily": 150,
        "daily_context_bars": 90,
        "daily_context_start": "2023-08-01",
        "daily_context_end": "2023-12-29",
        "anchor_date": "2023-12-29",
        "anchor_price": 20.0,
        "atr14": 0.35,
        "atr_pct": 1.75,
        "range_low": 18.0,
        "range_high": 24.0,
        "range_source": "60 日区间",
        "min_bars_5m": 2000,
        "lookahead_free": True,
    }
    config = {
        "capital": 100_000.0,
        "fee": 0.025,
        "min_fee": 5.0,
        "k": 0.7,
        "stop_loss_pct": 5.0,
        "max_positions": 8,
        "slippage_pct": 0.05,
        "start": day_list[0],
        "end": day_list[-1],
        "lookahead_free": True,
    }
    summary = {
        "annual_pct": 58.76,
        "total_annual_pct": 58.76,
        "total_return_pct": total_return_pct,
        "max_drawdown_pct": 4.56,
        "calmar": 12.89,
        "sharpe": 1.23,
        "sortino": 1.87,
        "win_rate_pct": 62.5,
        "profit_factor": 1.85,
        "turnover": 250_000.0,
        "trade_count": 12,
        "stop_count": 1,
        "stop_loss_count": 1,
        "net_profit": 12_340.0,
        "total_fees": 345.67,
        "buy_count": 15,
        "sell_count": 12,
        "realized_pnl": 11_000.0,
        "unrealized_pnl": 1_340.0,
        "end_holding_qty": 300,
        "end_holding_value": 6_000.0,
        "trading_days": days,
    }
    return {
        "context": context,
        "config": config,
        "summary": summary,
        "equity": equity,
        "trades": trades,
    }


def _read(payload: dict) -> str:
    return Path(payload["path"]).read_text(encoding="utf-8")


# ---------------------------------------------------------------------------
# 内置引擎基本内容与自包含性
# ---------------------------------------------------------------------------

def test_builtin_report_contents_and_self_contained(tmp_path, monkeypatch):
    # 当前环境没有 quantstats；显式置空，保证即使安装也不会走外部引擎
    monkeypatch.setitem(sys.modules, "quantstats", None)
    monkeypatch.setitem(sys.modules, "quantstats.reports", None)

    result = _synthetic_result()
    payload = report.build_report(result, out_dir=tmp_path / "reports")

    assert set(payload) == {
        "path",
        "file_name",
        "engine",
        "bytes",
        "generated_at",
        "summary",
        "warnings",
    }
    assert payload["engine"] == "builtin"
    assert payload["warnings"] == []
    target = Path(payload["path"])
    assert target.is_absolute()
    assert target.is_file()
    assert payload["bytes"] == target.stat().st_size > 1000
    assert payload["generated_at"]
    assert payload["summary"]["code"] == "sh.600000"
    assert payload["summary"]["total_return_pct"] == pytest.approx(12.34)
    assert payload["summary"]["turnover_pct"] == pytest.approx(250.0)
    assert payload["summary"]["trade_count"] == 12
    assert payload["summary"]["stop_loss_count"] == 1
    # 原始 summary 字段也保留，方便调用方复用
    assert payload["summary"]["buy_count"] == 15
    assert payload["summary"]["end_holding_qty"] == 300

    text = _read(payload)
    assert "sh.600000" in text
    assert result["context"]["start"] in text
    assert result["context"]["end"] in text
    assert "浦发银行" in text
    # KPI 标签齐全
    for label in (
        "总收益",
        "年化收益",
        "最大回撤",
        "Calmar",
        "Sharpe",
        "Sortino",
        "胜率",
        "盈亏比",
        "换手率",
        "交易次数",
        "止损次数",
    ):
        assert label in text
    # KPI 数值：百分比 2 位、金额千分位
    for value in ("12.34%", "58.76%", "4.56%", "12.89", "1.23", "1.87", "62.50%", "1.85"):
        assert value in text
    assert "250.00%" in text
    assert "12,340.00" in text
    assert "345.67" in text
    # 图表：两条 inline SVG
    assert text.count("<svg") >= 2
    assert "<polyline" in text
    assert "<path" in text
    # 月度热力表表头与百分比
    assert "1月" in text and "12月" in text and "全年" in text
    assert 'class="heat-up"' in text
    # 成交明细
    assert "买入" in text and "卖出" in text
    assert "2,000.00" in text and "2,050.00" in text
    assert "123.45" in text
    # 页脚风险声明
    assert "历史表现不代表未来收益" in text
    assert "不构成任何投资建议" in text

    lowered = text.lower()
    assert "http://" not in lowered
    assert "https://" not in lowered
    assert "<script src" not in lowered
    assert "<link " not in lowered
    assert "xmlns=" not in lowered
    assert "NaN" not in text
    assert "Infinity" not in text


def test_empty_result_does_not_raise_and_shows_dash(tmp_path, monkeypatch):
    monkeypatch.setitem(sys.modules, "quantstats", None)
    result = {
        "context": {},
        "config": {},
        "summary": {},
        "equity": [],
        "trades": [],
    }
    payload = report.build_report(result, out_dir=tmp_path / "empty", engine="builtin")
    assert payload["engine"] == "builtin"
    text = _read(payload)
    assert "-" in text
    assert "无权益数据" in text
    assert "无月度数据" in text
    assert "本区间无成交记录" in text
    assert "NaN" not in text
    assert "Infinity" not in text
    assert "unknown" in payload["file_name"]

    # 空 dict 也不能抛异常
    payload2 = report.build_report({}, out_dir=tmp_path / "empty2")
    assert Path(payload2["path"]).is_file()


# ---------------------------------------------------------------------------
# 文件命名 / out_dir / 路径穿越
# ---------------------------------------------------------------------------

def test_file_name_and_absolute_out_dir(tmp_path):
    result = _synthetic_result()
    out_dir = tmp_path / "reports"
    payload = report.build_report(result, out_dir=out_dir, engine="builtin")

    context = result["context"]
    expected = (
        f"backtest5m-sh.600000-{context['start']}-{context['end']}.html"
    )
    assert payload["file_name"] == expected
    target = Path(payload["path"])
    assert target.name == expected
    assert target.parent == out_dir.resolve()
    assert target.is_file()


def test_relative_out_dir(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    payload = report.build_report(
        _synthetic_result(), out_dir="rel/reports", engine="builtin"
    )
    target = Path(payload["path"])
    assert target.is_absolute()
    assert target.parent == (tmp_path / "rel" / "reports").resolve()
    assert target.is_file()


def test_default_out_dir_follows_cache_parent(tmp_path, monkeypatch):
    monkeypatch.setattr(
        report.data,
        "cache_path",
        lambda: tmp_path / "data" / "intraday.sqlite3",
    )
    payload = report.build_report(_synthetic_result(), engine="builtin")
    target = Path(payload["path"])
    assert target.parent == (tmp_path / "data" / "reports").resolve()
    assert target.is_file()


def test_path_traversal_is_sanitized(tmp_path):
    out_dir = tmp_path / "out"
    result = _synthetic_result(code="../../evil", name="evil")
    result["context"]["start"] = "../../etc"
    result["context"]["end"] = "..\\..\\windows"

    payload = report.build_report(result, out_dir=out_dir, engine="builtin")
    target = Path(payload["path"])
    file_name = payload["file_name"]

    assert "/" not in file_name
    assert "\\" not in file_name
    assert ".." not in file_name
    assert target.resolve().parent == out_dir.resolve()
    assert target.is_file()
    assert target.name == file_name


# ---------------------------------------------------------------------------
# quantstats 分支与降级
# ---------------------------------------------------------------------------

def _install_fake_quantstats(monkeypatch, *, fail: bool = False) -> dict:
    calls: dict = {}
    module = types.ModuleType("quantstats")
    reports_module = types.ModuleType("quantstats.reports")

    def fake_html(returns, title=None, output=None, **kwargs):
        calls["returns"] = returns
        calls["title"] = title
        calls["output"] = output
        if fail:
            raise RuntimeError("quantstats boom")
        Path(output).write_text(
            "<html><body>qs-fake-report</body></html>", encoding="utf-8"
        )
        return output

    reports_module.html = fake_html
    module.reports = reports_module
    monkeypatch.setitem(sys.modules, "quantstats", module)
    monkeypatch.setitem(sys.modules, "quantstats.reports", reports_module)
    return calls


def test_quantstats_success_branch(tmp_path, monkeypatch):
    calls = _install_fake_quantstats(monkeypatch)
    payload = report.build_report(
        _synthetic_result(), out_dir=tmp_path / "qs", engine="auto"
    )

    assert payload["engine"] == "quantstats"
    assert payload["warnings"] == []
    text = _read(payload)
    assert "qs-fake-report" in text
    assert calls["output"] == payload["path"]
    assert calls["title"].endswith("5 分钟网格回测报告")
    returns = calls["returns"]
    assert type(returns).__name__ == "Series"
    assert len(returns) == 60 - 1


def test_quantstats_generation_failure_falls_back(tmp_path, monkeypatch):
    _install_fake_quantstats(monkeypatch, fail=True)
    payload = report.build_report(
        _synthetic_result(), out_dir=tmp_path / "fallback", engine="quantstats"
    )

    assert payload["engine"] == "builtin"
    assert payload["warnings"]
    text = _read(payload)
    assert "<!DOCTYPE html>" in text
    assert "qs-fake-report" not in text
    assert "sh.600000" in text


def test_builtin_never_calls_quantstats(tmp_path, monkeypatch):
    calls = _install_fake_quantstats(monkeypatch)
    payload = report.build_report(
        _synthetic_result(), out_dir=tmp_path / "noqs", engine="builtin"
    )
    assert payload["engine"] == "builtin"
    assert calls == {}


def test_fake_quantstats_reports_only(tmp_path, monkeypatch):
    """只有 ``quantstats.reports`` 被注入（无顶层包）时也应能走 quantstats 分支。"""
    calls: dict = {}
    reports_module = types.ModuleType("quantstats.reports")

    def fake_html(returns, title=None, output=None, **kwargs):
        calls["title"] = title
        Path(output).write_text("<html>reports-only</html>", encoding="utf-8")

    reports_module.html = fake_html
    monkeypatch.setitem(sys.modules, "quantstats", None)
    monkeypatch.setitem(sys.modules, "quantstats.reports", reports_module)

    payload = report.build_report(
        _synthetic_result(), out_dir=tmp_path / "reports-only", engine="quantstats"
    )
    assert payload["engine"] == "quantstats"
    assert "reports-only" in _read(payload)
    assert calls["title"].endswith("5 分钟网格回测报告")


def test_quantstats_missing_falls_back(tmp_path, monkeypatch):
    monkeypatch.setitem(sys.modules, "quantstats", None)
    monkeypatch.setitem(sys.modules, "quantstats.reports", None)

    auto = report.build_report(
        _synthetic_result(), out_dir=tmp_path / "auto", engine="auto"
    )
    assert auto["engine"] == "builtin"
    assert auto["warnings"] == []

    explicit = report.build_report(
        _synthetic_result(), out_dir=tmp_path / "explicit", engine="quantstats"
    )
    assert explicit["engine"] == "builtin"
    assert explicit["warnings"]
    assert "quantstats" in explicit["warnings"][0]
    assert Path(explicit["path"]).is_file()


def test_quantstats_disabled_by_env_never_imports(tmp_path, monkeypatch):
    calls = _install_fake_quantstats(monkeypatch)
    monkeypatch.setenv("FINHUB_QUANTSTATS_ENABLED", "0")

    auto = report.build_report(
        _synthetic_result(), out_dir=tmp_path / "auto-disabled", engine="auto"
    )
    assert auto["engine"] == "builtin"
    assert auto["warnings"] == []
    assert calls == {}

    explicit = report.build_report(
        _synthetic_result(), out_dir=tmp_path / "explicit-disabled", engine="quantstats"
    )
    assert explicit["engine"] == "builtin"
    assert explicit["warnings"]
    assert "FINHUB_QUANTSTATS_ENABLED=0" in explicit["warnings"][0]
    assert calls == {}


def test_quantstats_disabled_by_production_app_env(tmp_path, monkeypatch):
    calls = _install_fake_quantstats(monkeypatch)
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.delenv("FINHUB_QUANTSTATS_ENABLED", raising=False)

    auto = report.build_report(
        _synthetic_result(), out_dir=tmp_path / "prod-auto", engine="auto"
    )
    assert auto["engine"] == "builtin"
    assert calls == {}


# ---------------------------------------------------------------------------
# HTML 转义与 max_trades
# ---------------------------------------------------------------------------

def test_html_escaping(tmp_path):
    result = _synthetic_result(
        code='sh.600000<script>alert(1)</script>',
        name='<img src=x onerror=alert(1)>',
    )
    payload = report.build_report(result, out_dir=tmp_path / "esc", engine="builtin")
    text = _read(payload)

    assert "<script>alert" not in text
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in text
    assert "<img src=x" not in text
    assert "&lt;img src=x" in text
    assert "<script src" not in text.lower()
    file_name = payload["file_name"]
    assert "<" not in file_name
    assert "/" not in file_name and "\\" not in file_name


def test_custom_title_is_escaped(tmp_path):
    payload = report.build_report(
        _synthetic_result(),
        out_dir=tmp_path / "title",
        title="自定义 <报告> & 标题",
        engine="builtin",
    )
    text = _read(payload)
    assert "自定义 &lt;报告&gt; &amp; 标题" in text
    assert "<h1>自定义 &lt;报告&gt; &amp; 标题</h1>" in text
    assert "<报告>" not in text


def test_max_trades_limits_rows(tmp_path):
    payload = report.build_report(
        _synthetic_result(trade_count=30),
        out_dir=tmp_path / "trades",
        engine="builtin",
        max_trades=5,
    )
    text = _read(payload)
    assert text.count("买入") + text.count("卖出") == 5
    assert "共 30 笔成交" in text
    assert "最近 5 笔" in text


# ---------------------------------------------------------------------------
# 与真实 run_single 的集成（合成 SQLite 行情，离线）
# ---------------------------------------------------------------------------

def test_build_report_from_run_single(tmp_path, monkeypatch):
    db, _daily, _bars = default_bundle(tmp_path / "cache.sqlite3")
    monkeypatch.setenv(data.ENV_CACHE, str(db))
    result = service.run_single("600000", {"capital": 100_000, "k": 0.7})

    payload = report.build_report(
        result, out_dir=tmp_path / "reports", engine="builtin"
    )
    assert payload["engine"] == "builtin"
    assert payload["summary"]["code"] == "sh.600000"
    assert payload["summary"]["total_return_pct"] == pytest.approx(
        result["summary"]["total_return_pct"]
    )
    assert payload["summary"]["trading_days"] == result["context"]["trading_days"]

    context = result["context"]
    assert payload["file_name"] == (
        f"backtest5m-sh.600000-{context['start']}-{context['end']}.html"
    )
    text = _read(payload)
    assert "sh.600000" in text
    assert "前复权" in text
    assert "无未来函数" in text
    assert "NaN" not in text
    assert "Infinity" not in text
    lowered = text.lower()
    assert "http://" not in lowered
    assert "https://" not in lowered
