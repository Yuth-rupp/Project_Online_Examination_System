from sqlalchemy.orm import Session
from app.models import (
    AdminPasswordResetRequest,
    Course,
    Department,
    DepartmentTeacher,
    Enrollment,
    Exam,
    Institution,
    Question,
    SupportTicket,
    SystemSetting,
    User,
)
from app.security import hash_password
from app.services.audit import log_audit, push_notification
from app.services.id_generator import generate_institutional_id


def seed_demo_data(db: Session) -> None:
    if db.query(User).count() > 0:
        return

    inst = Institution(name="Royal University of Data Science", code="RUDS", domain="examsystem.edu", is_active=True)
    db.add(inst)
    db.flush()

    dept_ds = Department(institution_id=inst.id, name="Data Science & Engineering", code="DSE")
    dept_cs = Department(institution_id=inst.id, name="Computer Science", code="CS")
    db.add_all([dept_ds, dept_cs])
    db.flush()

    super_admin = User(
        institution_id=inst.id,
        department_id=dept_ds.id,
        institutional_id=generate_institutional_id(db, "super_admin", inst.id),
        name="Super Admin",
        email="superadmin@examsystem.edu",
        password_hash=hash_password("Admin@1234"),
        role="super_admin",
    )
    admin = User(
        institution_id=inst.id,
        department_id=dept_ds.id,
        institutional_id=generate_institutional_id(db, "admin", inst.id),
        name="Department Admin",
        email="admin@examsystem.edu",
        password_hash=hash_password("Admin@1234"),
        role="admin",
    )
    teacher = User(
        institution_id=inst.id,
        department_id=dept_ds.id,
        institutional_id=generate_institutional_id(db, "teacher", inst.id),
        name="Dr. Sovannara Lecturer",
        email="teacher@examsystem.edu",
        password_hash=hash_password("Teacher@1234"),
        role="teacher",
    )
    student = User(
        institution_id=inst.id,
        department_id=dept_ds.id,
        institutional_id=generate_institutional_id(db, "student", inst.id),
        name="Demo Student",
        email="student@examsystem.edu",
        password_hash=hash_password("Student@1234"),
        role="student",
    )
    db.add_all([super_admin, admin, teacher, student])
    db.flush()

    db.add(DepartmentTeacher(department_id=dept_ds.id, teacher_id=teacher.id))

    course = Course(
        institution_id=inst.id,
        department_id=dept_ds.id,
        teacher_id=teacher.id,
        code="DSE-301",
        title="Web Application & Machine Learning Systems",
        description="Official midterm & final assessment track with live webcam proctoring.",
    )
    db.add(course)
    db.flush()

    db.add(Enrollment(course_id=course.id, student_id=student.id))

    exam = Exam(
        course_id=course.id,
        teacher_id=teacher.id,
        title="Midterm Examination — Web Architecture & ML",
        description="Includes auto-scored MCQ/True-False items plus a structured rubric essay.",
        access_code="EXAM2026",
        duration_minutes=45,
        passing_score_pct=50.0,
        proctoring_enabled=True,
        max_flags_allowed=5,
        status="published",
    )
    db.add(exam)
    db.flush()

    db.add_all([
        Question(
            exam_id=exam.id,
            question_type="mcq",
            prompt="Which HTTP status code indicates that an authenticated user is not permitted to access a resource?",
            options=["400 Bad Request", "401 Unauthorized", "403 Forbidden", "404 Not Found"],
            correct_answer="403 Forbidden",
            difficulty="easy",
            points=5,
        ),
        Question(
            exam_id=exam.id,
            question_type="true_false",
            prompt="Evaluating a supervised ML model exclusively on its training dataset provides an unbiased estimate of test accuracy.",
            options=["True", "False"],
            correct_answer="False",
            difficulty="easy",
            points=5,
        ),
        Question(
            exam_id=exam.id,
            question_type="essay",
            prompt="Explain how a proctor key handshake and CSRF protection strengthen academic integrity in an online exam system.",
            essay_rubric="Auto-split via RubricSplitter (Accuracy 40% / Depth 40% / Clarity 20%)",
            difficulty="medium",
            points=10,
        ),
    ])

    db.add(SupportTicket(
        user_id=student.id,
        department_id=dept_ds.id,
        subject="Webcam permission check before midterm",
        category="Proctoring & Camera",
        message="Please confirm if external USB webcams are supported in the pre-exam verification room.",
        status="open",
    ))

    db.add(AdminPasswordResetRequest(
        email="admin@examsystem.edu",
        institutional_id=admin.institutional_id,
        department_name=dept_ds.name,
        reason="Sample verification request for SuperAdmin Password Requests console.",
        status="pending",
    ))

    db.add_all([
        SystemSetting(key="site_name", value="ExamSystem", description="Platform identity displayed across all portals in real-time."),
        SystemSetting(key="max_cheat_flags", value="5", description="Maximum proctoring violation flags before auto-flagging a session."),
        SystemSetting(key="proctor_poll_interval_sec", value="5", description="Polling interval in seconds for proctor frames and alerts."),
        SystemSetting(key="allow_self_registration", value="true", description="Allow students and teachers to register on /register."),
    ])

    push_notification(db, student.id, "Welcome to ExamSystem", "Midterm Exam (EXAM2026) is published and ready for verification.", "exam")
    push_notification(db, teacher.id, "Exam Published", "Midterm Examination (EXAM2026) is live in your Teacher Console.", "exam")
    push_notification(db, admin.id, "New Support Ticket", "Demo Student opened a ticket regarding webcam permissions.", "support")
    log_audit(db, "system.seeded", super_admin, "Institution", inst.id, {"message": "Initial platform seed completed"})
    db.commit()
