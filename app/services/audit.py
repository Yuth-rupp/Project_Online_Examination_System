from typing import Any
from sqlalchemy.orm import Session
from app.models import AuditLog, Notification, User


def log_audit(
    db: Session,
    action: str,
    actor: User | None = None,
    model_type: str | None = None,
    model_id: str | int | None = None,
    details: dict[str, Any] | None = None,
) -> AuditLog:
    row = AuditLog(
        actor_id=actor.id if actor else None,
        actor_email=actor.email if actor else "system",
        actor_role=actor.role if actor else "system",
        action=action,
        model_type=model_type,
        model_id=str(model_id) if model_id is not None else None,
        details=details or {},
    )
    db.add(row)
    return row


def push_notification(db: Session, user_id: int, title: str, body: str, category: str = "info") -> Notification:
    n = Notification(user_id=user_id, title=title[:180], body=body[:500], category=category)
    db.add(n)
    return n
