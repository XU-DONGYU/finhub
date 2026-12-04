#!/usr/bin/env bash
# 在云服务器上把 /srv/finhub 变成 GitHub 私有仓库的检出，并部署 origin/main。
# 首次执行：备份现有代码 → git init/fetch/reset → pip install -e . → 重启 → 冒烟。
# 以后部署：git pull --ff-only + 重启 + 冒烟（见文末提示）。
set -euo pipefail

REPO="${FINHUB_REPO:-/srv/finhub}"
SYSD="${FINHUB_SYSTEMD_DIR:-/etc/systemd/system}"
cd "$REPO"

TS=$(date +%Y%m%d-%H%M%S)
BK="backup/code-${TS}-pre-git.tgz"
mkdir -p backup
tar czf "$BK" \
  --exclude='./.git' --exclude='./.venv' --exclude='./data' --exclude='./backup' \
  --exclude='__pycache__' --exclude='*.pyc' --exclude='*.pyo' \
  --exclude='./.pytest_cache' --exclude='./.tmpdata' --exclude='*.egg-info' \
  -C "$REPO" .
echo "backup=$BK size=$(du -h "$BK" | cut -f1)"

if [ ! -d .git ]; then
  git init -b main >/dev/null
  git remote add origin git@github.com:XU-DONGYU/finhub.git
fi
git config core.sshCommand "ssh -i /root/.ssh/finhub_deploy -o IdentitiesOnly=yes"
git fetch origin main
git reset --hard origin/main
echo "HEAD=$(git rev-parse --short HEAD) $(git log -1 --format=%s)"
echo "remote=$(git remote get-url origin)"

if [ -x .venv/bin/python ]; then
  .venv/bin/pip install -q --no-deps -e . || echo "warn: editable install failed"
fi

# 同步 systemd 单元（代码目录结构/PYTHONPATH 变化时必需）。
# 覆盖前先备份旧单元；重启失败时恢复，避免线上停留在"新单元 + 旧代码"。
UNIT_BACKUP_DIR="$(mktemp -d)"
UNIT_NAMES=()

restore_units() {
  local name
  for name in "${UNIT_NAMES[@]}"; do
    if [ -f "$UNIT_BACKUP_DIR/$name" ]; then
      install -m 0644 "$UNIT_BACKUP_DIR/$name" "$SYSD/$name" \
        || echo "ERROR: 恢复 systemd 单元 $name 失败" >&2
    else
      rm -f "$SYSD/$name" || true
    fi
  done
  systemctl daemon-reload || echo "warn: 恢复旧单元后 daemon-reload 失败" >&2
  rm -rf "$UNIT_BACKUP_DIR"
}

sync_units() {
  local unit name failed=0
  for unit in deploy/*.service deploy/*.timer; do
    [ -f "$unit" ] || continue
    name="$(basename "$unit")"
    if [ -f "$SYSD/$name" ]; then
      cp -p "$SYSD/$name" "$UNIT_BACKUP_DIR/$name" || failed=1
    fi
    UNIT_NAMES+=("$name")
    if ! install -m 0644 "$unit" "$SYSD/$name"; then
      echo "ERROR: 安装 systemd 单元 $name 失败" >&2
      failed=1
    fi
  done
  if ! systemctl daemon-reload; then
    echo "ERROR: systemctl daemon-reload 失败" >&2
    failed=1
  fi
  return "$failed"
}

if ! sync_units; then
  echo "ERROR: 同步 systemd 单元失败，恢复旧单元" >&2
  restore_units
  exit 1
fi

if ! systemctl restart finhub; then
  echo "ERROR: systemctl restart finhub 失败，恢复旧单元并重启旧代码" >&2
  restore_units
  systemctl restart finhub || echo "ERROR: 恢复旧单元后重启仍失败，需要人工介入" >&2
  exit 1
fi
sleep 4
if ! systemctl is-active --quiet finhub; then
  echo "ERROR: finhub 重启后未处于 active，恢复旧单元并重启旧代码" >&2
  restore_units
  systemctl restart finhub || echo "ERROR: 恢复旧单元后重启仍失败，需要人工介入" >&2
  exit 1
fi
journalctl -u finhub -n 12 --no-pager | tail -n 4 || true
rm -rf "$UNIT_BACKUP_DIR"

bash deploy/smoke-deploy.sh
