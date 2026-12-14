"""锁定金融真实性相关的配置默认值，防止手册与代码再次漂移。"""
from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import ValidationError

from finhub.backtest5m import router, service

PROJECT_ROOT = Path(__file__).resolve().parents[1]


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


def test_smoke_deploy_defaults_match_service_constants():
    """部署冒烟脚本校验的默认 sampler 与主指标必须与 service 常量一致，防止发版误回滚。"""
    smoke_text = (PROJECT_ROOT / "deploy" / "smoke-deploy.sh").read_text(encoding="utf-8")
    expected_sampler = f'defaults["plateau"]["sampler"] == "{service.DEFAULT_PLATEAU_PARAMS["sampler"]}"'
    expected_metric = f'defaults["plateau"]["primary_metric"] == "{service.DEFAULT_PLATEAU_PARAMS["primary_metric"]}"'
    assert expected_sampler in smoke_text
    assert expected_metric in smoke_text
