"""תהליך ה-Worker: אותו קוד שרת, רץ בנפרד (אפיון טכנולוגי §2.1, §6).

    python -m app.worker                     # הפעלה: משימות מתוזמנות + תור
    python -m app.worker list                # רשימת המשימות והתזמון
    python -m app.worker run NAME [--at 2026-12-16T07:00] [--payload '{"id": 1}']
    python -m app.worker queue               # הרצת מה שממתין בתור, פעם אחת
"""
from __future__ import annotations

import argparse
import json
import logging
import sys
from datetime import datetime

from . import tasks  # noqa: F401  (רישום המשימות)
from .config import settings
from .services import after_exam, lifecycle, makeup  # noqa: F401  (רישום מאזינים)
from .services import app_settings, jobs
from .services import calendar_import  # noqa: F401  (תבנית ייבוא לוח המוסד, U15 – לפענוח ברקע)

log = logging.getLogger("worker")


def build_scheduler(scheduler_cls):
    """מתזמן APScheduler עם כל המשימות הרשומות ועם בדיקת התור."""
    if settings.job_runner != "apscheduler":
        raise RuntimeError(f"JOB_RUNNER לא נתמך: {settings.job_runner}")
    grace = settings.job_misfire_grace_minutes * 60
    sched = scheduler_cls(timezone=settings.timezone,
                          job_defaults={"coalesce": True, "max_instances": 1, "misfire_grace_time": grace})
    for spec in jobs.registry().values():
        if spec.every_minutes:
            sched.add_job(jobs.run_job, "interval", minutes=spec.every_minutes, id=spec.name,
                          args=[spec.name], kwargs={"trigger": "schedule"})
        elif (t := spec.daily_time) is not None:
            sched.add_job(jobs.run_job, "cron", hour=t.hour, minute=t.minute, id=spec.name,
                          args=[spec.name], kwargs={"trigger": "schedule"})
    sched.add_job(jobs.run_queued, "interval", seconds=settings.job_queue_poll_seconds, id="queue")
    return sched


def reschedule_daily(sched) -> None:
    """תזמון מחדש של המשימות היומיות לפי השעה הנוכחית (למשל אחרי שינוי jobs.daily_time).

    אם השעה החדשה כבר עברה היום, ה-cron קובע את הריצה הבאה למחר. לכן מריצים גם catch_up, שמשלים רק משימה
    שעוד לא רצה היום (החלטה 1200). הוא רץ בתהליכון של המתזמן, כדי ששמירת ההגדרה במסך לא תחכה למשימות.
    """
    for spec in jobs.registry().values():
        t = spec.daily_time
        if t is not None and sched.get_job(spec.name) is not None:
            sched.reschedule_job(spec.name, trigger="cron", hour=t.hour, minute=t.minute)
    sched.add_job(jobs.catch_up, name="catch_up")


def watch_settings(sched) -> None:
    """שינוי שעת המשימות היומיות חל בלי להפעיל מחדש. (שעת הסיכום של כל מרכזת נקראת בכל ריצה
    של digest.daily, ולכן לא צריך לתזמן אותה מחדש – החלטה 565.)

    באותו תהליך (ENABLE_SCHEDULER=1) – מיד, דרך app_settings.on_change. ב-Worker נפרד השינוי נשמר
    בתהליך ה-API, ולכן ה-Worker בודק כל כמה דקות אם השעה השתנתה (אחרי פקיעת המטמון של app_settings).
    """
    app_settings.on_change("jobs.daily_time", lambda _v: reschedule_daily(sched))
    last = {s.name: s.daily_time for s in jobs.registry().values() if s.daily_at}

    def check() -> None:
        now_times = {s.name: s.daily_time for s in jobs.registry().values() if s.daily_at}
        if now_times != last:
            log.info("שעת המשימות היומיות השתנתה: %s", now_times)
            last.clear()
            last.update(now_times)
            reschedule_daily(sched)

    sched.add_job(check, "interval", minutes=settings.settings_poll_minutes, id="settings.watch")


def start_background():
    """מתזמן בתוך תהליך ה-API (ENABLE_SCHEDULER=1), רק לסביבה בלי Worker נפרד."""
    from apscheduler.schedulers.background import BackgroundScheduler
    jobs.catch_up()
    sched = build_scheduler(BackgroundScheduler)
    watch_settings(sched)
    sched.start()
    return sched


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO)
    p = argparse.ArgumentParser(prog="python -m app.worker")
    sub = p.add_subparsers(dest="cmd")
    sub.add_parser("list")
    r = sub.add_parser("run")
    r.add_argument("name")
    r.add_argument("--at", type=datetime.fromisoformat, help="שעון מזויף, שעון ישראל")
    r.add_argument("--payload", type=json.loads, default=None)
    sub.add_parser("queue")
    a = p.parse_args(argv)

    if a.cmd == "list":
        for spec in jobs.registry().values():
            print(f"{spec.name}\t{spec.schedule_text}")
        return 0
    if a.cmd == "run":
        run = jobs.run_job(a.name, trigger="manual", at=a.at, payload=a.payload)
        print(json.dumps({"id": run.id, "status": run.status, "result": run.result, "error": run.error},
                         ensure_ascii=False, indent=2))
        return 0 if run.status == "ok" else 1
    if a.cmd == "queue":
        runs = jobs.run_queued()
        print(f"{len(runs)} ריצות מהתור")
        return 0 if all(x.status == "ok" for x in runs) else 1

    from apscheduler.schedulers.blocking import BlockingScheduler
    log.info("Worker עולה: %s", ", ".join(jobs.registry()))
    jobs.catch_up()
    sched = build_scheduler(BlockingScheduler)
    watch_settings(sched)
    try:
        sched.start()
    except (KeyboardInterrupt, SystemExit):
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
