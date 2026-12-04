"""PM Issue 拆单判据的纯函数校验。

对应 ``.agents/prompts/pm.md`` 第 3 条：

- 单个 Issue 的 AC 不超过 5 条；
- 每条 AC 必须映射到 ``tests/...::test_...`` 或 ``人工：...``；
- 跨 ``core`` / ``services`` / ``api`` / 前端改动时，必须列出受影响测试清单；
- 必须有非空的「回归影响面」小节，写「无」时必须说明理由。

模块只依赖 Python 标准库，不进入
``web -> api -> services -> core -> parsing/sources -> db`` 运行时依赖链，
也不被运行时模块引用。CLI 用法：

.. code-block:: bash

   python -m finhub.pm.issue_lint --body-file /tmp/issue.md
   # ok=true -> 0；判据不满足 -> 1；文件读取失败 -> 2
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Sequence

#: 单个 Issue 允许的 AC 上限（与 ``.agents/prompts/pm.md`` 保持一致）。
MAX_ACS = 5
#: 兼容更直观的命名；两者始终同值。
MAX_AC_ITEMS = MAX_ACS

#: 跨层判据覆盖的层；``web`` 对外展示为「前端」。
_LAYER_ORDER: tuple[str, ...] = ("core", "services", "api", "前端")

_HEADING_RE = re.compile(r"^(#{1,6})[ \t]+(.+?)[ \t]*$", re.MULTILINE)
_AC_HEADING_RE = re.compile(
    r"(?:验收标准|acceptance\s+criteria|(?<![A-Za-z])AC(?![A-Za-z]))",
    re.IGNORECASE,
)
_REGRESSION_HEADING_RE = re.compile(r"回归影响面")
_TEST_HEADING_RE = re.compile(
    r"(?:测试清单|受影响测试|测试影响|测试文件|回归测试|新增用例)"
)

_TEST_REF_RE = re.compile(
    r"tests/[A-Za-z0-9_./\-\[\]]+::test_[A-Za-z0-9_]+(?:\[[^\]\n]+\])?"
)
_NEW_TEST_REF_RE = re.compile(r"tests/[A-Za-z0-9_./\-]+\.py")
_MANUAL_REF_RE = re.compile(r"人工\s*[:：]\s*\S")
_LAYER_PATH_RE = re.compile(r"src/finhub/(core|services|api|web)/")
_LAYER_DECL_RE = re.compile(
    r"(?:涉及|改动|影响)(?:模块|层|范围|文件)\s*[:：]\s*([^\n]+)"
)
_LAYER_TOKEN_RE = re.compile(
    r"(?<![A-Za-z])(core|services|api|web|前端)(?![A-Za-z])", re.IGNORECASE
)
_LAYER_LABEL_RE = re.compile(
    r"^\s*(?:[-*+][ \t]+)?(?:\*\*|__)?`?"
    r"(core|services|api|web|前端)"
    r"`?(?:\*\*|__)?[ \t]*[:：]",
    re.IGNORECASE,
)
_FENCE_RE = re.compile(r"^\s*(```+|~~~+)")
_CHECKBOX_RE = re.compile(
    r"^\s{0,3}[-*+]\s+\[[ xX]\]\s+(?P<content>.+\S)\s*$"
)

_AC_ITEM_RE = re.compile(
    r"^(?P<indent>[ \t]*)"
    r"(?:[-*+][ \t]+(?:\[[ xX]\][ \t]+)?"
    r"|\d+[.)、][ \t]+"
    r"|(?:\*\*)?AC\d+(?:\*\*)?[ \t]*[:：.\-]?[ \t]*)"
    r"(?P<content>.+\S)[ \t]*$",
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
    """拆单判据校验结果。

    ``ok=True`` 时 ``reason`` 为 ``"OK"``；否则 ``reason`` 是全部 violation
    的拼接，便于调用方直接打印，也便于测试断言关键词。``ac_count`` 始终返回
    解析到的 AC 数量，便于 PM 自检与 CLI 输出。
    """

    ok: bool
    reason: str = ""
    ac_count: int = 0
    violations: tuple[LintViolation, ...] = ()

    @property
    def codes(self) -> tuple[str, ...]:
        return tuple(v.code for v in self.violations)

    def __bool__(self) -> bool:  # pragma: no cover - 语义糖，便于 `if result:`
        return self.ok


@dataclass(frozen=True)
class _Section:
    level: int
    title: str
    body: str
    start: int
    end: int


def _strip_fenced_code(text: str) -> str:
    """移除围栏代码块，避免示例/模板里的 AC 被当成真实条目。"""
    kept: list[str] = []
    fence: str | None = None
    for line in text.splitlines():
        match = _FENCE_RE.match(line)
        if match:
            marker = match.group(1)
            if fence is None:
                fence = marker[0]
                continue
            if marker[0] == fence:
                fence = None
                continue
        if fence is None:
            kept.append(line)
    return "\n".join(kept)


def _split_sections(text: str) -> tuple[_Section, ...]:
    """按 Markdown 标题切分正文；子标题内容归入父标题，直到同级/更高级标题。"""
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


def _fallback_checkbox_items(text: str) -> tuple[str, ...]:
    """没有显式 AC 标题时，兼容只用复选框列验收项的旧模板。"""
    return tuple(
        match.group("content").strip()
        for line in text.splitlines()
        if (match := _CHECKBOX_RE.match(line))
    )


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
    """判断是否只是「无 / 无影响 / none / n/a」而没有理由。"""
    compact = re.sub(r"[\s。；;.!！,，:：]", "", text).lower()
    return compact in {"无", "无影响", "无回归", "无风险", "none", "na", "n/a"}


def _mask_sections(
    text: str,
    sections: Sequence[_Section],
    pattern: re.Pattern[str],
) -> str:
    """把匹配标题的整段（含子标题）替换为空，用于排除非改动声明小节。"""
    ranges = sorted(
        (section.start, section.end)
        for section in sections
        if pattern.search(section.title)
    )
    if not ranges:
        return text
    merged: list[tuple[int, int]] = []
    for start, end in ranges:
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        else:
            merged.append((start, end))
    parts: list[str] = []
    cursor = 0
    for start, end in merged:
        parts.append(text[cursor:start])
        cursor = end
    parts.append(text[cursor:])
    return "\n".join(parts)


def _detect_layers(body: str, sections: Sequence[_Section]) -> tuple[str, ...]:
    """只从改动声明判定跨层，避免「回归影响面」提到其它层造成误判。"""
    change_text = _mask_sections(body, sections, _REGRESSION_HEADING_RE)
    change_sections = _split_sections(change_text)
    layers: set[str] = set()
    for match in _LAYER_PATH_RE.finditer(change_text):
        layer = match.group(1)
        layers.add("前端" if layer == "web" else layer)

    for match in _LAYER_DECL_RE.finditer(change_text):
        declaration = match.group(1)
        for token in _LAYER_TOKEN_RE.finditer(declaration):
            value = token.group(1).lower()
            layers.add("前端" if value in {"web", "前端"} else value)

    # 「## 改动范围 / ## 涉及层」小节里只写层名（不带 src 路径）也要识别。
    for section in change_sections:
        if not re.search(r"(?:改动|涉及|影响).*(?:范围|层|模块)", section.title):
            continue
        for token in _LAYER_TOKEN_RE.finditer(section.body):
            value = token.group(1).lower()
            layers.add("前端" if value in {"web", "前端"} else value)

    return tuple(layer for layer in _LAYER_ORDER if layer in layers)


def _line_has_test_ref(line: str) -> bool:
    """层名与测试引用必须在同一行，禁止借用下一层/下一行用例。"""
    return _TEST_REF_RE.search(line) is not None


def _line_has_new_test_ref(line: str) -> bool:
    """新增落点同样必须与「新增」同行（兼容只给测试文件路径）。"""
    return bool(_TEST_REF_RE.search(line) or _NEW_TEST_REF_RE.search(line))


def _line_declares_layer(line: str, layer: str) -> bool:
    """只认行首的层标签，避免 ``test_api.py`` 之类文件名误归属到 api 层。"""
    match = _LAYER_LABEL_RE.match(line)
    if match is None:
        return False
    value = match.group(1).lower()
    declared = "前端" if value in {"web", "前端"} else value
    return declared == layer


def _check_cross_layer(
    body: str, sections: Sequence[_Section]
) -> tuple[LintViolation, ...]:
    layers = _detect_layers(body, sections)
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

    # 兼容旧格式：测试清单未标层时不强制逐层；一旦标层，就必须每层都有用例。
    labeled_layers = [
        layer
        for layer in layers
        if any(
            _line_declares_layer(line, layer) and _line_has_test_ref(line)
            for line in lines
        )
    ]
    if labeled_layers:
        missing_layers = [
            layer for layer in layers if layer not in labeled_layers
        ]
        if missing_layers:
            violations.append(
                LintViolation(
                    "cross-layer-layer-missing",
                    "跨层必列测试清单：以下层缺少回归用例映射："
                    + "、".join(missing_layers),
                )
            )

    new_ref = any(
        "新增" in line and _line_has_new_test_ref(line) for line in lines
    )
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
                "「回归影响面」小节不能为空：确认无影响时写「无」并说明理由",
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
    text: str, sections: Sequence[_Section], max_ac: int
) -> tuple[tuple[LintViolation, ...], int]:
    section = _find_section(sections, _AC_HEADING_RE)
    items = _iter_ac_items(section.body) if section is not None else ()
    if not items:
        items = _fallback_checkbox_items(text)
    if not items:
        return (
            LintViolation(
                "ac-missing" if section is None else "ac-empty",
                "未找到「验收标准 (AC)」条目，无法校验拆单粒度"
                if section is None
                else "「验收标准 (AC)」为空：请用列表逐条写出可验收的 AC",
            ),
        ), 0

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
    return tuple(violations), len(items)


def lint_issue_body(body: str, *, max_ac: int = MAX_ACS) -> LintResult:
    """按 ``.agents/prompts/pm.md`` 第 3 条校验 Issue 正文。

    参数
    ----
    body:
        GitHub Issue 正文（Markdown）。
    max_ac:
        AC 上限，默认 :data:`MAX_ACS`（5）；仅供调用方显式收紧，必须在
        ``1..5``，不得放大到破坏仓库约定。

    返回
    ----
    :class:`LintResult`
        ``ok=False`` 时 ``reason`` 含全部不合格原因，且至少覆盖以下关键词之一：
        「AC 上限」「无法映射」「跨层必列测试清单」「回归影响面」。
    """
    if not isinstance(body, str):
        raise TypeError("body 必须是 str")
    if not 1 <= max_ac <= MAX_ACS:
        raise ValueError(f"max_ac 必须在 1..{MAX_ACS} 之间")

    text = _strip_fenced_code(body)
    sections = _split_sections(text)
    ac_violations, ac_count = _check_ac(text, sections, max_ac)
    violations: list[LintViolation] = list(ac_violations)
    violations.extend(_check_cross_layer(text, sections))
    violations.extend(_check_regression(sections))

    if violations:
        return LintResult(
            ok=False,
            reason="；".join(v.message for v in violations),
            ac_count=ac_count,
            violations=tuple(violations),
        )
    return LintResult(ok=True, reason="OK", ac_count=ac_count)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m finhub.pm.issue_lint",
        description="校验 PM Issue 正文是否满足拆单收敛判据",
    )
    parser.add_argument(
        "--body-file",
        required=True,
        type=Path,
        help="Issue 正文 Markdown 文件路径",
    )
    args = parser.parse_args(argv)
    try:
        body = args.body_file.read_text(encoding="utf-8")
    except OSError as exc:
        print(
            json.dumps(
                {"ok": False, "reason": f"无法读取 Issue 正文: {exc}"},
                ensure_ascii=False,
            )
        )
        return 2

    result = lint_issue_body(body)
    print(
        json.dumps(
            {
                "ok": result.ok,
                "reason": result.reason,
                "ac_count": result.ac_count,
                "codes": list(result.codes),
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0 if result.ok else 1


if __name__ == "__main__":  # pragma: no cover - CLI 入口
    sys.exit(main())


__all__ = [
    "MAX_ACS",
    "MAX_AC_ITEMS",
    "LintResult",
    "LintViolation",
    "lint_issue_body",
    "main",
]
