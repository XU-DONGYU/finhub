"""``scripts/verify_realism.py`` 离线契约：费用/Tick/自洽性必须硬失败。"""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from typing import Any, Mapping

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "verify_realism.py"


def _load_script():
    spec = importlib.util.spec_from_file_location("verify_realism_under_test", SCRIPT)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _summary(asset: str = "stock") -> dict[str, Any]:
    stock = asset == "stock"
    return {
        "code": "600000" if stock else "510300",
        "asset": asset,
        "stamp_tax_rate": 0.0005 if stock else 0.0,
        "transfer_fee_pct": 0.001 if stock else 0.0,
        "tick_size": 0.01 if stock else 0.001,
        "t_plus": 1,
        "price_limit_pct": 9.9,
        "return_pct": 1.5,
        "annual_pct": 12.0,
        "max_drawdown_pct": 3.2,
        "total_fees": 12.5,
        "buy_count": 4,
        "sell_count": 3,
        "rounds": 3,
        "skipped_buys": 0,
        "limit_locked_bars": 0,
    }


class _Response:
    def __init__(self, status_code: int, payload: Mapping[str, Any]) -> None:
        self.status_code = status_code
        self._payload = dict(payload)
        self.headers: dict[str, str] = {}

    def json(self):
        return self._payload


class _Session:
    def __init__(self, *, stock: dict[str, Any] | None = None, etf: dict[str, Any] | None = None):
        self.stock = stock or _summary("stock")
        self.etf = etf or _summary("etf")
        self.calls: list[dict[str, Any]] = []

    def post(self, url: str, json: Any = None, timeout: float | None = None):
        self.calls.append({"url": url, "json": json})
        code = str((json or {}).get("code") or "")
        if not code:
            return _Response(
                400,
                {"ok": False, "error": {"code": "INVALID_ARGUMENT", "message": "代码不能为空"}},
            )
        summary = self.stock if code in ("600000", "sh.600000") else self.etf
        return _Response(200, {"ok": True, "data": {"summary": summary}})


def test_verify_summary_accepts_stock_and_etf():
    module = _load_script()
    module.verify_summary(_summary("stock"), "stock")
    module.verify_summary(_summary("etf"), "etf")


def test_wrong_stock_stamp_tax_fails_hard():
    module = _load_script()
    summary = _summary("stock")
    summary["stamp_tax_rate"] = 0.001
    try:
        module.verify_summary(summary, "stock")
    except module.RealismError as exc:
        assert "stamp_tax_rate" in str(exc)
    else:  # pragma: no cover - 断言失败路径
        raise AssertionError("错误印花税必须失败")


def test_etf_nonzero_transfer_fee_fails_hard():
    module = _load_script()
    summary = _summary("etf")
    summary["transfer_fee_pct"] = 0.001
    try:
        module.verify_summary(summary, "etf")
    except module.RealismError as exc:
        assert "transfer_fee_pct" in str(exc)
    else:  # pragma: no cover
        raise AssertionError("ETF 过户费必须为 0")


def test_zero_trade_with_nonzero_return_fails():
    module = _load_script()
    summary = _summary("stock")
    summary.update({"buy_count": 0, "sell_count": 0, "rounds": 0, "return_pct": 5.0, "total_fees": 0.0})
    try:
        module.verify_summary(summary, "stock")
    except module.RealismError as exc:
        assert "零成交" in str(exc)
    else:  # pragma: no cover
        raise AssertionError("零成交高收益必须失败")


def test_main_passes_with_valid_payloads():
    module = _load_script()
    session = _Session()
    assert module.main(["--base-url", "http://example.invalid/api/v1"], session=session) == 0
    assert [call["json"]["code"] for call in session.calls] == ["600000", "510300", ""]


def test_main_returns_one_on_business_assertion_failure():
    module = _load_script()
    bad = _summary("stock")
    bad["tick_size"] = 0.001
    session = _Session(stock=bad)
    assert module.main(["--base-url", "http://example.invalid/api/v1"], session=session) == 1


def test_main_returns_two_when_empty_code_is_not_400():
    module = _load_script()

    class _BadBoundary(_Session):
        def post(self, url: str, json: Any = None, timeout: float | None = None):
            code = str((json or {}).get("code") or "")
            if not code:
                self.calls.append({"url": url, "json": json})
                return _Response(200, {"ok": True, "data": {}})
            return super().post(url, json, timeout)

    assert module.main(["--base-url", "http://example.invalid/api/v1"], session=_BadBoundary()) == 2


def test_summary_extraction_handles_wrapped_and_direct_payloads():
    module = _load_script()
    summary = _summary("stock")
    assert module._summary({"ok": True, "data": {"summary": summary}})["code"] == "600000"
    assert module._summary({"summary": summary})["code"] == "600000"


def test_unknown_asset_is_rejected():
    module = _load_script()
    try:
        module.verify_summary(_summary("stock"), "bond")
    except module.RealismError as exc:
        assert "未知资产类型" in str(exc)
    else:  # pragma: no cover
        raise AssertionError("未知资产必须失败")


def test_missing_required_summary_key_is_rejected():
    module = _load_script()
    summary = _summary("stock")
    summary.pop("total_fees")
    try:
        module.verify_summary(summary, "stock")
    except module.RealismError as exc:
        assert "缺少现实规则字段" in str(exc)
    else:  # pragma: no cover
        raise AssertionError("缺字段必须失败")


def test_non_numeric_and_non_finite_fields_are_rejected():
    module = _load_script()
    for bad in ("not-a-number", float("nan")):
        summary = _summary("stock")
        summary["total_fees"] = bad
        try:
            module.verify_summary(summary, "stock")
        except module.RealismError as exc:
            assert "total_fees" in str(exc)
        else:  # pragma: no cover
            raise AssertionError(f"{bad!r} 必须失败")


def test_negative_fees_counters_and_bad_drawdown_are_rejected():
    module = _load_script()
    summary = _summary("stock")
    summary.update(
        {
            "total_fees": -1.0,
            "buy_count": -1,
            "sell_count": -1,
            "rounds": -1,
            "skipped_buys": -1,
            "limit_locked_bars": -1,
            "max_drawdown_pct": 120.0,
        }
    )
    try:
        module.verify_summary(summary, "stock")
    except module.RealismError as exc:
        message = str(exc)
        assert "total_fees" in message
        assert "不能为负" in message
        assert "max_drawdown_pct" in message
    else:  # pragma: no cover
        raise AssertionError("负费用/计数必须失败")


def test_rounds_exceeding_buy_or_sell_is_rejected():
    module = _load_script()
    summary = _summary("stock")
    summary.update({"buy_count": 1, "sell_count": 1, "rounds": 2})
    try:
        module.verify_summary(summary, "stock")
    except module.RealismError as exc:
        assert "rounds=2" in str(exc)
    else:  # pragma: no cover
        raise AssertionError("rounds 不自洽必须失败")


def test_trades_with_zero_fees_are_rejected():
    module = _load_script()
    summary = _summary("stock")
    summary["total_fees"] = 0.0
    try:
        module.verify_summary(summary, "stock")
    except module.RealismError as exc:
        assert "有成交时 total_fees" in str(exc)
    else:  # pragma: no cover
        raise AssertionError("有成交零费用必须失败")


def test_asset_and_int_rule_mismatch_is_rejected():
    module = _load_script()
    summary = _summary("etf")
    summary["asset"] = "stock"
    summary["t_plus"] = 0
    try:
        module.verify_summary(summary, "etf")
    except module.RealismError as exc:
        message = str(exc)
        assert "asset" in message
        assert "t_plus" in message
    else:  # pragma: no cover
        raise AssertionError("资产/T+1 不符必须失败")


def test_fetch_run_non_2xx_is_contract_error():
    module = _load_script()

    class _Bad(_Session):
        def post(self, url: str, json: Any = None, timeout: float | None = None):
            return _Response(500, {"ok": False})

    try:
        module.fetch_run("http://example.invalid/api/v1", "600000", session=_Bad())
    except module.ContractError as exc:
        assert "HTTP 500" in str(exc)
    else:  # pragma: no cover
        raise AssertionError("非 2xx 必须抛 ContractError")


def test_body_rejects_non_json_and_non_object():
    module = _load_script()

    class _NotJson:
        def json(self):
            raise ValueError("boom")

    try:
        module._body(_NotJson())
    except module.ContractError as exc:
        assert "合法 JSON" in str(exc)
    else:  # pragma: no cover
        raise AssertionError("非 JSON 必须失败")

    class _List:
        def json(self):
            return []

    try:
        module._body(_List())
    except module.ContractError as exc:
        assert "顶层必须是对象" in str(exc)
    else:  # pragma: no cover
        raise AssertionError("非对象必须失败")


def test_summary_missing_is_contract_error():
    module = _load_script()
    try:
        module._summary({"ok": True, "data": {"context": {}}})
    except module.ContractError as exc:
        assert "缺少 summary" in str(exc)
    else:  # pragma: no cover
        raise AssertionError("缺 summary 必须失败")


def test_fetch_run_returns_direct_payload_when_not_wrapped():
    module = _load_script()
    summary = _summary("stock")

    class _Direct(_Session):
        def post(self, url: str, json: Any = None, timeout: float | None = None):
            return _Response(200, {"summary": summary})

    data = module.fetch_run("http://example.invalid/api/v1", "600000", session=_Direct())
    assert data["summary"]["code"] == "600000"


def test_main_returns_two_on_non_json_response():
    module = _load_script()

    class _NotJsonResponse(_Response):
        def json(self):
            raise ValueError("boom")

    class _Bad(_Session):
        def post(self, url: str, json: Any = None, timeout: float | None = None):
            return _NotJsonResponse(200, {})

    assert module.main(["--base-url", "http://example.invalid/api/v1"], session=_Bad()) == 2


def test_main_returns_two_on_missing_summary():
    module = _load_script()

    class _Bad(_Session):
        def post(self, url: str, json: Any = None, timeout: float | None = None):
            return _Response(200, {"ok": True, "data": {"context": {}}})

    assert module.main(["--base-url", "http://example.invalid/api/v1"], session=_Bad()) == 2


def test_number_missing_field_is_rejected():
    module = _load_script()
    try:
        module._number({"return_pct": 1.0}, "total_fees")
    except module.RealismError as exc:
        assert "缺少字段 total_fees" in str(exc)
    else:  # pragma: no cover
        raise AssertionError("缺数字字段必须失败")


def test_zero_trade_with_nonzero_fees_is_rejected():
    module = _load_script()
    summary = _summary("stock")
    summary.update(
        {
            "buy_count": 0,
            "sell_count": 0,
            "rounds": 0,
            "return_pct": 0.0,
            "total_fees": 5.0,
        }
    )
    try:
        module.verify_summary(summary, "stock")
    except module.RealismError as exc:
        assert "零成交时 total_fees" in str(exc)
    else:  # pragma: no cover
        raise AssertionError("零成交有费用必须失败")
