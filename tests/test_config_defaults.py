"""锁定金融真实性相关的配置默认值，防止手册与代码再次漂移。"""
from __future__ import annotations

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
