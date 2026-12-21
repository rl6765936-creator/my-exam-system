"""היסטוריית שינויים משותפת (משימה 006; עסקי §8.6, אפיון טכנולוגי §4.7, UML §13).

פונקציית רישום אחת לכל המערכת:

    record(db, "event", event.id, "שינוי תאריך", actor=coordinator, typed_by=secretary,
           old={"date": ...}, new={"date": ...}, reason="...", approver=...)

- על מה: entity_type (מתוך ENTITY_TYPES) ו-entity_id. ישות בלי מזהה (לוח המוסד, הגדרה) – 0.
- actor – בשם מי נעשה השינוי (למשל המרכזת). typed_by – מי הקלידה בפועל (למשל המזכירה);
  כשלא נמסר, זו actor. approver – מי אישרה. actor=None – פעולה של המערכת (משימה מתוזמנת).
- old / new – ערך קודם וחדש. תאריכים ו-Enum מומרים לטקסט.
- record לא עושה commit: הרשומה נכתבת באותה טרנזקציה של השינוי עצמו, ונעלמת איתו אם הוא בוטל.

קריאה: entries(db, entity_type, entity_id) לפי סדר זמן, ו-can_view(db, user, ...) לבדיקת הרשאה.
"""
from __future__ import annotations

from sqlalchemy.orm import Session

from ..models import History, Role, User

# סוגי הישויות שנרשמות בהיסטוריה. סוג חדש מוסיפים כאן, וגם ב-can_view אם מרכזות צריכות לראות אותו.
ENTITY_TYPES: dict[str, str] = {
    "event": "אירוע",
    "approval": "בקשת אישור",
    "postpone": "בקשת דחייה",
    "debt": "חובת השלמה",
    "makeup_request": "בקשת השלמה",
    "slot": "מועד השלמה",
    "call": "צינתוק",
    "student": "תלמידה",
    "subject": "מקצוע",
    "specialization": "התמחות",
    "home_class": "כיתת אם",
    "user": "משתמשת",
    "calendar": "לוח המוסד",
    "setting": "הגדרת מערכת",
    "import": "ייבוא",
    "class_message": "הודעה לכיתה",  # U10 (#449)
}


def _jsonable(v):
    if v is None:
        return None
    if isinstance(v, dict):
        return {k: _jsonable(x) for k, x in v.items()}
    if isinstance(v, (list, tuple, set)):
        return [_jsonable(x) for x in v]
    if hasattr(v, "isoformat"):
        return v.isoformat()
    if hasattr(v, "value"):
        return v.value
    return v


def changed_fields(old: dict, new: dict) -> tuple[dict, dict]:
    """רק השדות שהשתנו, כ-(old, new) ל-record (החלטה 1180). None וטקסט ריק נחשבים אותו ערך. אין שינוי – ({}, {})."""
    def blank(v):
        return None if v == "" else v

    keys = [k for k in new if blank(old.get(k)) != blank(new[k])]
    return {k: old.get(k) for k in keys}, {k: new[k] for k in keys}


def record(db: Session, entity_type: str, entity_id: int, action: str, *, actor: User | None = None,
           typed_by: User | None = None, old=None, new=None, reason: str | None = None,
           approver: User | None = None) -> History:
    """רושמת שינוי אחד. ראו את התיעוד בראש הקובץ."""
    if entity_type not in ENTITY_TYPES:
        raise ValueError(f"סוג ישות לא מוכר בהיסטוריה: {entity_type!r}")
    typed = typed_by or actor
    h = History(
        entity_type=entity_type, entity_id=entity_id, action=action[:100],
        actor_id=actor.id if actor else None,
        typed_by_id=typed.id if typed else None,
        approver_id=approver.id if approver else None,
        old_value=_jsonable(old), new_value=_jsonable(new), reason=reason,
    )
    db.add(h)
    return h


def entries(db: Session, entity_type: str, entity_id: int) -> list[History]:
    """כל הרשומות של ישות, מהישנה לחדשה. בזמן זהה – לפי סדר הרישום."""
    return (db.query(History)
            .filter(History.entity_type == entity_type, History.entity_id == entity_id)
            .order_by(History.created_at, History.id).all())


# ---------------- הרשאות קריאה ----------------

def can_view(db: Session, user: User, entity_type: str, entity_id: int) -> bool:
    """מי רואה את ההיסטוריה של ישות.

    - מזכירה: לפי ההגדרה history.secretary_view (⏳ שאלה 9). ברירת המחדל "all" – הכול.
    - תפקיד-על: הכול (ט32).
    - מרכזת: רק מה שבתחום האחריות שלה, כולל מה שהיא מטפלת בו כמחליפה (BR-20). מועדי השלמה – כולן.
    - תלמידה: לא.
    """
    from ..models import ApprovalRequest, VoiceCall, Debt, Event, MakeupRequest, PostponeRequest
    from ..security import acting_ids, can_manage_event, has_role, is_secretary
    from . import app_settings
    from .makeup import subject_coordinator

    if is_secretary(user):
        return app_settings.get("history.secretary_view", db) == "all"
    if has_role(user, Role.super_role):
        return True
    if not has_role(user, Role.coordinator):
        return False

    mine = acting_ids(db, user)

    def debt_is_mine(debt: Debt | None) -> bool:
        if debt is None:
            return False
        coord = subject_coordinator(db, debt)
        return coord is not None and coord.id in mine

    if entity_type == "event":
        e = db.get(Event, entity_id)
        return e is not None and can_manage_event(db, user, e)
    if entity_type == "approval":
        r = db.get(ApprovalRequest, entity_id)
        if r is None:
            return False
        return (r.requester_id in mine or any(d.approver_id in mine or d.acting_id in mine for d in r.decisions)
                or can_manage_event(db, user, r.event))
    if entity_type == "postpone":
        r = db.get(PostponeRequest, entity_id)
        return r is not None and can_manage_event(db, user, r.event)
    if entity_type == "debt":
        return debt_is_mine(db.get(Debt, entity_id))
    if entity_type == "makeup_request":
        mr = db.get(MakeupRequest, entity_id)
        return mr is not None and debt_is_mine(mr.debt)
    if entity_type == "call":
        c = db.get(VoiceCall, entity_id)
        return c is not None and any(debt_is_mine(it.debt_of) for it in c.items)
    if entity_type == "class_message":
        from ..models import ClassMessage
        m = db.get(ClassMessage, entity_id)
        return m is not None and m.sender_id in mine  # מרכזת – רק ההודעות ששלחה (U10)
    if entity_type == "slot":
        return True  # מועדי השלמה משותפים לכל המרכזות (עסקי §7.1.1)
    return False


def handled_by_name(db: Session, user_id: int | None, entity_type: str, entity_id: int) -> str | None:
    """שם מי שטיפלה בבקשה, ל"כבר טופל על ידי X" (FIX70, החלטה 1421). user_id – מי שנרשמה כמחליטה בבקשה עצמה.
    אם מזכירה הקלידה את ההחלטה בשמה (הרשומה האחרונה של הישות בשם user_id): "<המזכירה> בשם <המרכזת>"."""
    u = db.get(User, user_id) if user_id else None
    if u is None:
        return None
    h = (db.query(History).filter(History.entity_type == entity_type, History.entity_id == entity_id,
                                  History.actor_id == u.id).order_by(History.id.desc()).first())
    typed = db.get(User, h.typed_by_id) if h is not None and h.typed_by_id not in (None, u.id) else None
    return f"{typed.full_name} בשם {u.full_name}" if typed else u.full_name


def already_handled(name: str | None, status_label: str | None = None) -> str:
    """הודעה על בקשה שכבר טופלה: "הבקשה כבר טופלה על ידי X (אושרה)". בלי שם (פגה, בוטלה אוטומטית) – בלי "על ידי"."""
    suffix = f" ({status_label})" if status_label else ""
    return f"הבקשה כבר טופלה על ידי {name}{suffix}" if name else f"הבקשה כבר טופלה{suffix}"
