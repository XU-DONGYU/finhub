"""文件解析离线单测（不依赖 Excel / 网络；用最小 CSV/JSON/构造数据）。"""
from __future__ import annotations

import datetime as dt
import json

import pytest

from finhub.parsing.files import (
    IndexSnapshot,
    ParseError,
    pad6,
    parse_cnindex,
    parse_csindex,
    parse_em_nav,
    parse_sse,
    parse_szse,
    wan_to_shares,
)

CSI_HEADER = ["日期Date", "成份券代码Constituent Code", "成份券名称Constituent Name",
              "交易所Exchange", "指数代码 Index Code", "权重(%)weight"]
CNI_HEADER = ["日期", "样本代码", "样本简称", "所属行业", "总市值(亿元)", "权重（%）"]


def write_csv(tmp_path, name: str, header: list[str], rows: list[list[str]]):
    path = tmp_path / name
    lines = [",".join(header)] + [",".join(r) for r in rows]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8-sig")
    return path


# ---------------------------------------------------------------- pad6
def test_pad6():
    assert pad6(1) == "000001"
    assert pad6("1") == "000001"
    assert pad6(1.0) == "000001"
    assert pad6("600000.0") == "600000"
    assert pad6("000001.00") == "000001"
    assert pad6(" 000001 ") == "000001"
    assert pad6(600000) == "600000"
    for bad in ("ABC", "1234567", "", None, 1.5, "SH600000"):
        with pytest.raises(ParseError):
            pad6(bad)


# ---------------------------------------------------------------- 中证
def test_parse_csindex_weight(tmp_path):
    path = write_csv(tmp_path, "closeweight.csv", CSI_HEADER, [
        ["20261030", "1", "平安 银行", "深圳", "000300", "60"],
        ["20261030", "600000.0", "浦发银行", "上海", "000300", "40"],
    ])
    snap = parse_csindex(path, expected_rows=2)
    assert isinstance(snap, IndexSnapshot)
    assert snap.index_code == "000300"
    assert snap.date == dt.date(2026, 10, 30)
    assert snap.kind == "weight"
    assert snap.codes == ["000001", "600000"]
    assert snap.names == {"000001": "平安银行", "600000": "浦发银行"}
    assert snap.weights["000001"] == pytest.approx(0.6)
    assert snap.weights["600000"] == pytest.approx(0.4)
    assert snap.industries["000001"] is None


def test_parse_csindex_cons_without_weight(tmp_path):
    header = [c for c in CSI_HEADER if c != "权重(%)weight"]
    path = write_csv(tmp_path, "cons.csv", header, [
        ["20261030", "1", "平安银行", "深圳", "000300"],
        ["20261030", "2", "万科A", "深圳", "000300"],
    ])
    snap = parse_csindex(path)
    assert snap.kind == "cons"
    assert snap.weights == {}
    assert snap.codes == ["000001", "000002"]


def test_parse_csindex_validations(tmp_path):
    # 权重合计超出 100%±0.5%
    bad_sum = write_csv(tmp_path, "bad_sum.csv", CSI_HEADER, [
        ["20261030", "1", "A", "深圳", "000300", "60"],
        ["20261030", "2", "B", "深圳", "000300", "30"],
    ])
    with pytest.raises(ParseError, match="权重合计"):
        parse_csindex(bad_sum)
    # 行数不符
    ok = write_csv(tmp_path, "ok.csv", CSI_HEADER, [
        ["20261030", "1", "A", "深圳", "000300", "100"],
    ])
    with pytest.raises(ParseError, match="行数"):
        parse_csindex(ok, expected_rows=2)
    # 代码重复
    dup = write_csv(tmp_path, "dup.csv", CSI_HEADER, [
        ["20261030", "1", "A", "深圳", "000300", "60"],
        ["20261030", "1", "B", "深圳", "000300", "40"],
    ])
    with pytest.raises(ParseError, match="代码重复"):
        parse_csindex(dup)
    # 日期不唯一
    multi_date = write_csv(tmp_path, "multi_date.csv", CSI_HEADER, [
        ["20261030", "1", "A", "深圳", "000300", "60"],
        ["20261031", "2", "B", "深圳", "000300", "40"],
    ])
    with pytest.raises(ParseError, match="日期不唯一"):
        parse_csindex(multi_date)
    # 缺列
    missing = write_csv(tmp_path, "missing.csv",
                        ["日期Date", "成份券代码Constituent Code"], [["20261030", "1"]])
    with pytest.raises(ParseError, match="缺列"):
        parse_csindex(missing)


def test_parse_csindex_empty_file(tmp_path):
    path = tmp_path / "empty.csv"
    path.write_text("", encoding="utf-8-sig")
    with pytest.raises(ParseError):
        parse_csindex(path)


# ---------------------------------------------------------------- 国证
def test_parse_cnindex_weight_and_mv(tmp_path):
    path = write_csv(tmp_path, "cni.csv", CNI_HEADER, [
        ["20261030", "1", "示例一", "银行", "123.4", "50"],
        ["20261030", "2", "示例二", "医药", "56.7", "50"],
    ])
    snap = parse_cnindex(path, "399006", expected_rows=2)
    assert snap.index_code == "399006"
    assert snap.kind == "weight"
    assert snap.codes == ["000001", "000002"]
    assert snap.weights["000001"] == pytest.approx(0.5)
    assert snap.mv["000001"] == pytest.approx(123.4e8)
    assert snap.mv["000002"] == pytest.approx(56.7e8)
    assert snap.industries["000001"] is None


def test_parse_cnindex_alternative_weight_header_and_missing(tmp_path):
    header = ["日期", "样本代码", "样本简称", "所属行业", "总市值(亿元)", "权重(%)"]
    path = write_csv(tmp_path, "cni_alt.csv", header, [
        ["20261030", "1", "示例一", "银行", "1", "100"],
    ])
    snap = parse_cnindex(path, "399006")
    assert snap.kind == "weight"
    assert snap.weights["000001"] == pytest.approx(1.0)

    bad = write_csv(tmp_path, "cni_bad.csv", CNI_HEADER, [
        ["20261030", "1", "示例一", "银行", "1", "--"],
    ])
    with pytest.raises(ParseError, match="权重缺失"):
        parse_cnindex(bad, "399006")

    cons = write_csv(tmp_path, "cni_cons.csv",
                     ["日期", "样本代码", "样本简称"], [["20261030", "1", "示例一"]])
    snap2 = parse_cnindex(cons, "399006")
    assert snap2.kind == "cons" and snap2.weights == {}


# ---------------------------------------------------------------- 份额 / 净值
def test_wan_to_shares():
    assert wan_to_shares("1.23") == 12300
    assert wan_to_shares("12,345.67") == 123456700
    assert wan_to_shares(5) == 50000
    assert wan_to_shares("0") == 0
    with pytest.raises(ParseError):
        wan_to_shares("abc")


def test_parse_sse_with_code_filter():
    payload = {"pageHelp": {"data": [
        {"SEC_CODE": "510300", "STAT_DATE": "2026-11-11", "TOT_VOL": "1,234.5", "ETF_TYPE": "跨市场"},
        {"SEC_CODE": 510050, "STAT_DATE": "2026-11-11", "TOT_VOL": 2.5, "ETF_TYPE": "单市场"},
    ]}}
    out = parse_sse(json.dumps(payload), codes={"510300"})
    assert out == {"510300": (dt.date(2026, 11, 11), 12345000, "跨市场")}
    out_all = parse_sse(json.dumps(payload).encode("utf-8"))
    assert set(out_all) == {"510300", "510050"}
    assert out_all["510050"] == (dt.date(2026, 11, 11), 25000, "单市场")
    # result 兜底结构
    assert parse_sse({"result": [{"SEC_CODE": "159915", "STAT_DATE": "2026-11-11",
                                  "TOT_VOL": 1}]}) == {
        "159915": (dt.date(2026, 11, 11), 10000, "")}


def test_parse_szse_raw_and_merged():
    raw = [{"metadata": {"type": "scsj_fund_jjgm"}, "data": [
        {"size_date": "2026-11-11", "current_size": "123.45"},
    ]}]
    out = parse_szse(json.dumps(raw))
    assert out == {dt.date(2026, 11, 11): 1234500}
    merged = [{"size_date": "2026-11-12", "current_size": 5}]
    assert parse_szse(merged) == {dt.date(2026, 11, 12): 50000}
    assert parse_szse({"data": [{"size_date": "2026-11-13", "current_size": "0.01"}]}) == {
        dt.date(2026, 11, 13): 100}


def test_parse_em_nav_unit_nav_only(tmp_path):
    payload = {"Data": {"LSJZList": [
        {"FSRQ": "2026-11-11", "DWJZ": "1.2345", "LJJZ": "2.5"},
        {"FSRQ": "2026-11-10", "DWJZ": ""},
    ]}}
    expected = {dt.date(2026, 11, 11): 1.2345}
    assert parse_em_nav(json.dumps(payload)) == expected
    assert parse_em_nav(payload) == expected
    path = tmp_path / "nav.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    assert parse_em_nav(path) == expected
    assert parse_em_nav({"Data": {"LSJZList": []}}) == {}
    assert parse_em_nav({"Data": None}) == {}


def test_index_snapshot_codes_sorted():
    snap = IndexSnapshot("000300", dt.date(2026, 10, 30), "weight",
                         names={"600000": "浦发银行", "000001": "平安银行"})
    assert snap.codes == ["000001", "600000"]
