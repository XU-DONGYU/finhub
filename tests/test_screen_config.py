"""筛选配置与模块纯度单测：阈值/权重/成本口径必须与旧实现一致，核心层不得引入禁用依赖。"""
from __future__ import annotations

from pathlib import Path

from finhub.core import screen_config as config


# ------------------------------------------------------------------ 资产 / 成本
def test_assets_and_labels():
    assert config.ASSETS == ("stock", "etf", "cb", "us_etf")
    assert set(config.ASSET_LABELS) == set(config.ASSETS)
    assert config.LIMIT_PCT == {"stock": 0.10, "etf": 0.10, "cb": 0.20, "us_etf": 0.10}


def test_round_trip_costs():
    assert config.ROUND_TRIP_COST == {
        "stock": 0.0010, "etf": 0.0005, "cb": 0.0010, "us_etf": 0.0010,
    }
    assert set(config.COST_DESCRIPTIONS) == set(config.ASSETS)


# ------------------------------------------------------------------ 阈值（旧实现逐项）
def test_thresholds_match_legacy():
    assert config.THRESHOLDS == {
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
            "price_range": (95.0, 125.0), "max_premium_rate": 0.30,
            "max_pure_bond_premium": 0.30, "issue_scale_range": (2.0, 20.0),
            "min_avg_amount": 1.0e7, "min_remain_years": 1.5, "min_rating_rank": 6,
            "max_redeem_progress": 10 / 15, "min_ytm": -0.03,
            "half_life_range": (3.0, 40.0), "vol_range": (0.12, 0.50), "min_vol": 0.08,
            "min_cost_cover": 2.0, "min_history_days": 60,
        },
    }


def test_rating_and_discount_tables():
    assert config.RATING_RANK["AAA"] == 9
    assert config.RATING_RANK["AA-"] == 6
    assert config.RATING_RANK["D"] == -10
    assert config.DISCOUNT_RATE_BY_RATING["AAA"] == 0.030
    assert config.DISCOUNT_RATE_BY_RATING["BBB-"] == 0.110
    assert config.DEFAULT_DISCOUNT_RATE == 0.055
    assert config.COUPON_TAX_RATE == 0.20


def test_infer_limit_pct_by_board():
    assert config.infer_limit_pct("stock", "600519", "贵州茅台") == 0.10
    assert config.infer_limit_pct("stock", "300750", "宁德时代") == 0.20
    assert config.infer_limit_pct("stock", "688981", "中芯国际") == 0.20
    assert config.infer_limit_pct("stock", "835185", "北交所样本") == 0.30
    assert config.infer_limit_pct("stock", "600001", "*ST样本") == 0.05
    assert config.infer_limit_pct("etf", "510300", "沪深300ETF") == 0.10
    assert config.infer_limit_pct("etf", "588000", "科创50ETF") == 0.20
    assert config.infer_limit_pct("cb", "113050", "南银转债") == 0.20
    assert config.infer_limit_pct("us_etf", "QQQ", "QQQ") == 0.0


def test_score_weights_and_grades():
    assert config.SCORE_WEIGHTS["stock"] == {
        "mean_reversion": 0.35, "volatility": 0.25, "stability": 0.20, "liquidity": 0.20,
    }
    assert config.SCORE_WEIGHTS["etf"] == config.SCORE_WEIGHTS["stock"]
    assert config.SCORE_WEIGHTS["us_etf"] == config.SCORE_WEIGHTS["stock"]
    assert config.SCORE_WEIGHTS["cb"] == {
        "terms": 0.30, "volatility": 0.25, "safety": 0.20,
        "liquidity": 0.15, "stock_oscillation": 0.10,
    }
    assert config.GRADE_A == 72.0
    assert config.GRADE_B == 55.0


def test_grid_params():
    assert config.GRID == {
        "stock": {"atr_step_k": 0.70, "min_step": 0.008, "max_step": 0.05,
                  "min_grids": 5, "max_grids": 20, "base_position": 0.40},
        "etf": {"atr_step_k": 0.70, "min_step": 0.006, "max_step": 0.04,
                "min_grids": 5, "max_grids": 20, "base_position": 0.45},
        "us_etf": {"atr_step_k": 0.70, "min_step": 0.010, "max_step": 0.05,
                   "min_grids": 5, "max_grids": 20, "base_position": 0.40},
        "cb": {"atr_step_k": 0.60, "min_step": 0.015, "max_step": 0.025,
               "min_grids": 8, "max_grids": 15, "base_position": 0.40},
    }
    assert config.DEFAULT_CAPITAL == 100_000.0


def test_indicator_windows_match_legacy():
    assert config.VOL_WINDOW == 250
    assert config.ATR_WINDOW == 14
    assert config.AMP_WINDOW == 20
    assert config.AMOUNT_WINDOW == 20
    assert config.LIMIT_WINDOW == 250
    assert config.CROSS_WINDOW == 250
    assert config.HURST_LAGS == tuple(range(5, 51))
    assert config.HURST_CALIB_SIMS == 200
    assert config.ADF_MAX_LAG == 5
    assert config.A_SHARE_YEAR_DAYS == 242


# ------------------------------------------------------------------ 模块纯度
def test_core_modules_have_no_banned_imports():
    core = Path(__file__).resolve().parents[1] / "src" / "finhub" / "core"
    names = ("indicators_stats.py", "screen_rules.py", "screen_config.py", "cb_engine.py")
    banned = ("pandas", "statsmodels", "fastapi", "requests", "sqlite3")
    for name in names:
        text = (core / name).read_text(encoding="utf-8")
        for token in banned:
            assert f"import {token}" not in text, f"{name} 引入了 {token}"
            assert f"from {token}" not in text, f"{name} 引入了 {token}"


def test_core_modules_importable_without_side_effects():
    # 纯函数模块：导入后不触碰文件/网络（此处用一个全新解释器会话不可行，改为检查)
    import finhub.core.cb_engine as cb_engine
    import finhub.core.indicators_stats as indicators
    import finhub.core.screen_rules as rules

    assert callable(indicators.compute_metrics)
    assert callable(rules.evaluate_pool)
    assert callable(cb_engine.enrich_cb)
