from datetime import datetime, timezone
from threading import Lock
from typing import Any


class ProctorStore:
    """Thread-safe proctor handshake, live webcam frame relay, cheat alerts, and SuperAdmin 2FA store."""

    def __init__(self) -> None:
        self._lock = Lock()
        self.keys: dict[str, dict[str, Any]] = {}
        self.frames: dict[str, dict[str, Any]] = {}
        self.alerts: list[dict[str, Any]] = []
        self.superadmin_otps: dict[str, dict[str, Any]] = {}

    def register_key(
        self,
        proctor_key: str,
        student_id: int,
        student_name: str,
        institutional_id: str,
        exam_id: int,
        exam_title: str,
    ) -> dict:
        now = datetime.now(timezone.utc).isoformat()
        with self._lock:
            item = {
                "proctor_key": proctor_key,
                "student_id": student_id,
                "student_name": student_name,
                "institutional_id": institutional_id,
                "exam_id": exam_id,
                "exam_title": exam_title,
                "status": "pending",
                "registered_at": now,
            }
            self.keys[proctor_key] = item
            return item

    def get_pending_keys(self) -> list[dict]:
        with self._lock:
            return [v for v in self.keys.values() if v["status"] == "pending"]

    def approve_key(self, proctor_key: str, decision: str = "approved") -> dict | None:
        with self._lock:
            item = self.keys.get(proctor_key)
            if not item:
                return None
            item["status"] = decision
            item["decided_at"] = datetime.now(timezone.utc).isoformat()
            return item

    def get_key_status(self, proctor_key: str) -> str:
        with self._lock:
            item = self.keys.get(proctor_key)
            return item["status"] if item else "unknown"

    def store_frame(self, proctor_key: str, student_id: int, image: str, flag_count: int = 0) -> bool:
        # Cap frame payload size (~350KB) to prevent memory abuse
        if len(image) > 350_000 or not image.startswith("data:image/"):
            return False
        with self._lock:
            item = self.keys.get(proctor_key)
            if not item or item["status"] != "approved" or item["student_id"] != student_id:
                return False
            self.frames[proctor_key] = {
                "proctor_key": proctor_key,
                "student_id": item["student_id"],
                "student_name": item["student_name"],
                "institutional_id": item["institutional_id"],
                "exam_id": item["exam_id"],
                "exam_title": item["exam_title"],
                "image": image,
                "flag_count": flag_count,
                "updated_at": datetime.now(timezone.utc).isoformat(),
            }
            return True

    def get_latest_frames(self) -> list[dict]:
        with self._lock:
            return list(self.frames.values())

    def record_alert(self, student_name: str, institutional_id: str, exam_title: str, reason: str, flag_count: int) -> dict:
        alert = {
            "student_name": student_name,
            "institutional_id": institutional_id,
            "exam_title": exam_title,
            "reason": reason[:200],
            "flag_count": flag_count,
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }
        with self._lock:
            self.alerts.insert(0, alert)
            self.alerts = self.alerts[:50]
        return alert

    def get_alerts(self) -> list[dict]:
        with self._lock:
            return list(self.alerts)

    def clear_exam(self, exam_id: int | None = None) -> None:
        with self._lock:
            if exam_id is None:
                self.keys.clear()
                self.frames.clear()
                self.alerts.clear()
            else:
                for k in [k for k, v in self.keys.items() if v["exam_id"] == exam_id]:
                    self.keys.pop(k, None)
                    self.frames.pop(k, None)


proctor_store = ProctorStore()
