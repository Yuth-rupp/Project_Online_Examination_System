from contextlib import asynccontextmanager
from fastapi import FastAPI
from starlette.middleware.sessions import SessionMiddleware

from app.config import get_settings
from app.database import Base, SessionLocal, engine
from app.middleware import CSRFMiddleware, SecurityHeadersMiddleware
from app.routers import admin, auth, notifications, student, superadmin, teacher
from app.seed import seed_demo_data

settings = get_settings()


@asynccontextmanager
async def lifespan(app: FastAPI):
    Base.metadata.create_all(bind=engine)
    if settings.auto_seed_demo:
        db = SessionLocal()
        try:
            seed_demo_data(db)
        finally:
            db.close()
    yield


app = FastAPI(
    title="ExamSystem Secure Platform",
    version="2.0.0",
    lifespan=lifespan,
    docs_url=None if settings.is_production else "/docs",
    redoc_url=None if settings.is_production else "/redoc",
    openapi_url=None if settings.is_production else "/openapi.json",
)

# Middleware execution order (outermost runs first):
# SecurityHeaders -> SessionMiddleware -> CSRFMiddleware -> Route Handler
app.add_middleware(CSRFMiddleware)
app.add_middleware(
    SessionMiddleware,
    secret_key=settings.secret_key,
    session_cookie="examsystem_session",
    same_site="lax",
    https_only=settings.is_production,
    max_age=60 * 60 * 8,  # 8 hours
)
app.add_middleware(SecurityHeadersMiddleware)

app.include_router(auth.router)
app.include_router(notifications.router)
app.include_router(student.router)
app.include_router(teacher.router)
app.include_router(admin.router)
app.include_router(superadmin.router)


@app.get("/health")
def health():
    return {"status": "ok", "engine": "fastapi-jinja2", "php": False, "hardened": True}
