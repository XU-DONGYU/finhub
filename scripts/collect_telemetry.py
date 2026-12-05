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
import shutil
import sqlite3
import subprocess
import sys
import time
import tracemalloc
from collections import Counter, deque
from collections.abc import Iterable
from datetime import date
from pathlib import Path
from typing import Any

MEMORY_LIMIT_MB = 700
_FORBIDDEN_BACKTEST5M_IMPORTS = ("core", "services", "sources", "web")
_LARGE_BAR_DAILY_MB = 200.0
_HOST_SERVICES = (
    "finhub.service",
    "finhub-screen.service",
    "finhub-track.service",
    "finhub-dragon.service",
    "finhub-backup.service",
)
_LOG_ALERT_RE = re.compile(
    r"(error|warn|warning|exception|traceback|failed|oom|killed)",
    flags=re.IGNORECASE,
)
_NGINX_STATUS_RE = re.compile(r'"[A-Z]+\s+[^"]*\s+HTTP/[0-9.]+"\s+(\d{3})\b')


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


def _table_columns(conn: sqlite3.Connection, table: str) -> set[str]:
    return {
        str(row[1])
        for row in conn.execute(f"PRAGMA table_info({table})").fetchall()
    }


def _read_finhub_db(
    db_path: Path, *, as_of_date: date | None = None
) -> dict[str, Any]:
    if not db_path.exists() or not db_path.is_file():
        return {"status": "offline_no_db", "path": db_path.name}
    size_mb = round(db_path.stat().st_size / (1024 * 1024), 2)
    try:
        conn = _open_ro(db_path)
    except sqlite3.Error as exc:
        return {"status": "error", "size_mb": size_mb, "error": str(exc)}
    try:
        counts: dict[str, int | None] = {}
        latest_bar_date: str | None = None
        for table in ("instrument", "bar_daily", "screen_run", "job_run"):
            if not _table_exists(conn, table):
                continue
            if table == "bar_daily" and size_mb > _LARGE_BAR_DAILY_MB:
                counts[table] = None
                if "date" in _table_columns(conn, "bar_daily"):
                    row = conn.execute("SELECT MAX(date) FROM bar_daily").fetchone()
                    latest_bar_date = str(row[0]) if row and row[0] else None
            else:
                counts[table] = int(conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0])

        latest_screen_run: dict[str, Any] | None = None
        if _table_exists(conn, "screen_run"):
            sr_cols = _table_columns(conn, "screen_run")
            if {"status", "finished_at", "data_as_of"}.issubset(sr_cols):
                row = conn.execute(
                    "SELECT status, finished_at, data_as_of FROM screen_run "
                    "WHERE status='success' ORDER BY id DESC LIMIT 1"
                ).fetchone()
                if row is None:
                    row = conn.execute(
                        "SELECT status, finished_at, data_as_of FROM screen_run "
                        "ORDER BY id DESC LIMIT 1"
                    ).fetchone()
                if row is not None:
                    latest_screen_run = {
                        "status": str(row[0] or ""),
                        "finished_at": str(row[1] or ""),
                        "data_as_of": str(row[2] or ""),
                    }

        jobs_summary: dict[str, Any] = {"recent_total": 0, "failed": 0, "success": 0}
        if _table_exists(conn, "job_run"):
            rows = conn.execute(
                "SELECT status FROM job_run ORDER BY id DESC LIMIT 20"
            ).fetchall()
            jobs_summary["recent_total"] = len(rows)
            jobs_summary["failed"] = sum(1 for (st,) in rows if st == "failed")
            jobs_summary["success"] = sum(1 for (st,) in rows if st == "success")

        unhealthy_sources: list[dict[str, Any]] = []
        stale_sources: list[dict[str, Any]] = []
        if _table_exists(conn, "source_status"):
            src_cols = _table_columns(conn, "source_status")
            if {"source_id", "stale", "error", "data_date"}.issubset(src_cols):
                ref_date = as_of_date or date.today()
                rows = conn.execute(
                    "SELECT source_id, name, kind, data_date, last_ok_at, stale, error "
                    "FROM source_status ORDER BY source_id"
                ).fetchall()
                for source_id, name, kind, data_date, _last_ok, stale, err in rows:
                    err_text = str(err or "").strip()
                    if int(stale or 0) != 0 or err_text:
                        unhealthy_sources.append(
                            {
                                "source_id": str(source_id),
                                "name": str(name),
                                "kind": str(kind or ""),
                                "stale": bool(stale),
                                "error": err_text[:120],
                            }
                        )
                    kind_str = str(kind or "")
                    date_str = str(data_date or "")[:10]
                    if kind_str == "legacy" or not date_str:
                        continue
                    try:
                        parsed = date.fromisoformat(date_str)
                    except ValueError:
                        continue
                    lag_days = (ref_date - parsed).days
                    threshold = 40 if "weight" in str(source_id).lower() else 5
                    if lag_days > threshold:
                        stale_sources.append(
                            {
                                "source_id": str(source_id),
                                "name": str(name),
                                "kind": kind_str,
                                "data_date": date_str,
                                "lag_days": lag_days,
                                "threshold_days": threshold,
                            }
                        )
            elif {"name", "ok", "last_error"}.issubset(src_cols):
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

        payload: dict[str, Any] = {
            "status": "ok",
            "size_mb": size_mb,
            "counts": counts,
            "recent_jobs": jobs_summary,
            "unhealthy_sources": unhealthy_sources,
            "stale_sources": stale_sources,
        }
        if latest_bar_date is not None:
            payload["latest_bar_date"] = latest_bar_date
        if latest_screen_run is not None:
            payload["latest_screen_run"] = latest_screen_run
        return payload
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


def _parse_meminfo(text: str) -> dict[str, Any]:
    kb: dict[str, int] = {}
    for line in text.splitlines():
        parts = line.split(":")
        if len(parts) < 2:
            continue
        key = parts[0].strip()
        num_match = re.search(r"(\d+)", parts[1])
        if num_match:
            kb[key] = int(num_match.group(1))
    total_kb = kb.get("MemTotal", 0)
    avail_kb = kb.get("MemAvailable", kb.get("MemFree", 0))
    swap_total_kb = kb.get("SwapTotal", 0)
    swap_free_kb = kb.get("SwapFree", 0)
    mem_used_pct = (
        round((total_kb - avail_kb) / total_kb * 100.0, 1) if total_kb > 0 else 0.0
    )
    return {
        "mem_total_mb": round(total_kb / 1024.0, 1),
        "mem_available_mb": round(avail_kb / 1024.0, 1),
        "mem_used_pct": mem_used_pct,
        "swap_total_mb": round(swap_total_kb / 1024.0, 1),
        "swap_used_mb": round(max(swap_total_kb - swap_free_kb, 0) / 1024.0, 1),
    }


def _parse_systemctl_show(text: str) -> dict[str, Any]:
    kv: dict[str, str] = {}
    for line in text.splitlines():
        if "=" not in line:
            continue
        key, val = line.split("=", 1)
        kv[key.strip()] = val.strip()

    def _mb(raw: str | None) -> float | None:
        if not raw or not raw.isdigit():
            return None
        val = int(raw)
        if val < 0:
            return None
        return round(val / (1024.0 * 1024.0), 1)

    def _int_or_none(raw: str | None) -> int | None:
        if not raw or not raw.isdigit():
            return None
        return int(raw)

    restarts_raw = kv.get("NRestarts")
    return {
        "active_state": kv.get("ActiveState", ""),
        "sub_state": kv.get("SubState", ""),
        "result": kv.get("Result", ""),
        "exit_status": _int_or_none(kv.get("ExecMainStatus")),
        "memory_current_mb": _mb(kv.get("MemoryCurrent")),
        "memory_peak_mb": _mb(kv.get("MemoryPeak")),
        "n_restarts": int(restarts_raw) if restarts_raw and restarts_raw.isdigit() else 0,
        "exit_timestamp": kv.get("ExecMainExitTimestamp", ""),
    }


def _aggregate_journal_fingerprints(
    lines: Iterable[str], top_n: int = 5
) -> list[dict[str, Any]]:
    counts: Counter[str] = Counter()
    for raw in lines:
        line = str(raw).strip()
        if not line or not _LOG_ALERT_RE.search(line):
            continue
        # Strip leading syslog header (<Mon> <Day> <Time> <host> <proc>[pid]: )
        norm = re.sub(
            r"^(?:[A-Z][a-z]{2}\s+\d+\s+\d{2}:\d{2}:\d{2}\s+\S+\s+[^:\s]+(?:\[\d+\])?:\s*)",
            "",
            line,
        )
        # Strip leading ISO timestamp
        norm = re.sub(
            r"^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}(?:[.,]\d+)?(?:Z|[+-]\d{2}:?\d{2})?\s*",
            "",
            norm,
        )
        norm = re.sub(r"0x[0-9a-fA-F]+", "<HEX>", norm)
        norm = re.sub(r"\b[0-9a-fA-F]{8,}\b", "<HEX>", norm)
        norm = re.sub(r"\b\d+(?:\.\d+)?\b", "<N>", norm)
        norm = re.sub(r"\s+", " ", norm).strip()[:160]
        if norm:
            counts[norm] += 1
    return [
        {"fingerprint": fp, "count": cnt}
        for fp, cnt in counts.most_common(top_n)
    ]


def _parse_nginx_hub_statuses(lines: Iterable[str]) -> dict[str, Any]:
    by_class = {"2xx": 0, "3xx": 0, "4xx": 0, "5xx": 0}
    key_errors = {"409": 0, "429": 0, "500": 0, "502": 0, "503": 0, "504": 0}
    total = 0
    for raw in lines:
        line = str(raw)
        if "/hub/" not in line:
            continue
        m = _NGINX_STATUS_RE.search(line)
        if not m:
            continue
        code = m.group(1)
        total += 1
        prefix = f"{code[0]}xx"
        if prefix in by_class:
            by_class[prefix] += 1
        if code in key_errors:
            key_errors[code] += 1
    return {
        "total_hub_requests": total,
        "by_class": by_class,
        "key_errors": key_errors,
    }


def _dir_size_mb(path: Path) -> float | None:
    if not path.exists() or not path.is_dir():
        return None
    total = 0
    try:
        for item in path.rglob("*"):
            if item.is_file():
                try:
                    total += item.stat().st_size
                except OSError:
                    continue
    except OSError:
        return None
    return round(total / (1024.0 * 1024.0), 1)


def collect_host_telemetry(repo_root: Path, data_dir: Path) -> dict[str, Any]:
    """Linux 主机与 systemd 运行态只读采集（非 Linux 平台自动跳过）。"""
    if sys.platform != "linux":
        return {"status": "unsupported_platform", "platform": sys.platform}

    mem_info: dict[str, Any] = {}
    mem_path = Path("/proc/meminfo")
    if mem_path.exists():
        try:
            mem_info = _parse_meminfo(mem_path.read_text(encoding="utf-8", errors="replace"))
        except OSError:
            pass

    usage_target = data_dir if data_dir.exists() else repo_root
    disk = shutil.disk_usage(usage_target)
    disk_info = {
        "total_gb": round(disk.total / (1024.0**3), 1),
        "used_gb": round(disk.used / (1024.0**3), 1),
        "used_pct": round(disk.used / disk.total * 100.0, 1) if disk.total > 0 else 0.0,
        "data_dir_mb": _dir_size_mb(data_dir),
        "backup_dir_mb": _dir_size_mb(repo_root / "backup"),
    }

    services: dict[str, Any] = {}
    props = "ActiveState,SubState,Result,ExecMainStatus,MemoryCurrent,MemoryPeak,NRestarts,ExecMainExitTimestamp"
    for svc in _HOST_SERVICES:
        try:
            proc = subprocess.run(
                ["systemctl", "show", svc, "-p", props, "--no-pager"],
                capture_output=True,
                text=True,
                timeout=5,
                check=False,
            )
            if proc.returncode == 0 and proc.stdout.strip():
                services[svc] = _parse_systemctl_show(proc.stdout)
        except (OSError, subprocess.TimeoutExpired):
            continue

    journal_top: list[dict[str, Any]] = []
    try:
        cmd = ["journalctl", "--since", "24 hours ago", "--no-pager"]
        for svc in _HOST_SERVICES:
            cmd.extend(["-u", svc])
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        if proc.returncode == 0 and proc.stdout:
            journal_top = _aggregate_journal_fingerprints(proc.stdout.splitlines(), top_n=5)
    except (OSError, subprocess.TimeoutExpired):
        pass

    nginx_summary: dict[str, Any] | None = None
    tail_lines: deque[str] = deque(maxlen=10_000)
    read_any_nginx = False
    for log_name in ("/var/log/nginx/access.log.1", "/var/log/nginx/access.log"):
        log_path = Path(log_name)
        if not log_path.exists():
            continue
        try:
            with log_path.open("r", encoding="utf-8", errors="ignore") as fh:
                for line in fh:
                    tail_lines.append(line)
            read_any_nginx = True
        except OSError:
            continue
    if read_any_nginx:
        nginx_summary = _parse_nginx_hub_statuses(tail_lines)

    return {
        "status": "ok",
        "memory": mem_info,
        "disk": disk_info,
        "services": services,
        "journal_top_alerts": journal_top,
        "nginx_hub": nginx_summary,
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
    include_host: bool = False,
    as_of_date: date | None = None,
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
    host_stats = (
        collect_host_telemetry(resolved_root, resolved_data_dir)
        if include_host
        else {"status": "not_requested"}
    )
    return {
        "codebase": collect_codebase_stats(resolved_root),
        "engine_benchmark": (
            {"status": "skipped"} if skip_bench else collect_engine_benchmark(resolved_root)
        ),
        "runtime_db": {
            "finhub_db": _read_finhub_db(
                resolved_data_dir / "finhub.db", as_of_date=as_of_date
            ),
            "intraday_cache": _read_intraday_db(resolved_intraday),
        },
        "north_star": north_star,
        "strategic_shift": strategic_shift,
        "host": host_stats,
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
        stale = fdb.get("stale_sources") or []
        lines.extend(
            [
                f"- `finhub.db`: size `{fdb['size_mb']} MB`, counts `{fdb['counts']}`"
                + (f", latest_bar_date `{fdb['latest_bar_date']}`" if fdb.get("latest_bar_date") else ""),
                f"- Recent jobs (last {jobs['recent_total']}): success `{jobs['success']}`, failed `{jobs['failed']}`",
                f"- Unhealthy sources (stale/error): `{len(fdb['unhealthy_sources'])}`",
                f"- Stale sources exceeding lag threshold: `{len(stale)}`",
            ]
        )
        if fdb.get("latest_screen_run"):
            sr = fdb["latest_screen_run"]
            lines.append(
                f"- Latest screen_run: status `{sr['status']}`, finished `{sr['finished_at']}`, data_as_of `{sr['data_as_of']}`"
            )
        for item in stale[:6]:
            lines.append(
                f"  - `{item['source_id']}` ({item['name']}): data_date `{item['data_date']}`, lag `{item['lag_days']}d` (>{item['threshold_days']}d)"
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

    host = report.get("host") or {}
    if host.get("status") == "ok":
        mem = host.get("memory") or {}
        disk = host.get("disk") or {}
        lines.extend(
            [
                "",
                "### 6. Host & Systemd Production Telemetry",
                f"- Memory: `{mem.get('mem_used_pct')}%` used (`{mem.get('mem_available_mb')} MB` avail / `{mem.get('mem_total_mb')} MB` total), Swap used `{mem.get('swap_used_mb')} MB` / `{mem.get('swap_total_mb')} MB`",
                f"- Disk: `{disk.get('used_pct')}%` (`{disk.get('used_gb')} GB` / `{disk.get('total_gb')} GB`), `data/`=`{disk.get('data_dir_mb')} MB`, `backup/`=`{disk.get('backup_dir_mb')} MB`",
            ]
        )
        svcs = host.get("services") or {}
        for svc, info in svcs.items():
            lines.append(
                f"  - `{svc}`: state=`{info.get('active_state')}/{info.get('result')}`, exit=`{info.get('exit_status')}`, mem=`{info.get('memory_current_mb')}MB` (peak `{info.get('memory_peak_mb')}MB`), restarts=`{info.get('n_restarts')}`"
            )
        alerts = host.get("journal_top_alerts") or []
        if alerts:
            lines.append("- Top 24h journal alerts:")
            for item in alerts:
                lines.append(f"  - ({item['count']}x) `{item['fingerprint']}`")
        nginx = host.get("nginx_hub")
        if nginx:
            lines.append(
                f"- Nginx `/hub/`: total `{nginx['total_hub_requests']}`, classes `{nginx['by_class']}`, key_errors `{nginx['key_errors']}`"
            )
    elif host.get("status") not in (None, "not_requested"):
        lines.extend(["", "### 6. Host & Systemd Production Telemetry", f"- Status: `{host.get('status')}`"])

    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Collect read-only runtime telemetry and benchmark stats.")
    parser.add_argument("--repo-root", type=Path, default=_default_repo_root())
    parser.add_argument("--data-dir", type=Path, default=None)
    parser.add_argument("--intraday-cache", type=Path, default=None)
    parser.add_argument("--skip-bench", action="store_true")
    parser.add_argument("--include-host", action="store_true")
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
        include_host=args.include_host,
    )
    if args.as_json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(render_markdown(report), end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
