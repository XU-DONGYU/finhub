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
LOCK="${FINHUB_AUTODEPLOY_LOCK:-/run/finhub-autodeploy.lock}"
HEALTH_URL="${FINHUB_HEALTH_URL:-http://127.0.0.1:8200/api/v1/health}"
# 可在测试/非标准部署中用环境变量覆盖；生产默认值保持不变。
SYSTEMD_DIR="${FINHUB_SYSTEMD_DIR:-/etc/systemd/system}"
ENV_FILE="${FINHUB_ENV_FILE:-/etc/finhub/finhub.env}"
KEEP_BACKUPS=10
TS="$(date +%Y%m%d-%H%M%S)"

MODE="deploy"
FORCE=0
SELF_TEST=0
for arg in "$@"; do
  case "$arg" in
    --check) MODE="check" ;;
    --status) MODE="status" ;;
    --force) FORCE=1 ;;
    --retry) rm -f "$STATE" ;;
    --self-test) SELF_TEST=1; FORCE=1 ;;
    -h|--help) sed -n '2,20p' "$0"; exit 0 ;;
    *) echo "unknown argument: $arg" >&2; exit 2 ;;
  esac
done

mkdir -p "$LOG_DIR" || { echo "无法创建日志目录 $LOG_DIR" >&2; exit 1; }
log() { printf '%s %s\n' "$(date '+%F %T')" "$*" | tee -a "$LOG"; }

cd "$REPO" || { echo "无法进入 $REPO" >&2; exit 1; }

# 同一个时刻只允许一个部署进程（避免慢部署被下一分钟的定时器叠加）
exec 9>"$LOCK"
if ! flock -w 300 9; then
  log "skip: 另一个 auto-deploy 正在运行，本次退出"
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

# 把仓库里的 systemd 单元同步到 SYSTEMD_DIR。
# 代码目录结构变化（如 finhub/ → src/finhub/）时，单元的 PYTHONPATH 等路径也要跟着变，
# 否则重启后 import 失败；前向部署和回滚都调用它，保证单元与工作树版本一致。
# 返回非 0 表示同步失败（安装失败或 daemon-reload 失败），调用方必须放弃重启。
sync_units() {
  local unit name synced="" failed=0
  for unit in "$REPO"/deploy/*.service "$REPO"/deploy/*.timer; do
    [ -f "$unit" ] || continue
    name="$(basename "$unit")"
    if ! cmp -s "$unit" "$SYSTEMD_DIR/$name"; then
      if install -m 0644 "$unit" "$SYSTEMD_DIR/$name"; then
        synced="$synced $name"
      else
        log "ERROR: 安装 systemd 单元 $name 失败"
        failed=1
      fi
    fi
  done
  if [ -n "$synced" ]; then
    if systemctl daemon-reload; then
      log "units synced:${synced# }"
    else
      log "ERROR: systemctl daemon-reload 失败，新单元未生效"
      failed=1
    fi
  fi
  return "$failed"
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
if ! timeout 90 git -c core.sshCommand="$SSH_CMD" fetch --quiet --prune \
      origin "+refs/heads/$BRANCH:refs/remotes/origin/$BRANCH"; then
  log "skip: git fetch 失败（网络或部署密钥问题），下一轮再试"
  exit 0
fi

CUR="$(head_sha)"
REM="$(remote_sha)"
if [ -z "$REM" ]; then
  log "ERROR: 无法解析 origin/$BRANCH"
  exit 1
fi

# ---- 2. 判断是否需要部署 ----
if [ "$CUR" = "$REM" ] && [ "$FORCE" = 0 ]; then
  [ "$MODE" = "check" ] && echo "up-to-date: $(short "$CUR") $(git log -1 --format=%s)"
  exit 0
fi

if [ "$MODE" = "check" ]; then
  echo "behind: HEAD=$(short "$CUR") -> origin/$BRANCH=$(short "$REM")"
  git log --oneline "HEAD..$REM" | head -20
  exit 0
fi

if [ -e "$HOLD" ] && [ "$FORCE" = 0 ]; then
  log "skip: 存在 $HOLD（自动部署被手动暂停），删除该文件后恢复"
  exit 0
fi

if [ "$(failed_sha)" = "$REM" ] && [ "$FORCE" = 0 ]; then
  log "skip: 提交 $(short "$REM") 上次部署失败且已回滚，等新提交或 --retry"
  exit 0
fi

if [ "$FORCE" = 0 ] && [ -n "$(git status --porcelain --untracked-files=no)" ]; then
  log "skip: 服务器工作区有未提交修改（可能是手动部署/热修），不覆盖；需要时用 --force"
  exit 0
fi

BUSY=""
for u in finhub-screen finhub-track finhub-dragon finhub-backup; do
  if systemctl is-active --quiet "$u.service" 2>/dev/null; then BUSY="$BUSY $u"; fi
done
if [ -n "$BUSY" ] && [ "$FORCE" = 0 ]; then
  log "skip: 同步任务运行中($BUSY)，为避免打断，下一轮再部署"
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
  exit 1
fi
log "backup=$BK ($(du -h "$BK" | cut -f1))"

# ---- 4. 切换到目标提交 ----
if ! git reset --hard "$REM" >>"$LOG" 2>&1; then
  log "ERROR: git reset --hard $(short "$REM") 失败，保持现状"
  exit 1
fi
log "reset ok, HEAD=$(short "$(head_sha)")"

if [ -x "$REPO/.venv/bin/python" ]; then
  "$REPO/.venv/bin/pip" install -q --no-deps -e "$REPO" >>"$LOG" 2>&1 \
    || log "warn: editable 安装失败（不影响运行，可稍后手动处理）"
  "$REPO/.venv/bin/python" -c 'import optuna' >/dev/null 2>&1 \
    || "$REPO/.venv/bin/pip" install -q optuna >>"$LOG" 2>&1 \
    || log "warn: optuna 安装失败（/optimize 将退化为网格穷举）"
else
  log "warn: 未找到 $REPO/.venv/bin/python，跳过依赖安装"
fi

# 单元里的 PYTHONPATH 指向源码目录，目录结构变化后必须同步，否则重启即 import 失败
FAILED=0
if ! sync_units; then
  FAILED=1
fi

# ---- 5. 重启 + 健康检查 + 冒烟 ----
if [ "$FAILED" != 0 ]; then
  log "ERROR: systemd 单元同步失败，跳过重启与冒烟，直接回滚"
fi

# 5.1 环境变量与代码布局一致性：FINHUB_WEB_ROOT 仍指向迁移前路径时，
#     静态资源会 404（health 仍是 ok），表现为冒烟里前端 token 全部缺失。
#     这里的预检必须区分：
#       - python 不存在：无法预检，记 warn 后跳过（保持旧行为，不阻塞部署）；
#       - python 存在但加载 env / 读取配置失败：必须判失败，不能被 `|| true` 吞掉。
PY="$REPO/.venv/bin/python"
if [ "$FAILED" = 0 ]; then
  if [ ! -x "$PY" ]; then
    log "warn: 未找到 $PY，跳过 web root 预检"
  else
    if [ -f "$ENV_FILE" ]; then
      set -a
      if ! . "$ENV_FILE"; then
        log "ERROR: 无法加载 $ENV_FILE（语法错误或不可读），web root 预检失败"
        FAILED=1
      fi
      set +a
    fi
    if [ "$FAILED" = 0 ]; then
      if WEB_ROOT="$(PYTHONPATH="$REPO/src" "$PY" \
            -c 'from finhub.config import Settings; print(Settings.from_env().web_root)' \
            2>>"$LOG")"; then
        if [ -z "$WEB_ROOT" ]; then
          log "ERROR: FINHUB_WEB_ROOT 为空（配置加载异常），web root 预检失败"
          FAILED=1
        elif [ ! -f "$WEB_ROOT/index.html" ]; then
          log "ERROR: FINHUB_WEB_ROOT=$WEB_ROOT 下没有 index.html（$ENV_FILE 与代码目录不匹配），web root 预检失败"
          FAILED=1
        fi
      else
        log "ERROR: 读取 FINHUB_WEB_ROOT 失败（$ENV_FILE 或 finhub.config 异常），web root 预检失败"
        FAILED=1
      fi
    fi
  fi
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
  exit 0
fi

if [ "$CUR" = "$REM" ]; then
  log "没有可回滚的旧提交（部署前已是最新），保持当前代码，仅重启"
else
  log "!! 回滚到 $(short "$CUR") $(git log -1 --format=%s "$CUR")"
  # 只有代码确实回滚成功，才能同步旧单元并重启；reset 失败时工作树是半新半旧，
  # 此时同步单元/重启可能把线上带进"新单元 + 旧代码"的 import 失败态。
  if ! git reset --hard "$CUR" >>"$LOG" 2>&1; then
    log "ERROR: 回滚 git reset 失败，需要人工介入（备份：$BK）；跳过单元同步与重启"
  else
    if ! sync_units; then
      log "ERROR: 回滚时同步 systemd 单元失败，仍尝试重启旧代码"
    fi
    systemctl restart finhub >>"$LOG" 2>&1 || log "ERROR: 回滚后重启 finhub 失败"
    if wait_health; then
      log "rollback ok, health=ok, HEAD=$(short "$(head_sha)")"
    else
      log "ERROR: 回滚后健康检查仍失败，需要人工介入（备份：$BK）"
    fi
  fi
fi

if [ "$SELF_TEST" = 1 ]; then
  log "SELF-TEST: 回滚链路已验证，未写入失败状态"
  exit 0
fi

printf 'last_failed=%s\nlast_failed_at=%s\n' "$REM" "$(date '+%F %T')" > "$STATE"
log "FAIL 部署失败并已回滚；提交 $(short "$REM") 不再自动重试，等新提交或 bash deploy/auto-deploy.sh --retry"
exit 1
