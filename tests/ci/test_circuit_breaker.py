"""QA 要求：熔断计数用 label 持久化，评论删除/发送失败都不能重置计数。

PR #82 保留该回归文件以复核 PR #73 的覆盖。"""
from __future__ import annotations

import pytest

from finhub.ci.conflict_resolution import (
    CIRCUIT_COMMENT_MARKER,
    DEFAULT_MAX_CONFLICT_ROUNDS,
    HUMAN_DECISION_LABEL,
    CircuitBreakerError,
    circuit_breaker_comment,
    conflict_round_label,
    parse_conflict_round,
    plan_conflict_round,
    post_pr_comment,
    reserve_conflict_round,
)


@pytest.mark.parametrize(
    ("labels", "expected"),
    [
        ([], 0),
        (["dev-conflict-round-1"], 1),
        (["dev-conflict-round-1", "dev-conflict-round-2"], 2),
        (["dev-conflict-round-2", "dev-conflict-round-1"], 2),
        (["dev-conflict-round-1", "dev-conflict-round-1"], 1),
        (["dev-conflict-round-3", "unrelated"], 3),
        (["dev-conflict-round-0"], 0),
        (["dev-conflict-round-x"], 0),
        (["needs-human-decision"], 0),
    ],
)
def test_parse_conflict_round(labels: list[str], expected: int) -> None:
    assert parse_conflict_round(labels) == expected


def test_comment_count_does_not_participate_in_state() -> None:
    """评论被删除后，label 仍是唯一计数来源。"""
    labels = ["dev-conflict-round-1"]
    # 模拟人类删除 PR 评论：这里根本没有评论参数，计数不受影响。
    assert parse_conflict_round(labels) == 1
    plan = plan_conflict_round(labels)
    assert plan.tripped is False
    assert plan.next_round == 2


def test_plan_trips_at_max_rounds() -> None:
    plan = plan_conflict_round(["dev-conflict-round-1", "dev-conflict-round-2"])
    assert plan.tripped is True
    assert plan.can_attempt is False
    assert plan.label is None
    assert plan.current_round == DEFAULT_MAX_CONFLICT_ROUNDS


def test_reserve_before_attempt_persists_round_even_if_comment_fails() -> None:
    labels: set[str] = set()
    logs: list[str] = []

    def add_label(label: str) -> int:
        labels.add(label)
        return 0

    def remove_label(label: str) -> int:
        labels.discard(label)
        return 0

    def failing_comment(_pr: str, _body: str) -> int:
        raise OSError("gh 限流")

    for _ in range(DEFAULT_MAX_CONFLICT_ROUNDS):
        plan = plan_conflict_round(labels)
        assert plan.tripped is False
        reserve_conflict_round(
            plan,
            labels=labels,
            add_label=add_label,
            remove_label=remove_label,
            out=logs.append,
        )
        assert post_pr_comment("68", "resolved", commenter=failing_comment, out=logs.append) is False
        # 评论失败，但 label 已持久化；下一轮仍能看到进度。
        assert plan.next_round == parse_conflict_round(labels)

    tripped = plan_conflict_round(labels)
    assert tripped.tripped is True
    assert tripped.current_round == DEFAULT_MAX_CONFLICT_ROUNDS
    assert any("PR 评论发送失败" in line for line in logs)


def test_comment_deleted_scenario_still_trips() -> None:
    labels = ["dev-conflict-round-1"]
    plan = plan_conflict_round(labels)
    labels.append(plan.label or "")
    # 两轮后评论全部被删除，label 仍保留。
    trip = plan_conflict_round(labels)
    assert trip.current_round == 2
    assert trip.tripped is True


def test_reserve_removes_old_round_labels() -> None:
    labels = {"dev-conflict-round-1"}
    plan = plan_conflict_round(labels)
    removed: list[str] = []
    reserve_conflict_round(
        plan,
        labels=labels,
        add_label=lambda label: labels.add(label) or 0,
        remove_label=lambda label: removed.append(label) or labels.discard(label) or 0,
        out=lambda _line: None,
    )
    assert labels == {"dev-conflict-round-2"}
    assert removed == ["dev-conflict-round-1"]


def test_add_label_failure_fails_closed() -> None:
    plan = plan_conflict_round([])
    with pytest.raises(CircuitBreakerError, match="写入熔断 label"):
        reserve_conflict_round(
            plan,
            labels=[],
            add_label=lambda _label: 1,
            out=lambda _line: None,
        )


def test_circuit_comment_mentions_label_persistence() -> None:
    plan = plan_conflict_round(["dev-conflict-round-1", "dev-conflict-round-2"])
    body = circuit_breaker_comment("68", plan)
    assert body.startswith(CIRCUIT_COMMENT_MARKER)
    assert HUMAN_DECISION_LABEL in body
    assert "删除评论不会重置计数" in body


def test_conflict_round_label_rejects_zero() -> None:
    with pytest.raises(ValueError):
        conflict_round_label(0)
