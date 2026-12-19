from typing import Any, Optional

from fastapi import Request
from sqlalchemy.orm import Session

from app.models.analytics import AuditLog


def log_audit(
    db: Session,
    *,
    actor_id: Optional[int],
    action: str,
    entity_type: str,
    entity_id: Optional[str | int] = None,
    shop_id: Optional[int] = None,
    old_values: Optional[dict[str, Any]] = None,
    new_values: Optional[dict[str, Any]] = None,
    request: Optional[Request] = None,
) -> None:
    """Stage an AuditLog record in the current transaction (caller commits)."""
    ip_address = request.client.host if request and request.client else None
    db.add(
        AuditLog(
            shop_id=shop_id,
            actor_id=actor_id,
            action=action,
            entity_type=entity_type,
            entity_id=str(entity_id) if entity_id is not None else None,
            old_values=old_values,
            new_values=new_values,
            ip_address=ip_address,
        )
    )
