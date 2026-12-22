"""המשימות המתוזמנות של המערכת (אפיון טכנולוגי §6). הוספת משימה: ראו CLAUDE.md, "משימות רקע"."""
from datetime import time

from .config import settings
from .services import app_settings
from .services import attendance
from .services.digest import run_digest
from .services import importer
from .services.approvals import tick as approvals_tick_run
from .services import auto_sync
from .services import makeup_requests
from .services import voice as voice_provider
from .services import voice_calls
from .services.jobs import job
from .services.graduates import run_semiannual
from .services.lifecycle import run_daily
from .services.school_calendar import rebuild_school_days


def daily_jobs_time() -> time:
    """שעת המשימות היומיות (הגדרה jobs.daily_time, משתנה במסך ההגדרות). עד U2 זו הייתה שעת הסיכום;
    מאז לכל מרכזת שעת סיכום משלה, והמשימות היומיות נשארו בשעה קבועה אחת (החלטה 566)."""
    h, m = (int(x) for x in app_settings.get("jobs.daily_time").split(":"))
    return time(h, m)


@job("approvals.tick", every_minutes=settings.approvals_tick_minutes)
def approvals_tick(db):
    """תזכורות ופקיעה של בקשות אישור. אידמפוטנטית: בקשה שפקעה או שקיבלה תזכורת לא מטופלת שוב."""
    return approvals_tick_run(db)


@job("lifecycle.daily", daily_at=daily_jobs_time)
def lifecycle_daily(db):
    """המשימות היומיות של אב הטיפוס: צינתוקים, בוגרות. שאר המשימות היומיות (טופס חסר, תזכורות זכאות, רשימות
    שלא אושרו) הן משימות נפרדות לפי §6."""
    return run_daily(db)


@job("graduates.semiannual", daily_at=daily_jobs_time)
def graduates_semiannual(db):
    """תזכורת חצי-שנתית לבוגרות (§6, עסקי §7.1.9 #4): בתאריכי `graduates.reminder_dates` – שבוע לפני הרשימה
    מגיעה למזכירות, ובתאריך נשלחת בכל הערוצים. רצה כל יום ופועלת רק סביב התאריכים; אידמפוטנטית."""
    return run_semiannual(db)


@job("calendar.recompute", daily_at=daily_jobs_time)
def calendar_recompute(db, dates: list[str] | None = None, was_off: list[str] | None = None):
    """בניה מחדש של school_days (§6), כדי שחלון ימי הלימודים יזוז עם השנה. שינוי בלוח בונה מחדש מיד.

    מהתור, אחרי שינוי בלוח (dates / was_off, E7): גם בדיקה מחדש של ההתנגשויות באירועים המושפעים.
    """
    res = {"school_days": rebuild_school_days(db)}
    if dates:
        res |= auto_sync.recompute(db, dates, was_off or [])
    return res


@job("digest.daily", every_minutes=settings.digest_tick_minutes)
def digest_daily(db, force: bool = False):
    """סיכום יומי במייל לכל מרכזת, דחוף ראשון (services/digest.py). כל כמה דקות בודקת למי הגיעה השעה
    שלה היום (U2, החלטה 565); digest_runs מונע מייל שני לאותה מרכזת באותו יום. force – כלי הדמו."""
    return run_digest(db, force=force)


def _import_abandoned(db, payload: dict) -> None:
    """הפענוח ברקע נעצר באמצע פעמיים (החלטה 1360): הייבוא מבוטל עם הודעה ולא נשאר "בפענוח" לתמיד."""
    importer.abandon(db, payload.get("import_id"))


@job("imports.process", on_abandon=_import_abandoned)
def imports_process(db, import_id: int):
    """פענוח קובץ ייבוא גדול ברקע (אפיון טכנולוגי §6, §9). אידמפוטנטית: ייבוא שכבר פוענח מדולג."""
    return importer.process(db, import_id)


@job("makeups.missing_forms", daily_at=daily_jobs_time)
def makeups_missing_forms(db):
    """מועד השלמה בעוד עד makeups.missing_form_school_days ימי לימודים, ובו מבחן בלי טופס ← התראה למרכזת
    המבחן (טכנולוגי §6, עסקי §7.1.5). אידמפוטנטית: התראה אחת לכל מבחן, מועד ותאריך (החלטה 256)."""
    from .services.makeup_sessions import notify_missing_forms
    return notify_missing_forms(db)

@job("makeups.day_list", daily_at=daily_jobs_time)
def makeups_day_list(db):
    """ביום הלימודים שלפני יום ההשלמה: הודעה לכל מזכירה עם קישור לרשימת הנבחנות (מקצוע ומורה לכל אחת) ולערכה
    (FIX54, #318; החלטה 1240). אידמפוטנטית: הודעה אחת למזכירה לכל מועד ותאריך."""
    from .services.makeup_sessions import remind_day_list
    return remind_day_list(db)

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


@job("makeups.expire_requests", daily_at=daily_jobs_time)
def makeups_expire_requests(db):
    """בקשת השלמה שהמרכזת לא אישרה עד יום לפני ההשלמה (makeups.expire_school_days_before) – פגה, והתלמידה
    לא באה (M4, הצעה §6.3; FIX54). גם בקשת החלפת יום שלא אושרה עד היום החדש. אידמפוטנטית: רק בקשות שעדיין
    ממתינות (החלטות 316, 1240)."""
    from .services.makeup_placement import expire_pending
    return expire_pending(db)


@job("makeups.payment_deadline", daily_at=daily_jobs_time)
def makeups_payment_deadline(db):
    """השלמה שאושרה וממתינה לתשלום במזכירות (החלטה 1690): שחרור מי שלא שילמה עד המועד האחרון (המקום חוזר, והיא
    בוחרת יום מחדש, עם הודעה), ותזכורת אחת יומיים לפני. אידמפוטנטית: רק מי שעדיין ממתינה לתשלום."""
    from .services.makeup_payment import daily
    return daily(db)


def voice_plan_time() -> time:
    """שעת התכנון היומי של הצינתוקים (voice.plan_time, ברירת מחדל 12:00)."""
    h, m = (int(x) for x in app_settings.get("voice.plan_time").split(":"))
    return time(h, m)


@job("voice.plan_tomorrow", daily_at=voice_plan_time)
def voice_plan_tomorrow(db):
    """צינתוקים שיוצאים ביום הלימודים הבא ← התראה למרכזות עם אפשרות ביטול; בסוף השנה גם צינתוק לכל תלמידה עם
    מבחנים להשלים (§6, §5.7). אידמפוטנטית: שיחה שהותרעתה לא מותרעת שוב."""
    return voice_calls.plan_tomorrow(db)


@job("voice.dispatch", every_minutes=settings.voice_dispatch_minutes)
def voice_dispatch(db):
    """שליחת צינתוקים שהגיע זמנם דרך ספק השיחות (§6, §5.7). אידמפוטנטית: שיחה שנשלחה לא נשלחת שוב."""
    return voice_calls.dispatch(db)


@job("voice.deliver_due", every_minutes=1)
def voice_deliver_due(db):
    """שיחות שתוזמנו לעתיד (place_call עם at) ושהגיע זמנן: שליחה דרך הספק, פעם אחת לכל שיחה."""
    return voice_provider.deliver_due(db)


@job("class_messages.dispatch_calls", every_minutes=settings.voice_dispatch_minutes)
def class_messages_dispatch_calls(db):
    """צינתוקים של הודעות לכיתה (U10, #449): יוצאים רק בחלון השעות המותר ולא בשבת וחג, כמו שאר הצינתוקים.
    אידמפוטנטית: נמענת שהצינתוק שלה יצא או נכשל לא מטופלת שוב."""
    from .services.class_messages import dispatch_calls
    return dispatch_calls(db)


@job("postponements.expire_unhandled", daily_at=daily_jobs_time)
def postponements_expire_unhandled(db):
    """בקשת דחייה שהמרכזת לא טיפלה בה עד יום המבחן מסומנת "לא טופלה", והמבחן מתקיים במועדו (P1, ממצא F2).
    אידמפוטנטית: רק בקשות שעדיין ממתינות."""
    from .services.postponements import expire_unhandled
    return expire_unhandled(db)


@job("pdf.session_kit")
def pdf_session_kit(db, slot_id: int, user_id: int):
    """ערכת PDF למועד השלמה (M5, #158; טכנולוגי §6): נשמרת כקובץ של מי שביקשה, וההורדה דרך /files/{id}/url."""
    from .models import MakeupForm, MakeupSlot, MRStatus, User
    from .security import in_scope
    from .services import makeup as mk
    from .services.files import store_bytes
    from .services.kit import build_kit
    slot, user = db.get(MakeupSlot, slot_id), db.get(User, user_id)
    if slot is None or user is None:
        return {"error": "missing"}
    exs = [m for m in mk.slot_examinees(db, slot, (MRStatus.placed,))
           if in_scope(db, user, m.debt.subject_id, m.debt.event.owner_id)]
    forms = {}
    for m in exs:
        f = db.get(MakeupForm, m.debt.event_id)
        if f:
            forms[m.debt.event_id] = f
    f = store_bytes(db, build_kit(slot, exs, forms), ".pdf", f"ערכת-השלמה-{slot.date.isoformat()}.pdf", user)
    return {"file_id": f.id, "examinees": len(exs), "slot_id": slot_id}


@job("pdf.day_print")
def pdf_day_print(db, slot_id: int, user_id: int, parts: list[str] | None = None):
    """הדפסה ליום ההשלמה (U8, #447): רשימות נוכחות, שלטים ומדבקות בקובץ PDF אחד, כמו ערכת ההשלמה.
    מרכזת מקבלת רק את הנבחנות במבחנים שלה (in_scope); מזכירה ותפקיד-על – כולן."""
    from sqlalchemy.orm import selectinload

    from .models import Debt, MakeupRequest, MakeupSlot, MRStatus, Student, User
    from .security import in_scope
    from .services import institution
    from .services.files import store_bytes
    from .services.kit import DAY_PRINT_PARTS, build_day_print
    slot, user = db.get(MakeupSlot, slot_id), db.get(User, user_id)
    if slot is None or user is None:
        return {"error": "missing"}
    chosen = [p for p in DAY_PRINT_PARTS if p in (parts or DAY_PRINT_PARTS)]
    debt = selectinload(MakeupRequest.debt)
    rows = (db.query(MakeupRequest)
            .options(debt.selectinload(Debt.student).selectinload(Student.home_class),
                     debt.selectinload(Debt.event), debt.selectinload(Debt.subject))
            .filter(MakeupRequest.slot_id == slot.id, MakeupRequest.status == MRStatus.placed).all())
    exs = [m for m in rows if in_scope(db, user, m.debt.subject_id, m.debt.event.owner_id)]
    data = build_day_print(slot, exs, chosen, institution.name(db))
    f = store_bytes(db, data, ".pdf", f"הדפסה-ליום-ההשלמה-{slot.date.isoformat()}.pdf", user)
    return {"file_id": f.id, "examinees": len(exs), "slot_id": slot_id, "parts": chosen}
