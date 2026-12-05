"""主力追踪与指数权重公开数据源抓取：上交所/深交所 ETF 份额、天天基金单位净值、国证指数样本权重。"""
from __future__ import annotations

import datetime as dt
import re
from typing import Any

import requests

from ..parsing.files import ParseError, pad6, parse_em_nav, parse_sse, parse_szse

_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
)

SSE_SHARE_URL = "https://query.sse.com.cn/commonQuery.do"
SZSE_SHARE_URL = "https://www.szse.cn/api/report/ShowReport/data"
EM_NAV_URL = "https://api.fund.eastmoney.com/f10/lsjz"
CNINDEX_WEIGHT_URL = "https://www.cnindex.com.cn/sample-detail/detail"

_DATE_RE = re.compile(r"(\d{4})[-/]?(\d{2})[-/]?(\d{2})")


def _normalize_date(raw: Any) -> str | None:
    m = _DATE_RE.search(str(raw or ""))
    if not m:
        return None
    return f"{m.group(1)}-{m.group(2)}-{m.group(3)}"


def fetch_sse_etf_shares(
    stat_date: str,
    codes: set[str] | None = None,
    *,
    timeout: float = 12.0,
    session: requests.Session | None = None,
) -> dict[str, tuple[dt.date, int, str]]:
    """从上交所公开接口抓取单日全部或指定 ETF 的份额（返回 {code: (date, 份, ETF_TYPE)}）。"""
    http = session or requests
    resp = http.get(
        SSE_SHARE_URL,
        params={
            "sqlId": "COMMON_SSE_ZQPZ_ETFZL_XXPL_ETFGM_SEARCH_L",
            "STAT_DATE": stat_date,
            "isPagination": "false",
        },
        headers={"User-Agent": _UA, "Referer": "https://www.sse.com.cn/"},
        timeout=timeout,
    )
    if resp.status_code != 200 or not resp.content:
        return {}
    return parse_sse(resp.json(), codes=codes)


def fetch_szse_etf_shares(
    code: str,
    start_date: str,
    end_date: str,
    *,
    timeout: float = 12.0,
    session: requests.Session | None = None,
    max_pages: int = 20,
) -> dict[dt.date, int]:
    """从深交所 scsj_fund_jjgm 接口分页抓取单只 ETF 在指定日期区间的日度份额。"""
    http = session or requests
    merged: dict[dt.date, int] = {}
    pages = max(1, int(max_pages))
    total_pages = 1
    page = 1
    while page <= total_pages and page <= pages:
        resp = http.get(
            SZSE_SHARE_URL,
            params={
                "SHOWTYPE": "JSON",
                "CATALOGID": "scsj_fund_jjgm",
                "TABKEY": "tab1",
                "txtDm": code,
                "txtStart": start_date,
                "txtEnd": end_date,
                "jjlb": "ETF",
                "PAGENO": str(page),
            },
            headers={"User-Agent": _UA, "Referer": "https://www.szse.cn/"},
            timeout=timeout,
        )
        if resp.status_code != 200 or not resp.content:
            break
        payload = resp.json()
        if not isinstance(payload, list) or not payload:
            break
        node = payload[0] if isinstance(payload[0], dict) else {}
        meta = node.get("metadata") if isinstance(node.get("metadata"), dict) else {}
        data = node.get("data") if isinstance(node.get("data"), list) else []
        if not data:
            break
        merged.update(parse_szse(payload))
        try:
            pc = int(meta.get("pagecount") or 1)
        except (TypeError, ValueError):
            pc = 1
        total_pages = max(1, min(pc, pages))
        page += 1
    return merged


def fetch_em_etf_navs(
    code: str,
    *,
    page_size: int = 40,
    timeout: float = 12.0,
    session: requests.Session | None = None,
) -> dict[dt.date, float]:
    """从天天基金 lsjz 接口抓取单只 ETF 的近期单位净值（DWJZ）。"""
    http = session or requests
    resp = http.get(
        EM_NAV_URL,
        params={
            "fundCode": code,
            "pageIndex": "1",
            "pageSize": str(max(1, int(page_size))),
        },
        headers={"User-Agent": _UA, "Referer": "https://fundf10.eastmoney.com/"},
        timeout=timeout,
    )
    if resp.status_code != 200 or not resp.content:
        return {}
    return parse_em_nav(resp.json())


def fetch_cnindex_weights(
    index_code: str,
    *,
    timeout: float = 12.0,
    session: requests.Session | None = None,
) -> tuple[str | None, list[tuple[str, str, None, float, None]]]:
    """从国证官网 sample-detail 接口抓取样本成分与权重（返回 (weight_date, rows)）。"""
    http = session or requests
    resp = http.get(
        CNINDEX_WEIGHT_URL,
        params={
            "indexcode": index_code,
            "pageNum": "1",
            "rows": "500",
        },
        headers={"User-Agent": _UA, "Referer": "https://www.cnindex.com.cn/"},
        timeout=timeout,
    )
    if resp.status_code != 200 or not resp.content:
        return None, []
    payload = resp.json()
    if not isinstance(payload, dict):
        return None, []
    data = payload.get("data")
    rows = data.get("rows") if isinstance(data, dict) else None
    if not isinstance(rows, list) or not rows:
        return None, []

    weight_date: str | None = None
    out: list[tuple[str, str, None, float, None]] = []
    for item in rows:
        if not isinstance(item, dict):
            continue
        if weight_date is None:
            weight_date = _normalize_date(item.get("dateStr"))
        try:
            code = pad6(item.get("seccode"))
        except ParseError:
            continue
        name = str(item.get("secname") or "").strip() or code
        try:
            wt_pct = float(item.get("weight"))
        except (TypeError, ValueError):
            continue
        if wt_pct <= 0:
            continue
        out.append((code, name, None, wt_pct / 100.0, None))
    if not weight_date or not out:
        return None, []
    return weight_date, out
