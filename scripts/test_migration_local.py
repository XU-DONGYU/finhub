import os, sqlite3, tempfile, json, sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

root = Path(tempfile.mkdtemp(prefix="finhub-mig-"))
old = root / "legacy.db"
con = sqlite3.connect(old)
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
con.execute("INSERT INTO prices VALUES(1,'2026-11-24',10,11,9,10.5,1000,10500)")
con.execute("INSERT INTO prices VALUES(1,'2026-11-25',10.5,12,10,11.5,2000,23000)")
con.execute("INSERT INTO metrics VALUES(1,'stock','2026-11-25','2025-01-01',250,11.5,10.5,9.5,0.2,0.4,3.5,0.03,-2.9,0.04,0.03,0.42,-0.01,10,18,8,11,12,0.3,12,0.2,1e8,5e7,0.02,0.005,0.002,NULL)")
con.execute("INSERT INTO screen VALUES(1,1,'stock',1,78.5,'A','[]','[\"ok\"]','[]','[]','{}','{}')")
con.execute("INSERT INTO runs VALUES(1,'2026-11-25T16:00:00+08:00','2026-11-25T16:05:00+08:00','done','','{}')")
con.execute("INSERT INTO meta VALUES('as_of_stock','2026-11-25')")
con.commit(); con.close()

os.environ["FINHUB_DATA_DIR"] = str(root / "data")
os.environ["FINHUB_HOME"] = str(root)
from finhub.db.connection import Database
from finhub.migration import migrate_screener
db = Database(root / "data" / "finhub.db")
db.init()
res = migrate_screener(db, old)
print(json.dumps(res, ensure_ascii=False, default=str))
with db.read() as c:
    print("instruments", c.execute("SELECT COUNT(*) FROM instrument").fetchone()[0])
    print("bars", c.execute("SELECT COUNT(*) FROM bar_daily").fetchone()[0])
    print("metric", c.execute("SELECT close, hurst FROM metric").fetchone())
    print("screen", dict(c.execute("SELECT passed, score, grade FROM screen_result").fetchone()))
    print("state", [dict(r) for r in c.execute("SELECT * FROM screen_state")])

from finhub.api.deps import reset_state
reset_state()
from fastapi.testclient import TestClient
from finhub.api.app import create_app
client = TestClient(create_app())
for path in ["/api/v1/screener/assets", "/api/v1/screener/items?asset=stock",
             "/api/v1/screener/items/stock/600000"]:
    r = client.get(path)
    print(path, r.status_code, str(r.json())[:400])
