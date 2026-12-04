"""锁定金融真实性相关的配置默认值，防止手册与代码再次漂移。"""
from __future__ import annotations

import pytest
from pydantic import ValidationError

from finhub.backtest5m import router, service


def test_min_oos_days_default_30():
    """默认样本外窗口为 30 个交易日，service 与 API 契约必须一致。"""
    assert service.DEFAULT_PLATEAU_PARAMS["min_oos_days"] == 30
    assert service.DEFAULT_OPTIMIZE_PARAMS["min_oos_days"] == 30
    assert service.resolve_plateau_params({})["min_oos_days"] == 30
    assert service.resolve_optimize_params({})["min_oos_days"] == 30
    assert router.PlateauRequest(code="sh.600000").min_oos_days == 30
    assert router.OptimizeRequest(code="sh.600000").min_oos_days == 30


def test_min_oos_days_can_be_overridden():
    """显式传值优先于默认值，避免把 30 写死成不可配置。"""
    assert service.resolve_plateau_params({"min_oos_days": 45})["min_oos_days"] == 45
    assert service.resolve_optimize_params({"min_oos_days": 45})["min_oos_days"] == 45


def test_router_defaults_match_service_constants():
    """API 契约默认值必须直接跟随 service 常量，避免两层各写一个数字。"""
    assert (
        router.PlateauRequest(code="sh.600000").min_oos_days
        == service.DEFAULT_PLATEAU_PARAMS["min_oos_days"]
    )
    assert (
        router.OptimizeRequest(code="sh.600000").min_oos_days
        == service.DEFAULT_OPTIMIZE_PARAMS["min_oos_days"]
    )


def test_min_oos_days_zero_disables_minimum_and_invalid_values_rejected():
    """0 表示不设最低样本外覆盖；负数/超上限由 API 契约拒绝。"""
    assert service.resolve_plateau_params({"min_oos_days": 0})["min_oos_days"] == 0
    assert service.resolve_optimize_params({"min_oos_days": 0})["min_oos_days"] == 0

    for request in (router.PlateauRequest, router.OptimizeRequest):
        with pytest.raises(ValidationError):
            request(code="sh.600000", min_oos_days=-1)
        with pytest.raises(ValidationError):
            request(code="sh.600000", min_oos_days=100_001)


def test_min_oos_days_service_rejects_negative():
    """绕过 API 直接调用 service 时仍保留运行时校验。"""
    with pytest.raises(service.BacktestError):
        service.resolve_plateau_params({"min_oos_days": -1})


def test_min_oos_days_zero_still_requires_one_oos_day():
    """``min_oos_days=0`` 只关闭最低覆盖，窗口切分仍须 ≥1 天样本外。

    边界组合取允许的最大样本内比例（0.95）与最小窗口（20 天），
    样本外恰好 1 天；同时直接验证切分守卫拒绝 0 天样本外，
    避免 ``_rolling_windows`` 以 0 为步长生成空窗口甚至死循环。
    """
    params = service.resolve_plateau_params(
        {"min_oos_days": 0, "window_days": 20, "in_sample_ratio": 0.95}
    )
    assert params["min_oos_days"] == 0
    assert params["in_sample_days"] == 19
    assert params["oos_days"] == 1

    windows = service._rolling_windows(23, params["in_sample_days"], params["oos_days"])
    assert windows, "边界窗口应至少生成一个滚动窗口"
    assert all(oos_end - oos_start == 1 for _s, _e, oos_start, oos_end in windows)

    # 直接命中切分守卫：即使 min_oos_days=0，也不接受 0 天样本外。
    with pytest.raises(service.BacktestError, match="样本内/样本外天数必须大于 0"):
        service._split_window_days(20, 1.0)
