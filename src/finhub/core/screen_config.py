"""筛选配置：阈值、成本、权重、网格参数。

唯一事实来源；逻辑层不写死数字。口径来自《网格标的筛选指南》《可转债网格手册》，
与旧 grid-screener/app/config.py 保持一致。
"""
from __future__ import annotations

ASSETS = ("stock", "etf", "cb", "us_etf")
ASSET_LABELS = {
    "stock": "A股股票",
    "etf": "场内ETF",
    "cb": "可转债",
    "us_etf": "美股ETF",
}
ROUND_TRIP_COST = {"stock": 0.0010, "etf": 0.0005, "cb": 0.0010, "us_etf": 0.0010}
COST_DESCRIPTIONS = {
    "stock": "佣金约万2.5×2 + 印花税0.05% + 滑点，双边≈0.10%",
    "etf": "免印花税，双边≈0.05%",
    "cb": "免印花税、免过户费，佣金双边≈0.10%",
    "us_etf": "佣金+滑点，双边≈0.10%",
}
THRESHOLDS = {
    "stock": {
        "min_listing_days": 730, "min_history_days": 500, "min_avg_amount": 5.0e7,
        "half_life_range": (3.0, 20.0), "vol_range": (0.15, 0.40), "min_vol": 0.10,
        "max_limit_ratio": 0.02, "max_suspend_ratio": 0.01, "min_cost_cover": 2.0,
    },
    "etf": {
        "min_listing_days": 365, "min_history_days": 400, "min_avg_amount": 1.0e8,
        "half_life_range": (3.0, 30.0), "vol_range": (0.10, 0.45), "min_vol": 0.06,
        "max_limit_ratio": 0.02, "max_suspend_ratio": 0.01, "min_cost_cover": 2.0,
    },
    "us_etf": {
        "min_listing_days": 365, "min_history_days": 400, "min_avg_amount": 5.0e6,
        "half_life_range": (3.0, 30.0), "vol_range": (0.10, 0.60), "min_vol": 0.06,
        "max_limit_ratio": 1.0, "max_suspend_ratio": 0.02, "min_cost_cover": 2.0,
    },
    "cb": {
        "price_range": (95.0, 125.0), "max_premium_rate": 0.30, "max_pure_bond_premium": 0.30,
        "issue_scale_range": (2.0, 20.0), "min_avg_amount": 1.0e7, "min_remain_years": 1.5,
        "min_rating_rank": 6, "max_redeem_progress": 10 / 15, "min_ytm": -0.03,
        "half_life_range": (3.0, 40.0), "vol_range": (0.12, 0.50), "min_vol": 0.08,
        "min_cost_cover": 2.0, "min_history_days": 60,
    },
}
RATING_RANK = {
    "AAA": 9, "AA+": 8, "AA": 7, "AA-": 6, "A+": 5, "A": 4, "A-": 3,
    "BBB+": 2, "BBB": 1, "BBB-": 0, "BB+": -1, "BB": -2, "BB-": -3,
    "B+": -4, "B": -5, "B-": -6, "CCC": -7, "CC": -8, "C": -9, "D": -10,
}
DISCOUNT_RATE_BY_RATING = {
    "AAA": 0.030, "AA+": 0.034, "AA": 0.040, "AA-": 0.050, "A+": 0.060,
    "A": 0.070, "A-": 0.080, "BBB+": 0.090, "BBB": 0.100, "BBB-": 0.110,
}
DEFAULT_DISCOUNT_RATE = 0.055
COUPON_TAX_RATE = 0.20
SCORE_WEIGHTS = {
    "stock": {"mean_reversion": 0.35, "volatility": 0.25, "stability": 0.20, "liquidity": 0.20},
    "etf": {"mean_reversion": 0.35, "volatility": 0.25, "stability": 0.20, "liquidity": 0.20},
    "us_etf": {"mean_reversion": 0.35, "volatility": 0.25, "stability": 0.20, "liquidity": 0.20},
    "cb": {"terms": 0.30, "volatility": 0.25, "safety": 0.20, "liquidity": 0.15, "stock_oscillation": 0.10},
}
GRADE_A = 72.0
GRADE_B = 55.0
GRID = {
    "stock": {"atr_step_k": 0.70, "min_step": 0.008, "max_step": 0.05,
              "min_grids": 5, "max_grids": 20, "base_position": 0.40},
    "etf": {"atr_step_k": 0.70, "min_step": 0.006, "max_step": 0.04,
            "min_grids": 5, "max_grids": 20, "base_position": 0.45},
    "us_etf": {"atr_step_k": 0.70, "min_step": 0.010, "max_step": 0.05,
               "min_grids": 5, "max_grids": 20, "base_position": 0.40},
    "cb": {"atr_step_k": 0.60, "min_step": 0.015, "max_step": 0.025,
           "min_grids": 8, "max_grids": 15, "base_position": 0.40},
}
DEFAULT_CAPITAL = 100_000.0
LIMIT_PCT = {"stock": 0.10, "etf": 0.10, "cb": 0.20, "us_etf": 0.10}


def infer_limit_pct(asset: str, code: str = "", name: str = "") -> float:
    """按资产类别与代码板块推断 A 股/美股涨跌停阈值（ST 5%、双创/可转债 20%、北交所 30%、美股无涨跌停）。"""
    if asset == "us_etf":
        return 0.0
    if asset == "cb":
        return 0.20
    digits = "".join(ch for ch in str(code or "").split(".")[-1] if ch.isdigit())
    upper_name = str(name or "").upper()
    if asset == "etf":
        if digits.startswith("588") or "科创" in upper_name or "创业板" in upper_name or "双创" in upper_name:
            return 0.20
        return 0.10
    if asset == "stock":
        if "ST" in upper_name:
            return 0.05
        if digits.startswith(("30", "68")):
            return 0.20
        if digits.startswith(("4", "8", "92")):
            return 0.30
        return 0.10
    return LIMIT_PCT.get(asset, 0.10)

# ---------------------------------------------------------------- 指标窗口
# 与旧 grid-screener/app/config.py 完全一致（见《网格标的筛选指南》§2）
VOL_WINDOW = 250          # 年化波动率 / 分位通道 / 斜率
ATR_WINDOW = 14
AMP_WINDOW = 20
AMOUNT_WINDOW = 20
LIMIT_WINDOW = 250
CROSS_WINDOW = 250
# Hurst 用「对数价差标准差」简化法（见 indicators_stats.hurst_exponent），
# lag 上限取 min(50, n//5) 以降低单条路径的估计噪声
HURST_LAGS = tuple(range(5, 51))
HURST_CALIB_SIMS = 200
ADF_MAX_LAG = 5

# A 股年化交易日
A_SHARE_YEAR_DAYS = 242
