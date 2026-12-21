"""אישור של מזכירה בשם מרכזת (R2, #241; ט60, ט61).

מרכזת מתירה בהגדרות שלה (`coordinator_prefs.SECRETARY_KEY`) אילו סוגי בקשות המזכירות רשאיות לאשר בשמה.
כאן הבדיקה והרישום של שלושת הסוגים שאינם בקשת אישור על התנגשות (בקשת דחייה, זכאות להשלמה, שינוי או ביטול
של יום השלמה). בקשת אישור על התנגשות נבדקת ב-`approvals.secretary_may_approve`.

כללים: המזכירה רק מאשרת (דחייה – רק המרכזת). בהיסטוריה `actor` = המרכזת שבשמה, `typed_by` ו-`approver` = המזכירה.
המרכזת מקבלת הודעה. תפקיד-על לבדו לא מושפע (services/super_role).
"""
from __future__ import annotations

from sqlalchemy.orm import Session

from ..models import User
from ..security import NOT_ASSIGNED, forbid, has_role, is_secretary, secretary_serves
from .coordinator_prefs import secretary_allowed
from .history import record
from .notify import notify

ACTION = "אושר על ידי המזכירות בשם המרכזת"


def acts_as_secretary(user: User) -> bool:
    """מזכירה שפועלת כמזכירה (מרכזת שהיא גם מזכירה פועלת כמרכזת)."""
    return is_secretary(user) and not has_role(user, "coordinator")


def check(db: Session, secretary: User, coordinator: User | None, kind: str, *, approve: bool) -> None:
    """403 אם המזכירה דוחה, אם המרכזת לא שויכה אליה (U5), או שהמרכזת לא התירה את הסוג הזה.
    `coordinator` – המרכזת שהבקשה שלה (בלי מחליפה)."""
    if not approve:
        forbid("המזכירות יכולות רק לאשר בשם מרכזת. דחייה – רק המרכזת")
    if coordinator is not None and not secretary_serves(db, secretary, coordinator.id):
        forbid(NOT_ASSIGNED)  # U5 (#412): רק בשם מרכזת ששויכה אליה
    if coordinator is None or not secretary_allowed(db, coordinator, kind):
        forbid("המרכזת לא התירה למזכירות לאשר בשמה בקשה כזו")


def finish(db: Session, secretary: User, coordinator: User, entity_type: str, entity_id: int, title: str,
           link: str | None) -> None:
    """רושמת בהיסטוריה של הבקשה "אושר על ידי המזכירות בשם המרכזת" ושולחת הודעה למרכזת. בלי commit."""
    record(db, entity_type, entity_id, ACTION, actor=coordinator, typed_by=secretary, approver=secretary,
           new={"on_behalf_of": coordinator.full_name, "by_secretary": secretary.full_name})
    notify(db, coordinator, "approval_by_secretary", f"{secretary.full_name} אישרה בשמך: {title}",
           body="בהתאם להגדרה שלך, המזכירות רשאיות לאשר בשמך בקשות כאלה", link=link,
           ref_type=entity_type, ref_id=entity_id)
