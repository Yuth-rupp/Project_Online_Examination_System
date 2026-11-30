import os
import re

os.environ["DATABASE_URL"] = "sqlite:///./test_examsystem_secure.db"
os.environ["AUTO_SEED_DEMO"] = "true"

import pytest
from fastapi.testclient import TestClient
from app.database import engine
from app.main import app
from app.services.rubric import split_rubric


@pytest.fixture(scope="module")
def client():
    if os.path.exists("test_examsystem_secure.db"):
        os.remove("test_examsystem_secure.db")
    with TestClient(app) as c:
        yield c
    engine.dispose()
    if os.path.exists("test_examsystem_secure.db"):
        os.remove("test_examsystem_secure.db")


def _extract_csrf(html: str) -> str:
    m = re.search(r'name="csrf_token" value="([^"]+)"', html)
    assert m, "CSRF token missing in HTML"
    return m.group(1)


def test_security_headers_and_health(client):
    r = client.get("/health")
    assert r.status_code == 200
    assert r.headers.get("x-content-type-options") == "nosniff"
    assert r.headers.get("x-frame-options") == "DENY"
    assert r.headers.get("referrer-policy") == "strict-origin-when-cross-origin"


def test_csrf_blocks_unverified_post(client):
    r = client.post("/auth/login", data={"email": "student@examsystem.edu", "password": "Student@1234", "role": "student"}, follow_redirects=False)
    assert r.status_code == 303  # redirected back with CSRF error flash


def test_rubric_splitter_exact_sum():
    for pts in [0, 1, 2, 5, 10, 15, 25]:
        res = split_rubric(pts)
        assert res["accuracy"] + res["depth"] + res["clarity"] == pts
        assert res["total"] == pts


def test_student_login_and_role_guard(client):
    page = client.get("/login")
    csrf = _extract_csrf(page.text)
    r = client.post(
        "/auth/login",
        data={"csrf_token": csrf, "email": "student@examsystem.edu", "password": "Student@1234", "role": "student"},
        follow_redirects=False,
    )
    assert r.status_code == 303
    assert r.headers["location"] == "/student/dashboard"

    # Student attempting to access SuperAdmin should be redirected back to student dashboard
    r_guard = client.get("/super-admin/dashboard", follow_redirects=False)
    assert r_guard.status_code == 303
    assert r_guard.headers["location"] == "/student/dashboard"
