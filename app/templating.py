from pathlib import Path
from typing import Any
from fastapi import Request
from fastapi.templating import Jinja2Templates
from sqlalchemy.orm import Session

from app.models import Department, DepartmentTeacher, Notification, Submission, User
from app.security import get_or_create_csrf_token
from app.services.platform import get_platform_name

TEMPLATES_DIR = Path(__file__).resolve().parent / "templates"
templates = Jinja2Templates(directory=str(TEMPLATES_DIR))


def set_flash(request: Request, message: str, category: str = "success") -> None:
    request.session["flash"] = {"message": message, "category": category}


def pop_flash(request: Request) -> dict | None:
    return request.session.pop("flash", None)


def render(
    request: Request,
    template_name: str,
    db: Session,
    user: User | None = None,
    active_nav: str = "",
    **context: Any,
):
    platform_name = get_platform_name(db)
    csrf_token = get_or_create_csrf_token(request)
    unread_count = 0
    recent_notifications = []
    pending_grading_count = 0
    teacher_departments: list[str] = []
    admin_department_name: str | None = None

    if user:
        unread_count = (
            db.query(Notification)
            .filter(Notification.user_id == user.id, Notification.is_read.is_(False))
            .count()
        )
        recent_notifications = (
            db.query(Notification)
            .filter(Notification.user_id == user.id)
            .order_by(Notification.created_at.desc())
            .limit(12)
            .all()
        )
        if user.role == "teacher":
            pending_grading_count = (
                db.query(Submission)
                .filter(Submission.grading_status == "pending_review")
                .count()
            )
            roster_ids = [
                r.department_id
                for r in db.query(DepartmentTeacher).filter(DepartmentTeacher.teacher_id == user.id).all()
            ]
            if roster_ids:
                teacher_departments = [
                    d.name for d in db.query(Department).filter(Department.id.in_(roster_ids)).all()
                ]
            elif user.department_id:
                d = db.query(Department).filter(Department.id == user.department_id).first()
                if d:
                    teacher_departments = [d.name]
        elif user.role == "admin" and user.department_id:
            d = db.query(Department).filter(Department.id == user.department_id).first()
            if d:
                admin_department_name = d.name

    ctx = {
        "request": request,
        "platform_name": platform_name,
        "csrf_token": csrf_token,
        "user": user,
        "active_nav": active_nav,
        "flash": pop_flash(request),
        "unread_count": unread_count,
        "recent_notifications": recent_notifications,
        "pending_grading_count": pending_grading_count,
        "teacher_departments": teacher_departments,
        "admin_department_name": admin_department_name,
        **context,
    }
    return templates.TemplateResponse(request, template_name, ctx)
