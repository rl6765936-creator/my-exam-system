"""תפקיד-על: אישור במקום מרכזת (#201; open-questions ט7, ט32; docs/permissions-spec.md).

בעלת תפקיד-על מאשרת במקום מרכזת אישור התנגשות, בקשת דחייה וזכאות להשלמה **רק** כשהבקשה דחופה או כשהמרכזת
לא ענתה בזמן. סיבה חובה (400), המרכזת מקבלת הודעה מיד, והאישור נרשם בהיסטוריה בשם בעלת התפקיד.
בקשה רגילה שזמן התגובה שלה עוד לא עבר: 403. גם אישור וגם דחייה, אבל לא על בקשה שהיא עצמה הגישה (403).
הסיבה מגיעה למרכזת ולהיסטוריה; התלמידה רואה רק את ההחלטה.

"לא ענתה בזמן" בכל סוג בקשה:
- אישור התנגשות: מחצי זמן התגובה (מועד התזכורת), כמו המזכירות (החלטה 505) – בסוף זמן התגובה הבקשה כבר פוקעת.
- בקשת דחייה: עבר approval.response_hours.normal מההגשה.
- זכאות להשלמה: הבקשה ממתינה makeups.eligibility_reminder_days ימי לימודים או יותר.
"דחוף": אישור התנגשות שסומן דחוף (או נעשה דחוף אוטומטית), ובדחייה ובזכאות – המבחן או יום ההשלמה בעוד
approval.urgent_if_days_before ימי לימודים או פחות.

(חריגה – מבחן השלמה שלישי באותו יום – כבר לא קיימת: יום עם שתי השלמות סגור, ט19 / החלטה 313.)
"""
from __future__ import annotations

from datetime import date

from sqlalchemy.orm import Session

from ..models import User
from ..security import bad, forbid
from . import app_settings
from .history import record
from .notify import notify
from .school_calendar import SchoolDays

NOT_ALLOWED = "תפקיד-על מאשרת במקום המרכזת רק כשהבקשה דחופה או כשהמרכזת לא ענתה בזמן"
OWN_REQUEST = "אי אפשר להחליט כתפקיד-על על בקשה שהגשת בעצמך"
REASON_REQUIRED = "אישור של תפקיד-על במקום המרכזת מחייב סיבה"


def urgent_by_date(db: Session, target: date | None) -> bool:
    """דחוף: המבחן (או יום ההשלמה) בעוד approval.urgent_if_days_before ימי לימודים או פחות – אותו סף של
    אישור התנגשות (ט32 בטבלה השנייה, החלטה 505)."""
    if target is None:
        return False
    from ..clock import today
    if target < today():
        return True
    return SchoolDays(db).between(today(), target) <= app_settings.get("approval.urgent_if_days_before", db)


def check(urgent: bool, overdue: bool, reason: str | None) -> str:
    """403 כשהבקשה לא דחופה והזמן עוד לא עבר, 400 בלי סיבה. מחזירה את הסיבה הנקייה."""
    if not (urgent or overdue):
        forbid(NOT_ALLOWED)
    text = (reason or "").strip()
    if not text:
        bad(REASON_REQUIRED)
    return text


def record_and_notify(db: Session, user: User, *, entity_type: str, entity_id: int, action: str,
                      coordinators: list[User], what: str, reason: str, link: str | None,
                      ref_type: str | None = None, ref_id: int | None = None, approved: bool = True) -> None:
    """רישום בהיסטוריה (actor = בעלת התפקיד) והודעה מיידית לכל מרכזת שהבקשה חיכתה לה. בלי commit."""
    names = [c.full_name for c in coordinators]
    record(db, entity_type, entity_id, action, actor=user, approver=user, reason=reason,
           new={"on_behalf_of": names, "by_super_role": user.full_name})
    verb = "אישרה" if approved else "דחתה"
    for c in coordinators:
        if c.id == user.id:
            continue
        notify(db, c, "super_role_decision", f"{user.full_name} (תפקיד-על) {verb} במקומך: {what}",
               body=f"סיבה: {reason}", link=link, channels=("in_app", "email"), urgent=True,
               ref_type=ref_type, ref_id=ref_id)
