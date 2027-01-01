"""API 契约（Pydantic v2）。所有响应都通过 ApiResponse 包裹。"""
from __future__ import annotations

from typing import Any, Generic, Literal, TypeVar

from pydantic import BaseModel, Field, field_validator, model_validator

T = TypeVar("T")


class Meta(BaseModel):
    schema_version: int = 1
    generated_at: str = ""
    as_of: str | None = None
    source: str | None = None


class ApiResponse(BaseModel, Generic[T]):
    ok: bool = True
    data: T
    meta: Meta = Field(default_factory=Meta)


class ErrorInfo(BaseModel):
    code: str
    message: str
    detail: str | None = None


class ErrorResponse(BaseModel):
    ok: bool = False
    error: ErrorInfo


class HealthData(BaseModel):
    status: Literal["ok", "degraded"]
    version: str
    db: bool
    db_size_mb: float | None = None
    last_screen_run: str | None = None
    last_track_sync: str | None = None


class SourceInfo(BaseModel):
    id: str
    name: str
    kind: str | None = None
    data_date: str | None = None
    last_ok_at: str | None = None
    stale: bool = False
    latency_ms: int | None = None
    error: str | None = None


class QuoteOut(BaseModel):
    code: str
    name: str
    exchange: str = ""
    price: float
    prev_close: float = 0
    change: float = 0
    change_pct: float = 0
    high: float = 0
    low: float = 0
    amount: float = 0
    turnover_pct: float = 0
    amplitude_pct: float = 0
    pe_ttm: float | None = None
    total_mv: float | None = None
    ts: str = ""
    source: str = ""


class BarOut(BaseModel):
    date: str
    open: float
    high: float
    low: float
    close: float
    volume: float = 0
    amount: float = 0


class AssetStat(BaseModel):
    asset: str
    label: str
    total: int
    passed: int
    avg_score: float | None = None
    as_of: str | None = None
    top: list[dict[str, Any]] = Field(default_factory=list)


class OverviewData(BaseModel):
    market: dict[str, Any] = Field(default_factory=dict)
    screener: dict[str, Any] = Field(default_factory=dict)
    track: dict[str, Any] = Field(default_factory=dict)
    overlap: dict[str, Any] = Field(default_factory=dict)
    sources: list[SourceInfo] = Field(default_factory=list)
    running_jobs: list[dict[str, Any]] = Field(default_factory=list)


class ScreenerAssetsData(BaseModel):
    run_id: int | None = None
    as_of: str | None = None
    assets: list[AssetStat]


class ScreenItem(BaseModel):
    asset: str
    code: str
    name: str
    exchange: str | None = None
    sector: str | None = None
    listing_date: str | None = None
    passed: bool
    score: float | None = None
    grade: str = "-"
    as_of: str | None = None
    close: float | None = None
    prev_close: float | None = None
    change_pct: float | None = None
    n_days: int | None = None
    vol_ann: float | None = None
    atr_pct: float | None = None
    amp20: float | None = None
    adf_p: float | None = None
    hurst: float | None = None
    half_life: float | None = None
    adx: float | None = None
    ch_width: float | None = None
    crossings: int | None = None
    slope_ann: float | None = None
    avg_amount: float | None = None
    turnover: float | None = None
    limit_ratio: float | None = None
    suspend_ratio: float | None = None
    # 可转债
    cb_price: float | None = None
    conv_price: float | None = None
    conv_value: float | None = None
    premium_rate: float | None = None
    pure_bond_value: float | None = None
    pure_bond_premium: float | None = None
    double_low: float | None = None
    remain_years: float | None = None
    issue_scale: float | None = None
    rating: str | None = None
    rating_rank: int | None = None
    redeem_days: int | None = None
    redeem_need: int | None = None
    redeem_progress: float | None = None
    redeem_triggered: bool = False
    ytm: float | None = None
    stock_code: str | None = None
    stock_name: str | None = None
    # 附加
    plan: dict[str, Any] = Field(default_factory=dict)
    score_detail: dict[str, Any] = Field(default_factory=dict)
    fail_reasons: list[str] = Field(default_factory=list)
    reasons: list[str] = Field(default_factory=list)
    flags: list[str] = Field(default_factory=list)


class PageData(BaseModel):
    items: list[Any]
    page: int
    page_size: int
    total: int
    total_pages: int


class ScreenPageData(BaseModel):
    asset: str
    label: str
    run_id: int | None = None
    as_of: str | None = None
    page: int
    page_size: int
    total: int
    total_pages: int
    items: list[ScreenItem]


class SeriesData(BaseModel):
    dates: list[str] = Field(default_factory=list)
    close: list[float | None] = Field(default_factory=list)
    ma60: list[float | None] = Field(default_factory=list)
    amount: list[float | None] = Field(default_factory=list)
    atr_upper: list[float | None] = Field(default_factory=list)
    atr_lower: list[float | None] = Field(default_factory=list)


class ScreenDetailData(BaseModel):
    item: ScreenItem
    checks: list[dict[str, Any]] = Field(default_factory=list)
    score_detail: dict[str, Any] = Field(default_factory=dict)
    plan: dict[str, Any] = Field(default_factory=dict)
    series: SeriesData = Field(default_factory=SeriesData)
    # 指标来源（如 bar_daily:qfq:750 / as_of）与单位（change_pct/vol_ann/atr_pct 等为百分数）
    metric_sources: dict[str, Any] = Field(default_factory=dict)
    metric_units: dict[str, str] = Field(default_factory=dict)
    notes: list[str] = Field(default_factory=list)


class GridAnalyzeRequest(BaseModel):
    code: str = Field(..., min_length=2, max_length=12)
    capital: float = Field(100_000, ge=1_000, le=100_000_000)
    fee_pct: float = Field(0.025, ge=0, le=0.3, description="单边佣金 %")
    min_fee: float = Field(5.0, ge=0, le=100)
    main_ratio: float = Field(0.7, ge=0.5, le=1.0)
    init_position: float = Field(0.0, ge=0, le=1.0)
    stop_loss_pct: float = Field(5.0, ge=0, le=50)
    force_refresh: bool = False

    @field_validator("code")
    @classmethod
    def _strip(cls, v: str) -> str:
        return v.strip()


class GridAnalyzeData(BaseModel):
    params: dict[str, Any]
    quote: dict[str, Any]
    liquidity: dict[str, Any]
    volatility: dict[str, Any]
    trend: dict[str, Any]
    axis: dict[str, Any]
    main_grid: dict[str, Any]
    aux_grid: dict[str, Any]
    backtest: dict[str, Any]
    backtest_meta: dict[str, Any]
    risks: list[str]
    kline_tail: list[BarOut]
    source: str = ""
    as_of: str | None = None
    # 指标来源：price=tencent:realtime；vol_ann/atr_pct=bar_daily:qfq:250；as_of=最新 bar 日期
    metric_sources: dict[str, Any] = Field(default_factory=dict)


class SweepRequest(BaseModel):
    code: str = Field(..., min_length=2, max_length=12)
    capital: float = Field(100_000, ge=1_000, le=100_000_000)
    fee_pct: float = Field(0.025, ge=0, le=0.3)
    min_fee: float = Field(5.0, ge=0, le=100)
    history_days: int = Field(250, ge=120, le=750)
    calib_days: int = Field(120, ge=60, le=400)
    test_days: int = Field(60, ge=20, le=200)
    step: int = Field(60, ge=20, le=200)
    gap_scales: list[float] = Field(default_factory=lambda: [0.8, 0.9, 1.0, 1.1, 1.2],
                                    max_length=20)
    stop_losses: list[float] = Field(default_factory=lambda: [0.0, 3.0, 5.0, 8.0],
                                     max_length=20)
    init_positions: list[float] = Field(default_factory=lambda: [0.0], max_length=10)
    metric: str = "plateau_score"


class SweepData(BaseModel):
    code: str
    name: str
    x_values: list[float]
    y_values: list[float]
    cells: list[list[float | None]]
    metric: str
    windows: int
    best: dict[str, Any] | None = None
    generated_at: str


class EtfFlowItem(BaseModel):
    code: str
    name: str
    manager: str | None = None
    group_id: str | None = None
    exchange: str | None = None
    cross_market: bool | None = None
    status: str | None = None
    s_t: int | None = None
    s_prev: int | None = None
    delta_s: int | None = None
    r: float | None = None
    nav: float | None = None
    nav_source: str | None = None
    amount_est: float | None = None
    z: float | None = None
    r_p99: float | None = None
    p99_basis: str | None = None
    qualified_days: int | None = None
    signal: str | None = None
    group_l2: bool = False


class EtfFlowData(BaseModel):
    date: str | None = None
    dates: list[str] = Field(default_factory=list)
    items: list[EtfFlowItem] = Field(default_factory=list)
    groups: list[dict[str, Any]] = Field(default_factory=list)
    total: dict[str, Any] = Field(default_factory=dict)
    signals: list[dict[str, Any]] = Field(default_factory=list)


class EtfSignalItem(BaseModel):
    date: str
    level: str
    group_id: str | None = None
    group_name: str | None = None
    code: str | None = None
    name: str | None = None
    direction: str | None = None
    amount_est: float | None = None
    delta_shares: int | None = None
    text: str = ""
    payload: dict[str, Any] = Field(default_factory=dict)


class DragonTigerData(BaseModel):
    trade_date: str | None = None
    board_type: str = "all"
    count: int = 0
    stock_count: int = 0
    items: list[dict[str, Any]] = Field(default_factory=list)
    hot_money_items: list[dict[str, Any]] = Field(default_factory=list)
    dates: list[str] = Field(default_factory=list)


class OverlapPairData(BaseModel):
    weight_date: str | None = None
    a: str
    b: str
    status: str
    metrics: dict[str, Any] = Field(default_factory=dict)
    ind_dist: list[dict[str, Any]] = Field(default_factory=list)
    suppressed: str | None = None
    narrative: str = ""


class OverlapMatrixData(BaseModel):
    weight_date: str | None = None
    codes: list[dict[str, Any]] = Field(default_factory=list)
    smin: list[list[float | None]] = Field(default_factory=list)
    count: list[list[float | None]] = Field(default_factory=list)
    jac: list[list[float | None]] = Field(default_factory=list)


class OverlapMembersData(BaseModel):
    weight_date: str | None = None
    a: str
    b: str
    belong: str
    total: int
    page: int
    page_size: int
    total_pages: int
    items: list[dict[str, Any]] = Field(default_factory=list)


class JobInfo(BaseModel):
    id: int
    job: str
    status: str
    trigger: str | None = None
    started_at: str | None = None
    finished_at: str | None = None
    error: str | None = None
    stats: dict[str, Any] = Field(default_factory=dict)


class OpsStatusData(BaseModel):
    server_time: str
    db_ok: bool
    db_size_mb: float | None = None
    sources: list[SourceInfo] = Field(default_factory=list)
    jobs: list[JobInfo] = Field(default_factory=list)
    counts: dict[str, Any] = Field(default_factory=dict)
    stale_assets: list[str] = Field(default_factory=list)


class PortfolioBacktestRequest(BaseModel):
    """2~3 只 ETF 组合联合回测请求（Issue #158 / Stage B3）。

    ``codes`` 数量边界由 Pydantic 约束；重复代码、权重数量/正负/之和与费率等
    语义约束在 service 层校验，以便返回带具体中文原因的 400 ``INVALID_ARGUMENT``。
    """

    codes: list[str] = Field(..., min_length=2, max_length=3,
                             description="2~3 只不重复 ETF 代码")
    weights: list[float] | None = Field(None, max_length=3,
                                        description="资金权重，可省略（等权），传入时之和须为 1")
    capital: float = Field(100_000, ge=1_000, le=100_000_000)
    fee_pct: float = Field(0.025, ge=0, le=0.3, description="单边佣金 %")
    min_fee: float = Field(5.0, ge=0, le=100)
    stop_loss_pct: float = Field(5.0, ge=0, le=50)
    init_position: float = Field(0.0, ge=0, le=1.0)
    history_days: int = Field(300, ge=80, le=750)
    backtest_days: int = Field(120, ge=20, le=250)
    spread_pct: float = Field(0.0, ge=0, le=5)

    @field_validator("codes")
    @classmethod
    def _strip_codes(cls, values: list[str]) -> list[str]:
        return [str(value).strip() for value in values]


class PortfolioEtfOption(BaseModel):
    code: str
    name: str
    manager: str | None = None
    exchange: str | None = None
    group_id: str | None = None
    index_name: str | None = None
    in_matrix: bool = False
    bar_end: str | None = None
    has_bars: bool = False


class PortfolioEtfOptionsData(BaseModel):
    has_data: bool
    total: int
    count: int = 0
    items: list[PortfolioEtfOption] = Field(default_factory=list)
    etfs: list[PortfolioEtfOption] = Field(default_factory=list)
    indices: list[dict[str, Any]] = Field(default_factory=list)
    overlap_ready: bool = False
    weight_date: str | None = None
    limits: dict[str, Any] = Field(default_factory=dict)
    defaults: dict[str, Any] = Field(default_factory=dict)
    min_history: int = 60
    min_backtest_days: int = 20
    default_backtest_days: int = 120


class PortfolioBacktestData(BaseModel):
    codes: list[str]
    weights: list[float]
    capital: float
    start_date: str
    end_date: str
    calibration_start_date: str
    calibration_end_date: str
    calibration_days: int
    trading_days: int
    lookahead_free: bool
    net_profit: float
    return_pct: float
    annual_pct: float
    sharpe: float
    calmar: float
    max_drawdown_pct: float
    equity_curve: list[dict[str, Any]] = Field(default_factory=list)
    legs: list[dict[str, Any]] = Field(default_factory=list)
    portfolio: dict[str, Any] = Field(default_factory=dict)
    correlation: dict[str, Any] = Field(default_factory=dict)
    diversification: dict[str, Any] = Field(default_factory=dict)
    metric_sources: list[dict[str, Any]] = Field(default_factory=list)
    disclaimer: str = ""
    overlap: dict[str, Any] | None = None
    bars_source: dict[str, str] = Field(default_factory=dict)
    names: dict[str, str] = Field(default_factory=dict)
    generated_at: str = ""


class ActiveGridCreateRequest(BaseModel):
    code: str = Field(..., min_length=1, max_length=16)
    asset: Literal["etf", "stock", "cb", "us_etf"] | None = None
    name: str = Field("", max_length=64)
    status: Literal["active", "watch", "paused", "closed"] = "active"
    lower_price: float = Field(..., gt=0, le=1_000_000)
    upper_price: float = Field(..., gt=0, le=1_000_000)
    step_pct: float = Field(..., ge=0.002, le=0.25)
    base_price: float | None = Field(None, gt=0, le=1_000_000)
    lot_shares: int = Field(100, ge=10, le=1_000_000)
    avg_cost: float | None = Field(None, gt=0, le=1_000_000)
    note: str = Field("", max_length=200)

    @model_validator(mode="after")
    def _check_bounds(self) -> "ActiveGridCreateRequest":
        if self.upper_price <= self.lower_price:
            raise ValueError("upper_price must be greater than lower_price")
        return self


class ActiveGridUpdateRequest(BaseModel):
    code: str | None = Field(None, min_length=1, max_length=16)
    asset: Literal["etf", "stock", "cb", "us_etf"] | None = None
    name: str | None = Field(None, max_length=64)
    status: Literal["active", "watch", "paused", "closed"] | None = None
    lower_price: float | None = Field(None, gt=0, le=1_000_000)
    upper_price: float | None = Field(None, gt=0, le=1_000_000)
    step_pct: float | None = Field(None, ge=0.002, le=0.25)
    base_price: float | None = Field(None, gt=0, le=1_000_000)
    lot_shares: int | None = Field(None, ge=10, le=1_000_000)
    avg_cost: float | None = Field(None, gt=0, le=1_000_000)
    note: str | None = Field(None, max_length=200)


class DailyNotifySendRequest(BaseModel):
    force: bool = False
    date: str | None = Field(None, pattern=r"^\d{4}-\d{2}-\d{2}$")


class AuthLoginRequest(BaseModel):
    username: str = Field(..., min_length=1, max_length=64)
    password: str = Field(..., min_length=1, max_length=128)


class AuthChangePasswordRequest(BaseModel):
    current_password: str = Field(..., min_length=1, max_length=128)
    new_password: str = Field(..., min_length=8, max_length=128)


class AuthUserCreateRequest(BaseModel):
    username: str = Field(..., min_length=2, max_length=32)
    password: str = Field(..., min_length=8, max_length=128)
    display_name: str = Field("", max_length=64)
    role: Literal["root", "user"] = "user"


class AuthUserUpdateRequest(BaseModel):
    display_name: str | None = Field(None, max_length=64)
    role: Literal["root", "user"] | None = None
    is_active: bool | None = None


class AuthUserResetPasswordRequest(BaseModel):
    new_password: str = Field(..., min_length=8, max_length=128)


class NotifySettingsUpdateRequest(BaseModel):
    feishu_webhook: str | None = Field(None, max_length=256)
    notify_daily_brief: bool | None = None
    notify_national_alert: bool | None = None
    notify_juejin_weekly: bool | None = None
