"""Writing audit entries. There is no update and no delete."""

import uuid

from sqlalchemy.orm import Session

from app.audit_log.models import ActionChannel, AuditLog


def record(  # noqa: PLR0913 — every field is a distinct fact about the action
    db: Session,
    *,
    actor_user_id: uuid.UUID | None,
    channel: ActionChannel,
    action: str,
    target_type: str,
    target_id: uuid.UUID,
    catalog_id: uuid.UUID | None = None,
    details: dict[str, object] | None = None,
) -> AuditLog:
    """Add an audit entry to the session. The caller commits."""
    entry = AuditLog(
        actor_user_id=actor_user_id,
        channel=channel,
        action=action,
        target_type=target_type,
        target_id=target_id,
        catalog_id=catalog_id,
        details=details or {},
    )
    db.add(entry)
    return entry
