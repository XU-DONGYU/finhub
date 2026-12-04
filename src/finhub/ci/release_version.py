"""Auto SemVer 发布版本计算（纯函数 + CLI，只依赖 Python 标准库）。

背景：``.github/workflows/release-version.yml`` 原先把版本计算、PR 标签读取、
文件改写、打 tag 与建 Release 全部内联在 YAML 里，导致：

* 无法单测，QA 的 R1–R5 场景只能靠真实合并验证；
* ``gh pr list --search <sha>`` 不是合法的 PR 检索语法（QA B1），PR 标签
  ``major`` / ``breaking`` / ``minor`` / ``enhancement`` 恒失效；
* 无 tag 时把基线设成 ``v1.0.0`` 再 ``patch += 1``，首发变成 ``v1.0.1``
  （QA B2）；
* push 失败被 ``|| echo`` 吞掉，tag 仍会指向旧 commit（QA B3）；
* tag 已存在时 ``git tag`` 直接失败（QA B4）。

本模块把**可测的决策逻辑**抽出来，覆盖 QA 点名的 R1–R5 与边界；GitHub
Actions 的 YAML 受 ``AGENTS.md`` §1 与 ``.github/CODEOWNERS`` 保护，开发
Agent 不修改，生产接线由维护者完成（见 ``docs/technical/RELEASE-VERSIONING.md``）。

设计要点：

* ``Version.parse`` 严格接受 ``vMAJOR.MINOR.PATCH`` / ``MAJOR.MINOR.PATCH``，
  ``v1.2``、``vabc``、``v1.2.3-rc1`` 一律 ``ValueError``，不静默降级；
* 无历史 tag（``None`` / 空串）直接返回 ``1.0.0`` 且**不 bump**，修掉 B2；
* 任一 major 信号（``major`` / ``breaking`` 标签、``BREAKING CHANGE`` 脚注、
  ``type!:` 头）优先于 minor 信号；标签与 commit message 是 OR 关系，
  ``major`` 标签不会被 ``fix:`` 消息降级；``feat!:`` 也不会被 ``minor`` 标签降级；
* ``commit_pull_requests_api_path`` 产出
  ``repos/{owner}/{repo}/commits/{sha}/pulls``（B1 的正确取数方式），
  供维护者替换 ``gh pr list --search``；
* ``ensure_tag_available`` 在打 tag 前做存在性检查（B4），冲突时抛
  ``TagAlreadyExistsError``，CLI 以退出码 1 结束；
* ``set_project_version`` 只在 ``[project]`` 段内替换 ``version``，不会误改
  ``[tool.poetry]`` 等其它段的同名字段；
* ``release_commit_message`` 不再拼 ``[skip ci]``：GitHub Actions 不识别该
  约定（B5），防递归依赖 job 级 ``startsWith(..., 'chore(release):')``。

CLI（供维护者接线，默认只计算、不写文件）::

    python -m finhub.ci.release_version \\
        --current "${LATEST_TAG}" \\
        --head-message "${HEAD_MSG}" \\
        --pr-json "${PR_JSON}" \\
        --existing-tag "${EXISTING_TAG}" \\
        --write

退出码：``0`` 成功；``1`` 非法版本/tag、tag 已存在、文件缺 ``[project]``
或 ``__version__``、IO 失败。``--dry-run`` 与不传 ``--write`` 都只打印
``NEXT_VER``，不落盘、不打 tag，用于 ``workflow_dispatch`` 人工验证。
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from collections.abc import Mapping
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Iterable, Sequence

#: 仓库首个正式版本；无历史 tag 时直接发布它，不再做一次 patch bump（QA B2）。
BASELINE_VERSION = "1.0.0"

#: Git tag 前缀；版本文件里不带前缀。
TAG_PREFIX = "v"

#: 发布提交前缀；workflow 的 job 级 ``if`` 与 :func:`is_release_commit` 共用。
RELEASE_COMMIT_PREFIX = "chore(release):"

#: 会被改写的版本文件（相对仓库根目录）。
PYPROJECT_PATH = Path("pyproject.toml")
PACKAGE_INIT_PATH = Path("src/finhub/__init__.py")

#: PR 标签 → bump 级别。标签大小写不敏感。
MAJOR_LABELS = frozenset({"major", "breaking"})
MINOR_LABELS = frozenset({"minor", "enhancement"})

_TAG_RE = re.compile(r"^v?(?P<major>\d+)\.(?P<minor>\d+)\.(?P<patch>\d+)$")
_TABLE_RE = re.compile(r"^\[(?P<name>[^\[\]]+)\]\s*(?:#.*)?$")
_CONVENTIONAL_HEADER_RE = re.compile(
    r"^(?P<type>[a-z][a-z0-9-]*)(?:\([^)\n]*\))?(?P<breaking>!)?:",
    re.MULTILINE,
)
_BREAKING_FOOTER_RE = re.compile(r"\bBREAKING[ -]CHANGE\b")
_PROJECT_VERSION_RE = re.compile(r'^(?P<lead>\s*version\s*=\s*)"[^"]*"')
_DUNDER_VERSION_RE = re.compile(r'(?m)^__version__\s*=\s*"[^"]*"')
_REPOSITORY_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
_COMMIT_SHA_RE = re.compile(r"^[0-9a-fA-F]{7,40}$")


class BumpKind(str, Enum):
    """SemVer 递增级别。"""

    MAJOR = "major"
    MINOR = "minor"
    PATCH = "patch"


class TagAlreadyExistsError(ValueError):
    """目标 tag 已存在；继续打 tag 会与已有发布冲突（QA B4）。"""


@dataclass(frozen=True, order=True)
class Version:
    """已解析的 ``MAJOR.MINOR.PATCH``。"""

    major: int
    minor: int
    patch: int

    def __post_init__(self) -> None:
        for field_name in ("major", "minor", "patch"):
            value = getattr(self, field_name)
            if not isinstance(value, int) or isinstance(value, bool) or value < 0:
                raise ValueError(f"{field_name} 必须是非负整数：{value!r}")

    def __str__(self) -> str:
        return f"{self.major}.{self.minor}.{self.patch}"

    @property
    def tag(self) -> str:
        """带 ``v`` 前缀的 Git tag 名。"""
        return f"{TAG_PREFIX}{self}"

    @classmethod
    def parse(cls, value: str) -> "Version":
        """解析版本号或 tag；非法输入明确报错，不猜测、不补零。"""
        text = "" if value is None else str(value).strip()
        match = _TAG_RE.match(text)
        if not match:
            raise ValueError(
                f"非法版本号/tag：{value!r}；期望 vMAJOR.MINOR.PATCH（如 v1.2.3）"
            )
        return cls(
            int(match.group("major")),
            int(match.group("minor")),
            int(match.group("patch")),
        )

    def bumped(self, kind: BumpKind) -> "Version":
        """按 SemVer 规则递增；低位清零。"""
        if kind is BumpKind.MAJOR:
            return Version(self.major + 1, 0, 0)
        if kind is BumpKind.MINOR:
            return Version(self.major, self.minor + 1, 0)
        return Version(self.major, self.minor, self.patch + 1)


@dataclass(frozen=True)
class PullRequest:
    """``gh api .../commits/<sha>/pulls`` 返回的最小字段集。"""

    number: int | None
    title: str
    labels: frozenset[str]


def _normalize_labels(labels: Iterable[str]) -> set[str]:
    return {str(label).strip().casefold() for label in labels if str(label).strip()}


def classify_bump(
    head_message: str = "",
    *,
    pr_title: str = "",
    pr_labels: Iterable[str] = (),
) -> BumpKind:
    """判定本次合并应触发 major / minor / patch。

    信号按 OR 合并，再按 **major > minor > patch** 取最高级：

    * major：``major`` / ``breaking`` 标签；正文任意位置的
      ``BREAKING CHANGE`` / ``BREAKING-CHANGE``；行首 ``type(scope)!:``；
    * minor：``minor`` / ``enhancement`` 标签；行首 ``feat:`` / ``feat(scope):``；
    * 其余（``fix:``、``docs:``、无前缀等）→ patch。

    ``^`` 使用 ``re.MULTILINE``：squash 提交的 body 里单独一行 ``feat: xxx``
    同样算 minor（保留旧内联实现的语义，QA 要求回归覆盖）。
    """
    labels = _normalize_labels(pr_labels)
    combined = f"{pr_title or ''}\n{head_message or ''}"

    major_signal = bool(labels & MAJOR_LABELS) or bool(
        _BREAKING_FOOTER_RE.search(combined)
    )
    minor_signal = bool(labels & MINOR_LABELS)
    for match in _CONVENTIONAL_HEADER_RE.finditer(combined):
        if match.group("breaking"):
            major_signal = True
        elif match.group("type") == "feat":
            minor_signal = True

    if major_signal:
        return BumpKind.MAJOR
    if minor_signal:
        return BumpKind.MINOR
    return BumpKind.PATCH


def compute_next_version(
    current_version: str | None,
    *,
    head_message: str = "",
    pr_title: str = "",
    pr_labels: Iterable[str] = (),
) -> str:
    """由当前版本与本次合并元数据计算下一个版本号（不含 ``v``）。

    ``current_version`` 为 ``None`` / 空串表示仓库尚无 tag：直接返回
    :data:`BASELINE_VERSION` 且不做 bump，避免首发变成 ``1.0.1``（QA B2/R1）。
    """
    if current_version is None or not str(current_version).strip():
        return BASELINE_VERSION

    current = Version.parse(str(current_version))
    kind = classify_bump(head_message, pr_title=pr_title, pr_labels=pr_labels)
    return str(current.bumped(kind))


def parse_pull_requests(raw: str) -> tuple[PullRequest, ...]:
    """解析 ``gh api`` 的 PR JSON。

    ``raw`` 可以是数组（``.../commits/<sha>/pulls``）或单个对象；空串、
    非法 JSON、错误信封一律返回空元组，让调用方退化为“只看 commit message”，
    不因 PR 元数据缺失让发布任务失败。单个元素字段类型不合法时跳过该元素。
    """
    if not raw or not str(raw).strip():
        return ()

    try:
        payload = json.loads(raw)
    except json.JSONDecodeError:
        return ()

    if isinstance(payload, dict):
        if not any(key in payload for key in ("number", "title", "labels")):
            return ()
        payload = [payload]
    if not isinstance(payload, list):
        return ()

    parsed: list[PullRequest] = []
    for item in payload:
        if not isinstance(item, dict):
            continue
        title = item.get("title")
        labels = _parse_label_items(item.get("labels"))
        number = item.get("number")
        if isinstance(number, bool) or not isinstance(number, int):
            number = None
        parsed.append(
            PullRequest(
                number=number,
                title=title if isinstance(title, str) else "",
                labels=labels,
            )
        )
    return tuple(parsed)


def _parse_label_items(value: object) -> frozenset[str]:
    """兼容 ``["major"]`` 与 ``[{"name": "major"}]`` 两种标签形态。"""
    if not isinstance(value, (list, tuple)):
        return frozenset()
    labels: set[str] = set()
    for item in value:
        if isinstance(item, str):
            name = item.strip()
        elif isinstance(item, Mapping):
            raw_name = item.get("name")
            name = raw_name.strip() if isinstance(raw_name, str) else ""
        else:
            continue
        if name:
            labels.add(name)
    return frozenset(labels)


def compute_next_version_from_json(
    current_version: str | None,
    head_message: str,
    raw: str,
    *,
    pr_title: str = "",
    pr_labels: Iterable[str] = (),
) -> str:
    """解析 PR JSON 后计算版本；多个关联 PR 的标签取并集，标题拼接。"""
    pull_requests = parse_pull_requests(raw)
    labels = set(_normalize_labels(pr_labels))
    titles: list[str] = [pr_title] if pr_title else []
    for pull_request in pull_requests:
        labels.update(_normalize_labels(pull_request.labels))
        if pull_request.title:
            titles.append(pull_request.title)
    return compute_next_version(
        current_version,
        head_message=head_message,
        pr_title="\n".join(titles),
        pr_labels=labels,
    )


def commit_pull_requests_api_path(repository: str, sha: str) -> str:
    """返回“按 commit 查关联 PR”的 REST 路径（QA B1 修复点）。

    ``gh pr list --search <sha>`` 走 GitHub 搜索语法，裸 SHA 不是合法 PR
    检索条件，实际返回空列表，导致 PR 标签恒失效；正确接口是
    ``GET /repos/{owner}/{repo}/commits/{sha}/pulls``，即::

        gh api "repos/${GITHUB_REPOSITORY}/commits/${HEAD_SHA}/pulls"
    """
    repo = repository or ""
    commit = sha or ""
    # 不做 strip：带前后空白的值极可能是模板/变量拼接错误，直接拒绝，
    # 避免把 ``"owner/repo\n"`` 静默修成合法值后拼进 API 路径。
    repo_parts = repo.split("/")
    if (
        not _REPOSITORY_RE.fullmatch(repo)
        or len(repo_parts) != 2
        or any(part in {".", ".."} for part in repo_parts)
    ):
        raise ValueError(f"非法仓库名：{repository!r}；期望 owner/repo")
    if not _COMMIT_SHA_RE.fullmatch(commit):
        raise ValueError(f"非法 commit SHA：{sha!r}；期望 7–40 位十六进制")
    return f"repos/{repo}/commits/{commit}/pulls"


def ensure_tag_available(tag: str, existing_tags: Iterable[str]) -> None:
    """打 tag 前做存在性检查（QA B4）。

    Raises:
        ValueError: ``tag`` 不是合法版本 tag。
        TagAlreadyExistsError: 同名 tag 已存在，继续发布会覆盖/冲突。
    """
    normalized = (tag or "").strip()
    if not normalized.startswith(TAG_PREFIX):
        normalized = f"{TAG_PREFIX}{normalized}"
    Version.parse(normalized)

    existing = {str(item).strip() for item in existing_tags if str(item).strip()}
    if normalized in existing:
        raise TagAlreadyExistsError(
            f"tag {normalized} 已存在；拒绝重复发布（检查上一轮 push 是否失败）"
        )


def is_release_commit(message: str | None) -> bool:
    """是否是本工作流生成的发布提交（防递归）。"""
    return (message or "").startswith(RELEASE_COMMIT_PREFIX)


def release_commit_message(version: str) -> str:
    """生成发布提交标题；不再附加 GitHub Actions 不识别的 ``[skip ci]``（B5）。"""
    return f"{RELEASE_COMMIT_PREFIX} bump version to {TAG_PREFIX}{Version.parse(version)}"


def set_project_version(pyproject_text: str, version: str) -> str:
    """只替换 ``[project]`` 段内的 ``version``，避免误改其它表。

    Raises:
        ValueError: 缺少 ``[project]`` 段、段内没有 ``version = "..."``，
            或 ``version`` 本身非法。
    """
    Version.parse(version)
    lines = pyproject_text.splitlines(keepends=True)
    bounds = _table_bounds(lines, "project")
    if bounds is None:
        raise ValueError("pyproject.toml 缺少 [project] 段")
    start, end = bounds

    for index in range(start + 1, end):
        if _PROJECT_VERSION_RE.match(lines[index]):
            lines[index] = _PROJECT_VERSION_RE.sub(
                lambda match: f'{match.group("lead")}"{version}"',
                lines[index],
                count=1,
            )
            return "".join(lines)
    raise ValueError('[project] 段缺少 version = "..."')


def set_package_version(init_text: str, version: str) -> str:
    """替换 ``src/finhub/__init__.py`` 的 ``__version__``。"""
    Version.parse(version)
    if not _DUNDER_VERSION_RE.search(init_text):
        raise ValueError('src/finhub/__init__.py 缺少 __version__ = "..."')
    return _DUNDER_VERSION_RE.sub(f'__version__ = "{version}"', init_text, count=1)


def update_version_files(
    version: str, root: str | os.PathLike[str] = "."
) -> tuple[Path, Path]:
    """把版本号写入 ``pyproject.toml`` 与包 ``__init__.py``。

    先算好两份新文本再落盘，避免第二个文件解析失败时留下半更新状态。
    """
    Version.parse(version)
    base = Path(root)
    pyproject_path = base / PYPROJECT_PATH
    init_path = base / PACKAGE_INIT_PATH

    pyproject_text = pyproject_path.read_text(encoding="utf-8")
    init_text = init_path.read_text(encoding="utf-8")
    new_pyproject = set_project_version(pyproject_text, version)
    new_init = set_package_version(init_text, version)

    pyproject_path.write_text(new_pyproject, encoding="utf-8")
    init_path.write_text(new_init, encoding="utf-8")
    return pyproject_path, init_path


def _table_bounds(lines: Sequence[str], name: str) -> tuple[int, int] | None:
    start = None
    for index, line in enumerate(lines):
        match = _TABLE_RE.match(line.strip())
        if match and match.group("name").strip() == name:
            start = index
            break
    if start is None:
        return None
    for index in range(start + 1, len(lines)):
        if _TABLE_RE.match(lines[index].strip()):
            return start, index
    return start, len(lines)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m finhub.ci.release_version",
        description="计算下一个 SemVer（默认只打印，不写文件、不打 tag）。",
    )
    parser.add_argument(
        "--current",
        default=None,
        help="当前最新 tag/版本；缺省读 LATEST_TAG，空值表示仓库尚无 tag",
    )
    parser.add_argument(
        "--head-message",
        default=None,
        help="本次合并的 commit message；缺省读 HEAD_MSG",
    )
    parser.add_argument(
        "--pr-json",
        default=None,
        help="gh api .../commits/<sha>/pulls 的 JSON；缺省读 PR_JSON",
    )
    parser.add_argument(
        "--pr-title", default="", help="无法取到 PR JSON 时手动指定的 PR 标题"
    )
    parser.add_argument(
        "--pr-label",
        action="append",
        default=[],
        help="无法取到 PR JSON 时手动指定的 PR 标签，可重复",
    )
    parser.add_argument(
        "--existing-tag",
        action="append",
        default=[],
        help="已存在的 tag，可重复；用于 B4 冲突检查",
    )
    parser.add_argument(
        "--root", default=".", help="仓库根目录（默认当前目录）"
    )
    parser.add_argument(
        "--write",
        action="store_true",
        help="把版本号写入 pyproject.toml 与 src/finhub/__init__.py",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="只打印版本号；即使同时传 --write 也不落盘",
    )
    parser.add_argument(
        "--github-output",
        default=None,
        help="追加 version=/tag= 到 $GITHUB_OUTPUT（Actions 输出）",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)

    current = args.current if args.current is not None else os.environ.get("LATEST_TAG", "")
    head_message = (
        args.head_message
        if args.head_message is not None
        else os.environ.get("HEAD_MSG", "")
    )
    pr_json = args.pr_json if args.pr_json is not None else os.environ.get("PR_JSON", "")

    try:
        next_version = compute_next_version_from_json(
            current,
            head_message,
            pr_json,
            pr_title=args.pr_title,
            pr_labels=args.pr_label,
        )
        tag = f"{TAG_PREFIX}{next_version}"
        ensure_tag_available(tag, args.existing_tag)

        if args.write and not args.dry_run:
            update_version_files(next_version, args.root)

        if args.github_output:
            with open(args.github_output, "a", encoding="utf-8") as handle:
                handle.write(f"version={next_version}\ntag={tag}\n")

        print(next_version)
    except (ValueError, OSError) as exc:
        print(f"[ERROR] {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":  # pragma: no cover - CLI 入口
    raise SystemExit(main())
