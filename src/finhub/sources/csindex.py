"""中证指数公开成分权重拉取（用于扩充指数重叠矩阵样本）。"""
from __future__ import annotations

import io
import logging
import re
from typing import Any

import requests

log = logging.getLogger(__name__)

CSI_WEIGHT_URL = (
    "https://oss-ch.csindex.com.cn"
    "/static/html/csindex/public/uploads/file/autofile/closeweight/{code}closeweight.xls"
)
_DATE_RE = re.compile(r"(\d{4})[-/]?(\d{2})[-/]?(\d{2})")
_CODE_RE = re.compile(r"(\d{6})")


def _normalize_date(raw: Any) -> str | None:
    m = _DATE_RE.search(str(raw or ""))
    if not m:
        return None
    return f"{m.group(1)}-{m.group(2)}-{m.group(3)}"


def _normalize_stock_code(raw: Any) -> str | None:
    m = _CODE_RE.search(str(raw or "").strip())
    return m.group(1) if m else None


def parse_csi_weight_bytes(content: bytes) -> tuple[str | None, list[tuple[str, str, None, float, None]]]:
    """解析中证 closeweight 文件（支持 xlrd xls / openpyxl xlsx / pandas / html-table）。"""
    rows_raw: list[list[Any]] = []
    # 1. 尝试 xlrd（中证官网默认 BIFF8 .xls）
    try:
        import xlrd

        wb = xlrd.open_workbook(file_contents=content)
        sh = wb.sheet_by_index(0)
        for idx in range(sh.nrows):
            rows_raw.append(sh.row_values(idx))
    except Exception:
        rows_raw = []

    # 2. 尝试 openpyxl（xlsx）
    if not rows_raw:
        try:
            import openpyxl

            wb = openpyxl.load_workbook(io.BytesIO(content), read_only=True, data_only=True)
            ws = wb.active
            for row in ws.iter_rows(values_only=True):
                rows_raw.append(list(row))
        except Exception:
            rows_raw = []

    # 2. 尝试 pandas（兼容旧 xls / html）
    if not rows_raw:
        try:
            import pandas as pd

            df = pd.read_excel(io.BytesIO(content))
            rows_raw = [list(df.columns), *df.values.tolist()]
        except Exception:
            rows_raw = []

    # 3. 兜底 bs4 HTML 表格
    if not rows_raw:
        try:
            from bs4 import BeautifulSoup

            soup = BeautifulSoup(content, "html.parser")
            for tr in soup.find_all("tr"):
                cells = [td.get_text(strip=True) for td in tr.find_all(["th", "td"])]
                if cells:
                    rows_raw.append(cells)
        except Exception:
            rows_raw = []

    if len(rows_raw) < 2:
        return None, []

    header = [str(c or "").strip() for c in rows_raw[0]]
    col_date = next((i for i, h in enumerate(header) if "日期" in h or "Date" in h), 0)
    col_code = next((i for i, h in enumerate(header) if "成份券代码" in h or "成分券代码" in h or "Constituent Code" in h), -1)
    col_name = next((i for i, h in enumerate(header) if "成份券名称" in h or "成分券名称" in h or "Constituent Name" in h), -1)
    col_wt = next((i for i, h in enumerate(header) if "权重" in h or "Weight" in h), -1)
    if col_code < 0 or col_wt < 0:
        return None, []

    weight_date: str | None = None
    out: list[tuple[str, str, None, float, None]] = []
    for row in rows_raw[1:]:
        if len(row) <= max(col_code, col_wt):
            continue
        if weight_date is None and col_date < len(row):
            weight_date = _normalize_date(row[col_date])
        code = _normalize_stock_code(row[col_code])
        if not code:
            continue
        name = str(row[col_name] or "").strip() if 0 <= col_name < len(row) else code
        try:
            wt_pct = float(row[col_wt])
        except (TypeError, ValueError):
            continue
        if wt_pct <= 0:
            continue
        out.append((code, name or code, None, wt_pct / 100.0, None))
    return weight_date, out


def fetch_csi_index_weights(
    index_code: str,
    *,
    timeout: float = 12.0,
    session: requests.Session | None = None,
) -> tuple[str | None, list[tuple[str, str, None, float, None]]]:
    """从公开中证权重文件拉取单只指数月末/最新权重。"""
    url = CSI_WEIGHT_URL.format(code=index_code)
    http = session or requests
    resp = http.get(url, timeout=timeout, headers={"User-Agent": "Mozilla/5.0"})
    if resp.status_code != 200 or not resp.content:
        return None, []
    return parse_csi_weight_bytes(resp.content)
