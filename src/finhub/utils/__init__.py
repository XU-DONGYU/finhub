"""客户端/脚本共用的小工具。

本包不参与 Web 运行时依赖链：只依赖 Python 标准库与 ``requests``，不 import
任何 ``finhub.*`` 模块，也不被 ``api`` / ``services`` / ``core`` /
``parsing`` / ``sources`` / ``db`` 引用。当前提供 429/5xx 退避工具，供
``docs/product/USER_GUIDE.md`` 的批量脚本直接复用。
"""
