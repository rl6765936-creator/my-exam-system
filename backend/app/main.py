"""נקודת הכניסה של השרת."""
import logging

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware


from . import errors
from .config import settings
from .routers import core, events, makeup, ops, student
from .services import after_exam, lifecycle, makeup as _mk  # noqa: F401  (רישום מאזינים ותבניות ייבוא)
from . import tasks  # noqa: F401  (רישום משימות הרקע)

logging.basicConfig(level=logging.INFO)


def _origins(raw: str) -> list[str]:
    """ב-Render מתקבל שם מארח בלי https:// – משלימים."""
    out = []
    for o in raw.split(","):
        o = o.strip().rstrip("/")
        if o:
            out.append(o if o.startswith("http") else f"https://{o}")
    return out


app = FastAPI(title="מערכת ניהול מבחנים", version="0.1.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=_origins(settings.cors_origins),
    allow_credentials=True, allow_methods=["*"], allow_headers=["*"],
)
errors.install(app)  # שגיאות בפורמט אחד: {code, message_he, details}


@app.get("/health")
def health():
    return {"status": "ok"}


for r in (core.router, events.router, makeup.router, ops.router, student.router):
    app.include_router(r, prefix="/api", responses=errors.ERROR_RESPONSES)


@app.on_event("startup")
def _start_scheduler():
    """המשימות רצות בתהליך Worker נפרד (python -m app.worker). כאן רק כשאין Worker (ENABLE_SCHEDULER=1)."""
    if settings.enable_scheduler:
        from .worker import start_background
        start_background()
