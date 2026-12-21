"""תצוגה קריאה של רשומת היסטוריה (088, עסקי §8.6): כל שדה בעברית, עם ערך קודם וחדש מעוצבים.

changes(db, h) -> [{"field", "label", "old", "new"}]: שם השדה המקורי (באנגלית, ללקוח), תווית בעברית, והערכים
כטקסט קריא – תאריך "יום שני, 4.1.2027", שעה "09:00", מזהי משתמשת / מקצוע / קבוצה / תלמידה כשם, סוגים וסטטוסים
בעברית, ריק "—". שדה שאין לו תווית מוצג תחת "פרט" (החלטה 531). מוסיפים תווית חדשה ל-LABELS.
"""
from __future__ import annotations

import re
from datetime import date, time

from sqlalchemy.orm import Session

from ..models import History, HomeClass, Specialization, Student, Subject, User
from .history import changed_fields
from .util import (
    ATT_LABEL, DEBT_STATUS_LABEL, EVENT_STATUS_LABEL, EVENT_TYPE_LABEL, MR_STATUS_LABEL, PERM_LABEL,
    POSTPONE_STATUS_LABEL, REQ_KIND_LABEL, REQ_STATUS_LABEL, ROLE_LABEL, SLOT_STATUS_LABEL, fmt_date,
)

LABELS: dict[str, str] = {
    # אירוע (טופס §9.1 ותיקון פרטים §5.1.5)
    "type": "סוג", "title": "שם", "subject_id": "מקצוע", "group_type": "סוג קבוצה", "group_id": "קבוצה",
    "date": "תאריך", "time": "שעה", "prep_start": "תחילת תקופת הכנה", "duration_minutes": "משך",
    "teacher_name": "מורה", "description": "תיאור", "internal_notes": "הערות פנימיות", "fixed": "קבוע",
    "blocked_before": "ימים חסומים לפני", "blocked_after": "ימים חסומים אחרי", "postponable": "ניתן לדחייה",
    "max_postpone_days": "מקסימום ימי דחייה", "allow_advance": "מותר להקדים", "owner_id": "מרכזת",
    "typed_by_id": "הוקלד על ידי", "source": "מקור", "status": "סטטוס", "file": "קובץ",
    # רשימת נבחנות
    "added": "נוספו", "removed": "הוסרו", "pending": "ממתינות לאישור", "add": "הוספה",
    # נוכחות ותוצאות (A1)
    "student": "תלמידה", "not_entered": "טרם הוזן",
    # סנכרון אוטומטי (E7): שם החג או החופשה
    "name": "שם",
    # תלמידה ומשתמשת (FIX49)
    "first_name": "שם פרטי", "last_name": "שם משפחה", "full_name": "שם מלא", "national_id": "ת\"ז",
    "graduation_year": "שנת סיום", "stop_reminders": "הפסקת תזכורות", "home_class_id": "כיתת אם",
    "specializations": "התמחויות",
    # ייבוא הלוח (E8)
    "import_id": "מספר ייבוא",
    # מועד השלמה
    "subjects": "מקצועות", "exams": "מבחנים",
    # כללי
    "student_id": "תלמידה", "coordinator_id": "מרכזת", "approver_id": "מאשרת", "substitute": "מחליפה", "until": "עד", "reason": "סיבה",
    "request_id": "בקשה", "target_id": "שיוך", "row_no": "שורה", "key": "הגדרה", "value": "ערך", "roles": "תפקידים",
    "perms": "הרשאות", "phone": "טלפון", "email": "מייל", "days": "ימים", "absent": "נעדרו", "failed": "לא עברו",
}
OTHER_LABEL = "פרט"
EMPTY = "—"

GROUP_TYPE_LABEL = {"specialization": "התמחות", "home_class": "כיתת אם", "institution": "כל המוסד"}
SOURCE_LABEL = {"manual": "ידני", "import": "ייבוא"}
USER_FIELDS = {"owner_id", "typed_by_id", "coordinator_id", "approver_id"}
STUDENT_LIST_FIELDS = {"added", "removed", "pending", "add"}
STATUS_LABELS = {
    "event": EVENT_STATUS_LABEL, "approval": REQ_STATUS_LABEL, "postpone": POSTPONE_STATUS_LABEL,
    "debt": DEBT_STATUS_LABEL, "makeup_request": MR_STATUS_LABEL, "slot": SLOT_STATUS_LABEL,
}
_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_TIME = re.compile(r"^\d{2}:\d{2}(:\d{2})?$")
_KIND = re.compile(r"\((%s)\)" % "|".join(REQ_KIND_LABEL))


def action(h: History) -> str:
    """שם הפעולה להצגה. סוג הבקשה נשמר ברשומה באנגלית ("נשלחה בקשת אישור (create)") ומוצג בעברית, גם ברשומות ישנות."""
    return _KIND.sub(lambda m: f"({REQ_KIND_LABEL[m[1]]})", h.action)


def _status(entity_type: str, v: str) -> str:
    return STATUS_LABELS.get(entity_type, {}).get(v) or ATT_LABEL.get(v) or EVENT_STATUS_LABEL.get(v) or v


def _scalar(db: Session, entity_type: str, field: str, v, ctx: dict) -> str:
    if v is None or v == "" or v == []:
        return EMPTY
    if isinstance(v, bool):
        return "כן" if v else "לא"
    if field in USER_FIELDS:
        u = db.get(User, v)
        return u.full_name if u else str(v)
    if field == "subject_id":
        s = db.get(Subject, v)
        return s.name if s else str(v)
    if field == "student_id":
        st = db.get(Student, v)
        return st.full_name if st else str(v)
    if field == "home_class_id":
        hc = db.get(HomeClass, v)
        return hc.name if hc else str(v)
    if field == "specializations" and isinstance(v, int):
        sp = db.get(Specialization, v)
        return sp.name if sp else str(v)
    if field == "roles" and isinstance(v, str):
        return ROLE_LABEL.get(v, v)
    if field == "perms" and isinstance(v, str):
        return PERM_LABEL.get(v, v)
    if field == "group_id" and ctx.get("group_type"):
        from .groups import group_name
        try:
            return group_name(db, ctx["group_type"], v)
        except ValueError:
            return str(v)
    if field in STUDENT_LIST_FIELDS and isinstance(v, list):
        names = []
        for sid in v:
            st = db.get(Student, sid) if isinstance(sid, int) else None
            names.append(st.full_name if st else str(sid))
        return ", ".join(names) or EMPTY
    if isinstance(v, list):
        return ", ".join(_scalar(db, entity_type, field, x, ctx) for x in v) or EMPTY
    if isinstance(v, dict):
        return " · ".join(f"{LABELS.get(k, k)}: {_scalar(db, entity_type, k, x, v)}" for k, x in v.items())
    if field == "type":
        return EVENT_TYPE_LABEL.get(v, v)
    if field == "group_type":
        return GROUP_TYPE_LABEL.get(v, v)
    if field == "source":
        return SOURCE_LABEL.get(v, v)
    if field == "status":
        return _status(entity_type, str(v))
    if field == "duration_minutes":
        return f"{v} דקות"
    # טקסט חופשי (שם, תיאור, הערות) יכול להיראות כמו תאריך או שעה בלי להיות תקין, למשל "2027-02-30" או "99:99".
    # במקרה כזה מציגים אותו כמו שהוא, כדי ששורה אחת לא תפיל את כל מסך ההיסטוריה.
    if isinstance(v, str) and _DATE.match(v):
        try:
            return fmt_date(date.fromisoformat(v))
        except ValueError:
            return v
    if isinstance(v, str) and _TIME.match(v):
        try:
            return time.fromisoformat(v).strftime("%H:%M")
        except ValueError:
            return v
    return str(v)


def _membership(pairs: list) -> dict:
    """רשומת "שינוי שיוך" ישנה נשמרה כרשימת זוגות [["home_class", 1], ["specialization", 5]] (החלטה 1182)."""
    return {"home_class_id": next((i for t, i in pairs if t == "home_class"), None),
            "specializations": [i for t, i in pairs if t == "specialization"]}


def changes(db: Session, h: History) -> list[dict]:
    """השדות של רשומה, בסדר: קודם השדות של הערך הקודם, אחר כך שדות חדשים בלבד."""
    old, new = h.old_value, h.new_value
    if h.entity_type == "student" and isinstance(old, list) and isinstance(new, list):
        old, new = changed_fields(_membership(old), _membership(new))
    if old is not None and not isinstance(old, dict) or new is not None and not isinstance(new, dict):
        old, new = {"value": old}, {"value": new}
    old, new = old or {}, new or {}
    keys = list(old) + [k for k in new if k not in old]
    if "student_id" in keys and "student" in keys:
        keys.remove("student")  # אותה תלמידה, כבר מוצגת בשמה לפי student_id
    return [{"field": k, "label": LABELS.get(k, OTHER_LABEL),
             "old": _scalar(db, h.entity_type, k, old[k], old) if k in old else None,
             "new": _scalar(db, h.entity_type, k, new[k], new) if k in new else None} for k in keys]
