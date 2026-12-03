"""iFinD quantapi 适配器（可选）。

鉴权：``POST /get_access_token``，Header ``refresh_token`` → ``access_token``（约 7 天）；
token 缓存在内存，可选落盘（默认 ``<data_dir>/ifind_access_token.json``，仅含 access_token）。
数据：``POST /cmd_history_quotation``（CPS=6 前复权），按单元格计费，只做小批量补充。

quantapi 没有公开的逐笔快照端点，``quote`` 用最近两根日 K 合成，并标注
``source="ifind:eod"``，不冒充实时行情。
"""
from __future__ import annotations

import datetime as dt
import json
import os
from pathlib import Path
from typing import Callable, Mapping, Sequence

from ..errors import DataUnavailableError, SourceError, ValidationError
from ..parsing.ifind import IFindTokenError, check_error, parse_basic, parse_history, synthesize_quote
from ..parsing.symbols import normalize_code, thscode
from .base import Bar, InstrumentInfo, MarketDataSource, Quote
from .http import HttpClient

TZ8 = dt.timezone(dt.timedelta(hours=8))

_TOKEN_TTL_SECONDS = 7 * 86_400 - 1_800  # 官方约 7 天，提前 30 分钟过期

_INDICATORS = "open,high,low,close,volume,amount"


class IFindSource(MarketDataSource):
    id = "ifind"
    display_name = "同花顺 iFinD"
    kind = "market"
    capabilities = frozenset({"quote", "bars", "universe", "fundamentals"})

    def __init__(
        self,
        http: HttpClient,
        *,
        base_url: str,
        refresh_token: str = "",
        access_token: str = "",
        token_file: str | Path | None = None,
        names: Mapping[str, str] | None = None,
        now: Callable[[], dt.datetime] | None = None,
    ):
        self.http = http
        self.base_url = base_url.rstrip("/")
        self.refresh_token = (refresh_token or "").strip()
        self.access_token = (access_token or "").strip()
        self.token_file = Path(token_file) if token_file else None
        self._names = dict(names or {})
        self._now = now or (lambda: dt.datetime.now(TZ8))

        self._token_value = self.access_token
        self._token_expires_at = 0.0
        if not self._token_value and self.token_file is not None:
            self._load_token_cache()

    # ---------------------------------------------------------------- 凭据缓存
    @property
    def enabled(self) -> bool:
        return bool(self.refresh_token or self.access_token or self._token_value)

    def _load_token_cache(self) -> None:
        if self.token_file is None or not self.token_file.exists():
            return
        try:
            cached = json.loads(self.token_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        token = str(cached.get("access_token") or "").strip()
        expires_at = float(cached.get("expires_at") or 0.0)
        now = self._now().timestamp()
        if token and (expires_at <= 0 or expires_at > now + 300):
            self._token_value = token
            self._token_expires_at = expires_at

    def _save_token_cache(self) -> None:
        if self.token_file is None or not self._token_value:
            return
        try:
            self.token_file.parent.mkdir(parents=True, exist_ok=True)
            self.token_file.write_text(
                json.dumps(
                    {"access_token": self._token_value, "expires_at": self._token_expires_at},
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            os.chmod(self.token_file, 0o600)
        except OSError:
            # 缓存写失败不影响主流程，不导出任何凭据到日志。
            pass

    def _clear_token_cache(self) -> None:
        if self.token_file is None:
            return
        try:
            self.token_file.unlink(missing_ok=True)
        except OSError:
            pass

    def _invalidate_token(self) -> None:
        self._token_value = ""
        self._token_expires_at = 0.0
        self._clear_token_cache()

    def _token(self, force: bool = False) -> str:
        now = self._now().timestamp()
        if not force and self._token_value:
            if self._token_expires_at <= 0 or self._token_expires_at > now + 300:
                return self._token_value
        if not self.refresh_token:
            if self._token_value and not force:
                return self._token_value
            raise SourceError("iFinD access_token 已失效且未配置 refresh_token")
        response = self.http.post_json(
            self._url("get_access_token"),
            {},
            headers={"Content-Type": "application/json", "refresh_token": self.refresh_token},
        )
        if not isinstance(response, dict):
            raise SourceError("iFinD 换取 access_token 返回非 JSON 对象")
        code = response.get("errorcode")
        if str(code) != "0":
            raise SourceError(f"iFinD 换取 access_token 失败（errorcode={code}）")
        data = response.get("data") if isinstance(response.get("data"), dict) else {}
        token = str((data or {}).get("access_token") or "").strip()
        if not token:
            raise SourceError("iFinD 换取 access_token 响应缺少 token")
        self._token_value = token
        self._token_expires_at = now + _TOKEN_TTL_SECONDS
        self._save_token_cache()
        return token

    # ---------------------------------------------------------------- 请求
    def _url(self, path: str) -> str:
        return f"{self.base_url}/{path.lstrip('/')}"

    def _post(self, path: str, payload: dict) -> dict:
        if not self.enabled:
            raise DataUnavailableError("iFinD 未配置 refresh_token/access_token")
        refreshed = False
        while True:
            token = self._token(force=refreshed)
            response = self.http.post_json(
                self._url(path),
                payload,
                headers={"Content-Type": "application/json", "access_token": token},
            )
            try:
                check_error(response)
            except IFindTokenError as exc:
                if refreshed or not self.refresh_token:
                    reason = "刷新后仍被拒绝" if refreshed else "且未配置 refresh_token"
                    raise SourceError(f"iFinD access_token 失效（{reason}）") from exc
                refreshed = True
                self._invalidate_token()
                continue
            return response

    @staticmethod
    def _require_asset(asset: str) -> None:
        if asset == "us_etf":
            raise DataUnavailableError("iFinD quantapi 适配器不支持美股 ETF")

    def _thscode(self, code: str, asset: str) -> str:
        self._require_asset(asset)
        digits, exchange = normalize_code(code, asset)
        return thscode(digits, exchange)

    def _display_name(self, digits: str, exchange: str) -> str:
        return str(
            self._names.get(digits) or self._names.get(thscode(digits, exchange)) or ""
        ).strip()

    # ---------------------------------------------------------------- 行情
    def quote(self, code: str, asset: str = "stock") -> Quote | None:
        """quantapi 无逐笔快照时，用最近两根日 K 合成；不冒充实时。"""
        digits, exchange = normalize_code(code, asset)
        bars = self.bars(code, 5, asset=asset, adjust="qfq")
        return synthesize_quote(
            bars,
            code=digits,
            name=self._display_name(digits, exchange),
            source="ifind:eod",
        )

    def quotes(self, codes: Sequence[str], asset: str = "stock") -> list[Quote]:
        """逐只合成 EOD 快照；成本随代码数增长，批量行情应优先腾讯/fuyao。"""
        result: list[Quote] = []
        for code in codes:
            quote = self.quote(code, asset=asset)
            if quote is not None:
                result.append(quote)
        return result

    def bars(
        self, code: str, days: int, *, asset: str = "stock", adjust: str = "qfq"
    ) -> list[Bar]:
        if (adjust or "qfq").lower() not in {"qfq", "forward"}:
            raise ValidationError("iFinD 适配器仅提供前复权（CPS=6）日 K，请改用腾讯/fuyao")
        days = max(int(days), 1)
        end_dt = self._now()
        start_dt = end_dt - dt.timedelta(days=max(days * 2, days + 30) + 10)
        payload = {
            "codes": self._thscode(code, asset),
            "indicators": _INDICATORS,
            "startdate": start_dt.strftime("%Y-%m-%d"),
            "enddate": end_dt.strftime("%Y-%m-%d"),
            "functionpara": {"CPS": "6"},
        }
        data = self._post("cmd_history_quotation", payload)
        bars = parse_history(data, source=self.id)
        return bars[-days:]

    def universe(self, asset: str) -> list[InstrumentInfo]:
        """quantapi 无公开全市场目录端点，返回空；股票池请使用 fuyao/meta。"""
        return []

    def fundamentals(self, codes: Sequence[str], indicators: Sequence[str], date: str) -> dict:
        thscodes = [self._thscode(code, "stock") for code in codes]
        payload = {
            "codes": ",".join(thscodes),
            "indipara": [
                {"indicator": indicator, "indiparams": [date]} for indicator in indicators
            ],
        }
        data = self._post("basic_data_service", payload)
        return parse_basic(data)
