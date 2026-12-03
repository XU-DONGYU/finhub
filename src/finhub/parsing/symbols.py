"""标的代码规范化：内部统一 6 位代码 + 交易所后缀。

规则与旧系统保持一致：
- 股票：600/601/603/605/688 -> SH；000/001/002/003/300/301 -> SZ；4/8/92 -> BJ
- ETF：51/56/58 -> SH；15/16 -> SZ
- 可转债：110/111/113/118 -> SH；12x -> SZ
- 美股 ETF：字母 ticker，不补后缀
"""
from __future__ import annotations

import re

from ..errors import ValidationError

_CODE_RE = re.compile(r"^(?:(sh|sz|bj))?(\d{6})$", re.I)
_THS_RE = re.compile(r"^(\d{6})\.(SH|SZ|BJ)$", re.I)
_US_RE = re.compile(r"^[A-Z][A-Z0-9.\-]{0,9}$")


def infer_asset(raw: str) -> str:
    """根据代码前缀推断资产类别（etf / cb / stock / us_etf）。"""
    value = (raw or "").strip()
    cleaned = re.sub(r"^(sh|sz|bj)[.\-]?(\d{6})$", r"\1\2", value, flags=re.I)
    m = _THS_RE.fullmatch(cleaned) or _CODE_RE.fullmatch(cleaned)
    if m:
        digits = m.group(1) if _THS_RE.fullmatch(cleaned) else m.group(2)
        if digits.startswith(("51", "52", "56", "58", "15", "16")):
            return "etf"
        if digits.startswith(("11", "12")):
            return "cb"
        return "stock"
    if _US_RE.fullmatch(value.upper()):
        return "us_etf"
    return "stock"


def infer_exchange(code: str, asset: str = "stock") -> str:
    if asset == "us_etf":
        return "US"
    if asset == "index":
        return "SZ" if code.startswith("399") else "SH"
    if asset == "etf":
        if code.startswith(("51", "56", "58")):
            return "SH"
        if code.startswith(("15", "16")):
            return "SZ"
    if asset == "cb":
        if code.startswith(("110", "111", "113", "118")):
            return "SH"
        if code.startswith(("12",)):
            return "SZ"
    if code.startswith(("600", "601", "603", "605", "688", "689")):
        return "SH"
    if code.startswith(("000", "001", "002", "003", "300", "301")):
        return "SZ"
    if code.startswith(("4", "8", "92")):
        return "BJ"
    raise ValidationError(f"无法推断 {code} 的交易所，请使用带 sh/sz/bj 前缀的代码")


def normalize_code(raw: str, asset: str = "stock") -> tuple[str, str]:
    """返回 (code, exchange)。接受 600000 / sh600000 / 600000.SH。"""
    value = (raw or "").strip()
    if not value:
        raise ValidationError("代码不能为空")
    if asset == "us_etf":
        ticker = value.upper()
        if not _US_RE.fullmatch(ticker):
            raise ValidationError(f"美股 ETF 代码格式错误：{raw}")
        return ticker, "US"
    m = _THS_RE.fullmatch(value)
    if m:
        return m.group(1), m.group(2).upper()
    m = _CODE_RE.fullmatch(value)
    if m:
        prefix, digits = (m.group(1) or "").lower(), m.group(2)
        exchange = prefix.upper() if prefix else infer_exchange(digits, asset)
        return digits, exchange
    raise ValidationError(f"代码格式错误：{raw}（示例：600000 / sh600000 / 600000.SH）")


def thscode(code: str, exchange: str) -> str:
    return f"{code}.{exchange.upper()}"


def tencent_symbol(code: str, exchange: str) -> str:
    return f"{exchange.lower()}{code}"


def display_code(code: str, exchange: str) -> str:
    return f"{code}.{exchange.upper()}" if exchange and exchange != "US" else code
