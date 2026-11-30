# ExamSystem — Security-Hardened Python (FastAPI + Jinja2) Rebuild

A complete **non-PHP** rebuild of your original Laravel Online Examination System using **Python (FastAPI + Jinja2 + SQLAlchemy + PostgreSQL/SQLite)**. It preserves your **exact original design, color palettes, sidebars, dark mode, and 4-role processing workflows** while fixing the security weaknesses and PHP deployment issues from the old app.

## Security Fixes Built In
1. **100% Off PHP:** Eliminates PHP/Laravel attack surface, `Bootstrap/` Linux case-sensitivity crashes, and `.php.php` duplicate migrations.
2. **Per-Session CSRF Protection:** Every form and AJAX POST/PUT/PATCH/DELETE request requires a valid `csrf_token` (`X-CSRF-Token` header or hidden input).
3. **Brute-Force Rate Limiting:** Sliding-window rate limiter protects `/login`, `/auth/login`, `/superadmin/verify`, `/register`, and `/forgot-password/admin-request`.
4. **HTTP Security Headers Middleware:** Adds `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: strict-origin-when-cross-origin`, `Permissions-Policy: camera=(self), microphone=(), geolocation=()`, `Strict-Transport-Security` (in production), and `Cache-Control: no-store` on authenticated/exam routes.
5. **Session Fixation & Cookie Hardening:** Clears and regenerates session on login, enforces `HttpOnly`, `SameSite=Lax`, and `Secure` cookies in production, and hides `/docs` & `/redoc` in production.
6. **BOLA (Ownership) Enforcement:** Teachers can only manage their own exams/questions/submissions; students can only access their own sessions and results; generic auth errors prevent account enumeration.
7. **Safe CSV Import & Export:** Enforces 2 MB upload cap + `.csv` validation and neutralizes Excel formula injection (`=`, `+`, `-`, `@`) on exported CSVs.

## Demo Accounts (Auto-Seeded on First Start)

| Role | Email | Password | Institutional ID |
| :--- | :--- | :--- | :--- |
| **Student** | `student@examsystem.edu` | `Student@1234` | `STU-001-001` |
| **Teacher** | `teacher@examsystem.edu` | `Teacher@1234` | `FAC-001-001` |
| **Admin** | `admin@examsystem.edu` | `Admin@1234` | `ADM-001-001` |
| **Super Admin** | `superadmin@examsystem.edu` | `Admin@1234` | `SUP-001-001` |

Sample exam access code: **`EXAM2026`**

## Architecture (Backend + Frontend in One Server)
- **Backend (`app/routers/`, `app/services/`, `app/models.py`, `app/middleware.py`):** FastAPI + SQLAlchemy ORM + Security/CSRF middleware + Proctor Handshake engine + RubricSplitter.
- **Frontend (`app/templates/`):** Server-rendered Jinja2 templates styled with Tailwind CSS, Alpine.js, Lucide/FontAwesome icons, Chart.js, and persistent dark mode — matching your original PHP Blade design without needing a separate Node.js dev server.

## Run Locally on Windows (PowerShell)

### Option 1 — 1-Click Script
```powershell
.\start.ps1
```

### Option 2 — Manual Commands
```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example .env
python run.py
```
Open **`http://127.0.0.1:8000`** in your browser.

### Run Automated Security & Workflow Tests
```powershell
.\.venv\Scripts\Activate.ps1
pytest -v
```

## Deploy Live Publicly (Render Blueprint)
1. Push this folder to GitHub (never commit `.env`!).
2. On [render.com](https://render.com), click **New + -> Blueprint** and select your repo.
3. Render automatically provisions the Python web service + PostgreSQL database with `ENVIRONMENT=production` and a generated `SECRET_KEY`.

## UI redesign (design system)

The interface uses one shared design system; no backend, route, model or API was changed.

- `app/templates/partials/design_system.html` holds the tokens (colors, radius, shadows), the Tailwind theme, component styles, dark-mode coverage, toast notifications and automatic table search / sorting / pagination.
- `app/templates/layouts/_shell.html` is the shared shell (collapsible sidebar, breadcrumbs, quick search with Ctrl+K, notifications, profile menu, theme toggle). The four role layouts (`student_base`, `teacher_base`, `admin_base`, `superadmin_base`) only define their navigation.
- Palette: Navy `#14213D`, Blue `#2563EB`, Teal `#0D9488`, Background `#F8FAFC`, Border `#E2E8F0`. Font: Inter.
- To opt a table out of the automatic table tools, add `data-no-enhance` to the `<table>`.
- The first load needs internet access (Tailwind, Lucide, Alpine, Inter and Font Awesome come from CDNs, as before).

## Run in VS Code (Windows)

Open the `examsystem-secure` folder in VS Code, then in the terminal (Ctrl+`):

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example .env
python run.py
```

Open http://127.0.0.1:8000. If PowerShell blocks activation, run `Set-ExecutionPolicy -Scope Process Bypass` first. You can also press Ctrl+Shift+B (task "ExamSystem: run") or F5 (debug).
