import math
import sqlite3
from pathlib import Path

import pytest


def _make_legacy(path: Path, n: int = 320) -> None:
    con = sqlite3.connect(path)
    con.executescript("""
    CREATE TABLE symbols(symbol_id INTEGER PRIMARY KEY, asset TEXT, code TEXT, name TEXT, market INT, exchange TEXT, listing_date TEXT, sector TEXT, extra TEXT);
    CREATE TABLE prices(symbol_id INT, date TEXT, open REAL, high REAL, low REAL, close REAL, volume REAL, amount REAL, PRIMARY KEY(symbol_id,date));
    CREATE TABLE metrics(symbol_id INT PRIMARY KEY, asset TEXT, as_of TEXT, start_date TEXT, n_days INT, close REAL, prev_close REAL, change_pct REAL, vol_ann REAL, atr REAL, atr_pct REAL, amp20 REAL, adf_tau REAL, adf_p REAL, adf_p_resid REAL, hurst REAL, ar1_b REAL, half_life REAL, adx REAL, p20 REAL, p50 REAL, p80 REAL, ch_width REAL, crossings INT, slope_ann REAL, avg_amount REAL, amount_min20 REAL, turnover REAL, limit_ratio REAL, suspend_ratio REAL, extra TEXT);
    CREATE TABLE cb_info(symbol_id INT PRIMARY KEY, stock_code TEXT, stock_name TEXT, conv_price REAL, conv_value REAL, premium_rate REAL, pure_bond_value REAL, pure_bond_premium REAL, double_low REAL, redeem_trig_price REAL, put_trig_price REAL, maturity_price REAL, remain_years REAL, issue_scale REAL, rating TEXT, rating_rank INT, redeem_days INT, redeem_need INT, redeem_progress REAL, redeem_triggered INT, redeem_note TEXT, ytm REAL, start_convert_date TEXT, expire_date TEXT, coupon_json TEXT, extra TEXT);
    CREATE TABLE screen(symbol_id INT PRIMARY KEY, run_id INT, asset TEXT, passed INT, score REAL, grade TEXT, fail_reasons TEXT, reasons TEXT, flags TEXT, checks TEXT, plan TEXT, score_detail TEXT);
    CREATE TABLE runs(run_id INTEGER PRIMARY KEY, started_at TEXT, finished_at TEXT, status TEXT, message TEXT, stats TEXT);
    CREATE TABLE meta(key TEXT PRIMARY KEY, value TEXT);
    """)
    con.execute("INSERT INTO symbols VALUES(1,'stock','600000','浦发银行',0,'SH','1999-11-10','银行','{}')")
    start = 2025
    for i in range(n):
        # 稳定震荡序列，避免极端趋势
        price = 10 + math.sin(i / 9.0) * 0.8 + (i % 5) * 0.01
        o = price * 0.999
        h = price * 1.02
        l = price * 0.98
        c = price
        d = f"{start + i // 250}-{1 + (i % 250) // 21:02d}-{1 + (i % 21):02d}"
        con.execute("INSERT INTO prices VALUES(1,?,?,?,?,?,?,?)",
                    (d, o, h, l, c, 1e6 + i * 1000, (1e8 + i * 1e5)))
    con.commit()
    con.close()


@pytest.fixture()
def repos(tmp_path, monkeypatch):
    monkeypatch.setenv("FINHUB_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("FINHUB_HOME", str(tmp_path))
    from finhub.config import get_settings
    from finhub.api.deps import reset_state
    get_settings.cache_clear()
    reset_state()
    # 先建库，再导入
    from finhub.db.connection import Database
    db = Database(tmp_path / "data" / "finhub.db")
    db.init()
    legacy = tmp_path / "legacy.db"
    _make_legacy(legacy)
    from finhub.migration import migrate_screener
    migrate_screener(db, legacy)
    from finhub.api.deps import get_repos
    return get_repos()


def test_run_screen_end_to_end(repos):
    from finhub.services import screening
    result = screening.run_screen(repos, assets=["stock"], trigger="test")
    assert result["status"] == "success"
    assert result["stats"]["stock"]["total"] == 1
    state = repos.screen.state("stock")
    assert state and state["as_of"]
    total, items = repos.screen.list_items("stock", only_pass=False, page_size=10)
    assert total == 1
    assert items[0]["code"] == "600000"
    assert items[0]["plan"]
    detail = screening.detail(repos, "stock", "600000")
    assert detail["series"]["dates"]
    assert detail["checks"]

    # DB 存小数比例，API 层统一为百分数（2.2 表示 2.2%）
    iid = repos.instrument.get_id("stock", "600000")
    raw = repos.metric.get(iid)
    assert raw["vol_ann"] is not None and abs(raw["vol_ann"]) < 3
    assert raw["atr_pct"] is not None and abs(raw["atr_pct"]) < 0.5
    item = repos.screen.detail("stock", "600000")
    assert item["vol_ann"] == pytest.approx(raw["vol_ann"] * 100, abs=1e-5)
    assert item["atr_pct"] == pytest.approx(raw["atr_pct"] * 100, abs=1e-5)
    assert item["change_pct"] == pytest.approx(raw["change_pct"] * 100, abs=1e-5)

    sources = detail["metric_sources"]
    assert sources["price"] == "bar_daily:qfq:750"
    assert sources["vol_ann"] == "bar_daily:qfq:750"
    assert sources["atr_pct"] == "bar_daily:qfq:750"
    assert sources["as_of"] == item["as_of"]
    assert detail["metric_units"]["change_pct"] == "percent"

    # 筛选页与网格页共用 canonical 年化波动公式（筛选侧存比例，×100 后应等于 canonical 百分数）
    from finhub.core import metrics_canonical
    closes = [b["close"] for b in repos.bar.load(iid, 750, adjust="qfq")]
    assert item["vol_ann"] == pytest.approx(metrics_canonical.vol_ann_pct(closes), abs=1e-5)
