#!/usr/bin/env bash
# 在云服务器上把 /srv/finhub 变成 GitHub 私有仓库的检出，并部署 origin/main。
# 首次执行：备份现有代码 → git init/fetch/reset → pip install -e . → 重启 → 冒烟。
# 以后部署：git pull --ff-only + 重启 + 冒烟（见文末提示）。
set -euo pipefail
cd /srv/finhub

TS=$(date +%Y%m%d-%H%M%S)
BK="backup/code-${TS}-pre-git.tgz"
tar czf "/srv/finhub/$BK" \
  --exclude='./.git' --exclude='./.venv' --exclude='./data' --exclude='./backup' \
  --exclude='__pycache__' --exclude='*.pyc' --exclude='*.pyo' \
  --exclude='./.pytest_cache' --exclude='./.tmpdata' --exclude='*.egg-info' \
  -C /srv/finhub .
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

# 同步 systemd 单元（代码目录结构/PYTHONPATH 变化时必需）
for unit in deploy/*.service deploy/*.timer; do
  [ -f "$unit" ] || continue
  install -m 0644 "$unit" "/etc/systemd/system/$(basename "$unit")"
done
systemctl daemon-reload

systemctl restart finhub
sleep 4
systemctl is-active finhub
journalctl -u finhub -n 12 --no-pager | tail -n 4 || true

bash deploy/smoke-deploy.sh
