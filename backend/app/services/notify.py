"""מנגנון התראות אחד לכל המערכת (משימות 007, 008, 015, 016, 045).

notify(db, to=<User|Student>, kind=..., title=..., channels=("in_app",), ...)
- in_app: אזור אישי (פעמון ומונה).
- email: מייל מיידי (דרך ממשק המייל: console או SMTP).
- digest: נכנס ל"לידיעתך" במסך הבית, ונאסף לסיכום היומי במייל.
- call: שיחה מוקלטת דרך ספק השיחות.
כלל ניתוב: נמענת שהיא בוגרת מקבלת כל ערוץ (מייל ושיחה), כי היא לא מתחברת.
איחוד: התראה עם group_key זהה לנמענת, שעוד לא נקראה ונוצרה באותו יום, מתאחדת להודעה אחת
(אפיון טכנולוגי §7.1.3, ממצא F11: שולחים מיד ומאחדים בחלונית עד הקריאה). שורה זהה לא נכפלת.
"""
from __future__ import annotations

import html
import logging
import smtplib
from email.mime.text import MIMEText

from datetime import datetime, time

from sqlalchemy.orm import Session

from ..clock import now, today
from ..config import settings
from ..models import CallLog, Channel, EmailOutbox, Notification, Role, Student, StudentStatus, User

log = logging.getLogger("notify")


# ---------------- מייל ----------------

def render_email(title: str, body: str | None, link: str | None) -> str:
    url = (settings.frontend_url.rstrip("/") + link) if link else settings.frontend_url
    body_html = "<br>".join(html.escape(body or "").splitlines())
    return (
        '<div dir="rtl" style="font-family:Arial,sans-serif;font-size:16px;text-align:right">'
        f"<h2 style=\"margin:0 0 12px\">{html.escape(title)}</h2>"
        f"<p>{body_html}</p>"
        f'<p><a href="{html.escape(url)}">כניסה למערכת</a></p>'
        "<p style=\"color:#777;font-size:13px\">מערכת ניהול מבחנים</p></div>"
    )


class EmailBackend:
    def send(self, to: str, subject: str, html_body: str) -> None:  # pragma: no cover - ממשק
        raise NotImplementedError


class ConsoleEmail(EmailBackend):
    def send(self, to, subject, html_body):
        log.info("EMAIL to=%s subject=%s", to, subject)


class SmtpEmail(EmailBackend):
    def send(self, to, subject, html_body):
        msg = MIMEText(html_body, "html", "utf-8")
        msg["Subject"] = subject
        msg["From"] = settings.smtp_from
        msg["To"] = to
        with smtplib.SMTP(settings.smtp_host, settings.smtp_port) as s:
            s.starttls()
            if settings.smtp_user:
                s.login(settings.smtp_user, settings.smtp_password or "")
            s.send_message(msg)


def email_backend() -> EmailBackend:
    return SmtpEmail() if settings.email_backend == "smtp" else ConsoleEmail()


def send_email(db: Session, to: str | None, subject: str, html_body: str) -> None:
    if not to:
        return
    status = "sent"
    try:
        email_backend().send(to, subject, html_body)
    except Exception as exc:  # לא מפילים פעולה בגלל מייל
        log.warning("email failed: %s", exc)
        status = "failed"
    db.add(EmailOutbox(to=to, subject=subject, html=html_body, status=status))


# ---------------- ספק שיחות (צינתוק) ----------------

class Caller:
    """ממשק לספק שיחות. ספק אמיתי צריך לממש send(phone, text, ref) ולהחזיר סטטוס."""

    def send(self, db: Session, phone: str, text: str, ref: str | None) -> str:  # pragma: no cover
        raise NotImplementedError


class DummyCaller(Caller):
    def send(self, db, phone, text, ref):
        log.info("CALL to=%s text=%s", phone, text)
        db.add(CallLog(phone=phone, text=text, ref=ref, status="sent"))
        return "sent"


def caller() -> Caller:
    return DummyCaller()


def place_call(db: Session, phone: str | None, text: str, ref: str | None = None) -> str:
    if not phone:
        return "no_phone"
    return caller().send(db, phone, text, ref)


# ---------------- notify ----------------

def _student_user(db: Session, student: Student) -> User | None:
    return db.query(User).filter(User.student_id == student.id).first()


def _mergeable(db: Session, group_key: str | None, user: User | None, student: Student | None) -> Notification | None:
    """התראה קיימת שאפשר לאחד אליה: אותה נמענת, אותו group_key, לא נקראה, מהיום."""
    if not group_key or (user is None and student is None):
        return None
    q = db.query(Notification).filter(
        Notification.group_key == group_key, Notification.read.is_(False),
        Notification.channel == Channel.in_app,
        Notification.created_at >= datetime.combine(today(), time.min),
    )
    if user is not None:
        q = q.filter(Notification.user_id == user.id)
    elif student is not None:
        q = q.filter(Notification.student_id == student.id)
    return q.order_by(Notification.id.desc()).first()


def notify(db: Session, to: User | Student | None, kind: str, title: str, body: str | None = None,
           link: str | None = None, channels: tuple[str, ...] = ("in_app",), urgent: bool = False,
           group_key: str | None = None, ref_type: str | None = None, ref_id: int | None = None,
           needs_action: bool = False, action_label: str | None = None) -> Notification | None:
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
    for ch in channels:
        if ch in ("in_app", "digest"):
            # "digest": למרכזות – נכנס ל"לידיעתך" ונאסף לסיכום היומי (אותה שאילתה כמו מסך הבית)
            n = _mergeable(db, group_key, user, student)
            if n is not None:
                # איחוד: כמה שינויים להודעה אחת. שורה שכבר מופיעה לא נכפלת (dedupe)
                line = body or title
                if line not in (n.body or "").splitlines():
                    n.body = ((n.body + "\n") if n.body else "") + line
                n.title = title
                n.created_at = now()
                n.urgent = n.urgent or urgent
            else:
                n = Notification(
                    user_id=user.id if user else None, student_id=student.id if student else None,
                    kind=kind, title=title, body=body, link=link, channel=Channel.in_app, urgent=urgent,
                    group_key=group_key, ref_type=ref_type, ref_id=ref_id, needs_action=needs_action,
                    action_label=action_label,
                )
                db.add(n)
            first = first or n
        elif ch == "email":
            addr = (student.email if student and student.status == StudentStatus.graduate else None) or (user.email if user else None)
            send_email(db, addr, title, render_email(title, body, link))
        elif ch == "call":
            phone = student.phone if student else (user.phone if user else None)
            place_call(db, phone, f"{title}. {body or ''}", ref=kind)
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


def users_with(db: Session, *roles: str) -> list[User]:
    return [u for u in db.query(User).filter(User.active.is_(True)).order_by(User.id).all() if u.has(*roles)]


def secretaries(db: Session) -> list[User]:
    return users_with(db, Role.secretary, Role.super_secretary)


def coordinators(db: Session) -> list[User]:
    return users_with(db, Role.coordinator)
