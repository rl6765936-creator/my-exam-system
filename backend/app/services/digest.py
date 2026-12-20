"""סיכום יומי במייל למרכזות (משימה 015; עסקי §2.10, §8.5; טכנולוגי §6, §7.1, §4.7).

התראות למרכזת שאינן דחופות נשלחות ב-notify עם הערוץ "digest": הן נשמרות באזור האישי בלי מייל,
ומסומנות delivery=digest. המשימה digest.daily (app/tasks.py) רצה כל כמה דקות, ושולחת לכל מרכזת פעילה בשעה שלה לאותו יום
(U2: הגדרה אישית לכל יום בשבוע, ואם אין – digest.send_time, ברירת מחדל 22:00; coordinator_prefs.digest_time).
הסיכום של כל מרכזת אוסף:
1. "דורש טיפול ממך" – אותה שאילתה של מסך הבית (home.action_items). היא מחושבת מחדש בכל יום,
   ולכן מה שלא טופל חוזר מחר ומה שטופל לא.
2. התראות הסיכום: לידיעה – פעם אחת, אם עוד לא נקראה (digest_sent_at); דורשת טיפול (needs_action) –
   בכל יום עד שהמרכזת מסמנת "טופל" (handled_at). קריאה לבד לא מספיקה (החלטה 144).
הדחופים ראשונים. מייל אחד לכל מרכזת; ביום בלי פריטים – מייל קצר "אין משימות היום" (החלטה 142),
כדי שהמרכזת תדע שלא פספסה כלום. כל מייל שנשלח נרשם ב-digest_runs
(שורה אחת למרכזת ליום), כך שהרצה חוזרת באותו יום לא שולחת שוב.
"""
from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import and_, or_
from sqlalchemy.orm import Session

from ..clock import now, today
from ..models import Channel, Delivery, DigestRun, Notification, User
from ..security import has_role
from .notify import render_email, render_email_text, send_email, users_with
from .school_calendar import SchoolDays
from .util import plural_he


@dataclass
class DigestItem:
    title: str
    detail: str | None
    urgent: bool
    needs_action: bool
    notification_id: int | None = None  # None = פריט מ"בקשות ממתינות"


def info_items(db: Session, user: User, since=None) -> list[Notification]:
    """"לידיעתך" במסך הבית: התראות שלא נקראו, ועוד התראות שדורשות טיפול ועוד לא סומנו "טופל"."""
    q = db.query(Notification).filter(
        Notification.user_id == user.id, Notification.channel == Channel.in_app,
        or_(Notification.read.is_(False),
            and_(Notification.needs_action.is_(True), Notification.handled_at.is_(None))))
    if since is not None:
        q = q.filter(Notification.created_at > since)
    return q.order_by(Notification.created_at.desc()).all()


def gets_digest(user: User) -> bool:
    """הסיכום היומי הוא למרכזות פעילות בלבד (עסקי §2.11, טכנולוגי §7.1)."""
    return bool(user.active) and has_role(user, "coordinator")


def _digest_notifications(db: Session, user: User) -> list[Notification]:
    return db.query(Notification).filter(
        Notification.user_id == user.id, Notification.channel == Channel.in_app,
        Notification.delivery == Delivery.digest,
        or_(and_(Notification.needs_action.is_(True), Notification.handled_at.is_(None)),
            and_(Notification.needs_action.is_(False), Notification.read.is_(False),
                 Notification.digest_sent_at.is_(None))),
    ).order_by(Notification.created_at, Notification.id).all()


def collect(db: Session, user: User) -> list[DigestItem]:
    """פריטי הסיכום של המרכזת: דחופים, אחר כך דורשים טיפול, אחר כך לידיעה."""
    if not gets_digest(user):
        return []
    from . import home
    items: list[DigestItem] = [
        # פריט יכול לתת פירוט מלא יותר לסיכום (data.digest_detail, למשל שמות וסיבות של בקשות השלמה – החלטה 1425)
        DigestItem(a["title"], (a.get("data") or {}).get("digest_detail") or a.get("subtitle"), home.is_urgent(a), True)
        for a in home.action_items(db, user)
    ]
    items += [DigestItem(n.title, " · ".join((n.body or "").splitlines()) or None, bool(n.urgent),
                         bool(n.needs_action), n.id) for n in _digest_notifications(db, user)]
    # sorted יציב: בתוך כל קבוצה נשמר הסדר של מסך הבית ושל זמן ההתראה
    return sorted(items, key=lambda it: 0 if it.urgent else (1 if it.needs_action else 2))


SECTIONS = ((lambda it: it.urgent, "דחוף"),
            (lambda it: not it.urgent and it.needs_action, "דורש טיפול ממך"),
            (lambda it: not it.urgent and not it.needs_action, "לידיעתך"))


EMPTY_TEXT = "אין משימות היום"


def render(items: list[DigestItem]) -> tuple[str, str]:
    """כותרת וגוף המייל: קבוצה לכל סוג, הדחופים ראשונים. בלי פריטים – "אין משימות היום"."""
    if not items:
        return f"סיכום יומי – {EMPTY_TEXT}", f"{EMPTY_TEXT}."
    lines: list[str] = []
    for pred, label in SECTIONS:
        part = [it for it in items if pred(it)]
        if not part:
            continue
        if lines:
            lines.append("")
        lines.append(f"{label} ({len(part)}):")
        lines += ["• " + it.title + (f" – {it.detail}" if it.detail else "") for it in part]
    urgent = sum(1 for it in items if it.urgent)
    title = f"סיכום יומי – {plural_he(len(items), 'פריט אחד', 'פריטים')}" + (
        f", מהם {plural_he(urgent, 'דחוף אחד', 'דחופים')}" if urgent else "")
    return title, "\n".join(lines)


def send_digest(db: Session, user: User) -> DigestRun | None:
    """שולחת למרכזת את הסיכום של היום. None = לא נשלח (לא מרכזת, כבר נשלח היום, כישלון)."""
    if not gets_digest(user):
        return None
    if db.query(DigestRun).filter_by(user_id=user.id, run_date=today()).first() is not None:
        return None
    items = collect(db, user)
    title, body = render(items)
    if send_email(db, user.email, title, render_email(title, body, "/"), render_email_text(title, body, "/")) != "sent":
        return None  # הפריטים לא מסומנים, ויגיעו בסיכום הבא
    at = now()
    ids = [it.notification_id for it in items if it.notification_id is not None]
    if ids:
        db.query(Notification).filter(Notification.id.in_(ids)).update(
            {Notification.digest_sent_at: at}, synchronize_session="fetch")
    user.last_digest_at = at
    run = DigestRun(user_id=user.id, run_date=at.date(), sent_at=at, item_count=len(items))
    db.add(run)
    db.flush()
    return run


def is_due(db: Session, user: User) -> bool:
    """האם הגיעה היום שעת הסיכום של המרכזת (השעה שלה לאותו יום בשבוע, או ברירת המחדל)."""
    from .coordinator_prefs import digest_time
    t = now()
    return t.time() >= digest_time(db, user, t.date())


def run_digest(db: Session, force: bool = False) -> dict:
    """המשימה digest.daily: סיכום לכל מרכזת שהגיעה השעה שלה היום. בלי commit – תשתית המשימות עושה commit.

    המשימה רצה כל כמה דקות (U2, החלטה 565): כל מרכזת מקבלת בריצה הראשונה אחרי השעה שלה, ו-digest_runs
    מונע מייל שני באותו יום. Worker שהיה למטה משלים בעלייה, כל עוד זה עדיין אותו יום.
    force=True (כלי הדמו) – לכל המרכזות בלי לחכות לשעה.

    נשלח רק ביום לימודים (החלטה 145): בשבת ובכל יום בלוח המוסד (חג או חופשה) לא נשלח כלום,
    והפריטים מחכים לסיכום הבא. "לא זמינה" אישית של מרכזת לא עוצרת את הסיכום שלה.
    """
    if not SchoolDays(db).is_school_day(today()):
        return {"sent": 0, "items": 0, "skipped": "not_school_day"}
    sent = items = 0
    for u in users_with(db, "coordinator"):
        if not force and not is_due(db, u):
            continue
        run = send_digest(db, u)
        if run is not None:
            sent += 1
            items += run.item_count
    return {"sent": sent, "items": items}
