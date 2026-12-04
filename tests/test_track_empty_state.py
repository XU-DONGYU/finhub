"""主力追踪空态/单源契约：`has_sync` 区分空库与异常，`sources` 标记单源缺失。

`initdb` 后从未同步 ETF 申赎/龙虎榜时，`GET /api/v1/track/main-force` 必须返回
HTTP 200 + `has_sync=false` 的结构化空态（与 `/screener/items` 的 `has_run=false`
同口径），页面据此展示「尚未同步主力追踪数据」引导，而不是 503 错误驾驶舱。
`has_data` 保留为同义兼容字段；只有两源均空时为 false，单源缺失由 `sources` 表达。
"""
from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

FORCE_IDS = ("national_team", "bank_insurer", "institution", "hot_money")
TRACK_JS = (
    Path(__file__).resolve().parents[1]
    / "src"
    / "finhub"
    / "web"
    / "static"
    / "js"
    / "pages"
    / "track.js"
)


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("FINHUB_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("FINHUB_HOME", str(tmp_path))
    from finhub.config import get_settings
    from finhub.api.deps import reset_state, get_db, get_repos
    from finhub.api.app import create_app

    get_settings.cache_clear()
    reset_state()
    db = get_db()
    db.init()
    return TestClient(create_app()), get_repos()


def _seed_etf_flow(repos) -> None:
    repos.track.set_calendar(["2026-11-21", "2026-11-24"], "test")
    iid = repos.track.ensure_instrument("etf", "510300", "沪深300ETF", "SH")
    repos.track.upsert_etf_profile(iid, {"group_id": "000300", "exchange": "SH"})
    repos.track.save_flow(
        ["2026-11-21", "2026-11-24"],
        [
            ("2026-11-21", iid, "final", 100, 90, 10, 0.01, 4.0, "nav", 4e8, 1.0, 0.03, "cold", 60, 0, 0),
            ("2026-11-24", iid, "final", 120, 100, 20, 0.05, 4.0, "nav", 20e8, 6.5, 0.03, "cold", 60, 1, 0),
        ],
        [{"date": "2026-11-24", "level": "L1", "code": "510300", "name": "沪深300ETF",
          "group_id": "000300", "direction": "in", "amount_est": 20e8}],
    )


def _seed_dragon_tiger(repos) -> None:
    repos.track.save_dragon_tiger(
        "2026-11-24",
        "all",
        {
            "trade_date": "2026-11-24",
            "count": 1,
            "stock_count": 1,
            "stock_items": [
                {"code": "300750", "name": "宁德时代", "net_buy": 2.5e8, "org_net_buy": 1.8e8,
                 "hot_money_net_buy": 0.7e8, "change_pct": 5.2, "reason": "日涨幅达15%"},
            ],
            "hot_money_items": [
                {"code": "300750", "name": "宁德时代", "hot_money_net_buy": 0.7e8},
            ],
        },
    )


def test_main_force_payload_empty_db_returns_structured_empty_state(client):
    _http, repos = client
    from finhub.services import tracking

    payload = tracking.main_force_payload(repos, days=20)

    assert payload["has_sync"] is False
    assert payload["has_data"] is False
    assert payload["sources"] == {"etf": False, "dragon": False}
    assert payload["date"] is None
    assert payload["dates"] == []
    assert payload["forces"] == []
    assert payload["clues"] == []
    assert payload["etf_items"] == []
    assert payload["dragon_items"] == []
    assert payload["hot_money_items"] == []
    assert payload["series"]["dates"] == []
    assert payload["series"]["benchmark"]["close"] == []
    assert payload["series"]["benchmark"]["ret"] == []
    for fid in FORCE_IDS:
        assert payload["series"]["forces"][fid] == []
    # 空态仍保留静态定义，前端「主力定义与追踪方法」可独立展开。
    assert [d["id"] for d in payload["definitions"]] == list(FORCE_IDS)


def test_main_force_api_empty_db_returns_200_empty_contract(client):
    http, _repos = client

    response = http.get("/api/v1/track/main-force?days=20")

    assert response.status_code == 200
    body = response.json()
    assert body["ok"] is True
    data = body["data"]
    assert data["has_sync"] is False
    assert data["has_data"] is False
    assert data["sources"] == {"etf": False, "dragon": False}
    assert data["date"] is None
    assert data["forces"] == []
    assert data["dates"] == []
    assert data["clues"] == []
    assert data["series"]["dates"] == []
    assert body["meta"]["as_of"] is None
    # 空库不是服务异常：不得再出现 DATA_UNAVAILABLE / 503。
    assert "error" not in body


def test_main_force_api_etf_synced_has_sync_true(client):
    http, repos = client
    _seed_etf_flow(repos)

    response = http.get("/api/v1/track/main-force?days=20")

    assert response.status_code == 200
    data = response.json()["data"]
    assert data["has_sync"] is True
    assert data["has_data"] is True
    assert data["sources"] == {"etf": True, "dragon": False}
    assert data["date"] == "2026-11-24"
    assert data["series"]["dates"] == ["2026-11-21", "2026-11-24"]
    assert len(data["forces"]) == 4
    by_id = {force["id"]: force for force in data["forces"]}
    assert by_id["national_team"]["net_amount"] == 20e8
    # 单源缺失时，依赖龙虎榜的游资净额虽为 0，但 sources 已标记缺失，前端不得当成真实 0。
    assert by_id["hot_money"]["net_amount"] == 0
    assert data["etf_items"]
    assert data["clues"]
    # 仅 ETF 时龙虎榜来源显式缺失，不能把空明细伪装成正常数据。
    assert data["dragon_items"] == []
    assert data["hot_money_items"] == []


def test_has_data_alias_equals_has_sync_on_single_source(client):
    """Issue #76 兼容别名：单源缺失时 has_data 仍须与 has_sync 同值（True）。"""
    http, repos = client
    _seed_etf_flow(repos)

    data = http.get("/api/v1/track/main-force").json()["data"]

    assert data["has_sync"] is True
    assert data["has_data"] is True
    assert data["sources"] == {"etf": True, "dragon": False}


def test_main_force_api_both_sources_has_sync_true(client):
    """两源都有数据时 sources 全 true，has_sync/has_data 均为 true。"""
    http, repos = client
    _seed_etf_flow(repos)
    _seed_dragon_tiger(repos)

    data = http.get("/api/v1/track/main-force?days=20").json()["data"]

    assert data["has_sync"] is True
    assert data["has_data"] is True
    assert data["sources"] == {"etf": True, "dragon": True}
    assert data["etf_items"]
    assert data["dragon_items"]
    assert data["hot_money_items"]
    assert data["date"] == "2026-11-24"


def test_main_force_payload_dragon_tiger_only_has_sync_true(client):
    _http, repos = client
    _seed_dragon_tiger(repos)
    from finhub.services import tracking

    payload = tracking.main_force_payload(repos, days=20)

    assert payload["has_sync"] is True
    assert payload["has_data"] is True
    assert payload["sources"] == {"etf": False, "dragon": True}
    assert payload["date"] == "2026-11-24"
    assert len(payload["forces"]) == 4
    assert payload["etf_items"] == []
    assert payload["dragon_items"]
    assert payload["hot_money_items"]
    # 龙虎榜机构/游资大额席位应进入统一线索流。
    assert {c["force_id"] for c in payload["clues"]} >= {"institution", "hot_money"}
    # 仅龙虎榜时依赖 ETF 的主力净额为 0，但 sources 已标记缺失，前端须显示未同步。
    by_id = {force["id"]: force for force in payload["forces"]}
    assert by_id["national_team"]["net_amount"] == 0
    assert by_id["bank_insurer"]["net_amount"] == 0


def test_source_flags_handles_none_without_raising():
    """仓储层异常降级返回 None 时，_source_flags 不得抛异常或伪装有数据。"""
    from finhub.services.tracking import _source_flags

    assert _source_flags(None, None) == {"etf": False, "dragon": False}
    assert _source_flags([], ["2026-11-24"]) == {"etf": False, "dragon": True}
    assert _source_flags(["2026-11-24"], None) == {"etf": True, "dragon": False}


def test_main_force_empty_then_sync_then_has_sync(client):
    """空态 -> 同步 -> 有数据：has_sync/has_data 与 date 随同步状态翻转。"""
    http, repos = client

    before = http.get("/api/v1/track/main-force").json()["data"]
    assert before["has_sync"] is False
    assert before["has_data"] is False
    assert before["date"] is None
    assert before["sources"] == {"etf": False, "dragon": False}

    _seed_etf_flow(repos)

    after = http.get("/api/v1/track/main-force").json()["data"]
    assert after["has_sync"] is True
    assert after["has_data"] is True
    assert after["date"] == "2026-11-24"
    assert after["sources"] == {"etf": True, "dragon": False}


def test_main_force_definitions_are_deep_copied_in_empty_and_data_paths(client, monkeypatch):
    """返回的 definitions 不能与核心模块常量共享顶层或嵌套可变对象。"""
    _http, repos = client
    from finhub.core.main_force import FORCE_DEFINITIONS
    from finhub.services import tracking

    original = FORCE_DEFINITIONS[0]["name"]
    # 用一个嵌套可变对象区分 deepcopy 与 copy.copy（浅拷贝只隔离顶层 dict）。
    monkeypatch.setitem(
        FORCE_DEFINITIONS[0],
        "institutions_detail",
        {"representatives": ["中央汇金投资"]},
    )

    empty_payload = tracking.main_force_payload(repos)
    assert empty_payload["definitions"][0] is not FORCE_DEFINITIONS[0]
    empty_payload["definitions"][0]["name"] = "被测试修改"
    empty_payload["definitions"][0]["institutions_detail"]["representatives"].append("测试机构")
    assert FORCE_DEFINITIONS[0]["name"] == original
    assert FORCE_DEFINITIONS[0]["institutions_detail"]["representatives"] == ["中央汇金投资"]

    _seed_etf_flow(repos)
    data_payload = tracking.main_force_payload(repos)
    assert data_payload["definitions"][0] is not FORCE_DEFINITIONS[0]
    data_payload["definitions"][0]["name"] = "再次被测试修改"
    data_payload["definitions"][0]["institutions_detail"]["representatives"].append("再次测试")
    assert FORCE_DEFINITIONS[0]["name"] == original
    assert FORCE_DEFINITIONS[0]["institutions_detail"]["representatives"] == ["中央汇金投资"]


def test_main_force_payload_treats_none_repo_dates_as_empty_state(client, monkeypatch):
    """仓储层降级返回 None 时仍走 200 空态，不得因集合运算崩溃。"""
    _http, repos = client
    from finhub.services import tracking

    monkeypatch.setattr(repos.track, "flow_dates", lambda *_a, **_k: None)
    monkeypatch.setattr(repos.track, "dragon_tiger_dates", lambda *_a, **_k: None)

    payload = tracking.main_force_payload(repos)

    assert payload["has_sync"] is False
    assert payload["has_data"] is False
    assert payload["sources"] == {"etf": False, "dragon": False}
    assert payload["dates"] == []


def test_main_force_api_real_failure_still_returns_503(client, monkeypatch):
    http, _repos = client
    from finhub.errors import DataUnavailableError
    from finhub.services import tracking

    def boom(*_args, **_kwargs):
        raise DataUnavailableError("数据库读取失败")

    monkeypatch.setattr(tracking, "main_force_payload", boom)
    response = http.get("/api/v1/track/main-force?days=20")

    assert response.status_code == 503
    body = response.json()
    assert body["ok"] is False
    assert body["error"]["code"] == "DATA_UNAVAILABLE"
    # 异常态不得混入空态字段，避免前端把故障误判为「尚未同步」。
    assert "has_sync" not in body.get("data", {})
    assert "sources" not in body.get("data", {})


def test_track_page_renders_not_synced_empty_state():
    js = TRACK_JS.read_text(encoding="utf-8")

    assert "has_sync === false" in js
    assert "has_data === false" in js
    assert "尚未同步主力追踪数据" in js
    assert "python -m finhub.cli sync track" in js
    assert "前往数据与任务" in js
    assert "action: 'goto-ops'" in js
    assert "location.hash = '#/ops'" in js
    # 四个区块都复用同一空态引导，而非各自渲染错误态。
    assert js.count("syncEmptyState()") >= 5
    # 真正的接口异常仍保留原有错误提示，线索/明细区块不再伪装成空列表。
    assert "主力数据加载失败" in js
    assert "趋势加载失败" in js
    assert "线索加载失败" in js
    assert "明细加载失败" in js


def test_track_js_empty_state_branch_priority():
    text = TRACK_JS.read_text(encoding="utf-8")

    # data 为 null（加载失败）时不得误判为空态/未同步。
    assert "if (!state.data) return false;" in text

    forces = text[text.index("function renderForces()"):text.index("function renderTrend()")]
    # 空态优先于「暂无数据」兜底；故障态在 data 为 null 时由 isEmptyMainForce 放行。
    assert "if (isEmptyMainForce())" in forces
    assert forces.index("if (isEmptyMainForce())") < forces.index("if (!forces.length)")

    # 单源缺失必须有显式分支，避免空白卡片/明细被当成 0。
    assert "sources" in text
    assert "数据源未同步" in text
    assert "ETF 份额数据源尚未同步" in text
    assert "龙虎榜数据源尚未同步" in text
