"""נקודת הכניסה של השרת."""
import logging

from fastapi import Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text
from sqlalchemy.orm import Session

from .config import settings
from .db import get_db
from .monitoring import HTTPSOnlyMiddleware, init_sentry
from .routers import core, events, makeup, ops, student
from .services import after_exam, lifecycle, makeup as _mk  # noqa: F401  (רישום מאזינים ותבניות ייבוא)

logging.basicConfig(level=logging.INFO)


def _origins(raw: str) -> list[str]:
    """ב-Render מתקבל שם מארח בלי https:// – משלימים."""
    out = []
    for o in raw.split(","):
        o = o.strip().rstrip("/")
        if o:
            out.append(o if o.startswith("http") else f"https://{o}")
    return out


# סביבה פרוסה (staging/production) לא עולה עם הגדרות חסרות או לא בטוחות
_config_errors = settings.deployment_errors()
if _config_errors and settings.is_deployed:
    raise RuntimeError("הגדרות לא תקינות: " + "; ".join(_config_errors))

init_sentry(settings)

app = FastAPI(title="מערכת ניהול מבחנים", version="0.1.0")
if settings.is_deployed:
    app.add_middleware(HTTPSOnlyMiddleware)
app.add_middleware(
    CORSMiddleware,
    allow_origins=_origins(settings.cors_origins),
    allow_credentials=True, allow_methods=["*"], allow_headers=["*"],
)


@app.get("/health")
def health(db: Session = Depends(get_db)):
    """בדיקת חיים לספק הענן ולתהליך הפריסה: המסד זמין, ואיזו גרסה רצה."""
    db.execute(text("SELECT 1"))
    return {"status": "ok", "env": settings.app_env, "commit": settings.release}


for r in (core.router, events.router, makeup.router, ops.router, student.router):
    app.include_router(r, prefix="/api")


@app.on_event("startup")
def _start_scheduler():
    if not settings.enable_scheduler:
        return
    from apscheduler.schedulers.background import BackgroundScheduler

    from .db import SessionLocal
    from .services.digest import run_digest
    from .services.events import expire_and_remind
    from .services.lifecycle import run_daily

    def job(fn):
        def run():
            db = SessionLocal()
            try:
                fn(db)
            except Exception:  # pragma: no cover
                logging.exception("scheduled job failed")
                db.rollback()
            finally:
                db.close()
        return run

    sched = BackgroundScheduler(timezone=settings.timezone)
    sched.add_job(job(expire_and_remind), "interval", minutes=30)
    sched.add_job(job(run_daily), "cron", hour=settings.digest_hour, minute=0)
    sched.add_job(job(run_digest), "cron", hour=settings.digest_hour, minute=5)
    sched.start()
