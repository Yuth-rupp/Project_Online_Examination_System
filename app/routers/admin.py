import csv
import io
from datetime import datetime, timezone
from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import RedirectResponse, StreamingResponse
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import AuditLog, Course, Department, Exam, ExamSession, Submission, SupportTicket, User
from app.security import hash_password, require_roles, sanitize_csv_cell, verify_password
from app.services.audit import log_audit, push_notification
from app.services.id_generator import generate_institutional_id
from app.services.platform import get_setting, set_setting
from app.templating import render, set_flash

router = APIRouter(prefix="/admin", tags=["Admin"])


@router.get("/dashboard")
def admin_dashboard(request: Request, user: User = Depends(require_roles(["admin", "super_admin"])), db: Session = Depends(get_db)):
    students = db.query(User).filter(User.role == "student").count()
    teachers = db.query(User).filter(User.role == "teacher").count()
    exams = db.query(Exam).count()
    open_tickets = db.query(SupportTicket).filter(SupportTicket.status == "open").count()
    recent_logs = db.query(AuditLog).order_by(AuditLog.created_at.desc()).limit(10).all()
    recent_tickets = db.query(SupportTicket).order_by(SupportTicket.created_at.desc()).limit(5).all()
    return render(
        request,
        "admin/dashboard.html",
        db,
        user=user,
        active_nav="dashboard",
        students=students,
        teachers=teachers,
        exams=exams,
        open_tickets=open_tickets,
        recent_logs=recent_logs,
        recent_tickets=recent_tickets,
    )


@router.get("/users")
def admin_users(request: Request, user: User = Depends(require_roles(["admin", "super_admin"])), db: Session = Depends(get_db)):
    users = db.query(User).order_by(User.id.desc()).all()
    departments = db.query(Department).order_by(Department.name.asc()).all()
    return render(request, "admin/users.html", db, user=user, active_nav="users", users=users, departments=departments)


@router.post("/users/store")
def admin_store_user(
    request: Request,
    name: str = Form(...),
    email: str = Form(...),
    password: str = Form(...),
    role: str = Form("student"),
    department_id: int | None = Form(None),
    user: User = Depends(require_roles(["admin", "super_admin"])),
    db: Session = Depends(get_db),
):
    if user.role == "admin" and role == "super_admin":
        set_flash(request, "Only SuperAdmin can provision SuperAdmin accounts.", "error")
        return RedirectResponse("/admin/users", status_code=303)
    clean_email = email.strip().lower()
    if len(password) < 8:
        set_flash(request, "Password must be at least 8 characters.", "error")
        return RedirectResponse("/admin/users", status_code=303)
    if db.query(User).filter(User.email == clean_email).first():
        set_flash(request, "Email already registered.", "error")
        return RedirectResponse("/admin/users", status_code=303)

    inst_id = user.institution_id or 1
    new_u = User(
        institution_id=inst_id,
        department_id=department_id or user.department_id,
        institutional_id=generate_institutional_id(db, role, inst_id),
        name=name.strip()[:160],
        email=clean_email,
        password_hash=hash_password(password),
        role=role if role in ("student", "teacher", "admin", "super_admin") else "student",
    )
    db.add(new_u)
    db.flush()
    log_audit(db, "admin.user_created", user, "User", new_u.id, {"role": new_u.role, "institutional_id": new_u.institutional_id})
    db.commit()
    set_flash(request, f"Provisioned {new_u.name} ({new_u.institutional_id}).", "success")
    return RedirectResponse("/admin/users", status_code=303)


@router.post("/users/{target_id}/toggle-status")
def admin_toggle_user(
    target_id: int,
    request: Request,
    user: User = Depends(require_roles(["admin", "super_admin"])),
    db: Session = Depends(get_db),
):
    target = db.query(User).filter(User.id == target_id).first()
    if target and target.id != user.id and not (user.role == "admin" and target.role == "super_admin"):
        target.is_active = not target.is_active
        log_audit(db, "admin.user_toggled", user, "User", target.id, {"is_active": target.is_active})
        db.commit()
        set_flash(request, f"Updated status for {target.name}.", "success")
    return RedirectResponse("/admin/users", status_code=303)


@router.post("/users/{target_id}/force-password")
def admin_force_password(
    target_id: int,
    request: Request,
    new_password: str = Form("Reset@1234"),
    user: User = Depends(require_roles(["admin", "super_admin"])),
    db: Session = Depends(get_db),
):
    target = db.query(User).filter(User.id == target_id).first()
    if target and not (user.role == "admin" and target.role == "super_admin"):
        target.password_hash = hash_password(new_password)
        target.must_change_password = True
        log_audit(db, "admin.force_password_reset", user, "User", target.id)
        db.commit()
        set_flash(request, f"Temporary password set for {target.email}: {new_password}", "success")
    return RedirectResponse("/admin/users", status_code=303)


@router.get("/users/export-csv")
def admin_export_users_csv(user: User = Depends(require_roles(["admin", "super_admin"])), db: Session = Depends(get_db)):
    users = db.query(User).order_by(User.id.asc()).all()
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["Institutional ID", "Name", "Email", "Role", "Active", "Created At"])
    for u in users:
        w.writerow([
            sanitize_csv_cell(u.institutional_id),
            sanitize_csv_cell(u.name),
            sanitize_csv_cell(u.email),
            sanitize_csv_cell(u.role),
            "Yes" if u.is_active else "No",
            u.created_at.isoformat(),
        ])
    buf.seek(0)
    return StreamingResponse(iter([buf.getvalue()]), media_type="text/csv", headers={"Content-Disposition": "attachment; filename=users_directory.csv"})


@router.get("/exams")
def admin_exams(request: Request, user: User = Depends(require_roles(["admin", "super_admin"])), db: Session = Depends(get_db)):
    exams = db.query(Exam).order_by(Exam.id.desc()).all()
    rows = []
    for e in exams:
        c = db.query(Course).filter(Course.id == e.course_id).first()
        t = db.query(User).filter(User.id == e.teacher_id).first() if e.teacher_id else None
        sub_count = db.query(Submission).filter(Submission.exam_id == e.id).count()
        rows.append({"exam": e, "course": c, "teacher": t, "sub_count": sub_count})
    return render(request, "admin/exams.html", db, user=user, active_nav="exams", rows=rows)


@router.get("/support")
def admin_support(request: Request, user: User = Depends(require_roles(["admin", "super_admin"])), db: Session = Depends(get_db)):
    tickets = db.query(SupportTicket).order_by(SupportTicket.created_at.desc()).all()
    rows = []
    for t in tickets:
        u = db.query(User).filter(User.id == t.user_id).first()
        rows.append({"ticket": t, "requester": u})
    return render(request, "admin/support.html", db, user=user, active_nav="support", rows=rows)


@router.post("/support/{ticket_id}/resolve")
def admin_resolve_ticket(
    ticket_id: int,
    request: Request,
    admin_reply: str = Form(...),
    user: User = Depends(require_roles(["admin", "super_admin"])),
    db: Session = Depends(get_db),
):
    ticket = db.query(SupportTicket).filter(SupportTicket.id == ticket_id).first()
    if ticket:
        ticket.status = "resolved"
        ticket.admin_reply = admin_reply.strip()[:2000]
        ticket.resolved_by_id = user.id
        ticket.resolved_at = datetime.now(timezone.utc)
        push_notification(db, ticket.user_id, f"Ticket Resolved: {ticket.subject}", ticket.admin_reply, "support")
        log_audit(db, "support.ticket_resolved", user, "SupportTicket", ticket.id)
        db.commit()
        set_flash(request, f"Ticket #{ticket.id} resolved and user notified.", "success")
    return RedirectResponse("/admin/support", status_code=303)


@router.get("/security")
def admin_security(request: Request, user: User = Depends(require_roles(["admin", "super_admin"])), db: Session = Depends(get_db)):
    logs = db.query(AuditLog).order_by(AuditLog.created_at.desc()).limit(60).all()
    flagged_sessions = db.query(ExamSession).filter(ExamSession.flag_count > 0).order_by(ExamSession.started_at.desc()).all()
    return render(request, "admin/security.html", db, user=user, active_nav="security", logs=logs, flagged_sessions=flagged_sessions)


@router.get("/settings")
def admin_settings(request: Request, user: User = Depends(require_roles(["admin", "super_admin"])), db: Session = Depends(get_db)):
    return render(
        request,
        "admin/settings.html",
        db,
        user=user,
        active_nav="settings",
        max_cheat_flags=get_setting(db, "max_cheat_flags", "5"),
        proctor_poll_interval_sec=get_setting(db, "proctor_poll_interval_sec", "5"),
    )


@router.post("/settings/rules")
def admin_update_rules(
    request: Request,
    max_cheat_flags: int = Form(5),
    proctor_poll_interval_sec: int = Form(5),
    user: User = Depends(require_roles(["admin", "super_admin"])),
    db: Session = Depends(get_db),
):
    set_setting(db, "max_cheat_flags", str(max(1, min(50, max_cheat_flags))))
    set_setting(db, "proctor_poll_interval_sec", str(max(2, min(60, proctor_poll_interval_sec))))
    log_audit(db, "admin.exam_rules_updated", user, "SystemSetting", "exam_rules")
    db.commit()
    set_flash(request, "Live examination & proctoring rules updated.", "success")
    return RedirectResponse("/admin/settings", status_code=303)


@router.post("/settings/password")
def admin_update_password(
    request: Request,
    current_password: str = Form(...),
    new_password: str = Form(...),
    user: User = Depends(require_roles(["admin", "super_admin"])),
    db: Session = Depends(get_db),
):
    if len(new_password.strip()) < 8:
        set_flash(request, "New password must be at least 8 characters.", "error")
        return RedirectResponse("/admin/settings", status_code=303)
    if not verify_password(current_password, user.password_hash):
        set_flash(request, "Current password is incorrect.", "error")
        return RedirectResponse("/admin/settings", status_code=303)
    user.password_hash = hash_password(new_password.strip())
    user.must_change_password = False
    db.commit()
    set_flash(request, "Admin password updated successfully.", "success")
    return RedirectResponse("/admin/settings", status_code=303)
