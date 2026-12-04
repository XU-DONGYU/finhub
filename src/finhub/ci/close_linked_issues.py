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

* ``gh issue view`` 的 ``not found`` 类错误视为“不是 Issue”，跳过；
* ``Unknown JSON field`` 且字段确为 ``isPullRequest``（当前 runner 的 ``gh``
  不认识该字段）时，去掉字段重试，再用 ``gh pr view`` 判断编号是不是 Pull Request；
  ``gh pr view`` 只把 GraphQL 的 ``Could not resolve to a PullRequest`` 当作
  “不是 PR”，HTTP 404 / 401 / 限流等一律 fail-closed，避免把 PR 当 Issue 关掉；
* 限流、鉴权、网络等其它错误会让最终退出码为 1，避免静默漏关；
* 单个 Issue 关闭失败不会中断后续 Issue，最后统一返回非零。

授权模型（PR #47 QA P0-3）：

* 只有仓库 owner（``GITHUB_ACTOR == owner``，或 PR 的 ``mergedBy == owner``）
  才能触发自动关闭；
* 非 owner 合入的 PR 必须显式带 ``auto-close`` 标签才允许关闭，避免协作者
  在 PR 正文写 ``closes #N`` 就关闭他人负责的 Issue；
* 授权元数据查询失败、缺少 ``GITHUB_REPOSITORY`` 等异常一律 fail-closed，
  不关闭任何 Issue；本地排障（未设置 ``CI``/``GITHUB_ACTOR``）保留显式放行并告警。

``isPullRequest`` 只在较新的 GitHub CLI 里是 ``gh issue view --json`` 的合法字段。
GitHub-hosted runner 上的 ``gh`` 会直接返回
``Unknown JSON field: "isPullRequest"`` 且退出码非零，字段根本不会出现在 JSON 里，
因此不能只靠 ``dict.get("isPullRequest", False)`` 兜底。
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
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

#: 非 owner 合入时唯一允许自动关闭的 PR 标签（显式 opt-in，便于审计）。
AUTO_CLOSE_LABEL = "auto-close"

# ``gh issue view`` 在 Issue 不存在时的常见输出。全部转小写后做包含匹配。
# 注意：这些 marker 只用于 ``gh issue view``；``gh pr view`` 的“不是 PR”判定必须
# 使用下面的专用 marker，避免把网关/代理返回的 HTTP 404 误判成“不是 PR”。
_NOT_FOUND_MARKERS = (
    "not found",
    "could not resolve to an issue",
    "no issue with number",
    "http 404",
    "http: 404",
)

# ``gh pr view <issue-number>`` 只有 GraphQL 的这条文案能证明“编号不是 Pull Request”。
# “HTTP 404: Not Found” 也可能来自网关、代理或限流页面，不能拿来放行关闭流程。
_PR_NOT_FOUND_MARKERS = ("could not resolve to a pullrequest",)

# 新版 gh 能区分 PR；旧版会拒绝整个 --json 请求。先问新字段，被拒绝再降级。
_ISSUE_VIEW_FIELDS = "number,state,title,isPullRequest"
_ISSUE_VIEW_FIELDS_COMPAT = "number,state,title"

_OUTPUT = Callable[[str], None]
_Runner = Callable[..., subprocess.CompletedProcess[str]]


@dataclass(frozen=True)
class IssueView:
    """``gh issue view`` 返回的最小字段集。"""

    number: str
    state: str
    title: str
    is_pull_request: bool


@dataclass(frozen=True)
class CloseAuthorization:
    """自动关闭前的授权结论（便于日志与单测断言）。"""

    allowed: bool
    reason: str
    actor: str = ""
    owner: str = ""


def repository_owner(repository: str | None) -> str:
    """从严格的 ``owner/repo`` 提取 owner；非法/缺失输入返回空串。"""
    if not repository:
        return ""
    parts = repository.split("/")
    if len(parts) != 2:
        return ""
    owner, name = parts[0].strip(), parts[1].strip()
    if not owner or not name:
        return ""
    return owner


def _same_login(left: str | None, right: str | None) -> bool:
    """GitHub 登录名大小写不敏感；空值永不相等。"""
    left_text = (left or "").strip()
    right_text = (right or "").strip()
    return bool(left_text) and bool(right_text) and left_text.casefold() == right_text.casefold()


def parse_pr_metadata(stdout: str) -> tuple[frozenset[str], str]:
    """解析 ``gh pr view --json labels,mergedBy`` 输出。

    Returns:
        ``(labels, merged_by_login)``；``labels`` 已去空白，``merged_by_login``
        在 PR 未合入时为空串。字段**缺失**与显式 ``null`` 都按“未合入”处理：
        当前只依赖 ``mergedBy`` 区分“owner 代合入”，缺失时退回标签授权，
        不会因此放行（安全降级）。

    Raises:
        ValueError: 输出为空、不是 JSON 对象、``labels`` 元素/字段类型非法，
            或 ``mergedBy.login`` 不是字符串。
    """
    try:
        data = json.loads(stdout or "")
    except json.JSONDecodeError as exc:
        raise ValueError(f"gh pr view 返回了非法 JSON：{exc}") from exc
    if not isinstance(data, dict):
        raise ValueError("gh pr view 返回的 JSON 不是对象")

    labels: set[str] = set()
    raw_labels = data.get("labels", [])
    if not isinstance(raw_labels, list):
        raise ValueError("gh pr view 的 labels 字段不是数组")
    for item in raw_labels:
        if isinstance(item, dict):
            name = item.get("name")
        elif isinstance(item, str):
            name = item
        else:
            raise ValueError("gh pr view 的 labels 元素类型非法")
        if not isinstance(name, str) or not name.strip():
            # fail-closed：非法标签视为元数据损坏，不猜测 auto-close 是否存在。
            raise ValueError("gh pr view 的 labels.name 必须是非空字符串")
        labels.add(name.strip())

    raw_merged = data.get("mergedBy")
    if raw_merged is None:
        merged_by = ""
    elif isinstance(raw_merged, dict):
        login = raw_merged.get("login")
        if login is None:
            merged_by = ""
        elif isinstance(login, str):
            merged_by = login.strip()
        else:
            raise ValueError("gh pr view 的 mergedBy.login 必须是非空字符串")
    elif isinstance(raw_merged, str):
        merged_by = raw_merged.strip()
    else:
        raise ValueError("gh pr view 的 mergedBy 字段类型非法")
    return frozenset(labels), merged_by


def authorize_close(
    *,
    actor: str | None,
    repository: str | None,
    labels: Iterable[str] = (),
    merged_by: str | None = "",
    local: bool = False,
) -> CloseAuthorization:
    """判断本次合入是否有权自动关闭关联 Issue（P0-3 越权护栏）。

    规则按优先级：

    1. 合入者（``GITHUB_ACTOR``）是仓库 owner → 允许；
    2. PR 的 ``mergedBy`` 是仓库 owner → 允许（兼容 Auto-Merge 机器人替 owner 合入）；
    3. PR 显式带 :data:`AUTO_CLOSE_LABEL` 标签 → 允许（协作者需显式 opt-in）；
    4. 其余一律拒绝；``repository`` 缺失时 fail-closed，仅 ``local=True``（本地排障）
       才放行并告警——``local=True`` 不能绕过已提供 repository 的 owner 校验。
    """
    owner = repository_owner(repository)
    actor_login = (actor or "").strip()
    merged_login = (merged_by or "").strip()

    if not owner:
        if local:
            return CloseAuthorization(
                True,
                "本地运行：未提供 GITHUB_REPOSITORY，跳过 owner 校验（仅限排障）。",
                actor_login,
                "",
            )
        return CloseAuthorization(
            False,
            "缺少 GITHUB_REPOSITORY，无法校验合入者身份（fail-closed）。",
            actor_login,
            "",
        )
    if _same_login(actor_login, owner):
        return CloseAuthorization(
            True, f"合入者 {actor_login} 是仓库 owner。", actor_login, owner
        )
    if _same_login(merged_login, owner):
        return CloseAuthorization(
            True, f"PR merged_by={merged_login} 是仓库 owner。", actor_login, owner
        )
    label_names = {
        str(label).strip().casefold()
        for label in (labels or ())
        if str(label).strip()
    }
    if AUTO_CLOSE_LABEL.casefold() in label_names:
        return CloseAuthorization(
            True,
            f"PR 带 {AUTO_CLOSE_LABEL} 标签，允许自动关闭。",
            actor_login,
            owner,
        )
    if not actor_login and not merged_login:
        return CloseAuthorization(
            False,
            "缺少 GITHUB_ACTOR/merged_by，无法校验合入者身份（fail-closed）。",
            "",
            owner,
        )
    return CloseAuthorization(
        False,
        f"合入者 {actor_login or merged_login} 不是仓库 owner，且 PR 无 "
        f"{AUTO_CLOSE_LABEL} 标签，拒绝自动关闭。",
        actor_login,
        owner,
    )


def _load_pr_metadata(
    run: _Runner,
    pr_number: str,
    out: _OUTPUT,
) -> tuple[frozenset[str], str] | None:
    """读取 PR 标签与 mergedBy；失败返回 ``None`` 让调用方 fail-closed。"""
    try:
        result = _invoke(
            run,
            ["gh", "pr", "view", pr_number, "--json", "labels,mergedBy"],
        )
    except OSError as exc:
        out(f"[ERROR] 无法执行 gh pr view #{pr_number} 校验授权：{exc}")
        return None
    if result.returncode != 0:
        out(
            f"[ERROR] 读取 PR #{pr_number} 的标签/合入者失败："
            f"{_stderr_excerpt(result.stderr)}；为防越权关闭，本次不关闭任何 Issue。"
        )
        return None
    try:
        return parse_pr_metadata(result.stdout)
    except ValueError as exc:
        out(f"[ERROR] 解析 PR #{pr_number} 元数据失败：{exc}；本次不关闭任何 Issue。")
        return None


def _canonical_number(raw: str) -> str:
    """去掉前导零，保证 ``#007`` 与 ``#7`` 不会重复处理。"""
    return str(int(raw))


def _strip_code_blocks(text: str) -> str:
    """移除 Markdown 围栏代码块、未闭合围栏与行内代码。

    QA 用例要求 `` ```closes #9``` `` 不产生候选；这里先把成对围栏替换为空格，
    再把未闭合围栏一直删到文末，最后删除单反引号行内代码。
    """
    if not text:
        return ""
    cleaned = _FENCE_PAIR_RE.sub(" ", text)
    cleaned = _UNCLOSED_FENCE_RE.sub(" ", cleaned)
    return _INLINE_CODE_RE.sub(" ", cleaned)


def extract_candidates(head_ref: str, title: str, body: str) -> set[str]:
    """从分支名、标题、正文提取待关闭的 Issue 编号（字符串、无前导零）。"""
    candidates: set[str] = set()

    for match in _BRANCH_ISSUE_RE.finditer(head_ref or ""):
        candidates.add(_canonical_number(match.group(1)))

    for text in (title or "", body or ""):
        cleaned = _strip_code_blocks(text)
        for match in _KEYWORD_ISSUES_RE.finditer(cleaned):
            for raw in _ISSUE_NUMBER_RE.findall(match.group(1)):
                candidates.add(_canonical_number(raw))

    return candidates


def sorted_candidates(candidates: Iterable[str]) -> list[str]:
    """按数值而非字符串排序：``{"10", "2"}`` -> ``["2", "10"]``。"""
    return sorted(candidates, key=int)


def is_not_found_error(stderr: str) -> bool:
    """判断 ``gh issue view`` 失败是否属于“Issue 不存在”，而不是限流/鉴权/网络故障。"""
    text = (stderr or "").lower()
    return any(marker in text for marker in _NOT_FOUND_MARKERS)


def is_pr_not_found_error(stderr: str) -> bool:
    """判断 ``gh pr view`` 失败是否确证“该编号不是 Pull Request”。

    只认 GraphQL 的 ``Could not resolve to a PullRequest``。HTTP 404 可能来自
    网关、代理或限流页面，若复用宽泛的 :func:`is_not_found_error` 会把这类
    失败误判为“不是 PR”，从而错误关闭 Issue。
    """
    text = (stderr or "").lower()
    return any(marker in text for marker in _PR_NOT_FOUND_MARKERS)


def is_unsupported_json_field(stderr: str) -> bool:
    """``gh --json`` 请求了当前 CLI 不认识的 ``isPullRequest`` 字段。

    GitHub-hosted runner 对 ``isPullRequest`` 返回
    ``Unknown JSON field: "isPullRequest"``。必须同时校验字段名，避免把
    其它字段拼写错误也当成版本兼容问题而触发降级。

    这不是限流、鉴权或网络故障。
    """
    text = (stderr or "").lower()
    return "unknown json field" in text and "ispullrequest" in text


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
    return IssueView(
        number=str(data.get("number", "")),
        state=str(data.get("state", "")),
        title=str(data.get("title", "")),
        is_pull_request=bool(data.get("isPullRequest", False)),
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
    candidates = extract_candidates(head_ref, title, body)
    if not candidates:
        out("[INFO] 未在分支名或 PR 标题/正文中发现关联 Issue。")
        return 0

    failures: list[str] = []
    for number in sorted_candidates(candidates):
        try:
            viewed = _invoke(
                run,
                ["gh", "issue", "view", number, "--json", _ISSUE_VIEW_FIELDS],
            )
        except OSError as exc:
            out(f"[ERROR] 无法执行 gh issue view #{number}：{exc}")
            failures.append(number)
            continue

        compat_mode = False
        if viewed.returncode != 0 and is_unsupported_json_field(viewed.stderr):
            compat_mode = True
            out(
                f"[WARN] 当前 gh 不支持 isPullRequest（{_stderr_excerpt(viewed.stderr)}），"
                "改用 number,state,title，并用 gh pr view 判断是否为 Pull Request。"
            )
            try:
                viewed = _invoke(
                    run,
                    ["gh", "issue", "view", number, "--json", _ISSUE_VIEW_FIELDS_COMPAT],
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

        if compat_mode and not info.is_pull_request:
            try:
                pr_view = _invoke(
                    run,
                    ["gh", "pr", "view", number, "--json", "number"],
                )
            except OSError as exc:
                out(f"[ERROR] 无法判断 #{number} 是不是 Pull Request：{exc}")
                failures.append(number)
                continue
            if pr_view.returncode == 0:
                info = IssueView(
                    number=info.number,
                    state=info.state,
                    title=info.title,
                    is_pull_request=True,
                )
            elif not is_pr_not_found_error(pr_view.stderr):
                out(
                    f"[ERROR] 无法判断 #{number} 是不是 Pull Request："
                    f"{_stderr_excerpt(pr_view.stderr)}；请检查 token、权限或 API 限流。"
                )
                failures.append(number)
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
    actor: str | None = None,
    repository: str | None = None,
) -> int:
    """从环境变量读取 PR 元数据、校验授权并执行关闭流程。

    读取 ``PR_NUM`` / ``HEAD_REF`` / ``PR_TITLE`` / ``PR_BODY``，与 GitHub
    Actions 的 ``env`` 注入方式一致；同时使用 Actions 内置的 ``GITHUB_ACTOR``
    与 ``GITHUB_REPOSITORY`` 做 owner 授权（PR #47 P0-3）。缺少 ``PR_NUM``
    时返回 2；授权不通过且无法降级为“跳过”时返回 1。

    ``actor`` / ``repository`` 显式传入时优先于环境变量，供测试与本地排障注入。
    **不接受** ``labels`` / ``merged_by`` 注入：非 owner 的标签/合入者信息一律
    通过 ``gh pr view`` 读取，避免测试注入路径绕过 ``_load_pr_metadata`` 的
    fail-closed 分支（PR #48 复审 P0-1）。
    """
    del argv  # 保留参数以便未来扩展 CLI 参数，同时兼容 ``python -m`` 调用。
    env = os.environ if environ is None else environ
    pr_number = (env.get("PR_NUM") or "").strip()
    if not pr_number:
        out("[ERROR] 缺少 PR_NUM 环境变量。")
        return 2

    run = runner or subprocess.run
    actor_login = (actor if actor is not None else env.get("GITHUB_ACTOR", "")).strip()
    repository_name = (
        repository if repository is not None else env.get("GITHUB_REPOSITORY", "")
    ).strip()
    is_ci = (env.get("CI", "") or "").strip().casefold() in {"1", "true", "yes"}
    local = not is_ci and not actor_login and not repository_name

    owner = repository_owner(repository_name)
    metadata_labels: frozenset[str] = frozenset()
    metadata_merged_by = ""
    if owner and not local:
        provisional = authorize_close(
            actor=actor_login,
            repository=repository_name,
            labels=metadata_labels,
            merged_by=metadata_merged_by,
        )
        if not provisional.allowed:
            loaded = _load_pr_metadata(run, pr_number, out)
            if loaded is None:
                return 1
            metadata_labels, metadata_merged_by = loaded

    authorization = authorize_close(
        actor=actor_login,
        repository=repository_name,
        labels=metadata_labels,
        merged_by=metadata_merged_by,
        local=local,
    )
    if not authorization.allowed:
        out(f"[SKIP] 自动关闭已拒绝：{authorization.reason}")
        # 缺少仓库身份属于配置错误，应让 workflow 失败；无权关闭则安静跳过。
        return 0 if owner else 1

    out(f"[INFO] 授权通过：{authorization.reason}")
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
