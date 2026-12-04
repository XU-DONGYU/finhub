"""参数校验文案纯函数的单元测试（api/app.py）。"""
from __future__ import annotations

import pytest

from finhub.api.app import (
    _ctx_number,
    _describe_validation_error,
    _field_label,
    _join_field,
    _reason,
    validation_error_message,
)


class _FakeRequestValidationError:
    """只实现 errors() 的测试替身，避免构造真实 FastAPI 请求。"""

    def __init__(self, errors: list[object], *, explode: bool = False) -> None:
        self._errors = errors
        self._explode = explode

    def errors(self) -> list[object]:
        if self._explode:
            raise RuntimeError("errors() exploded")
        return list(self._errors)


def test_field_label_nested_list_item() -> None:
    assert _field_label(("body", "stop_losses", 0)) == "破网止损列表第 1 项"


def test_field_label_nested_list_second_item_is_one_based() -> None:
    # pydantic 的 loc 从 0 开始，文案必须转换成人能读懂的 1-based 序号。
    assert _field_label(("body", "stop_losses", 1)) == "破网止损列表第 2 项"


def test_field_label_unknown_field_falls_back_to_name() -> None:
    assert _field_label(("query", "unknown_x")) == "unknown_x"


def test_field_label_path_param() -> None:
    assert _field_label(("path", "job_id")) == "任务编号"


def test_field_label_location_only_and_empty() -> None:
    assert _field_label(("body",)) == "请求体"
    assert _field_label(()) == "参数"
    assert _field_label(None) == "参数"


def test_join_field_ascii_suffix_adds_space() -> None:
    assert _join_field("指数 A", "不能为空") == "指数 A 不能为空"
    assert _join_field("代码", "不能为空") == "代码不能为空"


def test_ctx_number_excludes_bool_and_formats_float() -> None:
    assert _ctx_number({"ge": True}, "ge") is None
    assert _ctx_number({"ge": 1.0}, "ge") == "1"
    assert _ctx_number({"ge": 1.5}, "ge") == "1.5"
    assert _ctx_number({"ge": "1"}, "ge") is None
    assert _ctx_number(None, "ge") is None


def test_reason_string_too_short_blank_input() -> None:
    error = {
        "type": "string_too_short",
        "input": "  ",
        "ctx": {"min_length": 1},
    }
    assert _reason(error) == "不能为空"


def test_reason_string_too_short_with_min_length() -> None:
    error = {
        "type": "string_too_short",
        "input": "a",
        "ctx": {"min_length": 2},
    }
    assert _reason(error) == "长度不能少于 2 个字符"


@pytest.mark.parametrize(
    ("error", "expected"),
    [
        ({"type": "missing"}, "不能为空"),
        (
            {"type": "string_too_short", "input": "a", "ctx": {"min_length": 1}},
            "不能为空",
        ),
        ({"type": "string_too_long", "ctx": {"max_length": 4}}, "长度不能超过 4 个字符"),
        ({"type": "string_too_long"}, "长度超出限制"),
        ({"type": "greater_than_equal", "ctx": {"ge": 1.0}}, "必须大于等于 1"),
        ({"type": "greater_than", "ctx": {"gt": 0.5}}, "必须大于 0.5"),
        ({"type": "less_than_equal", "ctx": {"le": 0.3}}, "必须小于等于 0.3"),
        ({"type": "less_than", "ctx": {"lt": 2}}, "必须小于 2"),
        ({"type": "too_short", "ctx": {"min_length": 1}}, "至少需要 1 项"),
        ({"type": "too_short"}, "数量太少"),
        ({"type": "too_long", "ctx": {"max_length": 4}}, "最多允许 4 项"),
        ({"type": "too_long"}, "数量超出限制"),
        ({"type": "multiple_of", "ctx": {"multiple_of": 5}}, "必须是 5 的倍数"),
        ({"type": "multiple_of"}, "取值不合法"),
        ({"type": "string_pattern_mismatch"}, "格式不正确"),
        ({"type": "bytes_type"}, "必须是字符串"),
        ({"type": "bool_type"}, "必须是布尔值"),
        ({"type": "list_type"}, "必须是数组"),
        ({"type": "dict_type"}, "必须是对象"),
        ({"type": "enum"}, "取值不在允许范围内"),
        ({"type": "date_type"}, "必须是合法日期"),
        ({"type": "int_parsing"}, "必须是整数"),
        ({"type": "float_parsing"}, "必须是数字"),
        ({"type": "value_error"}, "取值不合法"),
        ({"type": "unknown_type"}, "不合法"),
    ],
)
def test_reason_types(error: dict, expected: str) -> None:
    assert _reason(error) == expected


def test_describe_json_invalid() -> None:
    assert (
        _describe_validation_error({"type": "json_invalid", "loc": ("body", 0)})
        == "请求体不是合法的 JSON"
    )


def test_describe_non_dict() -> None:
    assert _describe_validation_error("boom") == "参数不合法"


def test_validation_error_message_appends_count() -> None:
    exc = _FakeRequestValidationError(
        [
            {
                "type": "string_too_short",
                "loc": ("body", "code"),
                "input": "",
                "ctx": {"min_length": 2},
            },
            {
                "type": "greater_than_equal",
                "loc": ("body", "capital"),
                "input": 1,
                "ctx": {"ge": 1000},
            },
        ]
    )
    assert validation_error_message(exc) == (  # type: ignore[arg-type]
        "参数校验失败：代码不能为空（共 2 项参数不合法）"
    )


def test_validation_error_message_empty_errors() -> None:
    exc = _FakeRequestValidationError([])
    assert validation_error_message(exc) == "参数校验失败：请求参数不合法"  # type: ignore[arg-type]


def test_validation_error_message_never_raises() -> None:
    exc = _FakeRequestValidationError([], explode=True)
    assert validation_error_message(exc) == "参数校验失败：请求参数不合法"  # type: ignore[arg-type]
