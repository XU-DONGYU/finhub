"""基于 AST 的模块化单体分层边界守卫。

静态扫描 ``src/finhub/`` 下全部 Python 源码（含函数内延迟导入与
``TYPE_CHECKING`` 分支），自动锁定分层 DAG 规则与叶子模块零内部依赖约束。
"""
from __future__ import annotations

import ast
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
FINHUB_ROOT = PROJECT_ROOT / "src" / "finhub"

FORBIDDEN_FOR_BACKTEST5M = frozenset(
    {"api", "services", "core", "sources", "parsing", "db", "web", "migration", "runtime"}
)
FORBIDDEN_EXTERNAL_FOR_CORE = frozenset(
    {"fastapi", "starlette", "requests", "httpx", "sqlite3"}
)
FORBIDDEN_INTERNAL_FOR_CORE = frozenset(
    {"api", "services", "sources", "parsing", "db", "migration", "runtime"}
)
CORE_BACKTEST5M_ALLOWLIST = frozenset({"core/backtest.py"})
FORBIDDEN_FOR_DB = frozenset(
    {"api", "services", "core", "sources", "parsing", "migration", "runtime"}
)
FORBIDDEN_FOR_PARSING = frozenset(
    {"api", "services", "sources", "db", "core", "migration", "runtime"}
)
FORBIDDEN_FOR_SERVICES = frozenset({"api", "migration"})
FORBIDDEN_FOR_ROUTERS = frozenset({"db", "core", "parsing", "sources", "migration"})
LEAF_NEUTRAL_MODULES = ("models.py", "units.py", "core/etf_meta.py")


def _parse_file(path: Path) -> ast.Module:
    return ast.parse(path.read_text(encoding="utf-8"), filename=str(path))


def _relpath(path: Path) -> str:
    return path.relative_to(FINHUB_ROOT).as_posix()


def _py_files(subdir: str | None = None) -> list[Path]:
    base = FINHUB_ROOT if subdir is None else FINHUB_ROOT / subdir
    return sorted(base.rglob("*.py"))


def _format_import(node: ast.Import | ast.ImportFrom) -> str:
    if isinstance(node, ast.Import):
        names = ", ".join(alias.name for alias in node.names)
        return f"import {names}"
    dots = "." * node.level
    module = node.module or ""
    names = ", ".join(alias.name for alias in node.names)
    return f"from {dots}{module} import {names}"


def _resolve_import_targets(
    rel: str, node: ast.Import | ast.ImportFrom
) -> list[str]:
    """把 import / 相对 import 展开为待检查的模块名列表。"""
    if isinstance(node, ast.Import):
        return [alias.name for alias in node.names]

    pkg_parts = rel.split("/")[:-1]
    if node.level > 0:
        up = node.level - 1
        if up > len(pkg_parts):
            dots = "." * node.level
            return [f"<relative-escape:{dots}{node.module or ''}>"]
        base_parts = pkg_parts[: len(pkg_parts) - up]
        mod_parts = ["finhub", *base_parts]
        if node.module:
            mod_parts.extend(node.module.split("."))
        module = ".".join(mod_parts)
    else:
        module = node.module or ""

    targets: list[str] = []
    if node.module is not None or node.level > 0:
        if module:
            targets.append(module)
    for alias in node.names:
        if alias.name == "*":
            continue
        targets.append(f"{module}.{alias.name}" if module else alias.name)
    return targets


def _iter_import_nodes(path: Path) -> list[ast.Import | ast.ImportFrom]:
    tree = _parse_file(path)
    return [
        node
        for node in ast.walk(tree)
        if isinstance(node, (ast.Import, ast.ImportFrom))
    ]


def _finhub_top_pkg(target: str) -> str | None:
    if target.startswith("finhub."):
        return target.split(".", 2)[1]
    return None


def _check_forbidden_internal(subdir: str, forbidden: frozenset[str]) -> list[str]:
    files = _py_files(subdir)
    assert files, f"未找到 {subdir}/ 下的 Python 文件"
    violations: list[str] = []
    for path in files:
        rel = _relpath(path)
        for node in _iter_import_nodes(path):
            matched: str | None = None
            for target in _resolve_import_targets(rel, node):
                top = _finhub_top_pkg(target)
                if top in forbidden:
                    matched = target
                    break
            if matched is not None:
                violations.append(
                    f"{rel}:{node.lineno}: {_format_import(node)} (resolved: {matched})"
                )
    return violations


def _assert_no_violations(rule: str, violations: list[str]) -> None:
    assert not violations, f"架构边界违规 [{rule}]：\n" + "\n".join(violations)


def test_backtest5m_is_fully_isolated():
    violations = _check_forbidden_internal("backtest5m", FORBIDDEN_FOR_BACKTEST5M)
    _assert_no_violations("backtest5m 隔离", violations)


def test_core_boundaries_and_single_direction_backtest5m():
    files = _py_files("core")
    assert files, "未找到 core/ 下的 Python 文件"
    violations: list[str] = []
    for path in files:
        rel = _relpath(path)
        for node in _iter_import_nodes(path):
            reason: str | None = None
            for target in _resolve_import_targets(rel, node):
                ext_top = target.split(".", 1)[0]
                if ext_top in FORBIDDEN_EXTERNAL_FOR_CORE:
                    reason = f"forbidden external '{target}'"
                    break
                top = _finhub_top_pkg(target)
                if top in FORBIDDEN_INTERNAL_FOR_CORE:
                    reason = f"forbidden internal '{target}'"
                    break
                if top == "backtest5m" and rel not in CORE_BACKTEST5M_ALLOWLIST:
                    reason = f"only core/backtest.py may import '{target}'"
                    break
            if reason is not None:
                violations.append(
                    f"{rel}:{node.lineno}: {_format_import(node)} ({reason})"
                )
    _assert_no_violations("core 纯计算边界", violations)


def test_db_boundaries():
    violations = _check_forbidden_internal("db", FORBIDDEN_FOR_DB)
    _assert_no_violations("db 下层边界", violations)


def test_parsing_boundaries():
    violations = _check_forbidden_internal("parsing", FORBIDDEN_FOR_PARSING)
    _assert_no_violations("parsing 纯解析边界", violations)


def test_services_boundaries():
    violations = _check_forbidden_internal("services", FORBIDDEN_FOR_SERVICES)
    _assert_no_violations("services 应用层边界", violations)


def test_api_routers_boundaries_and_no_direct_repos_access():
    files = _py_files("api/routers")
    assert files, "未找到 api/routers/ 下的 Python 文件"
    violations: list[str] = []
    for path in files:
        rel = _relpath(path)
        tree = _parse_file(path)
        for node in ast.walk(tree):
            if isinstance(node, (ast.Import, ast.ImportFrom)):
                reason: str | None = None
                for target in _resolve_import_targets(rel, node):
                    parts = target.split(".")
                    top = _finhub_top_pkg(target)
                    if top in FORBIDDEN_FOR_ROUTERS:
                        reason = f"forbidden internal '{target}'"
                        break
                    if parts[:3] == ["finhub", "api", "routers"]:
                        reason = f"router-to-router import '{target}'"
                        break
                if reason is not None:
                    violations.append(
                        f"{rel}:{node.lineno}: {_format_import(node)} ({reason})"
                    )
            elif (
                isinstance(node, ast.Attribute)
                and isinstance(node.value, ast.Name)
                and node.value.id == "repos"
            ):
                violations.append(
                    f"{rel}:{node.lineno}: direct access repos.{node.attr}"
                )
    _assert_no_violations("api/routers 边界与禁直连 repos", violations)


def test_utils_has_no_finhub_imports():
    files = _py_files("utils")
    assert files, "未找到 utils/ 下的 Python 文件"
    violations: list[str] = []
    for path in files:
        rel = _relpath(path)
        for node in _iter_import_nodes(path):
            matched: str | None = None
            if isinstance(node, ast.ImportFrom) and node.level > 0:
                matched = f"relative import level={node.level}"
            else:
                for target in _resolve_import_targets(rel, node):
                    if target == "finhub" or target.startswith("finhub."):
                        matched = target
                        break
            if matched is not None:
                violations.append(
                    f"{rel}:{node.lineno}: {_format_import(node)} (resolved: {matched})"
                )
    _assert_no_violations("utils 零 finhub 依赖", violations)


def test_leaf_neutral_modules_have_no_internal_finhub_imports():
    violations: list[str] = []
    for rel in LEAF_NEUTRAL_MODULES:
        path = FINHUB_ROOT / rel
        assert path.is_file(), f"叶子模块不存在：{rel}"
        for node in _iter_import_nodes(path):
            matched: str | None = None
            if isinstance(node, ast.ImportFrom) and node.level > 0:
                matched = f"relative import level={node.level}"
            else:
                for target in _resolve_import_targets(rel, node):
                    if target == "finhub" or target.startswith("finhub."):
                        matched = target
                        break
            if matched is not None:
                violations.append(
                    f"{rel}:{node.lineno}: {_format_import(node)} (resolved: {matched})"
                )
    _assert_no_violations("叶子中立模块零内部依赖", violations)
