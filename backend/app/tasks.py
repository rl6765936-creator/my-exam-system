"""המשימות המתוזמנות של המערכת (אפיון טכנולוגי §6). הוספת משימה: ראו CLAUDE.md, "משימות רקע"."""
from datetime import datetime, time, timedelta

from .config import settings
from .services import app_settings
from .services import attendance
from .services.digest import run_digest
from .services import importer
from .services.approvals import tick as approvals_tick_run
from .services import auto_sync
from .services import makeup_requests
from .services.jobs import job
from .services.lifecycle import run_daily
from .services.school_calendar import rebuild_school_days


def daily_jobs_time() -> time:
    """שעת המשימות היומיות = שעת הסיכום היומי (הגדרה digest.send_time, משתנה במסך ההגדרות)."""
    h, m = (int(x) for x in app_settings.get("digest.send_time").split(":"))
    return time(h, m)


def digest_time() -> time:
    """הסיכום רץ כמה דקות אחרי המשימות היומיות, כדי שיכלול את מה שהן יצרו."""
    t = datetime.combine(datetime.min.date(), daily_jobs_time())
    return (t + timedelta(minutes=settings.digest_after_daily_minutes)).time()


@job("approvals.tick", every_minutes=settings.approvals_tick_minutes)
def approvals_tick(db):
    """תזכורות ופקיעה של בקשות אישור. אידמפוטנטית: בקשה שפקעה או שקיבלה תזכורת לא מטופלת שוב."""
    return approvals_tick_run(db)


@job("lifecycle.daily", daily_at=daily_jobs_time)
def lifecycle_daily(db):
    """המשימות היומיות של אב הטיפוס: צינתוקים, בוגרות. שאר המשימות היומיות (טופס חסר, תזכורות זכאות, רשימות
    שלא אושרו) הן משימות נפרדות לפי §6."""
    return run_daily(db)


@job("calendar.recompute", daily_at=daily_jobs_time)
def calendar_recompute(db, dates: list[str] | None = None, was_off: list[str] | None = None):
    """בניה מחדש של school_days (§6), כדי שחלון ימי הלימודים יזוז עם השנה. שינוי בלוח בונה מחדש מיד.

    מהתור, אחרי שינוי בלוח (dates / was_off, E7): גם בדיקה מחדש של ההתנגשויות באירועים המושפעים.
    """
    res = {"school_days": rebuild_school_days(db)}
    if dates:
        res |= auto_sync.recompute(db, dates, was_off or [])
    return res


@job("digest.daily", daily_at=digest_time)
def digest_daily(db):
    """סיכום יומי במייל לכל מרכזת, דחוף ראשון (services/digest.py). פעם אחת ביום (מפתח הריצה היומי),
    ובנוסף digest_runs מונע מייל שני לאותה מרכזת באותו יום."""
    return run_digest(db)


@job("imports.process")
def imports_process(db, import_id: int):
    """פענוח קובץ ייבוא גדול ברקע (אפיון טכנולוגי §6, §9). אידמפוטנטית: ייבוא שכבר פוענח מדולג."""
    return importer.process(db, import_id)


@job("makeups.missing_forms", daily_at=daily_jobs_time)
def makeups_missing_forms(db):
    """מועד השלמה בעוד עד makeups.missing_form_school_days ימי לימודים, ובו מבחן בלי טופס ← התראה למרכזת
    המבחן (טכנולוגי §6, עסקי §7.1.5). אידמפוטנטית: התראה אחת לכל מבחן, מועד ותאריך (החלטה 256)."""
    from .services.makeup_sessions import notify_missing_forms
    return notify_missing_forms(db)

@job("makeups.eligibility_reminders", daily_at=daily_jobs_time)
def makeups_eligibility_reminders(db):
    """בקשת זכאות שממתינה X ימי לימודים (makeups.eligibility_reminder_days) נכנסת שוב לסיכום היומי של
    המרכזת, כתזכורת (§6, עסקי §7.1.3 #4). רצה לפני digest.daily; רק ביום לימודים; אידמפוטנטית."""
    return makeup_requests.run_eligibility_reminders(db)

@job("attendance.unapproved_lists", daily_at=daily_jobs_time)
def attendance_unapproved_lists(db):
    """רשימת נוכחות שלא אושרה attendance.list_reminder_school_days ימי לימודים ← תזכורת למזכירות (§6).
    אידמפוטנטית: רשימה שכבר קיבלה תזכורת מסומנת (list_secretary_reminded) ולא מקבלת שוב."""
    return {"reminded": attendance.remind_unapproved_lists(db)}
