#!/usr/bin/env python3
"""Stateless Architect sleep-streak state helper backed by GitHub Repository Variables."""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import subprocess
import sys
from typing import Sequence

DEFAULT_REPO = "XU-DONGYU/finhub"
VAR_STREAK = "ARCHITECT_SLEEP_STREAK"
VAR_LAST_RUN = "ARCHITECT_LAST_RUN"
VALID_OUTCOMES = ("sleep", "rfc", "strategic-proposal", "queue-full")


def parse_sleep_streak(raw: str | None) -> int:
    """Parse a raw GitHub variable value into a non-negative integer streak."""
    text = str(raw or "").strip()
    if not text:
        return 0
    try:
        value = int(text)
    except ValueError:
        return 0
    return value if value >= 0 else 0


def next_sleep_streak(current: int, outcome: str) -> int:
    """Compute the updated consecutive-sleep streak from current count and outcome."""
    if current < 0:
        raise ValueError(f"current streak must be non-negative, got {current}")
    if outcome == "sleep":
        return current + 1
    if outcome in ("rfc", "strategic-proposal"):
        return 0
    if outcome == "queue-full":
        return current
    raise ValueError(f"unknown outcome {outcome!r}; expected one of {VALID_OUTCOMES}")


def format_last_run(
    outcome: str,
    detail: str = "",
    *,
    now_date: str | None = None,
) -> str:
    """Format a compact ARCHITECT_LAST_RUN record string."""
    if outcome not in VALID_OUTCOMES:
        raise ValueError(f"unknown outcome {outcome!r}; expected one of {VALID_OUTCOMES}")
    day = now_date or dt.datetime.now(dt.timezone(dt.timedelta(hours=8))).strftime("%Y-%m-%d")
    clean_detail = " ".join(detail.strip().split())
    return f"{day}:{outcome}:{clean_detail}" if clean_detail else f"{day}:{outcome}"


def _clean_env() -> dict[str, str]:
    env = dict(os.environ)
    for key in ("HTTP_PROXY", "HTTPS_PROXY", "http_proxy", "https_proxy"):
        env.pop(key, None)
    return env


def _gh_get_var(name: str, repo: str) -> str:
    proc = subprocess.run(
        ["gh", "variable", "get", name, "-R", repo],
        capture_output=True,
        text=True,
        env=_clean_env(),
        check=False,
    )
    if proc.returncode != 0:
        return ""
    return proc.stdout.strip()


def _gh_set_var(name: str, value: str, repo: str) -> None:
    proc = subprocess.run(
        ["gh", "variable", "set", name, "--body", value, "-R", repo],
        capture_output=True,
        text=True,
        env=_clean_env(),
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"gh variable set {name} failed: {proc.stderr.strip()}")


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Read/update Architect RFC sleep streak stored in GitHub Repository Variables"
    )
    subparsers = parser.add_subparsers(dest="cmd", required=True)

    get_p = subparsers.add_parser("get", help="Read current sleep streak")
    get_p.add_argument("--repo", default=DEFAULT_REPO)
    get_p.add_argument("--json", action="store_true", dest="as_json")

    rec_p = subparsers.add_parser("record", help="Record run outcome and update streak")
    rec_p.add_argument("--outcome", required=True, choices=VALID_OUTCOMES)
    rec_p.add_argument("--detail", default="")
    rec_p.add_argument("--repo", default=DEFAULT_REPO)
    rec_p.add_argument("--dry-run", action="store_true")

    args = parser.parse_args(argv)

    if args.cmd == "get":
        streak = parse_sleep_streak(_gh_get_var(VAR_STREAK, args.repo))
        last_run = _gh_get_var(VAR_LAST_RUN, args.repo)
        if args.as_json:
            print(json.dumps({"sleep_streak": streak, "last_run": last_run}, ensure_ascii=False))
        else:
            print(f"ARCHITECT_SLEEP_STREAK={streak}")
            if last_run:
                print(f"ARCHITECT_LAST_RUN={last_run}")
        return 0

    current = parse_sleep_streak(_gh_get_var(VAR_STREAK, args.repo))
    updated = next_sleep_streak(current, args.outcome)
    last_run_val = format_last_run(args.outcome, args.detail)
    if args.dry_run:
        print(
            json.dumps(
                {
                    "dry_run": True,
                    "previous_streak": current,
                    "sleep_streak": updated,
                    "last_run": last_run_val,
                },
                ensure_ascii=False,
            )
        )
        return 0

    _gh_set_var(VAR_STREAK, str(updated), args.repo)
    _gh_set_var(VAR_LAST_RUN, last_run_val, args.repo)
    print(f"ARCHITECT_SLEEP_STREAK={updated}")
    print(f"ARCHITECT_LAST_RUN={last_run_val}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
