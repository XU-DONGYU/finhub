#!/usr/bin/env bash
# 参数高原 grid vs TPE 墙钟时间与回测次数对比（服务器本机）
set -euo pipefail
BASE=http://127.0.0.1:8200/api/v1
PY=/srv/finhub/.venv/bin/python

COMMON='"code":"600000","capital":100000,"fee":0.025,"min_fee":5,"k_start":0.5,"k_end":1.5,"k_step":0.05,"stop_losses":[0,3,5,8],"window_days":126,"in_sample_ratio":0.7,"final_blind_days":63,"min_oos_days":252,"primary_metric":"total_return_pct","price_limit_pct":10'

run_mode() {
  local mode="$1"; shift
  local out="/tmp/plateau_${mode}.json"
  local time
  time=$(curl -s -o "$out" -w '%{time_total}' --max-time 900 -X POST "$BASE/backtest5m/plateau" \
    -H 'Content-Type: application/json' -d "{$COMMON,$*}")
  "$PY" - "$out" "$mode" "$time" <<'PY'
import json, sys
d = json.load(open(sys.argv[1], encoding="utf-8"))
assert d["ok"], d
r = d["data"]; s = r["summary"]
print(f"{sys.argv[2]:5s} wall={float(sys.argv[3]):6.2f}s folds={len(r['folds']):2d} "
      f"cells={s['cells_evaluated']:2d}/{s['cells_total']:2d} "
      f"trials={s['trials_evaluated']:4d} speedup={s['speedup_vs_grid']} "
      f"locked={r['locked']['k']}/{r['locked']['stop_loss']} blind={bool(r['locked']['blind'])}")
PY
}

run_mode grid '"sampler":"grid"'
run_mode tpe '"sampler":"tpe","n_trials":24,"seed":42,"startup_trials":8'
