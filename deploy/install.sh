#!/usr/bin/env bash
# finhub 安装/升级脚本（在服务器上以 root 运行）
# 用法：bash /srv/finhub/deploy/install.sh [--with-legacy-migrate]
set -euo pipefail

APP_DIR=/srv/finhub
VENV="$APP_DIR/.venv"
ENV_FILE=/etc/finhub/finhub.env
NGINX_SITE=/etc/nginx/sites-available/grid
WITH_MIGRATE=0
[ "${1:-}" = "--with-legacy-migrate" ] && WITH_MIGRATE=1

echo "== 1. 目录与权限 =="
mkdir -p "$APP_DIR/data" "$APP_DIR/data/logs" "$APP_DIR/backup" /etc/finhub
chown -R ubuntu:ubuntu "$APP_DIR/data" "$APP_DIR/backup"
chmod 755 "$APP_DIR"

echo "== 2. Python 虚拟环境 =="
if [ ! -x "$VENV/bin/python" ]; then
  python3 -m venv "$VENV"
fi
"$VENV/bin/pip" install -q --upgrade pip
"$VENV/bin/pip" install -q -e "$APP_DIR"

echo "== 3. 环境变量 =="
if [ ! -f "$ENV_FILE" ]; then
  cp "$APP_DIR/deploy/finhub.env.example" "$ENV_FILE"
  chmod 600 "$ENV_FILE"
  echo "已生成 $ENV_FILE —— 请填入 HITHINK_FINANCE_API_KEY 后重跑本脚本"
else
  chmod 600 "$ENV_FILE"
fi

# 旧 grid 实验项目的 5 分钟缓存可以直接复用，避免重新登录 BaoStock 拉长历史
if [ ! -f "$APP_DIR/data/intraday.sqlite3" ] && [ -f /home/ubuntu/grid/.cache/intraday.sqlite3 ]; then
  cp /home/ubuntu/grid/.cache/intraday.sqlite3 "$APP_DIR/data/intraday.sqlite3"
  chown ubuntu:ubuntu "$APP_DIR/data/intraday.sqlite3"
fi

echo "== 4. systemd =="
for u in finhub.service finhub-screen.service finhub-screen.timer \
         finhub-track.service finhub-track.timer \
         finhub-dragon.service finhub-dragon.timer \
         finhub-backup.service finhub-backup.timer; do
  cp "$APP_DIR/deploy/$u" "/etc/systemd/system/$u"
done
systemctl daemon-reload
systemctl enable --now finhub.service finhub-screen.timer finhub-track.timer \
  finhub-dragon.timer finhub-backup.timer

echo "== 5. nginx =="
cp "$APP_DIR/deploy/finhub-zones.conf" /etc/nginx/conf.d/finhub-zones.conf
cp "$APP_DIR/deploy/nginx-finhub.conf" /etc/nginx/snippets/finhub.conf
if ! grep -q 'snippets/finhub.conf' "$NGINX_SITE"; then
  cp -a "$NGINX_SITE" "$NGINX_SITE.bak-finhub-$(date +%Y%m%d-%H%M%S)"
  python3 - "$NGINX_SITE" <<'PY'
import sys
p = sys.argv[1]
s = open(p, encoding='utf-8').read()
anchor = "    # 现有应用：A股网格交易参数分析器（保持不动）"
include = "    include /etc/nginx/snippets/finhub.conf;   # 整合版 finhub（/hub/）\n\n"
if "snippets/finhub.conf" not in s:
    if anchor in s:
        s = s.replace(anchor, include + anchor, 1)
    else:
        s = s.replace("    location / {", include + "    location / {", 1)
    open(p, 'w', encoding='utf-8').write(s)
PY
fi
nginx -t
systemctl reload nginx

echo "== 6. 初始化数据库 =="
set -a
# shellcheck disable=SC1090
. "$ENV_FILE"
set +a
"$VENV/bin/python" -m finhub.cli initdb

if [ "$WITH_MIGRATE" = "1" ]; then
  echo "== 6.1 迁移旧数据（可能数分钟）=="
  "$VENV/bin/python" -m finhub.cli migrate \
    --screener-db /srv/grid-screener/data/grid_screener.db \
    --ashare-db /srv/ashare/state/ashare.db \
    --ashare-www /srv/ashare/www/ashare/data
fi
chown -R ubuntu:ubuntu "$APP_DIR/data" "$APP_DIR/backup"

echo "== 7. 启动 =="
systemctl restart finhub.service
sleep 2
systemctl --no-pager --lines=5 status finhub.service || true

echo "== 8. 自检 =="
curl -s http://127.0.0.1:8200/api/v1/health | head -c 500; echo
printf '%-10s ' "/hub/"; curl -s -o /dev/null -w "%{http_code} -> %{redirect_url}\n" http://127.0.0.1/hub/
echo "完成。访问 http://139.224.231.53/hub/（需先登录 /kb/login）。"
