#!/usr/bin/env bash
# 部署后冒烟：在云服务器本机跑，不经过 nginx/登录门禁。
# 默认执行轻量冒烟（跳过高 CPU 的 optimize/plateau），传入 --full 可完整回归。
set -uo pipefail
BASE="http://127.0.0.1:8200"
PY="/srv/finhub/.venv/bin/python"
TMP="$(mktemp -d)"
FAIL=0
RUN_FULL=0
SMOKE_TOKEN=""
CURL_AUTH=()
SKIP_PROTECTED=0
for arg in "$@"; do
  case "$arg" in
    --full) RUN_FULL=1 ;;
  esac
done

load_finhub_db() {
  local env_file="/etc/finhub/finhub.env"
  if [ -r "$env_file" ]; then
    grep -E '^FINHUB_DB=' "$env_file" | tail -n 1 | cut -d= -f2- | tr -d '\r'
  fi
}

run_finhub_cli() {
  local db_path="${FINHUB_DB:-}"
  [ -z "$db_path" ] && db_path="$(load_finhub_db)"
  [ -z "$db_path" ] && db_path="/srv/finhub/data/finhub.db"
  if [ "$(id -u)" -eq 0 ] && id -u ubuntu >/dev/null 2>&1; then
    sudo -u ubuntu env PYTHONPATH=/srv/finhub/src FINHUB_DB="$db_path" "$PY" -m finhub.cli "$@"
  else
    PYTHONPATH=/srv/finhub/src FINHUB_DB="$db_path" "$PY" -m finhub.cli "$@"
  fi
}

cleanup() {
  if [ -n "$SMOKE_TOKEN" ]; then
    printf '%s' "$SMOKE_TOKEN" | run_finhub_cli user revoke-session --token-stdin >/dev/null 2>&1 || true
    SMOKE_TOKEN=""
  fi
  rm -rf "$TMP"
}
trap cleanup EXIT

step() { echo; echo "== $*"; }
check() { # check <name> <python-expr-file>
  if "$PY" - "$1" "$2"; then echo "[PASS] $1"; else echo "[FAIL] $1"; FAIL=$((FAIL+1)); fi
}

step "health"
curl -s --max-time 15 "$BASE/api/v1/health" -o "$TMP/health.json"
"$PY" - "$TMP/health.json" <<'PY'
import json, sys
d = json.load(open(sys.argv[1], encoding="utf-8"))
assert d["ok"] and d["data"]["db"] is True, d
print("health", "db", d["data"]["db"], "version", d["data"].get("version"))
PY
[ $? -ne 0 ] && FAIL=$((FAIL+1))

step "native C99 extensions"
if [ -f "/srv/finhub/setup.py" ]; then
  if PYTHONPATH=/srv/finhub/src "$PY" -c "from finhub.backtest5m import _engine_c; from finhub.core import _stats_c; print('c99_ok', _engine_c.__file__, _stats_c.__file__)"; then
    echo "[PASS] C99 原生扩展可导入"
  else
    echo "[FAIL] C99 原生扩展导入失败"
    FAIL=$((FAIL+1))
  fi
fi

step "auth check"
curl -s --max-time 15 "$BASE/api/v1/auth/me" -o "$TMP/auth_me.json"
if "$PY" - "$TMP/auth_me.json" "$TMP" <<'PY'
import json, sys
d = json.load(open(sys.argv[1], encoding="utf-8"))
assert d["ok"], d
data = d["data"]
auth_enabled = bool(data.get("auth_enabled"))
has_users = bool(data.get("has_users"))
open(sys.argv[2] + "/auth_enabled.txt", "w").write("1" if auth_enabled else "0")
open(sys.argv[2] + "/has_users.txt", "w").write("1" if has_users else "0")
print("auth_enabled", auth_enabled, "has_users", has_users, "authenticated", data.get("authenticated"))
PY
then
  AUTH_ENABLED="$(cat "$TMP/auth_enabled.txt" 2>/dev/null || echo 0)"
  HAS_USERS="$(cat "$TMP/has_users.txt" 2>/dev/null || echo 0)"
  if [ "$AUTH_ENABLED" = "1" ]; then
    UNAUTH_CODE="$(curl -s -o "$TMP/unauth.json" -w '%{http_code}' --max-time 15 "$BASE/api/v1/screener/assets")"
    if [ "$UNAUTH_CODE" = "401" ]; then
      echo "[PASS] 未登录访问受保护接口返回 HTTP 401"
    else
      echo "[FAIL] 未登录访问 /api/v1/screener/assets 期望 401，实际 $UNAUTH_CODE"
      FAIL=$((FAIL+1))
    fi
    if [ "$HAS_USERS" = "1" ]; then
      SMOKE_TOKEN="$(run_finhub_cli user mint-smoke-session --username root --ttl 180 2>/dev/null | tail -n 1 | tr -d '\r')"
      if [ -n "$SMOKE_TOKEN" ]; then
        CURL_AUTH=(-b "finhub_session=$SMOKE_TOKEN")
        echo "[PASS] 已签发 180s 冒烟会话"
      else
        echo "[FAIL] 无法签发冒烟会话"
        FAIL=$((FAIL+1))
        SKIP_PROTECTED=1
      fi
    else
      echo "[WARN] 尚未初始化任何用户（has_users=false），跳过受保护业务 API 冒烟"
      SKIP_PROTECTED=1
    fi
  fi
else
  echo "[FAIL] /api/v1/auth/me 检查失败"
  FAIL=$((FAIL+1))
  SKIP_PROTECTED=1
fi

if [ "$SKIP_PROTECTED" -eq 0 ]; then
step "screener assets"
curl -s "${CURL_AUTH[@]}" --max-time 15 "$BASE/api/v1/screener/assets" -o "$TMP/screener_assets.json"
"$PY" - "$TMP/screener_assets.json" <<'PY'
import json, sys
d = json.load(open(sys.argv[1], encoding="utf-8"))
assert d["ok"], d
print("screener has_run", d["data"].get("has_run"), "assets", len(d["data"].get("assets") or []))
PY
[ $? -ne 0 ] && FAIL=$((FAIL+1))

step "options"
curl -s "${CURL_AUTH[@]}" --max-time 30 "$BASE/api/v1/backtest5m/options" -o "$TMP/options.json"
"$PY" - "$TMP/options.json" "$TMP" <<'PY'
import json, sys
d = json.load(open(sys.argv[1], encoding="utf-8"))
assert d["ok"], d
codes = [c["code"] for c in d["data"]["codes"]]
assert codes, "缓存没有可用标的"
print("codes", len(codes), "first", codes[:3])
# None = 按标的板块自动推导（主板 9.9 / 创业板科创板 19.9 / 北交所 29.9）。
# 不能再断言固定 9.9，否则每次发版都会冒烟失败并回滚。
defaults = d["data"]["defaults"]
assert defaults["price_limit_pct"] is None, defaults
assert defaults["plateau"]["price_limit_pct"] is None, defaults["plateau"]
assert defaults["plateau"]["sampler"] == "auto", defaults["plateau"]
assert defaults["plateau"]["primary_metric"] == "total_annual_pct", defaults["plateau"]
caps = d["data"].get("capabilities")
assert isinstance(caps, dict) and "heavy_backtest_enabled" in caps, d["data"]
open(sys.argv[2] + "/heavy_enabled.txt", "w").write("1" if caps["heavy_backtest_enabled"] else "0")
print("capabilities", caps)
PY
[ $? -ne 0 ] && FAIL=$((FAIL+1))

step "trade rules by board（无 5 分钟数据依赖）"
# 冒烟机通常只缓存 600000 等少数标的，不能用 /run 验证 300750/830799。
# /trade-rules 复用与 /run 相同的 service 推导函数，专门回归「按板块推导」。
while IFS='|' read -r code expected board asset detected; do
  [ -z "$code" ] && continue
  curl -s "${CURL_AUTH[@]}" --max-time 30 "$BASE/api/v1/backtest5m/trade-rules?code=$code" -o "$TMP/rules.json"
  "$PY" - "$TMP/rules.json" "$code" "$expected" "$board" "$asset" "$detected" <<'PY'
import json, sys
d = json.load(open(sys.argv[1], encoding="utf-8"))
assert d["ok"], d
r = d["data"]
assert r["price_limit_pct"] == float(sys.argv[3]), r
assert r["board"] == sys.argv[4], r
assert r["asset"] == sys.argv[5], r
assert r["board_detected"] is (sys.argv[6] == "1"), r
assert r["price_limit_source"] == "board_default", r
print("rules", r["code"], r["board"], r["price_limit_pct"])
PY
  [ $? -ne 0 ] && FAIL=$((FAIL+1))
done <<'EOF'
600000|9.9|main|stock|1
000001|9.9|main|stock|1
300750|19.9|chinext|stock|1
688981|19.9|star|stock|1
830799|29.9|bse|stock|1
430047|29.9|bse|stock|1
sh.588000|19.9|star_etf|etf|1
sh.510300|9.9|etf|etf|1
sh.113050|19.9|convertible_bond|cb|1
999999|9.9|main|stock|0
EOF

curl -s "${CURL_AUTH[@]}" --max-time 30 "$BASE/api/v1/backtest5m/trade-rules?code=300750&price_limit_pct=5.0" \
  -o "$TMP/rules_override.json"
"$PY" - "$TMP/rules_override.json" <<'PY'
import json, sys
d = json.load(open(sys.argv[1], encoding="utf-8"))
assert d["ok"], d
r = d["data"]
assert r["price_limit_pct"] == 5.0, r
assert r["price_limit_source"] == "explicit", r
assert r["board"] == "chinext", r
print("rules override", r["code"], r["price_limit_pct"], r["price_limit_source"])
PY
[ $? -ne 0 ] && FAIL=$((FAIL+1))

step "run 600000"
curl -s "${CURL_AUTH[@]}" --max-time 120 -X POST "$BASE/api/v1/backtest5m/run" \
  -H 'Content-Type: application/json' \
  -d '{"code":"600000","price_limit_pct":null}' -o "$TMP/run.json"
"$PY" - "$TMP/run.json" <<'PY'
import json, sys
d = json.load(open(sys.argv[1], encoding="utf-8"))
assert d["ok"], d
r = d["data"]
assert {"context", "config", "resolved", "summary", "equity", "trades"} <= set(r)
assert r["resolved"]["price_limit_pct"] == 9.9, r.get("resolved")
assert r["resolved"]["board"] == "main", r.get("resolved")
assert r["resolved"]["price_limit_source"] == "board_default", r.get("resolved")
assert r["config"]["price_limit_pct"] == 9.9, r["config"].get("price_limit_pct")
assert r["summary"].get("metrics_engine") in {"quantstats", "builtin"}, r["summary"].get("metrics_engine")
assert "limit_locked_bars" in r["context"], "context 缺少涨跌停诊断"
print("bars", r["context"]["bars_5m"], "days", r["context"]["trading_days"],
      "trades", len(r["trades"]), "locked", r["context"]["limit_locked_bars"],
      "resolved", r["resolved"]["price_limit_pct"])
PY
[ $? -ne 0 ] && FAIL=$((FAIL+1))

step "report (builtin zero-dep)"
curl -s "${CURL_AUTH[@]}" --max-time 180 -X POST "$BASE/api/v1/backtest5m/report" \
  -H 'Content-Type: application/json' \
  -d '{"code":"600000","engine":"builtin","title":"部署冒烟"}' -o "$TMP/report.json"
"$PY" - "$TMP/report.json" "$TMP" <<'PY'
import json, sys
d = json.load(open(sys.argv[1], encoding="utf-8"))
assert d["ok"], d
r = d["data"]
assert r["engine"] == "builtin", r
assert r["bytes"] > 10000, r
print("file", r["file_name"], "engine", r["engine"], "bytes", r["bytes"])
open(sys.argv[2] + "/file_name.txt", "w").write(r["file_name"])
open(sys.argv[2] + "/engine.txt", "w").write(r["engine"])
PY
[ $? -ne 0 ] && FAIL=$((FAIL+1))
FNAME="$(cat "$TMP/file_name.txt" 2>/dev/null || true)"
ENGINE="$(cat "$TMP/engine.txt" 2>/dev/null || true)"
if [ -n "$FNAME" ]; then
  CODE=$(curl -s "${CURL_AUTH[@]}" -o "$TMP/report.html" -w '%{http_code}' --max-time 60 "$BASE/api/v1/backtest5m/report/$FNAME")
  if [ "$CODE" = "200" ] && grep -q '部署冒烟' "$TMP/report.html"; then
    echo "[PASS] 报告下载 200（$(wc -c < "$TMP/report.html") bytes, engine=$ENGINE）"
  else
    echo "[FAIL] 报告下载 code=$CODE"; FAIL=$((FAIL+1))
  fi
  if [ "$ENGINE" = "quantstats" ]; then
    for token in "Monthly Returns" "Drawdown" "Sharpe" "Sortino" "Calmar"; do
      if grep -q "$token" "$TMP/report.html"; then
        echo "[PASS] quantstats 报告含 $token"
      else
        echo "[FAIL] quantstats 报告缺少 $token"; FAIL=$((FAIL+1))
      fi
    done
  fi
else
  echo "[FAIL] 无报告文件名"; FAIL=$((FAIL+1))
fi

if [ "$RUN_FULL" -eq 1 ]; then
step "optimize (optuna)"
curl -s "${CURL_AUTH[@]}" --max-time 600 -X POST "$BASE/api/v1/backtest5m/optimize" \
  -H 'Content-Type: application/json' \
  -d '{"code":"600000","k_start":0.6,"k_end":1.0,"k_step":0.2,"stop_losses":[0,3],
       "in_sample_ratio":0.7,"min_oos_days":126,"n_trials":6,"seed":1,
       "primary_metric":"total_return_pct"}' -o "$TMP/opt.json"
"$PY" - "$TMP/opt.json" <<'PY'
import json, sys
d = json.load(open(sys.argv[1], encoding="utf-8"))
assert d["ok"], d
r = d["data"]
s = r["search"]
assert s["strategy"] in {"tpe", "grid"}, s
assert s["evaluated"] >= 1, s
assert r["best"]["params"]["k"] in {0.6, 0.8, 1.0}, r["best"]
print("strategy", s["strategy"], "evaluated", s["evaluated"], "/", s["grid_points"],
      "best", r["best"]["params"], "oos_positive", r["summary"]["best_is_oos_positive"])
PY
[ $? -ne 0 ] && FAIL=$((FAIL+1))

step "plateau grid（显式穷举）"
curl -s "${CURL_AUTH[@]}" --max-time 600 -X POST "$BASE/api/v1/backtest5m/plateau" \
  -H 'Content-Type: application/json' \
  -d '{"code":"600000","k_start":0.6,"k_end":1.0,"k_step":0.2,"stop_losses":[0,3],
       "window_days":126,"in_sample_ratio":0.7,"final_blind_days":63,
       "min_oos_days":126,"primary_metric":"total_return_pct",
       "sampler":"grid"}' -o "$TMP/plateau.json"
"$PY" - "$TMP/plateau.json" <<'PY'
import json, sys
d = json.load(open(sys.argv[1], encoding="utf-8"))
assert d["ok"], d
r = d["data"]
assert r["folds"], "没有有效窗口"
assert r["summary"]["sampler"] == "grid", r["summary"]
print("folds", len(r["folds"]), "locked", r["locked"]["k"], r["locked"]["stop_loss"],
      "cells", r["summary"]["cells_evaluated"], "/", r["summary"]["cells_total"],
      "blind", bool(r["locked"]["blind"]))
PY
[ $? -ne 0 ] && FAIL=$((FAIL+1))

step "plateau tpe（稀疏采样）"
curl -s "${CURL_AUTH[@]}" --max-time 600 -X POST "$BASE/api/v1/backtest5m/plateau" \
  -H 'Content-Type: application/json' \
  -d '{"code":"600000","k_start":0.6,"k_end":1.0,"k_step":0.2,"stop_losses":[0,3],
       "window_days":126,"in_sample_ratio":0.7,"final_blind_days":63,
       "min_oos_days":126,"primary_metric":"total_return_pct",
       "sampler":"tpe","n_trials":4,"seed":7,"startup_trials":2}' -o "$TMP/plateau_tpe.json"
"$PY" - "$TMP/plateau_tpe.json" <<'PY'
import json, sys
d = json.load(open(sys.argv[1], encoding="utf-8"))
assert d["ok"], d
r = d["data"]
s = r["summary"]
assert s["sampler"] == "tpe", s
assert s["cells_evaluated"] == len(r["cells"]) <= s["cells_total"], s
assert s["trials_evaluated"] > 0, s
assert s["speedup_vs_grid"] is not None, s
assert r["locked"]["selection"] == "tpe_fold_selection", r["locked"]
print("folds", len(r["folds"]), "cells", s["cells_evaluated"], "/", s["cells_total"],
      "trials", s["trials_evaluated"], "speedup", s["speedup_vs_grid"],
      "blind", bool(r["locked"]["blind"]))
PY
[ $? -ne 0 ] && FAIL=$((FAIL+1))
else
  step "optimize / plateau [SKIP / GUARD CHECK]"
  echo "[SKIP] 默认轻量冒烟跳过高 CPU 的 optimize/plateau，传 --full 可完整回归。"
  if [ "$(cat "$TMP/heavy_enabled.txt" 2>/dev/null || echo 1)" = "0" ]; then
    GUARD_CODE=$(curl -s "${CURL_AUTH[@]}" -o "$TMP/guard.json" -w '%{http_code}' --max-time 15 -X POST "$BASE/api/v1/backtest5m/plateau" -H 'Content-Type: application/json' -d '{"code":"600000"}')
    if [ "$GUARD_CODE" = "403" ]; then
      echo "[PASS] 生产重计算门禁生效 (/plateau -> HTTP 403)"
    else
      echo "[FAIL] 生产重计算门禁异常 (/plateau -> HTTP $GUARD_CODE)"; FAIL=$((FAIL+1))
    fi
  fi
fi
fi

step "frontend assets"
curl -fsS --max-time 30 "$BASE/" -o "$TMP/index.html" || { echo "[FAIL] 首页不可用"; FAIL=$((FAIL+1)); }
if [ -s "$TMP/index.html" ]; then
  if "$PY" - "$TMP/index.html" "$TMP/assets.txt" <<'PY'
import re, sys
html = open(sys.argv[1], encoding="utf-8").read()
assert 'id="root"' in html, "index 缺少 #root"
refs = re.findall(r'(?:src|href)="(\./static/assets/[^"]+)"', html)
scripts = [r for r in refs if r.endswith(".js") and "/index-" in r]
styles = [r for r in refs if r.endswith(".css") and "/index-" in r]
assert scripts, refs
assert styles, refs
assert any("/vendor-" in r for r in refs), refs
open(sys.argv[2], "w", encoding="utf-8").write("\n".join(dict.fromkeys(scripts + styles)) + "\n")
print("entry", scripts[0], styles[0])
PY
  then
    echo "[PASS] 首页是 React 入口"
  else
    echo "[FAIL] 首页不是当前 React 构建"; FAIL=$((FAIL+1))
  fi
  if [ -s "$TMP/assets.txt" ]; then
    while IFS= read -r rel; do
      [ -n "$rel" ] || continue
      url="/${rel#./}"
      code=$(curl -s -o "$TMP/asset.bin" -w "%{http_code}" --max-time 30 "$BASE$url")
      size=$(wc -c < "$TMP/asset.bin" 2>/dev/null || echo 0)
      if [ "$code" = "200" ] && [ "$size" -gt 1000 ]; then
        echo "[PASS] $url ($size bytes)"
      else
        echo "[FAIL] $url http=$code size=$size"; FAIL=$((FAIL+1))
      fi
    done < "$TMP/assets.txt"
    JSURL=$(grep '/index-.*\.js$' "$TMP/assets.txt" | head -1)
    JS="$(curl -fsS --max-time 30 "$BASE/${JSURL#./}")" || JS=""
    for token in backtest5m/run backtest5m/report backtest5m/optimize /api/v1/ops/; do
      if grep -q "$token" <<<"$JS"; then
        echo "[PASS] 前端包包含 $token"
      else
        echo "[FAIL] 前端包缺少 $token"; FAIL=$((FAIL+1))
      fi
    done
  fi
fi

step "systemd"
systemctl is-active finhub || FAIL=$((FAIL+1))

echo
if [ "$FAIL" -eq 0 ]; then
  echo "SMOKE OK"
  exit 0
else
  echo "SMOKE FAILED: $FAIL 项"
  exit 1
fi
