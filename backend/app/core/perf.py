"""Lightweight API request timing and SQLAlchemy query-count instrumentation.

Logs one compact line per API request:
  [perf] GET /api/dashboard/summary -> 200 | total=185.2ms | queries=3 | db=142.8ms

Uses a mutable per-request dict in a ContextVar so updates made inside FastAPI's
sync threadpool propagate accurately back to the async middleware.
Also attaches a standard `Server-Timing` header to every HTTP response.
"""

from __future__ import annotations

import logging
import threading
import time
from contextvars import ContextVar
from typing import Callable, Optional

from fastapi import Request, Response
from sqlalchemy import event
from sqlalchemy.engine import Engine
from starlette.middleware.base import BaseHTTPMiddleware

logger = logging.getLogger("smartretail.perf")
if not logger.handlers:
    _handler = logging.StreamHandler()
    _handler.setFormatter(logging.Formatter("%(message)s"))
    logger.addHandler(_handler)
    logger.setLevel(logging.INFO)
    logger.propagate = False

_stats_var: ContextVar[Optional[dict[str, float]]] = ContextVar("sr_req_stats", default=None)
_attached_engines: set[int] = set()
_lock = threading.Lock()


def attach_query_listeners(engine: Engine) -> None:
    """Attach cursor timing listeners once per SQLAlchemy engine."""
    eid = id(engine)
    if eid in _attached_engines:
        return
    _attached_engines.add(eid)

    @event.listens_for(engine, "before_cursor_execute")
    def _before_cursor_execute(conn, cursor, statement, parameters, context, executemany):
        conn.info.setdefault("_sr_q_start", []).append(time.perf_counter())

    @event.listens_for(engine, "after_cursor_execute")
    def _after_cursor_execute(conn, cursor, statement, parameters, context, executemany):
        starts = conn.info.get("_sr_q_start")
        if not starts:
            return
        elapsed_ms = (time.perf_counter() - starts.pop()) * 1000.0
        stats = _stats_var.get()
        if stats is not None:
            with _lock:
                stats["count"] += 1
                stats["db_ms"] += elapsed_ms


class RequestTimingMiddleware(BaseHTTPMiddleware):
    """Measure end-to-end latency and per-request SQL query count/time."""

    async def dispatch(self, request: Request, call_next: Callable) -> Response:
        path = request.url.path
        if path.endswith("/stream") or path.endswith("-stream"):
            return await call_next(request)

        stats: dict[str, float] = {"count": 0.0, "db_ms": 0.0}
        tok = _stats_var.set(stats)
        t0 = time.perf_counter()
        try:
            response = await call_next(request)
        finally:
            total_ms = (time.perf_counter() - t0) * 1000.0
            _stats_var.reset(tok)

        q_count = int(stats["count"])
        db_ms = stats["db_ms"]
        response.headers["Server-Timing"] = (
            f'app;dur={total_ms:.1f}, db;dur={db_ms:.1f};desc="{q_count} queries"'
        )
        if path.startswith("/api/"):
            logger.info(
                "[perf] %s %s -> %s | total=%.1fms | queries=%d | db=%.1fms",
                request.method,
                path,
                response.status_code,
                total_ms,
                q_count,
                db_ms,
            )
        return response
