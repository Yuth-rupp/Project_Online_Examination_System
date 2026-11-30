from sqlalchemy.orm import Session
from app.models import SystemSetting

DEFAULT_NAME = "ExamSystem"


def get_platform_name(db: Session) -> str:
    try:
        row = db.query(SystemSetting).filter(SystemSetting.key == "site_name").first()
        if row and row.value.strip():
            return row.value.strip()
    except Exception:
        pass
    return DEFAULT_NAME


def set_platform_name(db: Session, new_name: str) -> str:
    clean = new_name.strip()[:80] or DEFAULT_NAME
    row = db.query(SystemSetting).filter(SystemSetting.key == "site_name").first()
    if row:
        row.value = clean
    else:
        db.add(SystemSetting(key="site_name", value=clean, description="Platform display name shown across all portals."))
    db.flush()
    return clean


def get_setting(db: Session, key: str, default: str = "") -> str:
    row = db.query(SystemSetting).filter(SystemSetting.key == key).first()
    return row.value if row else default


def set_setting(db: Session, key: str, value: str, description: str | None = None) -> None:
    row = db.query(SystemSetting).filter(SystemSetting.key == key).first()
    if row:
        row.value = str(value)
        if description is not None:
            row.description = description
    else:
        db.add(SystemSetting(key=key, value=str(value), description=description or ""))
    db.flush()
