"""API 小工具：统一信封、分页、日期。"""
from __future__ import annotations

import datetime as dt
from typing import Any

from fastapi import Request


def envelope(data: Any, *, as_of: str | None = None, source: str | None = None,
             generated_at: str | None = None) -> dict:
    return {
        "ok": True,
        "data": data,
        "meta": {
            "schema_version": 1,
            "generated_at": generated_at or dt.datetime.now().astimezone().isoformat(timespec="seconds"),
            "as_of": as_of,
            "source": source,
        },
    }


def paginate(total: int, page: int, page_size: int) -> dict:
    return {
        "page": page,
        "page_size": page_size,
        "total": total,
        "total_pages": (total + page_size - 1) // page_size if page_size else 0,
    }


def client_host(request: Request) -> str:
    forwarded = request.headers.get("X-Real-IP")
    return forwarded or (request.client.host if request.client else "unknown")
