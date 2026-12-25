"""P0 第二项前端信息层级瘦身与实盘参数卡片契约测试。"""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
FE_SRC = ROOT / "frontend" / "src"
APP_TSX = FE_SRC / "App.tsx"
APP_SHELL_TSX = FE_SRC / "components" / "layout" / "AppShell.tsx"
SCREENER_PAGE = FE_SRC / "pages" / "ScreenerPage.tsx"
TRACK_PAGE = FE_SRC / "pages" / "TrackPage.tsx"
GRID_PAGE = FE_SRC / "pages" / "GridPage.tsx"
LIVE_ORDER_TS = FE_SRC / "lib" / "liveOrderCard.ts"
ASSETS_DIR = ROOT / "src" / "finhub" / "web" / "static" / "assets"


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _read_bundle(page_path: Path, component_dir: Path) -> str:
    parts = [_read(page_path)]
    if component_dir.is_dir():
        for path in sorted(component_dir.rglob("*")):
            if path.is_file() and path.suffix in {".ts", ".tsx"}:
                parts.append(_read(path))
    return "\n".join(parts)


def test_app_shell_streamlined_to_four_primary_tabs_and_keeps_home_animation():
    shell = _read(APP_SHELL_TSX)
    app = _read(APP_TSX)

    # 动画主页保留，且点击左上角 reversion 仍可进入 #/
    assert '<Route path="/" element={<HomePage />} />' in app
    assert 'to="/"' in shell and "reversion" in shell
    assert '<Route path="*" element={<Navigate to="/overview" replace />} />' in app

    # 顶栏 4 个核心主导航 + 更多下拉 + 右上角数据与任务图标
    assert "PRIMARY_NAV_ITEMS" in shell
    assert "SECONDARY_NAV_ITEMS" in shell
    assert "OPS_NAV_ITEM" in shell
    for label in ("网格筛选", "单票网格", "区间对比", "国家队资金"):
        assert label in shell
    for label in ("总览", "ETF 重叠", "网格百科"):
        assert label in shell
    assert "更多" in shell


def test_screener_defaults_to_decision_view_with_actionable_columns():
    src = _read_bundle(SCREENER_PAGE, FE_SRC / "components" / "screener")
    assert "useState<ColGroup>('decision')" in src
    for key in ("plan_band", "plan_step", "price_level"):
        assert f"key: '{key}'" in src
    for label in ("精简决策", "建议区间", "格距与费率", "当前水位", "低位建仓", "中位震荡", "高位慎追"):
        assert label in src


def test_track_page_defaults_to_national_team_with_collapsible_others():
    src = _read(TRACK_PAGE)
    assert "国家队资金流向" in src
    assert "展开其余主力与龙虎榜" in src
    assert "收起其余主力与龙虎榜" in src
    assert "const effectiveForce = showOtherForces ? selectedForce : 'national_team'" in src
    assert "nationalTeamGuidance(" in src


def test_grid_page_has_live_order_card_and_preserves_existing_cards():
    grid = _read_bundle(GRID_PAGE, FE_SRC / "components" / "grid")
    helper = _read(LIVE_ORDER_TS)

    assert 'id="grid-live-order-card"' in grid
    assert "实盘下单参数卡片" in grid
    assert "复制券商参数" in grid
    assert "复制挂单表" in grid
    assert "展开挂单表" in grid
    assert "buildOrderLadderRows" in helper and "formatBrokerParamsText" in helper

    # 原有卡片保持完整存在
    for anchor in ('id="grid-form"', "标的基础信息与筛选指标", 'id="grid-5m-workspace"', 'id="grid-summary"'):
        assert anchor in grid


def test_built_assets_contain_p0_streamline_markers():
    built_js = "\n".join(_read(p) for p in sorted(ASSETS_DIR.glob("*.js")))
    for marker in ("实盘下单参数卡片", "精简决策", "国家队资金流向", "展开其余主力与龙虎榜"):
        assert marker in built_js, f"离线构建产物缺少文案：{marker}"


def test_p0_active_grid_and_overview_integration():
    grid = _read_bundle(GRID_PAGE, FE_SRC / "components" / "grid")
    overview = _read(FE_SRC / "pages" / "OverviewPage.tsx")
    panel = _read(FE_SRC / "components" / "MyGridsPanel.tsx")
    modal = _read(FE_SRC / "components" / "ActiveGridModal.tsx")
    api_ts = _read(FE_SRC / "lib" / "api.ts")

    assert 'id="grid-add-active"' in grid
    assert "加入我的实盘网格" in grid
    assert "<ActiveGridModal" in grid

    assert ">总览</h1>" in overview
    assert "<MyGridsPanel" in overview
    assert "我的实盘网格" in panel
    assert "预览飞书简报" in panel
    assert "今日宏观水温" in panel
    assert "ensureCsrf" in modal and "ensureCsrf" in panel
    for endpoint in ("myGridsList", "myGridsCreate", "myGridsUpdate", "myGridsDelete", "opsDailyNotifyPreview", "opsDailyNotifySend"):
        assert endpoint in api_ts

    built_js = "\n".join(_read(p) for p in sorted(ASSETS_DIR.glob("*.js")))
    for marker in ("加入我的实盘网格", "预览飞书简报", "今日宏观水温", "my-grids"):
        assert marker in built_js, f"离线构建产物缺少实盘网格闭环文案：{marker}"
