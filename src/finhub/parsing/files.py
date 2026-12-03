"""文件解析：中证/国证指数文件、两所 ETF 份额、基金净值。

输出规范化结构，供 track 同步写入 DB。旧实现依赖 pandas；这里改用标准库 + 延迟导入的
openpyxl（.xlsx）/ xlrd（.xls），避免把 Excel 依赖强加给 Web 进程：

- .csv / .tsv 用标准库解析（离线单测与手工导出均可用）；
- .xlsx / .xlsm 延迟导入 openpyxl；
- .xls 延迟导入 xlrd（可能未安装，缺失时抛 ParseError 并给出安装提示）。

代码统一补零到 6 位（000001 不会读成 1）；权重统一为小数（各自合计≈1，允许 ±0.5%）；
份额统一换算为「份」（整数）；净值只取单位净值 DWJZ。
"""
from __future__ import annotations

import csv
import datetime as dt
import json
import math
import re
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from pathlib import Path

# ---- 中证（csindex）列名 ------------------------------------------------------
CSI_DATE = "日期Date"
CSI_CODE = "成份券代码Constituent Code"
CSI_NAME = "成份券名称Constituent Name"
CSI_EXCH = "交易所Exchange"
CSI_INDEX = "指数代码 Index Code"
CSI_WEIGHT = "权重(%)weight"

# ---- 国证（cnindex）列名 ------------------------------------------------------
CNI_DATE, CNI_CODE, CNI_NAME, CNI_IND, CNI_MV = "日期", "样本代码", "样本简称", "所属行业", "总市值(亿元)"
CNI_WEIGHT_COLS = ("权重（%）", "权重(%)", "权重（％）", "权重(%)")

WEIGHT_SUM_TOL = 0.005   # 100% ± 0.5%


class ParseError(ValueError):
    pass


@dataclass
class IndexSnapshot:
    index_code: str
    date: dt.date
    kind: str                                   # "cons" | "weight"
    names: dict[str, str] = field(default_factory=dict)        # 股票代码 → 简称
    industries: dict[str, str | None] = field(default_factory=dict)
    weights: dict[str, float] = field(default_factory=dict)    # 仅 kind=weight；小数；**禁止发布**
    mv: dict[str, float] = field(default_factory=dict)         # 总市值（元），仅国证文件有

    @property
    def codes(self) -> list[str]:
        return sorted(self.names)


# ---------------------------------------------------------------- 基础工具
def pad6(value) -> str:
    """证券代码补零到 6 位：1 / 1.0 / "000001" / "600000.0" → 6 位字符串。"""
    if value is None:
        raise ParseError("非法证券代码：None")
    s = str(value).strip()
    if re.fullmatch(r"\d+(\.0+)?", s):
        s = s.split(".")[0]
    if not re.fullmatch(r"\d{1,6}", s):
        raise ParseError(f"非法证券代码：{value!r}")
    return s.zfill(6)


def _parse_date(value) -> dt.date:
    if isinstance(value, dt.datetime):
        return value.date()
    if isinstance(value, dt.date):
        return value
    s = str(value).strip().split(" ")[0]
    for fmt in ("%Y%m%d", "%Y-%m-%d", "%Y/%m/%d"):
        try:
            return dt.datetime.strptime(s, fmt).date()
        except ValueError:
            pass
    raise ParseError(f"非法日期：{value!r}")


def _single_date(values) -> dt.date:
    dates = {_parse_date(x) for x in values if x is not None and str(x).strip() != ""}
    if len(dates) != 1:
        raise ParseError(f"文件内日期不唯一：{sorted(dates)}")
    return dates.pop()


def _clean_name(value) -> str:
    return re.sub(r"\s+", "", str(value))


def _norm_header(value) -> str:
    return re.sub(r"\s+", "", "" if value is None else str(value))


def _col(headers: list[str], candidates, label: str, *, required: bool = True) -> int | None:
    for cand in candidates:
        if cand in headers:
            return headers.index(cand)
    norm = {_norm_header(h): i for i, h in enumerate(headers)}
    for cand in candidates:
        key = _norm_header(cand)
        if key in norm:
            return norm[key]
    if required:
        raise ParseError(f"缺列 {label}（实际列：{headers}）")
    return None


def _cell(row: list, idx: int | None):
    if idx is None or idx >= len(row):
        return None
    return row[idx]


def _is_blank(row: list) -> bool:
    return all(v is None or str(v).strip() == "" for v in row)


# ---------------------------------------------------------------- 表格读取
def _read_csv(path: Path) -> tuple[list[str], list[list]]:
    delimiter = "\t" if path.suffix.lower() == ".tsv" else ","
    for enc in ("utf-8-sig", "gbk"):
        try:
            with open(path, "r", encoding=enc, newline="") as f:
                rows = [r for r in csv.reader(f, delimiter=delimiter) if not _is_blank(r)]
            break
        except UnicodeDecodeError:
            continue
    else:
        raise ParseError(f"{path.name} 编码无法识别（尝试 utf-8-sig / gbk）")
    if not rows:
        raise ParseError(f"{path.name} 为空")
    return [str(v).strip() for v in rows[0]], rows[1:]


def _read_xlsx(path: Path) -> tuple[list[str], list[list]]:
    try:
        import openpyxl
    except ImportError as exc:      # pragma: no cover - 取决于运行环境
        raise ParseError(f"解析 {path.name} 需要 openpyxl（pip install openpyxl）") from exc
    try:
        wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    except Exception as exc:
        raise ParseError(f"{path.name} 不是可读的 Excel 文件：{exc}") from exc
    try:
        ws = wb[wb.sheetnames[0]]
        rows = [list(r) for r in ws.iter_rows(values_only=True)]
    finally:
        wb.close()
    rows = [r for r in rows if not _is_blank(r)]
    if not rows:
        raise ParseError(f"{path.name} 为空")
    return ["" if v is None else str(v).strip() for v in rows[0]], rows[1:]


def _read_xls(path: Path) -> tuple[list[str], list[list]]:
    try:
        import xlrd
    except ImportError as exc:      # pragma: no cover - xlrd 为可选依赖
        raise ParseError(f"解析 {path.name} 需要 xlrd（pip install xlrd），或先另存为 .xlsx") from exc
    try:
        book = xlrd.open_workbook(str(path))
    except Exception as exc:
        raise ParseError(f"{path.name} 不是可读的 Excel 文件：{exc}") from exc
    sheet = book.sheet_by_index(0)
    rows: list[list] = []
    for r in range(sheet.nrows):
        row = []
        for c in range(sheet.ncols):
            cell = sheet.cell(r, c)
            value = cell.value
            if cell.ctype == xlrd.XL_CELL_DATE:
                try:
                    value = xlrd.xldate_as_datetime(value, book.datemode)
                except Exception:
                    pass
            elif cell.ctype == xlrd.XL_CELL_EMPTY:
                value = None
            row.append(value)
        rows.append(row)
    rows = [r for r in rows if not _is_blank(r)]
    if not rows:
        raise ParseError(f"{path.name} 为空")
    return ["" if v is None else str(v).strip() for v in rows[0]], rows[1:]


def _read_table(path: Path) -> tuple[list[str], list[list]]:
    suffix = path.suffix.lower()
    if suffix in (".csv", ".tsv", ".txt"):
        return _read_csv(path)
    if suffix in (".xlsx", ".xlsm"):
        return _read_xlsx(path)
    if suffix == ".xls":
        return _read_xls(path)
    raise ParseError(f"不支持的文件类型：{path.name}（支持 .csv/.tsv/.xlsx/.xls）")


# ---------------------------------------------------------------- 指数文件
def parse_csindex(path: Path, expected_rows: int | None = None) -> IndexSnapshot:
    """中证 cons / closeweight 文件（.xls/.xlsx/.csv）。"""
    path = Path(path)
    headers, rows = _read_table(path)
    i_date = _col(headers, (CSI_DATE,), CSI_DATE)
    i_code = _col(headers, (CSI_CODE,), CSI_CODE)
    i_name = _col(headers, (CSI_NAME,), CSI_NAME)
    i_index = _col(headers, (CSI_INDEX,), CSI_INDEX)
    i_weight = _col(headers, (CSI_WEIGHT,), CSI_WEIGHT, required=False)
    idx = {pad6(_cell(r, i_index)) for r in rows
           if _cell(r, i_index) is not None and str(_cell(r, i_index)).strip() != ""}
    if len(idx) != 1:
        raise ParseError(f"{path.name} 指数代码不唯一 {idx}")
    snap = IndexSnapshot(idx.pop(), _single_date([_cell(r, i_date) for r in rows]),
                         "weight" if i_weight is not None else "cons")
    for r in rows:
        c = pad6(_cell(r, i_code))
        if c in snap.names:
            raise ParseError(f"{path.name} 代码重复 {c}")
        snap.names[c] = _clean_name(_cell(r, i_name))
        snap.industries[c] = None   # 中证 cons/closeweight 不含行业（tech-plan §10.2-6）
        if snap.kind == "weight":
            raw = _cell(r, i_weight)
            try:
                w = float(str(raw).strip())
            except (TypeError, ValueError) as exc:
                raise ParseError(f"{path.name} {c} 权重非法：{raw!r}") from exc
            if not math.isfinite(w):
                raise ParseError(f"{path.name} {c} 权重非法：{raw!r}")
            snap.weights[c] = w / 100.0
    _validate(snap, path.name, expected_rows)
    return snap


def parse_cnindex(path: Path, index_code: str, expected_rows: int | None = None) -> IndexSnapshot:
    """国证样本文件（.xlsx/.xls/.csv）。"""
    path = Path(path)
    headers, rows = _read_table(path)
    wcol = _col(headers, CNI_WEIGHT_COLS, "权重", required=False)
    i_date = _col(headers, (CNI_DATE,), CNI_DATE)
    i_code = _col(headers, (CNI_CODE,), CNI_CODE)
    i_name = _col(headers, (CNI_NAME,), CNI_NAME)
    i_mv = _col(headers, (CNI_MV,), CNI_MV, required=False)
    snap = IndexSnapshot(index_code, _single_date([_cell(r, i_date) for r in rows]),
                         "weight" if wcol is not None else "cons")
    for r in rows:
        c = pad6(_cell(r, i_code))
        snap.names[c] = _clean_name(_cell(r, i_name))
        # 国证文件的「所属行业」是国证行业分类，不是中证一级行业 → 暂不发布
        snap.industries[c] = None
        if wcol is not None:
            raw = _cell(r, wcol)
            w = "" if raw is None else str(raw).strip()
            if w in ("--", "—", "", "nan", "None"):
                raise ParseError(f"{path.name} {c} 权重缺失（每日文件只有前 10 大权重，不能作月末全量）")
            try:
                snap.weights[c] = float(w) / 100.0
            except ValueError as exc:
                raise ParseError(f"{path.name} {c} 权重非法：{raw!r}") from exc
            if not math.isfinite(snap.weights[c]):
                raise ParseError(f"{path.name} {c} 权重非法：{raw!r}")
        mv = _cell(r, i_mv)
        if mv is not None and str(mv).strip() not in ("", "--", "—", "nan", "None"):
            try:
                snap.mv[c] = float(str(mv).strip()) * 1e8
            except ValueError as exc:
                raise ParseError(f"{path.name} {c} 总市值非法：{mv!r}") from exc
            if not math.isfinite(snap.mv[c]):
                raise ParseError(f"{path.name} {c} 总市值非法：{mv!r}")
    _validate(snap, path.name, expected_rows)
    return snap


def _validate(snap: IndexSnapshot, name: str, expected_rows: int | None) -> None:
    if expected_rows and len(snap.names) != expected_rows:
        raise ParseError(f"{name} 行数 {len(snap.names)} ≠ 预期 {expected_rows}")
    if snap.kind == "weight":
        s = sum(snap.weights.values())
        if abs(s - 1.0) > WEIGHT_SUM_TOL:
            raise ParseError(f"{name} 权重合计 {s:.4%} 超出 100%±0.5%")


# ---------------------------------------------------------------- 份额 / 净值
def wan_to_shares(value) -> int:
    """万份（可能带千分位逗号）→ 份（整数）。

    与旧实现一致：Decimal 默认上下文取整（ROUND_HALF_EVEN），避免浮点误差；
    正常业务数据（≤2 位小数的万份）结果与「四舍五入」相同。
    """
    try:
        d = Decimal(str(value).replace(",", "").strip())
        return int((d * 10000).to_integral_value())
    except (InvalidOperation, ValueError, TypeError) as exc:
        raise ParseError(f"非法份额（万份）：{value!r}") from exc


def _load_json(obj_or_text):
    if isinstance(obj_or_text, Path):
        obj_or_text = obj_or_text.read_text(encoding="utf-8")
    if isinstance(obj_or_text, (bytes, bytearray)):
        obj_or_text = bytes(obj_or_text).decode("utf-8-sig")
    if isinstance(obj_or_text, str):
        try:
            return json.loads(obj_or_text)
        except json.JSONDecodeError as exc:
            raise ParseError(f"JSON 解析失败：{exc}") from exc
    return obj_or_text


def parse_sse(obj_or_text, codes: set[str] | None = None) -> dict[str, tuple[dt.date, int, str]]:
    """上交所 COMMON_SSE_ZQPZ_ETFZL_XXPL_ETFGM_SEARCH_L：返回 {code: (STAT_DATE, 份额, ETF_TYPE)}。"""
    obj = _load_json(obj_or_text)
    rows = ((obj.get("pageHelp") or {}).get("data") or obj.get("result") or []) if isinstance(obj, dict) else []
    out: dict[str, tuple[dt.date, int, str]] = {}
    for r in rows:
        c = str(r["SEC_CODE"]).zfill(6)
        if codes and c not in codes:
            continue
        out[c] = (dt.date.fromisoformat(str(r["STAT_DATE"])), wan_to_shares(r["TOT_VOL"]),
                  r.get("ETF_TYPE", ""))
    return out


def parse_szse(obj_or_text) -> dict[dt.date, int]:
    """深交所 scsj_fund_jjgm：返回 {size_date: 份额}。接受原始响应（[{metadata,data}]）或已合并的 data 列表。"""
    obj = _load_json(obj_or_text)
    rows = obj or []
    if isinstance(obj, dict):
        rows = obj.get("data") or []
    elif obj and isinstance(obj, list) and isinstance(obj[0], dict) and "metadata" in obj[0]:
        rows = obj[0].get("data") or []
    return {dt.date.fromisoformat(str(r["size_date"])): wan_to_shares(r["current_size"]) for r in rows}


def parse_em_nav(obj_or_text) -> dict[dt.date, float]:
    """东方财富 lsjz：只取单位净值 DWJZ，不使用累计净值（PRD §7.2）。"""
    obj = _load_json(obj_or_text)
    rows = ((obj.get("Data") or {}).get("LSJZList")) or [] if isinstance(obj, dict) else []
    out: dict[dt.date, float] = {}
    for r in rows:
        v = str(r.get("DWJZ", "")).strip()
        if v:
            out[dt.date.fromisoformat(str(r["FSRQ"]))] = float(v)
    return out
