"""指数重叠离线单测（对应旧 ashare/calc/overlap.py 口径）。"""
from __future__ import annotations

import json

import pytest

from finhub.core.overlap import (
    ALL_METRICS,
    WEIGHT_FIELDS,
    Snap,
    compute_matrix,
    compute_pairs,
    members_payload,
    narrative,
    normalize_weights,
)


def snap(code: str, date: str, weights: dict[str, float], *,
         names: dict[str, str] | None = None,
         mv: dict[str, float] | None = None,
         ind: dict[str, str | None] | None = None) -> Snap:
    return Snap(code=code, date=date, weights=weights, mv=mv, ind=ind, names=names or {})


def pair_of(pairs: list[dict], a: str, b: str) -> dict:
    for p in pairs:
        if (p["a"], p["b"]) == (a, b):
            return p
    raise AssertionError(f"未找到 pair {a}-{b}")


def test_normalize_weights():
    w = normalize_weights({"a": 2.0, "b": 1.0})
    assert w["a"] == pytest.approx(2 / 3) and w["b"] == pytest.approx(1 / 3)
    with pytest.raises(ValueError):
        normalize_weights({"a": 0.0})
    with pytest.raises(ValueError):
        normalize_weights({})


def test_compute_pairs_metrics():
    A = {f"x{i}": 1 / 6 for i in range(1, 7)}
    B = {**{f"x{i}": 1 / 6 for i in range(1, 4)},
         **{f"y{i}": 1 / 6 for i in range(1, 4)}}
    pairs = compute_pairs({"000300": snap("000300", "2026-10-30", A),
                           "000905": snap("000905", "2026-10-30", B)})
    assert len(pairs) == 1
    p = pairs[0]
    assert (p["a"], p["b"]) == ("000300", "000905")
    assert p["status"] == "ok"
    assert (p["inter"], p["only_a"], p["only_b"]) == (3, 3, 3)
    assert p["cov_a_b"] == 0.5 and p["cov_b_a"] == 0.5
    assert p["jaccard"] == 0.3333
    assert p["sigma_min"] == 0.5
    assert p["cw_a_b"] == 0.5 and p["cw_b_a"] == 0.5
    assert p["mv_a_b"] is None and p["mv_b_a"] is None
    assert p["ind_dist"] is None
    assert p["suppressed"] is None


def test_small_intersection_suppresses_weight_fields():
    A = {f"x{i}": 0.2 for i in range(1, 6)}
    B = {"x1": 1 / 3, "x2": 1 / 3, "y1": 1 / 3}
    p = pair_of(compute_pairs({"A": snap("A", "2026-10-30", A),
                               "B": snap("B", "2026-10-30", B)}), "A", "B")
    assert (p["inter"], p["only_a"], p["only_b"]) == (2, 3, 1)
    assert all(p[f] is None for f in WEIGHT_FIELDS)
    assert p["suppressed"] == "small_n"
    assert p["cov_a_b"] == 0.4 and p["cov_b_a"] == 0.6667 and p["jaccard"] == 0.3333


def test_small_difference_suppresses_one_side_cw():
    A = {f"x{i}": 0.2 for i in range(1, 6)}
    B = {**{f"x{i}": 0.2 for i in range(1, 5)}, "y1": 0.2}
    p = pair_of(compute_pairs({"A": snap("A", "2026-10-30", A),
                               "B": snap("B", "2026-10-30", B)}), "A", "B")
    assert p["inter"] == 4
    assert p["sigma_min"] == 0.8            # 交集不小，Σmin 仍公开
    assert p["cw_a_b"] is None and p["mv_a_b"] is None      # A\B = {x5}
    assert p["cw_b_a"] is None and p["mv_b_a"] is None      # B\A = {y1}
    assert p["suppressed"] == "small_n"


def test_cross_pair_nested_suppression():
    X = {f"x{i}": 1 / 7 for i in range(1, 8)}
    Y = {**{f"x{i}": 1 / 6 for i in range(1, 4)},
         **{f"y{i}": 1 / 6 for i in range(1, 4)}}
    Z = {**{f"x{i}": 1 / 6 for i in range(1, 5)},
         "z1": 1 / 6, "z2": 1 / 6}
    pairs = compute_pairs({"X": snap("X", "2026-10-30", X),
                           "Y": snap("Y", "2026-10-30", Y),
                           "Z": snap("Z", "2026-10-30", Z)})
    xy = pair_of(pairs, "X", "Y")
    xz = pair_of(pairs, "X", "Z")
    assert xy["inter"] == 3 and xz["inter"] == 4
    # X∩Y ⊂ X∩Z 且差 1 只 → 较小一侧的 C_w 置 null（规则 3）
    assert xy["cw_a_b"] is None and xy["suppressed"] == "small_n"
    assert xz["cw_a_b"] is not None
    assert xy["sigma_min"] is not None


def test_date_mismatch_nulls_every_metric():
    A = {"x1": 0.5, "x2": 0.3, "x3": 0.2}
    B = {"x1": 0.5, "x2": 0.3, "x3": 0.2}
    pairs = compute_pairs({"A": snap("A", "2026-10-30", A),
                           "B": snap("B", "2026-11-30", B)})
    p = pairs[0]
    assert p["status"] == "date_mismatch"
    assert all(p[f] is None for f in ALL_METRICS)
    assert p["ind_dist"] is None and p["suppressed"] is None
    # weight_date 与快照日期不一致 → 同样判为 date_mismatch
    pairs2 = compute_pairs({"A": snap("A", "2026-10-30", A),
                            "B": snap("B", "2026-10-30", B)}, weight_date="2026-09-30")
    assert pairs2[0]["status"] == "date_mismatch"


def test_compute_matrix():
    A = {f"x{i}": 1 / 6 for i in range(1, 7)}
    B = {**{f"x{i}": 1 / 6 for i in range(1, 4)},
         **{f"y{i}": 1 / 6 for i in range(1, 4)}}
    snaps = {"000300": snap("000300", "2026-10-30", A),
             "000905": snap("000905", "2026-10-30", B)}
    pairs = compute_pairs(snaps)
    matrix = compute_matrix(snaps, pairs, ["000905", "000300"])
    assert matrix["codes"] == ["000300", "000905"]
    assert matrix["mv"] is None
    assert matrix["smin"][0][0] == matrix["jac"][0][0] == matrix["count"][0][0] == 1.0
    assert matrix["smin"][0][1] == matrix["smin"][1][0] == 0.5
    assert matrix["jac"][0][1] == matrix["jac"][1][0] == 0.3333
    # count 非对称：count[i][j] = cov_i_j
    assert matrix["count"][0][1] == 0.5 and matrix["count"][1][0] == 0.5


def test_mv_and_industry_distribution():
    weights = {"x1": 0.2, "x2": 0.2, "x3": 0.2, "x4": 0.4}
    mv = {"x1": 1e9, "x2": 2e9, "x3": 3e9, "x4": 4e9}
    ind = {"x1": "银行", "x2": "银行", "x3": "银行", "x4": "医药"}
    A = snap("A", "2026-10-30", weights, mv=mv, ind=ind)
    B = snap("B", "2026-10-30", weights, mv=dict(mv), ind=dict(ind))
    pairs = compute_pairs({"A": A, "B": B})
    p = pairs[0]
    assert p["mv_a_b"] == 1.0 and p["mv_b_a"] == 1.0
    assert p["ind_dist"] == [
        {"ind": "医药", "a": None, "b": None},   # 该行业仅 1 只 → 小样本抑制为 null
        {"ind": "银行", "a": 0.6, "b": 0.6},
    ]
    # 市值不全或行业缺失 → 对应指标为 null
    C = snap("C", "2026-10-30", weights, mv={"x1": 1e9})
    p_ac = pair_of(compute_pairs({"A": A, "C": C}), "A", "C")
    assert p_ac["mv_b_a"] is None
    D = snap("D", "2026-10-30", weights)
    p_ad = pair_of(compute_pairs({"A": A, "D": D}), "A", "D")
    assert p_ad["ind_dist"] is None


def test_members_payload():
    A = snap("A", "2026-10-30", {"x1": 0.3, "x2": 0.3, "x3": 0.4},
             names={"x1": "甲", "x2": "乙", "x3": "丙"})
    B = snap("B", "2026-10-30", {"x1": 0.5, "x2": 0.3, "y1": 0.2},
             names={"x1": "B甲", "x2": "B乙", "y1": "丁"})
    payload = members_payload({"A": A, "B": B}, "A", "B")
    assert payload["status"] == "ok"
    assert payload["counts"] == {"inter": 2, "only_a": 1, "only_b": 1, "union": 4}
    # 交集名称优先取 A 侧
    assert payload["inter"] == [{"code": "x1", "name": "甲"}, {"code": "x2", "name": "乙"}]
    assert payload["only_a"] == [{"code": "x3", "name": "丙"}]
    assert payload["only_b"] == [{"code": "y1", "name": "丁"}]
    assert "weights" not in json.dumps(payload)      # 名单不含权重

    # 缺少名称时回退为代码
    payload2 = members_payload({"A": snap("A", "2026-10-30", {"x1": 1.0}),
                                "B": snap("B", "2026-10-30", {"x1": 1.0})}, "A", "B")
    assert payload2["inter"] == [{"code": "x1", "name": "x1"}]

    mismatch = members_payload({"A": A, "B": snap("B", "2026-11-30", {"x1": 1.0})}, "A", "B")
    assert mismatch["status"] == "date_mismatch"
    assert mismatch["inter"] == [] and mismatch["only_a"] == [] and mismatch["only_b"] == []
    assert mismatch["counts"]["inter"] == 0


def test_narrative():
    A = {f"x{i}": 1 / 6 for i in range(1, 7)}
    B = {**{f"x{i}": 1 / 6 for i in range(1, 4)},
         **{f"y{i}": 1 / 6 for i in range(1, 4)}}
    p = pair_of(compute_pairs({"000300": snap("000300", "2026-10-30", A),
                               "000905": snap("000905", "2026-10-30", B)}), "000300", "000905")
    text = narrative(p, {"000300": "沪深300", "000905": "中证500"})
    assert "沪深300" in text and "中证500" in text
    assert "共有 3 只共同成分股" in text
    assert "50.0%" in text and "0.33" in text
    assert "x1" not in text and "y1" not in text      # 不暴露个股

    mismatch = {"a": "A", "b": "B", "status": "date_mismatch"}
    assert "日期不一致" in narrative(mismatch, {"A": "指数A", "B": "指数B"})

    small = pair_of(compute_pairs({"A": snap("A", "2026-10-30",
                                             {"x1": 0.5, "x2": 0.3, "x3": 0.2}),
                                   "B": snap("B", "2026-10-30",
                                             {"x1": 0.4, "x2": 0.3, "y1": 0.3})}), "A", "B")
    small_text = narrative(small, {"A": "甲指数", "B": "乙指数"})
    assert "小样本" in small_text
