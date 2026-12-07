# finhub

A股研究工具整合版：**网格标的筛选 / 单票网格参数与回测 / 主力追踪（ETF 申赎 + 龙虎榜）/ 指数重叠**。

线上入口：**<http://139.224.231.53/hub/>**（复用知识库登录，未登录会 302 到 `/kb/login`；旧入口 `/`、`/screener/`、`/ashare/` 保持不变作为回滚路径）。

![总览](docs/screenshots/overview.png)

| 网格筛选 | 网格分析 |
|---|---|
| ![筛选](docs/screenshots/screener.png) | ![网格分析](docs/screenshots/grid.png) |

| ATR 归一化参数高原（实验） | 5 分钟回测（单次 + 参数高原） |
|---|---|
| ![参数高原](docs/screenshots/plateau.png) | ![5分钟回测](docs/screenshots/backtest-plateau.png) |

| 主力追踪 | ETF 重叠 |
|---|---|
| ![追踪](docs/screenshots/track.png) | ![重叠](docs/screenshots/overlap.png) |

- 后端：FastAPI + SQLite(WAL) + 原生 numpy 计算，模块化单体（api / services / core / sources / parsing / db / web）。
  - `core/plateau.py`：ATR 归一化参数高原（旧 grid 实验模块移植），5 分钟触线撮合、k 扫描、孤岛剔除、先验带、留出验证、四种锚定策略对照。
  - `core/metrics_canonical.py`：跨页面唯一指标口径（年化波动、ATR%、涨跌幅），筛选/分析/CSV 同源同单位。
  - `backtest5m/`：**完全独立**的 5 分钟历史回测与滚动参数高原；只读本地 5m SQLite，不 import core/services/sources/web；T+1、佣金/印花税、一字板涨跌停、滑点、止损、无未来函数。
    - `optimizer.py`：optuna TPE 参数搜索（未装 optuna 自动退化为确定性网格），`/backtest5m/optimize`；参数高原默认 `sampler=tpe`（每窗口 24 次回测，实测比 84 格穷举快 84%），`sampler=grid` 保留完整热力图。
    - `report.py`：绩效 HTML 报告，默认 `engine=auto` 优先 quantstats（Sharpe/Sortino/Calmar + 回撤曲线 + 月度热力），未装 quantstats 时回退内置自包含渲染，`/backtest5m/report`。
    - `tests/test_backtest5m_rules.py` + `scripts/crosscheck_rules.py`：A 股规则黄金用例（T+1/费用/印花税/涨跌停/滑点）。
  - `sources/intraday.py`：5 分钟 provider 链 BaoStock 长历史 → 东方财富最近约 31 个交易日 → 腾讯最近 320 根；BaoStock 异常时自动降级。
- 前端：源码位于 `frontend/`（React 18 + TypeScript + Vite + Tailwind CSS + ECharts + 本地字体），Vite 预构建离线静态产物输出至 `src/finhub/web/`（由 `.gitignore` 忽略、不再入库，GitHub Actions CI/CD 自动构建并推包部署，零外部 CDN、生产运行期无需 Node.js），支持顶部单行固定导航与日/夜主题切换；八个主导航页 + `#/backtest` 兼容入口（共 9 条 Hash 路由，含「区间复盘」与「网格百科」）。
- 数据源：腾讯行情（实时/日K）、fuyao（日K/龙虎榜/快照）、iFinD quantapi（可选降级）、交易所与指数公司公开文件。
- 部署：`/srv/finhub` + systemd `finhub.service` + nginx `/hub/`（复用知识库登录门禁）。

## 快速开始（开发）

```bash
cd finhub
python -m venv .venv
.venv/bin/pip install -e ".[dev]"
(cd frontend && npm ci && npm run build)
.venv/bin/python -m finhub.cli initdb
.venv/bin/python -m finhub.cli serve --port 8200
# 打开 http://127.0.0.1:8200/
```

## 迁移旧数据

```bash
.venv/bin/python -m finhub.cli migrate \
  --screener-db /srv/grid-screener/data/grid_screener.db \
  --ashare-db /srv/ashare/state/ashare.db \
  --ashare-www /srv/ashare/www/ashare/data
```

迁移会重建筛选结果与 ETF 申赎/重叠物化表；旧服务不动，可随时回滚。

## 同步

```bash
.venv/bin/python -m finhub.cli sync screen   # 增量日K → 重算筛选
.venv/bin/python -m finhub.cli sync track    # 增量份额/净值/权重 → 重建信号
.venv/bin/python -m finhub.cli sync overlap  # 指数权重 → 重建重叠矩阵
.venv/bin/python -m finhub.cli sync dragon   # 龙虎榜
.venv/bin/python -m finhub.cli sync all
.venv/bin/python -m finhub.cli backup
```

## 配置

环境变量见 `deploy/finhub.env.example`；生产放 `/etc/finhub/finhub.env`（600）。密钥只从环境变量读取。

## 测试

```bash
.venv/bin/python -m pytest -q
```

## 架构 / API / 手册

- `docs/product/PRD.md` & `docs/product/USER_GUIDE.md` & `docs/product/ROADMAP.md`
- `docs/technical/ARCHITECTURE.md`
- `docs/technical/ARCHITECTURE.svg`（可重生成：`python scripts/gen_architecture.py`）
- `docs/technical/TECH-ARCHITECTURE.md`（技术架构导读：分层/数据流/开源项目/术语表）
- `docs/technical/API_SPEC.md`
- `docs/technical/METRIC-SOURCES.md`（跨页面指标来源与单位）
- `docs/technical/backtest5m.md`（独立 5 分钟回测口径）
- `docs/technical/RQALPHA-CHECKLIST.md`（A 股规则与 RQAlpha 对齐清单）
- `docs/technical/DEPLOYMENT.md`
- `docs/reports/qa-summary.md` & `docs/reports/security-audit.md`
- 代码模块边界：`src/finhub/api` → `src/finhub/services` → `src/finhub/core` → `src/finhub/parsing` / `src/finhub/sources` → `src/finhub/db`。

## 免责声明

研究工具，不构成投资建议；历史回测不代表未来收益。
