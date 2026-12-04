"""产品/技术文档口径一致性（AC10）。

只做文本断言，防止 PRD、用户手册与技术手册对并发边界、429 退避和任务锁
的描述再次漂移。
"""
from __future__ import annotations

import re
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
PRODUCT = PROJECT_ROOT / "docs" / "product"
TECHNICAL = PROJECT_ROOT / "docs" / "technical"


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def test_prd_and_user_guide_agree_on_concurrency_limits():
    documents = {
        "PRD.md": _read(PRODUCT / "PRD.md"),
        "USER_GUIDE.md": _read(PRODUCT / "USER_GUIDE.md"),
    }
    for name, text in documents.items():
        for token in ("10r/s", "burst=30", "limit_conn 20", "4~8"):
            assert token in text, f"{name} 缺少并发口径：{token}"


def test_prd_and_user_guide_agree_on_retry_after_cap_and_jitter():
    documents = {
        "PRD.md": _read(PRODUCT / "PRD.md"),
        "USER_GUIDE.md": _read(PRODUCT / "USER_GUIDE.md"),
    }
    for name, text in documents.items():
        assert "min(30, Retry-After)" in text, f"{name} 未说明 Retry-After 封顶"
        assert "0~0.5s" in text, f"{name} 未说明抖动范围"
        assert "最多 5 次" in text, f"{name} 未说明最大尝试次数"
        assert "5xx" in text, f"{name} 未说明只重试 5xx"
        for non_retryable in ("400", "403", "404", "409"):
            assert non_retryable in text


def test_user_guide_drops_stale_pydantic_validation_wording():
    text = _read(PRODUCT / "USER_GUIDE.md")
    assert "难读的校验原文" not in text
    assert "参数校验失败：代码不能为空" in text
    assert "不再透出 pydantic 校验原文" in text


def test_technical_docs_document_ensure_and_heavy_task_locks():
    api_spec = _read(TECHNICAL / "API_SPEC.md")
    backtest_doc = _read(TECHNICAL / "backtest5m.md")
    for name, text in {
        "API_SPEC.md": api_spec,
        "backtest5m.md": backtest_doc,
    }.items():
        assert "已有回测数据补数任务在运行，请稍后重试" in text, name
        assert "已有 5 分钟参数高原/搜索任务在运行" in text, name
        assert "进程内" in text, name
        assert "400" in text and "409" in text, name


def test_technical_docs_cover_retry_helper_and_cache_fields():
    api_spec = _read(TECHNICAL / "API_SPEC.md")
    backtest_doc = _read(TECHNICAL / "backtest5m.md")
    for name, text in {
        "API_SPEC.md": api_spec,
        "backtest5m.md": backtest_doc,
    }.items():
        assert "finhub/utils/retry.py" in text, name
        assert "post_with_backoff" in text, name
        assert "cache_path" in text and "cache_available" in text, name
        assert "min(30, Retry-After)" in text, name


def test_prd_has_single_section_3_2():
    """#70 的 PRD 章节不能重复，避免两个 Agent 读到不一致口径。"""
    text = _read(PRODUCT / "PRD.md")
    assert text.count("### 3.2 ") == 1, "PRD §3.2 重复或缺失"


def test_user_guide_contains_concurrent_run_script():
    """ROADMAP #70 的「4~8 路并发验证脚本」必须有可复制证据。"""
    text = _read(PRODUCT / "USER_GUIDE.md")
    for token in (
        "ThreadPoolExecutor",
        "post_with_backoff",
        "backtest5m/ensure",
        "max_workers=4",
    ):
        assert token in text, f"USER_GUIDE.md 缺少并发验证脚本要素：{token}"
    # 文案可能写成「4~8」「4-8」「4 到 8」，只约束数字区间语义。
    assert re.search(r"4\s*[~\-到至]\s*8", text), "USER_GUIDE.md 缺少 4~8 路并发口径"
