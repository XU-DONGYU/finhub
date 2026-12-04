"""生成 finhub 架构图（自包含 SVG + Mermaid 源码）。

架构图的**左侧自上而下就是代码分层**（与 ``docs/TECH-ARCHITECTURE.md``
§1.1 的分层职责表一一对应），右侧依次是外部数据源、独立回测子系统、
部署运行环境（支撑信息，不是代码层）。

用法::

    python scripts/gen_architecture.py

输出：
- ``docs/ARCHITECTURE.svg`` —— 自包含矢量架构图（无外部字体/图片依赖）
- ``docs/ARCHITECTURE.mmd`` —— 同一结构的 Mermaid 源码（便于在 Markdown 中复用）

脚本只用标准库；改模块或分层时改下方数据表即可重新生成。
"""
from __future__ import annotations

import json
from pathlib import Path
from xml.sax.saxutils import escape

ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / "docs" / "technical"

WIDTH, HEIGHT = 1480, 910
FONT = "'Microsoft YaHei','Noto Sans SC','PingFang SC',sans-serif"

BG = "#f7f9fc"
INK = "#1f2937"
MUTED = "#5b6675"
LINE = "#c3ccda"
ACCENT = "#0f766e"
ACCENT_BG = "#e6f4f1"
DATA_BG = "#eef4ff"
DATA_LINE = "#93b4f0"


class Svg:
    def __init__(self) -> None:
        self.parts: list[str] = []

    def rect(self, x, y, w, h, *, fill="#ffffff", stroke=LINE, rx=10, width=1.2, dash=None):
        extra = f' stroke-dasharray="{dash}"' if dash else ""
        self.parts.append(
            f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{rx}" '
            f'fill="{fill}" stroke="{stroke}" stroke-width="{width}"{extra}/>'
        )

    def text(self, x, y, value, *, size=13, fill=INK, weight="normal", anchor="start"):
        self.parts.append(
            f'<text x="{x}" y="{y}" font-family="{FONT}" font-size="{size}" '
            f'fill="{fill}" font-weight="{weight}" text-anchor="{anchor}">'
            f"{escape(value)}</text>"
        )

    def arrow(self, x1, y1, x2, y2, *, color=MUTED, width=1.6):
        self.parts.append(
            f'<path d="M{x1},{y1} L{x2},{y2}" stroke="{color}" stroke-width="{width}" '
            'fill="none" marker-end="url(#arrow)"/>'
        )

    def chip(self, x, y, w, h, title, sub="", *, fill="#ffffff", stroke=LINE):
        self.rect(x, y, w, h, fill=fill, stroke=stroke, rx=8)
        self.text(x + 10, y + 18, title, size=12, weight="600")
        if sub:
            self.text(x + 10, y + 34, sub, size=10.5, fill=MUTED)

    def section(self, x, y, w, h, title, *, fill="#fbfdff", stroke=LINE):
        self.rect(x, y, w, h, fill=fill, stroke=stroke, rx=14)
        self.text(x + 16, y + 24, title, size=14, weight="700")

    def layer(self, x, y, w, h, index, title, package, modules, *, fill="#ffffff",
              stroke=LINE, extra=None):
        self.rect(x, y, w, h, fill=fill, stroke=stroke, rx=10)
        self.text(x + 16, y + 24, f"{index} {title}", size=13.5, weight="700")
        self.text(x + w - 16, y + 24, package, size=11, fill=MUTED, anchor="end")
        self.text(x + 16, y + 46, modules, size=11.5, fill=MUTED)
        if extra:
            self.text(x + 16, y + 64, extra, size=11.5, fill=MUTED)

    def render(self) -> str:
        defs = (
            '<defs><marker id="arrow" viewBox="0 0 10 10" refX="9" refY="5" '
            'markerWidth="7" markerHeight="7" orient="auto-start-reverse">'
            f'<path d="M0,0 L10,5 L0,10 z" fill="{MUTED}"/></marker></defs>'
        )
        head = (
            f'<svg xmlns="http://www.w3.org/2000/svg" width="{WIDTH}" height="{HEIGHT}" '
            f'viewBox="0 0 {WIDTH} {HEIGHT}" role="img" aria-label="finhub 架构图">'
        )
        return head + defs + "".join(self.parts) + "</svg>"


def build() -> str:
    s = Svg()
    s.rect(0, 0, WIDTH, HEIGHT, fill=BG, stroke=BG, rx=0)
    s.text(40, 40, "finhub 平台架构（代码分层视图）", size=24, weight="700")
    s.text(40, 64, "左侧自上而下 = 代码分层（与 TECH-ARCHITECTURE §1.1 表一致）；右侧为外部数据源 / 独立子系统 / 部署环境", size=12.5, fill=MUTED)

    # ---------------------------------------------------------- 左侧：代码分层
    left_x, left_w = 40, 880
    layers = [
        (
            "显示层 · finhub/web",
            "web/static",
            "index.html · 7 页 Hash 路由 · 原生 ES Modules（api / ui / charts / format / memory）",
            None,
        ),
        (
            "接口层 · finhub/api",
            "api/",
            "app.py（CSP / CSRF / GZip / 静态 no-cache）· routers/*（overview / screener / grid / backtest / track / overlap / ops）· schemas",
            None,
        ),
        (
            "应用层 · finhub/services",
            "services/",
            "sync · screening · analysis · market · plateau · tracking · jobs · ops · cache",
            None,
        ),
        (
            "核心层 · finhub/core（纯计算，不碰网络 / DB / FastAPI）",
            "core/",
            "indicators_stats/vol · metrics_canonical · grid_engine/backtest · plateau · screen_rules/config · cb_engine · etf_flow · overlap · risk",
            None,
        ),
        (
            "适配层 · finhub/sources（数据源协议与实现）",
            "sources/",
            "base 协议 · http（超时 / 重试 / 限速）· registry（能力链 / 熔断）· tencent · fuyao · ifind · intraday（BaoStock → 东财 → 腾讯）",
            None,
        ),
        (
            "解析层 · finhub/parsing（响应 / 文件 → 领域对象）",
            "parsing/",
            "symbols（代码归一化 / thscode）· tencent / fuyao / ifind 响应解析 · files（交易所 / 指数 Excel、CSV）",
            None,
        ),
        (
            "数据层 · finhub/db（SQLite WAL，Repository / UnitOfWork）",
            "db/",
            "connection（连接 / PRAGMA / 备份）· migrations（schema_version）· repositories（行情 / 筛选 / 跟踪 / 运维）",
            "存储文件：data/finhub.db · data/intraday.sqlite3 · data/reports/*.html",
        ),
    ]
    y = 96
    for index, (title, package, modules, extra) in enumerate(layers, start=1):
        fill = DATA_BG if index == 7 else "#ffffff"
        stroke = DATA_LINE if index == 7 else LINE
        s.layer(left_x, y, left_w, 78, index, title, package, modules, fill=fill,
                stroke=stroke, extra=extra)
        if index < len(layers):
            s.arrow(left_x + left_w // 2, y + 79, left_x + left_w // 2, y + 88)
        y += 90

    # ---------------------------------------------------------- 右侧：外部数据源
    right_x, right_w = 960, 480
    s.section(right_x, 96, right_w, 204, "外部数据源（REST / SDK）")
    external = [
        ("BaoStock", "5 分钟 / 日线 · 长历史"),
        ("东方财富 klt=5", "5 分钟 · 近 31 个交易日"),
        ("腾讯 mkline / 快照", "5 分钟 320 根 / 实时行情"),
        ("iFinD MCP", "当日 5 分钟 · 自然语言"),
        ("同花顺 fuyao REST", "日 K / 快照 / 龙虎榜"),
        ("交易所 / 指数文件", "ETF 份额 / 指数权重"),
    ]
    for index, (name, sub) in enumerate(external):
        col, row = index % 2, index // 2
        s.chip(right_x + 16 + col * 236, 128 + row * 52, 224, 44, name, sub,
               fill=ACCENT_BG if name in {"东方财富 klt=5", "iFinD MCP"} else "#ffffff",
               stroke=ACCENT if name in {"东方财富 klt=5", "iFinD MCP"} else LINE)

    # ---------------------------------------------------------- 右侧：独立子系统
    s.section(right_x, 316, right_w, 290, "独立子系统 finhub/backtest5m")
    pipeline = [
        ("data.py", "只读 SQLite 缓存"),
        ("grid.py", "ATR14 / 区间 / 等比网格"),
        ("engine.py", "T+1 / 费用 / 涨跌停 / 滑点"),
        ("metrics.py", "收益 / 回撤 / 风险指标"),
        ("service.py", "run_single / plateau / optimize"),
        ("router.py", "挂载 /api/v1/backtest5m/*"),
    ]
    for index, (name, sub) in enumerate(pipeline):
        col, row = index % 2, index // 2
        s.chip(right_x + 16 + col * 236, 348 + row * 52, 224, 44, name, sub)
    s.text(right_x + 16, 522, "optimizer.py：optuna TPE（缺包退化为网格）", size=11.5, fill=MUTED)
    s.text(right_x + 16, 544, "report.py：quantstats / 内置自包含 HTML", size=11.5, fill=MUTED)
    s.text(right_x + 16, 572, "不 import services/core/sources/web", size=11.5, fill=MUTED)

    # ---------------------------------------------------------- 右侧：部署
    s.section(right_x, 622, right_w, 168, "部署与运行环境（非代码层）")
    deploy_lines = [
        "nginx /hub/：登录门禁 /_kb_check · 限流 · 600s 超时",
        "uvicorn 127.0.0.1:8200（systemd finhub.service，MemoryMax=700M）",
        "timer：screen 16:52 / track 08:45 / dragon 18:30 / backup 03:40",
        "数据与备份：/srv/finhub/data · /srv/finhub/backup",
    ]
    for index, line in enumerate(deploy_lines):
        s.text(right_x + 16, 674 + index * 22, line, size=11.5, fill=MUTED)

    # ---------------------------------------------------------- 跨列连线（支撑关系）
    gap_x = left_x + left_w + 2   # 922
    s.arrow(right_x - 2, 300, gap_x, 465)   # 外部数据源 → 适配层
    s.arrow(right_x - 2, 470, gap_x, 645)   # backtest5m → 数据层（只读）
    s.arrow(right_x - 2, 410, gap_x, 225)   # backtest5m.router → 接口层

    # ---------------------------------------------------------- 页脚
    s.text(40, 850, "依赖方向：web → api → services → core → 适配层 / 解析层 → 数据层；backtest5m 独立成包，只经 data.py 只读缓存。", size=11.5, fill=MUTED)
    s.text(40, 872, "青色 = 近期新增/增强能力（东方财富 provider、optuna TPE、quantstats 报告、规则自检）。", size=11.5, fill=MUTED)
    s.text(40, 894, "口径：A 股 T+1；佣金最低 5 元；卖出印花税 0.05%；涨跌停按一字板（未指定时按标的板块自动，主板 9.9%/创业板等 19.9%/北交所 29.9%）；summary 优先 quantstats（252 日），缺包回退 243 日。", size=11.5, fill=MUTED)
    return s.render()


def mermaid() -> str:
    return """flowchart TB
  subgraph WEB[显示层 finhub/web]
    W1[index.html · Hash 路由 · ES Modules]
  end
  subgraph API[接口层 finhub/api]
    A1[app.py 中间件]
    A2[routers/*]
  end
  subgraph SVC[应用层 finhub/services]
    S1[sync/screening/analysis/market]
    S2[plateau/tracking/jobs/ops/cache]
  end
  subgraph CORE[核心层 finhub/core]
    C1[indicators · metrics_canonical]
    C2[grid/backtest/plateau/screen]
    C3[cb/etf_flow/overlap/risk]
  end
  subgraph ADAPT[适配层 finhub/sources]
    D1[base/http/registry]
    D2[tencent/fuyao/ifind/intraday]
  end
  subgraph PARSE[解析层 finhub/parsing]
    P1[symbols]
    P2[tencent/fuyao/ifind/files]
  end
  subgraph DB[数据层 finhub/db]
    DB1[connection/migrations/repositories]
    DB2[(finhub.db / intraday.sqlite3 / reports)]
  end
  subgraph EXT[外部数据源]
    X1[BaoStock]
    X2[东方财富 klt=5]
    X3[腾讯/新浪]
    X4[同花顺 fuyao REST]
    X5[iFinD MCP]
    X6[交易所/指数文件]
  end
  subgraph BT[独立子系统 backtest5m]
    B1[data/grid/engine/metrics]
    B2[service/optimizer/report/router]
  end
  subgraph OPS[部署与运行]
    O1[nginx /hub/ + 登录门禁]
    O2[uvicorn + systemd/timers]
  end
  WEB --> API --> SVC --> CORE
  CORE -.-> ADAPT
  ADAPT --> PARSE
  SVC --> DB
  BT --> DB
  BT -.-> API
  EXT --> ADAPT
  O1 --> API
  O2 --> O1
"""


def main() -> None:
    DOCS.mkdir(parents=True, exist_ok=True)
    svg = build()
    (DOCS / "ARCHITECTURE.svg").write_text(svg, encoding="utf-8")
    (DOCS / "ARCHITECTURE.mmd").write_text(mermaid(), encoding="utf-8")
    assert svg.count("<svg") == 1 and svg.count("</svg>") == 1
    print(json.dumps({
        "svg": str(DOCS / "ARCHITECTURE.svg"),
        "svg_bytes": len(svg.encode("utf-8")),
        "mmd": str(DOCS / "ARCHITECTURE.mmd"),
    }, ensure_ascii=False))


if __name__ == "__main__":
    main()
