#!/usr/bin/env bash
# finhub 自动部署（服务器侧轮询 GitHub，不需要 GitHub 回调/仓库 Secret）
#
# 由 finhub-autodeploy.timer 每分钟触发：fetch origin/main，有新提交就
# 备份代码 → git reset --hard → pip install -e . → 重启 finhub → 健康检查 → 冒烟，
# 任一环节失败自动回滚到部署前的提交；失败提交记入状态文件，等下一个新提交再试。
#
# 手动用法（服务器上，仓库根目录）：
#   bash deploy/auto-deploy.sh             # 有新提交就部署（无新提交则静默退出）
#   bash deploy/auto-deploy.sh --check     # 只报告落后几个提交，不部署
#   bash deploy/auto-deploy.sh --status    # 打印 HEAD / origin / 上次失败 / hold / 定时器
#   bash deploy/auto-deploy.sh --retry     # 清除“上次失败”记录后按需部署
#   bash deploy/auto-deploy.sh --force     # 忽略 hold、脏工作区、失败记录，强制部署
#   bash deploy/auto-deploy.sh --ci        # CI 模式：仅向 stdout 输出脱敏摘要，明细只写本地日志
#   bash deploy/auto-deploy.sh --self-test # 自检：故意判失败，验证回滚链路（不写失败状态）
#
# 暂停自动部署：systemctl stop finhub-autodeploy.timer
# 或在 /srv/finhub/data/autodeploy.hold 放一个文件（脚本会跳过，删除后恢复）。
set -uo pipefail

REPO="${FINHUB_REPO:-/srv/finhub}"
BRANCH="${FINHUB_BRANCH:-main}"
LOG_DIR="$REPO/data/logs"
LOG="$LOG_DIR/autodeploy.log"
STATE="$REPO/data/autodeploy.state"
HOLD="$REPO/data/autodeploy.hold"
LOCK="/run/finhub-autodeploy.lock"
HEALTH_URL="${FINHUB_HEALTH_URL:-http://127.0.0.1:8200/api/v1/health}"
KEEP_BACKUPS=5
TS="$(date +%Y%m%d-%H%M%S)"

MODE="deploy"
FORCE=0
SELF_TEST=0
CI_MODE=0
for arg in "$@"; do
  case "$arg" in
    --check) MODE="check" ;;
    --status) MODE="status" ;;
    --force) FORCE=1 ;;
    --retry) rm -f "$STATE" ;;
    --ci) CI_MODE=1 ;;
    --self-test) SELF_TEST=1; FORCE=1 ;;
    -h|--help) sed -n '2,21p' "$0"; exit 0 ;;
    *) echo "unknown argument: $arg" >&2; exit 2 ;;
  esac
done

# 若通过 SSH stdin 传入预构建前端静态压缩包（如 GitHub Actions 流水线），
# 先完整接住 stdin 再进入锁/分支判断，避免早退触发调用方 SIGPIPE。
WEB_ARCHIVE=""
HAS_WEB_ARCHIVE=0
cleanup_web_archive() {
  [ -n "$WEB_ARCHIVE" ] && rm -f "$WEB_ARCHIVE" 2>/dev/null || true
}
trap cleanup_web_archive EXIT
if [ "$MODE" = "deploy" ] && [ ! -t 0 ]; then
  WEB_ARCHIVE="$(mktemp /tmp/finhub-web-XXXXXX.tgz)"
  cat > "$WEB_ARCHIVE" || true
  if [ -s "$WEB_ARCHIVE" ] && { tar -tzf "$WEB_ARCHIVE" ./index.html >/dev/null 2>&1 || tar -tzf "$WEB_ARCHIVE" index.html >/dev/null 2>&1; }; then
    HAS_WEB_ARCHIVE=1
  fi
fi

mkdir -p "$LOG_DIR" || { echo "无法创建日志目录 $LOG_DIR" >&2; exit 1; }
log() {
  if [ "$CI_MODE" = 1 ]; then
    printf '%s %s\n' "$(date '+%F %T')" "$*" >> "$LOG"
  else
    printf '%s %s\n' "$(date '+%F %T')" "$*" | tee -a "$LOG"
  fi
}
ci_out() {
  [ "$CI_MODE" = 1 ] && echo "$*" || true
}

cd "$REPO" || { echo "无法进入 $REPO" >&2; exit 1; }

# 同一个时刻只允许一个部署进程（避免慢部署被下一分钟的定时器叠加）
exec 9>"$LOCK"
if ! flock -w 300 9; then
  log "skip: 另一个 auto-deploy 正在运行，本次退出"
  if [ "$CI_MODE" = 1 ]; then
    ci_out "DEPLOY_STATUS=FAILED reason=deploy_lock_timeout"
    exit 1
  fi
  exit 0
fi

SSH_CMD="$(git config --get core.sshCommand 2>/dev/null || true)"
[ -n "$SSH_CMD" ] || SSH_CMD="ssh -i /root/.ssh/finhub_deploy -o IdentitiesOnly=yes"

head_sha() { git rev-parse HEAD 2>/dev/null; }
remote_sha() { git rev-parse "refs/remotes/origin/$BRANCH" 2>/dev/null; }
failed_sha() { sed -n 's/^last_failed=//p' "$STATE" 2>/dev/null | head -1; }
short() { git rev-parse --short "$1" 2>/dev/null || echo "$1"; }

wait_health() {
  local i
  for i in $(seq 1 20); do
    if curl -fsS --max-time 3 "$HEALTH_URL" >/dev/null 2>&1; then return 0; fi
    sleep 2
  done
  return 1
}

cleanup_backups() {
  ( cd "$REPO/backup" 2>/dev/null || exit 0
    # 自动部署备份只留最近 N 份；其它来源（手动部署）的 code-*.tgz 超过 30 天清掉
    ls -1t code-*-autodeploy.tgz 2>/dev/null | tail -n +$((KEEP_BACKUPS + 1)) | xargs -r rm -f
    find . -maxdepth 1 -name 'code-*.tgz' -mtime +30 -delete 2>/dev/null || true
  )
}

# 把仓库里的 systemd 单元同步到 /etc/systemd/system。
# 代码目录结构变化（如 finhub/ → src/finhub/）时，单元的 PYTHONPATH 等路径也要跟着变，
# 否则重启后 import 失败；前向部署和回滚都调用它，保证单元与工作树版本一致。
sync_units() {
  local unit name synced=""
  for unit in "$REPO"/deploy/*.service "$REPO"/deploy/*.timer; do
    [ -f "$unit" ] || continue
    name="$(basename "$unit")"
    # 停用轮询定时器切换为 GitHub Actions SSH Push 后，不再重新装回 autodeploy 单元
    if [ "$name" = "finhub-autodeploy.service" ] || [ "$name" = "finhub-autodeploy.timer" ]; then
      if [ ! -e "/etc/systemd/system/finhub-autodeploy.timer" ]; then
        continue
      fi
    fi
    if ! cmp -s "$unit" "/etc/systemd/system/$name"; then
      install -m 0644 "$unit" "/etc/systemd/system/$name" && synced="$synced $name"
    fi
  done
  if [ -n "$synced" ]; then
    systemctl daemon-reload || log "warn: systemctl daemon-reload 失败"
    log "units synced:$synced"
  fi
}

ensure_c_toolchain() {
  [ -x "$REPO/.venv/bin/python" ] || return 1
  local need_pkg=0
  if ! command -v gcc >/dev/null 2>&1; then
    need_pkg=1
  fi
  if ! "$REPO/.venv/bin/python" -c 'import os, sysconfig; raise SystemExit(0 if os.path.isfile(os.path.join(sysconfig.get_path("include"), "Python.h")) else 1)' >/dev/null 2>&1; then
    need_pkg=1
  fi
  [ "$need_pkg" -eq 0 ] && return 0

  if ! command -v apt-get >/dev/null 2>&1; then
    log "ERROR: 缺少 gcc 或 Python.h，且系统无 apt-get"
    return 1
  fi
  local pyver=""
  pyver="$("$REPO/.venv/bin/python" -c 'import sys; print(f"{sys.version_info.major}.{sys.version_info.minor}")' 2>/dev/null || echo 3)"
  log "installing C99 build toolchain (gcc + python${pyver}-dev)"
  if [ "$(id -u)" = "0" ]; then
    DEBIAN_FRONTEND=noninteractive apt-get update -qq >>"$LOG" 2>&1 || true
    if ! DEBIAN_FRONTEND=noninteractive apt-get install -y -qq gcc "python${pyver}-dev" >>"$LOG" 2>&1; then
      DEBIAN_FRONTEND=noninteractive apt-get install -y -qq gcc python3-dev >>"$LOG" 2>&1 || return 1
    fi
  elif sudo -n true >/dev/null 2>&1; then
    sudo -n env DEBIAN_FRONTEND=noninteractive apt-get update -qq >>"$LOG" 2>&1 || true
    if ! sudo -n env DEBIAN_FRONTEND=noninteractive apt-get install -y -qq gcc "python${pyver}-dev" >>"$LOG" 2>&1; then
      sudo -n env DEBIAN_FRONTEND=noninteractive apt-get install -y -qq gcc python3-dev >>"$LOG" 2>&1 || return 1
    fi
  else
    log "ERROR: 缺少 gcc/Python.h 且当前无 root/免密 sudo 权限安装"
    return 1
  fi
  command -v gcc >/dev/null 2>&1
}

build_native_extensions() {
  [ -f "$REPO/setup.py" ] || return 0
  [ -x "$REPO/.venv/bin/python" ] || return 1
  ensure_c_toolchain || return 1
  if ! "$REPO/.venv/bin/python" -c "import setuptools" >/dev/null 2>&1; then
    "$REPO/.venv/bin/pip" install -q "setuptools>=68" >>"$LOG" 2>&1 || return 1
  fi
  ( cd "$REPO" && "$REPO/.venv/bin/python" setup.py build_ext --inplace >>"$LOG" 2>&1 ) || return 1
  if [ "$(id -u)" = "0" ] && id -u ubuntu >/dev/null 2>&1; then
    chown -R ubuntu:ubuntu "$REPO/src/finhub/backtest5m" "$REPO/src/finhub/core" "$REPO/build" 2>/dev/null || true
  fi
  PYTHONPATH="$REPO/src" "$REPO/.venv/bin/python" -c "import finhub.backtest5m._engine_c, finhub.core._stats_c" >>"$LOG" 2>&1
}

resolve_web_root() {
  local root=""
  if [ -x "$REPO/.venv/bin/python" ]; then
    root="$(set -a; . /etc/finhub/finhub.env 2>/dev/null || true; set +a; \
      PYTHONPATH="$REPO/src" "$REPO/.venv/bin/python" \
      -c 'from finhub.config import Settings; print(Settings.from_env().web_root)' 2>/dev/null || true)"
  fi
  [ -n "$root" ] || root="$REPO/src/finhub/web"
  printf '%s\n' "$root"
}

extract_web_archive() {
  local target="$1"
  local parent stage
  parent="$(dirname "$target")"
  mkdir -p "$parent" || return 1
  stage="${target}.staging.$$"
  rm -rf "$stage"
  mkdir -p "$stage" || return 1
  if ! tar -xzf "$WEB_ARCHIVE" -C "$stage" >>"$LOG" 2>&1 || [ ! -f "$stage/index.html" ]; then
    rm -rf "$stage"
    return 1
  fi
  rm -rf "$target"
  mv "$stage" "$target" || { rm -rf "$stage"; return 1; }
  if [ "$(id -u)" = "0" ] && id -u ubuntu >/dev/null 2>&1; then
    chown -R ubuntu:ubuntu "$target" || true
  fi
  return 0
}

print_status() {
  local cur rem behind
  cur="$(head_sha)"
  rem="$(remote_sha)"
  behind="$(git rev-list --count "HEAD..refs/remotes/origin/$BRANCH" 2>/dev/null || echo '?')"
  echo "repo        : $REPO (branch $BRANCH)"
  echo "HEAD        : ${cur:0:7} $(git log -1 --format=%s 2>/dev/null)"
  echo "origin/$BRANCH : ${rem:0:7} $(git log -1 --format=%s "$rem" 2>/dev/null)"
  echo "落后提交数  : $behind"
  echo "上次失败    : $(failed_sha) $(sed -n 's/^last_failed_at=//p' "$STATE" 2>/dev/null)"
  if [ -e "$HOLD" ]; then echo "hold        : 存在（自动部署已暂停）"; else echo "hold        : 无"; fi
  echo "工作区脏文件: $(git status --porcelain --untracked-files=no 2>/dev/null | wc -l)"
  echo "finhub      : $(systemctl is-active finhub 2>/dev/null)"
  echo "定时器      : $(systemctl is-active finhub-autodeploy.timer 2>/dev/null)"
  systemctl list-timers finhub-autodeploy.timer --no-pager 2>/dev/null | sed -n '2p'
}

if [ "$MODE" = "status" ]; then
  print_status
  exit 0
fi

# ---- 1. 取远端最新 ----
FETCH_OK=0
FETCH_TRIES=1
[ "$CI_MODE" = 1 ] && FETCH_TRIES=3
for _try in $(seq 1 "$FETCH_TRIES"); do
  if timeout 90 git -c core.sshCommand="$SSH_CMD" fetch --quiet --prune \
        origin "+refs/heads/$BRANCH:refs/remotes/origin/$BRANCH"; then
    FETCH_OK=1
    break
  fi
  [ "$_try" -lt "$FETCH_TRIES" ] && sleep 5
done
if [ "$FETCH_OK" -ne 1 ]; then
  log "skip: git fetch 失败（网络或部署密钥问题），下一轮再试"
  if [ "$CI_MODE" = 1 ]; then
    ci_out "DEPLOY_STATUS=FAILED reason=git_fetch_failed"
    exit 1
  fi
  exit 0
fi

CUR="$(head_sha)"
REM="$(remote_sha)"
if [ -z "$REM" ]; then
  log "ERROR: 无法解析 origin/$BRANCH"
  ci_out "DEPLOY_STATUS=FAILED reason=missing_remote_ref"
  exit 1
fi

# ---- 2. 判断是否需要部署 ----
if [ "$CUR" = "$REM" ] && [ "$FORCE" = 0 ]; then
  [ "$MODE" = "check" ] && echo "up-to-date: $(short "$CUR") $(git log -1 --format=%s)"
  ci_out "DEPLOY_STATUS=UP_TO_DATE commit=$(short "$CUR")"
  exit 0
fi

if [ "$MODE" = "check" ]; then
  echo "behind: HEAD=$(short "$CUR") -> origin/$BRANCH=$(short "$REM")"
  git log --oneline "HEAD..$REM" | head -20
  exit 0
fi

if [ -e "$HOLD" ] && [ "$FORCE" = 0 ]; then
  log "skip: 存在 $HOLD（自动部署被手动暂停），删除该文件后恢复"
  if [ "$CI_MODE" = 1 ]; then
    ci_out "DEPLOY_STATUS=FAILED reason=held"
    exit 1
  fi
  exit 0
fi

if [ "$(failed_sha)" = "$REM" ] && [ "$FORCE" = 0 ]; then
  log "skip: 提交 $(short "$REM") 上次部署失败且已回滚，等新提交或 --retry"
  if [ "$CI_MODE" = 1 ]; then
    ci_out "DEPLOY_STATUS=FAILED reason=previously_failed"
    exit 1
  fi
  exit 0
fi

if [ "$FORCE" = 0 ] && [ -n "$(git status --porcelain --untracked-files=no)" ]; then
  log "skip: 服务器工作区有未提交修改（可能是手动部署/热修），不覆盖；需要时用 --force"
  if [ "$CI_MODE" = 1 ]; then
    ci_out "DEPLOY_STATUS=FAILED reason=dirty_worktree"
    exit 1
  fi
  exit 0
fi

BUSY=""
WAIT_LOOPS=0
[ "$CI_MODE" = 1 ] && WAIT_LOOPS=9
for _w in $(seq 0 "$WAIT_LOOPS"); do
  BUSY=""
  for u in finhub-screen finhub-track finhub-dragon finhub-universe finhub-backup; do
    if systemctl is-active --quiet "$u.service" 2>/dev/null; then BUSY="$BUSY $u"; fi
  done
  [ -z "$BUSY" ] && break
  [ "$FORCE" = 1 ] && break
  [ "$_w" -lt "$WAIT_LOOPS" ] && sleep 10
done
if [ -n "$BUSY" ] && [ "$FORCE" = 0 ]; then
  log "skip: 同步任务运行中($BUSY)，为避免打断，下一轮再部署"
  if [ "$CI_MODE" = 1 ]; then
    ci_out "DEPLOY_STATUS=FAILED reason=sync_job_busy"
    exit 1
  fi
  exit 0
fi

# ---- 3. 备份当前代码（整仓快照，排除运行期目录；不再依赖具体源码目录名）----
log "== 部署 $(short "$CUR") -> $(short "$REM") : $(git log -1 --format=%s "$REM")"
mkdir -p backup
BK="backup/code-$TS-autodeploy.tgz"
if ! tar czf "$BK" \
      --exclude='./.git' --exclude='./.venv' --exclude='./data' --exclude='./backup' \
      --exclude='__pycache__' --exclude='*.pyc' --exclude='*.pyo' \
      --exclude='./.pytest_cache' --exclude='./.tmpdata' --exclude='*.egg-info' \
      -C "$REPO" . 2>>"$LOG"; then
  log "ERROR: 代码备份失败，放弃本次部署（保持现状）"
  ci_out "DEPLOY_STATUS=FAILED reason=backup_failed"
  exit 1
fi
log "backup=$BK ($(du -h "$BK" | cut -f1))"

# ---- 4. 切换到目标提交 ----
if ! git reset --hard "$REM" >>"$LOG" 2>&1; then
  log "ERROR: git reset --hard $(short "$REM") 失败，保持现状"
  ci_out "DEPLOY_STATUS=FAILED reason=git_reset_failed"
  exit 1
fi
log "reset ok, HEAD=$(short "$(head_sha)")"

FAILED=0
if [ -x "$REPO/.venv/bin/python" ]; then
  if [ -f "$REPO/setup.py" ] && ! build_native_extensions; then
    log "ERROR: C99 原生扩展编译或导入验证失败"
    FAILED=1
  fi
  if [ "$FAILED" = 0 ]; then
    "$REPO/.venv/bin/pip" install -q --no-deps -e "$REPO" >>"$LOG" 2>&1 \
      || log "warn: editable 安装失败（不影响运行，可稍后手动处理）"
  fi
else
  log "warn: 未找到 $REPO/.venv/bin/python，跳过依赖安装"
fi

# 单元里的 PYTHONPATH 指向源码目录，目录结构变化后必须同步，否则重启即 import 失败
[ "$FAILED" = 0 ] && sync_units

# ---- 5. 解压前端静态包（若传入）+ 重启 + 健康检查 + 冒烟 ----
WEB_ROOT="$(resolve_web_root)"
if [ "$FAILED" = 0 ] && [ "$HAS_WEB_ARCHIVE" = 1 ]; then
  if extract_web_archive "$WEB_ROOT"; then
    log "web bundle extracted to $WEB_ROOT"
  else
    log "ERROR: 前端静态包解压失败（目标：$WEB_ROOT）"
    FAILED=1
  fi
fi

# 5.1 环境变量与代码布局一致性：FINHUB_WEB_ROOT 仍指向迁移前路径时，
#     静态资源会 404（health 仍是 ok），表现为冒烟里前端 token 全部缺失。
if [ "$FAILED" = 0 ] && [ -n "$WEB_ROOT" ] && [ ! -f "$WEB_ROOT/index.html" ]; then
  log "ERROR: FINHUB_WEB_ROOT=$WEB_ROOT 下没有 index.html（/etc/finhub/finhub.env 与代码目录不匹配）"
  FAILED=1
fi

if [ "$FAILED" = 0 ] && ! systemctl restart finhub >>"$LOG" 2>&1; then
  log "ERROR: systemctl restart finhub 失败"
  FAILED=1
fi
if [ "$FAILED" = 0 ] && ! wait_health; then
  log "ERROR: 重启后 40s 内 $HEALTH_URL 未通过"
  FAILED=1
fi
if [ "$FAILED" = 0 ]; then
  log "health=ok"
  if [ "$SELF_TEST" = 1 ]; then
    log "SELF-TEST: 故意判失败，用于验证回滚链路"
    FAILED=1
  elif ! bash "$REPO/deploy/smoke-deploy.sh" >>"$LOG" 2>&1; then
    log "ERROR: 冒烟测试失败（失败明细见 $LOG 末尾）"
    FAILED=1
  else
    log "smoke=ok"
  fi
fi

# ---- 6. 成功 / 回滚 ----
if [ "$FAILED" = 0 ]; then
  rm -f "$STATE"
  cleanup_backups
  log "OK 部署完成 HEAD=$(short "$(head_sha)") $(git log -1 --format=%s)"
  ci_out "DEPLOY_STATUS=OK commit=$(short "$CUR")->$(short "$(head_sha)")"
  exit 0
fi

if [ "$CUR" = "$REM" ]; then
  log "没有可回滚的旧提交（部署前已是最新），保持当前代码，仅重启"
else
  log "!! 回滚到 $(short "$CUR") $(git log -1 --format=%s "$CUR")"
  if ! git reset --hard "$CUR" >>"$LOG" 2>&1; then
    log "ERROR: 回滚 git reset 失败，需要人工介入（备份：$BK）"
  fi
  if [ -n "${WEB_ROOT:-}" ] && [ ! -f "$WEB_ROOT/index.html" ] && [ -f "$BK" ]; then
    tar -xzf "$BK" -C "$REPO" ./src/finhub/web >>"$LOG" 2>&1 || log "warn: 从备份恢复 web 静态资源失败"
    if [ "$(id -u)" = "0" ] && id -u ubuntu >/dev/null 2>&1 && [ -d "$WEB_ROOT" ]; then
      chown -R ubuntu:ubuntu "$WEB_ROOT" || true
    fi
  fi
  sync_units
  systemctl restart finhub >>"$LOG" 2>&1 || log "ERROR: 回滚后重启 finhub 失败"
  if wait_health; then
    log "rollback ok, health=ok, HEAD=$(short "$(head_sha)")"
  else
    log "ERROR: 回滚后健康检查仍失败，需要人工介入（备份：$BK）"
  fi
fi

if [ "$SELF_TEST" = 1 ]; then
  log "SELF-TEST: 回滚链路已验证，未写入失败状态"
  exit 0
fi

printf 'last_failed=%s\nlast_failed_at=%s\n' "$REM" "$(date '+%F %T')" > "$STATE"
log "FAIL 部署失败并已回滚；提交 $(short "$REM") 不再自动重试，等新提交或 bash deploy/auto-deploy.sh --retry"
ci_out "DEPLOY_STATUS=FAILED reason=rolled_back_see_server_log"
exit 1
