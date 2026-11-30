import secrets
from datetime import datetime, timezone
from fastapi import APIRouter, Body, Depends, Form, Query, Request
from fastapi.responses import JSONResponse, RedirectResponse
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import (
    Answer,
    Course,
    Enrollment,
    Exam,
    ExamSession,
    Question,
    StudentHiddenExam,
    Submission,
    SupportTicket,
    User,
)
from app.security import hash_password, require_roles, verify_password
from app.services.audit import log_audit, push_notification
from app.services.proctor_store import proctor_store
from app.services.rubric import split_rubric
from app.templating import render, set_flash

router = APIRouter(prefix="/student", tags=["Student"])


@router.get("/dashboard")
def student_dashboard(request: Request, user: User = Depends(require_roles(["student"])), db: Session = Depends(get_db)):
    enrolled_ids = [e.course_id for e in db.query(Enrollment).filter(Enrollment.student_id == user.id).all()]
    hidden_ids = {h.exam_id for h in db.query(StudentHiddenExam).filter(StudentHiddenExam.student_id == user.id).all()}

    exams = (
        db.query(Exam)
        .filter(Exam.course_id.in_(enrolled_ids), Exam.status == "published")
        .order_by(Exam.id.desc())
        .all()
        if enrolled_ids
        else []
    )
    exams = [e for e in exams if e.id not in hidden_ids]
    submissions = (
        db.query(Submission)
        .filter(Submission.student_id == user.id)
        .order_by(Submission.submitted_at.desc())
        .all()
    )
    sub_by_exam = {s.exam_id: s for s in submissions}
    avg_score = round(sum(s.percentage for s in submissions) / len(submissions), 1) if submissions else 0.0
    pass_count = sum(1 for s in submissions if s.is_passed)

    exam_rows = []
    for e in exams:
        c = db.query(Course).filter(Course.id == e.course_id).first()
        exam_rows.append({
            "exam": e,
            "course": c,
            "question_count": db.query(Question).filter(Question.exam_id == e.id).count(),
            "submission": sub_by_exam.get(e.id),
        })

    return render(
        request,
        "student/dashboard.html",
        db,
        user=user,
        active_nav="dashboard",
        exam_rows=exam_rows,
        submissions=submissions,
        avg_score=avg_score,
        pass_count=pass_count,
        enrolled_count=len(enrolled_ids),
    )


@router.get("/exams")
def student_exams(request: Request, user: User = Depends(require_roles(["student"])), db: Session = Depends(get_db)):
    enrolled_ids = [e.course_id for e in db.query(Enrollment).filter(Enrollment.student_id == user.id).all()]
    hidden_ids = {h.exam_id for h in db.query(StudentHiddenExam).filter(StudentHiddenExam.student_id == user.id).all()}
    exams = (
        db.query(Exam)
        .filter(Exam.course_id.in_(enrolled_ids), Exam.status == "published")
        .order_by(Exam.id.desc())
        .all()
        if enrolled_ids
        else []
    )
    exams = [e for e in exams if e.id not in hidden_ids]
    subs = {s.exam_id: s for s in db.query(Submission).filter(Submission.student_id == user.id).all()}
    rows = []
    for e in exams:
        c = db.query(Course).filter(Course.id == e.course_id).first()
        rows.append({
            "exam": e,
            "course": c,
            "question_count": db.query(Question).filter(Question.exam_id == e.id).count(),
            "submission": subs.get(e.id),
        })
    return render(request, "student/exams.html", db, user=user, active_nav="exams", exam_rows=rows)


@router.post("/verify-code")
def verify_access_code(
    request: Request,
    access_code: str = Form(...),
    user: User = Depends(require_roles(["student"])),
    db: Session = Depends(get_db),
):
    code = access_code.strip().upper()
    exam = db.query(Exam).filter(Exam.access_code == code, Exam.status == "published").first()
    if not exam:
        set_flash(request, f"No active exam found with access code '{code}'.", "error")
        return RedirectResponse("/student/exams", status_code=303)

    if not db.query(Enrollment).filter(Enrollment.course_id == exam.course_id, Enrollment.student_id == user.id).first():
        db.add(Enrollment(course_id=exam.course_id, student_id=user.id))
        db.commit()

    return RedirectResponse(f"/student/exam/verification?code={exam.access_code}", status_code=303)


@router.get("/exam/verification")
def exam_verification_room(
    request: Request,
    code: str = Query(""),
    exam_id: int | None = Query(None),
    user: User = Depends(require_roles(["student"])),
    db: Session = Depends(get_db),
):
    exam = None
    if exam_id:
        exam = db.query(Exam).filter(Exam.id == exam_id, Exam.status == "published").first()
    elif code:
        exam = db.query(Exam).filter(Exam.access_code == code.strip().upper(), Exam.status == "published").first()
    if not exam:
        exam = db.query(Exam).filter(Exam.status == "published").first()
    if not exam:
        set_flash(request, "No published exams are currently available.", "error")
        return RedirectResponse("/student/exams", status_code=303)

    if db.query(Submission).filter(Submission.exam_id == exam.id, Submission.student_id == user.id).first():
        set_flash(request, "You have already submitted this examination.", "info")
        return RedirectResponse("/student/history", status_code=303)

    proctor_key = f"PK-{exam.id}-{user.id}-{secrets.token_hex(4).upper()}"
    course = db.query(Course).filter(Course.id == exam.course_id).first()
    q_count = db.query(Question).filter(Question.exam_id == exam.id).count()
    return render(
        request,
        "student/exam_room.html",
        db,
        user=user,
        active_nav="exams",
        exam=exam,
        course=course,
        q_count=q_count,
        proctor_key=proctor_key,
    )


@router.post("/exams/register-proctor-key")
def register_proctor_key(
    payload: dict = Body(...),
    user: User = Depends(require_roles(["student"])),
    db: Session = Depends(get_db),
):
    exam_id = int(payload.get("exam_id", 0))
    proctor_key = str(payload.get("proctor_key", "")).strip()
    exam = db.query(Exam).filter(Exam.id == exam_id, Exam.status == "published").first()
    if not exam or not proctor_key:
        return JSONResponse({"error": "Invalid exam or proctor key"}, status_code=400)

    item = proctor_store.register_key(
        proctor_key=proctor_key,
        student_id=user.id,
        student_name=user.name,
        institutional_id=user.institutional_id,
        exam_id=exam.id,
        exam_title=exam.title,
    )
    return {"status": "key_registered_awaiting_teacher", "item": item}


@router.get("/exams/proctor-key-status")
def proctor_key_status(
    proctor_key: str = Query(...),
    user: User = Depends(require_roles(["student"])),
):
    return {"proctor_key": proctor_key, "status": proctor_store.get_key_status(proctor_key)}


@router.post("/exams/stream-frame")
def stream_proctor_frame(
    payload: dict = Body(...),
    user: User = Depends(require_roles(["student"])),
    db: Session = Depends(get_db),
):
    proctor_key = str(payload.get("proctor_key", ""))
    image = str(payload.get("image", ""))
    session_id = payload.get("session_id")
    flag_count = 0
    if session_id:
        s = db.query(ExamSession).filter(ExamSession.id == int(session_id), ExamSession.student_id == user.id).first()
        if s:
            flag_count = s.flag_count
    ok = proctor_store.store_frame(proctor_key, user.id, image, flag_count=flag_count)
    return {"ok": ok}


@router.post("/exams/log-violation")
def log_proctor_violation(
    payload: dict = Body(...),
    user: User = Depends(require_roles(["student"])),
    db: Session = Depends(get_db),
):
    session_id = int(payload.get("session_id", 0))
    reason = str(payload.get("reason", "Tab switch / window focus lost"))[:200]
    sess = db.query(ExamSession).filter(ExamSession.id == session_id, ExamSession.student_id == user.id).first()
    if not sess:
        return JSONResponse({"error": "Session not found"}, status_code=404)

    exam = db.query(Exam).filter(Exam.id == sess.exam_id).first()
    events = list(sess.flag_events or [])
    events.append({"reason": reason, "timestamp": datetime.now(timezone.utc).isoformat()})
    sess.flag_events = events
    sess.flag_count = len(events)
    if exam and sess.flag_count >= exam.max_flags_allowed:
        sess.status = "flagged"
    log_audit(db, "proctor.violation", user, "ExamSession", sess.id, {"reason": reason, "flags": sess.flag_count})
    db.commit()

    proctor_store.record_alert(
        student_name=user.name,
        institutional_id=user.institutional_id,
        exam_title=exam.title if exam else f"Exam #{sess.exam_id}",
        reason=reason,
        flag_count=sess.flag_count,
    )
    return {"flag_count": sess.flag_count, "status": sess.status}


@router.get("/exams/{exam_id}/start")
def start_live_exam(
    exam_id: int,
    request: Request,
    proctor_key: str = Query(""),
    user: User = Depends(require_roles(["student"])),
    db: Session = Depends(get_db),
):
    exam = db.query(Exam).filter(Exam.id == exam_id, Exam.status == "published").first()
    if not exam:
        set_flash(request, "Exam not found or closed.", "error")
        return RedirectResponse("/student/exams", status_code=303)

    if db.query(Submission).filter(Submission.exam_id == exam_id, Submission.student_id == user.id).first():
        set_flash(request, "You have already submitted this exam.", "info")
        return RedirectResponse("/student/history", status_code=303)

    sess = (
        db.query(ExamSession)
        .filter(ExamSession.exam_id == exam_id, ExamSession.student_id == user.id, ExamSession.status == "active")
        .first()
    )
    if not sess:
        key = proctor_key or f"PK-{exam.id}-{user.id}-{secrets.token_hex(4).upper()}"
        sess = ExamSession(exam_id=exam_id, student_id=user.id, proctor_key=key, status="active", flag_count=0, flag_events=[])
        db.add(sess)
        log_audit(db, "exam.started", user, "Exam", exam.id)
        db.commit()
        db.refresh(sess)

    questions = db.query(Question).filter(Question.exam_id == exam_id).order_by(Question.id.asc()).all()
    course = db.query(Course).filter(Course.id == exam.course_id).first()
    return render(
        request,
        "student/live_test.html",
        db,
        user=user,
        active_nav="exams",
        exam=exam,
        course=course,
        exam_session=sess,
        questions=questions,
    )


@router.post("/history")
async def submit_exam_answers(
    request: Request,
    user: User = Depends(require_roles(["student"])),
    db: Session = Depends(get_db),
):
    form = await request.form()
    exam_id = int(form.get("exam_id", 0))
    session_id = int(form.get("session_id", 0)) if form.get("session_id") else None
    exam = db.query(Exam).filter(Exam.id == exam_id).first()
    if not exam:
        set_flash(request, "Exam not found.", "error")
        return RedirectResponse("/student/exams", status_code=303)

    if db.query(Submission).filter(Submission.exam_id == exam_id, Submission.student_id == user.id).first():
        return RedirectResponse("/student/history", status_code=303)

    questions = db.query(Question).filter(Question.exam_id == exam_id).order_by(Question.id.asc()).all()
    total_pts = sum(q.points for q in questions)
    mcq_pts = 0.0
    has_essay = False

    sub = Submission(exam_id=exam.id, student_id=user.id, session_id=session_id, total_points=total_pts)
    db.add(sub)
    db.flush()

    for q in questions:
        resp = str(form.get(f"q_{q.id}", "")).strip()
        is_correct = None
        awarded = 0.0
        if q.question_type in ("mcq", "true_false"):
            expected = (q.correct_answer or "").strip().lower()
            is_correct = bool(expected) and (resp.lower() == expected)
            awarded = float(q.points) if is_correct else 0.0
            mcq_pts += awarded
        else:
            has_essay = True
        db.add(Answer(submission_id=sub.id, question_id=q.id, response_text=resp, is_correct=is_correct, points_awarded=awarded))

    sub.mcq_points = round(mcq_pts, 2)
    sub.earned_points = round(mcq_pts, 2)
    sub.percentage = round((sub.earned_points / total_pts) * 100.0, 2) if total_pts > 0 else 0.0
    sub.is_passed = sub.percentage >= exam.passing_score_pct
    sub.grading_status = "pending_review" if has_essay else "auto_graded"

    if session_id:
        sess = db.query(ExamSession).filter(ExamSession.id == session_id, ExamSession.student_id == user.id).first()
        if sess:
            sess.status = "submitted"
            sess.ended_at = datetime.now(timezone.utc)

    if exam.teacher_id:
        push_notification(
            db,
            exam.teacher_id,
            f"New Submission: {exam.title}",
            f"{user.name} ({user.institutional_id}) submitted — {sub.percentage}% ({sub.grading_status.replace('_', ' ')}).",
            "submission",
        )
    log_audit(db, "exam.submitted", user, "Submission", sub.id, {"exam_id": exam.id, "pct": sub.percentage})
    db.commit()

    set_flash(request, f"Exam submitted successfully! Auto-scored: {sub.earned_points}/{sub.total_points} pts.", "success")
    return RedirectResponse(f"/student/review-feedback/{sub.id}", status_code=303)


@router.get("/history")
def student_history(request: Request, user: User = Depends(require_roles(["student"])), db: Session = Depends(get_db)):
    subs = db.query(Submission).filter(Submission.student_id == user.id).order_by(Submission.submitted_at.desc()).all()
    rows = []
    for s in subs:
        ex = db.query(Exam).filter(Exam.id == s.exam_id).first()
        c = db.query(Course).filter(Course.id == ex.course_id).first() if ex else None
        rows.append({"sub": s, "exam": ex, "course": c})
    return render(request, "student/history.html", db, user=user, active_nav="history", rows=rows)


@router.get("/review-feedback/{submission_id}")
def review_feedback(
    submission_id: int,
    request: Request,
    user: User = Depends(require_roles(["student"])),
    db: Session = Depends(get_db),
):
    # BOLA check: student can ONLY view their own submission
    sub = db.query(Submission).filter(Submission.id == submission_id, Submission.student_id == user.id).first()
    if not sub:
        return RedirectResponse("/student/history", status_code=303)
    exam = db.query(Exam).filter(Exam.id == sub.exam_id).first()
    answers = db.query(Answer).filter(Answer.submission_id == sub.id).all()
    q_map = {q.id: q for q in db.query(Question).filter(Question.exam_id == sub.exam_id).all()}
    essay_max = sum(q.points for q in q_map.values() if q.question_type == "essay")
    rubric_max = split_rubric(essay_max)
    return render(
        request,
        "student/feedback.html",
        db,
        user=user,
        active_nav="history",
        sub=sub,
        exam=exam,
        answers=answers,
        q_map=q_map,
        rubric_max=rubric_max,
    )


@router.get("/print-ticket")
def print_hall_ticket(request: Request, user: User = Depends(require_roles(["student"])), db: Session = Depends(get_db)):
    enrolled_ids = [e.course_id for e in db.query(Enrollment).filter(Enrollment.student_id == user.id).all()]
    exams = db.query(Exam).filter(Exam.course_id.in_(enrolled_ids), Exam.status == "published").all() if enrolled_ids else []
    return render(request, "student/print_ticket.html", db, user=user, active_nav="dashboard", exams=exams)


@router.get("/support")
def student_support(request: Request, user: User = Depends(require_roles(["student"])), db: Session = Depends(get_db)):
    tickets = db.query(SupportTicket).filter(SupportTicket.user_id == user.id).order_by(SupportTicket.created_at.desc()).all()
    return render(request, "student/support.html", db, user=user, active_nav="support", tickets=tickets)


@router.post("/support")
def student_support_submit(
    request: Request,
    subject: str = Form(...),
    category: str = Form("Technical Issue"),
    message: str = Form(...),
    user: User = Depends(require_roles(["student"])),
    db: Session = Depends(get_db),
):
    ticket = SupportTicket(
        user_id=user.id,
        department_id=user.department_id,
        subject=subject.strip()[:200],
        category=category.strip()[:60],
        message=message.strip()[:2000],
        status="open",
    )
    db.add(ticket)
    admins = db.query(User).filter(User.role.in_(["admin", "super_admin"])).all()
    for a in admins:
        push_notification(db, a.id, f"Support Ticket: {ticket.subject}", f"From {user.name} ({user.institutional_id})", "support")
    db.commit()
    set_flash(request, "Support ticket submitted! An administrator will review it shortly.", "success")
    return RedirectResponse("/student/support", status_code=303)


@router.get("/settings")
def student_settings(request: Request, user: User = Depends(require_roles(["student"])), db: Session = Depends(get_db)):
    return render(request, "student/settings.html", db, user=user, active_nav="settings")


@router.post("/settings/update")
def student_settings_update(
    request: Request,
    name: str = Form(...),
    telegram_username: str = Form(""),
    current_password: str = Form(""),
    new_password: str = Form(""),
    user: User = Depends(require_roles(["student"])),
    db: Session = Depends(get_db),
):
    user.name = name.strip()[:160]
    user.telegram_username = telegram_username.strip()[:80] or None
    if new_password.strip():
        if len(new_password.strip()) < 8:
            set_flash(request, "New password must be at least 8 characters.", "error")
            return RedirectResponse("/student/settings", status_code=303)
        if not verify_password(current_password, user.password_hash):
            set_flash(request, "Current password is incorrect.", "error")
            return RedirectResponse("/student/settings", status_code=303)
        user.password_hash = hash_password(new_password.strip())
    db.commit()
    set_flash(request, "Profile settings updated.", "success")
    return RedirectResponse("/student/settings", status_code=303)
