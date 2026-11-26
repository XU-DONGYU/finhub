"""完全独立的 5 分钟历史回测与参数高原模块。

本包刻意与 ``finhub.core`` / ``finhub.services`` / ``finhub.web`` /
``finhub.sources`` 解耦：顶层只依赖标准库、pydantic 与 fastapi，可选依赖
（optuna / quantstats / pandas / numpy）在函数内部延迟导入。行情只读本地
SQLite 缓存 ``data/intraday.sqlite3``（可用 ``FINHUB_INTRADAY_CACHE`` 覆盖），
不发起任何网络请求。

主要入口：

- :mod:`finhub.backtest5m.data`      只读 SQLite 行情缓存
- :mod:`finhub.backtest5m.grid`      ATR14 / 60 日区间 / 等比网格
- :mod:`finhub.backtest5m.engine`    事件驱动回测（T+1、费用、印花税、涨跌停、止损、权益）
- :mod:`finhub.backtest5m.metrics`   指标与聚合
- :mod:`finhub.backtest5m.optimizer` optuna TPE 参数搜索（缺包退化网格）
- :mod:`finhub.backtest5m.report`    自包含 HTML 绩效报告（可选 quantstats）
- :mod:`finhub.backtest5m.service`   run_single / run_plateau / run_optimize 编排
- :mod:`finhub.backtest5m.router`    FastAPI APIRouter
"""
from __future__ import annotations

__all__ = ["__version__"]

__version__ = "1.0.0"
