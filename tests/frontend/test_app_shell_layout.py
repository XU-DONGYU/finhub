"""``AppShell`` 顶栏 / Overview 首屏 / 移动抽屉的渲染回归契约（PR #146 QA 返工）。

React 组件无法在仅安装 Python 依赖的 CI 中渲染，因此把路由激活态、布局分支、
旧侧边栏 localStorage 清理与首屏滚动锚点抽到无依赖的 ``appShellModel.js``，
由 ``node --test`` 覆盖真实行为；本文件再做静态接线断言，确保组件确实复用该模型，
而不是让纯函数成为摆设。
"""
from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
FRONTEND = ROOT / "frontend"
APP_SHELL = FRONTEND / "src" / "components" / "layout" / "AppShell.tsx"
MODEL = FRONTEND / "src" / "components" / "layout" / "appShellModel.js"
MODEL_DTS = FRONTEND / "src" / "components" / "layout" / "appShellModel.d.ts"
NODE_TEST = FRONTEND / "tests" / "appShellModel.test.mjs"
HERO = FRONTEND / "src" / "components" / "home" / "ReversionKeyVisual.tsx"
OVERVIEW = FRONTEND / "src" / "pages" / "OverviewPage.tsx"
FE_INDEX = FRONTEND / "index.html"
BUILT_INDEX = ROOT / "src" / "finhub" / "web" / "index.html"
APP_TSX = FRONTEND / "src" / "App.tsx"

NAV_KEYS = ["overview", "screener", "grid", "track", "overlap", "ops", "wiki"]
NODE = shutil.which("node")


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def test_topbar_is_single_row_and_renders_exactly_seven_routes():
    source = _read(APP_SHELL)

    # 桌面端不再有左侧边栏 / 折叠状态。
    assert "SIDEBAR_KEY" not in source
    assert "localStorage.setItem" not in source
    assert "PanelLeftClose" not in source and "PanelLeftOpen" not in source
    assert source.index("{mobileOpen &&") < source.index("<aside"), "aside 只能在移动抽屉内渲染"

    # 7 条主导航与激活态模型。
    assert "buildNavState(location.pathname, NAV_ITEMS)" in source
    assert "aria-current={item.ariaCurrent}" in source
    assert "border-ink" in source and "border-transparent" in source, "当前页需有底部下划线"
    assert source.count("navState.map(") == 2, "桌面导航与移动导航应复用同一份激活态"
    nav_keys = re.findall(r"\{\s*key: '([a-z]+)'", source)
    assert nav_keys == NAV_KEYS, f"顶栏导航必须恰好是 7 条主路由，实际 {nav_keys}"

    # 单行固定顶栏、域名主页按钮、右侧健康/主题/CTA。
    assert "<header" in source and "fixed top-0" in source
    assert 'aria-label="reversion 首页"' in source and 'to="/overview"' in source
    assert "开始分析" in source
    assert "id=\"header-status\"" in source and "service.text" in source
    assert "toggleTheme" in source and "resolvedDark" in source


def test_mobile_drawer_open_close_and_escape_are_wired():
    source = _read(APP_SHELL)

    assert 'aria-label="打开导航菜单"' in source
    assert "aria-expanded={mobileOpen}" in source
    assert 'aria-controls="mobile-nav"' in source
    assert 'id="mobile-nav"' in source
    assert "onClick={() => setMobileOpen(true)}" in source
    assert "mobileOpen &&" in source, "抽屉应由 mobileOpen 控制挂载"
    assert 'role="dialog"' in source and 'aria-modal="true"' in source
    assert 'aria-label="关闭导航"' in source
    assert "onClick={() => setMobileOpen(false)}" in source
    assert "event.key === 'Escape'" in source, "移动抽屉应支持 Esc 关闭"
    # 路由切换后自动收起抽屉。
    assert "setMobileOpen(false);\n  }, [location.pathname, location.search]" in source


def test_overview_keeps_full_bleed_and_other_pages_get_the_shared_container():
    source = _read(APP_SHELL)
    overview = _read(OVERVIEW)

    assert "wrapsChildrenInContainer(activeRoute)" in source
    assert "activeRoute === 'overview' ?" not in source, "布局分支应由纯模型判定"
    assert "max-w-[1520px] mx-auto px-4 sm:px-6 py-5 space-y-5" in source
    # Overview 自带容器，避免与 AppShell 形成双重/缺失内边距。
    assert 'id="market-overview"' in overview
    assert "max-w-[1520px] mx-auto px-4 sm:px-6 py-6 space-y-3.5" in overview

    # 首屏视觉在 KPI 卡片之前，向下滚动才是市场总览。
    assert "<ReversionKeyVisual />" in overview
    assert overview.index("<ReversionKeyVisual />") < overview.index('id="market-overview"')


def test_hero_scrolls_to_market_overview_through_testable_helper():
    hero = _read(HERO)

    assert "scrollToMarketOverview" in hero
    assert "from '@/components/layout/appShellModel.js'" in hero
    assert "document.getElementById" not in hero, "锚点查找应收敛到纯模型，便于降级测试"
    assert "onClick={() => scrollToMarketOverview()}" in hero
    assert "市场概览" in hero and "ArrowDown" in hero
    assert 'aria-hidden="true"' in hero, "装饰性 SVG 不应对读屏器播报"


def test_legacy_sidebar_storage_is_cleaned_up_once():
    source = _read(APP_SHELL)
    model = _read(MODEL)

    assert "clearLegacySidebarState" in source
    assert "clearLegacySidebarState();\n  }, []);" in source, "旧侧边栏键应在挂载时清理"
    assert "finhub.sidebar_collapsed.v1" in model
    assert "finhub.sidebar_collapsed.v1" not in source, "旧键定义应集中在模型内"
    assert MODEL_DTS.is_file(), "纯模型需要 .d.ts 供 TypeScript 严格模式消费"
    assert "LEGACY_SIDEBAR_KEY" in _read(MODEL_DTS)


def test_brand_title_is_consistent_across_source_and_offline_bundle():
    for path in (FE_INDEX, BUILT_INDEX):
        html = _read(path)
        assert "<title>reversion · 网格研究工作台</title>" in html, f"{path} 标题未切换到 reversion"
        assert "<title>FinHub" not in html
        assert "reversion 网格研究工作台需要启用 JavaScript" in html
    assert "document.title = `reversion · ${label}`" in _read(APP_TSX)


def test_model_covers_all_routes_and_anchor_contracts():
    model = _read(MODEL)

    for key in NAV_KEYS:
        assert f"key: '{key}'" in model
    assert "segment === 'backtest' ? 'grid' : segment" in model
    assert "return activeRoute !== 'overview';" in model
    assert "MARKET_OVERVIEW_ANCHOR" in model and "'market-overview'" in model


@pytest.mark.skipif(NODE is None, reason="未安装 node，跳过 AppShell 路由/抽屉/锚点纯模型测试")
def test_app_shell_model_behaviour_via_node():
    completed = subprocess.run(
        [NODE, "--test", str(NODE_TEST)],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=120,
        check=False,
    )
    assert completed.returncode == 0, (
        "AppShell 纯模型测试失败：\n"
        f"stdout={completed.stdout}\nstderr={completed.stderr}"
    )
    assert "# fail 0" in completed.stdout
    assert "# pass 10" in completed.stdout
