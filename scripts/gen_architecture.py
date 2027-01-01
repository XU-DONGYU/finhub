"""生成 finhub 架构图（自包含 SVG + Mermaid 源码）。

架构图的**左侧自上而下就是代码分层**（与 ``docs/technical/ARCHITECTURE.md``
一一对应），右侧依次是外部数据源、独立回测子系统、部署运行环境（支撑信息）。

用法::

    python scripts/gen_architecture.py

输出：
- ``docs/technical/ARCHITECTURE.svg`` —— 自包含矢量架构图（无外部字体/图片依赖）
- ``docs/technical/ARCHITECTURE.mmd`` —— 同一结构的 Mermaid 源码（便于在 Markdown 中复用）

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
    s.text(40, 40, "finhub 平台架构（v1.32.1 · 代码分层视图）", size=24, weight="700")
    s.text(
        40,
        64,
        "左侧自上而下 = 代码分层（AST 守卫锁死单向依赖）；分模块下钻图见 docs/technical/MODULE-ARCHITECTURE.md",
        size=12.5,
        fill=MUTED,
    )

    # ---------------------------------------------------------- 左侧：代码分层
    left_x, left_w = 40, 880
    layers = [
        (
            "显示层 · frontend/ (构建至 finhub/web)",
            "frontend/src",
            "React 18 + Vite + ECharts（零 CDN 离线包）· 登录页 / 通知设置 / 账户管理 · Hash 路由",
            None,
        ),
        (
            "接口层 · finhub/api",
            "api/",
            "app.py（Session / RBAC / CSRF / CSP / GZip）· 11 组领域路由（auth / active_grid / ops / juejin / 业务）",
            None,
        ),
        (
            "应用层 · finhub/services",
            "services/",
            "auth · user_notify · daily_brief · notify · active_grid · screening · tracking_* · juejin_funnel · intraday_ensure · sync · jobs",
            None,
        ),
        (
            "核心层 · finhub/core（纯计算，无网络/DB/FastAPI）",
            "core/",
            "indicators_stats（_stats_c.c C99）· metrics_canonical · grid_engine · backtest · portfolio · screen_rules · cb_engine · etf_flow · overlap",
            None,
        ),
        (
            "适配层 · finhub/sources（数据源协议与实现）",
            "sources/",
            "base 协议 · http（重试/限速/脱敏）· registry（能力链/熔断）· tencent · fuyao · ifind · csindex · track_feeds · intraday",
            None,
        ),
        (
            "解析层 · finhub/parsing（响应 / 文件 → 领域对象）",
            "parsing/",
            "symbols（代码归一化 / thscode）· tencent / fuyao / ifind 响应解析 · files（两所份额 / 净值 / 指数 Excel）",
            None,
        ),
        (
            "数据层 · finhub/db（SQLite WAL + 6 领域 Repository）",
            "db/",
            "connection（幂等迁移）· market / screen / track / juejin / ops（含 active_grid 隔离）/ user（users / session / notify_setting）",
            "装配根：runtime.py · 存储：data/finhub.db · data/intraday.sqlite3 · data/reports/*.html",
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
    s.section(right_x, 96, right_w, 204, "外部数据源与通知渠道")
    external = [
        ("BaoStock / 东财 / 腾讯", "5 分钟三源链 & 实时行情"),
        ("同花顺 fuyao REST", "日 K / 快照 / 龙虎榜三榜"),
        ("iFinD quantapi", "可选估值 / 历史行情"),
        ("交易所 / 中证 / 国证", "ETF 份额 / 净值 / 指数权重"),
        ("飞书机器人 Webhook", "root 运维+业务 / 个人独立订阅"),
        ("本地掘金 Worker", "Bearer Token 精测回传"),
    ]
    for index, (name, sub) in enumerate(external):
        col, row = index % 2, index // 2
        s.chip(right_x + 16 + col * 236, 128 + row * 52, 224, 44, name, sub,
               fill=ACCENT_BG if name in {"飞书机器人 Webhook", "本地掘金 Worker"} else "#ffffff",
               stroke=ACCENT if name in {"飞书机器人 Webhook", "本地掘金 Worker"} else LINE)

    # ---------------------------------------------------------- 右侧：独立子系统
    s.section(right_x, 316, right_w, 290, "独立子系统 finhub/backtest5m")
    pipeline = [
        ("data.py / cache.py", "只读 SQLite + 有界缓存"),
        ("trade_rules.py", "按板块涨跌停/税费/T+N"),
        ("grid.py / engine.py", "PreparedBars + 移网/止损"),
        ("_engine_c.c (C99)", "Zero-Dict 仿真内核（无 GIL）"),
        ("plateau / optimize", "滚动高原 + Optuna TPE"),
        ("report / router", "自包含 HTML + /backtest5m/*"),
    ]
    for index, (name, sub) in enumerate(pipeline):
        col, row = index % 2, index // 2
        s.chip(right_x + 16 + col * 236, 348 + row * 52, 224, 44, name, sub)
    s.text(right_x + 16, 522, "仅允许 core/backtest.py 单向委托；不 import 主链模块", size=11.5, fill=MUTED)
    s.text(right_x + 16, 544, "FINHUB_HEAVY_BACKTEST_ENABLED 熔断 + _HEAVY_BACKTEST_LOCK", size=11.5, fill=MUTED)
    s.text(right_x + 16, 572, "工程外围：utils/retry.py · tools/ci/ · tools/pm/", size=11.5, fill=MUTED)

    # ---------------------------------------------------------- 右侧：部署
    s.section(right_x, 622, right_w, 168, "部署与运行环境（非代码层）")
    deploy_lines = [
        "nginx reversion.top：/ 直连 FinHub（内置多用户登录）",
        "uvicorn 127.0.0.1:8200（systemd finhub.service，MemoryMax=700M）",
        "timers (ubuntu)：screen 16:53 · daily-notify 17:10 · juejin 17:30",
        "dragon 19:30 · backup 03:40 · track 08:45 · national-alert 08:55",
    ]
    for index, line in enumerate(deploy_lines):
        s.text(right_x + 16, 674 + index * 22, line, size=11.5, fill=MUTED)

    # ---------------------------------------------------------- 跨列连线（支撑关系）
    gap_x = left_x + left_w + 2   # 922
    s.arrow(right_x - 2, 260, gap_x, 465)   # 外部数据源 → 适配层
    s.arrow(right_x - 2, 470, gap_x, 645)   # backtest5m → 数据层（只读）
    s.arrow(right_x - 2, 410, gap_x, 225)   # backtest5m.router → 接口层

    # ---------------------------------------------------------- 页脚
    s.text(40, 850, "依赖方向：frontend → api → services → core → sources / parsing → db；runtime.py 为中立装配根。", size=11.5, fill=MUTED)
    s.text(40, 872, "青色 = 多用户认证后的新增外部交互（飞书运维/个人通知隔离、掘金 Worker Bearer 通道）。", size=11.5, fill=MUTED)
    s.text(40, 894, "边界守卫：tests/test_architecture_boundaries.py（AST 静态强制校验）；下钻图：docs/technical/MODULE-ARCHITECTURE.md。", size=11.5, fill=MUTED)
    return s.render()


def mermaid() -> str:
    return """flowchart TB
  subgraph FE["显示层 frontend/ (构建至 finhub/web)"]
    W1["React 18 + Vite + ECharts (离线零 CDN)"]
  end
  subgraph API["接口层 finhub/api"]
    A1["app.py (Session / RBAC / CSRF / CSP)"]
    A2["11 组领域路由 (auth / active_grid / ops / juejin / 业务)"]
  end
  subgraph SVC["应用层 finhub/services"]
    S1["auth / user_notify / daily_brief / notify / active_grid"]
    S2["market / regime / screening / analysis / portfolio / tracking_*"]
    S3["juejin_funnel / intraday_ensure / sync / jobs / ops / backup"]
  end
  subgraph CORE["核心层 finhub/core (纯计算)"]
    C1["indicators_stats (_stats_c.c C99) / metrics_canonical"]
    C2["grid_engine / backtest / portfolio / screen_rules / cb_engine"]
    C3["etf_flow / main_force / overlap / market_compare / market_regime"]
  end
  subgraph ADAPT["适配层 finhub/sources"]
    D1["base / http / registry (能力链 + 熔断)"]
    D2["tencent / fuyao / ifind / csindex / track_feeds / intraday"]
  end
  subgraph PARSE["解析层 finhub/parsing"]
    P1["symbols"]
    P2["tencent / fuyao / ifind / files"]
  end
  subgraph DB["数据层 finhub/db (SQLite WAL)"]
    DB1["connection (幂等迁移) / 6 领域 Repository"]
    DB2[("finhub.db / intraday.sqlite3 / reports")]
  end
  subgraph EXT["外部系统与通知"]
    X1["BaoStock / 东财 / 腾讯 / fuyao / iFinD / 两所与中证"]
    X2["飞书 Webhook (root 运维+业务 / 个人独立订阅)"]
    X3["本地掘金 Worker (Bearer Token)"]
  end
  subgraph BT["独立子系统 backtest5m"]
    B1["data / cache / trade_rules / grid / engine (_engine_c.c C99)"]
    B2["plateau_runner / optimize_runner / report / router"]
  end
  subgraph OPS["部署与运行"]
    O1["nginx reversion.top (内置多用户登录)"]
    O2["uvicorn + systemd timers (User=ubuntu)"]
  end
  FE --> API --> SVC --> CORE
  CORE -->|"仅 core/backtest.py"| BT
  SVC --> ADAPT --> PARSE
  SVC --> DB
  BT -->|"只读"| DB2
  BT --> API
  X1 --> ADAPT
  SVC --> X2
  X3 --> O1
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
