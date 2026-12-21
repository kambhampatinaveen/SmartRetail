"""Server-Sent Events (SSE) endpoints for live updates across all portals."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncGenerator

from fastapi import APIRouter, Depends, Request
from fastapi.responses import StreamingResponse

from app.api.deps import get_current_shop_id, require_roles
from app.models.enums import UserRole
from app.models.user import User
from app.services.event_bus import event_bus

router = APIRouter(prefix="/events", tags=["events"])

_HEARTBEAT_SECONDS = 20.0


async def _event_stream(
    request: Request,
    channel: str,
    *,
    shop_id: int | None = None,
    user_id: int | None = None,
) -> AsyncGenerator[str, None]:
    sub = event_bus.subscribe(channel, shop_id=shop_id, user_id=user_id)  # type: ignore[arg-type]
    try:
        # Confirm connection immediately so clients turn LIVE indicator green.
        yield "event: connected\ndata: {\"status\":\"live\"}\n\n"
        while True:
            if await request.is_disconnected():
                break
            try:
                ev = await asyncio.wait_for(sub.queue.get(), timeout=_HEARTBEAT_SECONDS)
                yield ev.to_sse()
            except asyncio.TimeoutError:
                yield ": keepalive\n\n"
    finally:
        event_bus.unsubscribe(sub)


@router.get("/stream")
async def staff_event_stream(
    request: Request,
    _: User = Depends(require_roles(UserRole.EMPLOYEE, UserRole.MANAGER)),
    shop_id: int = Depends(get_current_shop_id),
) -> StreamingResponse:
    """Authenticated SSE stream for manager and employee portals (Bearer token)."""
    return StreamingResponse(
        _event_stream(request, "staff", shop_id=shop_id),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-store, no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.get("/public-stream")
async def public_catalog_stream(request: Request) -> StreamingResponse:
    """Public SSE stream for the customer storefront (emits only `catalog_changed`)."""
    return StreamingResponse(
        _event_stream(request, "public", shop_id=None),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-store, no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.get("/customer-stream")
async def customer_event_stream(
    request: Request,
    customer: User = Depends(require_roles(UserRole.CUSTOMER)),
) -> StreamingResponse:
    """Authenticated SSE stream for a customer's own order/return updates + catalog refreshes."""
    return StreamingResponse(
        _event_stream(request, "customer", shop_id=None, user_id=customer.id),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-store, no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )
