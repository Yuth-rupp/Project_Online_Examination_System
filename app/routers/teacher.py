import csv
import io
import secrets
from datetime import datetime, timezone

from fastapi import APIRouter, Body, Depends, File, Form, Request, UploadFile
from fastapi.responses import RedirectResponse, StreamingResponse
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import (
    Answer,
    Course,
    Exam,
    ExamSession,
    Institution,
    Question,
    Submission,
    SupportTicket,
    User,
)
from app.security import hash_password, require_roles, sanitize_csv_cell, verify_password
from app.services.audit import log_audit, push_notification
from app.services.proctor_store import proctor_store
from app.services.rubric import split_rubric
from app.templating import render, set_flash

router = APIRouter(prefix="/teacher", tags=["Teacher"])
MAX_CSV_BYTES = 2 * 1024 * 1024  # 2 MB


@router.get("/dashboard")
def teacher_dashboard(request: Request, user: User = Depends(require_roles(["teacher"])), db: Session = Depends(get_db)):
    courses = db.query(Course).filter(Course.teacher_id == user.id).order_by(Course.id.desc()).all()
    exams = db.query(Exam).filter(Exam.teacher_id == user.id).order_by(Exam.id.desc()).all()
    exam_ids = [e.id for e in exams]
    subs = db.query(Submission).filter(Submission.exam_id.in_(exam_ids)).order_by(Submission.submitted_at.desc()).all() if exam_ids else []
    pending_subs = [s for s in subs if s.grading_status == "pending_review"]
    active_sessions = db.query(ExamSession).filter(ExamSession.exam_id.in_(exam_ids), ExamSession.status == "active").count() if exam_ids else 0
    avg_score = round(sum(s.percentage for s in subs) / len(subs), 1) if subs else 0.0

    recent_subs = []
    for s in subs[:6]:
        st = db.query(User).filter(User.id == s.student_id).first()
        ex = db.query(Exam).filter(Exam.id == s.exam_id).first()
        recent_subs.append({"sub": s, "student": st, "exam": ex})

    return render(
        request,
        "teacher/dashboard.html",
        db,
        user=user,
        active_nav="dashboard",
        courses=courses,
        exams=exams,
        total_submissions=len(subs),
        pending_count=len(pending_subs),
        active_sessions=active_sessions,
        avg_score=avg_score,
        recent_subs=recent_subs,
    )


@router.post("/courses/store")
def create_course(
    request: Request,
    code: str = Form(...),
    title: str = Form(...),
    description: str = Form(""),
    user: User = Depends(require_roles(["teacher"])),
    db: Session = Depends(get_db),
):
    inst = db.query(Institution).first()
    course = Course(
        institution_id=user.institution_id or (inst.id if inst else 1),
        department_id=user.department_id,
        teacher_id=user.id,
        code=code.strip().upper()[:40],
        title=title.strip()[:200],
        description=description.strip()[:1000],
    )
    db.add(course)
    db.flush()
    log_audit(db, "course.created", user, "Course", course.id, {"code": course.code})
    db.commit()
    set_flash(request, f"Course {course.code} created.", "success")
    return RedirectResponse("/teacher/question-bank", status_code=303)


@router.get("/question-bank")
def question_bank(request: Request, user: User = Depends(require_roles(["teacher"])), db: Session = Depends(get_db)):
    courses = db.query(Course).filter(Course.teacher_id == user.id).order_by(Course.id.desc()).all()
    exams = db.query(Exam).filter(Exam.teacher_id == user.id).order_by(Exam.id.desc()).all()
    exam_cards = []
    for e in exams:
        qs = db.query(Question).filter(Question.exam_id == e.id).order_by(Question.id.asc()).all()
        c = db.query(Course).filter(Course.id == e.course_id).first()
        exam_cards.append({"exam": e, "course": c, "questions": qs})
    return render(
        request,
        "teacher/question_bank.html",
        db,
        user=user,
        active_nav="question_bank",
        courses=courses,
        exam_cards=exam_cards,
    )


@router.post("/exams")
def create_exam(
    request: Request,
    course_id: int = Form(...),
    title: str = Form(...),
    access_code: str = Form(""),
    duration_minutes: int = Form(45),
    passing_score_pct: float = Form(50.0),
    description: str = Form(""),
    user: User = Depends(require_roles(["teacher"])),
    db: Session = Depends(get_db),
):
    course = db.query(Course).filter(Course.id == course_id, Course.teacher_id == user.id).first()
    if not course:
        set_flash(request, "Invalid course selection.", "error")
        return RedirectResponse("/teacher/question-bank", status_code=303)

    code = access_code.strip().upper()[:40] or f"EX{secrets.token_hex(3).upper()}"
    if db.query(Exam).filter(Exam.access_code == code).first():
        set_flash(request, f"Access code '{code}' is already in use.", "error")
        return RedirectResponse("/teacher/question-bank", status_code=303)

    exam = Exam(
        course_id=course.id,
        teacher_id=user.id,
        title=title.strip()[:220],
        description=description.strip()[:1000],
        access_code=code,
        duration_minutes=max(5, min(300, duration_minutes)),
        passing_score_pct=max(0.0, min(100.0, passing_score_pct)),
        proctoring_enabled=True,
        status="published",
    )
    db.add(exam)
    db.flush()
    log_audit(db, "exam.created", user, "Exam", exam.id, {"access_code": code})
    db.commit()
    set_flash(request, f"Exam '{exam.title}' published with Access Code: {exam.access_code}", "success")
    return RedirectResponse("/teacher/question-bank", status_code=303)


@router.post("/questions")
def add_question(
    request: Request,
    exam_id: int = Form(...),
    question_type: str = Form("mcq"),
    prompt: str = Form(...),
    options_raw: str = Form(""),
    correct_answer: str = Form(""),
    difficulty: str = Form("medium"),
    points: int = Form(5),
    user: User = Depends(require_roles(["teacher"])),
    db: Session = Depends(get_db),
):
    exam = db.query(Exam).filter(Exam.id == exam_id, Exam.teacher_id == user.id).first()
    if not exam:
        set_flash(request, "Exam not found or not owned by your account.", "error")
        return RedirectResponse("/teacher/question-bank", status_code=303)

    opts = None
    if question_type == "mcq":
        opts = [o.strip() for o in options_raw.split("|") if o.strip()]
    elif question_type == "true_false":
        opts = ["True", "False"]

    q = Question(
        exam_id=exam.id,
        question_type=question_type if question_type in ("mcq", "true_false", "essay") else "mcq",
        prompt=prompt.strip(),
        options=opts,
        correct_answer=correct_answer.strip() if question_type != "essay" else None,
        essay_rubric="Auto-split via RubricSplitter (40/40/20)" if question_type == "essay" else None,
        difficulty=difficulty if difficulty in ("easy", "medium", "hard") else "medium",
        points=max(1, min(100, int(points))),
    )
    db.add(q)
    db.commit()
    set_flash(request, "Question added to exam.", "success")
    return RedirectResponse("/teacher/question-bank", status_code=303)


@router.post("/questions/{question_id}/delete")
def delete_question(
    question_id: int,
    request: Request,
    user: User = Depends(require_roles(["teacher"])),
    db: Session = Depends(get_db),
):
    q = db.query(Question).filter(Question.id == question_id).first()
    if q:
        exam = db.query(Exam).filter(Exam.id == q.exam_id, Exam.teacher_id == user.id).first()
        if exam:
            db.delete(q)
            db.commit()
            set_flash(request, "Question removed.", "success")
    return RedirectResponse("/teacher/question-bank", status_code=303)


@router.post("/exams/{exam_id}/import-csv")
async def import_csv_questions(
    exam_id: int,
    request: Request,
    file: UploadFile = File(...),
    user: User = Depends(require_roles(["teacher"])),
    db: Session = Depends(get_db),
):
    exam = db.query(Exam).filter(Exam.id == exam_id, Exam.teacher_id == user.id).first()
    if not exam:
        set_flash(request, "Exam not found or access denied.", "error")
        return RedirectResponse("/teacher/question-bank", status_code=303)

    if not (file.filename or "").lower().endswith(".csv"):
        set_flash(request, "Only .csv files are allowed for question imports.", "error")
        return RedirectResponse("/teacher/question-bank", status_code=303)

    data = await file.read()
    if len(data) > MAX_CSV_BYTES:
        set_flash(request, "CSV file exceeds maximum size of 2 MB.", "error")
        return RedirectResponse("/teacher/question-bank", status_code=303)

    raw = data.decode("utf-8-sig", errors="replace")
    reader = csv.DictReader(io.StringIO(raw))
    count = 0
    for row in reader:
        prompt = (row.get("prompt") or "").strip()
        if not prompt:
            continue
        q_type = (row.get("question_type") or "mcq").strip().lower()
        if q_type not in ("mcq", "true_false", "essay"):
            q_type = "mcq"
        opts = [o.strip() for o in (row.get("options") or "").split("|") if o.strip()] if row.get("options") else None
        try:
            pts = int(float(row.get("points") or 5))
        except ValueError:
            pts = 5
        db.add(Question(
            exam_id=exam.id,
            question_type=q_type,
            prompt=prompt,
            options=opts,
            correct_answer=(row.get("correct_answer") or "").strip() or None,
            difficulty=(row.get("difficulty") or "medium").strip().lower(),
            points=max(1, min(100, pts)),
        ))
        count += 1
    db.commit()
    set_flash(request, f"Imported {count} question(s) from CSV.", "success")
    return RedirectResponse("/teacher/question-bank", status_code=303)


@router.get("/exams/{exam_id}/preview")
def preview_exam(exam_id: int, request: Request, user: User = Depends(require_roles(["teacher"])), db: Session = Depends(get_db)):
    exam = db.query(Exam).filter(Exam.id == exam_id, Exam.teacher_id == user.id).first()
    if not exam:
        return RedirectResponse("/teacher/question-bank", status_code=303)
    questions = db.query(Question).filter(Question.exam_id == exam.id).order_by(Question.id.asc()).all()
    return render(request, "teacher/preview_exam.html", db, user=user, active_nav="question_bank", exam=exam, questions=questions)


# --- LIVE PROCTORING MONITORING ---
@router.get("/monitoring")
def monitoring_console(request: Request, user: User = Depends(require_roles(["teacher"])), db: Session = Depends(get_db)):
    exams = db.query(Exam).filter(Exam.teacher_id == user.id).all()
    exam_ids = [e.id for e in exams]
    sessions = (
        db.query(ExamSession)
        .filter(ExamSession.exam_id.in_(exam_ids))
        .order_by(ExamSession.started_at.desc())
        .limit(25)
        .all()
        if exam_ids
        else []
    )
    sess_rows = []
    for s in sessions:
        st = db.query(User).filter(User.id == s.student_id).first()
        ex = db.query(Exam).filter(Exam.id == s.exam_id).first()
        sess_rows.append({"session": s, "student": st, "exam": ex})
    return render(request, "teacher/monitoring.html", db, user=user, active_nav="monitoring", exams=exams, sess_rows=sess_rows)


@router.get("/monitoring/pending-keys")
def monitoring_pending_keys(user: User = Depends(require_roles(["teacher", "admin", "super_admin"]))):
    return proctor_store.get_pending_keys()


@router.post("/monitoring/approve-proctor-key")
def monitoring_approve_key(
    payload: dict = Body(...),
    user: User = Depends(require_roles(["teacher", "admin", "super_admin"])),
    db: Session = Depends(get_db),
):
    key = str(payload.get("proctor_key", ""))
    decision = "approved" if payload.get("decision") == "approved" else "denied"
    res = proctor_store.approve_key(key, decision)
    if res:
        log_audit(db, f"proctor.key_{decision}", user, "Exam", res["exam_id"], {"student": res["student_name"], "key": key})
        db.commit()
    return {"ok": res is not None, "item": res}


@router.get("/monitoring/latest-frames")
def monitoring_latest_frames(user: User = Depends(require_roles(["teacher", "admin", "super_admin"]))):
    return proctor_store.get_latest_frames()


@router.get("/monitoring/cheat-alerts")
def monitoring_cheat_alerts(user: User = Depends(require_roles(["teacher", "admin", "super_admin"]))):
    return proctor_store.get_alerts()


@router.post("/monitoring/end-exam")
def end_exam_sessions(
    request: Request,
    exam_id: int | None = Form(None),
    user: User = Depends(require_roles(["teacher"])),
    db: Session = Depends(get_db),
):
    owned_ids = [e.id for e in db.query(Exam).filter(Exam.teacher_id == user.id).all()]
    target_ids = [exam_id] if (exam_id and exam_id in owned_ids) else owned_ids
    if target_ids:
        db.query(ExamSession).filter(ExamSession.exam_id.in_(target_ids), ExamSession.status == "active").update(
            {"status": "ended", "ended_at": datetime.now(timezone.utc)},
            synchronize_session=False,
        )
        for eid in target_ids:
            proctor_store.clear_exam(eid)
        log_audit(db, "monitoring.session_ended", user, "Exam", exam_id or "owned")
        db.commit()
    set_flash(request, "Active proctoring session(s) ended and logs finalized.", "success")
    return RedirectResponse("/teacher/monitoring", status_code=303)


@router.get("/monitoring/export-log")
def export_monitoring_log(user: User = Depends(require_roles(["teacher", "admin", "super_admin"])), db: Session = Depends(get_db)):
    q = db.query(ExamSession)
    if user.role == "teacher":
        owned_ids = [e.id for e in db.query(Exam).filter(Exam.teacher_id == user.id).all()]
        q = q.filter(ExamSession.exam_id.in_(owned_ids)) if owned_ids else q.filter(ExamSession.id == -1)
    sessions = q.order_by(ExamSession.started_at.desc()).all()
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["Session ID", "Student", "Institutional ID", "Exam", "Status", "Flags", "Started At"])
    for s in sessions:
        st = db.query(User).filter(User.id == s.student_id).first()
        ex = db.query(Exam).filter(Exam.id == s.exam_id).first()
        w.writerow([
            s.id,
            sanitize_csv_cell(st.name if st else ""),
            sanitize_csv_cell(st.institutional_id if st else ""),
            sanitize_csv_cell(ex.title if ex else ""),
            sanitize_csv_cell(s.status),
            s.flag_count,
            s.started_at.isoformat(),
        ])
    buf.seek(0)
    return StreamingResponse(iter([buf.getvalue()]), media_type="text/csv", headers={"Content-Disposition": "attachment; filename=proctoring_session_log.csv"})


# --- GRADING QUEUE & RUBRIC SPLITTER EVALUATOR ---
@router.get("/grading")
def grading_queue(request: Request, user: User = Depends(require_roles(["teacher"])), db: Session = Depends(get_db)):
    owned_ids = [e.id for e in db.query(Exam).filter(Exam.teacher_id == user.id).all()]
    subs = db.query(Submission).filter(Submission.exam_id.in_(owned_ids)).order_by(Submission.submitted_at.desc()).all() if owned_ids else []
    rows = []
    for s in subs:
        st = db.query(User).filter(User.id == s.student_id).first()
        ex = db.query(Exam).filter(Exam.id == s.exam_id).first()
        rows.append({"sub": s, "student": st, "exam": ex})
    return render(request, "teacher/grading_queue.html", db, user=user, active_nav="grading", rows=rows)


@router.get("/grading/evaluate/{submission_id}")
def evaluate_submission_page(
    submission_id: int,
    request: Request,
    user: User = Depends(require_roles(["teacher"])),
    db: Session = Depends(get_db),
):
    sub = db.query(Submission).filter(Submission.id == submission_id).first()
    if not sub:
        return RedirectResponse("/teacher/grading", status_code=303)
    exam = db.query(Exam).filter(Exam.id == sub.exam_id, Exam.teacher_id == user.id).first()
    if not exam:
        return RedirectResponse("/teacher/grading", status_code=303)
    student = db.query(User).filter(User.id == sub.student_id).first()
    answers = db.query(Answer).filter(Answer.submission_id == sub.id).all()
    q_map = {q.id: q for q in db.query(Question).filter(Question.exam_id == sub.exam_id).all()}
    essay_max = sum(q.points for q in q_map.values() if q.question_type == "essay")
    rubric = split_rubric(essay_max)
    saved_rubric = sub.grading_rubric or {"accuracy": 0, "depth": 0, "clarity": 0}
    return render(
        request,
        "teacher/evaluate.html",
        db,
        user=user,
        active_nav="grading",
        sub=sub,
        student=student,
        exam=exam,
        answers=answers,
        q_map=q_map,
        rubric=rubric,
        saved_rubric=saved_rubric,
    )


@router.post("/grading/store/{submission_id}")
def save_rubric_grade(
    submission_id: int,
    request: Request,
    accuracy: float = Form(0),
    depth: float = Form(0),
    clarity: float = Form(0),
    teacher_feedback: str = Form(""),
    user: User = Depends(require_roles(["teacher"])),
    db: Session = Depends(get_db),
):
    sub = db.query(Submission).filter(Submission.id == submission_id).first()
    if not sub:
        return RedirectResponse("/teacher/grading", status_code=303)
    exam = db.query(Exam).filter(Exam.id == sub.exam_id, Exam.teacher_id == user.id).first()
    if not exam:
        return RedirectResponse("/teacher/grading", status_code=303)

    questions = db.query(Question).filter(Question.exam_id == sub.exam_id).all()
    essay_max = sum(q.points for q in questions if q.question_type == "essay")
    rubric_max = split_rubric(essay_max)

    acc = min(max(0.0, accuracy), float(rubric_max["accuracy"]))
    dep = min(max(0.0, depth), float(rubric_max["depth"]))
    cla = min(max(0.0, clarity), float(rubric_max["clarity"]))
    essay_earned = round(acc + dep + cla, 2)

    sub.essay_points = essay_earned
    sub.earned_points = round(sub.mcq_points + essay_earned, 2)
    sub.percentage = round((sub.earned_points / sub.total_points) * 100.0, 2) if sub.total_points > 0 else 0.0
    sub.is_passed = sub.percentage >= exam.passing_score_pct
    sub.grading_rubric = {"accuracy": acc, "depth": dep, "clarity": cla}
    sub.teacher_feedback = teacher_feedback.strip()[:2000]
    sub.grading_status = "graded"

    push_notification(
        db,
        sub.student_id,
        f"Grade Published: {exam.title}",
        f"Final score: {sub.earned_points}/{sub.total_points} ({sub.percentage}%) — {'PASSED' if sub.is_passed else 'NOT PASSED'}.",
        "grade",
    )
    log_audit(db, "submission.graded", user, "Submission", sub.id, {"earned": sub.earned_points, "pct": sub.percentage})
    db.commit()
    set_flash(request, f"Final grade saved ({sub.earned_points}/{sub.total_points} — {sub.percentage}%). Student notified!", "success")
    return RedirectResponse("/teacher/grading", status_code=303)


@router.get("/analytics")
def teacher_analytics(request: Request, user: User = Depends(require_roles(["teacher"])), db: Session = Depends(get_db)):
    exams = db.query(Exam).filter(Exam.teacher_id == user.id).all()
    stats = []
    for e in exams:
        subs = db.query(Submission).filter(Submission.exam_id == e.id).all()
        avg = round(sum(s.percentage for s in subs) / len(subs), 1) if subs else 0.0
        pass_rate = round((sum(1 for s in subs if s.is_passed) / len(subs)) * 100.0, 1) if subs else 0.0
        stats.append({"title": e.title, "count": len(subs), "avg": avg, "pass_rate": pass_rate})
    return render(request, "teacher/analytics.html", db, user=user, active_nav="analytics", stats=stats)


@router.get("/support")
def teacher_support(request: Request, user: User = Depends(require_roles(["teacher"])), db: Session = Depends(get_db)):
    tickets = db.query(SupportTicket).filter(SupportTicket.user_id == user.id).order_by(SupportTicket.created_at.desc()).all()
    return render(request, "teacher/support.html", db, user=user, active_nav="support", tickets=tickets)


@router.post("/support")
def teacher_support_submit(
    request: Request,
    subject: str = Form(...),
    category: str = Form("Exam Setup"),
    message: str = Form(...),
    user: User = Depends(require_roles(["teacher"])),
    db: Session = Depends(get_db),
):
    db.add(SupportTicket(user_id=user.id, department_id=user.department_id, subject=subject.strip()[:200], category=category.strip()[:60], message=message.strip()[:2000]))
    db.commit()
    set_flash(request, "Support ticket sent to Admin.", "success")
    return RedirectResponse("/teacher/support", status_code=303)


@router.get("/settings")
def teacher_settings(request: Request, user: User = Depends(require_roles(["teacher"])), db: Session = Depends(get_db)):
    return render(request, "teacher/settings.html", db, user=user, active_nav="settings")


@router.post("/settings")
def teacher_settings_update(
    request: Request,
    name: str = Form(...),
    telegram_username: str = Form(""),
    current_password: str = Form(""),
    new_password: str = Form(""),
    user: User = Depends(require_roles(["teacher"])),
    db: Session = Depends(get_db),
):
    user.name = name.strip()[:160]
    user.telegram_username = telegram_username.strip()[:80] or None
    if new_password.strip():
        if len(new_password.strip()) < 8:
            set_flash(request, "New password must be at least 8 characters.", "error")
            return RedirectResponse("/teacher/settings", status_code=303)
        if not verify_password(current_password, user.password_hash):
            set_flash(request, "Current password is incorrect.", "error")
            return RedirectResponse("/teacher/settings", status_code=303)
        user.password_hash = hash_password(new_password.strip())
    db.commit()
    set_flash(request, "Teacher settings saved.", "success")
    return RedirectResponse("/teacher/settings", status_code=303)
