"""指数重叠：Σmin、覆盖率、Jaccard、矩阵、小样本抑制、行业分布。

口径与旧 ashare/calc/overlap.py 一致（PRD §7.1，tech-plan §3.2、§3.4.3）：
- 输入的逐股权重只在内存中参与计算，输出只有汇总值（4 位小数）。
  计算 Σmin、C_w、行业分布前先把每只指数的权重归一到合计 1（附录 H）。
- 小样本抑制（§3.4.3）：任何基于权重的汇总值，其底层集合、以及与同一指数任一已发布集合的
  差集，元素数为 1~2 时置 null，并标 suppressed="small_n"。
- 日期规则：两个指数的权重快照日期不同 → status="date_mismatch"，全部指标 null（PRD P0-2）。
"""
from __future__ import annotations

import itertools
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal

SMALL_N = 3
WEIGHT_FIELDS = ("sigma_min", "cw_a_b", "cw_b_a", "mv_a_b", "mv_b_a")
ALL_METRICS = ("inter", "only_a", "only_b", "cov_a_b", "cov_b_a", "jaccard", *WEIGHT_FIELDS)


@dataclass
class Snap:
    """计算用快照：weights 为小数（合计≈1）；mv 为总市值（元，可空）；ind 为行业（可空）。"""
    code: str
    date: str
    weights: dict[str, float]
    mv: dict[str, float] | None = None
    ind: dict[str, str | None] | None = None
    names: dict[str, str] = field(default_factory=dict)


def _rnd(x: float | None, nd: int) -> float | None:
    """四舍五入（ROUND_HALF_UP）到 nd 位小数；与旧 ashare/util.py 一致。"""
    if x is None:
        return None
    q = Decimal(1).scaleb(-nd)
    v = float(Decimal(repr(float(x))).quantize(q, rounding=ROUND_HALF_UP))
    return 0.0 if v == 0 else v


def normalize_weights(w: dict[str, float]) -> dict[str, float]:
    """附录 H：算 Σmin、C_w 前先把每只指数的权重归一到合计 1。"""
    tot = sum(w.values())
    if tot <= 0:
        raise ValueError("权重合计必须为正")
    return {c: v / tot for c, v in w.items()}


def _small(n: int) -> bool:
    return 0 < n < SMALL_N


def compute_pairs(snaps: dict[str, Snap], codes: list[str] | None = None,
                  weight_date: str | None = None) -> list[dict]:
    codes = sorted(codes or snaps)
    items: list[dict] = []
    sets: dict[tuple[str, str], set[str]] = {}
    key_sets_cache: dict[str, set[str]] = {}
    norm_w_cache: dict[str, dict[str, float]] = {}
    ind_cache: dict[str, dict[str, float | None] | None] = {}

    def _get_prepared(code: str, snap: Snap) -> tuple[set[str], dict[str, float], dict[str, float | None] | None]:
        ks = key_sets_cache.get(code)
        if ks is None:
            ks = set(snap.weights)
            nw = normalize_weights(snap.weights)
            key_sets_cache[code] = ks
            norm_w_cache[code] = nw
            ind_cache[code] = _index_ind(snap, wnorm=nw)
            return ks, nw, ind_cache[code]
        return ks, norm_w_cache[code], ind_cache[code]

    for a, b in itertools.combinations(codes, 2):
        sa, sb = snaps[a], snaps[b]
        it = {"a": a, "b": b, "status": "ok"}
        if sa.date != sb.date or (weight_date and sa.date != weight_date):
            it["status"] = "date_mismatch"
            it.update({k: None for k in ALL_METRICS})
            it["ind_dist"] = None
            it["suppressed"] = None
            items.append(it)
            continue
        A, wa, da = _get_prepared(a, sa)
        B, wb, db = _get_prepared(b, sb)
        I = A & B
        sets[(a, b)] = I
        only_a_n = len(A - B)
        only_b_n = len(B - A)
        union_n = len(A | B)
        it["inter"], it["only_a"], it["only_b"] = len(I), only_a_n, only_b_n
        it["cov_a_b"] = _rnd(len(I) / len(A), 4) if A else None
        it["cov_b_a"] = _rnd(len(I) / len(B), 4) if B else None
        it["jaccard"] = _rnd(len(I) / union_n, 4) if union_n else None
        it["sigma_min"] = _rnd(sum(min(wa[c], wb[c]) for c in I), 4)
        it["cw_a_b"] = _rnd(sum(wa[c] for c in I), 4)
        it["cw_b_a"] = _rnd(sum(wb[c] for c in I), 4)
        it["mv_a_b"] = _mv_cov(sa, I)
        it["mv_b_a"] = _mv_cov(sb, I)
        if da is None or db is None:
            it["ind_dist"] = None
        else:
            it["ind_dist"] = [
                {"ind": g, "a": da.get(g, 0.0) if g in da else 0.0, "b": db.get(g, 0.0) if g in db else 0.0}
                for g in sorted(set(da) | set(db))
            ]
        it["suppressed"] = None
        # 规则 1：交集本身 1~2 只
        if _small(len(I)):
            _suppress(it, WEIGHT_FIELDS)
        # 规则 2：与整个指数的差集（1 − C_w = 差集权重之和）
        if _small(only_a_n):
            _suppress(it, ("cw_a_b", "mv_a_b"))
        if _small(only_b_n):
            _suppress(it, ("cw_b_a", "mv_b_a"))
        items.append(it)
    _suppress_cross_pair(items, sets)
    return items


def _suppress(it: dict, fields) -> None:
    changed = False
    for f in fields:
        if it.get(f) is not None:
            it[f] = None
            changed = True
    if changed or it.get("suppressed") is None:
        # 即使字段原本就是 null，只要命中规则也标记，便于 QA 检查
        it["suppressed"] = "small_n"


def _suppress_cross_pair(items: list[dict], sets: dict) -> None:
    """规则 3：同一指数 X 的两个已发布交集 S1 ⊂ S2，且 |S2\\S1| 为 1~2 时，
    C_w(X|·) 之差即为 1~2 只股票的权重之和 → 置 null 较小集合一侧的 C_w（迭代到不动点）。"""
    by_key = {(it["a"], it["b"]): it for it in items if it["status"] == "ok"}
    changed = True
    while changed:
        changed = False
        # 对每个指数 X，收集仍公开的 (pair, 字段, 集合)
        pub: dict[str, list[tuple[dict, str, str, set]]] = {}
        for (a, b), it in by_key.items():
            S = sets[(a, b)]
            if it["cw_a_b"] is not None:
                pub.setdefault(a, []).append((it, "cw_a_b", "mv_a_b", S))
            if it["cw_b_a"] is not None:
                pub.setdefault(b, []).append((it, "cw_b_a", "mv_b_a", S))
        for x, lst in pub.items():
            for (i1, f1, m1, s1), (i2, f2, m2, s2) in itertools.permutations(lst, 2):
                if s1 < s2 and _small(len(s2 - s1)) and i1[f1] is not None and i2[f2] is not None:
                    _suppress(i1, (f1, m1))
                    changed = True


def _mv_cov(s: Snap, I: set[str]) -> float | None:
    if not s.mv or set(s.weights) - set(s.mv):
        return None          # 市值数据源未核清前恒为 null（PRD 补充五「暂不可用」）
    tot = sum(s.mv[c] for c in s.weights)
    return _rnd(sum(s.mv[c] for c in I) / tot, 4) if tot else None


def _index_ind(s: Snap, *, wnorm: dict[str, float] | None = None) -> dict[str, float | None] | None:
    if not s.ind or any(s.ind.get(c) is None for c in s.weights):
        return None
    wnorm = wnorm if wnorm is not None else normalize_weights(s.weights)
    agg: dict[str, list[float]] = {}
    for c, w in wnorm.items():
        agg.setdefault(s.ind[c], []).append(w)
    return {g: (_rnd(sum(ws), 4) if len(ws) >= SMALL_N else None) for g, ws in agg.items()}


def _ind_dist(sa: Snap, sb: Snap) -> list[dict] | None:
    """整个指数的行业权重分布（不按交集细分）；行业未接入 → null；某行业成分 < 3 → 该值 null。"""
    da, db = _index_ind(sa), _index_ind(sb)
    if da is None or db is None:
        return None
    return [{"ind": g, "a": da.get(g, 0.0) if g in da else 0.0, "b": db.get(g, 0.0) if g in db else 0.0}
            for g in sorted(set(da) | set(db))]


def compute_matrix(snaps: dict[str, Snap], pairs: list[dict], codes: list[str],
                   *, preserve_order: bool = False) -> dict:
    codes = list(codes) if preserve_order else sorted(codes)
    n = len(codes)
    pos = {c: i for i, c in enumerate(codes)}
    smin = [[None] * n for _ in range(n)]
    jac = [[None] * n for _ in range(n)]
    cnt = [[None] * n for _ in range(n)]
    for i in range(n):
        smin[i][i] = jac[i][i] = cnt[i][i] = 1.0
    for it in pairs:
        if it["a"] not in pos or it["b"] not in pos:
            continue
        i, j = pos[it["a"]], pos[it["b"]]
        smin[i][j] = smin[j][i] = it["sigma_min"]
        jac[i][j] = jac[j][i] = it["jaccard"]
        cnt[i][j], cnt[j][i] = it["cov_a_b"], it["cov_b_a"]
    return {"codes": codes, "smin": smin, "count": cnt, "jac": jac, "mv": None}


def _member(c: str, sa: Snap, sb: Snap | None = None) -> dict:
    name = sa.names.get(c) or (sb.names.get(c) if sb is not None else "") or c
    return {"code": c, "name": name}


def members_payload(snaps: dict[str, Snap], a: str, b: str) -> dict:
    """交集/仅 A/仅 B 的代码名称清单（不含权重）。

    返回 {"a","b","status","a_date","b_date","counts","inter","only_a","only_b"}；
    日期不一致时 status="date_mismatch"，三个清单为空。清单按代码升序。
    """
    sa, sb = snaps[a], snaps[b]
    payload: dict = {"a": a, "b": b, "a_date": sa.date, "b_date": sb.date,
                     "status": "ok" if sa.date == sb.date else "date_mismatch",
                     "counts": {"inter": 0, "only_a": 0, "only_b": 0, "union": 0},
                     "inter": [], "only_a": [], "only_b": []}
    if payload["status"] != "ok":
        return payload
    A, B = set(sa.weights), set(sb.weights)
    I = A & B
    payload["inter"] = [_member(c, sa, sb) for c in sorted(I)]
    payload["only_a"] = [_member(c, sa) for c in sorted(A - B)]
    payload["only_b"] = [_member(c, sb) for c in sorted(B - A)]
    payload["counts"] = {"inter": len(I), "only_a": len(A - B), "only_b": len(B - A),
                         "union": len(A | B)}
    return payload


def narrative(pair: dict, names: dict[str, str]) -> str:
    """把指标翻译成一句中文结论（只基于汇总值，不暴露个股）。"""
    na, nb = names.get(pair["a"], pair["a"]), names.get(pair["b"], pair["b"])
    if pair.get("status") != "ok":
        return f"{na} 与 {nb} 的权重快照日期不一致，暂不计算重叠。"
    inter = pair.get("inter")
    if not inter:
        head = f"{na} 与 {nb} 无共同成分股"
    else:
        head = f"{na} 与 {nb} 共有 {inter} 只共同成分股"
        if pair.get("cov_a_b") is not None and pair.get("cov_b_a") is not None:
            head += f"，分别覆盖 {pair['cov_a_b']:.1%} 与 {pair['cov_b_a']:.1%}"
    parts = [head]
    if pair.get("jaccard") is not None:
        parts.append(f"Jaccard 系数 {pair['jaccard']:.2f}")
    if pair.get("sigma_min") is not None:
        parts.append(f"权重口径软重叠 Σmin 为 {pair['sigma_min']:.1%}")
    text = "；".join(parts) + "。"
    if pair.get("suppressed") == "small_n":
        text += "交集或单边差集过小（1~2 只），已按小样本抑制规则隐藏权重类指标。"
    return text
