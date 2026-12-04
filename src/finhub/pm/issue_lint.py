"""PM Issue 拆单口径的机械校验（纯函数，标准库实现）。

背景：``.agents/prompts/pm.md`` 要求单个 Issue 的 AC 不超过 5 条、每条 AC
必须映射到 ``tests/...::test_...`` 或 ``人工：...``、跨层改动必须列出测试
清单、且必须写「回归影响面」。仅断言提示词里“出现过这些字”并不能拦截一个
写了 8 条 AC 的 Issue；本模块把判据落成可被 CI 直接调用的
:func:`lint_issue_body`。

可解析的 Issue 正文格式（与 ``pm.md`` 第 3 条一致）：

* Markdown 标题包含「验收标准」/「AC」，其下的列表项即 AC；支持
  ``-`` / ``*`` / ``+`` / ``1.`` / ``1、`` / ``AC1:`` 等写法；
* 每条 AC 的正文（含其缩进续行）必须出现
  ``tests/<path>::test_<name>`` 或 ``人工：``；
* 正文出现两个及以上 ``src/finhub/{core,services,api,web}/`` 路径（或在
  「涉及层 / 改动层 / 影响范围」行声明多个层）时，视为跨层，必须包含
  「测试清单 / 受影响测试 / 测试文件」小节，为每个层列出至少一条测试用例，
  并写明「新增用例落点」；
* 必须包含非空「回归影响面」小节；写「无」时必须附理由，例如
  ``无（仅改提示词与测试）``。

本模块只依赖 Python 标准库，属于工程基建，不在
``api -> services -> core -> parsing/sources -> db`` 运行时依赖链上。
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Sequence

#: 单个 Issue 允许的 AC 上限（与 ``.agents/prompts/pm.md`` 保持一致）。
MAX_AC_ITEMS = 5

#: 跨层判据覆盖的层；``web`` 对外展示为「前端」。
_LAYER_ORDER: tuple[str, ...] = ("core", "services", "api", "前端")

_HEADING_RE = re.compile(r"^(#{1,6})[ \t]+(.+?)[ \t]*$", re.MULTILINE)
_AC_HEADING_RE = re.compile(r"(?:验收标准|acceptance\s+criteria|(?<![A-Za-z])AC(?![A-Za-z]))", re.I)
_REGRESSION_HEADING_RE = re.compile(r"回归影响面")
_TEST_HEADING_RE = re.compile(r"(?:测试清单|受影响测试|测试文件|回归测试|新增用例)")

_TEST_REF_RE = re.compile(
    r"tests/[A-Za-z0-9_./\-\[\]]+::test_[A-Za-z0-9_]+(?:\[[^\]\n]+\])?"
)
_MANUAL_REF_RE = re.compile(r"人工\s*[:：]")
_LAYER_PATH_RE = re.compile(r"src/finhub/(core|services|api|web)/")
#: 只认「层 / 范围 / 文件」声明；「涉及模块：screener」是业务模块，不是代码层。
_LAYER_DECL_RE = re.compile(
    r"(?:涉及|改动|影响)(?:层|范围|文件)\s*[:：]\s*([^\n]+)"
)
_LAYER_TOKEN_RE = re.compile(
    r"(?<![A-Za-z])(core|services|api|web|前端)(?![A-Za-z])", re.I
)
_NONE_TOKEN_RE = re.compile(r"(?:无影响|无回归|无风险|无)")

_AC_ITEM_RE = re.compile(
    r"^(?P<indent>[ \t]*)"
    r"(?:[-*+][ \t]+(?:\[[ xX]\][ \t]+)?"
    r"|\d+[.)、][ \t]+"
    r"|(?:\*\*)?AC\d+(?:\*\*)?[ \t]*[:：.\-]?[ \t]*)"
    r"(?P<content>.*?)[ \t]*$",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class LintViolation:
    """单条不合格判据。

    ``code`` 供 CI/测试做稳定断言，``message`` 面向人阅读，必须带上判据
    关键词（如「AC 上限」「无法映射」「回归影响面」）。
    """

    code: str
    message: str


@dataclass(frozen=True)
class LintResult:
    """``lint_issue_body`` 的结果。

    ``ok`` 为 ``True`` 时 ``reason`` 为 ``"OK"``；否则 ``reason`` 是全部
    violation 的拼接，便于调用方直接打印，也便于测试断言关键词。
    """

    ok: bool
    reason: str
    violations: tuple[LintViolation, ...] = ()

    @property
    def codes(self) -> tuple[str, ...]:
        return tuple(v.code for v in self.violations)

    def __bool__(self) -> bool:  # pragma: no cover - 语义糖，便于 `if result:`
        return self.ok


@dataclass(frozen=True)
class _Section:
    """Markdown 小节。

    ``start`` / ``end`` 是**原始 ``text`` 的绝对偏移**（``start`` 指向标题
    ``#``，``end`` 指向下一个同级/更高级标题或文本末尾），与 ``body`` 的
    strip 后子串不是同一坐标系；需要切片时只能对传入 ``_split_sections``
    的同一份 ``text`` 使用这两个偏移。
    """

    level: int
    title: str
    body: str
    start: int = 0
    end: int = 0


def _split_sections(text: str) -> tuple[_Section, ...]:
    """按 Markdown 标题切分正文；子标题内容归入父标题，直到同级/更高级标题。

    ``_Section.start`` / ``end`` 相对入参 ``text`` 记录，供调用方做精确切片。
    """
    matches = list(_HEADING_RE.finditer(text))
    sections: list[_Section] = []
    for index, match in enumerate(matches):
        level = len(match.group(1))
        end = len(text)
        for later in matches[index + 1 :]:
            if len(later.group(1)) <= level:
                end = later.start()
                break
        sections.append(
            _Section(
                level=level,
                title=match.group(2).strip(),
                body=text[match.end() : end].strip("\n"),
                start=match.start(),
                end=end,
            )
        )
    return tuple(sections)


def _find_section(
    sections: Sequence[_Section], pattern: re.Pattern[str]
) -> _Section | None:
    return next((section for section in sections if pattern.search(section.title)), None)


def _indent_width(line: str) -> int:
    expanded = line.expandtabs(4)
    return len(expanded) - len(expanded.lstrip(" "))


def _is_list_item(line: str) -> bool:
    return _AC_ITEM_RE.match(line) is not None


def _iter_ac_items(body: str) -> tuple[str, ...]:
    """提取 AC 列表项，并把缩进续行并入所属 AC。

    只把**最外层**列表项计为 AC，嵌套的“验证：tests/...”子项不会被误算成
    额外 AC；但其文本会进入所属 AC 的映射检查。
    """
    lines = body.splitlines()
    starts: list[tuple[int, int]] = []
    for index, line in enumerate(lines):
        if _is_list_item(line):
            starts.append((index, _indent_width(line)))
    if not starts:
        return ()
    base_indent = min(width for _, width in starts)
    top_starts = [index for index, width in starts if width == base_indent]

    items: list[str] = []
    for position, start in enumerate(top_starts):
        end = top_starts[position + 1] if position + 1 < len(top_starts) else len(lines)
        block = "\n".join(lines[start:end]).strip()
        if block:
            items.append(block)
    return tuple(items)


def _meaningful(text: str) -> str:
    """去掉标题/HTML 注释/列表符号/复选框/加粗后用于“非空”判断。"""
    cleaned = re.sub(r"<!--.*?-->", "", text, flags=re.DOTALL)
    cleaned = re.sub(r"^\s*#{1,6}\s+.*$", "", cleaned, flags=re.MULTILINE)
    cleaned = re.sub(
        r"^\s*(?:[-*+]|\d+[.)、])\s+(?:\[[ xX]\]\s+)?",
        "",
        cleaned,
        flags=re.MULTILINE,
    )
    cleaned = cleaned.replace("**", "").replace("__", "")
    return cleaned.strip()


def _only_none(text: str) -> bool:
    """判断是否只是「无 / 无影响」的堆叠而没有理由。

    例如「无」「无影响。」「无影响，无回归」都算没有理由；
    「无，仅文档」「无（仅改提示词）」包含理由，应放行。
    """
    compact = re.sub(r"[\s。；;.!！,，、]", "", text)
    if not compact:
        return False
    return _NONE_TOKEN_RE.sub("", compact) == ""


def _detect_layers(body: str) -> tuple[str, ...]:
    layers: set[str] = set()
    for match in _LAYER_PATH_RE.finditer(body):
        layer = match.group(1)
        layers.add("前端" if layer == "web" else layer)
    for match in _LAYER_DECL_RE.finditer(body):
        declaration = match.group(1)
        # 明确写「无」且没有任何层 token 时，视为声明了无跨层影响。
        for token in _LAYER_TOKEN_RE.finditer(declaration):
            value = token.group(1).lower()
            layers.add("前端" if value in {"web", "前端"} else value)
    return tuple(layer for layer in _LAYER_ORDER if layer in layers)


def _line_has_test_ref(line: str) -> bool:
    """层名与测试引用必须同一行，避免借用下一层的用例。"""
    return _TEST_REF_RE.search(line) is not None


def _layer_aliases(layer: str) -> tuple[str, ...]:
    """层在测试清单里的可接受写法；``web`` 与「前端」等价。"""
    if layer == "前端":
        return ("前端", "web", "Web", "WEB")
    return (layer,)


def _line_has_layer(line: str, layer: str) -> bool:
    """只认测试路径之前的层标签，避免 ``test_api.py`` 反推 api 层已覆盖。"""
    head = line.split("tests/", 1)[0]
    return any(
        re.search(
            rf"(?<![A-Za-z]){re.escape(alias)}(?![A-Za-z])",
            head,
            re.IGNORECASE,
        )
        for alias in _layer_aliases(layer)
    )


def _check_cross_layer(
    text: str, sections: Sequence[_Section]
) -> tuple[LintViolation, ...]:
    """只看改动声明判定跨层，并校验逐层测试清单。

    ``text`` 必须与传给 :func:`_split_sections` 的是同一份字符串，这样
    ``regression.start/end`` 的绝对偏移才能安全用于切片。
    """
    # 跨层判定只看「改动声明」，不扫描「回归影响面」：后者按提示词要求
    # 列出可能被破坏的既有功能，出现 services/api 路径不代表本次改动跨层。
    regression = _find_section(sections, _REGRESSION_HEADING_RE)
    layer_source = text
    if regression is not None:
        # 用标题偏移切片，而不是 replace(regression.body)，避免正文其他位置
        # 出现相同文字时误删第一处、把回归影响面留在扫描范围内。切片的
        # text 与 _split_sections 同源，start/end 是同一坐标系下的绝对偏移。
        layer_source = text[: regression.start] + text[regression.end :]
    layers = _detect_layers(layer_source)
    if len(layers) < 2:
        return ()

    section = _find_section(sections, _TEST_HEADING_RE)
    if section is None:
        return (
            LintViolation(
                "cross-layer-tests",
                "跨层必列测试清单：改动跨 core/services/api/前端 时必须列出受影响的"
                "测试文件与既有用例名，并写明新增用例落点",
            ),
        )

    lines = section.body.splitlines()
    violations: list[LintViolation] = []
    missing_layers = [
        layer
        for layer in layers
        if not any(
            _line_has_layer(line, layer) and _line_has_test_ref(line)
            for line in lines
        )
    ]
    if missing_layers:
        violations.append(
            LintViolation(
                "cross-layer-layer-missing",
                "跨层必列测试清单：以下层缺少回归用例映射："
                + "、".join(missing_layers),
            )
        )

    new_ref = any("新增" in line and _line_has_test_ref(line) for line in lines)
    if not new_ref:
        violations.append(
            LintViolation(
                "cross-layer-new-test-missing",
                "跨层必列测试清单：必须写明新增用例落点（如 "
                "`新增用例：tests/...::test_...`）",
            )
        )
    return tuple(violations)


def _check_regression(sections: Sequence[_Section]) -> tuple[LintViolation, ...]:
    section = _find_section(sections, _REGRESSION_HEADING_RE)
    if section is None:
        return (
            LintViolation(
                "regression-missing",
                "缺少「回归影响面」小节：须列出可能被破坏的既有 AC/功能及验证方式；"
                "确认无影响时写「无」并说明理由",
            ),
        )

    content = _meaningful(section.body)
    if not content:
        return (
            LintViolation(
                "regression-empty",
                "「回归影响面」小节为空：确认无影响时写「无」并说明理由",
            ),
        )
    if _only_none(content):
        return (
            LintViolation(
                "regression-no-reason",
                "「回归影响面」写「无」时必须说明理由（如「无（仅改提示词与测试）」）",
            ),
        )
    return ()


def _check_ac(
    sections: Sequence[_Section], max_ac: int
) -> tuple[LintViolation, ...]:
    section = _find_section(sections, _AC_HEADING_RE)
    if section is None:
        return (
            LintViolation(
                "ac-missing",
                "缺少「验收标准 (AC)」小节，无法校验 AC 数量与映射",
            ),
        )

    items = _iter_ac_items(section.body)
    if not items:
        return (
            LintViolation(
                "ac-empty",
                "「验收标准 (AC)」为空：请用列表逐条写出可验收的 AC",
            ),
        )

    violations: list[LintViolation] = []
    if len(items) > max_ac:
        violations.append(
            LintViolation(
                "ac-limit",
                f"AC 上限 ≤ {max_ac} 条：当前 {len(items)} 条；"
                f"一次交付无法在 ≤{max_ac} 条 AC 内闭环时必须拆成可独立交付验收的小步迭代"
                "（大需求拆小步）",
            )
        )

    unmapped: list[int] = []
    for index, item in enumerate(items, start=1):
        if not (_TEST_REF_RE.search(item) or _MANUAL_REF_RE.search(item)):
            unmapped.append(index)
    if unmapped:
        violations.append(
            LintViolation(
                "ac-unmapped",
                "无法映射的 AC：第 "
                + "、".join(str(index) for index in unmapped)
                + " 条缺少 `tests/...::test_...` 或 `人工：...` 映射",
            )
        )
    return tuple(violations)


def lint_issue_body(body: str, *, max_ac: int = MAX_AC_ITEMS) -> LintResult:
    """校验 Issue 正文是否满足 PM 拆单的 5 条机械判据。

    参数
    ----
    body:
        GitHub Issue 正文（Markdown）。
    max_ac:
        AC 上限，默认 :data:`MAX_AC_ITEMS`（5）；仅供调用方显式收紧，不得放大
        到破坏仓库约定的值。

    返回
    ----
    :class:`LintResult`
        ``ok=False`` 时 ``reason`` 含全部不合格原因，且至少覆盖以下关键词之一：
        「AC 上限」「无法映射」「跨层必列测试清单」「回归影响面」。
    """
    if not isinstance(body, str):
        raise TypeError("body 必须是 str")
    if not 1 <= max_ac <= MAX_AC_ITEMS:
        raise ValueError(f"max_ac 必须在 1..{MAX_AC_ITEMS} 之间")

    sections = _split_sections(body)
    violations: list[LintViolation] = list(_check_ac(sections, max_ac))
    cross_violations = _check_cross_layer(body, sections)
    violations.extend(cross_violations)
    violations.extend(_check_regression(sections))

    if violations:
        return LintResult(
            ok=False,
            reason="；".join(v.message for v in violations),
            violations=tuple(violations),
        )
    return LintResult(ok=True, reason="OK")


__all__ = [
    "MAX_AC_ITEMS",
    "LintResult",
    "LintViolation",
    "lint_issue_body",
]
