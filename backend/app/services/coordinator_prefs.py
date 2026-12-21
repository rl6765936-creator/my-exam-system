"""הגדרות אישיות של מרכזת (U2, #185; הצעת האפיון 18.12 §5).

כל מרכזת קובעת לעצמה, במסך "ההגדרות שלי" (`/coordinator/settings`):
- שעת הסיכום היומי לכל יום בשבוע (יום בלי שעה = ברירת המחדל הכללית `digest.send_time`).
- איך מאשרים בקשת השלמה: "בקשות במערכת" או "חובה להגיע אליה" (משמש את #153).
- צינתוק לפני השלמה: דלוק או כבוי (משמש את #159).
- מסר קבוע לתלמידות המקצוע (מוצג לתלמידות במסך הבית שלהן).
- פרטי המקצוע: כמה מבחנים יש ומה חשוב לה.
- אילו סוגי בקשות המזכירות רשאיות לאשר בשמה (R2, #241). ברירת מחדל: אף סוג. נקבע גם בכניסה הראשונה.
- הודעה כשמישהי אחרת משנה רשימת נבחנות או קבצים באירוע שלה (#260).

הוספת הגדרה: שורה אחת ב-`_DEFS` (מפתח, סוג, ברירת מחדל, תיאור, קבוצה). המסך בלקוח נבנה מהרשימה,
ולכן אין צורך לשנות אותו לסוג קיים. בלי מיגרציה: אין שורה בטבלה = ברירת המחדל.

שירותים אחרים קוראים רק דרך הפונקציות כאן (`get`, `approval_mode`, `voice_before_makeup`,
`student_message`, `digest_time`), ולא ישירות מהטבלה.
"""
from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from datetime import date, time
from typing import Any

from sqlalchemy.orm import Session

from ..clock import now
from ..models import CoordinatorPreference, Student, StudentMessageAck, StudentStatus, Subject, User
from ..security import has_role
from . import app_settings

# ימי השבוע בסדר הישראלי. בשבת אין סיכום (רק ביום לימודים, החלטה 145), ולכן אין לה שעה
WEEKDAYS: tuple[tuple[str, str], ...] = (
    ("sun", "ראשון"), ("mon", "שני"), ("tue", "שלישי"), ("wed", "רביעי"), ("thu", "חמישי"), ("fri", "שישי"),
)
# date.weekday(): שני = 0 ... ראשון = 6
_PY_WEEKDAY = {6: "sun", 0: "mon", 1: "tue", 2: "wed", 3: "thu", 4: "fri"}

APPROVAL_REQUESTS = "requests"  # בקשות במערכת: מאושר / לא מאושר / "תגשי אליי"
APPROVAL_IN_PERSON = "in_person"  # חובה להגיע אליה, עם אפשרות לקבוע פגישה דרך המערכת

# סוגי הבקשות שמזכירה יכולה לאשר בשם המרכזת (R2, #241): התנגשות / הזזת מבחן (כולל שרשרת החלפות),
# בקשת דחייה של תלמידה, זכאות להשלמה, שינוי או ביטול של יום השלמה
SECRETARY_CONFLICT = "conflict"
SECRETARY_POSTPONE = "postpone"
SECRETARY_ELIGIBILITY = "eligibility"
SECRETARY_MAKEUP_CHANGE = "makeup_change"
SECRETARY_KINDS: tuple[tuple[str, str], ...] = (
    (SECRETARY_CONFLICT, "אישור על התנגשות או הזזת מבחן (כולל שרשרת החלפות)"),
    (SECRETARY_POSTPONE, "בקשת דחייה של תלמידה"),
    (SECRETARY_ELIGIBILITY, "אישור זכאות להשלמה"),
    (SECRETARY_MAKEUP_CHANGE, "שינוי או ביטול של יום השלמה"),
)
SECRETARY_KEY = "secretary.approve_on_behalf"
ONBOARDING_KEY = "onboarding.done"


@dataclass(frozen=True)
class PrefDef:
    key: str
    default: Any  # None בסוג bool_system = לפי הגדרת המערכת (system_key)
    kind: str  # weekday_times / choice / multi / bool / text / int
    label: str
    group: str
    help: str = ""
    choices: tuple[tuple[str, str], ...] = field(default_factory=tuple)  # choice / multi
    max_length: int | None = None  # text
    minimum: int | None = None  # int
    maximum: int | None = None  # int
    system_key: str | None = None  # כשאין ערך אישי – ברירת המחדל מהגדרת מערכת (app_settings)
    hidden: bool = False  # סימון פנימי: נשמר כמו הגדרה, אבל לא מוצג במסך


_DEFS: list[PrefDef] = [
    PrefDef("digest.times", {}, "weekday_times", "שעת המייל היומי", "המייל היומי",
            help="לכל יום אפשר לקבוע שעה אחרת, לפי סוף יום העבודה שלך. יום בלי שעה – שעת ברירת המחדל.",
            system_key="digest.send_time"),
    PrefDef("makeups.approval_mode", APPROVAL_REQUESTS, "choice", "איך מאשרים בקשת השלמה", "השלמות",
            choices=((APPROVAL_REQUESTS, "בקשות במערכת"), (APPROVAL_IN_PERSON, "חובה להגיע אליי"))),
    PrefDef("makeups.voice_reminder", None, "bool", "צינתוק לפני מבחן השלמה", "השלמות",
            help="צינתוק לתלמידה לפני מבחן ההשלמה במקצוע שלך.", system_key="voice.enabled_by_default"),
    PrefDef(SECRETARY_KEY, [], "multi", "אילו בקשות המזכירות רשאיות לאשר בשמי", "המזכירות",
            help="המזכירה תראה ותאשר בשמך רק את הסוגים שסימנת. היא רק מאשרת, לא דוחה, וההיסטוריה תציין שאישרה בשמך. "
                 "בלי סימון – רק את מאשרת.", choices=SECRETARY_KINDS),
    PrefDef(ONBOARDING_KEY, False, "bool", "עברתי על ההגדרות בכניסה הראשונה", "פנימי", hidden=True),
    PrefDef("subject.student_message", "", "text", "מסר קבוע לתלמידות המקצוע", "המקצוע",
            help="מוצג לתלמידות המקצוע במסך הבית שלהן. ריק – לא מוצג כלום.", max_length=1000),
    PrefDef("subject.exam_count", None, "int", "כמה מבחנים יש במקצוע", "המקצוע", minimum=0, maximum=100),
    PrefDef("subject.notes", "", "text", "מה חשוב לי במקצוע", "המקצוע", max_length=2000),
    PrefDef("events.notify_list_and_files", True, "bool", "הודעה על שינוי רשימת נבחנות או קבצים", "האירועים שלי",
            help="כשמישהי אחרת משנה את הרשימה או את הקבצים באירוע שלך. על שינוי תאריך, ביטול, שרשרת ותיקון "
                 "פרטים תמיד נשלחת הודעה."),
]

REGISTRY: dict[str, PrefDef] = {d.key: d for d in _DEFS}

_TIME = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")


class PrefError(ValueError):
    """ערך לא תקין. ההודעה בעברית, ומוצגת למשתמשת."""


def is_coordinator(user: User) -> bool:
    return bool(user.active) and has_role(user, "coordinator")


# ---------------- קריאה ----------------

def _rows(db: Session, user_id: int) -> dict[str, Any]:
    return {r.key: r.value for r in db.query(CoordinatorPreference).filter_by(user_id=user_id).all()}


def _default(d: PrefDef, db: Session | None) -> Any:
    if d.kind == "bool" and d.default is None and d.system_key:
        return bool(app_settings.get(d.system_key, db))
    return d.default


def get(db: Session, user: User, key: str) -> Any:
    """הערך האפקטיבי של הגדרה אישית (הערך שלה, ואם אין – ברירת המחדל)."""
    d = REGISTRY.get(key)
    if d is None:
        raise KeyError(f"הגדרה אישית לא מוכרת: {key}")
    row = db.get(CoordinatorPreference, (user.id, key))
    return row.value if row is not None else _default(d, db)


def approval_mode(db: Session, coordinator: User) -> str:
    """איך המרכזת מאשרת בקשת השלמה: APPROVAL_REQUESTS או APPROVAL_IN_PERSON (לשימוש #153)."""
    return str(get(db, coordinator, "makeups.approval_mode"))


def voice_before_makeup(db: Session, coordinator: User) -> bool:
    """האם לשלוח צינתוק לפני מבחן השלמה במקצוע של המרכזת (לשימוש #159).
    בלי בחירה אישית – לפי `voice.enabled_by_default` (דלוק)."""
    return bool(get(db, coordinator, "makeups.voice_reminder"))


def student_message(db: Session, coordinator: User) -> str:
    return str(get(db, coordinator, "subject.student_message") or "").strip()


def notify_list_and_files(db: Session, user: User) -> bool:
    """האם להודיע לה כשאחרת משנה רשימת נבחנות או קבצים באירוע שלה (החלטה 1581). ברירת המחדל: כן."""
    return bool(get(db, user, "events.notify_list_and_files"))


def digest_time(db: Session, user: User, day: date) -> time:
    """שעת הסיכום היומי של המרכזת ביום מסוים: השעה שקבעה לאותו יום בשבוע, ואם לא – `digest.send_time`."""
    key = _PY_WEEKDAY.get(day.weekday())
    times = get(db, user, "digest.times") or {}
    value = times.get(key) if key else None
    h, m = (int(x) for x in (value or app_settings.get("digest.send_time", db)).split(":"))
    return time(h, m)


def text_hash(message: str) -> str:
    return hashlib.sha256(message.encode("utf-8")).hexdigest()


def messages_for_student(db: Session, student: Student) -> list[dict]:
    """המסרים הקבועים של מרכזות המקצועות של התלמידה: מקצועות ההתמחויות שלה, ומקצועות כיתות האם
    (בלי התמחות). מרכזת עם כמה מקצועות – מסר אחד, עם שמות המקצועות.

    `seen` (V5): התלמידה סימנה "ראיתי" על הנוסח הנוכחי. נוסח ששונה – שוב לא נקרא."""
    if student.status == StudentStatus.graduate:
        return []
    spec_ids = [s.id for s in student.specializations]
    q = db.query(Subject).filter(Subject.coordinator_id.isnot(None))
    subjects = [s for s in q.order_by(Subject.name).all()
                if s.specialization_id is None or s.specialization_id in spec_ids]
    by_coord: dict[int, list[str]] = {}
    for s in subjects:
        assert s.coordinator_id is not None
        by_coord.setdefault(s.coordinator_id, []).append(s.name)
    acks = {a.coordinator_id: a.text_hash for a in
            db.query(StudentMessageAck).filter(StudentMessageAck.student_id == student.id)}
    out = []
    for uid, names in by_coord.items():
        u = db.get(User, uid)
        if u is None or not is_coordinator(u):
            continue
        msg = student_message(db, u)
        if msg:
            out.append({"coordinator_id": uid, "coordinator": u.full_name, "subjects": names, "message": msg,
                        "seen": acks.get(uid) == text_hash(msg)})
    return out


def mark_seen(db: Session, student: Student, coordinator_id: int) -> dict | None:
    """"ראיתי" על ההודעה של מרכזת (אידמפוטנטי). None = אין לתלמידה הודעה כזו. בלי commit."""
    item = next((m for m in messages_for_student(db, student) if m["coordinator_id"] == coordinator_id), None)
    if item is None:
        return None
    ack = db.get(StudentMessageAck, (student.id, coordinator_id))
    h = text_hash(item["message"])
    if ack is None:
        db.add(StudentMessageAck(student_id=student.id, coordinator_id=coordinator_id, text_hash=h))
    elif ack.text_hash != h:
        ack.text_hash = h
        ack.created_at = now()
    return {**item, "seen": True}


def values_for(db: Session, user_ids: set[int], key: str) -> dict[int, Any]:
    """הערך האפקטיבי של הגדרה אחת לכמה משתמשות, בשאילתה אחת (FIX75, החלטה 1470). כמו get לכל אחת."""
    d = REGISTRY[key]
    rows = {r.user_id: r.value for r in db.query(CoordinatorPreference).filter(
        CoordinatorPreference.key == key, CoordinatorPreference.user_id.in_(user_ids))} if user_ids else {}
    default = _default(d, db) if len(rows) < len(user_ids) else None
    return {uid: rows[uid] if uid in rows else default for uid in user_ids}


def secretary_allowed_map(db: Session, coordinator_ids: set[int], kind: str) -> dict[int, bool]:
    """secretary_allowed לכמה מרכזות יחד, לרשימות (FIX75)."""
    return {uid: kind in (v or []) for uid, v in values_for(db, coordinator_ids, SECRETARY_KEY).items()}


def secretary_allowed(db: Session, coordinator: User, kind: str) -> bool:
    """האם המרכזת התירה למזכירות לאשר בשמה בקשות מהסוג הזה (ברירת מחדל: לא). לשימוש הרשאות האישור."""
    return kind in (get(db, coordinator, SECRETARY_KEY) or [])


def setup_needed(db: Session, user: User) -> bool:
    """כניסה ראשונה: מרכזת שעוד לא עברה על ההגדרות שלה (פעם אחת בחיי החשבון, ט62)."""
    return is_coordinator(user) and not get(db, user, ONBOARDING_KEY)


def complete_setup(db: Session, user: User, values: dict[str, Any]) -> list[str]:
    """שומרת את הבחירות מהכניסה הראשונה, וסוגרת את המסך. ה-commit באחריות הקוראת."""
    changed = set_values(db, user, {**values, ONBOARDING_KEY: True}, actor=user)
    return [k for k in changed if k != ONBOARDING_KEY]


def listing(db: Session, user: User) -> list[dict]:
    """כל ההגדרות האישיות של המרכזת, למסך "ההגדרות שלי"."""
    rows = _rows(db, user.id)
    out = []
    for k, d in REGISTRY.items():
        if d.hidden:
            continue
        item: dict[str, Any] = {
            "key": k, "label": d.label, "group": d.group, "help": d.help, "kind": d.kind,
            "value": rows[k] if k in rows else _default(d, db), "default": _default(d, db),
            "choices": [{"value": c, "label": lbl} for c, lbl in d.choices],
            "max_length": d.max_length, "min": d.minimum, "max": d.maximum,
        }
        if d.kind == "weekday_times":
            item["weekdays"] = [{"value": c, "label": lbl} for c, lbl in WEEKDAYS]
            item["default"] = app_settings.get(d.system_key or "digest.send_time", db)
        out.append(item)
    return out


# ---------------- כתיבה ----------------

def validate(key: str, value: Any) -> Any:
    """בודקת ומנרמלת ערך לפי סוג ההגדרה. זורקת PrefError עם הודעה בעברית."""
    d = REGISTRY.get(key)
    if d is None:
        raise PrefError(f"הגדרה אישית לא מוכרת: {key}")
    if d.kind == "weekday_times":
        if not isinstance(value, dict):
            raise PrefError("צריך שעה לכל יום")
        days = {c for c, _ in WEEKDAYS}
        out = {}
        for day, t in value.items():
            if day not in days:
                raise PrefError("יום לא מוכר")
            if t in (None, ""):
                continue  # יום בלי שעה = ברירת המחדל
            if not isinstance(t, str) or not _TIME.match(t):
                raise PrefError("שעה בפורמט HH:MM, למשל 14:30")
            out[day] = t
        return {c: out[c] for c, _ in WEEKDAYS if c in out}
    if d.kind == "choice":
        if value not in [c for c, _ in d.choices]:
            raise PrefError("ערך לא מהרשימה")
        return value
    if d.kind == "multi":
        allowed = [c for c, _ in d.choices]
        if not isinstance(value, list) or any(not isinstance(x, str) or x not in allowed for x in value):
            raise PrefError("ערך לא מהרשימה")
        return [c for c in allowed if c in value]  # בלי כפילויות, בסדר הקבוע
    if d.kind == "bool":
        if not isinstance(value, bool):
            raise PrefError("צריך להיות דלוק או כבוי")
        return value
    if d.kind == "text":
        if value is None:
            return ""
        if not isinstance(value, str):
            raise PrefError("צריך להיות טקסט")
        value = value.strip()
        if d.max_length is not None and len(value) > d.max_length:
            raise PrefError(f"עד {d.max_length} תווים")
        return value
    if d.kind == "int":
        if value is None or value == "":
            return None
        if isinstance(value, bool) or not isinstance(value, int):
            raise PrefError("צריך להיות מספר שלם")
        if d.minimum is not None and value < d.minimum:
            raise PrefError(f"הערך המינימלי הוא {d.minimum}")
        if d.maximum is not None and value > d.maximum:
            raise PrefError(f"הערך המרבי הוא {d.maximum}")
        return value
    raise PrefError("סוג הגדרה לא מוכר")  # pragma: no cover


def set_values(db: Session, user: User, values: dict[str, Any], actor: User) -> list[str]:
    """שומרת כמה הגדרות אישיות של `user` (בודקת את כולן קודם). כל שינוי נרשם בהיסטוריה של המשתמשת.
    מחזירה את המפתחות שהשתנו. ה-commit באחריות הקוראת."""
    from .history import record

    clean = {k: validate(k, v) for k, v in values.items()}
    rows = {r.key: r for r in db.query(CoordinatorPreference).filter_by(user_id=user.id).all()}
    changed = []
    for k, v in clean.items():
        row = rows.get(k)
        old = row.value if row is not None else _default(REGISTRY[k], db)
        if row is not None and row.value == v:
            continue
        if row is None:
            if old == v:
                continue  # לא נשמרת שורה לערך שזהה לברירת המחדל, כדי ששינוי בברירת המחדל יחול עליה
            row = CoordinatorPreference(user_id=user.id, key=k)
            db.add(row)
        row.value = v
        row.updated_by_id = actor.id
        row.updated_at = now()
        record(db, "user", user.id, f"שינוי הגדרה אישית: {REGISTRY[k].label}"[:100], actor=actor,
               old={"key": k, "value": old}, new={"key": k, "value": v})
        changed.append(k)
    db.flush()
    return changed
