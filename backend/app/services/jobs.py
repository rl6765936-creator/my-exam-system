"""תשתית משימות רקע ומשימות מתוזמנות (אפיון טכנולוגי §6, TECH-07).

- `@job(...)` רושם משימה: מתוזמנת (`every_minutes` / `daily_at`) או לפי דרישה בלבד (בלי תזמון).
  `daily_at` יכול להיות שעה קבועה או פונקציה שמחזירה שעה (למשל מתוך טבלת settings), והיא נקראת בכל פעם מחדש.
- `run_job(name)` מריץ משימה עכשיו ורושם את הריצה ב-`job_runs`. `at=` מריץ עם שעון מזויף.
- `enqueue(db, name, **payload)` מוסיף משימה לתור (באותה טרנזקציה של הקוראת); `run_queued()` מריץ את התור.
- `catch_up()` מריץ משימה יומית שזמנה עבר היום ולא רצה בהצלחה (למשל ה-Worker היה למטה).

אידמפוטנטיות: משימה יומית מתוזמנת רצה בהצלחה פעם אחת ליום (מפתח `name:YYYY-MM-DD`),
ושתי ריצות של אותה משימה לא רצות במקביל (נעילת advisory ב-PostgreSQL).
התהליך עצמו: `app/worker.py`. המשימות עצמן: `app/tasks.py`.
"""
from __future__ import annotations

import json
import logging
import traceback
from collections.abc import Callable, Iterator
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass
from datetime import datetime, time
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from .. import clock
from ..db import SessionLocal, engine
from ..models import JobRun

log = logging.getLogger("jobs")

SCHEDULED_TRIGGERS = ("schedule", "catch_up")


DailyAt = time | Callable[[], time]


@dataclass(frozen=True)
class JobSpec:
    name: str
    fn: Callable[..., Any]
    every_minutes: int | None = None
    daily_at: DailyAt | None = None

    @property
    def daily_time(self) -> time | None:
        """השעה היומית הנוכחית. כשהיא פונקציה (הגדרה שמזכירת-על יכולה לשנות) – נקראת עכשיו."""
        if self.daily_at is None:
            return None
        return self.daily_at() if callable(self.daily_at) else self.daily_at

    @property
    def schedule_text(self) -> str:
        if self.every_minutes:
            return f"כל {self.every_minutes} דקות"
        t = self.daily_time
        if t:
            return f"כל יום ב-{t.strftime('%H:%M')}"
        return "לפי דרישה / מהתור"


_registry: dict[str, JobSpec] = {}


def job(name: str, *, every_minutes: int | None = None, daily_at: DailyAt | None = None):
    """רישום משימה. הפונקציה מקבלת Session ואת ה-payload כ-kwargs, ומחזירה תוצאה שאפשר לשמור כ-JSON."""
    if every_minutes and daily_at:
        raise ValueError("every_minutes או daily_at, לא שניהם")

    def deco(fn):
        _registry[name] = JobSpec(name, fn, every_minutes, daily_at)
        return fn
    return deco


def registry() -> dict[str, JobSpec]:
    return dict(_registry)


def get(name: str) -> JobSpec:
    try:
        return _registry[name]
    except KeyError:
        raise KeyError(f"אין משימה בשם {name}") from None


def run_key(spec: JobSpec, trigger: str) -> str | None:
    """רק ריצה מתוזמנת של משימה יומית מקבלת מפתח. ריצה ידנית רצה תמיד (למשל כלי הדמו)."""
    if spec.daily_at and trigger in SCHEDULED_TRIGGERS:
        return f"{spec.name}:{clock.today().isoformat()}"
    return None


# ---------------- הרצה ----------------

def run_job(name: str, *, trigger: str = "manual", at: datetime | None = None,
            payload: dict | None = None) -> JobRun:
    """מריץ משימה עכשיו (או בשעון מזויף `at`) ומחזיר את רשומת הריצה. לא זורק חריגה: כישלון נרשם."""
    spec = get(name)
    with clock.frozen(at):
        key = run_key(spec, trigger)
        with _lock(name) as got:
            if not got:
                return _new_run(name, trigger, key, payload, "skipped", {"reason": "already_running"})
            if key and _done(key):
                return _new_run(name, trigger, key, payload, "skipped", {"reason": "already_done"})
            if trigger in SCHEDULED_TRIGGERS and _rest_time():
                # שבת וחג: משימה מתוזמנת לא רצה, ובלי run_key כדי שתוכל לרוץ אחר כך (החלטה 900)
                return _new_run(name, trigger, None, payload, "skipped", {"reason": "rest_day"})
            run = _new_run(name, trigger, key, payload, "running")
            return _execute(spec, run)


def enqueue(db: Session, name: str, **payload: Any) -> JobRun:
    """תור: נשמר באותה טרנזקציה של הקוראת, ולכן נכנס לתור רק אם היא עשתה commit."""
    get(name)
    run = JobRun(name=name, trigger="queue", payload=_jsonable(payload) or None, status="queued")
    db.add(run)
    db.flush()
    return run


def run_queued(*, at: datetime | None = None, limit: int | None = None) -> list[JobRun]:
    """מריץ משימות מהתור לפי הסדר. כמה Workers יכולים לרוץ במקביל: כל רשומה נלקחת פעם אחת.

    כמו run_job, משימה לא רצה במקביל לעצמה: כשהנעילה של השם תפוסה, הרשומה נשארת בתור לריצה הבאה.
    """
    done: list[JobRun] = []
    with clock.frozen(at):
        if _rest_time():  # שבת וחג: התור מחכה למוצאי שבת או חג (החלטה 900)
            return done
        busy: set[int] = set()  # ריצות שאותה משימה רצה עכשיו במקום אחר: נשארות בתור לסבב הבא
        while limit is None or len(done) < limit:
            with ExitStack() as held:
                with SessionLocal() as s:
                    q = select(JobRun).where(JobRun.status == "queued")
                    if busy:
                        q = q.where(JobRun.id.not_in(busy))
                    run = s.scalars(q.order_by(JobRun.id).limit(1).with_for_update(skip_locked=True)).first()
                    if run is None:
                        break
                    # נעילת שם המשימה, כמו ב-run_job (FIX26, החלטה 995). תפוסה: הרשומה לא משתנה ונשארת בתור
                    if not held.enter_context(_lock(run.name)):
                        busy.add(run.id)
                        continue
                    run.status, run.started_at = "running", clock.now()
                    s.commit()
                spec = _registry.get(run.name)
                if spec is None:
                    done.append(_finish(run.id, "failed", None, f"אין משימה בשם {run.name}"))
                    continue
                done.append(_execute(spec, run))
    return done


def catch_up(*, at: datetime | None = None) -> list[JobRun]:
    """משימה יומית שהשעה שלה עברה היום ואין לה ריצה מוצלחת – רצה עכשיו. משימה לא נעלמת בשקט."""
    runs = []
    with clock.frozen(at):
        current = clock.now().time()
        for spec in _registry.values():
            t = spec.daily_time
            if t and current >= t and not _done(run_key(spec, "catch_up")):
                runs.append(run_job(spec.name, trigger="catch_up"))
    return runs


# ---------------- פנימי ----------------

def _rest_time() -> bool:
    from . import rest_days
    with SessionLocal() as s:
        return rest_days.is_rest_time(s)


@contextmanager
def _lock(name: str) -> Iterator[bool]:
    """נעילה לפי שם המשימה, על חיבור נפרד, כדי שה-commit של המשימה לא ישחרר אותה."""
    with engine.connect() as conn:
        got = bool(conn.execute(text("SELECT pg_try_advisory_lock(hashtext(:n))"), {"n": name}).scalar())
        try:
            yield got
        finally:
            if got:
                conn.execute(text("SELECT pg_advisory_unlock(hashtext(:n))"), {"n": name})
            conn.commit()


def _done(key: str | None) -> bool:
    if not key:
        return False
    with SessionLocal() as s:
        return s.scalars(select(JobRun.id).where(JobRun.run_key == key, JobRun.status == "ok").limit(1)).first() is not None


def _new_run(name: str, trigger: str, key: str | None, payload: dict | None, status: str,
             result: Any = None) -> JobRun:
    t = clock.now()
    with SessionLocal() as s:
        run = JobRun(name=name, trigger=trigger, run_key=key, payload=_jsonable(payload), status=status,
                     result=result, created_at=t, started_at=t, finished_at=None if status == "running" else t)
        s.add(run)
        s.commit()
        return run


def _execute(spec: JobSpec, run: JobRun) -> JobRun:
    db = SessionLocal()
    try:
        result = spec.fn(db, **(run.payload or {}))
        db.commit()
    except Exception:
        db.rollback()
        log.exception("משימת רקע נכשלה: %s (ריצה %s)", spec.name, run.id)
        return _finish(run.id, "failed", None, traceback.format_exc()[-4000:])
    finally:
        db.close()
    return _finish(run.id, "ok", _jsonable(result), None)


def _finish(run_id: int, status: str, result: Any, error: str | None) -> JobRun:
    with SessionLocal() as s:
        run = s.get(JobRun, run_id)
        assert run is not None
        run.status, run.result, run.error, run.finished_at = status, result, error, clock.now()
        s.commit()
        return run


def _jsonable(value: Any) -> Any:
    return None if value is None else json.loads(json.dumps(value, default=str, ensure_ascii=False))
