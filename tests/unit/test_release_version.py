"""QA PR #69 回归：Auto SemVer 版本计算（R1–R5 + B1–B5 可测部分）。

对应 ``docs/technical/RELEASE-VERSIONING.md`` 的验收表：

* R1 无 tag 首发必须是 ``1.0.0``；
* R2 ``major`` 标签必须压过 ``fix:`` 提交信息；
* R5 ``feat(scope):`` → minor；
* B1 用 ``commits/<sha>/pulls`` 取 PR，而不是 ``gh pr list --search``；
* B3 push 失败必须失败（由 workflow 接线保证，本文件只测模块的退出码语义）；
* B4 tag 已存在必须拒绝；
* B5 发布提交不再拼 GitHub Actions 不识别的 ``[skip ci]``。

模块只依赖标准库，测试不访问网络、不调用 ``gh`` / ``git``。
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from finhub.ci.release_version import (
    BASELINE_VERSION,
    BumpKind,
    PullRequest,
    TagAlreadyExistsError,
    Version,
    classify_bump,
    commit_pull_requests_api_path,
    compute_next_version,
    compute_next_version_from_json,
    ensure_tag_available,
    is_release_commit,
    main,
    parse_pull_requests,
    release_commit_message,
    set_package_version,
    set_project_version,
)

INIT_TEMPLATE = '"""finhub。"""\n__version__ = "{version}"\n'
PYPROJECT_TEMPLATE = """[build-system]
requires = ["setuptools>=68"]

[project]
name = "finhub"
version = "{version}"
requires-python = ">=3.11"

[tool.poetry]
version = "9.9.9"
"""


def _write_repo(tmp_path: Path, version: str = "1.0.0") -> Path:
    (tmp_path / "src" / "finhub").mkdir(parents=True)
    (tmp_path / "pyproject.toml").write_text(
        PYPROJECT_TEMPLATE.format(version=version), encoding="utf-8"
    )
    (tmp_path / "src" / "finhub" / "__init__.py").write_text(
        INIT_TEMPLATE.format(version=version), encoding="utf-8"
    )
    return tmp_path


# ---------------------------------------------------------------------------
# R1：首次发布基线
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("message", "labels"),
    [
        ("", []),
        ("fix: typo", []),
        ("docs: readme", []),
        ("feat: new page", []),
        ("feat!: breaking", []),
        ("fix: x", ["major"]),
        ("feat: x", ["minor"]),
    ],
)
def test_no_history_baseline_is_1_0_0(message: str, labels: list[str]) -> None:
    """R1：无 tag 时直接发布 1.0.0，不能先 bump 成 1.0.1。"""
    assert compute_next_version(None, head_message=message, pr_labels=labels) == "1.0.0"
    assert compute_next_version("", head_message=message, pr_labels=labels) == "1.0.0"
    assert compute_next_version("   ", head_message=message) == "1.0.0"
    assert BASELINE_VERSION == "1.0.0"


# ---------------------------------------------------------------------------
# R2 / R5：标签与 Conventional Commits
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("current", "message", "pr_title", "labels", "expected"),
    [
        # patch：修复/文档/CI/运维/测试/无前缀
        ("v1.2.3", "fix: crash", "", [], "1.2.4"),
        ("v1.2.3", "docs: readme", "", [], "1.2.4"),
        ("v1.2.3", "ci: tune", "", [], "1.2.4"),
        ("v1.2.3", "ops: rotate", "", [], "1.2.4"),
        ("v1.2.3", "test: add", "", [], "1.2.4"),
        ("v1.2.3", "refactor: split", "", [], "1.2.4"),
        ("v1.2.3", "update deps", "", [], "1.2.4"),
        # minor
        ("v1.2.3", "feat: add", "", [], "1.3.0"),
        ("v1.2.3", "feat(api): add", "", [], "1.3.0"),
        ("v1.2.3", "fix: x", "", ["minor"], "1.3.0"),
        ("v1.2.3", "fix: x", "", ["enhancement"], "1.3.0"),
        ("v1.2.3", "fix: x", "feat: from title", [], "1.3.0"),
        # major
        ("v1.2.3", "feat!: remove", "", [], "2.0.0"),
        ("v1.2.3", "feat(core)!: remove", "", [], "2.0.0"),
        ("v1.2.3", "fix: x\n\nBREAKING CHANGE: api removed", "", [], "2.0.0"),
        ("v1.2.3", "fix: x\n\nBREAKING-CHANGE: api removed", "", [], "2.0.0"),
        ("v1.2.3", "fix: x", "", ["major"], "2.0.0"),
        ("v1.2.3", "fix: x", "", ["breaking"], "2.0.0"),
        ("v1.2.3", "fix: x", "", ["MAJOR"], "2.0.0"),
        # R2：PR 标签优先于 fix 提交信息，标签不会被降级
        ("v1.2.3", "fix: x", "fix: y", ["major"], "2.0.0"),
        ("v1.2.3", "feat!: x", "", ["minor"], "2.0.0"),
        ("v1.2.3", "fix: x", "", ["major", "minor"], "2.0.0"),
        # 无 v 前缀的当前版本同样接受
        ("1.2.3", "feat: x", "", [], "1.3.0"),
    ],
)
def test_compute_next_version_table(
    current: str,
    message: str,
    pr_title: str,
    labels: list[str],
    expected: str,
) -> None:
    assert (
        compute_next_version(
            current,
            head_message=message,
            pr_title=pr_title,
            pr_labels=labels,
        )
        == expected
    )


@pytest.mark.parametrize(
    ("message", "expected"),
    [
        ("fix: x\n\nfeat: y", BumpKind.MINOR),
        ("fix: x\nfeat(scope): y", BumpKind.MINOR),
        ("docs: mention feat: inline only", BumpKind.PATCH),
        ("", BumpKind.PATCH),
    ],
)
def test_classify_bump_multiline_headers(message: str, expected: BumpKind) -> None:
    """``^`` + ``re.MULTILINE``：body 行首的 feat 也算 minor。"""
    assert classify_bump(message) is expected


def test_label_wins_over_commit_message() -> None:
    """QA R2：``major`` 标签 + ``fix:`` 提交必须出 major。"""
    assert classify_bump("fix: typo", pr_labels=["major"]) is BumpKind.MAJOR
    assert classify_bump("fix: typo", pr_labels=["minor"]) is BumpKind.MINOR


# ---------------------------------------------------------------------------
# 版本解析与 bump
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("value", ["v1.2", "vabc", "1.2", "v1.2.3-rc1", "latest", ""])
def test_invalid_tag_raises_explicit_error(value: str) -> None:
    with pytest.raises(ValueError):
        Version.parse(value)


def test_version_parse_and_bump_resets_lower_fields() -> None:
    current = Version.parse("v1.2.3")
    assert str(current) == "1.2.3"
    assert current.tag == "v1.2.3"
    assert current.bumped(BumpKind.MAJOR) == Version(2, 0, 0)
    assert current.bumped(BumpKind.MINOR) == Version(1, 3, 0)
    assert current.bumped(BumpKind.PATCH) == Version(1, 2, 4)
    assert Version.parse(" 2.0.0 ") == Version(2, 0, 0)


def test_invalid_current_version_does_not_silently_default() -> None:
    with pytest.raises(ValueError):
        compute_next_version("v1.2", head_message="feat: x")


# ---------------------------------------------------------------------------
# B1：PR 元数据
# ---------------------------------------------------------------------------
def test_commit_pull_requests_api_path() -> None:
    assert (
        commit_pull_requests_api_path("XU-DONGYU/finhub", "72ba7f0")
        == "repos/XU-DONGYU/finhub/commits/72ba7f0/pulls"
    )
    assert commit_pull_requests_api_path(
        "owner/repo", "a" * 40
    ) == f"repos/owner/repo/commits/{'a' * 40}/pulls"


@pytest.mark.parametrize(
    ("repository", "sha"),
    [
        ("finhub", "72ba7f0"),
        ("a/b/c", "72ba7f0"),
        ("", "72ba7f0"),
        ("../x", "72ba7f0"),
        ("owner/repo", "abc"),
        ("owner/repo", "not-a-sha"),
        ("owner/repo", "72ba7f0\n"),
    ],
)
def test_commit_pull_requests_api_path_rejects_bad_input(
    repository: str, sha: str
) -> None:
    with pytest.raises(ValueError):
        commit_pull_requests_api_path(repository, sha)


def test_parse_pull_requests_accepts_list_and_single_object() -> None:
    raw = json.dumps(
        [
            {
                "number": 69,
                "title": "feat: x",
                "labels": [{"name": "major"}, "minor"],
            }
        ]
    )
    parsed = parse_pull_requests(raw)
    assert parsed == (
        PullRequest(
            number=69,
            title="feat: x",
            labels=frozenset({"major", "minor"}),
        ),
    )
    assert parse_pull_requests(json.dumps({"number": 1, "labels": ["minor"]}))[0].title == ""


@pytest.mark.parametrize(
    "raw",
    ["", "not-json", "{}", '{"message": "Not Found"}', "42", "null"],
)
def test_parse_pull_requests_tolerates_missing_or_bad_metadata(raw: str) -> None:
    assert parse_pull_requests(raw) == ()


def test_compute_next_version_from_json_uses_major_label() -> None:
    """QA R2 的 B1 修复路径：从 commits/<sha>/pulls 拿到 major 标签。"""
    raw = json.dumps(
        [{"number": 69, "title": "fix: y", "labels": [{"name": "major"}]}]
    )
    assert (
        compute_next_version_from_json("v1.2.3", "fix: x", raw) == "2.0.0"
    )


def test_compute_next_version_from_json_unions_labels_of_all_prs() -> None:
    raw = json.dumps(
        [
            {"number": 1, "title": "fix: a", "labels": []},
            {"number": 2, "title": "fix: b", "labels": [{"name": "minor"}]},
        ]
    )
    assert compute_next_version_from_json("v1.2.3", "", raw) == "1.3.0"


def test_compute_next_version_from_json_falls_back_to_message() -> None:
    assert (
        compute_next_version_from_json("v1.2.3", "feat: x", "not-json") == "1.3.0"
    )


# ---------------------------------------------------------------------------
# B4：tag 冲突
# ---------------------------------------------------------------------------
def test_ensure_tag_available_allows_absent_tag() -> None:
    ensure_tag_available("v1.2.4", ["v1.2.3", "v1.0.0"])
    ensure_tag_available("1.2.4", [])


def test_ensure_tag_available_rejects_existing_tag() -> None:
    with pytest.raises(TagAlreadyExistsError):
        ensure_tag_available("v1.2.3", ["v1.2.3", "v1.2.2"])
    with pytest.raises(ValueError):
        ensure_tag_available("v1.2", ["v1.2.3"])


# ---------------------------------------------------------------------------
# 版本文件改写
# ---------------------------------------------------------------------------
def test_set_project_version_only_touches_project_table() -> None:
    text = PYPROJECT_TEMPLATE.format(version="1.0.0")
    updated = set_project_version(text, "2.0.0")
    assert '[project]\nname = "finhub"\nversion = "2.0.0"' in updated
    assert '[tool.poetry]\nversion = "9.9.9"' in updated
    assert updated.count('version = "2.0.0"') == 1


def test_set_project_version_ignores_version_in_earlier_tables() -> None:
    """QA 建议 3：``^version`` 不能误匹配 ``[tool.poetry]`` 等其它段。"""
    text = (
        '[tool.poetry]\n'
        'name = "finhub"\n'
        'version = "9.9.9"\n'
        '\n'
        '[project]\n'
        'name = "finhub"\n'
        'version = "1.0.0"\n'
    )
    updated = set_project_version(text, "2.0.0")
    assert 'version = "9.9.9"' in updated
    assert '[project]\nname = "finhub"\nversion = "2.0.0"' in updated


def test_set_project_version_requires_project_table_and_key() -> None:
    with pytest.raises(ValueError):
        set_project_version('[tool.poetry]\nversion = "1.0.0"\n', "2.0.0")
    with pytest.raises(ValueError):
        set_project_version('[project]\nname = "x"\n', "2.0.0")
    with pytest.raises(ValueError):
        set_project_version(PYPROJECT_TEMPLATE.format(version="1.0.0"), "v1.2")


def test_set_package_version_updates_dunder_version() -> None:
    updated = set_package_version(INIT_TEMPLATE.format(version="1.0.0"), "2.0.0")
    assert '__version__ = "2.0.0"' in updated
    with pytest.raises(ValueError):
        set_package_version('"""x"""\n', "2.0.0")


# ---------------------------------------------------------------------------
# B5：发布提交
# ---------------------------------------------------------------------------
def test_release_commit_message_has_no_skip_ci() -> None:
    message = release_commit_message("1.2.3")
    assert message == "chore(release): bump version to v1.2.3"
    assert "[skip ci]" not in message
    assert is_release_commit(message)
    assert not is_release_commit("feat: x")
    assert not is_release_commit(None)


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------
def test_cli_default_only_prints_and_does_not_write(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = _write_repo(tmp_path)
    assert (
        main(
            [
                "--current",
                "v1.2.3",
                "--head-message",
                "feat: x",
                "--root",
                str(repo),
            ]
        )
        == 0
    )
    assert capsys.readouterr().out.strip() == "1.3.0"
    assert 'version = "1.0.0"' in (repo / "pyproject.toml").read_text(encoding="utf-8")


def test_cli_write_updates_both_version_files(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = _write_repo(tmp_path)
    assert (
        main(
            [
                "--current=v1.2.3",
                "--head-message=fix: x",
                "--root",
                str(repo),
                "--write",
            ]
        )
        == 0
    )
    assert capsys.readouterr().out.strip() == "1.2.4"
    assert 'version = "1.2.4"' in (repo / "pyproject.toml").read_text(encoding="utf-8")
    assert '__version__ = "1.2.4"' in (
        repo / "src" / "finhub" / "__init__.py"
    ).read_text(encoding="utf-8")


def test_cli_first_release_writes_baseline_not_patch(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """R1 的 CLI 路径：无 LATEST_TAG 时首发写 1.0.0，不是 1.0.1。"""
    repo = _write_repo(tmp_path)
    monkeypatch.delenv("LATEST_TAG", raising=False)
    assert (
        main(
            [
                "--head-message",
                "feat: x",
                "--root",
                str(repo),
                "--write",
            ]
        )
        == 0
    )
    assert capsys.readouterr().out.strip() == "1.0.0"
    assert 'version = "1.0.0"' in (repo / "pyproject.toml").read_text(encoding="utf-8")


def test_cli_dry_run_overrides_write(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = _write_repo(tmp_path)
    assert (
        main(
            [
                "--current",
                "v1.2.3",
                "--head-message",
                "feat!: x",
                "--root",
                str(repo),
                "--write",
                "--dry-run",
            ]
        )
        == 0
    )
    assert capsys.readouterr().out.strip() == "2.0.0"
    assert 'version = "1.0.0"' in (repo / "pyproject.toml").read_text(encoding="utf-8")


def test_cli_existing_tag_returns_1_without_writing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = _write_repo(tmp_path)
    assert (
        main(
            [
                "--current",
                "v1.2.3",
                "--head-message",
                "fix: x",
                "--root",
                str(repo),
                "--write",
                "--existing-tag",
                "v1.2.4",
            ]
        )
        == 1
    )
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "已存在" in captured.err
    assert 'version = "1.0.0"' in (repo / "pyproject.toml").read_text(encoding="utf-8")


def test_cli_invalid_current_version_returns_1(
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert main(["--current", "v1.2", "--head-message", "feat: x"]) == 1
    assert "非法版本号" in capsys.readouterr().err


def test_cli_reads_actions_env_and_writes_github_output(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = _write_repo(tmp_path)
    output = tmp_path / "github_output"
    monkeypatch.setenv("LATEST_TAG", "v1.2.3")
    monkeypatch.setenv("HEAD_MSG", "fix: x")
    monkeypatch.setenv(
        "PR_JSON",
        json.dumps([{"number": 69, "labels": [{"name": "major"}]}]),
    )
    assert main(["--root", str(repo), "--github-output", str(output)]) == 0
    assert capsys.readouterr().out.strip() == "2.0.0"
    assert output.read_text(encoding="utf-8") == "version=2.0.0\ntag=v2.0.0\n"


def test_cli_write_failure_leaves_both_files_untouched(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = _write_repo(tmp_path)
    (repo / "src" / "finhub" / "__init__.py").write_text(
        '"""no dunder version"""\n', encoding="utf-8"
    )
    assert (
        main(
            [
                "--current",
                "v1.2.3",
                "--head-message",
                "feat: x",
                "--root",
                str(repo),
                "--write",
            ]
        )
        == 1
    )
    assert "version = \"1.0.0\"" in (repo / "pyproject.toml").read_text(encoding="utf-8")
    assert "缺少" in capsys.readouterr().err
