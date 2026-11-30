from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse, RedirectResponse
from app.config import get_settings
from app.security import verify_csrf

MUTATING_METHODS = {"POST", "PUT", "PATCH", "DELETE"}
CSRF_EXEMPT_PATHS = {"/health"}


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    """Injects OWASP 2026 security headers on every response."""

    async def dispatch(self, request: Request, call_next):
        response = await call_next(request)
        settings = get_settings()

        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        response.headers["Permissions-Policy"] = "camera=(self), microphone=(), geolocation=()"
        response.headers["Cross-Origin-Opener-Policy"] = "same-origin"
        if settings.is_production:
            response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"

        if request.url.path.startswith(("/student", "/teacher", "/admin", "/super-admin", "/login", "/superadmin")):
            response.headers["Cache-Control"] = "no-store, max-age=0"

        return response


class CSRFMiddleware(BaseHTTPMiddleware):
    """
    Enforces per-session CSRF token validation on all state-changing requests.
    Accepts either X-CSRF-Token header (for fetch/AJAX calls) or csrf_token form field.
    """

    async def dispatch(self, request: Request, call_next):
        if request.method in MUTATING_METHODS and request.url.path not in CSRF_EXEMPT_PATHS:
            header_token = request.headers.get("x-csrf-token")
            if header_token:
                if not verify_csrf(request, header_token):
                    return JSONResponse({"detail": "Invalid or missing CSRF token"}, status_code=403)
            else:
                content_type = request.headers.get("content-type", "")
                if "application/x-www-form-urlencoded" in content_type or "multipart/form-data" in content_type:
                    # Peek form without consuming stream for downstream handlers
                    body = await request.body()

                    async def receive():
                        return {"type": "http.request", "body": body, "more_body": False}

                    request._receive = receive
                    form = await request.form()
                    form_token = form.get("csrf_token")
                    # Re-attach body so route handlers can read Form(...) normally
                    request._receive = receive
                    if not verify_csrf(request, str(form_token) if form_token else None):
                        request.session["flash"] = {
                            "message": "Security check failed (expired or missing CSRF token). Please retry.",
                            "category": "error",
                        }
                        referer = request.headers.get("referer") or "/login"
                        return RedirectResponse(referer, status_code=303)
                else:
                    return JSONResponse({"detail": "Missing X-CSRF-Token header"}, status_code=403)

        return await call_next(request)
