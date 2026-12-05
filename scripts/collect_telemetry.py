#!/usr/bin/env python3
"""只读运行态遥测与离线引擎基准采样器（供首席软件架构师消费）。

设计约束：
- 仅使用 Python 标准库（可选本地导入 ``finhub.backtest5m.engine`` 做微基准）；
- 零网络请求、零密钥/环境变量敏感内容打印；
- 所有 SQLite 读取强制使用 ``mode=ro`` 只读 URI，库文件不存在时安全返回 ``offline_no_db``，
  绝不新建或修改任何数据库文件。
"""
from __future__ import annotations

import argparse
import ast
import json
import os
import re
import sqlite3
import sys
import time
import tracemalloc
from pathlib import Path
from typing import Any

MEMORY_LIMIT_MB = 700
_FORBIDDEN_BACKTEST5M_IMPORTS = ("core", "services", "sources", "web")


def _default_repo_root() -> Path:
    return Path(__file__).resolve().parents[1]


def _file_line_count(path: Path) -> int:
    try:
        with path.open("r", encoding="utf-8", errors="ignore") as fh:
            return sum(1 for _ in fh)
    except OSError:
        return 0


def _check_backtest5m_isolation(pkg_dir: Path) -> bool:
    """确认 src/finhub/backtest5m/ 内没有任何向主业务层的导入。"""
    if not pkg_dir.exists():
        return True
    for py_file in pkg_dir.rglob("*.py"):
        try:
            tree = ast.parse(py_file.read_text(encoding="utf-8", errors="ignore"))
        except SyntaxError:
            continue
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    for forbidden in _FORBIDDEN_BACKTEST5M_IMPORTS:
                        if alias.name == f"finhub.{forbidden}" or alias.name.startswith(f"finhub.{forbidden}."):
                            return False
            elif isinstance(node, ast.ImportFrom):
                mod = node.module or ""
                if node.level == 0:
                    for forbidden in _FORBIDDEN_BACKTEST5M_IMPORTS:
                        if mod == f"finhub.{forbidden}" or mod.startswith(f"finhub.{forbidden}."):
                            return False
                    if mod == "finhub":
                        for alias in node.names:
                            if alias.name in _FORBIDDEN_BACKTEST5M_IMPORTS:
                                return False
                else:
                    head = mod.split(".", 1)[0]
                    if head in _FORBIDDEN_BACKTEST5M_IMPORTS:
                        return False
                    # ``from .. import core`` / ``from ... import services`` 没有
                    # module 名，但别名本身就会把主业务层拉进独立包。
                    if node.level >= 2 and not mod:
                        for alias in node.names:
                            if alias.name in _FORBIDDEN_BACKTEST5M_IMPORTS:
                                return False
    return True


def collect_codebase_stats(repo_root: Path, top_n: int = 10) -> dict[str, Any]:
    src_pkg = repo_root / "src" / "finhub"
    files: list[dict[str, Any]] = []
    if src_pkg.exists():
        for item in src_pkg.rglob("*"):
            if not item.is_file():
                continue
            if "__pycache__" in item.parts or item.suffix == ".pyc":
                continue
            rel = item.relative_to(repo_root).as_posix()
            files.append({"path": rel, "lines": _file_line_count(item)})
    files.sort(key=lambda row: (-row["lines"], row["path"]))
    return {
        "total_source_files": len(files),
        "top_files": files[:top_n],
        "backtest5m_isolated": _check_backtest5m_isolation(src_pkg / "backtest5m"),
    }


def collect_engine_benchmark(repo_root: Path, *, trials: int = 12, days: int = 60) -> dict[str, Any]:
    src_dir = repo_root / "src"
    if str(src_dir) not in sys.path:
        sys.path.insert(0, str(src_dir))
    try:
        from finhub.backtest5m import engine
    except Exception as exc:  # noqa: BLE001
        return {"status": "unavailable", "error": str(exc)}

    bars: list[dict[str, Any]] = []
    price = 10.0
    for d in range(days):
        day = f"2026-{(d // 20) % 12 + 1:02d}-{d % 20 + 1:02d}"
        for b in range(48):
            step = ((d * 48 + b) % 17 - 8) * 0.015
            o = max(6.0, price)
            c = max(6.0, o + step)
            h = max(o, c) + 0.02
            low_v = max(5.5, min(o, c) - 0.02)
            price = c
            bars.append(
                {
                    "timestamp": f"{day} {9 + (b // 12):02d}:{(b % 12) * 5:02d}:00",
                    "trading_day": day,
                    "open": o,
                    "high": h,
                    "low": low_v,
                    "close": c,
                    "volume": 10000.0,
                }
            )
    grid_dict = {
        "capital": 100_000.0,
        "shares_per_grid": 100,
        "gap_pct": 1.5,
        "levels": [round(7.0 * (1.015**i), 3) for i in range(40)],
    }

    tracemalloc.start()
    t0 = time.perf_counter()
    try:
        prepared = engine.prepare_bars(bars) if hasattr(engine, "prepare_bars") else bars
        for _ in range(trials):
            engine.run_backtest(
                prepared,
                grid_dict,
                0.025,
                5.0,
                stop_loss_pct=5.0,
                slippage_pct=0.05,
                max_positions=8,
                price_limit_pct=9.9,
                record_trades=False,
                daily_equity_only=True,
            )
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        _cur, peak_bytes = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()

    per_trial_ms = elapsed_ms / max(trials, 1)
    # 估算等效 14 窗口 × 24 试验 TPE 耗时（按 2880 bars/4224 bars 比例线性换算）
    est_14fold_tpe_sec = round((per_trial_ms * 24 * 14 / 1000.0) * (4224.0 / max(len(bars), 1)), 2)
    return {
        "status": "ok",
        "trials": trials,
        "bars_per_trial": len(bars),
        "elapsed_ms": round(elapsed_ms, 2),
        "per_trial_ms": round(per_trial_ms, 2),
        "est_14fold_tpe_sec": est_14fold_tpe_sec,
        "peak_tracemalloc_mb": round(peak_bytes / (1024 * 1024), 2),
        "memory_limit_mb": MEMORY_LIMIT_MB,
    }


def _open_ro(path: Path) -> sqlite3.Connection:
    """以只读 URI 打开 SQLite，且不对目标库产生任何附属文件。

    ``mode=ro`` 本身不会写主库，但若目标库是 WAL 模式且 ``-wal``/``-shm``
    已被正常关闭清理，SQLite 仍会为只读连接重新创建这两个附属文件。遥测是
    旁路采样，不能反向影响被测服务，因此无附属文件时追加 ``immutable=1``；
    若服务仍在运行、附属文件已存在，则继续用 ``mode=ro`` 以读取最新已提交
    数据（此时不会新增文件）。
    """
    resolved = path.expanduser().resolve()
    sidecars = (Path(f"{resolved}-wal"), Path(f"{resolved}-shm"))
    suffix = "mode=ro" if any(item.exists() for item in sidecars) else "mode=ro&immutable=1"
    return sqlite3.connect(f"{resolved.as_uri()}?{suffix}", uri=True, timeout=5)


def _table_exists(conn: sqlite3.Connection, table: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)
    ).fetchone()
    return row is not None


def _read_finhub_db(db_path: Path) -> dict[str, Any]:
    if not db_path.exists() or not db_path.is_file():
        return {"status": "offline_no_db", "path": db_path.name}
    size_mb = round(db_path.stat().st_size / (1024 * 1024), 2)
    try:
        conn = _open_ro(db_path)
    except sqlite3.Error as exc:
        return {"status": "error", "size_mb": size_mb, "error": str(exc)}
    try:
        counts: dict[str, int] = {}
        for table in ("instrument", "bar_daily", "screen_run", "job_run"):
            if _table_exists(conn, table):
                counts[table] = int(conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0])

        jobs_summary: dict[str, Any] = {"recent_total": 0, "failed": 0, "success": 0}
        if _table_exists(conn, "job_run"):
            rows = conn.execute(
                "SELECT status FROM job_run ORDER BY id DESC LIMIT 20"
            ).fetchall()
            jobs_summary["recent_total"] = len(rows)
            jobs_summary["failed"] = sum(1 for (st,) in rows if st == "failed")
            jobs_summary["success"] = sum(1 for (st,) in rows if st == "success")

        unhealthy_sources: list[dict[str, Any]] = []
        if _table_exists(conn, "source_status"):
            rows = conn.execute(
                "SELECT name, ok, last_error FROM source_status WHERE ok=0"
            ).fetchall()
            for name, ok, last_error in rows:
                unhealthy_sources.append(
                    {
                        "name": str(name),
                        "ok": bool(ok),
                        "error": str(last_error or "")[:120],
                    }
                )
        return {
            "status": "ok",
            "size_mb": size_mb,
            "counts": counts,
            "recent_jobs": jobs_summary,
            "unhealthy_sources": unhealthy_sources,
        }
    except sqlite3.Error as exc:
        return {"status": "error", "size_mb": size_mb, "error": str(exc)}
    finally:
        conn.close()


def _read_intraday_db(cache_path: Path) -> dict[str, Any]:
    if not cache_path.exists() or not cache_path.is_file():
        return {"status": "offline_no_db", "path": cache_path.name}
    size_mb = round(cache_path.stat().st_size / (1024 * 1024), 2)
    try:
        conn = _open_ro(cache_path)
    except sqlite3.Error as exc:
        return {"status": "error", "size_mb": size_mb, "error": str(exc)}
    try:
        if not _table_exists(conn, "bars"):
            return {"status": "missing_bars_table", "size_mb": size_mb}
        total_rows = int(conn.execute("SELECT COUNT(*) FROM bars").fetchone()[0])
        codes_5m = int(
            conn.execute("SELECT COUNT(DISTINCT code) FROM bars WHERE frequency='5'").fetchone()[0]
        )
        return {
            "status": "ok",
            "size_mb": size_mb,
            "total_bars": total_rows,
            "distinct_5m_codes": codes_5m,
        }
    except sqlite3.Error as exc:
        return {"status": "error", "size_mb": size_mb, "error": str(exc)}
    finally:
        conn.close()


def collect_north_star_stats(repo_root: Path) -> dict[str, Any]:
    ns_path = repo_root / "docs" / "product" / "NORTH_STAR.md"
    if not ns_path.exists():
        return {"status": "missing"}
    text = ns_path.read_text(encoding="utf-8")
    stage_b_match = re.search(
        r"##\s*Stage B.*?(?=\n##\s*Stage C|\Z)", text, flags=re.DOTALL
    )
    if not stage_b_match:
        return {"status": "no_stage_b"}
    block = stage_b_match.group(0)
    remaining = len(re.findall(r"^\s*-\s*\[\s\]", block, flags=re.MULTILINE))
    completed = len(re.findall(r"^\s*-\s*\[[xX]\]", block, flags=re.MULTILINE))
    return {
        "status": "ok",
        "active_stage": "Stage B",
        "completed": completed,
        "remaining": remaining,
    }


def evaluate_strategic_shift(
    *,
    consecutive_sleeps: int,
    stage_b_completed: int,
    stage_b_remaining: int,
    stage_b_open_work: int,
    high_blockers: int,
) -> dict[str, Any]:
    """判定是否满足战略换挡的三条件，避免只靠提示词口头约束。

    条件（三者同时满足）：
    1. 架构师连续 ``>= 2`` 次主动巡检输出 ``NO_HIGH_IMPACT_PROPOSAL``；
    2. Stage B 已全部完成（``remaining == 0``），或剩余条目均已有 OPEN
       Issue/PR 在推进（``open_work >= remaining``）；
    3. 不存在未解决的 High 级反馈或 ``needs-arch`` 阻塞单。
    """
    values = {
        "consecutive_sleeps": consecutive_sleeps,
        "stage_b_completed": stage_b_completed,
        "stage_b_remaining": stage_b_remaining,
        "stage_b_open_work": stage_b_open_work,
        "high_blockers": high_blockers,
    }
    negative = [name for name, value in values.items() if value < 0]
    if negative:
        raise ValueError(f"战略换挡计数不得为负：{', '.join(negative)}")

    stage_b_saturated = stage_b_remaining == 0 or (
        stage_b_remaining > 0 and stage_b_open_work >= stage_b_remaining
    )
    reasons: list[str] = []
    if consecutive_sleeps < 2:
        reasons.append("sleep-streak<2")
    if not stage_b_saturated:
        reasons.append("stage-b-not-saturated")
    if high_blockers > 0:
        reasons.append("high-blockers-open")

    return {
        "eligible": not reasons,
        "consecutive_sleeps": consecutive_sleeps,
        "stage_b_completed": stage_b_completed,
        "stage_b_remaining": stage_b_remaining,
        "stage_b_open_work": stage_b_open_work,
        "stage_b_saturated": stage_b_saturated,
        "high_blockers": high_blockers,
        "reasons": reasons,
    }


def collect_all(
    repo_root: Path,
    *,
    data_dir: Path | None = None,
    intraday_cache: Path | None = None,
    skip_bench: bool = False,
    sleep_streak: int | None = None,
    stage_b_open_work: int = 0,
    high_blockers: int = 0,
) -> dict[str, Any]:
    resolved_root = repo_root.resolve()
    resolved_data_dir = (
        data_dir
        if data_dir is not None
        else Path(os.environ.get("FINHUB_DATA_DIR") or (resolved_root / "data"))
    )
    resolved_intraday = (
        intraday_cache
        if intraday_cache is not None
        else Path(
            os.environ.get("FINHUB_INTRADAY_CACHE")
            or (resolved_data_dir / "intraday.sqlite3")
        )
    )
    north_star = collect_north_star_stats(resolved_root)
    if sleep_streak is None:
        strategic_shift: dict[str, Any] = {"status": "not_requested"}
    elif north_star.get("status") != "ok":
        strategic_shift = {
            "status": "unavailable",
            "error": f"north-star:{north_star.get('status')}",
        }
    else:
        strategic_shift = {
            "status": "ok",
            **evaluate_strategic_shift(
                consecutive_sleeps=sleep_streak,
                stage_b_completed=int(north_star["completed"]),
                stage_b_remaining=int(north_star["remaining"]),
                stage_b_open_work=stage_b_open_work,
                high_blockers=high_blockers,
            ),
        }
    return {
        "codebase": collect_codebase_stats(resolved_root),
        "engine_benchmark": (
            {"status": "skipped"} if skip_bench else collect_engine_benchmark(resolved_root)
        ),
        "runtime_db": {
            "finhub_db": _read_finhub_db(resolved_data_dir / "finhub.db"),
            "intraday_cache": _read_intraday_db(resolved_intraday),
        },
        "north_star": north_star,
        "strategic_shift": strategic_shift,
    }


def render_markdown(report: dict[str, Any]) -> str:
    cb = report["codebase"]
    bench = report["engine_benchmark"]
    fdb = report["runtime_db"]["finhub_db"]
    icache = report["runtime_db"]["intraday_cache"]
    ns = report["north_star"]

    lines = [
        "## Runtime Telemetry & Codebase Snapshot",
        "",
        "### 1. Codebase Footprint & Isolation",
        f"- Total source files under `src/finhub/`: {cb['total_source_files']}",
        f"- `src/finhub/backtest5m/` isolation clean: `{cb['backtest5m_isolated']}`",
        "- Top largest files:",
    ]
    for item in cb["top_files"][:8]:
        lines.append(f"  - `{item['path']}` ({item['lines']} lines)")

    lines.extend(["", "### 2. Offline 5m Engine Micro-Benchmark"])
    if bench.get("status") == "ok":
        lines.extend(
            [
                f"- Synthetic workload: `{bench['trials']}` trials × `{bench['bars_per_trial']}` 5m bars",
                f"- Total elapsed: `{bench['elapsed_ms']} ms` (`{bench['per_trial_ms']} ms/trial`), est. 14-fold TPE: `{bench['est_14fold_tpe_sec']} s`",
                f"- Python peak tracemalloc: `{bench['peak_tracemalloc_mb']} MB` (service `MemoryMax={bench['memory_limit_mb']} MB`)",
            ]
        )
    else:
        lines.append(f"- Status: `{bench.get('status')}` ({bench.get('error', '')})")

    lines.extend(["", "### 3. Read-Only Runtime DB Health"])
    if fdb.get("status") == "ok":
        jobs = fdb["recent_jobs"]
        lines.extend(
            [
                f"- `finhub.db`: size `{fdb['size_mb']} MB`, counts `{fdb['counts']}`",
                f"- Recent jobs (last {jobs['recent_total']}): success `{jobs['success']}`, failed `{jobs['failed']}`",
                f"- Unhealthy sources (`ok=0`): `{len(fdb['unhealthy_sources'])}`",
            ]
        )
    else:
        lines.append(f"- `finhub.db`: `{fdb.get('status')}`")

    if icache.get("status") == "ok":
        lines.append(
            f"- `intraday.sqlite3`: size `{icache['size_mb']} MB`, `{icache['distinct_5m_codes']}` 5m codes, `{icache['total_bars']}` bar rows"
        )
    else:
        lines.append(f"- `intraday.sqlite3`: `{icache.get('status')}`")

    lines.extend(["", "### 4. North Star Progress (`docs/product/NORTH_STAR.md`)"])
    if ns.get("status") == "ok":
        lines.append(
            f"- Active stage `{ns['active_stage']}`: completed `{ns['completed']}`, remaining `{ns['remaining']}`"
        )
    else:
        lines.append(f"- Status: `{ns.get('status')}`")

    shift = report.get("strategic_shift") or {}
    if shift.get("status") == "ok":
        lines.extend(
            [
                "",
                "### 5. Strategic Shift Gate",
                f"- Consecutive sleeps: `{shift['consecutive_sleeps']}` (need `>=2`)",
                f"- Stage B saturated: `{shift['stage_b_saturated']}` "
                f"(remaining `{shift['stage_b_remaining']}`, open work `{shift['stage_b_open_work']}`)",
                f"- High blockers: `{shift['high_blockers']}`",
                f"- Eligible: `{shift['eligible']}`"
                + (f" (reasons: `{', '.join(shift['reasons'])}`)" if shift["reasons"] else ""),
            ]
        )

    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Collect read-only runtime telemetry and benchmark stats.")
    parser.add_argument("--repo-root", type=Path, default=_default_repo_root())
    parser.add_argument("--data-dir", type=Path, default=None)
    parser.add_argument("--intraday-cache", type=Path, default=None)
    parser.add_argument("--skip-bench", action="store_true")
    parser.add_argument("--json", action="store_true", dest="as_json")
    parser.add_argument(
        "--sleep-streak",
        type=int,
        default=None,
        help="架构师连续输出 NO_HIGH_IMPACT_PROPOSAL 的次数；提供后启用战略换挡判定",
    )
    parser.add_argument(
        "--stage-b-open-work",
        type=int,
        default=0,
        help="Stage B 剩余条目中已有 OPEN Issue/PR 推进的数量",
    )
    parser.add_argument(
        "--high-blockers",
        type=int,
        default=0,
        help="未解决的 High 级 user-feedback / needs-arch 阻塞单数量",
    )
    args = parser.parse_args(argv)

    report = collect_all(
        args.repo_root,
        data_dir=args.data_dir,
        intraday_cache=args.intraday_cache,
        skip_bench=args.skip_bench,
        sleep_streak=args.sleep_streak,
        stage_b_open_work=args.stage_b_open_work,
        high_blockers=args.high_blockers,
    )
    if args.as_json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(render_markdown(report), end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
