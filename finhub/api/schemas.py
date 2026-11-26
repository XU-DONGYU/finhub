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



class PlateauRequest(BaseModel):
    code: str = Field(..., min_length=2, max_length=12)
    capital: float = Field(100_000, ge=1000, le=1e8)
    shares_per_grid: int = Field(100, ge=1, le=10000)
    max_positions: int = Field(8, ge=1, le=50)
    penetration_abs: float = Field(0.01, ge=0, le=10)
    fee: float = Field(0.025, ge=0, le=0.3)
    min_fee: float = Field(5.0, ge=0, le=100)
    spread_pct: float = Field(0.05, ge=0, le=5)
    slippage_pct: float = Field(0.02, ge=0, le=5)
    friction_pct: float | None = Field(None, ge=0, le=10)
    k_start: float = Field(0.20, gt=0, le=10)
    k_end: float = Field(2.50, gt=0, le=10)
    k_step: float = Field(0.05, gt=0, le=1)
    mode: Literal["dynamic", "static_mean"] = "dynamic"
    anchor_policy: Literal["daily_roll", "fixed_band", "fixed", "periodic"] = "fixed"
    band_lower: float | None = Field(None, gt=0)
    band_upper: float | None = Field(None, gt=0)
    band_lookback_days: int = Field(60, ge=5, le=500)
    band_buffer_pct: float = Field(2.0, ge=0, le=20)
    reanchor_period_days: int = Field(20, ge=1, le=250)
    atr_period: int = Field(14, ge=2, le=100)
    plateau_window: int = Field(5, ge=2, le=21)
    plateau_stability_penalty: float = Field(0.5, ge=0, le=5)
    plateau_center_left_ratio: float = Field(0.35, ge=0, le=1)
    min_loops: int = Field(10, ge=0, le=10000)
    open_loss_penalty: float = Field(0.5, ge=0, le=5)
    island_drop_ratio: float = Field(0.25, ge=0, le=2)
    island_min_drop_pct: float = Field(0.20, ge=0, le=100)
    front_run_thresholds: list[float] = Field(default_factory=lambda: [1.0, 2.0, 3.0, 5.0])
    front_run_band_pct: float = Field(0.08, ge=0, le=1)
    front_run_offset_pct: float = Field(0.20, ge=0, le=1)
    pullback_sell_pct: float = Field(0.30, ge=0, le=5)
    rebound_buy_pct: float = Field(0.30, ge=0, le=5)
    price_limit_pct: float = Field(10.0, ge=0, le=50)
    min_bars_per_day: int = Field(1, ge=1, le=100)
    holdout_ratio: float = Field(0.30, ge=0, le=0.8)
    stop_loss_pct: float = Field(5.0, ge=0, le=50)
    restart_cooldown_days: int = Field(0, ge=0, le=60)
    compare_anchor_policies: bool = False
    history_days: int = Field(500, ge=60, le=3000)

    @field_validator("front_run_thresholds")
    @classmethod
    def validate_front_run_thresholds(cls, value: list[float]) -> list[float]:
        cleaned = sorted({float(item) for item in value if float(item) > 0})
        if not cleaned:
            raise ValueError("front_run_thresholds 不能为空")
        return cleaned

    @model_validator(mode="after")
    def validate_k_range(self) -> "PlateauRequest":
        if self.k_end <= self.k_start:
            raise ValueError("k_end 必须大于 k_start")
        if (self.k_end - self.k_start) / self.k_step > 200:
            raise ValueError("k 扫描点过多（最多 200 个），请增大 k_step 或缩小范围")
        if (self.band_lower is None) != (self.band_upper is None):
            raise ValueError("band_lower 和 band_upper 必须同时提供或同时留空")
        if (self.band_lower is not None and self.band_upper is not None
                and self.band_upper <= self.band_lower):
            raise ValueError("band_upper 必须大于 band_lower")
        return self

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
