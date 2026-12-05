"""API 层测试包。

显式声明为包，使 ``tests/api/test_overlap_empty_state.py`` 与
``tests/test_overlap_empty_state.py`` 在 pytest 默认的 prepend 导入模式下拥有
不同模块名，避免同名测试文件互相覆盖。
"""
