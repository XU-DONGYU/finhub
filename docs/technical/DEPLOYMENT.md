# finhub 运维手册

## 访问

- 主工作台：`https://reversion.top/`（启用内置多用户登录 `FINHUB_AUTH_ENABLED=1` 与 RBAC，不再依赖 `/_kb_check` 子请求；未登录时受保护 API 返回 HTTP 401，前端展示登录界面）
- 知识库等邻近站点 `/kb/`、`/capture/`、`/mcp` 继续保留各自的 `/_kb_check` 登录门禁（与 FinHub 账号体系独立）
- 旧入口 `/screener/`、`/ashare/`、`/app` 已下线并 302 重定向至 FinHub 对应页面
- 健康检查（服务器本机）：`curl http://127.0.0.1:8200/api/v1/health`

## 服务与定时器

所有 `finhub*.service` 单元均以 `User=ubuntu`、`Group=ubuntu`、`PYTHONPATH=/srv/finhub/src` 运行。

```bash
systemctl status finhub.service
systemctl restart finhub.service
systemctl status finhub-screen.timer finhub-track.timer finhub-dragon.timer finhub-universe.timer finhub-backup.timer finhub-daily-notify.timer finhub-national-alert.timer finhub-juejin-funnel.timer
systemctl list-timers --all 'finhub*'
```

| 单元 | 时间 | 内容 |
|---|---|---|
| `finhub-screen.timer` | 周一至周五 16:52 | 腾讯批量快照+日K同步 & fuyao 真实成交额补齐 → 重算四类资产筛选 |
| `finhub-track.timer` | 周二至周六 08:45 | 交易所份额/天天基金净值/指数权重 → 重建 ETF 申赎信号与指数重叠 |
| `finhub-dragon.timer` | 周一至周五 19:30 | fuyao 龙虎榜（全部/机构/游资） |
| `finhub-universe.timer` | 每周日 04:15 | fuyao 标的目录同步（A股/ETF 新股新基纳入） |
| `finhub-backup.timer` | 每天 03:40 | SQLite 备份，保留最近 `FINHUB_BACKUP_KEEP` 份（默认 7，生产设 3） |
| `finhub-daily-notify.timer` | 周一至周五 17:10 | `finhub.cli daily-notify`：盘后决策简报推送（按用户隔离与去重） |
| `finhub-national-alert.timer` | 周二至周六 08:55 | `finhub.cli national-alert`：盘前国家队资金异动快讯（按用户隔离与去重） |
| `finhub-juejin-funnel.timer` | 每周五 17:30 | `finhub.cli juejin-funnel`：阶段一 60 日 5m 粗筛并生成掘金周度任务单 |

> 注：原 60 秒轮询定时器 `finhub-autodeploy.timer` 已停用，现默认走 GitHub Actions SSH Push 部署；如需临时恢复见下文「自动部署」。

手动执行：

```bash
cd /srv/finhub
set -a; . /etc/finhub/finhub.env; set +a
.venv/bin/python -m finhub.cli sync screen
.venv/bin/python -m finhub.cli sync track
.venv/bin/python -m finhub.cli sync overlap
.venv/bin/python -m finhub.cli sync dragon
.venv/bin/python -m finhub.cli sync all
.venv/bin/python -m finhub.cli backup
.venv/bin/python -m finhub.cli daily-notify --dry-run
.venv/bin/python -m finhub.cli national-alert --dry-run
.venv/bin/python -m finhub.cli juejin-funnel
```

## 多用户与通知运维

### 认证与会话环境变量（`/etc/finhub/finhub.env`）

| 变量 | 生产值 | 说明 |
|---|---|---|
| `FINHUB_AUTH_ENABLED` | `1` | 强制开启内置多用户登录与 RBAC（`auto` 在生产/允许局域网/已有用户时同样强制开启） |
| `FINHUB_SESSION_TTL_DAYS` | `30` | Session Cookie 有效期（天），数据库仅存 SHA-256 `token_hash` |
| `FINHUB_COOKIE_SECURE` | `auto` | 根据 `X-Forwarded-Proto: https` 或请求 scheme 动态附带 `Secure` |

### 账号管理 CLI（`python -m finhub.cli user`）

密码支持 `--password-file` 或 `--password-stdin` 传入（避免留在 shell 历史或进程列表中）：

```bash
PYTHONPATH=/srv/finhub/src .venv/bin/python -m finhub.cli user list
PYTHONPATH=/srv/finhub/src .venv/bin/python -m finhub.cli user create --username alice --role user --display-name "Alice" --password-stdin
PYTHONPATH=/srv/finhub/src .venv/bin/python -m finhub.cli user upsert --username root --role root --password-stdin
PYTHONPATH=/srv/finhub/src .venv/bin/python -m finhub.cli user set-password --username alice --password-stdin
PYTHONPATH=/srv/finhub/src .venv/bin/python -m finhub.cli user set-active --username alice --active false
```

`mint-smoke-session` 与 `revoke-session` 供部署冒烟脚本签发/吊销短期临时会话，日常无需手动执行。

### 飞书通知隔离（环境变量 vs 用户个人绑定）

- `FINHUB_NOTIFY_WEBHOOK` / `FINHUB_JUEJIN_WEBHOOK` **仅作为 `root` 管理员的兜底 Webhook**（当 `root` 未在前端绑定个人 Webhook 时回退使用）。
- 普通用户（`role=user`）必须在前端「用户菜单 → 通知设置」自行绑定官方飞书/Lark Webhook（仅接受 `open.feishu.cn` / `open.larksuite.com` 的 `/open-apis/bot/v2/hook/<token>`），**绝不回退到全局环境变量**，也收不到运维告警（`source_alerts`）或他用户实盘网格/Worker 主机详情。
- 定时任务通过 `notify_log(kind, trade_date, COALESCE(user_id, 0))` 唯一索引按用户独立幂等去重。

## 打包与安装校验（Issue #18）

`finhub/db/schema.sql` 不是 Python 模块，必须由 `pyproject.toml` 的
`[tool.setuptools] include-package-data = true` 与
`[tool.setuptools.package-data] finhub = ["db/schema.sql"]` 一并带入 wheel / sdist。

发布前可离线跑打包回归：

```bash
python -m pytest -q tests/test_packaging.py
```

该测试会：

1. 在临时目录复制构建所需文件（`pyproject.toml`、`README*`、`LICENSE*`、`MANIFEST.in` /
   `setup.cfg` / `setup.py` 若存在）并真实构建 wheel 与 sdist；
2. 断言 wheel 的 `finhub/db/schema.sql` 与 sdist 的
   `finhub-<version>/src/finhub/db/schema.sql` 存在、与源码逐字节一致，且表清单完整
   （`instrument`、`bar_daily`、`metric`、`screen_*`、`etf_*`、`index_*`、`overlap_*`、
   `dragon_tiger_*`、`job_*`、`source_status`、`audit_log` 等）；
3. 解包 sdist 后重新构建 wheel，确认发布链路的第二段仍包含 `finhub/db/schema.sql`；
4. 用 `pip install --no-deps --no-index --target <隔离目录>` 安装 wheel，确认实际 import
   来自隔离目录而非仓库 `src/`；
5. 在隔离安装上执行 `initdb`（校验输出 `ok=true`，连续两次验证幂等）、`weekly-notify --dry-run`
   （从 `sqlite_master` 动态枚举全部业务表，预置一行数据后对比 dry-run 前后行数与逐行内容，
   确保没有 INSERT/UPDATE/DELETE）；
6. 启动真实 `python -m finhub.cli serve --host 127.0.0.1 --port <随机回环端口>`
   子进程，探测 `/api/v1/health` 并确认 `db=true`、数据库文件已创建；先断言空库
   `/api/v1/screener/items` 返回空列表，再预置 active / draft 两条 `screen_run`，
   断言读路径只返回 active run 的结果；
7. 负向删除隔离目录里的 `schema.sql`，分别断言 `initdb`、`weekly-notify --dry-run`、`serve`
   都以 `FileNotFoundError` 非零退出，且不会留下空库。

排障时先确认安装位置：

```bash
python - <<'CHECK'
import finhub, pathlib
root = pathlib.Path(finhub.__file__).parent
print(root)
print((root / "db" / "schema.sql").is_file())
CHECK
```

若输出 `False`，说明安装包未带上 DDL，应检查 `pyproject.toml` 的
`include-package-data` / `package-data` 配置并重新构建安装，而不是在运行环境手工复制文件。

## 数据

- 主库：`/srv/finhub/data/finhub.db`（WAL，约 0.9GB）
- 5 分钟缓存：`/srv/finhub/data/intraday.sqlite3`（参数高原用；来自旧 grid 项目 `.cache/intraday.sqlite3`）
- 备份：`/srv/finhub/backup/finhub-YYYYMMDD-HHMMSS.db` 与 `intraday-*.sqlite3`，自动清理到最近
  `FINHUB_BACKUP_KEEP` 份（默认 7；服务器设 3，约 3 天，主库 ~1GB/份）
- 日志：`/srv/finhub/data/logs/`（手动同步）与 `journalctl -u finhub-*`
- 数据表：`instrument`、`bar_daily`、`stock_cap`、`metric`、`cb_profile`、`screen_run/screen_result/screen_state`、
  `etf_profile/etf_share/etf_nav`、`index_weight/index_member/index_close`、`trade_calendar`、
  `etf_flow_signal/etf_flow_day`、`overlap_pair/overlap_matrix`、`dragon_tiger_*`、
  `users`、`user_session`、`user_notify_setting`、`active_grid`、`notify_log`、
  `juejin_batch/juejin_candidate_result/juejin_paper_track/juejin_sim_snapshot`、
  `job_run/job_lock`、`source_status`、`audit_log`、`csrf_token`

同步管线已完全脱离旧系统运行，不再读取任何外部过渡期旧库。

## 回滚

代码回滚：使用 `/srv/finhub/backup/code-<时间戳>.tgz`（或 `auto-deploy.sh` 自动回滚至上一可用提交）后重启 `finhub.service`。

数据库回滚：把 `/srv/finhub/backup/` 中对应时间的文件复制回 `data/finhub.db`，再 `systemctl restart finhub`。

## 安全

- `finhub.service` 只监听 `127.0.0.1:8200`；公网入口 `https://reversion.top/` 由 nginx 直接反代，鉴权与 RBAC 由应用层内置多用户 Session（`FINHUB_AUTH_ENABLED=1`、`scrypt` 哈希、SHA-256 `token_hash`）负责；`/kb/`、`/capture/`、`/mcp` 继续保留各自的 `/_kb_check` 门禁。
- 启动时若 `FINHUB_HOST` 或 `finhub serve --host` 不是回环地址（`127.0.0.1`、`localhost`、`::1`），且没有 `FINHUB_ALLOW_LAN=1`，进程拒绝启动。不要把该变量设为 `0.0.0.0`，除非明确接受局域网直连。
- 写操作（触发同步/备份）需要登录 + `X-CSRF-Token`（页面自动下发，8 小时有效）。
- 密钥只在 `/etc/finhub/finhub.env`（root 600）；代码/前端/日志不含密钥。
- 应用设置 CSP、X-Frame-Options DENY、nosniff、Referrer-Policy；nginx 限流 10r/s、连接数 20。
- 静态资源无构建 hash，因此 `/static/` 使用 `Cache-Control: no-cache`，升级后普通刷新即可生效。

## 已知限制

1. 全市场筛选（约 8,700 标的）完整重算约 1.5 分钟，计算在独立 systemd 单元中执行，不阻塞 Web。
2. 腾讯日 K 不含成交额：`sync_live_bars` 对当日新交易日直接合并腾讯批量实时快照的真实成交额（`tencent:quote`，与市值同步共用一次拉取），历史缺失真实成交额的估算行（`tencent:est_amount`）由 `backfill_real_amounts` 通过 `fuyao.bars_batch`（每批 10 只、遇限流早停）自动补齐，且 `upsert_prefer_real_many` 保证估算行绝不覆盖已有真实成交额。
3. ETF 份额、指数权重仍来自交易所/指数公司公开文件，T+1 定稿；页面会显示每类资产自己的 `as_of`。
4. iFinD quantapi 仅作为单票行情/日K 的降级源，不做全市场批量（按单元格计费）。
5. **ATR 归一化参数高原**的 5 分钟数据优先使用旧项目缓存，缺长历史时由 BaoStock 拉取并写入
   `/srv/finhub/data/intraday.sqlite3`；BaoStock 不可用时自动降级到腾讯最近约 320 根。
   长历史缓存当前覆盖 `600000 / 601398 / 002026 / 002541 / 300888` 等，首次请求未缓存代码
   会增加 BaoStock 拉取时间（约 2–5 秒），之后走本地缓存。
   BaoStock 网络异常时可通过 `FINHUB_BAOSTOCK_ENABLED=0` 关闭长历史拉取。
6. 筛选结果只代表研究候选，不构成投资建议。

## 部署与升级（5 分钟回测 / 报告 / TPE）

本机（Windows）一键部署：

```powershell
cd D:\dsh_project\finacial\finhub
powershell -NoProfile -ExecutionPolicy Bypass -File deploy\deploy-remote.ps1
# 可选：-HostName root@139.224.231.53 -SkipSmoke
```

脚本做四件事：本地打包（排除 `data/`、`.venv/`、缓存）→ `scp` 到 `/tmp` →
服务器备份现有代码到 `/srv/finhub/backup/code-<时间戳>.tgz` 后覆盖 →
`pip install --no-deps -e .` → `systemctl restart finhub` →
运行 `deploy/smoke-deploy.sh` 冒烟。

- **冒烟内容**：`deploy/smoke-deploy.sh` 首先校验 `/api/v1/health` 与强制 C99 原生扩展（`_engine_c` / `_stats_c`），再请求 `/api/v1/auth/me`：当 `auth_enabled=1` 时断言未登录访问 `/api/v1/screener/assets` 返回 **HTTP 401**，并在 `has_users=1` 时通过 `finhub.cli user mint-smoke-session --username root --ttl 180` 签发临时 180s 会话执行受保护接口冒烟（脚本 `EXIT` trap 自动调用 `user revoke-session --token-stdin` 吊销）。默认运行轻量冒烟（`health` / `screener/assets` / `options` 含 `capabilities` / `trade-rules` 板块阈值 / 单次 `run` 含 `resolved` 与涨跌停诊断 / `report` 内置生成与下载 / 若 `heavy_backtest_enabled=0` 则校验 403 门禁 / 前端资源 token / `systemd active`），避免每次自动发版在 2C2G 上拉满 CPU；传入 `bash deploy/smoke-deploy.sh --full` 可额外回归 `optimize (TPE)` 与 `plateau (grid/tpe)`；
  输出 `SMOKE OK` 才算成功。
  `options` 的默认 `price_limit_pct` 必须是 `null`（按板块自动推导）。
  `trade-rules` 不读 5 分钟缓存，断言 `600000`/`000001` = `9.9`、
  `300750`/`688981` = `19.9`、`830799`/`430047` = `29.9`，以及未知 `999999`
  降级主板 `9.9`（`board_detected=false`）和显式 `5.0` 不被板块默认值覆盖。
  对主板 `600000` 的 `/run` 断言 `resolved.price_limit_pct == 9.9`，且与
  `config.price_limit_pct` / `context.price_limit_pct` 一致。源码在 `src/finhub/`
  （不是 `source/`）。前端是已提交的 React/Vite 构建：冒烟解析 `index.html` 里的
   `./static/assets/index-*.js` 与 CSS，确认资源返回 200，并在包内查找
   `backtest5m/run`、`backtest5m/report`、`backtest5m/optimize`、`/api/v1/ops/`。
   不再检查已删除的 `static/js/api.js`。
- **回滚**：`ssh root@139.224.231.53 'cd /srv/finhub && tar xzf backup/code-<时间戳>.tgz && systemctl restart finhub'`。
- **可选依赖与生产保护**：生产环境（`APP_ENV=production`）默认配置 `FINHUB_HEAVY_BACKTEST_ENABLED=1` 与 `FINHUB_QUANTSTATS_ENABLED=0`：线上开启单人串行保护的参数高原/搜索，同时保持零依赖内置自包含报告（`engine="builtin"`），不在 2C2G 服务器安装 `optuna` / `quantstats`（及 `matplotlib`）。如需关闭线上重计算，可在 `/etc/finhub/finhub.env` 将 `FINHUB_HEAVY_BACKTEST_ENABLED` 设为 `0` 并重启服务（`/plateau` 与 `/optimize` 即返回 HTTP 403）。
- **参数高原扫描**：`sampler=tpe`（默认）每个窗口只回测 `n_trials` 个候选（默认 24），
  热力图稀疏但 21×4 网格实测省 84% 墙钟时间；`sampler=grid` 穷举（热力图完整）。
- **报告文件**：写到 `/srv/finhub/data/reports/backtest5m-<code>-<start>-<end>.html`，由
  `GET /api/v1/backtest5m/report/{file_name}` 同源下载（文件名白名单校验）。
- **nginx 超时**：`deploy/nginx-finhub.conf` 的 `proxy_read_timeout/send_timeout` 已调到 600s，
  覆盖参数搜索与高原的同步等待；改完需 `nginx -t && systemctl reload nginx`。
- **Python 环境**：服务器 venv 为 Python 3.14；新增模块已用服务器解释器实测导入通过。

## 自动部署（GitHub push → 云服务器）

`main` 分支一有新提交（排除 `[skip ci]` 与 `chore(release):` 自动升版提交），**GitHub Actions SSH Push**（`.github/workflows/deploy.yml`）会自动 checkout 代码、使用 Node 22 执行 `npm ci && npm run typecheck && npm run build` 打包前端，再将 `src/finhub/web/` 打成压缩包并通过 SSH stdin（`ssh -T ... < web-dist.tar.gz`）流式推包连接生产主机触发部署，并在 Actions 页面展示部署状态（绿灯/红灯）。`src/finhub/web/` 已列入 `.gitignore`、不再提交至 Git。

- **安全与日志脱敏**：专用部署私钥与主机指纹存放在 GitHub Secrets（`DEPLOY_HOST`、`DEPLOY_USER`、`DEPLOY_HOST_KEY`、`DEPLOY_SSH_KEY`），服务端 `authorized_keys` 通过 `restrict,command="/srv/finhub/deploy/auto-deploy.sh --ci"` 锁死只能执行受控部署脚本；`--ci` 模式仅向 Actions 输出脱敏状态行（`DEPLOY_STATUS=OK/UP_TO_DATE/FAILED`），服务器路径、端口与详细堆栈只写入服务器本地 `autodeploy.log`。`auto-deploy.sh` 从 SSH stdin 流式接收预构建前端静态压缩包并原子解压至 `FINHUB_WEB_ROOT`（未传入时仍向后兼容本地静态目录）；PR 门禁 `multi-agent-gate.yml` 与自动部署 `deploy.yml` 均已接入 Node 22 自动执行 `npm ci && npm run typecheck && npm run build`。
- **可选轮询兜底**：原 60 秒轮询定时器 `finhub-autodeploy.timer` 已停止并移除，如需恢复轮询可运行 `sudo bash /srv/finhub/deploy/install-autodeploy.sh`。

| 组件 | 位置 |
|---|---|
| GitHub Actions 发布流 | `.github/workflows/deploy.yml` |
| 部署/回滚脚本 | `/srv/finhub/deploy/auto-deploy.sh`（CI 传 `--ci`） |
| 轮询定时器（可选兜底） | `finhub-autodeploy.timer` → `finhub-autodeploy.service`（`install-autodeploy.sh --disable` 可移除） |
| 安装脚本 | `/srv/finhub/deploy/install-autodeploy.sh` |
| 日志 | `/srv/finhub/data/logs/autodeploy.log`（另见 `journalctl -u finhub-autodeploy`） |
| 状态 | `/srv/finhub/data/autodeploy.state`（上次部署失败的提交） |
| 代码备份 | `/srv/finhub/backup/code-<时间戳>-autodeploy.tgz`（整仓快照，排除 `.git/.venv/data/backup`；保留最近 5 份） |

一次部署的顺序：`git fetch` → 比对 `HEAD` 与 `origin/main` → 备份代码（整仓快照）→ `git reset --hard` →
`pip install --no-deps -e .` → 同步 `deploy/*.service|*.timer` 到 `/etc/systemd/system` 并
`daemon-reload` → 若通过 stdin 传入前端压缩包则原子解压至 `FINHUB_WEB_ROOT` → 校验 `FINHUB_WEB_ROOT` 下存在 `index.html` → `systemctl restart finhub` →
等 `/api/v1/health` 通过 → `deploy/smoke-deploy.sh` 冒烟（失败时若回滚后缺失 `index.html` 会从备份包恢复）。

### 代码目录结构变更（如 `finhub/` → `src/finhub/`）

- 单元文件里的 `Environment=PYTHONPATH=/srv/finhub/src` 与 `ExecStart` 随仓库演进，自动部署会把
  `deploy/*.service|*.timer` 同步到 `/etc/systemd/system` 并 `daemon-reload`；**回滚时也会同步回旧单元**，
  避免"新单元 + 旧代码"或"旧单元 + 新代码"导致 import 失败。
- **环境变量不在仓库里**：目录迁移后需要手动把 `/etc/finhub/finhub.env` 的 `FINHUB_WEB_ROOT`
  改成新路径（当前为 `/srv/finhub/src/finhub/web`），否则 health 仍是 ok、但静态资源 404，
  冒烟会在"前端资源 token"处失败。部署脚本会在重启前预检该路径，缺 `index.html` 时直接判失败并回滚。
- 备份改为整仓快照，不再写死源码目录名，后续再调整目录结构也不会因为 `tar` 找不到目录而放弃部署。

- **成功**：清除失败记录，清理旧备份。
- **失败**（重启 / 健康检查 / 冒烟任一不过）：自动 `git reset --hard` 回滚到部署前的提交并重启，
  把失败提交写入 `autodeploy.state`；**同一个提交不会每分钟重试**，等下一个新提交或手动 `--retry`。
- **跳过的情况**：存在 `data/autodeploy.hold`；服务器工作区有未提交修改（例如用
  `deploy-remote.ps1` 手动推过代码）；`finhub-screen/track/dragon/backup` 正在运行
  （避免打断同步任务），下一分钟再部署。

常用命令：

```bash
systemctl status finhub-autodeploy.timer
systemctl list-timers finhub-autodeploy.timer --no-pager
journalctl -u finhub-autodeploy -n 50 --no-pager
tail -n 80 /srv/finhub/data/logs/autodeploy.log

cd /srv/finhub
bash deploy/auto-deploy.sh --status    # HEAD / origin / 上次失败 / hold / 定时器
bash deploy/auto-deploy.sh --check     # 只报告落后几个提交，不部署
bash deploy/auto-deploy.sh             # 立即部署一次（无新提交则静默退出）
bash deploy/auto-deploy.sh --retry     # 清除失败记录后重试
bash deploy/auto-deploy.sh --force     # 忽略 hold / 脏工作区 / 失败记录
sudo bash deploy/auto-deploy.sh --self-test   # 自检：故意判失败，验证回滚链路（不写失败状态）
```

暂停 / 恢复：

```bash
sudo systemctl stop finhub-autodeploy.timer                 # 停定时器
touch /srv/finhub/data/autodeploy.hold && sudo systemctl start finhub-autodeploy.timer
rm -f /srv/finhub/data/autodeploy.hold                      # 恢复

sudo bash deploy/install-autodeploy.sh            # 安装/更新定时器（幂等）
sudo bash deploy/install-autodeploy.sh --disable  # 彻底停用并移除单元
```

注意：

1. 自动部署以 GitHub `main` 为唯一来源。手动 `deploy-remote.ps1` 会把未提交的本地改动直接
   `scp` 上去，服务器工作区因此变“脏”，自动部署会**跳过**而不是覆盖；正式发布请走 `git push`。
2. 默认 `smoke-deploy.sh` 已改为轻量冒烟（跳过高 CPU 的 `optimize` 与 `plateau`），常规发版约数秒完成、重启约 3–5 秒不可用；仅在显式运行 `bash deploy/smoke-deploy.sh --full` 时才会压测全量参数搜索。
3. 回滚只回滚代码，不回滚数据库（数据库回滚见「回滚」一节）。
4. 目录结构大改（如引入 `src/` 布局）时，仓库内的单元会随部署自动同步，但
   `/etc/finhub/finhub.env` 的路径类变量（`FINHUB_WEB_ROOT` 等）需要人工同步。

上线记录：2026-11-26 23:07 在 `remote-donkey` 启用；实测 `git push` 后约 1 分钟内自动部署，
备份 + 重启 + 冒烟约 25 秒完成。

迁移记录：2026-12-04 仓库改为 `src/finhub/` 布局。首次部署因 `FINHUB_WEB_ROOT` 仍指向
`/srv/finhub/finhub/web` 导致静态资源 404、冒烟失败并自动回滚。随后把环境变量改为
`/srv/finhub/src/finhub/web`，并给部署脚本补上「整仓备份 + 单元同步 + web root 预检」。
