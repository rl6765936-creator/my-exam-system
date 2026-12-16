"""נקודת הכניסה של השרת."""
import logging

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware


from .config import settings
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


app = FastAPI(title="מערכת ניהול מבחנים", version="0.1.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=_origins(settings.cors_origins),
    allow_credentials=True, allow_methods=["*"], allow_headers=["*"],
)


@app.get("/health")
def health():
    return {"status": "ok"}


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

    from .services import app_settings

    def daily_times(hhmm: str) -> tuple[dict, dict]:
        """המשימות היומיות בשעת הסיכום, והסיכום עצמו חמש דקות אחריהן."""
        h, m = (int(x) for x in hhmm.split(":"))
        later = h * 60 + m + 5
        return {"hour": h, "minute": m}, {"hour": (later // 60) % 24, "minute": later % 60}

    first, second = daily_times(app_settings.get("digest.send_time"))
    sched = BackgroundScheduler(timezone=settings.timezone)
    sched.add_job(job(expire_and_remind), "interval", minutes=30)
    sched.add_job(job(run_daily), "cron", id="daily", **first)
    sched.add_job(job(run_digest), "cron", id="digest", **second)

    def reschedule(hhmm: str) -> None:
        # שינוי שעת הסיכום במסך ההגדרות חל מיד, בלי להפעיל את השרת מחדש
        a, b = daily_times(hhmm)
        sched.reschedule_job("daily", trigger="cron", **a)
        sched.reschedule_job("digest", trigger="cron", **b)

    app_settings.on_change("digest.send_time", reschedule)
    sched.start()
