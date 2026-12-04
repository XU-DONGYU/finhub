"""PR 合入 main 后关闭关联 Issue 的可测试实现。

该模块把原先塞在 GitHub Actions YAML 里的内联 Python 抽出来，供
``scripts/close_linked_issues.py`` 与 ``.github/workflows``（由维护者接线）复用。
它只依赖标准库，属于工程基建，不在 ``api -> services -> core -> parsing/sources -> db``
运行时依赖链上。

候选 Issue 的解析规则（与 ``docs/technical/ARCHITECTURE.md`` §10 保持一致）：

* 分支名只认 ``issue-<id>`` / ``<prefix>/issue-<id>``，且 ``<id>`` 后必须是
  ``-``、``_``、``/`` 或字符串结尾；``hotfix-issue-99`` 不会被误匹配。
* 标题/正文只认 ``close/closes/closed``、``fix/fixes/fixed``、
  ``resolve/resolves/resolved`` 后紧跟的 ``#<id>``，支持
  ``Closes #1, fixes #2``、``fixes: #3``、``closes #1, #2``。
* 代码块（``` / ~~~ 围栏）与行内代码里的关键字不解析，避免示例文本误关 Issue。
* 不再解析标题末尾的 ``(#38)``：GitHub squash-merge 会把 PR 自身编号放在这里，
  解析它会把 PR 当成 Issue。

对 ``gh`` 失败的处理：

* ``not found`` 类错误视为“不是 Issue”，跳过；
* 限流、鉴权、网络等其它错误会让最终退出码为 1，避免静默漏关；
* 单个 Issue 关闭失败不会中断后续 Issue，最后统一返回非零。

安全默认值：

* ``gh issue view`` 的 ``isPullRequest`` 字段缺失时无法区分 Issue 与 PR，
  此时拒绝关闭并输出 WARN（“不确定就不动”），而不是默认按 ``false`` 关闭；
* 未闭合的 Markdown 围栏会吞掉其后正文，此时输出 WARN，提示可能漏关；
* 超长 Issue 编号（超过 18 位）直接忽略，避免 Python 3.11 的
  ``int`` 字符串转换上限让 CI 崩溃。
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import warnings
from dataclasses import dataclass
from typing import Callable, Iterable, Mapping, Sequence


# ``issue-42`` / ``feat/issue-42-fix`` 可匹配；``hotfix-issue-99`` 不匹配。
_BRANCH_ISSUE_RE = re.compile(
    r"(?:^|/)issue-(\d+)(?=$|[-_/])",
    re.IGNORECASE,
)

# 关键字后允许可选的冒号；只消费紧邻的 #N 列表，避免把正文里无关的 #N 全部关闭。
_KEYWORD_ISSUES_RE = re.compile(
    r"\b(?:close[sd]?|fix(?:e[sd])?|resolve[sd]?)\b\s*:?\s*"
    r"(#\d+(?:\s*(?:,|&|and)\s*#\d+)*)",
    re.IGNORECASE,
)
_ISSUE_NUMBER_RE = re.compile(r"#(\d+)")
_FENCE_PAIR_RE = re.compile(r"```.*?```|~~~.*?~~~", re.DOTALL)
_UNCLOSED_FENCE_RE = re.compile(r"(?ms)^[ \t]*(?:```|~~~).*$")
_INLINE_CODE_RE = re.compile(r"`[^`\n]*`")

# GitHub 的 Issue 编号远小于此值；限制位数既符合业务，也避免 Python 3.11+
# 对超长数字字符串调用 int() 时触发 sys.set_int_max_str_digits 限制。
_MAX_ISSUE_DIGITS = 18

# ``gh`` 在 Issue 不存在时的常见输出。全部转小写后做包含匹配。
_NOT_FOUND_MARKERS = (
    "not found",
    "could not resolve to an issue",
    "no issue with number",
    "http 404",
    "http: 404",
)

_OUTPUT = Callable[[str], None]
_Runner = Callable[..., subprocess.CompletedProcess[str]]


@dataclass(frozen=True)
class IssueView:
    """``gh issue view`` 返回的最小字段集。"""

    number: str
    state: str
    title: str
    # None 表示 gh 输出缺少 isPullRequest，无法确认对象类型；调用方应拒绝关闭。
    is_pull_request: bool | None


def _canonical_number(raw: str) -> str | None:
    """去掉前导零；超过 ``_MAX_ISSUE_DIGITS`` 位的编号返回 ``None``。

    返回 ``None`` 而不是抛异常，避免外部 PR 的分支名/正文让 CI 进程崩溃。
    """
    canonical = raw.lstrip("0") or "0"
    if len(canonical) > _MAX_ISSUE_DIGITS:
        return None
    return canonical


def _strip_code_blocks(text: str) -> tuple[str, bool]:
    """移除 Markdown 围栏代码块、未闭合围栏与行内代码。

    返回 ``(清洗后的文本, 是否存在未闭合围栏)``。未闭合围栏按设计一直删到
    文末，因此调用方需要据此告警，避免静默漏关围栏之后的 ``Closes #N``。
    """
    if not text:
        return "", False
    cleaned = _FENCE_PAIR_RE.sub(" ", text)
    has_unclosed_fence = _UNCLOSED_FENCE_RE.search(cleaned) is not None
    cleaned = _UNCLOSED_FENCE_RE.sub(" ", cleaned)
    return _INLINE_CODE_RE.sub(" ", cleaned), has_unclosed_fence


def extract_candidates(
    head_ref: str,
    title: str,
    body: str,
    *,
    warn: _OUTPUT | None = None,
) -> set[str]:
    """从分支名、标题、正文提取待关闭的 Issue 编号（字符串、无前导零）。

    ``warn`` 用于接收未闭合围栏等告警；不传入时退化为 :func:`warnings.warn`，
    保证直接调用本函数的脚本也能看到告警。
    """
    candidates: set[str] = set()

    for match in _BRANCH_ISSUE_RE.finditer(head_ref or ""):
        number = _canonical_number(match.group(1))
        if number is not None:
            candidates.add(number)

    for label, text in (("标题", title or ""), ("正文", body or "")):
        cleaned, has_unclosed_fence = _strip_code_blocks(text)
        if has_unclosed_fence:
            message = (
                f"[WARN] 检测到未闭合代码围栏，已忽略其后内容（PR {label}）；"
                "请检查围栏之后是否还有 Closes #N，避免漏关。"
            )
            if warn is not None:
                warn(message)
            else:
                warnings.warn(message, UserWarning, stacklevel=2)
        for match in _KEYWORD_ISSUES_RE.finditer(cleaned):
            for raw in _ISSUE_NUMBER_RE.findall(match.group(1)):
                number = _canonical_number(raw)
                if number is not None:
                    candidates.add(number)

    return candidates


def sorted_candidates(candidates: Iterable[str]) -> list[str]:
    """按数值而非字符串排序：``{"10", "2"}`` -> ``["2", "10"]``。

    超过 ``_MAX_ISSUE_DIGITS`` 位的输入会被过滤，保证即使调用方绕过
    :func:`extract_candidates` 直接传入超长字符串也不会崩溃。
    """
    valid = [value for value in candidates if _canonical_number(value) is not None]
    return sorted(valid, key=int)


def is_not_found_error(stderr: str) -> bool:
    """判断 ``gh`` 失败是否属于“Issue 不存在”，而不是限流/鉴权/网络故障。"""
    text = (stderr or "").lower()
    return any(marker in text for marker in _NOT_FOUND_MARKERS)


def parse_issue_view(stdout: str) -> IssueView:
    """解析 ``gh issue view --json ...`` 的 JSON 输出。

    Raises:
        ValueError: 输出为空、不是 JSON 对象或 JSON 结构非法。
    """
    try:
        data = json.loads(stdout or "")
    except json.JSONDecodeError as exc:
        raise ValueError(f"gh issue view 返回了非法 JSON：{exc}") from exc
    if not isinstance(data, dict):
        raise ValueError("gh issue view 返回的 JSON 不是对象")
    raw_is_pr = data.get("isPullRequest")
    # 字段缺失或类型异常都视为“未知”（None），让调用方拒绝关闭而不是误关 PR。
    is_pull_request = raw_is_pr if isinstance(raw_is_pr, bool) else None
    return IssueView(
        number=str(data.get("number", "")),
        state=str(data.get("state", "")),
        title=str(data.get("title", "")),
        is_pull_request=is_pull_request,
    )


def _invoke(
    runner: _Runner,
    command: Sequence[str],
) -> subprocess.CompletedProcess[str]:
    return runner(list(command), capture_output=True, text=True)


def _stderr_excerpt(stderr: str) -> str:
    text = (stderr or "").strip()
    if not text:
        return "无 stderr"
    return text.splitlines()[0][:300]


def close_linked_issues(
    head_ref: str,
    title: str,
    body: str,
    pr_number: str,
    *,
    runner: _Runner | None = None,
    out: _OUTPUT = print,
) -> int:
    """查询并关闭候选 Issue，返回进程退出码。

    ``runner`` 默认使用 :func:`subprocess.run`；测试可注入假实现，也可直接
    ``unittest.mock.patch("subprocess.run")``。``out`` 用于注入日志收集器。
    """
    run = runner or subprocess.run
    candidates = extract_candidates(head_ref, title, body, warn=out)
    if not candidates:
        out("[INFO] 未在分支名或 PR 标题/正文中发现关联 Issue。")
        return 0

    failures: list[str] = []
    for number in sorted_candidates(candidates):
        try:
            viewed = _invoke(
                run,
                [
                    "gh",
                    "issue",
                    "view",
                    number,
                    "--json",
                    "number,state,title,isPullRequest",
                ],
            )
        except OSError as exc:
            out(f"[ERROR] 无法执行 gh issue view #{number}：{exc}")
            failures.append(number)
            continue

        if viewed.returncode != 0:
            if is_not_found_error(viewed.stderr):
                out(f"[SKIP] #{number} 不是有效 Issue（{_stderr_excerpt(viewed.stderr)}）。")
                continue
            out(
                f"[ERROR] 查询 Issue #{number} 失败：{_stderr_excerpt(viewed.stderr)}；"
                "请检查 token、权限或 API 限流。"
            )
            failures.append(number)
            continue

        try:
            info = parse_issue_view(viewed.stdout)
        except ValueError as exc:
            out(f"[ERROR] 解析 Issue #{number} 失败：{exc}")
            failures.append(number)
            continue

        if info.is_pull_request is None:
            out(
                f"[WARN] Issue #{number} 的 gh 输出缺少 isPullRequest 字段，"
                "无法确认对象类型；为安全起见拒绝关闭。请升级 gh 到支持该字段的版本。"
            )
            continue
        if info.is_pull_request:
            out(f"[SKIP] #{number} 是 Pull Request，不是 Issue，拒绝关闭。")
            continue
        if info.state.upper() != "OPEN":
            out(f"[SKIP] Issue #{number} 已处于 {info.state or 'UNKNOWN'} 状态。")
            continue

        # 标签移除是尽力而为：label 不存在或无权修改不应阻止关闭 Issue。
        try:
            edited = _invoke(
                run,
                ["gh", "issue", "edit", number, "--remove-label", "in-progress"],
            )
        except OSError as exc:
            out(f"[WARN] Issue #{number} 移除 in-progress 标签失败：{exc}（继续关闭）")
        else:
            if edited.returncode != 0:
                out(
                    f"[WARN] Issue #{number} 移除 in-progress 标签失败："
                    f"{_stderr_excerpt(edited.stderr)}（继续关闭）"
                )

        try:
            closed = _invoke(
                run,
                [
                    "gh",
                    "issue",
                    "close",
                    number,
                    "--comment",
                    f"已随 PR #{pr_number} 合入 main，自动关闭。",
                ],
            )
        except OSError as exc:
            out(f"[ERROR] 关闭 Issue #{number} 失败：{exc}")
            failures.append(number)
            continue

        if closed.returncode != 0:
            out(
                f"[ERROR] 关闭 Issue #{number} 失败：{_stderr_excerpt(closed.stderr)}"
            )
            failures.append(number)
            continue

        out(f"[OK] 已自动关闭 Issue #{number}。")

    if failures:
        out(f"[FAIL] 共 {len(failures)} 个 Issue 处理失败：{', '.join(f'#{n}' for n in failures)}")
        return 1
    return 0


def main(
    argv: Sequence[str] | None = None,
    *,
    environ: Mapping[str, str] | None = None,
    runner: _Runner | None = None,
    out: _OUTPUT = print,
) -> int:
    """从环境变量读取 PR 元数据并执行关闭流程。

    只使用 ``PR_NUM`` / ``HEAD_REF`` / ``PR_TITLE`` / ``PR_BODY``，与 GitHub
    Actions 的 ``env`` 注入方式一致；缺少 ``PR_NUM`` 时返回 2。
    """
    del argv  # 保留参数以便未来扩展 CLI 参数，同时兼容 ``python -m`` 调用。
    env = os.environ if environ is None else environ
    pr_number = (env.get("PR_NUM") or "").strip()
    if not pr_number:
        out("[ERROR] 缺少 PR_NUM 环境变量。")
        return 2
    return close_linked_issues(
        env.get("HEAD_REF", ""),
        env.get("PR_TITLE", ""),
        env.get("PR_BODY", ""),
        pr_number,
        runner=runner,
        out=out,
    )


if __name__ == "__main__":  # pragma: no cover - 入口由 scripts/ 包装
    raise SystemExit(main(sys.argv[1:]))
