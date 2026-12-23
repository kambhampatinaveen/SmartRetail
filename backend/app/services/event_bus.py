"""In-process Server-Sent Events (SSE) broadcaster.

NOTE: This in-process pub/sub broadcaster works for a SINGLE server process.
For multi-instance / horizontally scaled deployments, swap this module to
publish and subscribe via Redis pub/sub (or PostgreSQL LISTEN/NOTIFY).

CRITICAL: Always emit events via `schedule_event(db, ...)` so SQLAlchemy
publishes them strictly in `after_commit`. If a transaction rolls back,
NO event is emitted.
"""

from __future__ import annotations

import asyncio
import json
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Literal

from sqlalchemy import event
from sqlalchemy.orm import Session

EventChannel = Literal["staff", "public", "customer"]

PUBLIC_EVENT_TYPES = {
    "product_created",
    "product_updated",
    "product_status_changed",
    "inventory_changed",
}


@dataclass(frozen=True)
class BroadcastEvent:
    """Minimal SSE event carrying only type and entity IDs (no sensitive data)."""

    event_type: str
    payload: dict[str, Any]
    timestamp: float = field(default_factory=time.time)

    def to_sse(self, event_name: str | None = None) -> str:
        name = event_name or self.event_type
        data = json.dumps({"type": name, **self.payload, "ts": round(self.timestamp, 3)})
        return f"event: {name}\ndata: {data}\n\n"


@dataclass
class _Subscriber:
    loop: asyncio.AbstractEventLoop
    queue: asyncio.Queue[BroadcastEvent]
    channel: EventChannel
    shop_id: int | None
    user_id: int | None = None


class EventBus:
    """Thread-safe in-process pub/sub hub supporting sync publishers & async SSE readers."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._subscribers: list[_Subscriber] = []

    def subscribe(
        self,
        channel: EventChannel,
        *,
        shop_id: int | None = None,
        user_id: int | None = None,
    ) -> _Subscriber:
        loop = asyncio.get_running_loop()
        sub = _Subscriber(
            loop=loop,
            queue=asyncio.Queue(maxsize=100),
            channel=channel,
            shop_id=shop_id,
            user_id=user_id,
        )
        with self._lock:
            self._subscribers.append(sub)
        return sub

    def unsubscribe(self, sub: _Subscriber) -> None:
        with self._lock:
            if sub in self._subscribers:
                self._subscribers.remove(sub)

    def publish(
        self,
        event_type: str,
        *,
        shop_id: int | None = None,
        entity_id: int | None = None,
        extra: dict[str, Any] | None = None,
        customer_id: int | None = None,
    ) -> None:
        """Broadcast an event to matching staff, public, and optional customer subscribers."""
        body: dict[str, Any] = {}
        if entity_id is not None:
            body["id"] = entity_id
        if extra:
            body.update(extra)

        staff_ev = BroadcastEvent(event_type=event_type, payload=body)
        public_ev = (
            BroadcastEvent(event_type="catalog_changed", payload={"reason": event_type})
            if event_type in PUBLIC_EVENT_TYPES
            else None
        )

        with self._lock:
            targets = list(self._subscribers)

        for sub in targets:
            if sub.channel == "staff":
                if sub.shop_id is not None and shop_id is not None and sub.shop_id != shop_id:
                    continue
                self._enqueue_threadsafe(sub, staff_ev)
            elif sub.channel == "public" and public_ev is not None:
                self._enqueue_threadsafe(sub, public_ev)
            elif sub.channel == "customer":
                if public_ev is not None:
                    self._enqueue_threadsafe(sub, public_ev)
                elif customer_id is not None and sub.user_id == customer_id:
                    self._enqueue_threadsafe(sub, staff_ev)

    @staticmethod
    def _enqueue_threadsafe(sub: _Subscriber, ev: BroadcastEvent) -> None:
        def _put() -> None:
            if sub.queue.full():
                try:
                    sub.queue.get_nowait()
                except asyncio.QueueEmpty:
                    pass
            try:
                sub.queue.put_nowait(ev)
            except asyncio.QueueFull:
                pass

        try:
            sub.loop.call_soon_threadsafe(_put)
        except RuntimeError:
            # Subscriber event loop already closed.
            pass


event_bus = EventBus()

_PENDING_EVENTS_KEY = "_smartretail_pending_events"
_HOOKS_INSTALLED = False


def _invalidate_caches_for_event(ev_type: str) -> None:
    """Keep short-lived backend caches consistent after DB commits."""
    try:
        if ev_type in (
            "sale_created",
            "order_created",
            "order_status_changed",
            "inventory_changed",
            "product_created",
            "product_updated",
            "product_status_changed",
        ):
            from app.api.routes.dashboard import clear_dashboard_cache
            from app.services.analytics_service import clear_analytics_cache

            clear_dashboard_cache()
            clear_analytics_cache()
        if ev_type in ("sale_created", "order_created", "order_status_changed", "inventory_changed"):
            from app.services.festival_stock_alert_service import clear_festival_alert_cache

            clear_festival_alert_cache()
        if ev_type in ("product_created", "product_updated", "product_status_changed"):
            from app.api.routes.store import _CAT_CACHE, _CAT_CACHE_LOCK

            with _CAT_CACHE_LOCK:
                _CAT_CACHE.clear()
    except Exception:
        pass


def _ensure_session_hooks() -> None:
    global _HOOKS_INSTALLED
    if _HOOKS_INSTALLED:
        return

    @event.listens_for(Session, "after_commit")
    def _flush_pending_events(session: Session) -> None:
        pending = session.info.pop(_PENDING_EVENTS_KEY, None)
        if not pending:
            return
        for ev_type, shop_id, entity_id, extra, customer_id in pending:
            _invalidate_caches_for_event(ev_type)
            event_bus.publish(
                ev_type,
                shop_id=shop_id,
                entity_id=entity_id,
                extra=extra,
                customer_id=customer_id,
            )

    @event.listens_for(Session, "after_rollback")
    def _clear_pending_events(session: Session) -> None:
        session.info.pop(_PENDING_EVENTS_KEY, None)

    _HOOKS_INSTALLED = True


def schedule_event(
    db: Session,
    event_type: str,
    *,
    shop_id: int | None = None,
    entity_id: int | None = None,
    extra: dict[str, Any] | None = None,
    customer_id: int | None = None,
) -> None:
    """Queue an event to be published ONLY after the current transaction commits.

    Deduplicates identical (event_type, shop_id, entity_id) tuples inside a single tx.
    """
    _ensure_session_hooks()
    pending: list[tuple[str, int | None, int | None, dict[str, Any] | None, int | None]] = (
        db.info.setdefault(_PENDING_EVENTS_KEY, [])
    )
    key = (event_type, shop_id, entity_id)
    if not any((p[0], p[1], p[2]) == key for p in pending):
        pending.append((event_type, shop_id, entity_id, extra, customer_id))


def publish_after_commit(
    db: Session,
    event_type: str,
    *,
    shop_id: int | None = None,
    entity_id: int | None = None,
    extra: dict[str, Any] | None = None,
    customer_id: int | None = None,
) -> None:
    """Alias for `schedule_event` for readability in routes and services."""
    schedule_event(
        db,
        event_type,
        shop_id=shop_id,
        entity_id=entity_id,
        extra=extra,
        customer_id=customer_id,
    )
