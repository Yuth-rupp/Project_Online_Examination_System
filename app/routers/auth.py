import secrets
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import RedirectResponse
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import AdminPasswordResetRequest, Department, Institution, User
from app.security import (
    client_ip,
    get_optional_user,
    hash_password,
    rate_limiter,
    role_dashboard_url,
    verify_password,
)
from app.services.audit import log_audit
from app.services.id_generator import generate_institutional_id
from app.services.proctor_store import proctor_store
from app.templating import render, set_flash

router = APIRouter(tags=["Auth"])


@router.get("/")
def root_redirect(user: User | None = Depends(get_optional_user)):
    if user:
        return RedirectResponse(role_dashboard_url(user.role), status_code=303)
    return RedirectResponse("/login", status_code=303)


@router.get("/login")
def login_page(request: Request, db: Session = Depends(get_db), user: User | None = Depends(get_optional_user)):
    if user:
        return RedirectResponse(role_dashboard_url(user.role), status_code=303)
    return render(request, "auth/login.html", db)


@router.post("/auth/login")
@router.post("/login")
def login_submit(
    request: Request,
    email: str = Form(...),
    password: str = Form(...),
    role: str = Form("student"),
    db: Session = Depends(get_db),
):
    ip = client_ip(request)
    clean_email = email.strip().lower()
    if not rate_limiter.check(f"login:{ip}:{clean_email}", max_requests=8, window_seconds=300):
        log_audit(db, "security.rate_limited_login", None, "User", clean_email, {"ip": ip})
        db.commit()
        set_flash(request, "Too many login attempts. Please wait 5 minutes and try again.", "error")
        return RedirectResponse("/login", status_code=303)

    user = db.query(User).filter(User.email == clean_email).first()
    # Generic failure message prevents account/role enumeration
    if not user or not verify_password(password, user.password_hash) or not user.is_active or (role and user.role != role):
        log_audit(db, "security.login_failed", None, "User", clean_email, {"ip": ip, "selected_role": role})
        db.commit()
        set_flash(request, "Invalid credentials or portal role selection.", "error")
        return RedirectResponse("/login", status_code=303)

    rate_limiter.reset(f"login:{ip}:{clean_email}")

    # SuperAdmin 2FA verification flow
    if user.role == "super_admin":
        code = f"{secrets.randbelow(900000) + 100000}"
        proctor_store.superadmin_otps[user.email] = {"code": code, "user_id": user.id}
        request.session.clear()
        request.session["csrf_token"] = secrets.token_urlsafe(32)
        request.session["pending_superadmin_email"] = user.email
        request.session["demo_otp_hint"] = code
        log_audit(db, "superadmin.2fa_issued", user, "User", user.id, {"ip": ip})
        db.commit()
        return RedirectResponse("/superadmin/verify", status_code=303)

    # Clear & regenerate session to prevent session fixation
    request.session.clear()
    request.session["csrf_token"] = secrets.token_urlsafe(32)
    request.session["user_id"] = user.id
    user.last_login_at = datetime.now(timezone.utc)
    log_audit(db, "user.login", user, "User", user.id, {"role": user.role, "ip": ip})
    db.commit()
    return RedirectResponse(role_dashboard_url(user.role), status_code=303)


@router.get("/superadmin/verify")
def superadmin_verify_page(request: Request, db: Session = Depends(get_db)):
    pending_email = request.session.get("pending_superadmin_email")
    if not pending_email:
        return RedirectResponse("/login", status_code=303)
    return render(
        request,
        "auth/superadmin_verify.html",
        db,
        pending_email=pending_email,
        demo_otp_hint=request.session.get("demo_otp_hint", ""),
    )


@router.post("/superadmin/verify")
def superadmin_verify_submit(
    request: Request,
    code: str = Form(...),
    db: Session = Depends(get_db),
):
    ip = client_ip(request)
    pending_email = request.session.get("pending_superadmin_email")
    if not pending_email:
        return RedirectResponse("/login", status_code=303)

    if not rate_limiter.check(f"otp:{ip}:{pending_email}", max_requests=5, window_seconds=300):
        proctor_store.superadmin_otps.pop(pending_email, None)
        request.session.clear()
        set_flash(request, "Too many invalid 2FA attempts. Please sign in again.", "error")
        return RedirectResponse("/login", status_code=303)

    record = proctor_store.superadmin_otps.get(pending_email)
    if not record or not secrets.compare_digest(record["code"], code.strip()):
        set_flash(request, "Invalid 6-digit verification code. Please try again.", "error")
        return RedirectResponse("/superadmin/verify", status_code=303)

    user = db.query(User).filter(User.id == record["user_id"], User.is_active.is_(True)).first()
    if not user:
        return RedirectResponse("/login", status_code=303)

    proctor_store.superadmin_otps.pop(pending_email, None)
    request.session.clear()
    request.session["csrf_token"] = secrets.token_urlsafe(32)
    request.session["user_id"] = user.id
    user.last_login_at = datetime.now(timezone.utc)
    log_audit(db, "superadmin.login_verified", user, "User", user.id, {"ip": ip})
    db.commit()
    return RedirectResponse("/super-admin/dashboard", status_code=303)


@router.get("/register")
def register_page(request: Request, db: Session = Depends(get_db)):
    departments = db.query(Department).order_by(Department.name.asc()).all()
    return render(request, "auth/register.html", db, departments=departments)


@router.post("/auth/register")
@router.post("/register")
def register_submit(
    request: Request,
    name: str = Form(...),
    email: str = Form(...),
    password: str = Form(...),
    role: str = Form("student"),
    department_id: int | None = Form(None),
    db: Session = Depends(get_db),
):
    ip = client_ip(request)
    if not rate_limiter.check(f"register:{ip}", max_requests=5, window_seconds=600):
        set_flash(request, "Too many registration requests. Please try again later.", "error")
        return RedirectResponse("/register", status_code=303)

    clean_email = email.strip().lower()
    # Public self-registration strictly restricted to student/teacher
    if role not in ("student", "teacher"):
        role = "student"
    if len(password) < 8:
        set_flash(request, "Password must be at least 8 characters.", "error")
        return RedirectResponse("/register", status_code=303)
    if db.query(User).filter(User.email == clean_email).first():
        set_flash(request, "Unable to register with that email address.", "error")
        return RedirectResponse("/register", status_code=303)

    inst = db.query(Institution).first()
    inst_id = inst.id if inst else 1
    new_user = User(
        institution_id=inst_id,
        department_id=department_id,
        institutional_id=generate_institutional_id(db, role, inst_id),
        name=name.strip()[:160],
        email=clean_email,
        password_hash=hash_password(password),
        role=role,
    )
    db.add(new_user)
    db.flush()
    log_audit(db, "user.registered", new_user, "User", new_user.id, {"role": role, "ip": ip})
    db.commit()
    set_flash(
        request,
        f"Registration complete! Your Institutional ID is {new_user.institutional_id}. Please sign in.",
        "success",
    )
    return RedirectResponse("/login", status_code=303)


@router.get("/forgot-password")
def forgot_password_page(request: Request, db: Session = Depends(get_db)):
    departments = db.query(Department).order_by(Department.name.asc()).all()
    return render(request, "auth/forgot_password.html", db, departments=departments)


@router.post("/forgot-password/admin-request")
def forgot_password_admin_request(
    request: Request,
    email: str = Form(...),
    institutional_id: str = Form(""),
    department_name: str = Form(""),
    reason: str = Form(""),
    db: Session = Depends(get_db),
):
    ip = client_ip(request)
    if not rate_limiter.check(f"pwdreq:{ip}", max_requests=5, window_seconds=600):
        set_flash(request, "Too many recovery requests. Please try again later.", "error")
        return RedirectResponse("/forgot-password", status_code=303)

    req = AdminPasswordResetRequest(
        email=email.strip().lower()[:180],
        institutional_id=institutional_id.strip()[:60] or None,
        department_name=department_name.strip()[:160] or None,
        reason=reason.strip()[:500] or "Password recovery request",
        status="pending",
    )
    db.add(req)
    log_audit(db, "password_request.submitted", None, "AdminPasswordResetRequest", None, {"email": req.email, "ip": ip})
    db.commit()
    set_flash(request, "Your recovery request has been queued for SuperAdmin / Department Admin review.", "success")
    return RedirectResponse("/forgot-password", status_code=303)


@router.post("/auth/logout")
def logout(request: Request, db: Session = Depends(get_db), user: User | None = Depends(get_optional_user)):
    if user:
        log_audit(db, "user.logout", user, "User", user.id)
        db.commit()
    request.session.clear()
    return RedirectResponse("/login", status_code=303)
