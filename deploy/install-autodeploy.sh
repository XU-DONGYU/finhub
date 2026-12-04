#!/usr/bin/env bash
# 在云服务器上安装/更新 finhub 自动部署定时器（幂等，可重复执行）
#
#   sudo bash deploy/install-autodeploy.sh          # 安装并启用
#   sudo bash deploy/install-autodeploy.sh --disable # 停止并禁用定时器
#
# 安装后：main 分支有新提交 → 60 秒内自动部署；失败自动回滚（见 docs/technical/DEPLOYMENT.md）。
set -euo pipefail

REPO="${FINHUB_REPO:-/srv/finhub}"
SYSD="/etc/systemd/system"
cd "$REPO"

if [ "${1:-}" = "--disable" ]; then
  systemctl disable --now finhub-autodeploy.timer || true
  rm -f "$SYSD/finhub-autodeploy.service" "$SYSD/finhub-autodeploy.timer"
  systemctl daemon-reload
  echo "已停止并移除 finhub-autodeploy 定时器"
  exit 0
fi

[ -f deploy/auto-deploy.sh ] || { echo "缺少 deploy/auto-deploy.sh" >&2; exit 1; }

# 一并安装服务与任务类单元：代码目录结构（如 finhub/ → src/finhub/）变化时，
# 单元的 PYTHONPATH / ExecStart 路径必须与代码同步，否则重启即 import 失败。
for unit in finhub.service \
            finhub-autodeploy.service finhub-autodeploy.timer \
            finhub-screen.service finhub-screen.timer \
            finhub-track.service finhub-track.timer \
            finhub-dragon.service finhub-dragon.timer \
            finhub-backup.service finhub-backup.timer; do
  [ -f "deploy/$unit" ] || { echo "缺少 deploy/$unit" >&2; exit 1; }
done

chmod 0755 deploy/auto-deploy.sh
for unit in finhub.service \
            finhub-autodeploy.service finhub-autodeploy.timer \
            finhub-screen.service finhub-screen.timer \
            finhub-track.service finhub-track.timer \
            finhub-dragon.service finhub-dragon.timer \
            finhub-backup.service finhub-backup.timer; do
  install -m 0644 "deploy/$unit" "$SYSD/$unit"
done
systemctl daemon-reload
systemctl enable --now finhub-autodeploy.timer

echo "--- 定时器 ---"
systemctl list-timers finhub-autodeploy.timer --no-pager
echo "--- 当前状态 ---"
bash deploy/auto-deploy.sh --status
echo
echo "日志：journalctl -u finhub-autodeploy -f   |   tail -f $REPO/data/logs/autodeploy.log"
