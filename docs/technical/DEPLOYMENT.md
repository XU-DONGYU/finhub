# finhub 运维手册

## 访问

- 新工作台：`http://139.224.231.53/hub/`（**需要登录**，未登录会 302 到 `/kb/login?next=/hub/`）
- 旧入口保持不动：`/`（旧 grid 分析器）、`/screener/`（旧筛选器）、`/ashare/`（旧看板）
- 健康检查（服务器本机）：`curl http://127.0.0.1:8200/api/v1/health`

## 服务与定时器

```bash
systemctl status finhub.service
systemctl restart finhub.service
systemctl status finhub-screen.timer finhub-track.timer finhub-dragon.timer finhub-backup.timer
systemctl list-timers --all 'finhub*'
```

| 单元 | 时间 | 内容 |
|---|---|---|
| `finhub-screen.timer` | 周一至周五 16:52 | 回填旧筛选器日K + 腾讯补新K线 → 重算四类资产筛选 |
| `finhub-track.timer` | 周二至周六 08:45 | 旧 ashare 份额/净值/权重 → 重建 ETF 申赎信号与指数重叠 |
| `finhub-dragon.timer` | 周一至周五 18:30 | fuyao 龙虎榜（全部/机构/游资） |
| `finhub-backup.timer` | 每天 03:40 | SQLite 备份，保留最近 7 份 |

手动执行：

```bash
cd /srv/finhub
set -a; . /etc/finhub/finhub.env; set +a
.venv/bin/python -m finhub.cli sync screen
.venv/bin/python -m finhub.cli sync track
.venv/bin/python -m finhub.cli sync dragon
.venv/bin/python -m finhub.cli sync all
.venv/bin/python -m finhub.cli backup
```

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
- 备份：`/srv/finhub/backup/finhub-YYYYMMDD-HHMMSS.db` 与 `intraday-*.sqlite3`，自动清理到最近 7 份
- 日志：`/srv/finhub/data/logs/`（手动同步）与 `journalctl -u finhub-*`
- 数据表：`instrument`、`bar_daily`、`metric`、`screen_run/screen_result/screen_state`、
  `etf_share/etf_nav`、`index_weight/index_member`、`etf_flow_signal/etf_flow_day`、
  `overlap_pair/overlap_matrix`、`dragon_tiger_*`、`job_run`、`source_status`

旧库仍被同步管线读取（过渡期）：
`/srv/grid-screener/data/grid_screener.db`、`/srv/ashare/state/ashare.db`。
旧服务停掉后，`sync screen` 的日K回填会失效，需改为 fuyao Market Dumps / iFinD 批量接口（架构已预留 `sources` 适配层）。

## 回滚

新应用只占用 `/hub/`，旧应用全部保留。回滚只需：

```bash
systemctl stop finhub.service finhub-screen.timer finhub-track.timer finhub-dragon.timer finhub-backup.timer
# 如需彻底移除 nginx 入口，注释 /etc/nginx/sites-available/grid 里的 finhub include
# 旧入口 /、/screener/、/ashare/ 未改动，仍然可用
```

数据库回滚：把 `/srv/finhub/backup/` 中对应时间的文件复制回 `data/finhub.db`，再 `systemctl restart finhub`。

## 安全

- `finhub.service` 只监听 `127.0.0.1:8200`；公网入口只有 nginx `/hub/`，复用 `/_kb_check` 登录。
- 启动时若 `FINHUB_HOST` 或 `finhub serve --host` 不是回环地址（`127.0.0.1`、`localhost`、`::1`），且没有 `FINHUB_ALLOW_LAN=1`，进程拒绝启动。不要把该变量设为 `0.0.0.0`，除非明确接受局域网直连。
- 写操作（触发同步/备份）需要登录 + `X-CSRF-Token`（页面自动下发，8 小时有效）。
- 密钥只在 `/etc/finhub/finhub.env`（root 600）；代码/前端/日志不含密钥。
- 应用设置 CSP、X-Frame-Options DENY、nosniff、Referrer-Policy；nginx 限流 10r/s、连接数 20。
- 静态资源无构建 hash，因此 `/static/` 使用 `Cache-Control: no-cache`，升级后普通刷新即可生效。

## 已知限制

1. 全市场筛选（约 8,700 标的）完整重算约 1.5 分钟，计算在独立 systemd 单元中执行，不阻塞 Web。
2. 腾讯日 K 不含成交额：新交易日成交额用 `成交量×收盘价` 估算，旧 screener 次日写入真实值后由 30 天回填覆盖。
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
`pip install --no-deps -e .`（可选装 `optuna`）→ `systemctl restart finhub` →
运行 `deploy/smoke-deploy.sh` 冒烟。

- **冒烟内容**：options / run（含 `price_limit_pct` 与涨跌停诊断）/ report（生成 + 下载）/
  optimize（TPE）/ plateau / 前端资源 token / systemd active；输出 `SMOKE OK` 才算成功。
- **回滚**：`ssh root@139.224.231.53 'cd /srv/finhub && tar xzf backup/code-<时间戳>.tgz && systemctl restart finhub'`。
- **可选依赖**：`optuna` 由部署脚本安装（缺失时 `/optimize` 与 `sampler=tpe` 自动退化为网格穷举）；
  `quantstats` 已安装在服务器（报告默认 `engine="auto"` → 优先 quantstats，未安装/异常时自动回退内置）。
- **参数高原扫描**：`sampler=tpe`（默认）每个窗口只回测 `n_trials` 个候选（默认 24），
  热力图稀疏但 21×4 网格实测省 84% 墙钟时间；`sampler=grid` 穷举（热力图完整）。
- **报告文件**：写到 `/srv/finhub/data/reports/backtest5m-<code>-<start>-<end>.html`，由
  `GET /api/v1/backtest5m/report/{file_name}` 同源下载（文件名白名单校验）。
- **nginx 超时**：`deploy/nginx-finhub.conf` 的 `proxy_read_timeout/send_timeout` 已调到 600s，
  覆盖参数搜索与高原的同步等待；改完需 `nginx -t && systemctl reload nginx`。
- **Python 环境**：服务器 venv 为 Python 3.14；新增模块已用服务器解释器实测导入通过。

## 自动部署（GitHub push → 云服务器）

`main` 分支一有新提交，服务器会在 **1 分钟内**自动部署。实现方式是服务器侧轮询
`origin/main`（复用已有的部署密钥），不需要 GitHub 回调地址，也不需要往仓库里放 Secret。

| 组件 | 位置 |
|---|---|
| 轮询/部署脚本 | `/srv/finhub/deploy/auto-deploy.sh` |
| 定时器 | `finhub-autodeploy.timer` → `finhub-autodeploy.service`（每 60 秒） |
| 安装脚本 | `/srv/finhub/deploy/install-autodeploy.sh` |
| 日志 | `/srv/finhub/data/logs/autodeploy.log`（另见 `journalctl -u finhub-autodeploy`） |
| 状态 | `/srv/finhub/data/autodeploy.state`（上次部署失败的提交） |
| 代码备份 | `/srv/finhub/backup/code-<时间戳>-autodeploy.tgz`（整仓快照，排除 `.git/.venv/data/backup`；保留最近 10 份） |

一次部署的顺序：`git fetch` → 比对 `HEAD` 与 `origin/main` → 备份代码（整仓快照）→ `git reset --hard` →
`pip install -e .`（缺 `optuna` 时补装）→ 同步 `deploy/*.service|*.timer` 到 `/etc/systemd/system` 并
`daemon-reload` → 校验 `FINHUB_WEB_ROOT` 下存在 `index.html` → `systemctl restart finhub` →
等 `/api/v1/health` 通过 → `deploy/smoke-deploy.sh` 冒烟。

### 代码目录结构变更（如 `finhub/` → `src/finhub/`）

- 单元文件里的 `Environment=PYTHONPATH=/srv/finhub/src` 与 `ExecStart` 随仓库演进，自动部署会把
  `deploy/*.service|*.timer` 同步到 `/etc/systemd/system` 并 `daemon-reload`；**回滚时也会同步回旧单元**，
  避免"新单元 + 旧代码"或"旧单元 + 新代码"导致 import 失败。
- **环境变量不在仓库里**：目录迁移后需要手动把 `/etc/finhub/finhub.env` 的 `FINHUB_WEB_ROOT`
  改成新路径（当前为 `/srv/finhub/src/finhub/web`），否则 health 仍是 ok、但静态资源 404，
  冒烟会在"前端资源 token"处失败。部署脚本会在重启前预检该路径，缺 `index.html` 时直接判失败并回滚。
- 备份改为整仓快照，不再写死源码目录名，后续再调整目录结构也不会因为 `tar` 找不到目录而放弃部署。

预检与单元同步的失败语义（与 `tests/deploy/` 回归测试一一对应）：

| 场景 | 行为 |
|---|---|
| `FINHUB_WEB_ROOT` 指向旧路径 / 缺 `index.html` | `FAILED=1`，不执行前向重启，直接回滚 |
| `/etc/finhub/finhub.env` 语法错误 | `FAILED=1`，不执行前向重启；不会因 `|| true` 静默跳过 |
| `.venv/bin/python` 存在但 `Settings.from_env()` 抛异常 | `FAILED=1`，不执行前向重启 |
| `.venv/bin/python` 不存在 | 记 `warn: ... 跳过 web root 预检` 后继续（保持旧行为） |
| 单元安装或 `daemon-reload` 失败 | `FAILED=1`，跳过前向重启并回滚，避免用未生效的单元重启 |
| 回滚时 `git reset --hard` 失败 | 只记录人工介入；**不同步单元、不重启**，避免"半新半旧"工作树 |
| `pull-deploy.sh` / `deploy-remote.ps1` 重启失败 | 用覆盖前的单元备份恢复 + `daemon-reload`，再重启旧代码 |

- **成功**：清除失败记录，清理旧备份。
- **失败**（重启 / 健康检查 / 冒烟任一不过）：自动 `git reset --hard` 回滚到部署前的提交并重启，
  把失败提交写入 `autodeploy.state`；**同一个提交不会每分钟重试**，等下一个新提交或手动 `--retry`。
- **跳过的情况**：存在 `data/autodeploy.hold`；服务器工作区有未提交修改（例如用
  `deploy-remote.ps1` 手动推过代码）；`finhub-screen/track/dragon/backup` 正在运行
  （避免打断同步任务），下一分钟再部署。

### 部署脚本回归测试

部署脚本的故障模式用离线 pytest 覆盖，不需要 root、网络或真实 `/etc/systemd/system`：
每个用例在临时目录建 git 仓库（本地 bare remote），用 `PATH` 前置的 fake
`systemctl`/`curl`/`sleep`/`git` 记录调用，并通过 `FINHUB_REPO`、`FINHUB_SYSTEMD_DIR`、
`FINHUB_ENV_FILE`、`FINHUB_AUTODEPLOY_LOCK` 指向临时路径。

```bash
bash tests/deploy/run-all.sh          # 等价于 python -m pytest -q tests/deploy
```

覆盖：整仓备份排除规则、单元缺失/相同/不同/无单元/`daemon-reload` 失败、
web root 预检的旧路径/env 语法错误/Python 执行失败/Python 缺失、回滚 `git reset` 失败、
`pull-deploy.sh` 与 `deploy-remote.ps1` 远端模板的单元回滚、安装清单与 glob 一致性、
`deploy-remote.ps1` 的 UTF-8 BOM。新增 systemd 单元时无需改测试：安装与同步共用
`deploy/*.service|*.timer` glob，清单一致性用例会自动断言"仓库单元 == 已安装单元"。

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
2. 冒烟会跑 `/run`、`/report`、`/optimize`、`/plateau`，CPU 占用较高（约 1–2 分钟）；
   交易时段频繁推送会有短时负载，每次重启约 3–5 秒不可用。
3. 回滚只回滚代码，不回滚数据库（数据库回滚见「回滚」一节）。
4. 目录结构大改（如引入 `src/` 布局）时，仓库内的单元会随部署自动同步，但
   `/etc/finhub/finhub.env` 的路径类变量（`FINHUB_WEB_ROOT` 等）需要人工同步。

上线记录：2026-11-26 23:07 在 `remote-donkey` 启用；实测 `git push` 后约 1 分钟内自动部署，
备份 + 重启 + 冒烟约 25 秒完成。

迁移记录：2026-12-04 仓库改为 `src/finhub/` 布局。首次部署因 `FINHUB_WEB_ROOT` 仍指向
`/srv/finhub/finhub/web` 导致静态资源 404、冒烟失败并自动回滚。随后把环境变量改为
`/srv/finhub/src/finhub/web`，并给部署脚本补上「整仓备份 + 单元同步 + web root 预检」。
