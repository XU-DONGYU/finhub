"""QA 要求：受保护路径边界严格，且 agent diff 只能触及冲突文件白名单。"""
from __future__ import annotations

import unicodedata

import pytest

from finhub.ci.conflict_resolution import (
    is_protected_path,
    normalize_repo_path,
    protected_paths,
    read_text_sources,
    validate_agent_diff,
    validate_resolution,
)


@pytest.mark.parametrize(
    "path",
    [
        ".github",
        ".github/",
        ".github/workflows/a.yml",
        ".github/CODEOWNERS",
        "AGENTS.md",
        ".GITHUB",
        "agents.md",
    ],
)
def test_protected_paths_are_rejected(path: str) -> None:
    assert is_protected_path(path) is True
    assert path in protected_paths([path])


@pytest.mark.parametrize(
    "path",
    [
        ".githubx",
        "foo/.github",
        "docs/.github/workflows/a.yml",
        "AGENTS.md.bak",
        "docs/AGENTS.md",
        "agents.md.bak",
        "src/AGENTS.md",
        "src/a.py",
    ],
)
def test_boundary_paths_are_not_protected(path: str) -> None:
    assert is_protected_path(path) is False


@pytest.mark.parametrize(
    "path",
    [
        "../.github/workflows/a.yml",
        "/etc/passwd",
        "C:/repo/.github/workflows/a.yml",
        ".github\\workflows\\a.yml",
        "src//a.py",
        "src/./a.py",
        "src/../a.py",
        " AGENTS.md",
        "AGENTS.md ",
        "a\x00b",
        "",
    ],
)
def test_invalid_paths_fail_closed(path: str) -> None:
    assert normalize_repo_path(path) is None
    assert is_protected_path(path) is True


def test_normalize_keeps_trailing_slash_directory_identity() -> None:
    assert normalize_repo_path(".github/") == ".github"
    assert normalize_repo_path("src/a.py") == "src/a.py"


def test_normalize_repo_path_uses_nfc() -> None:
    # QA P1-3：macOS 可能返回 NFD 字节序列；归一化后只保留一种表示。
    nfd = unicodedata.normalize("NFD", "café/x.py")
    assert nfd != "café/x.py"
    assert normalize_repo_path(nfd) == "café/x.py"
    nfd_protected = unicodedata.normalize("NFD", ".github/café.yml")
    assert normalize_repo_path(nfd_protected) == ".github/café.yml"
    assert is_protected_path(nfd_protected) is True


def test_ascii_protected_names_are_nfc_nfd_equivalent() -> None:
    for name in ("AGENTS.md", ".github", ".github/workflows/a.yml"):
        assert is_protected_path(unicodedata.normalize("NFC", name)) is True
        assert is_protected_path(unicodedata.normalize("NFD", name)) is True


def test_unicode_compatibility_characters_cannot_bypass_protection() -> None:
    # NFKC 折叠：全角 ``．ｇｉｔｈｕｂ`` / ``ＡＧＥＮＴＳ.md`` 仍是保护路径。
    fullwidth_dir = "\uff0e\uff47\uff49\uff54\uff48\uff55\uff42"
    fullwidth_file = "\uff21\uff27\uff25\uff2e\uff34\uff33.md"
    assert is_protected_path(fullwidth_dir) is True
    assert is_protected_path(fullwidth_file) is True
    assert is_protected_path(f"{fullwidth_dir}/workflows/a.yml") is True


def test_agent_diff_allows_only_conflict_whitelist() -> None:
    before = {"src/foo.py": "old", "src/other.py": "same"}
    after = {"src/foo.py": "new", "src/other.py": "same"}
    assert validate_agent_diff(before, after, allowed_paths=["src/foo.py"]) == ()


def test_agent_diff_rejects_protected_and_out_of_scope_changes() -> None:
    before = {
        "src/foo.py": "old",
        "src/other.py": "same",
        ".github/workflows/a.yml": "old",
        "AGENTS.md": "old",
    }
    after = {
        "src/foo.py": "new",
        "src/other.py": "changed",
        ".github/workflows/a.yml": "new",
        "AGENTS.md": "new",
    }
    issues = validate_agent_diff(before, after, allowed_paths=["src/foo.py"])
    by_code = {(issue.code, issue.path) for issue in issues}
    assert ("out-of-scope", "src/other.py") in by_code
    assert ("protected-path", ".github/workflows/a.yml") in by_code
    assert ("protected-path", "AGENTS.md") in by_code


def test_agent_diff_rejects_deletion_by_default() -> None:
    issues = validate_agent_diff(
        {"src/foo.py": "old"},
        {},
        allowed_paths=["src/foo.py"],
    )
    assert [(issue.code, issue.path) for issue in issues] == [
        ("file-deleted", "src/foo.py")
    ]


def test_validate_resolution_rejects_protected_path() -> None:
    sources = {"AGENTS.md": "changed", ".github/workflows/a.yml": "changed"}
    issues = validate_resolution(
        sources,
        changed_paths=sources,
        allowed_paths=sources,
    )
    assert {issue.code for issue in issues} == {"protected-path"}


def test_read_text_sources_skips_binary_and_path_traversal(tmp_path) -> None:
    (tmp_path / "ok.txt").write_text("ok\n", encoding="utf-8")
    (tmp_path / "bin.dat").write_bytes(b"a\x00b")
    outside = tmp_path.parent / "outside-secret.txt"
    outside.write_text("secret\n", encoding="utf-8")
    sources = read_text_sources(
        tmp_path,
        ["ok.txt", "bin.dat", "../outside-secret.txt"],
    )
    assert sources == {"ok.txt": "ok\n"}


def test_unicode_paths_are_nfc_normalized() -> None:
    """QA P1-3：NFC/NFD 不能造成保护路径判定漂移。"""
    nfd = unicodedata.normalize("NFD", "src/café.py")
    assert normalize_repo_path(nfd) == "src/café.py"
    assert is_protected_path(nfd) is False
    assert is_protected_path(unicodedata.normalize("NFD", "AGENTS.md")) is True


def test_nfd_cafe_not_protected() -> None:
    """QA P1-A：NFD 形式的普通路径不得被误判为受保护路径。"""
    nfd = unicodedata.normalize("NFD", "src/café.py")
    assert normalize_repo_path(nfd) == "src/café.py"
    assert is_protected_path(nfd) is False


def test_nfkc_fullwidth_solidus_and_casefold_are_protected() -> None:
    """全角路径分隔符与大小写变体在 NFKC + casefold 后仍受保护。"""
    fullwidth_workflow = (
        "\uff0e\uff47\uff49\uff54\uff48\uff55\uff42"  # ．ｇｉｔｈｕｂ
        "\uff0f\uff57\uff4f\uff52\uff4b\uff46\uff4c\uff4f\uff57\uff53"  # ／ｗｏｒｋｆｌｏｗｓ
        "\uff0f\uff41\uff0e\uff59\uff4d\uff4c"  # ／ａ．ｙｍｌ
    )
    lowercase_file = "\uff41\uff47\uff45\uff4e\uff54\uff53\uff0e\uff4d\uff44"
    assert is_protected_path(fullwidth_workflow) is True
    assert is_protected_path(lowercase_file) is True


@pytest.mark.parametrize(
    "path",
    [
        # ．ｇｉｔｈｕｂｘ -> .githubx
        "\uff0e\uff47\uff49\uff54\uff48\uff55\uff42x",
        # ＡＧＥＮＴＳ．ｍｄ．ｂａｋ -> AGENTS.md.bak
        "\uff21\uff27\uff25\uff2e\uff34\uff33\uff0e\uff4d\uff44"
        "\uff0e\uff42\uff41\uff4b",
    ],
)
def test_nfkc_compatibility_boundaries_stay_unprotected(path: str) -> None:
    """NFKC 后仍是 `.githubx` / `AGENTS.md.bak`，不得误判为受保护。"""
    assert is_protected_path(path) is False


def test_fullwidth_nested_agents_md_is_unprotected_by_path_hierarchy() -> None:
    """ｄｏｃｓ／ＡＧＥＮＴＳ．ｍｄ 不受保护的原因是「子目录」而非 NFKC 失败。

    NFKC 会正确折叠为 ``docs/AGENTS.md``；保护范围只含根目录 ``AGENTS.md``，
    因此这是路径层级边界（见 ``is_protected_path`` 文档），与 Unicode 归一化
    无关。单独成例，避免未来维护者误以为 NFKC 处理有 bug（QA B3）。
    """
    path = (
        "\uff44\uff4f\uff43\uff53\uff0f"
        "\uff21\uff27\uff25\uff2e\uff34\uff33\uff0e\uff4d\uff44"
    )
    assert unicodedata.normalize("NFKC", path) == "docs/AGENTS.md"
    assert is_protected_path("docs/AGENTS.md") is False
    assert is_protected_path(path) is False
