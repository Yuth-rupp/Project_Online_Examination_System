from sqlalchemy.orm import Session
from app.models import InstitutionalIdCounter, User

PREFIXES = {
    "student": "STU",
    "teacher": "FAC",
    "admin": "ADM",
    "super_admin": "SUP",
}


def generate_institutional_id(db: Session, role: str, institution_id: int | None = None) -> str:
    prefix = PREFIXES.get(role, "USR")
    inst_seg = institution_id or 1

    counter = (
        db.query(InstitutionalIdCounter)
        .filter(
            InstitutionalIdCounter.institution_id == inst_seg,
            InstitutionalIdCounter.role == role,
        )
        .first()
    )
    if not counter:
        counter = InstitutionalIdCounter(institution_id=inst_seg, role=role, last_sequence=0)
        db.add(counter)
        db.flush()

    counter.last_sequence += 1
    candidate = f"{prefix}-{inst_seg:03d}-{counter.last_sequence:03d}"

    while db.query(User).filter(User.institutional_id == candidate).first():
        counter.last_sequence += 1
        candidate = f"{prefix}-{inst_seg:03d}-{counter.last_sequence:03d}"

    db.flush()
    return candidate
