"""Issue/PR 全生命周期自动化守护的可测核心。

本模块把 PR #89 新增/修改的三段 workflow 内联 shell 逻辑抽成可单测函数，
覆盖 QA 打回的三类阻断项：

* **P1 Gate 失败自动派发**：PR 解析、``OPEN`` 状态、``needs-human-decision``
  熔断、受保护文件与“失败任务为空”的判定，全部先于任何 ``gh`` 写操作；
* **P2 Issue 锁释放**：只有确认 ``in-progress`` 标签真实存在才移除并评论，
  避免“标签尚未添加就失败”时发出误导性评论；``<!-- [DEV-LOCK-RELEASE] -->``
  标记保证并发/重跑不重复评论；
* **P3 返工上下文聚合**：QA / Security / CI 三类意见**按类型各取最新一条**
  再拼接，避免后到的 ``[CI-FAILED]`` 覆盖尚未解决的 ``[QA-REVIEW]``。

设计约束（与仓库宪法一致）：

* 只依赖 Python 标准库，不在 ``api -> services -> core -> parsing/sources ->
  db`` 运行时依赖链上，也不被 ``web`` / ``api`` / ``services`` 引用；
* **不修改** ``.github/workflows/``。GitHub Actions YAML 受
  ``.github/CODEOWNERS`` 保护，开发 Agent 不修改；本模块先提供测试覆盖，
  维护者按 ``docs/technical/ARCHITECTURE.md`` §13.5 接线后生产路径才生效。
* ``gh`` 调用统一走可注入的 ``runner``，测试可完全离线，不访问 GitHub。

**接线状态**：PR #89 第 1/3 轮返工。``agent-gate-rework.yml``、
``agent-dev.yml``、``agent-dev-rework.yml`` 仍保留原内联逻辑，本模块的
P1/P2/P3 能力在生产路径**尚未生效**；本文档不把“模块测试通过”写成“生产已修复”。
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from dataclasses import dataclass
from typing import Callable, Mapping, Sequence

Runner = Callable[..., subprocess.CompletedProcess[str]]
Output = Callable[[str], None]

#: QA 打回意见标记。
QA_REVIEW_MARKER = "<!-- [QA-REVIEW] -->"
#: 安全审计阻塞意见标记。
SEC_AUDIT_MARKER = "<!-- [SEC-AUDIT] -->"
#: CI 门禁失败意见标记。
CI_FAILED_MARKER = "<!-- [CI-FAILED] -->"
#: Dev 返工完成标记（用于 3 轮熔断计数）。
DEV_REWORK_MARKER = "<!-- [DEV-REWORK] -->"
#: Issue 锁释放评论标记（用于幂等去重）。
LOCK_RELEASE_MARKER = "<!-- [DEV-LOCK-RELEASE] -->"

#: 返工意见标记，顺序即拼接顺序：先 QA，再 Security，最后 CI。
REWORK_MARKERS = (QA_REVIEW_MARKER, SEC_AUDIT_MARKER, CI_FAILED_MARKER)

#: 人工决策熔断标签。
HUMAN_DECISION_LABEL = "needs-human-decision"
#: Issue 认领锁标签。
IN_PROGRESS_LABEL = "in-progress"

#: 锁释放触发原因。
LOCK_TRIGGER_NO_CHANGES = "no-changes"
LOCK_TRIGGER_FAILURE = "failure"
LOCK_TRIGGERS = (LOCK_TRIGGER_NO_CHANGES, LOCK_TRIGGER_FAILURE)

#: Gate 返工跳过清单：目录前缀 + 仓库根文件。
GATE_PROTECTED_PREFIXES = (".github/",)
GATE_PROTECTED_FILES = ("AGENTS.md", "pyproject.toml")

#: 待派发的返工 workflow 文件名。
REWORK_WORKFLOW = "agent-dev-rework.yml"

_PR_NUMBER_RE = re.compile(r"^[1-9][0-9]{0,9}$")


@dataclass(frozen=True)
class GateReworkDecision:
    """Gate 失败是否应派发返工，以及可审计的判定理由。"""

    dispatch: bool
    reason: str
    pr_number: str = ""


@dataclass(frozen=True)
class LockReleasePlan:
    """``in-progress`` 锁释放计划。"""

    release: bool
    comment: bool
    reason: str


def is_valid_number(value: str) -> bool:
    """PR / Issue 编号只接受不带前导零的十进制正整数。"""
    return bool(_PR_NUMBER_RE.fullmatch((value or "").strip()))


def is_gate_protected_path(path: str) -> bool:
    """Gate 返工的保护路径判定（fail-closed）。

    ``.github`` 目录、仓库根 ``AGENTS.md`` 与 ``pyproject.toml`` 需要人类
    维护者审批，自动返工必须跳过。绝对路径、``..`` 回溯、反斜杠与空路径
    一律视为受保护，避免用 ``src/../.github/x`` 之类的写法绕过。
    """
    candidate = (path or "").strip().replace("\\", "/")
    if not candidate or candidate.startswith("/"):
        return True
    if candidate.startswith("../") or "/../" in candidate or candidate == "..":
        return True
    if re.match(r"^[A-Za-z]:/", candidate):
        return True
    parts = [part for part in candidate.split("/") if part not in ("", ".")]
    if not parts or ".." in parts:
        return True
    normalized = "/".join(parts)
    if normalized in GATE_PROTECTED_FILES:
        return True
    return parts[0] == ".github"


def decide_gate_rework(
    *,
    pr_number: str | None,
    pr_state: str,
    labels: Sequence[str],
    files: Sequence[str],
    failed_jobs: Sequence[str],
) -> GateReworkDecision:
    """判定 Gate 失败后是否派发 ``agent-dev-rework.yml``。

    判定顺序是硬约束：任何写操作都必须在“PR 存在且 OPEN、未熔断、未触碰
    保护文件、能定位失败任务”全部满足后才发生。
    """
    number = (pr_number or "").strip()
    if not number:
        return GateReworkDecision(False, "未找到对应的 Open PR")
    if not is_valid_number(number):
        return GateReworkDecision(False, f"PR 编号非法：{number!r}")

    state = (pr_state or "").strip().upper()
    if state != "OPEN":
        return GateReworkDecision(
            False, f"PR #{number} 状态为 {state or 'UNKNOWN'}，非 OPEN"
        )

    if HUMAN_DECISION_LABEL in set(labels or ()):
        return GateReworkDecision(
            False, f"PR #{number} 已标记 {HUMAN_DECISION_LABEL}（熔断），跳过"
        )

    protected = [path for path in files or () if is_gate_protected_path(path)]
    if protected:
        return GateReworkDecision(
            False,
            f"PR #{number} 涉及受保护文件：{', '.join(protected)}，交由人类维护者处理",
        )

    jobs = [job.strip() for job in failed_jobs or () if job and job.strip()]
    if not jobs:
        return GateReworkDecision(
            False, f"PR #{number} 门禁失败但未定位到失败任务，跳过以避免盲目返工"
        )

    return GateReworkDecision(
        True, f"PR #{number} 派发返工（失败任务：{', '.join(jobs)}）", number
    )


def gate_failure_comment(
    pr_number: str, failed_jobs: Sequence[str], run_url: str = ""
) -> str:
    """构造 ``<!-- [CI-FAILED] -->`` 评论。"""
    jobs = ", ".join(job for job in failed_jobs if job) or "unknown"
    return (
        f"{CI_FAILED_MARKER}\n"
        f"❌ **Multi-Agent PR Gate 检查失败**（失败任务：{jobs}），"
        f"已自动派发 Dev 返工修复。\n"
        f"- 运行日志：{run_url or '（未提供）'}"
    )


def latest_comment(comments: Sequence[str], marker: str) -> str:
    """返回最后一条包含 ``marker`` 的评论正文；没有则返回空串。"""
    for body in reversed(comments or ()):
        if marker in (body or ""):
            return body
    return ""


def collect_rework_context(
    comments: Sequence[str], *, markers: Sequence[str] = REWORK_MARKERS
) -> str:
    """按类型各取最新一条返工意见并拼接。

    P3 根因：原逻辑对三类标记统一取 ``last``，最新一条 ``[CI-FAILED]`` 会
    让更早、但尚未解决的 ``[QA-REVIEW]`` 完全丢失。这里对每个标记独立取
    最新，再按 ``QA -> SEC -> CI`` 顺序拼接；同一正文含多个标记时只保留一次。
    """
    parts: list[str] = []
    seen: set[str] = set()
    for marker in markers:
        body = latest_comment(comments, marker).strip()
        if body and body not in seen:
            seen.add(body)
            parts.append(body)
    return "\n\n".join(parts)


def format_rework_context(comments: Sequence[str]) -> str:
    """把聚合后的返工意见格式化为 dsh prompt 段落；无意见时返回空串。"""
    context = collect_rework_context(comments)
    if not context:
        return ""
    return "=== 最新 QA / 安全审计 / CI 失败意见 ===\n" + context


def plan_lock_release(
    *,
    labels: Sequence[str],
    comments: Sequence[str] = (),
    trigger: str,
) -> LockReleasePlan:
    """决定是否移除 ``in-progress`` 以及是否评论。

    * 标签不存在：不调用 ``gh issue edit``，也**不评论**（P2 误报根因）；
    * 标签存在且已有 ``<!-- [DEV-LOCK-RELEASE] -->`` 评论：只重试移除标签，
      不重复评论（并发/重跑幂等）；
    * 标签存在且无释放评论：移除并评论一次。
    """
    if trigger not in LOCK_TRIGGERS:
        raise ValueError(f"未知的锁释放触发原因：{trigger!r}")
    if IN_PROGRESS_LABEL not in set(labels or ()):
        return LockReleasePlan(False, False, f"{IN_PROGRESS_LABEL} 未添加，无需释放")
    if any(LOCK_RELEASE_MARKER in (body or "") for body in comments or ()):
        return LockReleasePlan(True, False, "已有锁释放评论，仅重试移除标签")
    return LockReleasePlan(True, True, f"释放 {IN_PROGRESS_LABEL}（{trigger}）")


def lock_release_comment(issue_number: str, trigger: str) -> str:
    """构造 Issue 锁释放评论；按触发原因给出不同提示。"""
    if trigger == LOCK_TRIGGER_NO_CHANGES:
        detail = (
            "ℹ️ **Dev 自动执行未产生代码改动**：已自动释放 "
            f"`{IN_PROGRESS_LABEL}` 标签，请检查 Issue 描述是否足够明确或稍后重试。"
        )
    elif trigger == LOCK_TRIGGER_FAILURE:
        detail = (
            "⚠️ **Dev 自动执行失败或超时**：已自动释放 "
            f"`{IN_PROGRESS_LABEL}` 标签以便重试，请查看本次 Action 运行日志。"
        )
    else:  # pragma: no cover - plan_lock_release 已先校验
        raise ValueError(f"未知的锁释放触发原因：{trigger!r}")
    return f"{LOCK_RELEASE_MARKER}\n{detail}"


def _gh(
    args: Sequence[str],
    *,
    runner: Runner | None,
    cwd: str | None = None,
) -> subprocess.CompletedProcess[str]:
    invoke = runner or subprocess.run
    return invoke(
        ["gh", *args],
        capture_output=True,
        text=True,
        check=False,
        cwd=cwd,
    )


def _ok(result: subprocess.CompletedProcess[str]) -> bool:
    return getattr(result, "returncode", 1) == 0


def _stderr(result: subprocess.CompletedProcess[str]) -> str:
    return ((getattr(result, "stderr", "") or "")).strip()


def _gh_json(
    args: Sequence[str],
    *,
    runner: Runner | None,
    out: Output,
    cwd: str | None = None,
) -> object | None:
    """执行只读 ``gh`` 命令并解析 JSON；失败返回 ``None`` 由调用方 fail-closed。"""
    result = _gh(args, runner=runner, cwd=cwd)
    if not _ok(result):
        detail = _stderr(result) or "未知错误"
        out(f"[ERROR] gh {' '.join(args)} 失败：{detail}")
        return None
    try:
        return json.loads(getattr(result, "stdout", "") or "")
    except json.JSONDecodeError:
        out(f"[ERROR] gh {' '.join(args)} 返回非 JSON 输出。")
        return None


def _match_pr_number(payload: object, head_sha: str) -> str:
    if not head_sha or not isinstance(payload, list):
        return ""
    for item in payload:
        if not isinstance(item, dict):
            continue
        if item.get("headRefOid") == head_sha:
            return str(item.get("number") or "")
    return ""


def _names(payload: object) -> list[str]:
    if not isinstance(payload, list):
        return []
    result: list[str] = []
    for item in payload:
        if isinstance(item, dict) and item.get("name"):
            result.append(str(item["name"]))
        elif isinstance(item, str) and item:
            result.append(item)
    return result


def _paths(payload: object) -> list[str]:
    if not isinstance(payload, list):
        return []
    result: list[str] = []
    for item in payload:
        if isinstance(item, dict) and item.get("path"):
            result.append(str(item["path"]))
        elif isinstance(item, str) and item:
            result.append(item)
    return result


def _bodies(payload: object) -> list[str]:
    if not isinstance(payload, list):
        return []
    result: list[str] = []
    for item in payload:
        if isinstance(item, dict) and item.get("body"):
            result.append(str(item["body"]))
        elif isinstance(item, str) and item:
            result.append(item)
    return result


def run_gate_rework(
    *,
    repo: str,
    run_id: str,
    run_url: str = "",
    head_sha: str = "",
    pr_number: str = "",
    runner: Runner | None = None,
    out: Output = print,
) -> int:
    """Gate 失败 → 评论 ``<!-- [CI-FAILED] -->`` 并派发 Dev 返工。

    返回码：``0`` 已派发或安全跳过；``1`` 只读查询/写操作失败；
    ``2`` 缺少仓库、run id 或 PR 编号非法（此时不调用任何写操作）。
    """
    if not (repo or "").strip():
        out("[ERROR] 缺少 --repo。")
        return 2
    if not (run_id or "").strip():
        out("[ERROR] 缺少 --run-id。")
        return 2

    number = (pr_number or "").strip()
    if number and not is_valid_number(number):
        out(f"[ERROR] PR 编号非法：{number!r}")
        return 2

    if not number:
        payload = _gh_json(
            [
                "pr",
                "list",
                "-R",
                repo,
                "--state",
                "open",
                "--json",
                "number,headRefOid",
            ],
            runner=runner,
            out=out,
        )
        if payload is None:
            return 1
        number = _match_pr_number(payload, head_sha)
        if not number:
            out("[SKIP] 未找到对应的 Open PR。")
            return 0
        if not is_valid_number(number):
            out(f"[ERROR] gh 返回的 PR 编号非法：{number!r}")
            return 2

    view = _gh_json(
        ["pr", "view", number, "-R", repo, "--json", "state,labels,files"],
        runner=runner,
        out=out,
    )
    if view is None:
        return 1
    if not isinstance(view, dict):
        out("[ERROR] gh pr view 返回结构非法。")
        return 1

    jobs_payload = _gh_json(
        ["run", "view", str(run_id), "-R", repo, "--json", "jobs"],
        runner=runner,
        out=out,
    )
    if jobs_payload is None:
        return 1
    jobs = jobs_payload.get("jobs") if isinstance(jobs_payload, dict) else None
    failed_jobs = [
        str(job.get("name") or "")
        for job in (jobs or [])
        if isinstance(job, dict) and job.get("conclusion") == "failure"
    ]

    decision = decide_gate_rework(
        pr_number=number,
        pr_state=str(view.get("state") or ""),
        labels=_names(view.get("labels")),
        files=_paths(view.get("files")),
        failed_jobs=failed_jobs,
    )
    if not decision.dispatch:
        out(f"[SKIP] {decision.reason}")
        return 0

    dispatch = _gh(
        [
            "workflow",
            "run",
            REWORK_WORKFLOW,
            "-R",
            repo,
            "-f",
            f"pr_number={number}",
        ],
        runner=runner,
    )
    if not _ok(dispatch):
        out(f"[ERROR] 派发 {REWORK_WORKFLOW} 失败：{_stderr(dispatch) or '未知错误'}")
        return 1

    body = gate_failure_comment(number, failed_jobs, run_url)
    comment = _gh(["pr", "comment", number, "-R", repo, "--body", body], runner=runner)
    if not _ok(comment):
        out(f"[ERROR] PR #{number} 评论失败：{_stderr(comment) or '未知错误'}")
        return 1

    out(f"[OK] {decision.reason}")
    return 0


def run_lock_release(
    *,
    issue: str,
    trigger: str,
    runner: Runner | None = None,
    out: Output = print,
) -> int:
    """Issue 失败/无改动时安全释放 ``in-progress``。

    返回码：``0`` 已释放、已安全跳过或评论失败（释放本身成功）；
    ``1`` 只读查询/移除标签失败；``2`` Issue 编号非法或触发原因非法。
    """
    number = (issue or "").strip()
    if not is_valid_number(number):
        out(f"[ERROR] Issue 编号非法：{number!r}")
        return 2
    if trigger not in LOCK_TRIGGERS:
        out(f"[ERROR] 触发原因非法：{trigger!r}")
        return 2

    view = _gh_json(
        ["issue", "view", number, "--json", "labels,comments"],
        runner=runner,
        out=out,
    )
    if view is None:
        return 1
    if not isinstance(view, dict):
        out("[ERROR] gh issue view 返回结构非法。")
        return 1

    plan = plan_lock_release(
        labels=_names(view.get("labels")),
        comments=_bodies(view.get("comments")),
        trigger=trigger,
    )
    if not plan.release:
        out(f"[SKIP] {plan.reason}")
        return 0

    edit = _gh(
        ["issue", "edit", number, "--remove-label", IN_PROGRESS_LABEL],
        runner=runner,
    )
    if not _ok(edit):
        out(f"[ERROR] 移除 Issue #{number} 标签失败：{_stderr(edit) or '未知错误'}")
        return 1

    if plan.comment:
        comment = _gh(
            [
                "issue",
                "comment",
                number,
                "--body",
                lock_release_comment(number, trigger),
            ],
            runner=runner,
        )
        if not _ok(comment):
            # 锁已释放成功；评论失败只告警，避免把可恢复问题升级成 job 失败。
            out(f"[WARN] Issue #{number} 锁释放评论失败：{_stderr(comment) or '未知错误'}")

    out(f"[OK] {plan.reason}")
    return 0


def run_rework_context(
    *,
    repo: str,
    pr_number: str,
    runner: Runner | None = None,
    out: Output = print,
    err: Output | None = None,
) -> int:
    """读取 PR 评论并输出聚合后的返工意见（供 prompt 直接使用）。

    返回码：``0`` 已输出上下文；``1`` 只读查询失败；``2`` 编号/仓库非法；
    ``3`` 没有任何返工标记（调用方应安全跳过）。上下文写 ``out``（stdout），
    日志写 ``err``（stderr），便于 shell 用 ``$(...)`` 只捕获上下文。
    """
    log = err or (lambda line: print(line, file=sys.stderr))
    number = (pr_number or "").strip()
    if not is_valid_number(number):
        log(f"[ERROR] PR 编号非法：{number!r}")
        return 2
    if not (repo or "").strip():
        log("[ERROR] 缺少 --repo。")
        return 2
    view = _gh_json(
        ["pr", "view", number, "-R", repo, "--json", "comments"],
        runner=runner,
        out=log,
    )
    if view is None:
        return 1
    comments = view.get("comments") if isinstance(view, dict) else None
    context = format_rework_context(_bodies(comments))
    if not context:
        log("[SKIP] 未找到 QA / Security / CI 返工意见，跳过返工。")
        return 3
    out(context)
    return 0


def main(
    argv: Sequence[str] | None = None,
    *,
    environ: Mapping[str, str] | None = None,
    runner: Runner | None = None,
    out: Output = print,
) -> int:
    """``lifecycle_guard`` CLI：``gate-rework`` / ``release-lock`` 两个子命令。"""
    del environ  # 保留注入参数，当前子命令全部走显式 CLI 参数。
    parser = argparse.ArgumentParser(prog="lifecycle_guard")
    sub = parser.add_subparsers(dest="command", required=True)

    gate = sub.add_parser("gate-rework", help="Gate 失败后派发 Dev 返工")
    gate.add_argument("--repo", required=True, help="owner/repo")
    gate.add_argument("--run-id", required=True, help="失败的 workflow_run id")
    gate.add_argument("--run-url", default="", help="失败运行日志链接")
    gate.add_argument("--head-sha", default="", help="用于反查 PR 的 head SHA")
    gate.add_argument("--pr-number", default="", help="已知 PR 编号（可选）")

    lock = sub.add_parser("release-lock", help="释放 Issue 的 in-progress 锁")
    lock.add_argument("--issue", required=True, help="Issue 编号")
    lock.add_argument("--trigger", required=True, choices=LOCK_TRIGGERS)

    context = sub.add_parser("rework-context", help="聚合 QA/Security/CI 返工意见")
    context.add_argument("--repo", required=True, help="owner/repo")
    context.add_argument("--pr", required=True, help="PR 编号")

    args = parser.parse_args(argv)
    if args.command == "gate-rework":
        return run_gate_rework(
            repo=args.repo,
            run_id=args.run_id,
            run_url=args.run_url,
            head_sha=args.head_sha,
            pr_number=args.pr_number,
            runner=runner,
            out=out,
        )
    if args.command == "rework-context":
        return run_rework_context(
            repo=args.repo,
            pr_number=args.pr,
            runner=runner,
            out=out,
        )
    return run_lock_release(
        issue=args.issue,
        trigger=args.trigger,
        runner=runner,
        out=out,
    )


if __name__ == "__main__":  # pragma: no cover - 入口由 scripts/ 包装
    raise SystemExit(main())
