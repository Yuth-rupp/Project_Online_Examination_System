from datetime import datetime, timezone
from sqlalchemy import (
    Boolean,
    Column,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    JSON,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import relationship
from app.database import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Institution(Base):
    __tablename__ = "institutions"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(200), nullable=False)
    code = Column(String(30), unique=True, nullable=False, index=True)
    domain = Column(String(120), nullable=True)
    is_active = Column(Boolean, default=True, nullable=False)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)

    departments = relationship("Department", back_populates="institution", cascade="all, delete-orphan")


class Department(Base):
    __tablename__ = "departments"

    id = Column(Integer, primary_key=True, index=True)
    institution_id = Column(Integer, ForeignKey("institutions.id", ondelete="CASCADE"), nullable=False, index=True)
    name = Column(String(160), nullable=False)
    code = Column(String(30), nullable=False)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)

    institution = relationship("Institution", back_populates="departments")

    __table_args__ = (UniqueConstraint("institution_id", "code", name="uq_dept_inst_code"),)


class InstitutionalIdCounter(Base):
    __tablename__ = "institutional_id_counters"

    id = Column(Integer, primary_key=True)
    institution_id = Column(Integer, nullable=True)
    role = Column(String(30), nullable=False)
    last_sequence = Column(Integer, default=0, nullable=False)

    __table_args__ = (UniqueConstraint("institution_id", "role", name="uq_id_counter_inst_role"),)


class User(Base):
    __tablename__ = "users"

    id = Column(Integer, primary_key=True, index=True)
    institution_id = Column(Integer, ForeignKey("institutions.id", ondelete="SET NULL"), nullable=True, index=True)
    department_id = Column(Integer, ForeignKey("departments.id", ondelete="SET NULL"), nullable=True, index=True)
    institutional_id = Column(String(40), unique=True, nullable=False, index=True)
    name = Column(String(160), nullable=False)
    email = Column(String(180), unique=True, nullable=False, index=True)
    password_hash = Column(String(255), nullable=False)
    role = Column(String(30), nullable=False, index=True)  # student, teacher, admin, super_admin
    telegram_username = Column(String(80), nullable=True)
    must_change_password = Column(Boolean, default=False, nullable=False)
    is_active = Column(Boolean, default=True, nullable=False)
    last_login_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)

    department = relationship("Department", foreign_keys=[department_id])
    institution = relationship("Institution", foreign_keys=[institution_id])


class DepartmentTeacher(Base):
    __tablename__ = "department_teacher"

    id = Column(Integer, primary_key=True)
    department_id = Column(Integer, ForeignKey("departments.id", ondelete="CASCADE"), nullable=False, index=True)
    teacher_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)

    __table_args__ = (UniqueConstraint("department_id", "teacher_id", name="uq_dept_teacher"),)


class Course(Base):
    __tablename__ = "courses"

    id = Column(Integer, primary_key=True, index=True)
    institution_id = Column(Integer, ForeignKey("institutions.id", ondelete="CASCADE"), nullable=False, index=True)
    department_id = Column(Integer, ForeignKey("departments.id", ondelete="SET NULL"), nullable=True, index=True)
    teacher_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    code = Column(String(40), nullable=False, index=True)
    title = Column(String(200), nullable=False)
    description = Column(Text, default="", nullable=False)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)

    exams = relationship("Exam", back_populates="course", cascade="all, delete-orphan")


class Enrollment(Base):
    __tablename__ = "enrollments"

    id = Column(Integer, primary_key=True)
    course_id = Column(Integer, ForeignKey("courses.id", ondelete="CASCADE"), nullable=False, index=True)
    student_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    enrolled_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)

    __table_args__ = (UniqueConstraint("course_id", "student_id", name="uq_course_student"),)


class Exam(Base):
    __tablename__ = "exams"

    id = Column(Integer, primary_key=True, index=True)
    course_id = Column(Integer, ForeignKey("courses.id", ondelete="CASCADE"), nullable=False, index=True)
    teacher_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    title = Column(String(220), nullable=False)
    description = Column(Text, default="", nullable=False)
    access_code = Column(String(40), unique=True, nullable=False, index=True)
    duration_minutes = Column(Integer, default=45, nullable=False)
    passing_score_pct = Column(Float, default=50.0, nullable=False)
    proctoring_enabled = Column(Boolean, default=True, nullable=False)
    shuffle_questions = Column(Boolean, default=False, nullable=False)
    max_flags_allowed = Column(Integer, default=5, nullable=False)
    status = Column(String(30), default="published", nullable=False)  # draft, published, closed
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)

    course = relationship("Course", back_populates="exams")
    questions = relationship("Question", back_populates="exam", cascade="all, delete-orphan")


class Question(Base):
    __tablename__ = "questions"

    id = Column(Integer, primary_key=True, index=True)
    exam_id = Column(Integer, ForeignKey("exams.id", ondelete="CASCADE"), nullable=False, index=True)
    question_type = Column(String(30), default="mcq", nullable=False)  # mcq, true_false, essay
    prompt = Column(Text, nullable=False)
    options = Column(JSON, nullable=True)
    correct_answer = Column(Text, nullable=True)
    essay_rubric = Column(Text, nullable=True)
    difficulty = Column(String(20), default="medium", nullable=False)
    points = Column(Integer, default=5, nullable=False)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)

    exam = relationship("Exam", back_populates="questions")


class ExamSession(Base):
    __tablename__ = "exam_sessions"

    id = Column(Integer, primary_key=True, index=True)
    exam_id = Column(Integer, ForeignKey("exams.id", ondelete="CASCADE"), nullable=False, index=True)
    student_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    proctor_key = Column(String(80), unique=True, nullable=True, index=True)
    status = Column(String(30), default="active", nullable=False)  # active, submitted, flagged, ended
    flag_count = Column(Integer, default=0, nullable=False)
    flag_events = Column(JSON, default=list, nullable=False)
    started_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)
    ended_at = Column(DateTime(timezone=True), nullable=True)


class Submission(Base):
    __tablename__ = "submissions"

    id = Column(Integer, primary_key=True, index=True)
    exam_id = Column(Integer, ForeignKey("exams.id", ondelete="CASCADE"), nullable=False, index=True)
    student_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    session_id = Column(Integer, ForeignKey("exam_sessions.id", ondelete="SET NULL"), nullable=True)
    total_points = Column(Float, default=0.0, nullable=False)
    earned_points = Column(Float, default=0.0, nullable=False)
    mcq_points = Column(Float, default=0.0, nullable=False)
    essay_points = Column(Float, default=0.0, nullable=False)
    percentage = Column(Float, default=0.0, nullable=False)
    is_passed = Column(Boolean, default=False, nullable=False)
    grading_status = Column(String(30), default="pending_review", nullable=False)  # auto_graded, pending_review, graded
    grading_rubric = Column(JSON, nullable=True)  # {"accuracy": x, "depth": y, "clarity": z}
    teacher_feedback = Column(Text, default="", nullable=False)
    submitted_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)

    answers = relationship("Answer", back_populates="submission", cascade="all, delete-orphan")


class Answer(Base):
    __tablename__ = "answers"

    id = Column(Integer, primary_key=True, index=True)
    submission_id = Column(Integer, ForeignKey("submissions.id", ondelete="CASCADE"), nullable=False, index=True)
    question_id = Column(Integer, ForeignKey("questions.id", ondelete="CASCADE"), nullable=False, index=True)
    response_text = Column(Text, default="", nullable=False)
    is_correct = Column(Boolean, nullable=True)
    points_awarded = Column(Float, default=0.0, nullable=False)
    grader_comment = Column(Text, default="", nullable=False)

    submission = relationship("Submission", back_populates="answers")


class SupportTicket(Base):
    __tablename__ = "support_tickets"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    department_id = Column(Integer, ForeignKey("departments.id", ondelete="SET NULL"), nullable=True)
    subject = Column(String(200), nullable=False)
    category = Column(String(60), default="Technical Issue", nullable=False)
    message = Column(Text, nullable=False)
    status = Column(String(30), default="open", nullable=False)  # open, resolved
    admin_reply = Column(Text, default="", nullable=False)
    resolved_by_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)
    resolved_at = Column(DateTime(timezone=True), nullable=True)


class AdminPasswordResetRequest(Base):
    __tablename__ = "admin_password_reset_requests"

    id = Column(Integer, primary_key=True, index=True)
    email = Column(String(180), nullable=False)
    institutional_id = Column(String(60), nullable=True)
    department_name = Column(String(160), nullable=True)
    reason = Column(Text, default="", nullable=False)
    status = Column(String(30), default="pending", nullable=False)  # pending, resolved, dismissed
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)


class Notification(Base):
    __tablename__ = "notifications"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    title = Column(String(180), nullable=False)
    body = Column(Text, nullable=False)
    category = Column(String(40), default="info", nullable=False)
    is_read = Column(Boolean, default=False, nullable=False)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)


class AuditLog(Base):
    __tablename__ = "audit_logs"

    id = Column(Integer, primary_key=True, index=True)
    actor_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    actor_email = Column(String(180), nullable=True)
    actor_role = Column(String(30), nullable=True)
    action = Column(String(120), nullable=False, index=True)
    model_type = Column(String(80), nullable=True)
    model_id = Column(String(80), nullable=True)
    details = Column(JSON, nullable=True)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)


class SystemSetting(Base):
    __tablename__ = "system_settings"

    key = Column(String(100), primary_key=True)
    value = Column(String(500), nullable=False)
    description = Column(String(255), default="", nullable=False)
    updated_at = Column(DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False)


class BackupSnapshot(Base):
    __tablename__ = "backup_snapshots"

    id = Column(Integer, primary_key=True, index=True)
    snapshot_code = Column(String(60), unique=True, nullable=False)
    triggered_by = Column(String(180), nullable=False)
    status = Column(String(30), default="completed", nullable=False)
    size_kb = Column(Float, default=0.0, nullable=False)
    record_counts = Column(JSON, default=dict, nullable=False)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)


class StudentHiddenExam(Base):
    __tablename__ = "student_hidden_exams"

    id = Column(Integer, primary_key=True)
    student_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    exam_id = Column(Integer, ForeignKey("exams.id", ondelete="CASCADE"), nullable=False, index=True)

    __table_args__ = (UniqueConstraint("student_id", "exam_id", name="uq_student_hidden"),)
