"""מנגנון התראות אחד לכל המערכת (משימות 007, 008, 015, 016, 045).

notify(db, to=<User|Student>, kind=..., title=..., channels=("in_app",), ...)
- in_app: אזור אישי (פעמון ומונה).
- email: מייל מיידי (דרך ממשק המייל: console או SMTP).
- digest: אותה התראה באזור האישי, בלי מייל מיד. היא מסומנת delivery=digest ונאספת לסיכום היומי
  של המרכזת (services/digest.py). in_app + digest = שורה אחת.
- call: שיחה מוקלטת דרך ספק השיחות.
כלל ניתוב: נמענת שהיא בוגרת מקבלת כל ערוץ (מייל ושיחה), כי היא לא מתחברת.
איחוד: התראה עם group_key זהה לנמענת, שעוד לא נקראה ונוצרה באותו יום, מתאחדת להודעה אחת
(אפיון טכנולוגי §7.1.3, ממצא F11: שולחים מיד ומאחדים בחלונית עד הקריאה). שורה זהה לא נכפלת.
"""
from __future__ import annotations

import html
import logging
import re
import smtplib
from collections.abc import Callable, Sequence
from email.message import EmailMessage
from email.utils import formataddr, formatdate, make_msgid, parseaddr

from datetime import datetime, time
from typing import Any

from sqlalchemy.orm import Session

from ..clock import now, today
from ..config import settings
from ..models import Channel, Delivery, EmailOutbox, Notification, Role, Student, StudentStatus, User
from . import institution  # U16: שם הסמינר בחתימת המייל

log = logging.getLogger("notify")


# ---------------- מייל (SH-02, אפיון טכנולוגי §8.1) ----------------
# ממשק אחד: EmailProvider.send(to, subject, html, text). הספק נבחר ב-EMAIL_BACKEND:
# console (ברירת מחדל: רק כותב ללוג, לא יוצא שום מייל) או smtp (לפי משתני הסביבה SMTP_*).
# ספק ייעודי (❓ Brevo או SendGrid, שאלה טכנית 2) יתווסף כמחלקה נוספת ב-PROVIDERS.

def _email_url(link: str | None) -> str:
    base = settings.frontend_base
    if not link:
        return base + "/"
    if link.startswith(("http://", "https://")):
        return link
    return base + (link if link.startswith("/") else "/" + link)


def render_email(title: str, body: str | None, link: str | None) -> str:
    """תבנית HTML בסיסית: עברית, מימין לשמאל, כותרת, גוף (שורה לכל שורה) וקישור למערכת."""
    url = _email_url(link)
    body_html = "<br>".join(html.escape(line) for line in (body or "").splitlines())
    return (
        '<div dir="rtl" lang="he" style="font-family:Arial,sans-serif;font-size:16px;text-align:right">'
        f"<h2 style=\"margin:0 0 12px\">{html.escape(title)}</h2>"
        f"<p>{body_html}</p>"
        f'<p><a href="{html.escape(url)}">כניסה למערכת</a></p>'
        f"<p style=\"color:#777;font-size:13px\">{html.escape(institution.signature())}</p></div>"
    )


def render_email_text(title: str, body: str | None, link: str | None) -> str:
    """גרסת הטקסט של אותו מייל, לתוכנות דואר שלא מציגות HTML."""
    parts = [title]
    if body:
        parts += ["", body]
    parts += ["", f"כניסה למערכת: {_email_url(link)}", "", institution.signature()]
    return "\n".join(parts)


def _html_to_text(html_body: str) -> str:
    """גיבוי לקוראות ששולחות רק HTML: מורידות תגיות ומשאירות שורות."""
    s = re.sub(r"(?i)<br\s*/?>|</(p|h\d|div|li)>", "\n", html_body)
    s = re.sub(r"<[^>]+>", "", s)
    lines = [ln.strip() for ln in html.unescape(s).splitlines()]
    return "\n".join(ln for ln in lines if ln)


class EmailProvider:
    """ממשק לספק מייל. בכישלון זורק חריגה; send_email תופסת ורושמת failed."""
    name = "base"

    def send(self, to: str, subject: str, html: str, text: str) -> None:  # pragma: no cover - ממשק
        raise NotImplementedError


class ConsoleEmail(EmailProvider):
    """לפיתוח ולבדיקות: רק כותב ללוג. שום מייל לא יוצא החוצה."""
    name = "console"

    def send(self, to, subject, html, text):
        log.info("EMAIL (console, not sent) to=%s subject=%s\n%s", to, subject, text)


class SmtpEmail(EmailProvider):
    name = "smtp"

    def build_message(self, to: str, subject: str, html: str, text: str) -> EmailMessage:
        msg = EmailMessage()
        msg["Subject"] = subject
        name, addr = parseaddr(settings.smtp_from)
        msg["From"] = formataddr((name or institution.signature(), addr))
        msg["To"] = to
        msg["Date"] = formatdate(localtime=False)
        msg["Message-ID"] = make_msgid(domain=addr.rpartition("@")[2] or None)
        msg.set_content(text, charset="utf-8")
        msg.add_alternative(html, subtype="html", charset="utf-8")
        return msg

    def send(self, to, subject, html, text):
        msg = self.build_message(to, subject, html, text)
        # שם ה-EHLO נקבע מדומיין השולח ולא משם המחשב: שם מחשב בעברית שובר את smtplib (idna) ב-Windows
        helo = (settings.smtp_from.rpartition("@")[2].strip(" >") or "localhost")
        if not helo.isascii():
            helo = "localhost"
        if settings.smtp_ssl:
            conn = smtplib.SMTP_SSL(settings.smtp_host, settings.smtp_port, timeout=settings.smtp_timeout, local_hostname=helo)
        else:
            conn = smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=settings.smtp_timeout, local_hostname=helo)
        with conn as s:
            if not settings.smtp_ssl and settings.smtp_starttls:
                s.starttls()
            if settings.smtp_user:
                s.login(settings.smtp_user, settings.smtp_password or "")
            s.send_message(msg)


PROVIDERS: dict[str, type[EmailProvider]] = {"console": ConsoleEmail, "smtp": SmtpEmail}


def _redact(text: str) -> str:
    """מסירה סודות (סיסמת/מפתח SMTP ושם משתמש) מהודעת שגיאה לפני רישום ללוג."""
    for secret in (settings.smtp_password, settings.smtp_user):
        if secret and len(secret) >= 4:
            text = text.replace(secret, "***")
    return text


def email_provider() -> EmailProvider:
    cls = PROVIDERS.get(settings.email_backend)
    if cls is None:
        log.warning("unknown EMAIL_BACKEND=%r, using console", settings.email_backend)
        cls = ConsoleEmail
    return cls()


SENSITIVE_PLACEHOLDER = "<p>[התוכן הוסר: המייל כולל קישור אישי]</p>"


def send_email(db: Session, to: str | None, subject: str, html_body: str, text: str | None = None,
               sensitive: bool = False) -> str | None:
    """שולחת דרך הספק הפעיל ורושמת בתיבת הדמו (email_outbox) עם סטטוס sent/failed.
    מחזירה את הסטטוס, או None כשאין כתובת.

    sensitive=True (למשל קישור לאיפוס סיסמה, החלטה 153): התוכן לא נשמר בתיבת הדמו,
    וספק ה-console רושם ללוג רק נמענת ונושא.
    """
    if not to:
        return None
    status = "sent"
    provider = email_provider()
    try:
        if sensitive and isinstance(provider, ConsoleEmail):
            log.info("EMAIL (console, not sent, content hidden) to=%s subject=%s", to, subject)
        else:
            provider.send(to, subject, html_body, text if text is not None else _html_to_text(html_body))
    except Exception as exc:  # לא מפילים פעולה בגלל מייל
        log.warning("email failed: %s", type(exc).__name__ if sensitive else f"{type(exc).__name__}: {_redact(str(exc))}")
        status = "failed"
    db.add(EmailOutbox(to=to, subject=subject, html=SENSITIVE_PLACEHOLDER if sensitive else html_body, status=status))
    return status


# ---------------- ספק שיחות (צינתוק) ----------------
# הממשק לספק, ספק הדמה, הרישום ב-call_log והניסיון החוזר נמצאים ב-services/voice.py (משימה 016).

def place_call(db: Session, phone: str | None, text: str, ref: str | None = None,
               student_id: int | None = None) -> str:
    from .voice import place_call as _place_call
    return _place_call(db, phone, text, ref=ref, student_id=student_id)


# ---------------- notify ----------------

def _student_user(db: Session, student: Student) -> User | None:
    return db.query(User).filter(User.student_id == student.id).first()


def _mergeable(db: Session, group_key: str | None, user: User | None, student: Student | None,
               any_day: bool = False) -> Notification | None:
    """התראה קיימת שאפשר לאחד אליה: אותה נמענת, אותו group_key, לא נקראה, מהיום."""
    if not group_key or (user is None and student is None):
        return None
    q = db.query(Notification).filter(
        Notification.group_key == group_key, Notification.read.is_(False),
        Notification.channel == Channel.in_app,
    )
    if not any_day:
        q = q.filter(Notification.created_at >= datetime.combine(today(), time.min))
    if user is not None:
        q = q.filter(Notification.user_id == user.id)
    elif student is not None:
        q = q.filter(Notification.student_id == student.id)
    return q.order_by(Notification.id.desc()).first()


def notify(db: Session, to: User | Student | None, kind: str, title: str, body: str | None = None,
           link: str | None = None, channels: tuple[str, ...] = ("in_app",), urgent: bool = False,
           group_key: str | None = None, ref_type: str | None = None, ref_id: int | None = None,
           needs_action: bool = False, action_label: str | None = None, replace: bool = False,
           any_day: bool = False, merged_title: str | None = None,
           merge: Callable[[Notification, str], str] | None = None) -> Notification | None:
    """any_day=True: מתאחדת גם להתראה שלא נקראה מיום קודם (שינוי תאריך וביטול, S2).
    replace=True: בהתאחדות להתראה שלא נקראה, הגוף מוחלף ולא נוסף.
    merge=פונקציה: בהתאחדות, היא מקבלת את ההתראה הקיימת ואת השורה החדשה ומחזירה את הגוף המאוחד (#295).
    merged_title: הכותרת כשההתראה מתאחדת לשורה קיימת עם תוכן אחר (למשל "בקשות השלמה חדשות" במקום שם
    התלמידה האחרונה, החלטה 1036)."""
    if to is None:
        return None
    user: User | None = None
    student: Student | None = None
    if isinstance(to, Student):
        student = to
        user = _student_user(db, to)
        if to.status == StudentStatus.graduate:
            channels = ("in_app", "email", "call")
    else:
        user = to
        if user.has(Role.student) and user.student is not None:
            student = user.student
            if student.status == StudentStatus.graduate:
                channels = ("in_app", "email", "call")

    first: Notification | None = None
    delivery = Delivery.digest if "digest" in channels else Delivery.immediate
    in_app_done = False
    for ch in channels:
        if ch in ("in_app", "digest"):
            # "digest": למרכזות – נשמר כהתראה באזור האישי ונאסף לסיכום היומי, בלי לשלוח עכשיו
            if in_app_done:
                continue
            in_app_done = True
            n = _mergeable(db, group_key, user, student, any_day)
            if n is not None:
                # איחוד: כמה שינויים להודעה אחת. שורה שכבר מופיעה לא נכפלת (dedupe)
                line = body or title
                if merge is not None:
                    n.body = merge(n, line)
                elif replace:
                    n.body = line
                elif line not in (n.body or "").splitlines():
                    n.body = ((n.body + "\n") if n.body else "") + line
                # כמה שורות שונות: כותרת כללית, אם נשלחה (החלטה 1036)
                several = merged_title is not None and len((n.body or "").splitlines()) > 1
                n.title = merged_title if several else title
                if student is not None:
                    n.kind = kind  # התווית בחלונית העדכונים של התלמידה לפי השינוי האחרון (#295: לא לצוות)
                if link is not None:
                    n.link = link
                n.created_at = now()
                n.urgent = n.urgent or urgent
                if delivery == Delivery.digest:
                    # שורה חדשה בהתראה שכבר נשלחה בסיכום: תגיע בסיכום הבא
                    n.delivery = Delivery.digest
                    n.digest_sent_at = None
            else:
                n = Notification(
                    user_id=user.id if user else None, student_id=student.id if student else None,
                    kind=kind, title=title, body=body, link=link, channel=Channel.in_app, urgent=urgent,
                    group_key=group_key, ref_type=ref_type, ref_id=ref_id, needs_action=needs_action,
                    action_label=action_label, delivery=delivery,
                )
                db.add(n)
            first = first or n
        elif ch == "email":
            addr = (student.email if student and student.status == StudentStatus.graduate else None) or (user.email if user else None)
            send_email(db, addr, title, render_email(title, body, link), render_email_text(title, body, link))
        elif ch == "call":
            phone = student.phone if student else (user.phone if user else None)
            place_call(db, phone, f"{title}. {body or ''}", ref=kind,
                       student_id=student.id if student else None)
    db.flush()
    return first


def notify_many(db: Session, recipients, **kw) -> None:
    seen = set()
    for r in recipients:
        key = (type(r).__name__, r.id)
        if key in seen:
            continue
        seen.add(key)
        notify(db, r, **kw)


def users_with(db: Session, *roles: str, options: Sequence[Any] = ()) -> list[User]:
    """options – טעינה מוקדמת (selectinload) של קשרים שהקוראת צריכה לכל משתמשת (FIX77)."""
    return [u for u in db.query(User).options(*options).filter(User.active.is_(True)).order_by(User.id).all()
            if u.has(*roles)]


def secretaries(db: Session) -> list[User]:
    return users_with(db, Role.secretary)


def coordinators(db: Session) -> list[User]:
    return users_with(db, Role.coordinator)


def mark_handled(db: Session, ref_type: str, ref_id: int, by: User | None, kind: str | None = None,
                 user_id: int | None = None) -> int:
    """מסמנת "טופל" התראות שדורשות טיפול על פריט שהטיפול בו הסתיים (למשל תזכורת זכאות אחרי החלטה).
    ההתראה נשארת בפעמון, ולא תחזור בסיכום היומי (החלטה 144). מחזירה כמה סומנו.
    user_id: רק ההתראות של נמענת אחת (למשל מרכזת שהמבחן שלה יצא מצינתוק משותף, החלטה 921)."""
    q = db.query(Notification).filter(Notification.ref_type == ref_type, Notification.ref_id == ref_id,
                                      Notification.needs_action.is_(True), Notification.handled_at.is_(None))
    if kind is not None:
        q = q.filter(Notification.kind == kind)
    if user_id is not None:
        q = q.filter(Notification.user_id == user_id)
    return _set_handled(db, q.all(), by)


def mark_handled_by_key(db: Session, kind: str, key_prefix: str, by: User | None) -> int:
    """כמו mark_handled, לפי תחילת ה-group_key (למשל כל ההתראות "חסר טופס" של מבחן, בכל המועדים, החלטה 1030)."""
    rows = db.query(Notification).filter(Notification.kind == kind, Notification.group_key.startswith(key_prefix, autoescape=True),
                                         Notification.needs_action.is_(True), Notification.handled_at.is_(None)).all()
    return _set_handled(db, rows, by)


def _set_handled(db: Session, rows: list[Notification], by: User | None) -> int:
    for n in rows:
        n.handled_at = now()
        n.handled_by_id = by.id if by else None
    db.flush()
    return len(rows)
