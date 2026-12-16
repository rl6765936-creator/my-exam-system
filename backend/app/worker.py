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
from .services import jobs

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
        elif spec.daily_at:
            sched.add_job(jobs.run_job, "cron", hour=spec.daily_at.hour, minute=spec.daily_at.minute, id=spec.name,
                          args=[spec.name], kwargs={"trigger": "schedule"})
    sched.add_job(jobs.run_queued, "interval", seconds=settings.job_queue_poll_seconds, id="queue")
    return sched


def start_background():
    """מתזמן בתוך תהליך ה-API (ENABLE_SCHEDULER=1), רק לסביבה בלי Worker נפרד."""
    from apscheduler.schedulers.background import BackgroundScheduler
    jobs.catch_up()
    sched = build_scheduler(BackgroundScheduler)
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
    try:
        sched.start()
    except (KeyboardInterrupt, SystemExit):
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
