"""Dev 返工分支的安全 rebase + 非 force push 编排。

原先这段逻辑以 shell 内联在 ``.github/workflows/agent-dev-rework.yml`` 里，
存在两个可复现的可靠性问题（PR #65 QA P1/P2）：

* rebase 冲突时直接 ``exit 1``，没有把冲突文件回写到 PR，QA 无法区分
  “冲突”与“dsh 崩溃”；
* 推送失败不区分 ``non-fast-forward`` 与权限/hook/网络错误，盲目重试后给出
  误导性的“两次变基后仍无法推送”。

本模块把编排抽成可单测函数，供 ``scripts/rework_push.py`` 与维护者接线后的
workflow 复用。它只依赖标准库，属于工程基建，不在
``api -> services -> core -> parsing/sources -> db`` 运行时依赖链上。

约束（与仓库宪法一致）：

* **永不** ``git push --force`` / ``--force-with-lease``；只能 fast-forward 推送。
* rebase 冲突时先收集 ``git diff --name-only --diff-filter=U``，再
  ``git rebase --abort``，随后用 ``gh pr comment`` 发出带
  ``<!-- [DEV-REWORK-CONFLICT] -->`` 标记的评论，最后退出 1。
* 只有 ``non-fast-forward``（``fetch first`` / ``non-fast-forward``）才重试；
  权限、hook、网络等错误一次即失败，避免空转与误导日志。``remote rejected``
  等不可重试特征优先于 non-FF 特征判定，详见 ``classify_push_failure``。
* 每次 rebase 成功后断言 ``git status --porcelain`` 为空，防止把半解决的
  工作区推上去。
* 重试上限由 ``MAX_PUSH_RETRIES`` 环境变量注入，默认 2（总尝试次数）。

退出码：0 推送成功；1 fetch/rebase/push/冲突/工作区脏；2 缺少或非法的
``HEAD_REF``。冲突评论发送失败只告警，不改变退出码。

**接线状态**：生产 workflow ``.github/workflows/agent-dev-rework.yml`` 受
``.github/CODEOWNERS`` 保护，本轮返工不修改它。本模块与测试先落地，P1/P2 要在
生产路径生效仍需维护者接线（见 ``docs/technical/ARCHITECTURE.md`` §11.4）。
"""
from __future__ import annotations

import os
import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Mapping, Sequence

#: 总推送尝试次数（含第一次），可用同名环境变量覆盖。
MAX_PUSH_RETRIES_ENV = "MAX_PUSH_RETRIES"
DEFAULT_MAX_PUSH_RETRIES = 2

#: 冲突评论标记，QA 侧可 grep 识别。
CONFLICT_COMMENT_MARKER = "<!-- [DEV-REWORK-CONFLICT] -->"

#: git 判定“远端领先”的稳定输出片段；命中才允许重试。
#: 不同 git 版本把 ``! [rejected]`` 写到 stdout 或 stderr，且新版不再输出
#: ``fetch first``，因此同时识别英文 hint 原文，但**不**用笼统的
#: ``failed to push some refs`` / ``[rejected]``，避免把 hook 拒绝当成可重试。
_NON_FAST_FORWARD_MARKERS = (
    "non-fast-forward",
    "fetch first",
    "remote contains work that you do not have locally",
    "tip of your current branch is behind",
)

#: 明确不可重试的推送失败特征。必须在 non-FF 特征**之前**判定：某些 git
#: 版本在 pre-receive hook 拒绝时也会附带 ``fetch first`` hint，若先匹配
#: non-FF 就会把 hook 拒绝错误地重试。
_NON_RETRYABLE_MARKERS = (
    "remote rejected",
    "pre-receive hook declined",
    "hook declined",
    "protected branch",
    "gh006",
    "permission to",
    "permission denied",
    "authentication failed",
    "could not read password",
    "terminal prompts disabled",
    "fatal: unable to access",
    "repository not found",
)

#: 仅允许常规 ref 字符，且不能以 ``-`` 开头（防止被 git 当成选项）。
_HEAD_REF_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/-]*$")

Runner = Callable[..., subprocess.CompletedProcess[str]]
Commenter = Callable[[str, str], int]
Output = Callable[[str], None]


@dataclass(frozen=True)
class PushFailure:
    """一次 ``git push`` 失败的结构化分类（便于日志与单测断言）。"""

    retryable: bool
    reason: str
    detail: str


def is_valid_head_ref(head_ref: str) -> bool:
    """校验分支名可作为合法的 git ref，且能安全地作为位置参数。

    除防参数注入（以 ``-`` 开头）外，还按 ``git check-ref-format`` 的常用
    规则拒绝：空白/控制字符、``~^:?*[\\``、``..``、``//``、``@{``、单独的
    ``@``、组件以 ``.`` 开头或结尾、组件以 ``.lock`` 结尾、以及首尾 ``/``。
    GitHub 的 ``headRefName`` 正常不会产生这些值，但编排层仍应 fail-closed，
    避免 ``git fetch <非法 ref>`` 在 CI 里报出难以定位的 ``invalid refspec``。
    """
    if not head_ref or len(head_ref) > 255:
        return False
    if not _HEAD_REF_RE.fullmatch(head_ref):
        return False
    if head_ref == "@" or "@{" in head_ref:
        return False
    if ".." in head_ref or "//" in head_ref:
        return False
    components = head_ref.split("/")
    for component in components:
        if not component:
            return False
        if component.startswith(".") or component.endswith("."):
            return False
        if component.casefold().endswith(".lock"):
            return False
    return True


def max_push_retries(environ: Mapping[str, str]) -> int:
    """读取 ``MAX_PUSH_RETRIES``；缺失/非法/小于 1 时回退默认值。"""
    raw = (environ.get(MAX_PUSH_RETRIES_ENV) or "").strip()
    if not raw:
        return DEFAULT_MAX_PUSH_RETRIES
    try:
        value = int(raw)
    except ValueError:
        return DEFAULT_MAX_PUSH_RETRIES
    return value if value >= 1 else DEFAULT_MAX_PUSH_RETRIES


def classify_push_failure(
    stderr: str,
    stdout: str = "",
) -> PushFailure:
    """把 ``git push`` 失败分成“远端领先可重试”与“其它不可重试”。

    判定顺序很重要：先看 ``remote rejected`` / hook / 权限 / 网络等明确的
    不可重试特征，再看 ``non-fast-forward`` / ``fetch first`` 等远端领先特征。
    某些 git 版本在 pre-receive hook 拒绝时也会打印 ``fetch first`` hint，
    若顺序反过来，会把 hook 拒绝误判成 non-FF 而空转重试。

    刻意不把 ``[rejected]`` 或 ``failed to push some refs`` 当作重试依据：
    remote hook 拒绝、权限不足同样会打印这两个片段。
    """
    combined = f"{stderr or ''}\n{stdout or ''}"
    lowered = combined.casefold()
    detail = _first_nonempty_line(combined)
    if any(marker in lowered for marker in _NON_RETRYABLE_MARKERS):
        return PushFailure(retryable=False, reason="push-rejected", detail=detail)
    if any(marker in lowered for marker in _NON_FAST_FORWARD_MARKERS):
        return PushFailure(
            retryable=True,
            reason="non-fast-forward",
            detail=detail,
        )
    return PushFailure(retryable=False, reason="push-rejected", detail=detail)


def _first_nonempty_line(text: str) -> str:
    for line in (text or "").splitlines():
        stripped = line.strip()
        if stripped:
            return stripped[:300]
    return "无 stderr"


def _invoke(
    run: Runner,
    command: Sequence[str],
    *,
    cwd: str | Path | None = None,
) -> subprocess.CompletedProcess[str]:
    return run(list(command), capture_output=True, text=True, cwd=cwd)


def _conflict_files(
    run: Runner,
    *,
    cwd: str | Path | None,
    out: Output,
) -> tuple[str, ...]:
    """在 ``git rebase --abort`` 之前读取未合并文件清单。"""
    try:
        result = _invoke(
            run,
            ["git", "diff", "--name-only", "--diff-filter=U"],
            cwd=cwd,
        )
    except OSError as exc:
        out(f"[WARN] 读取冲突文件失败：{exc}")
        return ()
    if result.returncode != 0:
        out(f"[WARN] 读取冲突文件失败：{_first_nonempty_line(result.stderr)}")
        return ()
    return tuple(line.strip() for line in result.stdout.splitlines() if line.strip())


def _abort_rebase(
    run: Runner,
    *,
    cwd: str | Path | None,
    out: Output,
) -> None:
    try:
        result = _invoke(run, ["git", "rebase", "--abort"], cwd=cwd)
    except OSError as exc:
        out(f"[WARN] git rebase --abort 执行失败：{exc}")
        return
    if result.returncode != 0:
        out(
            "[WARN] git rebase --abort 返回非零："
            f"{_first_nonempty_line(result.stderr)}"
        )


def conflict_comment_body(
    head_ref: str,
    conflict_files: Sequence[str],
    detail: str = "",
) -> str:
    """生成冲突 PR 评论正文（带稳定 marker，便于 QA grep）。"""
    if conflict_files:
        file_lines = "\n".join(f"- `{name}`" for name in conflict_files)
    else:
        file_lines = "- （git 未报告未合并文件，请查看 job 日志）"
    detail_line = f"\n最近一次 git 输出：`{detail}`\n" if detail else ""
    return (
        f"{CONFLICT_COMMENT_MARKER}\n"
        f"🛑 **Dev 自动返工冲突**：本地返工提交无法 rebase 到 "
        f"`origin/{head_ref}`，已执行 `git rebase --abort`，**未推送、未覆盖远端**。\n\n"
        f"冲突文件（`git diff --name-only --diff-filter=U`）：\n{file_lines}\n"
        f"{detail_line}"
        "\n请人工解决冲突后重新触发返工，或直接推送修复。"
    )


def _post_conflict_comment(
    *,
    pr_number: str,
    head_ref: str,
    conflict_files: Sequence[str],
    detail: str,
    commenter: Commenter | None,
    run: Runner,
    cwd: str | Path | None,
    out: Output,
) -> None:
    body = conflict_comment_body(head_ref, conflict_files, detail)
    if not pr_number:
        out("[WARN] 未提供 PR 编号，冲突详情仅输出到日志：")
        out(body)
        return
    if commenter is not None:
        try:
            code = commenter(pr_number, body)
        except OSError as exc:
            out(f"[WARN] 冲突评论发送失败：{exc}")
            return
        if code != 0:
            out(f"[WARN] 冲突评论发送失败（gh 退出码 {code}）。")
        return
    try:
        result = _invoke(
            run,
            ["gh", "pr", "comment", pr_number, "--body", body],
            cwd=cwd,
        )
    except OSError as exc:
        out(f"[WARN] 冲突评论发送失败：{exc}")
        return
    if result.returncode != 0:
        out(
            "[WARN] 冲突评论发送失败："
            f"{_first_nonempty_line(result.stderr)}"
        )


def rebase_and_push(
    head_ref: str,
    *,
    pr_number: str = "",
    max_attempts: int = DEFAULT_MAX_PUSH_RETRIES,
    runner: Runner | None = None,
    commenter: Commenter | None = None,
    cwd: str | Path | None = None,
    out: Output = print,
) -> int:
    """fetch → rebase → 断言工作区干净 → 非 force push，失败按类型重试。

    ``runner`` 默认 ``subprocess.run``；测试可注入真实 git 的包装器或假执行器。
    ``commenter(pr_number, body) -> int`` 默认调用 ``gh pr comment``。
    ``cwd`` 用于在临时仓库中做集成测试，生产环境保持 ``None``（当前目录）。
    """
    if not is_valid_head_ref(head_ref):
        out(f"[ERROR] 非法 HEAD_REF：{head_ref!r}")
        return 2

    run = runner or subprocess.run
    try:
        attempts = max(1, int(max_attempts))
    except (TypeError, ValueError):
        attempts = DEFAULT_MAX_PUSH_RETRIES

    for attempt in range(1, attempts + 1):
        try:
            fetched = _invoke(run, ["git", "fetch", "origin", head_ref], cwd=cwd)
        except OSError as exc:
            out(f"[ERROR] git fetch 失败：{exc}")
            return 1
        if fetched.returncode != 0:
            out(
                "[ERROR] git fetch 失败，未推送："
                f"{_first_nonempty_line(fetched.stderr)}"
            )
            return 1

        try:
            rebased = _invoke(
                run,
                ["git", "rebase", f"origin/{head_ref}"],
                cwd=cwd,
            )
        except OSError as exc:
            out(f"[ERROR] git rebase 失败：{exc}")
            return 1
        if rebased.returncode != 0:
            conflict_files = _conflict_files(run, cwd=cwd, out=out)
            _abort_rebase(run, cwd=cwd, out=out)
            detail = _first_nonempty_line(
                f"{rebased.stderr}\n{rebased.stdout}"
            )
            files_text = ", ".join(conflict_files) or "无"
            out(
                f"[ERROR] 返工提交与 origin/{head_ref} 冲突，已中止 rebase 且未覆盖远端。"
                f"冲突文件：{files_text}"
            )
            _post_conflict_comment(
                pr_number=pr_number,
                head_ref=head_ref,
                conflict_files=conflict_files,
                detail=detail,
                commenter=commenter,
                run=run,
                cwd=cwd,
                out=out,
            )
            return 1

        # rebase 成功后工作区必须是干净的：冲突半解决、autostash 残留
        # 都不允许被 commit/push 掩盖。
        try:
            status = _invoke(run, ["git", "status", "--porcelain"], cwd=cwd)
        except OSError as exc:
            out(f"[ERROR] git status 失败：{exc}")
            return 1
        if status.returncode != 0:
            out(
                "[ERROR] git status 失败："
                f"{_first_nonempty_line(status.stderr)}"
            )
            return 1
        if status.stdout.strip():
            out(
                "[ERROR] rebase 后工作区不干净，拒绝推送：\n"
                f"{status.stdout.strip()[:1000]}"
            )
            return 1

        try:
            pushed = _invoke(
                run,
                ["git", "push", "origin", f"HEAD:{head_ref}"],
                cwd=cwd,
            )
        except OSError as exc:
            out(f"[ERROR] git push 失败：{exc}")
            return 1
        if pushed.returncode == 0:
            out(f"[OK] 已非 force 推送 HEAD:{head_ref}（第 {attempt}/{attempts} 次）。")
            return 0

        failure = classify_push_failure(pushed.stderr, pushed.stdout)
        if not failure.retryable:
            out(
                "[ERROR] git push 失败且不是 non-fast-forward（权限/hook/网络等），"
                f"不重试：{failure.detail}"
            )
            return 1
        out(
            f"[WARN] 第 {attempt}/{attempts} 次推送被拒绝（{failure.reason}）："
            f"{failure.detail}"
        )

    out(
        f"[ERROR] 连续 {attempts} 次 non-fast-forward，远端持续前进；"
        "已停止且未 force 覆盖远端。"
    )
    return 1


def main(
    argv: Sequence[str] | None = None,
    *,
    environ: Mapping[str, str] | None = None,
    runner: Runner | None = None,
    commenter: Commenter | None = None,
    cwd: str | Path | None = None,
    out: Output = print,
) -> int:
    """从 ``HEAD_REF`` / ``PR_NUM`` / ``MAX_PUSH_RETRIES`` 读取配置并执行。"""
    del argv  # 保留位置参数，兼容 ``python -m`` 与未来扩展。
    env = os.environ if environ is None else environ
    head_ref = (env.get("HEAD_REF") or "").strip()
    if not is_valid_head_ref(head_ref):
        out(f"[ERROR] 缺少或非法 HEAD_REF：{head_ref!r}")
        return 2
    pr_number = (env.get("PR_NUM") or "").strip()
    attempts = max_push_retries(env)
    out(
        f"[INFO] 准备 rebase 后推送 {head_ref}（最多 {attempts} 次，"
        "禁止 force）"
    )
    return rebase_and_push(
        head_ref,
        pr_number=pr_number,
        max_attempts=attempts,
        runner=runner,
        commenter=commenter,
        cwd=cwd,
        out=out,
    )


if __name__ == "__main__":  # pragma: no cover - 入口由 scripts/ 包装
    raise SystemExit(main(sys.argv[1:]))
