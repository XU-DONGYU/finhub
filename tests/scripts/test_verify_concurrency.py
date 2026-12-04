"""``scripts/verify_concurrency.py`` 离线契约（QA PR #78 P1-2）。

重点锁定空库冷启动边界：
1. ``options.codes == []`` 时先调用一次 ``ensure``，再进入并发 ``/run``；
2. ``ensure`` 返回 503 时脚本非 0 退出，且一个 ``/run`` 都不发；
3. 已有缓存时不再调用 ``ensure``。
"""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "verify_concurrency.py"


def _load_script():
    spec = importlib.util.spec_from_file_location("verify_concurrency_under_test", SCRIPT)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


class _Response:
    def __init__(self, status_code: int = 200, payload: Any = None) -> None:
        self.status_code = status_code
        self._payload = payload if payload is not None else {"ok": True, "data": {}}
        self.headers: dict[str, str] = {}

    def json(self):
        return self._payload

    @property
    def text(self) -> str:
        return str(self._payload)


class _FakeSession:
    def __init__(
        self,
        *,
        codes: list[dict[str, str]] | None = None,
        ensure: _Response | None = None,
        run_status: int = 200,
        run_ok: bool = True,
    ) -> None:
        self.codes = codes or []
        self.ensure = ensure or _Response(
            200, {"ok": True, "data": {"code": "sh.600000"}}
        )
        self.run_status = run_status
        self.run_ok = run_ok
        self.calls: list[tuple[str, str]] = []

    def get(self, url: str, timeout: float | None = None):
        self.calls.append(("GET", url))
        return _Response(200, {"ok": True, "data": {"codes": self.codes}})

    def post(self, url: str, json: Any = None, timeout: float | None = None):
        self.calls.append(("POST", url))
        if url.endswith("/backtest5m/ensure"):
            return self.ensure
        return _Response(self.run_status, {"ok": self.run_ok, "data": {}})


def _main(script, session, *extra: str):
    return script.main(
        [
            "--base-url",
            "http://example.invalid/api/v1",
            "--attempts",
            "1",
            *extra,
        ],
        session=session,
        sleep=lambda _seconds: None,
        jitter=lambda: 0.0,
    )


def test_empty_cache_ensures_one_code_before_concurrent_run(capsys):
    script = _load_script()
    session = _FakeSession(codes=[])

    rc = _main(script, session, "--tasks", "6", "--workers", "4")

    assert rc == 0
    posts = [url for method, url in session.calls if method == "POST"]
    ensure_posts = [url for url in posts if url.endswith("/backtest5m/ensure")]
    run_posts = [url for url in posts if url.endswith("/backtest5m/run")]
    assert len(ensure_posts) == 1
    assert posts[0] == ensure_posts[0], "ensure 必须在并发 /run 之前串行执行"
    assert len(run_posts) == 6
    assert "空缓存，已先串行 ensure" in capsys.readouterr().err


def test_existing_cache_skips_ensure(capsys):
    script = _load_script()
    session = _FakeSession(codes=[{"code": "sh.600000"}, {"code": "sz.002541"}])

    rc = _main(script, session, "--tasks", "4", "--workers", "2")

    assert rc == 0
    posts = [url for method, url in session.calls if method == "POST"]
    assert not any(url.endswith("/backtest5m/ensure") for url in posts)
    assert len([url for url in posts if url.endswith("/backtest5m/run")]) == 4
    capsys.readouterr()


def test_ensure_503_exits_nonzero_without_concurrent_run(capsys):
    script = _load_script()
    session = _FakeSession(
        codes=[],
        ensure=_Response(
            503,
            {
                "ok": False,
                "error": {
                    "code": "DATA_UNAVAILABLE",
                    "message": "600000 的 5 分钟历史只有 1488 根，不足以做回测（至少需要 2000 根）",
                },
            },
        ),
    )

    rc = _main(script, session, "--tasks", "4", "--workers", "4")

    assert rc == 1
    posts = [url for method, url in session.calls if method == "POST"]
    assert posts == ["http://example.invalid/api/v1/backtest5m/ensure"]
    assert "DATA_UNAVAILABLE" in capsys.readouterr().err


def test_one_failed_run_returns_exit_code_two(capsys):
    script = _load_script()
    session = _FakeSession(codes=[{"code": "sh.600000"}], run_status=500, run_ok=False)

    rc = _main(script, session, "--tasks", "2", "--workers", "2")

    assert rc == 2
    assert "2/2 个并发请求失败" in capsys.readouterr().err
