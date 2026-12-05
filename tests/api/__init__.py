"""API 层测试包。

``tests/`` 根目录没有 ``__init__.py``；在 pytest 默认的 prepend 导入模式下，
显式声明本目录为包后，``tests/api/test_overlap_empty_state.py`` 的模块名是
``api.test_overlap_empty_state``，而 ``tests/test_overlap_empty_state.py`` 仍是
顶层 ``test_overlap_empty_state``，两者不会互相覆盖（``pytest tests/ -q`` 已
验证无 ``import file mismatch``）。
"""
