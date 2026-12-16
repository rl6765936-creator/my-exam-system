"""המשימות המתוזמנות של המערכת (אפיון טכנולוגי §6). הוספת משימה: ראו CLAUDE.md, "משימות רקע"."""
from datetime import time

from .config import settings
from .services.digest import run_digest
from .services.events import expire_and_remind
from .services.jobs import job
from .services.lifecycle import run_daily


@job("approvals.tick", every_minutes=settings.approvals_tick_minutes)
def approvals_tick(db):
    """תזכורות ופקיעה של בקשות אישור. אידמפוטנטית: בקשה שפקעה או שקיבלה תזכורת לא מטופלת שוב."""
    return expire_and_remind(db)


@job("lifecycle.daily", daily_at=time(settings.digest_hour, settings.daily_jobs_minute))
def lifecycle_daily(db):
    """המשימות היומיות של אב הטיפוס: רשימות שלא אושרו, טופס חסר, תזכורות זכאות, צינתוקים, בוגרות.
    יפוצלו למשימות של §6 (attendance.unapproved_lists, makeups.missing_forms וכו') במשימות של כל נושא."""
    return run_daily(db)


@job("digest.daily", daily_at=time(settings.digest_hour, settings.digest_minute))
def digest_daily(db):
    """סיכום יומי במייל לכל מרכזת. פעם אחת ביום (מפתח הריצה היומי)."""
    return {"sent": run_digest(db)}
