"""QA P2 回归：``in-progress`` 未添加时不得评论/释放，存在时只评论一次。

对应 QA 要求的 ``tests/workflows/test_agent_dev.py``。
"""
from __future__ import annotations

import subprocess

import pytest

from finhub.ci.lifecycle import (
    IN_PROGRESS_LABEL,
    LOCK_RELEASE_MARKER,
    LOCK_TRIGGER_FAILURE,
    LOCK_TRIGGER_NO_CHANGES,
    lock_release_comment,
    plan_lock_release,
    run_lock_release,
)


@pytest.mark.parametrize(
    ("case", "labels", "comments", "trigger", "release", "comment"),
    [
        ("label_absent", [], [], LOCK_TRIGGER_FAILURE, False, False),
        ("no_changes", [IN_PROGRESS_LABEL], [], LOCK_TRIGGER_NO_CHANGES, True, True),
        ("failure", [IN_PROGRESS_LABEL], [], LOCK_TRIGGER_FAILURE, True, True),
        ("already_commented", [IN_PROGRESS_LABEL], [f"{LOCK_RELEASE_MARKER}\n释放过"], LOCK_TRIGGER_FAILURE, True, False),
        ("unrelated_label", ["ready-for-dev"], [], LOCK_TRIGGER_FAILURE, False, False),
    ],
)
def test_plan_lock_release(
    case: str,
    labels: list[str],
    comments: list[str],
    trigger: str,
    release: bool,
    comment: bool,
) -> None:
    plan = plan_lock_release(labels=labels, comments=comments, trigger=trigger)
    assert (plan.release, plan.comment) == (release, comment), case


def test_plan_lock_release_rejects_unknown_trigger() -> None:
    with pytest.raises(ValueError):
        plan_lock_release(labels=[IN_PROGRESS_LABEL], trigger="explode")


def test_lock_release_comment_mentions_trigger_specific_reason() -> None:
    no_changes = lock_release_comment("89", LOCK_TRIGGER_NO_CHANGES)
    failure = lock_release_comment("89", LOCK_TRIGGER_FAILURE)
    assert no_changes.startswith(LOCK_RELEASE_MARKER)
    assert failure.startswith(LOCK_RELEASE_MARKER)
    assert "未产生代码改动" in no_changes
    assert "失败或超时" in failure
    assert no_changes != failure


class _FakeIssueGh:
    def __init__(
        self,
        *,
        labels: list[str],
        comments: list[str] | None = None,
        comment_returncode: int = 0,
    ) -> None:
        self.calls: list[list[str]] = []
        self._labels = labels
        self._comments = comments or []
        self._comment_returncode = comment_returncode

    def __call__(self, args: list[str], **_kwargs: object) -> subprocess.CompletedProcess[str]:
        self.calls.append(list(args))
        stdout = ""
        returncode = 0
        if args[1:3] == ["issue", "view"]:
            import json

            stdout = json.dumps(
                {
                    "labels": [{"name": name} for name in self._labels],
                    "comments": [{"body": body} for body in self._comments],
                }
            )
        elif args[1:3] == ["issue", "comment"]:
            returncode = self._comment_returncode
        return subprocess.CompletedProcess(list(args), returncode, stdout=stdout, stderr="")

    @property
    def verbs(self) -> list[tuple[str, str]]:
        return [tuple(call[1:3]) for call in self.calls]  # type: ignore[misc]


def test_absent_lock_does_not_edit_or_comment() -> None:
    gh = _FakeIssueGh(labels=[])
    lines: list[str] = []
    code = run_lock_release(
        issue="89",
        trigger=LOCK_TRIGGER_FAILURE,
        runner=gh,
        out=lines.append,
    )
    assert code == 0
    assert gh.verbs == [("issue", "view")]
    assert any("[SKIP]" in line for line in lines)


def test_present_lock_is_released_and_commented_once() -> None:
    gh = _FakeIssueGh(labels=[IN_PROGRESS_LABEL])
    code = run_lock_release(
        issue="89",
        trigger=LOCK_TRIGGER_NO_CHANGES,
        runner=gh,
        out=lambda _line: None,
    )
    assert code == 0
    assert gh.verbs == [
        ("issue", "view"),
        ("issue", "edit"),
        ("issue", "comment"),
    ]
    edit = gh.calls[1]
    assert edit[-2:] == ["--remove-label", IN_PROGRESS_LABEL]
    comment = gh.calls[2]
    assert LOCK_RELEASE_MARKER in comment[-1]


def test_existing_release_marker_prevents_duplicate_comment() -> None:
    gh = _FakeIssueGh(
        labels=[IN_PROGRESS_LABEL],
        comments=[f"{LOCK_RELEASE_MARKER}\n上一轮已释放"],
    )
    code = run_lock_release(
        issue="89",
        trigger=LOCK_TRIGGER_FAILURE,
        runner=gh,
        out=lambda _line: None,
    )
    assert code == 0
    assert gh.verbs == [
        ("issue", "view"),
        ("issue", "edit"),
    ]


def test_comment_failure_does_not_undo_successful_release() -> None:
    gh = _FakeIssueGh(labels=[IN_PROGRESS_LABEL], comment_returncode=1)
    lines: list[str] = []
    code = run_lock_release(
        issue="89",
        trigger=LOCK_TRIGGER_FAILURE,
        runner=gh,
        out=lines.append,
    )
    assert code == 0
    assert any("[WARN]" in line for line in lines)


def test_invalid_issue_number_exits_two_without_gh() -> None:
    gh = _FakeIssueGh(labels=[IN_PROGRESS_LABEL])
    code = run_lock_release(
        issue="../89",
        trigger=LOCK_TRIGGER_FAILURE,
        runner=gh,
        out=lambda _line: None,
    )
    assert code == 2
    assert gh.calls == []
