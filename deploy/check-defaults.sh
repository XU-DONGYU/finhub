#!/usr/bin/env bash
set -euo pipefail
BASE=http://127.0.0.1:8200/api/v1
PY=/srv/finhub/.venv/bin/python
TMP=$(mktemp -d)

echo "== options defaults =="
curl -s "$BASE/backtest5m/options" -o "$TMP/o.json"
"$PY" - "$TMP/o.json" <<'PY'
import json, sys
d = json.load(open(sys.argv[1], encoding="utf-8"))["data"]["defaults"]
print("run.price_limit_pct =", d["price_limit_pct"])
print("plateau.sampler =", d["plateau"]["sampler"], "n_trials =", d["plateau"]["n_trials"])
PY

echo "== run summary metrics =="
curl -s --max-time 120 -X POST "$BASE/backtest5m/run" -H 'Content-Type: application/json' \
  -d '{"code":"600000"}' -o "$TMP/r.json"
"$PY" - "$TMP/r.json" <<'PY'
import json, sys
r = json.load(open(sys.argv[1], encoding="utf-8"))["data"]
s = r["summary"]
print("price_limit_pct =", r["config"]["price_limit_pct"])
print("metrics_engine =", s["metrics_engine"], "sharpe =", round(s["sharpe"], 4),
      "sortino =", round(s["sortino"], 4), "calmar =", round(s["calmar"], 4),
      "max_dd% =", round(s["max_drawdown_pct"], 4), "vol% =", round(s.get("volatility_pct", 0), 4))
PY

echo "== plateau default (tpe) =="
T=$(curl -s --max-time 900 -w '%{time_total}' -X POST "$BASE/backtest5m/plateau" \
  -H 'Content-Type: application/json' \
  -d '{"code":"600000","k_start":0.5,"k_end":1.5,"k_step":0.05,"stop_losses":[0,3,5,8],
       "window_days":126,"in_sample_ratio":0.7,"final_blind_days":63,"min_oos_days":252}' \
  -o "$TMP/p.json")
"$PY" - "$TMP/p.json" "$T" <<'PY'
import json, sys
r = json.load(open(sys.argv[1], encoding="utf-8"))["data"]
s = r["summary"]
print("wall_s =", sys.argv[2], "sampler =", s["sampler"], "cells =", s["cells_evaluated"], "/", s["cells_total"],
      "trials =", s["trials_evaluated"], "speedup =", s["speedup_vs_grid"],
      "locked =", r["locked"]["k"], r["locked"]["stop_loss"])
PY

echo "== frontend defaults =="
curl -s "$BASE/static/js/pages/backtest.js" -o "$TMP/bt.js"
grep -o "price_limit_pct: 9.9" "$TMP/bt.js" | head -1
grep -o "plateau_sampler: 'auto'" "$TMP/bt.js" | head -1
