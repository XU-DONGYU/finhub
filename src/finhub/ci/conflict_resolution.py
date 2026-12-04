"""Dev 冲突解决的可测核心（供 ``agent-dev-conflict`` 工作流接线）。

生产工作流 ``.github/workflows/agent-dev-conflict.yml`` 受
``.github/CODEOWNERS`` 与仓库宪法保护，开发 Agent **不修改** 它。本模块把
工作流里原先不可单测的 shell 逻辑抽成纯函数/可注入编排，覆盖 PR #68 QA
审查提出的 7 类问题：

1. PR 关联 Issue：由 PR 正文的 ``Closes #N`` 与 ``validate_pr_number`` 共同
   约束；本模块不伪造 Issue。
2. 解决结果校验：冲突标记、Python 语法、调用参数数量回退与函数签名不匹配。
3. 熔断计数：使用 ``dev-conflict-round-N`` label 持久化，不依赖 PR 评论。
4. ``--force-with-lease`` 失败：结构化分类并回写人类可读评论，不静默退出。
5. dsh 供应链：锁定精确版本，并在 agent 执行前后做路径白名单校验。
6. 受保护路径：``.github`` / ``.github/`` / ``AGENTS.md`` 边界严格匹配，
   路径规范化失败时 fail-closed。
7. 触发与输入：``workflow_dispatch`` 或 main push，排除 bot；``pr_number``
   只接受纯数字。

模块只依赖 Python 标准库，属于工程基建，不在
``api -> services -> core -> parsing/sources -> db`` 运行时依赖链上。

**接线状态**：上述能力目前只在本模块与 ``tests/ci/`` 中生效；生产 workflow
仍需维护者接线，步骤见 ``docs/technical/ARCHITECTURE.md`` §12.7。
"""
from __future__ import annotations

import ast
import os
import re
import subprocess
import sys
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterable, Mapping, Sequence

from .rework_push import is_valid_head_ref

#: 成功/普通冲突处理评论的稳定 marker（兼容既有工作流）。
CONFLICT_COMMENT_MARKER = "<!-- [DEV-CONFLICT] -->"
#: ``--force-with-lease`` 失败评论 marker。
PUSH_COMMENT_MARKER = "<!-- [DEV-CONFLICT-PUSH] -->"
#: 熔断转人工评论 marker。
CIRCUIT_COMMENT_MARKER = "<!-- [DEV-CONFLICT-CIRCUIT] -->"

#: 轮次 label 前缀；label 比评论更难被误删，作为熔断唯一计数来源。
ROUND_LABEL_PREFIX = "dev-conflict-round-"
HUMAN_DECISION_LABEL = "needs-human-decision"
DEFAULT_MAX_CONFLICT_ROUNDS = 2

#: dsh 精确版本，禁止 ``@latest``。npm 当前 ``latest`` 亦指向该 RC。
#:
#: ``0.2.2-rc.5`` 是内部测试用的预发布版本（RC）：发布到 npm 后虽然不可变，
#: 但仍可能被上游撤回或由 stable 取代。生产接线前必须复核 stable 并升级到
#: 已确认稳定的版本，同时更新本常量、ARCHITECTURE §12.5 与测试。
DEFAULT_DSH_VERSION = "0.2.2-rc.5"
DSH_PACKAGE = "@deepseek-ai/dsh"

#: 只读保护路径；比较前做 Unicode NFKC 归一化 + 大小写折叠，避免
#: 兼容字符（全角）与大小写不敏感文件系统绕过。
_PROTECTED_DIR = ".github"
_PROTECTED_FILE = "AGENTS.md"

#: Git 冲突标记；``|||||||`` 是 diff3 的 base 标记。
_CONFLICT_MARKER_RE = re.compile(r"^(<{7,}|={7,}|>{7,}|\|{7,})(?:[ \t].*)?$")
_PR_NUMBER_RE = re.compile(r"^[1-9][0-9]{0,9}$")
_DSH_VERSION_RE = re.compile(
    r"^[0-9]+\.[0-9]+\.[0-9]+(?:-[0-9A-Za-z.-]+)?(?:\+[0-9A-Za-z.-]+)?$"
)
_DRIVE_RE = re.compile(r"^[A-Za-z]:")
_NPM_PACKAGE_RE = re.compile(r"^@?[A-Za-z0-9._-]+/[A-Za-z0-9._-]+$")

Runner = Callable[..., subprocess.CompletedProcess[str]]
Commenter = Callable[[str, str], int]
LabelWriter = Callable[[str], int]
LabelRemover = Callable[[str], int]
Output = Callable[[str], None]


@dataclass(frozen=True)
class ResolutionIssue:
    """一条可定位的解决结果问题；``line=0`` 表示文件级/路径级问题。"""

    code: str
    path: str
    detail: str
    line: int = 0

    def __str__(self) -> str:
        location = f"{self.path}:{self.line}" if self.line else self.path
        return f"[{self.code}] {location}: {self.detail}"


@dataclass(frozen=True)
class CallArityIssue(ResolutionIssue):
    """调用参数数量问题。

    ``detail`` 仍是给人看的中文文案；下面三个字段是稳定的结构化口径，供
    调用方/测试做程序化断言，避免把测试绑在文案措辞上（QA B5）。

    - ``max_positional``：该签名最多接受的位置参数个数；``*args`` 签名为
      ``None``（不设上限）。
    - ``actual_positional``：调用点实际传入的位置参数个数（``*args`` 展开的
      调用不会产生本类问题）。
    - ``missing_arguments``：缺失的必需参数名（按字母序）；参数过多时为空元组。
    """

    max_positional: int | None = None
    actual_positional: int = 0
    missing_arguments: tuple[str, ...] = ()


class ResolutionRejected(RuntimeError):
    """解决结果未通过校验；``issues`` 供 CLI/测试逐条断言。"""

    def __init__(self, issues: Sequence[ResolutionIssue]) -> None:
        self.issues = tuple(issues)
        preview = "\n".join(str(issue) for issue in self.issues[:20])
        super().__init__(f"冲突解决结果被拒绝（{len(self.issues)} 项）：\n{preview}")


class CircuitBreakerError(RuntimeError):
    """熔断轮次无法持久化；必须 fail-closed，不能继续自动解决。"""


# ---------------------------------------------------------------------------
# 路径与受保护文件
# ---------------------------------------------------------------------------
def normalize_repo_path(path: object) -> str | None:
    """规范化仓库相对路径；非法/可疑路径返回 ``None``（调用方 fail-closed）。

    拒绝绝对路径、盘符、反斜杠、``.``/``..``/空组件、NUL/换行以及首尾空白。
    Git 输出的路径一律使用 ``/``；对反斜杠 fail-closed 可避免 Windows 与
    类 Unix 语义差异造成的白名单绕过。末尾 ``/``（如 ``.github/``）会被
    去掉，便于把目录本身也纳入保护。

    返回值统一做 Unicode **NFC** 归一化：macOS 等文件系统可能返回 NFD
    字节序列，NFC 化后同一路径只有一种表示，避免同一路径被当成两个白名单项。
    """
    if not isinstance(path, str):
        return None
    raw = unicodedata.normalize("NFC", path)
    if not raw or raw != raw.strip():
        return None
    if any(ch in raw for ch in ("\x00", "\n", "\r", "\\")):
        return None
    if raw.startswith("/") or _DRIVE_RE.match(raw):
        return None
    if raw.endswith("/"):
        raw = raw.rstrip("/")
        if not raw:
            return None
    parts = raw.split("/")
    if any(part in ("", ".", "..") for part in parts):
        return None
    return "/".join(parts)


def is_protected_path(path: object) -> bool:
    """``.github``、``.github/...`` 与根目录 ``AGENTS.md`` 受保护。

    边界严格：``.githubx``、``foo/.github``、``AGENTS.md.bak``、
    ``docs/AGENTS.md`` 均**不**受保护；非法路径按受保护处理（fail-closed）。

    ``normalize_repo_path`` 先做 NFC；这里再用 **NFKC** 折叠做保护判定，
    使全角 ``．ｇｉｔｈｕｂ`` 等兼容字符无法伪装成普通路径绕过保护。
    返回值仍是 NFC 后的原始路径，不改变调用方的路径语义。
    """
    normalized = normalize_repo_path(path)
    if normalized is None:
        return True
    folded = unicodedata.normalize("NFKC", normalized).casefold()
    return (
        folded == _PROTECTED_DIR
        or folded.startswith(_PROTECTED_DIR + "/")
        or folded == _PROTECTED_FILE.casefold()
    )


def protected_paths(paths: Iterable[object]) -> tuple[str, ...]:
    """返回输入中所有受保护（或不可规范化）的原始路径。"""
    return tuple(str(path) for path in paths if is_protected_path(path))


# ---------------------------------------------------------------------------
# 冲突标记 / 语法 / 调用契约
# ---------------------------------------------------------------------------
def find_conflict_markers(path: str, text: str) -> tuple[ResolutionIssue, ...]:
    """逐行查找 Git 冲突标记，返回带行号的 issue。"""
    issues: list[ResolutionIssue] = []
    for lineno, raw_line in enumerate(text.splitlines(), start=1):
        line = raw_line.rstrip("\r")
        match = _CONFLICT_MARKER_RE.match(line)
        if not match:
            continue
        marker = match.group(1)[:7]
        issues.append(
            ResolutionIssue(
                code="conflict-marker",
                path=path,
                detail=f"残留冲突标记 {marker}（第 {lineno} 行）",
                line=lineno,
            )
        )
    return tuple(issues)


@dataclass(frozen=True)
class _Signature:
    name: str
    positional: tuple[str, ...]
    required: frozenset[str]
    max_positional: int | None
    has_vararg: bool
    has_kwarg: bool


def _is_staticmethod(node: ast.FunctionDef | ast.AsyncFunctionDef) -> bool:
    """识别 ``@staticmethod``（含 ``@builtins.staticmethod``）装饰器。"""
    for decorator in node.decorator_list:
        target = decorator.func if isinstance(decorator, ast.Call) else decorator
        if isinstance(target, ast.Name) and target.id == "staticmethod":
            return True
        if isinstance(target, ast.Attribute) and target.attr == "staticmethod":
            return True
    return False


def _signature_from_node(
    node: ast.FunctionDef | ast.AsyncFunctionDef,
    *,
    is_method: bool,
) -> _Signature | None:
    args = node.args
    positional_nodes = list(args.posonlyargs) + list(args.args)
    if is_method:
        if _is_staticmethod(node):
            # staticmethod 没有隐式 self/cls，按普通函数签名检查参数数量；
            # 整体跳过会漏报 ``A.bar(1, 2)``（QA P1-1 / P0-B）。
            pass
        elif positional_nodes and positional_nodes[0].arg in ("self", "cls"):
            positional_nodes = positional_nodes[1:]
        else:
            # 无法判定隐式首参（例如非常规命名的 classmethod）：跳过以免误报。
            return None
    defaults = list(args.defaults)
    required_positional = positional_nodes[: len(positional_nodes) - len(defaults)]
    kwonly_required = [
        arg.arg
        for arg, default in zip(args.kwonlyargs, args.kw_defaults)
        if default is None
    ]
    positional = tuple(arg.arg for arg in positional_nodes)
    return _Signature(
        name=node.name,
        positional=positional,
        required=frozenset(
            [arg.arg for arg in required_positional] + kwonly_required
        ),
        max_positional=None if args.vararg else len(positional),
        has_vararg=args.vararg is not None,
        has_kwarg=args.kwarg is not None,
    )


def _collect_signatures(
    tree: ast.AST,
) -> tuple[dict[str, list[_Signature]], dict[str, list[_Signature]]]:
    parents: dict[ast.AST, ast.AST] = {}
    for parent in ast.walk(tree):
        for child in ast.iter_child_nodes(parent):
            parents[child] = parent

    top_level: dict[str, list[_Signature]] = {}
    methods: dict[str, list[_Signature]] = {}
    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        is_method = isinstance(parents.get(node), ast.ClassDef)
        signature = _signature_from_node(node, is_method=is_method)
        if signature is None:
            continue
        bucket = methods if is_method else top_level
        bucket.setdefault(signature.name, []).append(signature)
    return top_level, methods


def _call_name(node: ast.Call) -> tuple[str, bool] | None:
    """返回 ``(name, is_method_call)``；其它调用形态返回 ``None``。"""
    if isinstance(node.func, ast.Name):
        return node.func.id, False
    if isinstance(node.func, ast.Attribute):
        return node.func.attr, True
    return None


def _call_is_dynamic(node: ast.Call) -> bool:
    return any(isinstance(arg, ast.Starred) for arg in node.args) or any(
        keyword.arg is None for keyword in node.keywords
    )


def _arity_issue(
    node: ast.Call,
    name: str,
    signatures: Sequence[_Signature],
    *,
    path: str,
) -> CallArityIssue | None:
    if node.args and any(isinstance(arg, ast.Starred) for arg in node.args):
        return None
    keyword_names = {
        keyword.arg for keyword in node.keywords if keyword.arg is not None
    }
    arg_count = len(node.args)
    failures: list[tuple[str, int | None, tuple[str, ...]]] = []
    for signature in signatures:
        max_positional = (
            None if signature.has_vararg else len(signature.positional)
        )
        if arg_count > len(signature.positional) and not signature.has_vararg:
            failures.append(
                (
                    f"调用 {name} 最多接受 {len(signature.positional)} 个位置参数，"
                    f"实际传入 {arg_count} 个",
                    max_positional,
                    (),
                )
            )
            continue
        # ``**kwargs`` 只能提供关键字参数，且运行期键集合不可静态得知；
        # 不能据此放行缺失的必需参数（QA P0-A，fail-closed）。
        covered = set(signature.positional[:arg_count]) | keyword_names
        missing = signature.required - covered
        if not missing:
            # 同名多签名（overload/多个 def）语义：任一签名兼容即放行。
            # 不能收集“某个签名失败”就报错，否则 ``foo(a)`` 与 ``foo(a, b)``
            # 并存时合法的 ``foo(1)`` 会被误报。
            return None
        missing_arguments = tuple(sorted(missing))
        failures.append(
            (
                f"调用 {name} 缺少必需参数 {', '.join(missing_arguments)}"
                f"（实际传入 {arg_count} 个位置参数）",
                max_positional,
                missing_arguments,
            )
        )
    if not failures:
        return None
    detail, max_positional, missing_arguments = failures[0]
    return CallArityIssue(
        code="call-arity",
        path=path,
        detail=detail,
        line=getattr(node, "lineno", 0),
        max_positional=max_positional,
        actual_positional=arg_count,
        missing_arguments=missing_arguments,
    )


def find_call_arity_issues(
    sources: Mapping[str, str],
    *,
    report_paths: Iterable[str] | None = None,
) -> tuple[ResolutionIssue, ...]:
    """在给定源码集合内做保守的函数签名/调用点参数数量检查。

    只检查同一源码集合内可见的 ``def``/``async def``；不做跨模块导入解析。
    同一函数名存在多个签名时，只要任一签名兼容即不报错，降低误报。带
    ``*args`` 的调用跳过；``**kwargs`` 不视为覆盖必需参数（fail-closed）；
    ``@staticmethod`` 按无 ``self`` 的普通函数检查参数数量；无法判定隐式
    首参的方法（非常规命名的 ``classmethod`` 等）跳过以免误报。
    """
    normalized: dict[str, str] = {}
    for path, text in sources.items():
        name = normalize_repo_path(path)
        if name is None:
            continue
        normalized[name] = text
    allowed_reports = None
    if report_paths is not None:
        allowed_reports = {
            name
            for name in (normalize_repo_path(path) for path in report_paths)
            if name is not None
        }

    parsed: dict[str, ast.AST] = {}
    for path, text in normalized.items():
        if not path.endswith(".py"):
            continue
        try:
            parsed[path] = ast.parse(text, filename=path)
        except SyntaxError:
            continue

    top_level: dict[str, list[_Signature]] = {}
    methods: dict[str, list[_Signature]] = {}
    for tree in parsed.values():
        file_top, file_methods = _collect_signatures(tree)
        for name, signatures in file_top.items():
            top_level.setdefault(name, []).extend(signatures)
        for name, signatures in file_methods.items():
            methods.setdefault(name, []).extend(signatures)

    issues: list[ResolutionIssue] = []
    for path, tree in parsed.items():
        if allowed_reports is not None and path not in allowed_reports:
            continue
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            if any(isinstance(arg, ast.Starred) for arg in node.args):
                continue
            resolved = _call_name(node)
            if resolved is None:
                continue
            name, is_method_call = resolved
            signatures = methods.get(name) if is_method_call else top_level.get(name)
            if not signatures:
                continue
            issue = _arity_issue(node, name, signatures, path=path)
            if issue is not None:
                issues.append(issue)
    return tuple(_dedupe_issues(issues))


def _module_name_for_path(path: str) -> str | None:
    """把仓库相对 Python 路径映射为 dotted module（兼容 ``src/`` 布局）。"""
    name = normalize_repo_path(path)
    if name is None or not name.endswith(".py"):
        return None
    parts = name.split("/")
    if parts and parts[0] == "src" and len(parts) > 1:
        parts = parts[1:]
    if parts[-1] == "__init__.py":
        parts = parts[:-1]
    else:
        parts[-1] = parts[-1][:-3]
    if not parts or any(not part for part in parts):
        return None
    return ".".join(parts)


def _module_signature_index(
    sources: Mapping[str, str],
) -> dict[str, dict[str, list[_Signature]]]:
    index: dict[str, dict[str, list[_Signature]]] = {}
    for path, text in sources.items():
        module = _module_name_for_path(path)
        if module is None:
            continue
        try:
            tree = ast.parse(text, filename=path)
        except SyntaxError:
            continue
        signatures: dict[str, list[_Signature]] = {}
        for node in tree.body:
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            # 装饰器可能改变签名；跨模块检查宁漏勿误报。
            if node.decorator_list:
                continue
            signature = _signature_from_node(node, is_method=False)
            if signature is not None:
                signatures.setdefault(signature.name, []).append(signature)
        index[module] = signatures
    return index


def _absolute_import_module(node: ast.ImportFrom, current_module: str) -> str:
    if node.level == 0:
        return node.module or ""
    parts = current_module.split(".") if current_module else []
    drop = min(node.level, len(parts))
    base = parts[: len(parts) - drop] if drop else parts
    if node.module:
        base += node.module.split(".")
    return ".".join(base)


def _import_bindings(
    tree: ast.AST,
    current_module: str,
) -> tuple[dict[str, tuple[str, str]], dict[str, str]]:
    from_imports: dict[str, tuple[str, str]] = {}
    module_imports: dict[str, str] = {}
    for node in getattr(tree, "body", ()):
        if isinstance(node, ast.ImportFrom):
            base = _absolute_import_module(node, current_module)
            for alias in node.names:
                if alias.name == "*":
                    continue
                from_imports[alias.asname or alias.name] = (base, alias.name)
        elif isinstance(node, ast.Import):
            for alias in node.names:
                module_imports[alias.asname or alias.name.split(".")[0]] = alias.name
    return from_imports, module_imports


def _dotted_name(node: ast.AST) -> str:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        parent = _dotted_name(node.value)
        return f"{parent}.{node.attr}" if parent else ""
    return ""


def _module_function_signatures(
    module: str,
    name: str,
    index: Mapping[str, Mapping[str, Sequence[_Signature]]],
) -> list[_Signature] | None:
    signatures = index.get(module, {}).get(name)
    return list(signatures) if signatures else None


def _resolve_imported_name(
    name: str,
    *,
    index: Mapping[str, Mapping[str, Sequence[_Signature]]],
    from_imports: Mapping[str, tuple[str, str]],
    local_names: set[str],
) -> list[_Signature] | None:
    if name in local_names:
        return None
    imported = from_imports.get(name)
    if imported is None:
        return None
    module, original = imported
    # ``from pkg import submodule`` 得到模块而非函数。
    if f"{module}.{original}".strip(".") in index:
        return None
    return _module_function_signatures(module, original, index)


def _resolve_imported_attribute(
    value: ast.AST,
    attribute: str,
    *,
    index: Mapping[str, Mapping[str, Sequence[_Signature]]],
    from_imports: Mapping[str, tuple[str, str]],
    module_imports: Mapping[str, str],
) -> list[_Signature] | None:
    dotted = _dotted_name(value)
    if not dotted:
        return None
    candidates: list[str] = []
    if dotted in module_imports:
        candidates.append(module_imports[dotted])
    for imported in module_imports.values():
        if dotted == imported or dotted.startswith(imported + "."):
            candidates.append(dotted)
    if dotted in from_imports:
        module, original = from_imports[dotted]
        candidates.append(f"{module}.{original}".strip("."))
    for candidate in candidates:
        signatures = _module_function_signatures(candidate, attribute, index)
        if signatures:
            return signatures
    return None


def find_cross_module_call_arity_issues(
    sources: Mapping[str, str],
    *,
    context_sources: Mapping[str, str],
    report_paths: Iterable[object] | None = None,
) -> tuple[ResolutionIssue, ...]:
    """沿 import 关系检查跨文件调用参数，补足 QA 的 main 改签名场景。

    ``sources`` 是本次改动文件；``context_sources`` 是仓库其余 Python 源码
    （用于解析未在 diff 中出现的函数定义）。只检查能沿
    ``from pkg.mod import foo`` / ``import pkg.mod as m`` / ``from pkg import mod``
    唯一解析到模块级函数的调用；同名本地函数、装饰器函数、动态参数跳过。
    """
    normalized_sources: dict[str, str] = {}
    for path, text in sources.items():
        name = normalize_repo_path(path)
        if name is not None and name.endswith(".py"):
            normalized_sources[name] = text
    if not normalized_sources:
        return ()

    merged: dict[str, str] = {}
    for path, text in context_sources.items():
        name = normalize_repo_path(path)
        if name is not None and name.endswith(".py"):
            merged[name] = text
    merged.update(normalized_sources)
    index = _module_signature_index(merged)

    allowed_reports = None
    if report_paths is not None:
        allowed_reports = {
            name
            for name in (normalize_repo_path(path) for path in report_paths)
            if name is not None
        }

    issues: list[ResolutionIssue] = []
    for path, text in normalized_sources.items():
        if allowed_reports is not None and path not in allowed_reports:
            continue
        current_module = _module_name_for_path(path)
        if current_module is None:
            continue
        try:
            tree = ast.parse(text, filename=path)
        except SyntaxError:
            continue
        from_imports, module_imports = _import_bindings(tree, current_module)
        local_names = {
            node.name
            for node in tree.body
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        }
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call) or _call_is_dynamic(node):
                continue
            if isinstance(node.func, ast.Name):
                signature = _resolve_imported_name(
                    node.func.id,
                    index=index,
                    from_imports=from_imports,
                    local_names=local_names,
                )
                name = node.func.id
            elif isinstance(node.func, ast.Attribute):
                signature = _resolve_imported_attribute(
                    node.func.value,
                    node.func.attr,
                    index=index,
                    from_imports=from_imports,
                    module_imports=module_imports,
                )
                name = node.func.attr
            else:
                continue
            if not signature:
                continue
            issue = _arity_issue(node, name, signature, path=path)
            if issue is not None:
                issues.append(issue)
    return tuple(_dedupe_issues(issues))


def _call_argument_counts(text: str) -> dict[str, list[int]]:
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return {}
    counts: dict[str, list[int]] = {}
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call) or _call_is_dynamic(node):
            continue
        resolved = _call_name(node)
        if resolved is None:
            continue
        name, _ = resolved
        counts.setdefault(name, []).append(
            len(node.args) + len([kw for kw in node.keywords if kw.arg is not None])
        )
    for value in counts.values():
        value.sort()
    return counts


def find_call_argument_regressions(
    before_sources: Mapping[str, str],
    after_sources: Mapping[str, str],
    *,
    report_paths: Iterable[str] | None = None,
) -> tuple[ResolutionIssue, ...]:
    """检测“解决后调用点参数变少”的语义回退。

    这是对 QA 用例的启发式兜底：即使新函数签名给参数提供了默认值（AST 参数
    数量检查不会报错），机械合并也可能把 PR 侧新增的实参丢掉。按“同一文件内
    同名调用的参数个数序列”比较，出现下降即要求人工确认。
    """
    normalized_after: dict[str, str] = {}
    for path, text in after_sources.items():
        name = normalize_repo_path(path)
        if name is not None:
            normalized_after[name] = text
    normalized_before: dict[str, str] = {}
    for path, text in before_sources.items():
        name = normalize_repo_path(path)
        if name is not None:
            normalized_before[name] = text
    allowed_reports = None
    if report_paths is not None:
        allowed_reports = {
            name
            for name in (normalize_repo_path(path) for path in report_paths)
            if name is not None
        }

    issues: list[ResolutionIssue] = []
    for path, after_text in normalized_after.items():
        if allowed_reports is not None and path not in allowed_reports:
            continue
        if not path.endswith(".py"):
            continue
        before_counts = _call_argument_counts(normalized_before.get(path, ""))
        after_counts = _call_argument_counts(after_text)
        for name in sorted(set(before_counts) & set(after_counts)):
            before_values = before_counts[name]
            after_values = after_counts[name]
            for before_value, after_value in zip(before_values, after_values):
                if after_value < before_value:
                    issues.append(
                        ResolutionIssue(
                            code="call-argument-regression",
                            path=path,
                            detail=(
                                f"调用 {name} 的参数从 {before_value} 个降为 "
                                f"{after_value} 个，可能丢失 rebase 前的有效实参"
                            ),
                        )
                    )
    return tuple(_dedupe_issues(issues))


def _dedupe_issues(
    issues: Iterable[ResolutionIssue],
) -> list[ResolutionIssue]:
    seen: set[tuple[str, str, str, int]] = set()
    result: list[ResolutionIssue] = []
    for issue in issues:
        key = (issue.code, issue.path, issue.detail, issue.line)
        if key in seen:
            continue
        seen.add(key)
        result.append(issue)
    return result


def _normalize_path_set(
    paths: Iterable[object] | None,
) -> tuple[set[str] | None, list[ResolutionIssue]]:
    if paths is None:
        return None, []
    normalized: set[str] = set()
    issues: list[ResolutionIssue] = []
    for path in paths:
        name = normalize_repo_path(path)
        if name is None:
            issues.append(
                ResolutionIssue(
                    code="invalid-path",
                    path=str(path),
                    detail="路径不可规范化（绝对路径/.. /反斜杠/空白等）",
                )
            )
            continue
        normalized.add(name)
    return normalized, issues


def validate_resolution(
    sources: Mapping[str, str],
    *,
    before_sources: Mapping[str, str] | None = None,
    changed_paths: Iterable[object] | None = None,
    allowed_paths: Iterable[object] | None = None,
    context_sources: Mapping[str, str] | None = None,
    check_syntax: bool = True,
    check_call_arity: bool = True,
    check_call_regressions: bool = True,
) -> tuple[ResolutionIssue, ...]:
    """校验冲突解决后的文件集合；返回空 tuple 才允许推送。

    检查项：
    * 路径可规范化、非受保护、在冲突文件白名单内；
    * 无 ``<<<<<<<`` / ``=======`` / ``>>>>>>>`` / ``|||||||`` 残留；
    * ``.py`` 可编译；
    * 同文件函数调用参数数量与签名兼容；
    * 若提供 ``before_sources``，调用点参数数量不得回退。
    """
    normalized_sources: dict[str, str] = {}
    issues: list[ResolutionIssue] = []
    for path, text in sources.items():
        name = normalize_repo_path(path)
        if name is None:
            issues.append(
                ResolutionIssue(
                    code="invalid-path",
                    path=str(path),
                    detail="文件路径不可规范化",
                )
            )
            continue
        if name in normalized_sources:
            issues.append(
                ResolutionIssue(
                    code="duplicate-path",
                    path=name,
                    detail="同一路径以不同写法重复出现",
                )
            )
            continue
        normalized_sources[name] = text

    if changed_paths is None:
        changed = set(normalized_sources)
    else:
        changed_set, changed_issues = _normalize_path_set(changed_paths)
        changed = changed_set or set()
        issues.extend(changed_issues)
    allowed, allowed_issues = _normalize_path_set(allowed_paths)
    issues.extend(allowed_issues)

    for path in sorted(normalized_sources):
        text = normalized_sources[path]
        if is_protected_path(path):
            issues.append(
                ResolutionIssue(
                    code="protected-path",
                    path=path,
                    detail="冲突解决不得修改 .github/ 或 AGENTS.md",
                )
            )
        if allowed is not None and path not in allowed:
            issues.append(
                ResolutionIssue(
                    code="out-of-scope",
                    path=path,
                    detail="文件不在本次冲突文件白名单内",
                )
            )
        issues.extend(find_conflict_markers(path, text))
        if check_syntax and path.endswith(".py"):
            try:
                compile(text, path, "exec")
            except SyntaxError as exc:
                issues.append(
                    ResolutionIssue(
                        code="syntax-error",
                        path=path,
                        detail=f"{exc.msg}（第 {exc.lineno or 0} 行）",
                        line=exc.lineno or 0,
                    )
                )

    if check_call_arity:
        issues.extend(
            find_call_arity_issues(
                normalized_sources,
                report_paths=changed,
            )
        )
        if context_sources is not None:
            issues.extend(
                find_cross_module_call_arity_issues(
                    normalized_sources,
                    context_sources=context_sources,
                    report_paths=changed,
                )
            )
    if check_call_regressions and before_sources is not None:
        issues.extend(
            find_call_argument_regressions(
                before_sources,
                normalized_sources,
                report_paths=changed,
            )
        )
    return tuple(
        sorted(
            _dedupe_issues(issues),
            key=lambda issue: (issue.path, issue.line, issue.code, issue.detail),
        )
    )


def assert_resolution_clean(
    sources: Mapping[str, str],
    **kwargs: object,
) -> None:
    """``validate_resolution`` 的抛异常版本，便于脚本/测试直接使用。"""
    issues = validate_resolution(sources, **kwargs)  # type: ignore[arg-type]
    if issues:
        raise ResolutionRejected(issues)


def validate_agent_diff(
    before: Mapping[str, str],
    after: Mapping[str, str],
    *,
    allowed_paths: Iterable[object] | None = None,
    allow_deletions: bool = False,
) -> tuple[ResolutionIssue, ...]:
    """校验 agent 执行前后快照，只允许改动冲突文件白名单。

    ``before`` / ``after`` 的值可以是文件内容或内容摘要；只做相等比较，便于
    在测试里用短字符串。删除文件默认拒绝（冲突解决不应整文件删除）。
    """
    normalized_before, before_issues = _normalize_snapshot(before)
    normalized_after, after_issues = _normalize_snapshot(after)
    issues = list(before_issues) + list(after_issues)
    allowed, allowed_issues = _normalize_path_set(allowed_paths)
    issues.extend(allowed_issues)

    for path in sorted(set(normalized_before) | set(normalized_after)):
        before_value = normalized_before.get(path)
        after_value = normalized_after.get(path)
        if before_value == after_value:
            continue
        if is_protected_path(path):
            issues.append(
                ResolutionIssue(
                    code="protected-path",
                    path=path,
                    detail="agent 不得修改 .github/ 或 AGENTS.md",
                )
            )
            continue
        if allowed is not None and path not in allowed:
            issues.append(
                ResolutionIssue(
                    code="out-of-scope",
                    path=path,
                    detail="agent 修改了冲突文件白名单之外的文件",
                )
            )
        if path in normalized_before and path not in normalized_after:
            if not allow_deletions:
                issues.append(
                    ResolutionIssue(
                        code="file-deleted",
                        path=path,
                        detail="冲突解决不得删除整文件",
                    )
                )
    return tuple(
        sorted(
            _dedupe_issues(issues),
            key=lambda issue: (issue.path, issue.line, issue.code, issue.detail),
        )
    )


def _normalize_snapshot(
    snapshot: Mapping[str, str],
) -> tuple[dict[str, str], list[ResolutionIssue]]:
    normalized: dict[str, str] = {}
    issues: list[ResolutionIssue] = []
    for path, value in snapshot.items():
        name = normalize_repo_path(path)
        if name is None:
            issues.append(
                ResolutionIssue(
                    code="invalid-path",
                    path=str(path),
                    detail="快照路径不可规范化",
                )
            )
            continue
        normalized[name] = value
    return normalized, issues


def read_text_sources(
    root: str | Path,
    paths: Iterable[object],
) -> dict[str, str]:
    """从工作区读取白名单文本文件，跳过二进制/缺失/越界路径。"""
    base = Path(root).resolve()
    result: dict[str, str] = {}
    for raw_path in paths:
        name = normalize_repo_path(raw_path)
        if name is None:
            continue
        candidate = (base / name).resolve()
        if not candidate.is_relative_to(base):
            continue
        try:
            data = candidate.read_bytes()
        except OSError:
            continue
        if b"\x00" in data[:4096]:
            continue
        result[name] = data.decode("utf-8", errors="replace")
    return result


# ---------------------------------------------------------------------------
# 熔断：label 持久化，不依赖评论
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class ConflictRoundPlan:
    """一次自动解决尝试的轮次计划。"""

    current_round: int
    next_round: int
    label: str | None
    tripped: bool

    @property
    def can_attempt(self) -> bool:
        return not self.tripped


def conflict_round_label(round_number: int) -> str:
    if not isinstance(round_number, int) or round_number < 1:
        raise ValueError("round_number 必须是正整数")
    return f"{ROUND_LABEL_PREFIX}{round_number}"


def parse_conflict_round(labels: Iterable[object]) -> int:
    """从 label 集合解析已用轮次；取最大 ``dev-conflict-round-N``。"""
    highest = 0
    prefix = re.escape(ROUND_LABEL_PREFIX)
    pattern = re.compile(rf"^{prefix}([0-9]{{1,6}})$")
    for label in labels:
        match = pattern.match(str(label).strip())
        if match:
            highest = max(highest, int(match.group(1)))
    return highest


def plan_conflict_round(
    labels: Iterable[object],
    *,
    max_rounds: int = DEFAULT_MAX_CONFLICT_ROUNDS,
) -> ConflictRoundPlan:
    """只读计算轮次；``tripped`` 时调用方应转人工，不再执行 rebase。"""
    if not isinstance(max_rounds, int) or max_rounds < 1:
        raise ValueError("max_rounds 必须是正整数")
    current = parse_conflict_round(labels)
    tripped = current >= max_rounds
    next_round = current + 1
    return ConflictRoundPlan(
        current_round=current,
        next_round=next_round,
        label=None if tripped else conflict_round_label(next_round),
        tripped=tripped,
    )


def reserve_conflict_round(
    plan: ConflictRoundPlan,
    *,
    labels: Iterable[object],
    add_label: LabelWriter,
    remove_label: LabelRemover | None = None,
    out: Output = print,
) -> ConflictRoundPlan:
    """在尝试解决前先写入下一轮 label，确保评论丢失也不会无限循环。

    label 写入失败必须抛 ``CircuitBreakerError``（fail-closed）；旧 label 的
    清理是尽力而为，即使失败也不会让计数回退。
    """
    if plan.tripped or plan.label is None:
        return plan
    try:
        code = add_label(plan.label)
    except OSError as exc:
        raise CircuitBreakerError(f"写入熔断 label 失败：{exc}") from exc
    if code != 0:
        raise CircuitBreakerError(
            f"写入熔断 label {plan.label} 失败（gh 退出码 {code}）"
        )
    if remove_label is not None:
        for old_label in tuple(labels):
            old_text = str(old_label).strip()
            if not old_text.startswith(ROUND_LABEL_PREFIX) or old_text == plan.label:
                continue
            try:
                remove_label(old_text)
            except OSError as exc:
                out(f"[WARN] 清理旧熔断 label 失败（忽略）：{exc}")
    out(f"[INFO] 已预留冲突解决轮次 {plan.next_round}（label {plan.label}）。")
    return plan


def circuit_breaker_comment(
    pr_number: str,
    plan: ConflictRoundPlan,
    *,
    max_rounds: int = DEFAULT_MAX_CONFLICT_ROUNDS,
) -> str:
    return (
        f"{CIRCUIT_COMMENT_MARKER}\n"
        f"🛑 **Dev 冲突解决熔断**：PR #{pr_number} 已尝试自动 rebase 解决冲突 "
        f"{plan.current_round}/{max_rounds} 轮，达到上限。已标记 "
        f"`{HUMAN_DECISION_LABEL}`，请人类维护者手动处理。\n\n"
        "轮次计数使用 `dev-conflict-round-N` label 持久化，"
        "删除评论不会重置计数。"
    )


def post_pr_comment(
    pr_number: str,
    body: str,
    *,
    commenter: Commenter | None = None,
    runner: Runner | None = None,
    cwd: str | Path | None = None,
    out: Output = print,
) -> bool:
    """发送 PR 评论；失败只告警并返回 ``False``，不改变调用方退出码。"""
    if not pr_number:
        out("[WARN] 未提供 PR 编号，评论仅输出到日志：")
        out(body)
        return False
    if commenter is not None:
        try:
            code = commenter(pr_number, body)
        except OSError as exc:
            out(f"[WARN] PR 评论发送失败：{exc}")
            return False
        if code != 0:
            out(f"[WARN] PR 评论发送失败（gh 退出码 {code}）。")
            return False
        return True
    run = runner or subprocess.run
    try:
        result = run(
            ["gh", "pr", "comment", pr_number, "--body", body],
            capture_output=True,
            text=True,
            cwd=cwd,
        )
    except OSError as exc:
        out(f"[WARN] PR 评论发送失败：{exc}")
        return False
    if result.returncode != 0:
        out(f"[WARN] PR 评论发送失败：{_first_nonempty_line(result.stderr)}")
        return False
    return True


# ---------------------------------------------------------------------------
# --force-with-lease 推送失败
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class LeaseFailure:
    reason: str
    detail: str
    human_action: str


_STALE_LEASE_MARKERS = (
    "stale info",
    "cannot lock ref",
    "failed to update ref",
    "remote ref updated since checkout",
    "cannot lock ref 'refs/heads",
)
_LEASE_DENIED_MARKERS = (
    "remote rejected",
    "protected branch",
    "pre-receive hook declined",
    "hook declined",
    "gh006",
    "permission to",
    "permission denied",
    "authentication failed",
    "could not read password",
    "terminal prompts disabled",
    "repository not found",
    "unable to access",
    "could not resolve host",
)


def classify_lease_failure(
    stderr: str,
    stdout: str = "",
) -> LeaseFailure:
    """分类 ``git push --force-with-lease`` 失败。

    ``stale info`` / lease 不匹配优先于权限等特征；所有分类都不会被自动重试，
    由调用方回写评论并让 job 失败，避免静默退出。
    """
    combined = f"{stderr or ''}\n{stdout or ''}"
    lowered = combined.casefold()
    detail = _first_nonempty_line(combined)
    if any(marker in lowered for marker in _STALE_LEASE_MARKERS):
        return LeaseFailure(
            reason="stale-lease",
            detail=detail,
            human_action=(
                "远端分支在本次 rebase 期间被更新，`--force-with-lease` 已拒绝覆盖。"
                "请人工确认远端内容后重新触发，或手动 fetch/rebase 后推送。"
            ),
        )
    if any(marker in lowered for marker in _LEASE_DENIED_MARKERS):
        return LeaseFailure(
            reason="push-denied",
            detail=detail,
            human_action=(
                "推送被权限/hook/网络策略拒绝；请检查 GH_PAT 权限、branch protection "
                "与仓库 hook，不要重复重试。"
            ),
        )
    return LeaseFailure(
        reason="unknown",
        detail=detail,
        human_action="推送失败原因未识别；请人工查看 job 日志后处理。",
    )


def lease_failure_comment(
    head_ref: str,
    failure: LeaseFailure,
    *,
    pr_number: str = "",
) -> str:
    target = f"PR #{pr_number}" if pr_number else "本次冲突解决"
    return (
        f"{PUSH_COMMENT_MARKER}\n"
        f"🛑 **Dev 冲突解决推送失败**（{target}，分支 `{head_ref}`）。\n\n"
        f"- 分类：`{failure.reason}`\n"
        f"- Git 输出：`{failure.detail}`\n"
        f"- 建议：{failure.human_action}\n\n"
        "**未覆盖远端**；工作流应以失败退出，等待人工处理后重试。"
    )


def _first_nonempty_line(text: str) -> str:
    for line in (text or "").splitlines():
        stripped = line.strip()
        if stripped:
            return stripped[:300]
    return "无输出"


def push_with_lease(
    head_ref: str,
    *,
    pr_number: str = "",
    runner: Runner | None = None,
    commenter: Commenter | None = None,
    cwd: str | Path | None = None,
    out: Output = print,
) -> int:
    """执行一次 ``git push --force-with-lease``；失败必须留下人类可读评论。

    退出码：0 成功；1 推送失败（已尽力评论）；2 分支名/PR 编号非法。
    """
    if not is_valid_head_ref(head_ref):
        out(f"[ERROR] 非法 HEAD_REF：{head_ref!r}")
        return 2
    if pr_number and not is_valid_pr_number(pr_number):
        out(f"[ERROR] 非法 PR 编号：{pr_number!r}")
        return 2
    run = runner or subprocess.run
    command = ["git", "push", "--force-with-lease", "origin", f"HEAD:{head_ref}"]
    try:
        result = run(command, capture_output=True, text=True, cwd=cwd)
    except OSError as exc:
        out(f"[ERROR] git push 执行失败：{exc}")
        return 1
    if result.returncode == 0:
        out(f"[OK] 已用 --force-with-lease 推送 HEAD:{head_ref}。")
        return 0
    failure = classify_lease_failure(result.stderr, result.stdout)
    out(f"[ERROR] --force-with-lease 推送失败（{failure.reason}）：{failure.detail}")
    post_pr_comment(
        pr_number,
        lease_failure_comment(head_ref, failure, pr_number=pr_number),
        commenter=commenter,
        runner=run,
        cwd=cwd,
        out=out,
    )
    return 1


# ---------------------------------------------------------------------------
# dsh 供应链与输入校验
# ---------------------------------------------------------------------------
def is_valid_dsh_version(version: object) -> bool:
    return isinstance(version, str) and bool(_DSH_VERSION_RE.fullmatch(version))


def dsh_command(
    version: str = DEFAULT_DSH_VERSION,
    *,
    package: str = DSH_PACKAGE,
    profile: str = "headless",
) -> tuple[str, ...]:
    """构造锁定版本的 dsh 命令；``@latest``/范围版本直接拒绝。

    默认版本是预发布 RC，仅用于内部测试；生产接线前应升级到 stable，并同步
    更新常量、ARCHITECTURE §12.5 与测试（见 ``DEFAULT_DSH_VERSION`` 注释）。
    """
    if not is_valid_dsh_version(version):
        raise ValueError(f"非法 dsh 版本：{version!r}；必须锁定精确版本")
    if not isinstance(package, str) or not _NPM_PACKAGE_RE.fullmatch(package):
        raise ValueError(f"非法 dsh 包名：{package!r}")
    if not profile:
        raise ValueError("profile 不能为空")
    return (
        "npx",
        "--yes",
        f"{package}@{version}",
        "--profile",
        profile,
        "--json",
    )


def build_dsh_prompt(
    *,
    pr_number: str,
    head_ref: str,
    allowed_paths: Iterable[object],
    max_rounds: int = DEFAULT_MAX_CONFLICT_ROUNDS,
) -> str:
    """构造 agent prompt；文件白名单与保护路径写成显式约束。"""
    allowed = sorted(
        name
        for name in (normalize_repo_path(path) for path in allowed_paths)
        if name is not None
    )
    file_lines = "\n".join(f"- {name}" for name in allowed) or "- （无）"
    return (
        "你正在解决 rebase 冲突。只允许修改以下冲突文件：\n"
        f"{file_lines}\n\n"
        f"PR：#{pr_number}，分支：{head_ref}，最多自动尝试 {max_rounds} 轮。\n"
        "必须保留 main 与 PR 双方的有效修改，不得机械选择一侧。\n"
        "严禁修改 `.github/`、`AGENTS.md` 或白名单外文件；"
        "完成后不得残留 `<<<<<<<` / `=======` / `>>>>>>>` / `|||||||` 标记。"
    )


# ---------------------------------------------------------------------------
# 触发条件 / 输入
# ---------------------------------------------------------------------------
_BOT_ACTORS = frozenset(
    {
        "github-actions[bot]",
        "dependabot[bot]",
        "renovate[bot]",
        "finhub-dev-bot",
    }
)


def is_bot_actor(actor: str, *, bot_login: str = "") -> bool:
    if not actor:
        return False
    folded = actor.casefold()
    if bot_login and folded == bot_login.casefold():
        return True
    return folded in _BOT_ACTORS or folded.endswith("[bot]")


def should_run(
    *,
    event_name: str,
    ref: str,
    actor: str,
    owner: str,
    bot_login: str = "",
) -> bool:
    """触发门禁：手动 dispatch 或 main push，且排除 bot 自身。

    与原 workflow 的 ``github.actor == github.repository_owner`` 相比，本函数
    不再把“任何 owner 账号 push”当成唯一入口；push 场景只认
    ``refs/heads/main``，并显式排除 bot。是否允许触发仍由 GitHub 的
    workflow_dispatch 权限与 main 分支保护控制。
    """
    if not actor or not owner:
        return False
    if is_bot_actor(actor, bot_login=bot_login):
        return False
    if event_name == "workflow_dispatch":
        return True
    return event_name == "push" and ref == "refs/heads/main"


def is_valid_pr_number(value: object) -> bool:
    """PR 编号只接受规范十进制正整数（1-10 位）；拒绝注入/空串/前导零。"""
    if isinstance(value, bool):
        return False
    if isinstance(value, int):
        return 1 <= value <= 9_999_999_999
    return isinstance(value, str) and bool(_PR_NUMBER_RE.fullmatch(value))


def validate_pr_number(value: object) -> str:
    """返回规范字符串；非法时抛 ``ValueError``。"""
    if not is_valid_pr_number(value):
        raise ValueError(f"非法 PR 编号：{value!r}")
    return str(value)


def resolve_target_pr(value: object | None) -> str:
    """解析可选的 ``pr_number`` 输入；空值表示扫描全部 Open PR。"""
    if value is None:
        return ""
    if not isinstance(value, str):
        raise ValueError("pr_number 必须是字符串")
    if value == "":
        return ""
    return validate_pr_number(value)


# ---------------------------------------------------------------------------
# CLI：只做输入门禁与轮次计划，真正的 git 编排由维护者接线
# ---------------------------------------------------------------------------
def main(
    argv: Sequence[str] | None = None,
    *,
    environ: Mapping[str, str] | None = None,
    out: Output = print,
) -> int:
    """校验环境并输出轮次计划；退出码 0 通过、2 输入/触发门禁失败。

    用法（维护者接线可先跑这一步 fail-fast）::

        python -m finhub.ci.conflict_resolution
    """
    del argv
    env = os.environ if environ is None else environ
    event_name = (env.get("GITHUB_EVENT_NAME") or "").strip()
    ref = (env.get("GITHUB_REF") or "").strip()
    actor = (env.get("GITHUB_ACTOR") or "").strip()
    owner = (env.get("GITHUB_REPOSITORY_OWNER") or "").strip()
    bot_login = (env.get("DEV_BOT_LOGIN") or "").strip()
    if not should_run(
        event_name=event_name,
        ref=ref,
        actor=actor,
        owner=owner,
        bot_login=bot_login,
    ):
        out(
            f"[SKIP] 触发门禁未通过（event={event_name!r}, ref={ref!r}, "
            f"actor={actor!r}, bot_login={bot_login!r}）。"
        )
        return 2
    raw_target = env.get("TARGET_PR", env.get("PR_NUM", ""))
    try:
        target = resolve_target_pr(raw_target)
    except ValueError as exc:
        out(f"[ERROR] {exc}")
        return 2
    labels = [part for part in (env.get("PR_LABELS") or "").split(",") if part]
    plan = plan_conflict_round(labels)
    out(
        f"[OK] target={target or 'ALL'} rounds={plan.current_round} "
        f"tripped={plan.tripped} next_label={plan.label or '-'}"
    )
    return 0


if __name__ == "__main__":  # pragma: no cover - 维护者手动入口
    raise SystemExit(main(sys.argv[1:]))
