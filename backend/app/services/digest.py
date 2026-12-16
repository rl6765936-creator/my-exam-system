"""סיכום יומי במייל למרכזות (משימה 015, ואפיון מסך הבית של המרכזת 10.6).

הסיכום נבנה מאותה שאילתה של מסך הבית: אזור 1 "דורש טיפול ממך" (דחוף ראשון), ואז אזור 2 "לידיעתך"
(עדכונים שנוספו מאז הסיכום הקודם ועוד לא נקראו). מה שלא טופל חוזר מחר מעצמו, כי אזור 1 מחושב מחדש.
ביום בלי שום פריט נשלח מייל קצר "אין משימות להיום".
"""
from sqlalchemy.orm import Session

from ..clock import now
from ..models import Channel, Notification, User
from .notify import render_email, send_email, users_with


def info_items(db: Session, user: User, since=None) -> list[Notification]:
    q = db.query(Notification).filter(Notification.user_id == user.id, Notification.channel == Channel.in_app,
                                      Notification.read.is_(False))
    if since is not None:
        q = q.filter(Notification.created_at > since)
    return q.order_by(Notification.created_at.desc()).all()


def build_digest(db: Session, user: User) -> tuple[list[dict], list[Notification]]:
    from .home import action_items
    return action_items(db, user), info_items(db, user, user.last_digest_at)


def run_digest(db: Session) -> int:
    sent = 0
    for u in users_with(db, "coordinator"):
        actions, infos = build_digest(db, u)
        if not actions and not infos:
            title, body = "סיכום יומי – אין משימות להיום", "אין משימות להיום."
        else:
            lines = []
            if actions:
                lines.append(f"דורש טיפול ממך ({len(actions)}):")
                for a in actions:
                    lines.append(("• דחוף: " if a["urgent"] else "• ") + a["title"] + (f" – {a['subtitle']}" if a.get("subtitle") else ""))
            if infos:
                lines.append("")
                lines.append(f"לידיעתך ({len(infos)}):")
                for n in infos:
                    lines.append("• " + n.title + (f" – {n.body}" if n.body else ""))
            title, body = f"סיכום יומי – {len(actions)} לטיפול, {len(infos)} לידיעה", "\n".join(lines)
        send_email(db, u.email, title, render_email(title, body, "/"))
        u.last_digest_at = now()
        sent += 1
    db.commit()
    return sent
