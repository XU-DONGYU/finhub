"""PM 反馈裁决与 Dev 派单门禁（纯函数，标准库实现）。

本模块把 ``.agents/prompts/pm.md`` 中「``user-feedback`` 必须经 PM 裁决」
的规则落成可执行契约，避免只靠提示词文本约束：

* **验收性关闭**（``RESOLVED`` / ``ALREADY_IMPLEMENTED``）：关联子单与 PR
  必须均已关闭/合并，且每条 AC 都有 ``tests/...::test_...`` 或
  ``人工：...`` 证据；缺证据时拒绝关闭，并提示补开「测试缺口」子单。
* **裁决性关闭**（``NOT_AN_ISSUE`` / ``DUPLICATE`` / ``ROUTED``）：用于
  非问题、重复反馈或已转交开发的反馈单。必须给出源码/文档依据、被重复
  Issue 编号或转交去向，且**不计为验收通过**（``counts_as_resolution``
  为 ``False``）。
* **Dev 派单门禁**：``opened`` / ``labeled`` 两个分支都必须排除带
  ``user-feedback`` 标签的 Issue；PM 新建并打上 ``ready-for-dev`` 的
  开发单仍可触发。

本模块只依赖 Python 标准库，与 ``finhub/ci/`` 一样属于工程基建，不在
``api -> services -> core -> parsing/sources -> db`` 运行时依赖链上。
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from enum import Enum
from typing import Sequence

#: 自动化测试证据；允许 pytest 参数化后缀。
_TEST_REF_RE = re.compile(
    r"tests/[A-Za-z0-9_./\-\[\]]+::test_[A-Za-z0-9_]+(?:\[[^\]\n]+\])?"
)

#: 文档 PR / 新 Issue 的去向；支持 ``#123`` 与 GitHub Issue/PR URL。
_DESTINATION_RE = re.compile(
    r"(?:#\d+|https?://github\.com/[^/\s]+/[^/\s]+/(?:issues|pull)/\d+)"
)


class ClosureKind(str, Enum):
    """``user-feedback`` 的关闭类型。"""

    #: 已解决：代码/测试已合入，进入验收关闭。
    RESOLVED = "resolved"
    #: 已实现：源码已存在，但仍须有测试证据才能关闭。
    ALREADY_IMPLEMENTED = "already-implemented"
    #: 不是问题 / 无需改动。
    NOT_AN_ISSUE = "not-an-issue"
    #: 重复反馈。
    DUPLICATE = "duplicate"
    #: 已裁决并转交开发 Issue 或文档 PR。
    ROUTED = "routed"


@dataclass(frozen=True)
class AcceptanceEvidence:
    """单条 AC 的验收证据。

    ``test_ref`` 与 ``manual_record`` 至少提供一个；``test_ref`` 必须匹配
    ``tests/...::test_...``，``manual_record`` 为非空的验收记录。
    """

    ac: str
    test_ref: str | None = None
    manual_record: str | None = None

    def __post_init__(self) -> None:
        if not self.ac or not self.ac.strip():
            raise ValueError("AC 标识不能为空")

    @property
    def is_valid(self) -> bool:
        if self.test_ref and _TEST_REF_RE.fullmatch(self.test_ref.strip()):
            return True
        return bool(self.manual_record and self.manual_record.strip())


@dataclass(frozen=True)
class ClosureDecision:
    """关闭判定结果。"""

    allowed: bool
    reason: str
    counts_as_resolution: bool
    needs_test_gap_issue: bool = False

    def __bool__(self) -> bool:  # pragma: no cover - 语义糖
        return self.allowed


def _missing_evidence_reason(evidence: Sequence[AcceptanceEvidence]) -> str:
    if not evidence:
        return (
            "缺测试证据：每条 AC 须指向 tests/...::test_... 或人工：...；"
            "保留 OPEN 并补开「测试缺口」子单"
        )
    invalid = [item.ac for item in evidence if not item.is_valid]
    if invalid:
        return (
            "缺测试证据："
            + "、".join(invalid)
            + " 未映射到 tests/...::test_... 或人工：...；"
            "保留 OPEN 并补开「测试缺口」子单"
        )
    return ""


def can_close_feedback(
    kind: ClosureKind,
    *,
    evidence: Sequence[AcceptanceEvidence] = (),
    ac_count: int | None = None,
    children_closed: bool = True,
    duplicate_of: int | None = None,
    destination: str | None = None,
    source_evidence: Sequence[str] = (),
    doc_evidence: Sequence[str] = (),
) -> ClosureDecision:
    """判定一条 ``user-feedback`` 是否可以关闭。

    参数
    ----
    kind:
        :class:`ClosureKind` 关闭类型。
    evidence:
        验收性关闭所需的逐 AC 证据。
    ac_count:
        可选的目标 AC 总数；提供时要求证据条数不少于该值，防止只给
        一条测试就关闭多条 AC 的反馈单。
    children_closed:
        关联开发子单与 PR 是否均已 ``CLOSED`` / ``MERGED``。
    duplicate_of:
        重复反馈指向的原 Issue 编号（必须为正整数）。
    destination:
        转交关闭的去向，如 ``#123`` 或文档 PR URL。
    source_evidence / doc_evidence:
        非问题、无需改动或已实现判定的源码/文档依据。

    返回
    ----
    :class:`ClosureDecision`；``allowed=False`` 时 ``reason`` 可直接回写
    Issue 评论。
    """
    if not isinstance(kind, ClosureKind):
        raise TypeError("kind 必须是 ClosureKind")
    if ac_count is not None and (
        not isinstance(ac_count, int) or isinstance(ac_count, bool) or ac_count <= 0
    ):
        raise ValueError("ac_count 必须是正整数")

    if kind in (ClosureKind.RESOLVED, ClosureKind.ALREADY_IMPLEMENTED):
        if kind is ClosureKind.ALREADY_IMPLEMENTED and not any(
            item.strip() for item in source_evidence
        ):
            return ClosureDecision(
                allowed=False,
                reason="已实现判定缺少源码定位，不得关闭",
                counts_as_resolution=False,
            )
        if not children_closed:
            return ClosureDecision(
                allowed=False,
                reason="关联子单/PR 尚未全部 CLOSED / MERGED，不得关闭",
                counts_as_resolution=False,
            )
        missing = _missing_evidence_reason(evidence)
        if missing:
            return ClosureDecision(
                allowed=False,
                reason=missing,
                counts_as_resolution=False,
                needs_test_gap_issue=True,
            )
        if ac_count is not None and len(evidence) < ac_count:
            return ClosureDecision(
                allowed=False,
                reason=(
                    f"缺测试证据：共 {ac_count} 条 AC，仅提供 {len(evidence)} 条证据；"
                    "每条 AC 须逐条映射，保留 OPEN 并补开「测试缺口」子单"
                ),
                counts_as_resolution=False,
                needs_test_gap_issue=True,
            )
        return ClosureDecision(
            allowed=True,
            reason="全部 AC 均有测试或人工验收证据",
            counts_as_resolution=True,
        )

    if kind is ClosureKind.DUPLICATE:
        if (
            not isinstance(duplicate_of, int)
            or isinstance(duplicate_of, bool)
            or duplicate_of <= 0
        ):
            return ClosureDecision(
                allowed=False,
                reason="重复反馈必须写明被重复的 Issue 编号，无法给出时保留 OPEN",
                counts_as_resolution=False,
            )
        return ClosureDecision(
            allowed=True,
            reason=f"重复反馈，已指向 #{duplicate_of}",
            counts_as_resolution=False,
        )

    if kind is ClosureKind.NOT_AN_ISSUE:
        if not any(item.strip() for item in source_evidence) and not any(
            item.strip() for item in doc_evidence
        ):
            return ClosureDecision(
                allowed=False,
                reason="非问题/无需改动判定缺少源码或文档依据，不得关闭",
                counts_as_resolution=False,
            )
        return ClosureDecision(
            allowed=True,
            reason="已给出非问题/无需改动的核查依据",
            counts_as_resolution=False,
        )

    if kind is ClosureKind.ROUTED:
        if not destination or not _DESTINATION_RE.search(destination):
            return ClosureDecision(
                allowed=False,
                reason="转交关闭必须写明去向（#<new_id> 或文档 PR），不得静默关闭",
                counts_as_resolution=False,
            )
        return ClosureDecision(
            allowed=True,
            reason="已裁决并转交，关闭仅代表转交完成而非验收通过",
            counts_as_resolution=False,
        )

    raise ValueError(f"未知的关闭类型：{kind!r}")  # pragma: no cover - Enum 已穷尽


def doc_pr_closes_feedback(pr_body: str, feedback_id: int) -> bool:
    """文档 PR 正文是否用 ``Closes #<feedback_id>`` 明确关闭原反馈单。

    仅检查 PR 正文行首的 ``Closes #<id>``（大小写不敏感）；未写或写成
    ``Closes #980`` 这类不同编号时返回 ``False``，PM 不得据此关闭原
    ``user-feedback`` Issue。
    """
    if not isinstance(pr_body, str):
        raise TypeError("pr_body 必须是 str")
    if (
        not isinstance(feedback_id, int)
        or isinstance(feedback_id, bool)
        or feedback_id <= 0
    ):
        raise ValueError("feedback_id 必须是正整数")
    return bool(
        re.search(
            rf"(?im)^\s*Closes\s+#{feedback_id}(?!\d)",
            pr_body,
        )
    )


def dev_dispatch_allowed(
    *,
    actor: str,
    event_name: str,
    action: str = "",
    labels: Sequence[str] | None = None,
    label_name: str = "",
) -> bool:
    """Dev workflow 是否应接单。

    与 ``.github/workflows/agent-dev.yml`` 的 ``if`` 条件保持一致：

    * 仅 ``XU-DONGYU`` 触发；
    * 任意事件、任意分支都全局排除 ``user-feedback`` 与 ``needs-arch`` 标签；
    * ``workflow_dispatch`` 或 ``opened`` 触发；
    * ``labeled`` 仅接受 ``ready-for-dev``。

    ``labels`` 允许为 ``None``（事件未携带标签列表），此时按「无标签」处理；
    ``labeled`` 事件的 ``label_name`` 为空时不派单。
    """
    if actor != "XU-DONGYU":
        return False
    label_set = tuple(labels or ())
    if "user-feedback" in label_set or "needs-arch" in label_set:
        return False
    if event_name == "workflow_dispatch":
        return True
    if action == "opened":
        return True
    return action == "labeled" and label_name == "ready-for-dev"
