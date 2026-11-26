import sqlite3
import baostock
import pandas
print("baostock", getattr(baostock, "__version__", "?"), "pandas", pandas.__version__)
c = sqlite3.connect("/home/ubuntu/grid/.cache/intraday.sqlite3")
print("bars", c.execute("SELECT COUNT(*), COUNT(DISTINCT code), MIN(trading_day), MAX(trading_day) FROM bars").fetchone())
print("by code", c.execute("SELECT code, frequency, COUNT(*) FROM bars GROUP BY code, frequency LIMIT 10").fetchall())
print("coverage", c.execute("SELECT COUNT(*) FROM coverage").fetchone())
print("coverage rows", c.execute("SELECT * FROM coverage LIMIT 10").fetchall())
