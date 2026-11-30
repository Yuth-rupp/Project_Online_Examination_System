from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session
from app.database import get_db
from app.models import Notification, User
from app.security import require_user

router = APIRouter(prefix="/api/notifications", tags=["Notifications"])


@router.get("")
def list_notifications(user: User = Depends(require_user), db: Session = Depends(get_db)):
    rows = (
        db.query(Notification)
        .filter(Notification.user_id == user.id)
        .order_by(Notification.created_at.desc())
        .limit(20)
        .all()
    )
    return {
        "unread_count": sum(1 for r in rows if not r.is_read),
        "items": [
            {
                "id": r.id,
                "title": r.title,
                "body": r.body,
                "category": r.category,
                "is_read": r.is_read,
                "created_at": r.created_at.strftime("%b %d, %H:%M"),
            }
            for r in rows
        ],
    }


@router.post("/{notif_id}/read")
def mark_read(notif_id: int, user: User = Depends(require_user), db: Session = Depends(get_db)):
    row = db.query(Notification).filter(Notification.id == notif_id, Notification.user_id == user.id).first()
    if row:
        row.is_read = True
        db.commit()
    return {"ok": True}


@router.post("/read-all")
def mark_all_read(user: User = Depends(require_user), db: Session = Depends(get_db)):
    db.query(Notification).filter(Notification.user_id == user.id, Notification.is_read.is_(False)).update({"is_read": True})
    db.commit()
    return {"ok": True}


@router.post("/clear")
def clear_all(user: User = Depends(require_user), db: Session = Depends(get_db)):
    db.query(Notification).filter(Notification.user_id == user.id).delete()
    db.commit()
    return {"ok": True}
