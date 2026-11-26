"""ETF 申赎资金流与 L1/L2 推断线索。

口径与旧 ashare/calc/signals.py 逐行一致（PRD §6.2、§7.2；tech-plan §3.5；附录 F Q1–Q9）：
  单只 ETF（L1）：
    r_T = ΔS_T / S_{T−1}（只用定稿份额，ΔS 按上一交易日）。
    合格日 = 有 r、状态为定稿、非 L1 及以上、非疑似拆分/折算、非新上市 20 日内（Q7）。
    T 之前合格日 < 40 → 不判定（Q5）；否则 z = (r − median_60)/(1.4826 × MAD_60)，
    窗口为 T 之前最近 60 个合格日；MAD = 0 → z = null，不触发（Q5）。
    P99：合格日 < 40 不判定；40–249 用冷启动 0.027，p99_basis=cold_start；
          ≥250 用最近 250 个合格日历史 P99（numpy.percentile, method="linear"）。
    L1 = |z| ≥ 6 且 |r| ≥ P99 且 |ΔS × NAV_T| ≥ 10 亿元；方向取 r 的符号（Q2）。
  组合计（L2）：
    计入成员 = 当日状态为定稿且有 r 与 NAV（或收盘价）的成员；n = 计入只数。
    F_group = Σ ΔS_i × NAV_i,T；r_group = F_group / Σ(S_i,T−1 × NAV_i,T)（Q1）。
    分支 A：与组合计方向相同的 L1 只数 ≥ 2；方向冲突不触发（Q6）。
    分支 B：组合计合格日（Q7：剔除「当日任一计入成员 L1，或该组 L2」；疑似拆分/新上市未计入者
            不使整天失格；按交易日顺序逐日判定，T 日基线只用 T 之前已判定的信号）< 60
            → insufficient_history（Q4）；否则 |z_group| ≥ 6 且 |F_group| > P99(|F_group|)，
            P99 用最近 min(250, 合格日) 个合格日，输出 p99_basis_days（Q4）；MAD = 0 → mad_zero。
    m = 与 L2 方向相同的 L1 只数（可为 0）。
  排除：|r| > 20% 且 NAV 同日反向变化 > 15% → 疑似拆分/折算；上市不满 20 个交易日 → 新上市；
        均不出信号。

本模块为纯计算，不访问 I/O；参数与旧 ashare/config.py 保持一致，便于离线单测。
"""
from __future__ import annotations

import statistics
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal

import numpy as np

# ---- 信号参数（与旧 ashare/config.py 一致）------------------------------------
Z_THRESHOLD = 6.0
Z_WINDOW = 60                 # 合格日
P99_WINDOW = 250              # 合格日
P99_COLD_START = 0.027        # 单只 ETF，合格日 < 250；组合计不设固定冷启动值
MIN_QUALIFIED_SINGLE = 40     # Q5：单只合格日 < 40 不判定
MIN_QUALIFIED_GROUP = 60      # Q4：组合计合格日 < 60 分支 B 不判定
AMOUNT_THRESHOLD = 1_000_000_000   # 10 亿元
SPLIT_R = 0.20
SPLIT_NAV = 0.15
NEW_LISTING_DAYS = 20
MAD_SCALE = 1.4826
INDEX_DROP_TAG = -0.015

# 指数组名称（PRD §5.2「组」列；文案「{指数组名称} 组」使用）。可由构造参数覆盖。
GROUP_NAMES = {"000016": "上证50", "000300": "沪深300", "000510": "中证A500", "000688": "科创50",
               "000852": "中证1000", "000905": "中证500", "399006": "创业板"}


@dataclass
class EtfInput:
    code: str
    name: str
    group_id: str
    shares: dict[str, int]                         # 交易日 → 定稿份额（份）
    nav: dict[str, float] = field(default_factory=dict)
    close: dict[str, float] = field(default_factory=dict)   # NAV 缺失时的收盘价
    listed_on: str | None = None
    prelim: set[str] = field(default_factory=set)  # 只有初值的交易日（不参与信号）


@dataclass
class DayRow:
    """单只 ETF 某交易日的计算结果（etf/day 明细 + 回测输出）。"""
    date: str
    code: str
    status: str = "missing"
    s_t: int | None = None
    s_prev: int | None = None
    delta_s: int | None = None
    r: float | None = None
    nav: float | None = None
    nav_source: str | None = None
    amount: float | None = None
    z: float | None = None
    z_status: str | None = None       # ok / insufficient_history / mad_zero
    r_p99: float | None = None
    p99_basis: str | None = None
    p99_basis_days: int | None = None
    qualified_days: int = 0
    l1: bool = False
    direction: str | None = None


@dataclass
class GroupDay:
    date: str
    group_id: str
    n: int = 0
    n_total: int = 0
    delta_s: int | None = None
    amount: float | None = None
    r_group: float | None = None
    z_group: float | None = None
    b_status: str = "insufficient_history"
    amount_p99: float | None = None
    p99_basis_days: int | None = None
    qualified_days: int = 0
    branch_a: bool = False
    branch_b: bool = False
    l1_same_dir: int = 0
    direction_conflict: bool = False
    direction: str | None = None
    l2: bool = False
    index_ret: float | None = None


def robust_z(x: float, window: list[float]) -> tuple[float | None, str]:
    med = statistics.median(window)
    mad = statistics.median([abs(v - med) for v in window])
    if mad == 0:
        return None, "mad_zero"
    return (x - med) / (MAD_SCALE * mad), "ok"


def p99(values: list[float]) -> float:
    # 附录 H：必须用 numpy.percentile(x, 99, method="linear")（Hyndman & Fan 类型 7）
    return float(np.percentile(np.abs(np.asarray(values, dtype=float)), 99, method="linear"))


def _sign_dir(x: float) -> str | None:
    return "in" if x > 0 else "out" if x < 0 else None


def _rnd(x: float | None, nd: int) -> float | None:
    """四舍五入（ROUND_HALF_UP）到 nd 位小数；与旧 ashare/util.py 一致。"""
    if x is None:
        return None
    q = Decimal(1).scaleb(-nd)
    v = float(Decimal(repr(float(x))).quantize(q, rounding=ROUND_HALF_UP))
    return 0.0 if v == 0 else v


def _rnd_int(x: float | None) -> int | None:
    if x is None:
        return None
    return int(Decimal(repr(float(x))).quantize(Decimal(1), rounding=ROUND_HALF_UP))


# ---- 文案（PRD §6.3 Fin 定稿；附录 F Q9：L1 不区分冷启动）----------------------
def _yi(x: float) -> str:
    """元/份 → 亿，两位小数，ROUND_HALF_UP。"""
    return str((Decimal(repr(abs(float(x)))) / Decimal(100_000_000)).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP))


def _l1_text(date: str, name: str, delta_shares: float, amount: float) -> str:
    up = delta_shares > 0
    return (f"{date}，{name} 份额较前一交易日{'增加' if up else '减少'} {_yi(delta_shares)} 亿份，"
            f"按当日单位净值估算净{'申购' if up else '赎回'}约 {_yi(amount)} 亿元，变动幅度显著超出其历史常态水平。"
            "份额变化只反映一级市场申购赎回，无法识别投资者身份。本提示仅为基于公开数据的推断线索，不代表已确认的任何机构行为。")


def _l2_text(date: str, group_name: str, n: int, m: int, delta_shares: float, amount: float,
             direction: str) -> str:
    head = (f"{date}，{group_name} 组（{n} 只 ETF）份额合计较前一交易日{'增加' if direction == 'in' else '减少'} "
            f"{_yi(delta_shares)} 亿份，按单位净值估算净{'申购' if direction == 'in' else '赎回'}约 {_yi(amount)} 亿元")
    head += f"，其中 {m} 只单只达到异动标准。" if m > 0 else "。"
    if direction == "in":
        return head + ("公开报道曾将宽基 ETF 的同向大额申购与「国家队」相联系，但本提示仅为基于公开数据的推断线索，"
                       "不代表已确认的机构行为。确认只能来自机构公告或基金定期报告，这类披露通常滞后数周至数月。")
    return head + "份额数据无法判断赎回方是谁、出于什么原因。本提示仅为基于公开数据的推断线索，不代表已确认的机构行为。"


class SignalEngine:
    def __init__(self, trade_days: list[str], etfs: list[EtfInput],
                 group_names: dict[str, str] | None = None,
                 index_close: dict[str, dict[str, float]] | None = None):
        self.days = sorted(trade_days)
        self.etfs = sorted(etfs, key=lambda e: e.code)
        self.etf_by_code = {e.code: e for e in self.etfs}
        self.group_names = group_names or GROUP_NAMES
        self.index_close = index_close or {}
        self.rows: dict[str, dict[str, DayRow]] = {}      # date → code → row
        self.groups: dict[str, dict[str, GroupDay]] = {}  # date → gid → GroupDay

    # ---------------------------------------------------------------- 单只
    def _base_row(self, e: EtfInput, i: int) -> DayRow:
        d = self.days[i]
        row = DayRow(d, e.code)
        s_t = e.shares.get(d)
        if d in e.prelim:
            row.status, row.s_t = "prelim", s_t
            return row
        if s_t is None:
            return row
        row.s_t = s_t
        if e.nav.get(d) is not None:
            row.nav, row.nav_source = float(e.nav[d]), "nav"
        elif e.close.get(d) is not None:
            row.nav, row.nav_source = float(e.close[d]), "close"
        if i == 0:
            return row
        prev = self.days[i - 1]
        s_prev = e.shares.get(prev)
        row.s_prev = s_prev
        listed_idx = None
        if e.listed_on and e.listed_on >= self.days[0]:
            listed_idx = sum(1 for x in self.days if x < e.listed_on)   # 上市日在交易日序列中的位置（早于序列起点 → 视为早已上市）
        if s_prev is None or prev in e.prelim:
            row.status = "missing" if s_prev is None else "prelim"
            row.s_prev = s_prev
            return row
        row.delta_s = s_t - s_prev
        row.r = row.delta_s / s_prev if s_prev else None
        if row.nav is not None:
            row.amount = row.delta_s * row.nav
        if (listed_idx is not None and i - listed_idx < NEW_LISTING_DAYS) or not s_prev:
            row.status = "new_listing"
            return row
        nav_prev = e.nav.get(prev)
        if row.r is not None and abs(row.r) > SPLIT_R and e.nav.get(d) and nav_prev:
            nav_chg = e.nav[d] / nav_prev - 1
            if abs(nav_chg) > SPLIT_NAV and (nav_chg > 0) != (row.r > 0):
                row.status = "split_suspect"
                return row
        row.status = "final"
        return row

    def run(self) -> "SignalEngine":
        hist: dict[str, list[float]] = {e.code: [] for e in self.etfs}           # 合格日 r
        ghist_r: dict[str, list[float]] = {}
        ghist_f: dict[str, list[float]] = {}
        members: dict[str, list[EtfInput]] = {}
        for e in self.etfs:
            members.setdefault(e.group_id, []).append(e)
        for i, d in enumerate(self.days):
            day_rows = {}
            for e in self.etfs:
                row = self._base_row(e, i)
                h = hist[e.code]
                row.qualified_days = len(h)
                if row.status == "final" and row.r is not None:
                    self._judge_single(row, h)
                    if not row.l1:
                        h.append(row.r)
                day_rows[e.code] = row
            self.rows[d] = day_rows
            gdays = {}
            for gid, ms in sorted(members.items()):
                g = self._judge_group(d, i, gid, ms, day_rows, ghist_r.setdefault(gid, []),
                                      ghist_f.setdefault(gid, []))
                gdays[gid] = g
            self.groups[d] = gdays
        return self

    def _judge_single(self, row: DayRow, h: list[float]) -> None:
        q = len(h)
        row.direction = _sign_dir(row.r)
        if q < MIN_QUALIFIED_SINGLE:
            row.z_status = "insufficient_history"
        else:
            row.z, row.z_status = robust_z(row.r, h[-Z_WINDOW:])
        if q >= P99_WINDOW:
            row.r_p99, row.p99_basis, row.p99_basis_days = p99(h[-P99_WINDOW:]), "history", P99_WINDOW
        else:
            row.r_p99, row.p99_basis, row.p99_basis_days = P99_COLD_START, "cold_start", None
        row.l1 = bool(
            row.z is not None and abs(row.z) >= Z_THRESHOLD
            and abs(row.r) >= row.r_p99
            and row.amount is not None and abs(row.amount) >= AMOUNT_THRESHOLD
            and row.direction is not None
        )

    def _judge_group(self, d, i, gid, ms, day_rows, hr: list[float], hf: list[float]) -> GroupDay:
        g = GroupDay(d, gid, n_total=len(ms))
        inc = [day_rows[e.code] for e in ms
               if day_rows[e.code].status == "final" and day_rows[e.code].r is not None and day_rows[e.code].nav is not None]
        g.n = len(inc)
        g.qualified_days = len(hr)
        closes = self.index_close.get(gid, {})
        if i > 0 and closes.get(d) and closes.get(self.days[i - 1]):
            g.index_ret = closes[d] / closes[self.days[i - 1]] - 1
        if not inc:
            return g
        g.delta_s = sum(r.delta_s for r in inc)
        g.amount = sum(r.delta_s * r.nav for r in inc)
        denom = sum(r.s_prev * r.nav for r in inc)
        g.r_group = g.amount / denom if denom else None
        g.direction = _sign_dir(g.amount)
        # 分支 B
        if g.r_group is not None and len(hr) >= MIN_QUALIFIED_GROUP:
            g.z_group, g.b_status = robust_z(g.r_group, hr[-Z_WINDOW:])
            win = hf[-P99_WINDOW:]
            g.amount_p99, g.p99_basis_days = p99(win), len(win)
            g.branch_b = bool(g.z_group is not None and abs(g.z_group) >= Z_THRESHOLD
                              and abs(g.amount) > g.amount_p99 and g.direction is not None)
        else:
            g.b_status = "insufficient_history"
        # 分支 A（Q6：方向冲突不触发）
        l1 = [r for r in inc if r.l1]
        same = [r for r in l1 if r.direction == g.direction] if g.direction else []
        opp = [r for r in l1 if g.direction and r.direction != g.direction]
        g.l1_same_dir = len(same)
        g.branch_a = len(same) >= 2
        g.direction_conflict = len(opp) >= 2 and not g.branch_a
        g.l2 = g.direction is not None and (g.branch_a or g.branch_b)
        # Q7 补充确认：剔除「任一计入成员 L1，或该组 L2」；未计入的拆分/新上市不使整天失格。
        # 先判定再决定是否写入 hr/hf，保证 T 日基线不含 T 日及以后的结果。
        if g.r_group is not None and not g.l2 and not l1:
            hr.append(g.r_group)
            hf.append(g.amount)
        return g

    # ---------------------------------------------------------------- 输出
    def signal_items(self, dates: list[str] | None = None, *, round_nums: bool = True) -> list[dict]:
        names = {e.code: e.name for e in self.etfs}
        gids = {e.code: e.group_id for e in self.etfs}
        want = set(dates) if dates else set(self.days)

        def n2(x):
            return _rnd(x, 2) if round_nums else x

        def n6(x):
            return _rnd(x, 6) if round_nums else x

        def ni(x):
            return _rnd_int(x) if round_nums else x

        out = []
        for d in self.days:
            if d not in want:
                continue
            for gid, g in sorted(self.groups[d].items()):
                if not g.l2:
                    continue
                branch = [b for b, hit in (("A", g.branch_a), ("B", g.branch_b)) if hit]
                tags = ["index_drop_1_5"] if g.index_ret is not None and g.index_ret <= INDEX_DROP_TAG else []
                amt = ni(g.amount)
                out.append({
                    "date": d, "level": "L2", "group_id": gid, "group_name": self.group_names.get(gid, gid),
                    "direction": g.direction, "n": g.n, "m": g.l1_same_dir, "branch": branch,
                    "branch_a": {"hit": g.branch_a, "l1_same_dir": g.l1_same_dir,
                                 "direction_conflict": g.direction_conflict},
                    "branch_b": {"hit": g.branch_b, "status": g.b_status, "z_group": n2(g.z_group),
                                 "r_group": n6(g.r_group), "amount": amt,
                                 "amount_p99": ni(g.amount_p99), "p99_basis_days": g.p99_basis_days,
                                 "qualified_days": g.qualified_days},
                    "delta_shares": g.delta_s, "amount_est": amt, "context_tags": tags,
                    "text": _l2_text(d, self.group_names.get(gid, gid), g.n, g.l1_same_dir, g.delta_s,
                                     g.amount, g.direction),
                })
            for code, r in sorted(self.rows[d].items()):
                if not r.l1:
                    continue
                out.append({
                    "date": d, "level": "L1", "code": code, "name": names[code], "group_id": gids[code],
                    "direction": r.direction, "r": n6(r.r), "z": n2(r.z), "r_p99": n6(r.r_p99),
                    "p99_basis": r.p99_basis, "p99_basis_days": r.p99_basis_days,
                    "qualified_days": r.qualified_days,
                    "delta_shares": r.delta_s, "amount_est": ni(r.amount), "nav_source": r.nav_source,
                    "text": _l1_text(d, names[code], r.delta_s, r.amount),
                })
        # 契约顺序：date 降序 → L2 先于 L1 → group_id / code 升序
        out.sort(key=lambda it: it["group_id"] if it["level"] == "L2" else it["code"])
        out.sort(key=lambda it: 0 if it["level"] == "L2" else 1)
        out.sort(key=lambda it: it["date"], reverse=True)
        return out

    def day_payload(self, date: str) -> dict:
        """某交易日的明细 + 分组汇总 + 合计，供 API/物化表使用。

        结构对齐旧 ashare publish 的 etf/day 契约：
        {"items": [...], "groups": [...], "total": {"n", "delta_s", "amount_est"}}。
        各项明细均来自已计算结果，不访问 I/O。
        """
        empty = {"items": [], "groups": [],
                 "total": {"n": 0, "delta_s": None, "amount_est": None}}
        if date not in self.rows:
            return empty
        items = []
        for code, r in sorted(self.rows[date].items()):
            e = self.etf_by_code[code]
            g = self.groups[date].get(e.group_id)
            items.append({
                "code": code, "name": e.name, "group_id": e.group_id,
                "status": r.status,
                "s_t": r.s_t, "s_prev": r.s_prev, "delta_s": r.delta_s,
                "r": _rnd(r.r, 6), "nav": _rnd(r.nav, 4), "nav_source": r.nav_source,
                "amount_est": _rnd_int(r.amount), "z": _rnd(r.z, 2),
                "r_p99": _rnd(r.r_p99, 6), "p99_basis": r.p99_basis,
                "p99_basis_days": r.p99_basis_days,
                "qualified_days": r.qualified_days if r.status == "final" else None,
                "signal": "L1" if r.l1 else None,
                "group_l2": bool(g and g.l2),
            })
        groups = []
        for gid, g in sorted(self.groups[date].items()):
            groups.append({
                "group_id": gid, "name": self.group_names.get(gid, gid),
                "n": g.n, "n_total": g.n_total, "delta_s": g.delta_s,
                "amount_est": _rnd_int(g.amount), "r_group": _rnd(g.r_group, 6),
                "signal": "L2" if g.l2 else None,
            })
        tot_n = sum(g["n"] for g in groups)
        ds = [g["delta_s"] for g in groups if g["delta_s"] is not None]
        am = [g["amount_est"] for g in groups if g["amount_est"] is not None]
        return {"items": items, "groups": groups,
                "total": {"n": tot_n, "delta_s": sum(ds) if ds else None,
                          "amount_est": sum(am) if am else None}}
