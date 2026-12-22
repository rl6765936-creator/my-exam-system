"""עוזרת חכמה לצוות (אפיון §8.9, החלטה 1740).

המשתמשת כותבת משפט חופשי. ל-AI (services/ai.py) נשלחים רק: המשפט (ת"ז ומספרים ארוכים מוחלפים בסימן, ראו
`mask_numbers`), תאריך היום, ורשימת הפעולות והדפים שמותרים לה. שום מידע מהמערכת לא נשלח. ה-AI מחזיר פעולה ושדות
כמו שנאמרו, וכאן בשרת הם מותאמים לנתונים אמיתיים (מקצוע, קבוצה, מורה, תלמידה) דרך החיפוש של `quick_search`.
מה שלא נמצא או לא ודאי – נשאר ריק, ונכנס ל-missing.

העוזרת רק ממלאת ומעבירה: היא לא שומרת ולא משנה כלום. כל שמירה נעשית בטופס, בלחיצה של המשתמשת, עם כל הבדיקות הרגילות.
"""
from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from typing import Any

from sqlalchemy import func
from sqlalchemy.orm import Session

from ..clock import today
from ..config import settings
from ..models import Event, EventType, GroupType, Role, Subject, User
from ..security import STAFF, WORKERS, allowed_groups, has_role, is_secretary, served_coordinator_ids, serves_all
from . import ai
from .importer import student_by_nid
from .quick_search import _groups, _match, _student_link, _students, normalize
from .util import EVENT_TYPE_LABEL

MAX_TEXT = 200  # אורך מקסימלי למשפט (גם בתיבה בלקוח). ארוך יותר – 400
MAX_DESCRIPTION = 500
MAX_DURATION_HOURS = 12

COORD = (Role.coordinator,)
SEC = (Role.secretary,)
ADMIN = (Role.super_role,)

# הדפים שהעוזרת יכולה לפתוח: נתיב ← (שם ותיאור קצר, מי רשאית). אותם תפקידים כמו ROUTE_ROLES בלקוח
# (frontend/src/access.tsx); הבדיקה tests/test_assistant.py::test_pages_match_route_roles משווה ביניהם.
PAGES: dict[str, tuple[str, tuple[Role, ...]]] = {
    "/home": ("מסך הבית של המרכזת: בקשות שממתינות לה", COORD),
    "/board": ("הלוח המרכזי: כל המבחנים והאירועים", STAFF),
    "/events/new": ("אירוע חדש", WORKERS),
    "/coordinator/events": ("האירועים שלי: אירועים, נוכחות ורשימות", COORD),
    "/coordinator/debts": ("חובות השלמה במקצועות שלי", COORD),
    "/coordinator/eligibility": ("בקשות השלמה: אישור זכאות", COORD),
    "/coordinator/makeup-lookup": ("בקשות השלמה של תלמידה לפי ת\"ז", COORD),
    "/coordinator/calls": ("צינתוקים", COORD),
    "/coordinator/settings": ("ההגדרות שלי", COORD),
    "/postpone": ("בקשות דחייה: אישור ודחייה", WORKERS),
    "/approvals": ("בקשות אישור על התנגשות", WORKERS),
    "/import-clashes": ("התנגשויות מהלוח המיובא", WORKERS),
    "/makeup-sessions": ("מועדי השלמה", STAFF),
    "/debts": ("כל החובות", STAFF),
    "/reports/old-debts": ("חובות ותיקות", STAFF),
    "/quiz-records": ("בחנים וצפייה", STAFF),
    "/settings": ("הגדרות", STAFF),
    "/secretary/today": ("מה מחכה לי היום (מזכירות)", SEC),
    "/secretary/on-behalf": ("אישורים בשם מרכזת", SEC),
    "/secretary/calls": ("צינתוקים (מזכירות)", SEC),
    "/secretary/imports": ("ייבוא קבצים", SEC),
    "/secretary/queue": ("תור שורות ייבוא", SEC),
    "/secretary/students": ("תלמידות ושיוכים", SEC),
    "/secretary/student-passwords": ("סיסמאות זמניות לכיתות", SEC),
    "/secretary/graduates": ("בוגרות", SEC),
    "/secretary/calendar": ("לוח שנה מוסדי: חגים וחופשות", SEC),
    "/super/requests": ("החלטה במקום מרכזת", ADMIN),
    "/admin": ("משתמשות ומקצועות", ADMIN),
    "/admin/settings": ("הגדרות מערכת", ADMIN),
    "/admin/staff-import": ("ייבוא צוות מאקסל", ADMIN),
}

# הפעולות: שם ← תיאור (בשביל ה-AI). מי רשאית – ב-allowed_actions
ACTIONS: dict[str, str] = {
    "create_event": "יצירת אירוע חדש (מבחן, הגשה, פרויקט, טיול, פעילות): פותח טופס אירוע ממולא",
    "find_student": "חיפוש תלמידה לפי שם: פותח את מסך התלמידות עם החיפוש",
    "check_debts": "בדיקת חובות או בקשות השלמה של תלמידה (לפי ת\"ז או שם)",
    "navigate": "מעבר לאחד הדפים ברשימה",
}

# מה אפשר לבקש – להודעה כשהבקשה לא מתאימה לאף פעולה (או כשהמשפט ריק)
CAN_DO: dict[str, str] = {
    "create_event": "לפתוח טופס אירוע ממולא",
    "find_student": "לחפש תלמידה",
    "check_debts": "לבדוק חובות השלמה",
    "navigate": "לעבור לדפים במערכת",
}
NOT_UNDERSTOOD = "לא הבנתי מה לעשות. אפשר לכתוב, למשל: לקבוע מבחן בתנ\"ך ביום שלישי בעשר."

# שמות השדות לשורת הסיכום (filled / missing)
LABELS = {
    "type": "סוג", "subject": "מקצוע", "title": "שם", "group": "קבוצה", "date": "תאריך", "time": "שעה",
    "duration": "משך", "teacher": "מורה", "description": "תיאור", "coordinator": "מרכזת", "student": "תלמידה",
    "page": "דף",
}

WEEKDAYS = ["שני", "שלישי", "רביעי", "חמישי", "שישי", "שבת", "ראשון"]  # date.weekday(): 0 = שני
SUBJECT_TYPES = {EventType.internal_exam, EventType.external_exam, EventType.submission, EventType.project}

# רצף ספרות, ואפשר מקף או רווח בודדים ביניהן (123-456-789, 123 456 789). מסתירים כשיש בו 5 ספרות ומעלה.
# תאריך לא מוסתר (ה-AI צריך אותו): 21-12-2026, 21 12 26, 2026-12-21. הוא נבדק ראשון, כדי ש"21-12-2026 10 30"
# לא ייבלע כמספר אחד.
_SEP = r"[-–־ ]"
_LONG_NUMBER = re.compile(
    rf"(?<!\d)(?P<date>(?P<y1>\d{{4}})-(?P<m1>\d{{1,2}})-(?P<d1>\d{{1,2}})"
    rf"|(?P<d2>\d{{1,2}}){_SEP}(?P<m2>\d{{1,2}}){_SEP}(?:\d{{4}}|\d{{2}}))(?!\d)"
    r"|\d(?:(?: ?[-–־] ?| )?\d)+")
MIN_MASKED_DIGITS = 5
_PLACEHOLDER = re.compile(r"\[מספר(\d+)\]")
_TIME = re.compile(r"^([01]?\d|2[0-3]):([0-5]\d)$")


class AssistantUnavailable(Exception):
    """שירות ה-AI לא זמין. הנתב מחזיר 503 עם "העוזרת לא זמינה כרגע"."""


def enabled() -> bool:
    """האם להציג את העוזרת (שדה assistant_enabled ב-/health). ב-staging/production עם ספק הדמה – לא:
    הוא מזהה רק כמה מילים קבועות, ומתאים לפיתוח ולבדיקות בלבד. בפיתוח מקומי – תמיד."""
    return not (settings.is_deployed and settings.ai_backend == "dummy")


# ---------- מה מותר למשתמשת ----------

def allowed_pages(user: User) -> dict[str, str]:
    return {p: title for p, (title, roles) in PAGES.items() if has_role(user, *roles)}


def allowed_actions(user: User) -> list[str]:
    out = []
    if has_role(user, *WORKERS):
        out.append("create_event")
    if _student_link(user) is not None:  # כמו בחיפוש המהיר: מזכירה – מסך התלמידות; מרכזת – לפי ת"ז
        out.append("find_student")
    if has_role(user, Role.coordinator):
        out.append("check_debts")
    if allowed_pages(user):
        out.append("navigate")
    return out


def _can_list(actions: list[str]) -> str:
    """"X, Y וZ" – רק הפעולות שמותרות למשתמשת. ריק – אין פעולות."""
    items = [CAN_DO[a] for a in actions]
    if not items:
        return ""
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " ו" + items[-1]


def cannot_help(actions: list[str]) -> str:
    """"על זה אני לא יכולה לעזור. אני יכולה X, Y, וZ." – רק הפעולות שמותרות למשתמשת."""
    can = _can_list(actions)
    return f"על זה אני לא יכולה לעזור. אני יכולה {can}." if can else NOT_UNDERSTOOD


def greeting(user: User) -> str:
    """משפט הפתיחה בחלונית: השם הפרטי, ואותה רשימת פעולות כמו ב-cannot_help."""
    first = (user.full_name or "").split()
    hello = f"שלום {first[0]}!" if first else "שלום!"
    can = _can_list(allowed_actions(user))
    if not can:
        return f"{hello} כרגע אין פעולות שאני יכולה לעזור בהן."
    return f"{hello} אני יכולה לעזור לך {can}. מה תרצי?"


# ---------- מה נשלח ל-AI ----------

def _is_date(m: re.Match) -> bool:
    if not m.group("date"):
        return False
    day, month = (m.group("d1"), m.group("m1")) if m.group("y1") else (m.group("d2"), m.group("m2"))
    return 1 <= int(day) <= 31 and 1 <= int(month) <= 12


def mask_numbers(text: str) -> tuple[str, dict[str, str]]:
    """ת"ז וכל מספר של 5 ספרות ומעלה – גם עם מקפים או רווחים בין הספרות (123-456-789) – מוחלפים ב-[מספר1],
    [מספר2]... ונשארים בשרת. תאריכים ושעות לא נפגעים."""
    found: dict[str, str] = {}

    def sub(m: re.Match) -> str:
        s = m.group(0)
        if sum(c.isdigit() for c in s) < MIN_MASKED_DIGITS or _is_date(m):
            return s
        key = f"[מספר{len(found) + 1}]"
        found[key] = s
        return key

    return _LONG_NUMBER.sub(sub, text), found


def schema(actions: list[str], pages: list[str]) -> dict[str, Any]:
    """תבנית התשובה (JSON Schema, strict): כל השדות חובה, וריק = null."""
    def s(desc: str) -> dict[str, Any]:
        return {"type": ["string", "null"], "description": desc}

    return {
        "type": "object",
        "additionalProperties": False,
        "required": ["action", "event_type", "subject", "title", "group", "date", "time", "duration_hours",
                     "teacher", "description", "student_name", "national_id", "page"],
        "properties": {
            "action": {"type": "string", "enum": [*actions, "none"]},
            "event_type": {"type": ["string", "null"], "enum": [*(t.value for t in EventType), None]},
            "subject": s("המקצוע בדיוק כפי שנכתב, גם אם לא ברור איך הוא נקרא במערכת"),
            "title": s("שם האירוע, רק אם נאמר במפורש (למשל לטיול או לפעילות)"),
            "group": s("הכיתה או הקבוצה בדיוק כפי שנכתבה, גם אם לא ברור איך היא נקראת במערכת"),
            "date": s("תאריך בפורמט YYYY-MM-DD"),
            "time": s("שעה בפורמט HH:MM (24 שעות)"),
            "duration_hours": {"type": ["number", "null"], "description": "משך בשעות"},
            "teacher": s("שם המורה כפי שנאמר"),
            "description": s("תיאור או הערה לתלמידות, רק אם נאמרו"),
            "student_name": s("שם התלמידה כפי שנאמר"),
            "national_id": s("ת\"ז: הסימן [מספרN] בדיוק כפי שהופיע במשפט"),
            "page": {"type": ["string", "null"], "enum": [*pages, None]},
        },
    }


def instructions(d: date, actions: list[str], pages: dict[str, str]) -> str:
    """ההנחיות ל-AI: תאריך היום, הפעולות והדפים המותרים. בלי שום מידע מהמערכת."""
    lines = [
        "את עוזרת במערכת לניהול מבחנים בסמינר. המשתמשת כותבת משפט, ואת מחזירה רק JSON לפי התבנית.",
        "את לא שומרת ולא משנה כלום: רק מזהה איזו פעולה ביקשה ואילו פרטים נאמרו במפורש.",
        f"היום יום {WEEKDAYS[d.weekday()]}, {d.isoformat()}.",
        "כללים:",
        "- כל פרט שלא נאמר במפורש, או שיש בו ספק – null. לא מנחשים.",
        "- תאריך: מחשבים לפי היום (\"ביום שלישי\" = יום שלישי הקרוב שעוד לא עבר). תאריך שעבר או לא ברור – null.",
        "- שעה: \"בעשר\" = 10:00, \"בשמונה וחצי\" = 08:30 (שעות לימודים, בבוקר אלא אם נאמר אחרת).",
        "- מקצוע, קבוצה, מורה ותלמידה: מעתיקים בדיוק כפי שנכתבו, בלי לתקן ובלי להשלים.",
        "- מקצוע או קבוצה שנכתבו – תמיד מחזירים את מה שנכתב, גם כשלא ברור איך הם נקראים במערכת או אם הם קיימים"
        " (למשל \"שנה ב'\", \"תנך\"). ההתאמה לשמות במערכת נעשית אחר כך, לא כאן. null רק כשלא נכתב דבר.",
        "- מספרים ארוכים במשפט הוחלפו בסימן [מספרN]. מחזירים את הסימן כמו שהוא, בלי לשנות.",
        "- סוגי אירוע: " + ", ".join(f"{k} = {v}" for k, v in EVENT_TYPE_LABEL.items()) + ".",
        "- אם הבקשה לא מתאימה לאף פעולה – action = none.",
        "הפעולות המותרות:",
        *(f"- {a}: {ACTIONS[a]}" for a in actions),
    ]
    if "navigate" in actions:
        lines += ["הדפים (page) המותרים ל-navigate:", *(f"- {p}: {t}" for p, t in pages.items())]
    return "\n".join(lines)


# ---------- התאמה לנתונים אמיתיים ----------

def _pick(cands: list[tuple[Any, str]], said: str) -> Any:
    """הערך שמתאים לטקסט: שם זהה (אחרי נרמול), ואם אין – מועמד יחיד שמכיל את כל המילים. אחרת None (לא מנחשים)."""
    n = normalize(said)
    if not n:
        return None
    exact = [v for v, name in cands if normalize(name) == n]
    if exact:
        return exact[0] if len(exact) == 1 else None
    terms = n.split()
    part = [v for v, name in cands if all(t in normalize(name) for t in terms)]
    return part[0] if len(part) == 1 else None


def subject_options(db: Session, user: User, said: str = "") -> list[Subject]:
    """המקצועות הפעילים שהמשתמשת יכולה לקבוע בהם: שלה (מרכזת), ושל מרכזות שהיא משויכת אליהן (מזכירה).
    כמו רשימת המקצועות בטופס (המקצועות של בעלת האירוע). said – רק מקצועות שמכילים את המילים."""
    q = db.query(Subject).filter(Subject.active.is_(True), Subject.coordinator_id.isnot(None))
    terms = normalize(said).split()
    if terms:
        q = q.filter(_match(Subject.name, terms))
    owners: set[int] = set()
    if has_role(user, Role.coordinator):
        owners.add(user.id)
    if is_secretary(user) and not serves_all(user):
        owners |= served_coordinator_ids(db, user)
    if not (is_secretary(user) and serves_all(user)):
        q = q.filter(Subject.coordinator_id.in_(owners or {-1}))
    return q.order_by(Subject.name).all()


def _subject(db: Session, user: User, said: str) -> Subject | None:
    """מקצוע: שם זהה ("תנך" = "תנ"ך") או מועמד יחיד. כמה או אף אחד – None, וההתאמה ממשיכה בשיחה."""
    if not normalize(said):
        return None
    return _pick([(s, s.name) for s in subject_options(db, user, said)], said)


INSTITUTION_WORDS = ("כל המוסד", "המוסד", "כל הסמינר")


def _group(db: Session, owner: User, said: str, etype: EventType | None) -> tuple[str, str] | None:
    """הקבוצה בפורמט של הטופס (home_class:3 / specialization:2 / institution:) ושמה, רק מהקבוצות שבעלת האירוע
    רשאית. כמה מתאימות ("שנה ב'" כשיש כמה כיתות) או אף אחת – None, וההתאמה ממשיכה בשיחה."""
    allowed = allowed_groups(db, owner, etype)
    n = normalize(said)
    if not n:
        return None
    if n in INSTITUTION_WORDS and (GroupType.institution.value, None) in allowed:
        return "institution:", "כל המוסד"
    items = [it for it in _groups(db, n.split()) if (it["sub"], it["id"]) in allowed]
    return _pick([((f"{it['sub']}:{it['id']}", it["title"]), it["title"]) for it in items], said)


def _is_exact(name: str, said: str) -> bool:
    return normalize(name) == normalize(said)


MAX_SAID = 100


def _said(raw: Any) -> str:
    return " ".join(str(raw or "").split())[:MAX_SAID]


MAX_TEACHER = 200  # כמו Event.teacher_name


def _teacher(db: Session, said: str) -> str | None:
    """מורה: השדה בטופס חופשי (אין טבלת מורות), לכן נכתב כמו שנאמר. אם אותו שם כבר מופיע באירועים (אחרי נרמול:
    אותיות סופיות, גרשיים, רווחים) – הכתיב הקיים. רק שם זהה, לא השלמה של שם חלקי ("כהן" לא הופך ל"רחל כהן")."""
    said = " ".join(str(said or "").split())[:MAX_TEACHER]
    n = normalize(said)
    if not n:
        return None
    rows = (db.query(func.min(Event.teacher_name)).filter(Event.teacher_name.isnot(None), _match(Event.teacher_name, n.split()))
            .group_by(func.lower(Event.teacher_name)).limit(20).all())
    same = [r[0] for r in rows if r[0] and normalize(r[0]) == n]
    return same[0] if same else said


def _date(raw: Any) -> str | None:
    try:
        d = date.fromisoformat(str(raw))
    except ValueError:
        return None
    return d.isoformat() if d >= today() else None  # תאריך שעבר – ריק


def _time(raw: Any) -> str | None:
    m = _TIME.match(str(raw).strip())
    return f"{int(m.group(1)):02d}:{m.group(2)}" if m else None


def _duration(raw: Any) -> float | None:
    try:
        h = float(raw)
    except (TypeError, ValueError):
        return None
    if not 0 < h <= MAX_DURATION_HOURS:
        return None
    return round(h * 4) / 4  # רבעי שעה, כמו בטופס


def _unmask(raw: Any, numbers: dict[str, str]) -> str:
    """ת"ז מתשובת ה-AI: הסימן [מספרN] חוזר למספר המקורי. מספר שלא הופיע במשפט – לא מתקבל."""
    s = str(raw or "").strip()
    if _PLACEHOLDER.fullmatch(s):
        return numbers.get(s, "")
    return s if s in numbers.values() else ""


def _restore(text: str, numbers: dict[str, str]) -> str:
    """טקסט חופשי (שם, תיאור): כל סימן [מספרN] חוזר למספר המקורי מהמשפט. סימן שלא היה במשפט – נשאר כמו שהוא."""
    return _PLACEHOLDER.sub(lambda m: numbers.get(m.group(0), m.group(0)), text)


@dataclass
class Result:
    action: str
    link: str | None = None
    message: str = ""

    def __post_init__(self) -> None:
        self.prefill: dict[str, Any] = {}
        self.filled: list[str] = []
        self.missing: list[str] = []
        self.choices: list[dict[str, Any]] = []  # כמה תלמידות מתאימות: בחירה בחלונית (שם, כיתה, ערך לחיפוש)
        self.ask_nid = False  # בדיקת חובות בלי ת"ז: החלונית שואלת עליה
        # מה שנכתב ולא הותאם בדיוק (מקצוע, קבוצה): עובר לשיחה, שמתאימה בלי AI (assistant_chat.near_options)
        self.said: dict[str, str] = {}
        # מה שהותאם בלי שם זהה (התאמה קרובה אחת): החלונית כותבת "כתבת X, ומילאתי Y"
        self.near: list[dict[str, str]] = []

    def fill(self, key: str, field: str, value: Any) -> None:
        self.prefill[field] = value
        if LABELS[key] not in self.filled:
            self.filled.append(LABELS[key])

    def miss(self, key: str) -> None:
        if LABELS[key] not in self.missing:
            self.missing.append(LABELS[key])

    def out(self) -> dict[str, Any]:
        return {"action": self.action, "link": self.link, "prefill": self.prefill or None,
                "filled": self.filled, "missing": self.missing, "message": self.message,
                "choices": self.choices, "ask_nid": self.ask_nid, "said": self.said, "near": self.near}


def _create_event(db: Session, user: User, a: dict[str, Any], numbers: dict[str, str]) -> Result:
    r = Result("create_event", "/events/new", "פתחתי טופס אירוע חדש. כדאי לבדוק את הפרטים, והשמירה – בלחיצה שלך.")
    etype: EventType | None = None
    if a.get("event_type"):
        try:
            etype = EventType(a["event_type"])
            r.fill("type", "type", etype.value)
        except ValueError:
            r.miss("type")
    # בעלת האירוע: מרכזת – היא עצמה. מזכירה – המרכזת של המקצוע שנמצא (רק אם היא משויכת אליה)
    owner: User | None = user if has_role(user, Role.coordinator) else None
    # מקצוע וקבוצה שנכתבו ולא הותאמו (כמה מתאימים, או אף אחד) לא נכנסים ל-missing: הם עוברים ב-said לשיחה,
    # שמתאימה בשרת בלי AI – התאמה קרובה אחת ממולאת, כמה – שאלה עם הקרובות בלבד (assistant_chat.near_options)
    subject = None
    said_subject = _said(a.get("subject"))
    if said_subject and (etype is None or etype in SUBJECT_TYPES):
        subject = _subject(db, user, said_subject)
        if subject is None:
            r.said["subject"] = said_subject
        else:
            r.fill("subject", "subject_id", subject.id)
            if not _is_exact(subject.name, said_subject):
                r.near.append({"field": "subject", "said": said_subject, "label": subject.name})
            if subject.coordinator_id != user.id:
                owner = subject.coordinator
                r.fill("coordinator", "on_behalf_of", subject.coordinator_id)
    title = _restore(str(a.get("title") or "").strip(), numbers)[:200] or (subject.name if subject else "")
    if title:
        r.fill("title", "title", title)
    said_group = _said(a.get("group"))
    if said_group:
        # מזכירה בלי מקצוע: בעלת האירוע עוד לא ידועה, וההתאמה – בשיחה, אחרי שנבחרה
        group = _group(db, owner, said_group, etype) if owner is not None else None
        if group is None:
            r.said["group"] = said_group
        else:
            r.fill("group", "group", group[0])
            if not _is_exact(group[1], said_group):
                r.near.append({"field": "group", "said": said_group, "label": group[1]})
    parsers: list[tuple[str, str, Callable[[Any], Any]]] = [
        ("date", "date", _date), ("time", "time", _time), ("duration", "duration_hours", _duration)]
    for key, field, parse in parsers:
        raw = a.get(field)
        if raw in (None, ""):
            continue
        value = parse(raw)
        if value is None:
            r.miss(key)
        else:
            r.fill(key, field, value)
    if a.get("teacher"):
        teacher = _teacher(db, a["teacher"])
        if teacher is None:
            r.miss("teacher")
        else:
            r.fill("teacher", "teacher_name", teacher)
    desc = _restore(str(a.get("description") or "").strip(), numbers)[:MAX_DESCRIPTION]
    if desc:
        r.fill("description", "description", desc)
    return r


def _student_items(db: Session, user: User, name: str) -> list[dict]:
    terms = normalize(name).split()
    return _students(db, user, terms) if terms else []


def _find_student(db: Session, user: User, a: dict[str, Any]) -> Result:
    link = _student_link(user)
    name = str(a.get("student_name") or "").strip()[:100]
    r = Result("find_student", link)
    items = _student_items(db, user, name)
    if len(items) > 1:
        return _choose(r, items)
    if link == "/secretary/students":
        if items:
            r.fill("student", "search", items[0]["title"])
            r.message = "פתחתי את מסך התלמידות עם החיפוש."
        else:
            if name:
                r.miss("student")
            r.message = "לא מצאתי תלמידה כזו. פתחתי את מסך התלמידות."
        return r
    # מרכזת: המסך מחפש לפי ת"ז
    return _by_nid(r, items, name)


def _choose(r: Result, items: list[dict]) -> Result:
    """כמה תלמידות מתאימות: נשארים בחלונית, והמשתמשת בוחרת (שם וכיתה). הקישור – לאחר הבחירה."""
    r.choices = [{"label": it["title"], "sub": it["sub"], "search": it["prefill"]} for it in items]
    r.message = "מצאתי כמה תלמידות. באיזו מהן מדובר?"
    return r


def _by_nid(r: Result, items: list[dict], name: str) -> Result:
    if len(items) == 1:
        r.fill("student", "search", items[0]["prefill"])
        r.message = f"פתחתי את בקשות ההשלמה של {items[0]['title']}."
    else:
        if name:
            r.miss("student")
        r.message = "לא מצאתי תלמידה כזו. אפשר להקליד ת\"ז במסך."
    return r


def _check_debts(db: Session, user: User, a: dict[str, Any], numbers: dict[str, str]) -> Result:
    if a.get("national_id"):
        return debts_by_nid(db, _unmask(a.get("national_id"), numbers))  # מספר שלא הופיע במשפט – לא מתקבל
    r = Result("check_debts", DEBTS_LINK)
    name = str(a.get("student_name") or "").strip()[:100]
    items = _student_items(db, user, name)
    if len(items) > 1:
        return _choose(r, items)
    if len(items) == 1:
        return _by_nid(r, items, name)
    # בלי ת"ז, ובלי שם שנמצא: החלונית שואלת על הת"ז (POST /assistant/student-debts, לא דרך ה-AI)
    r.link = None
    r.ask_nid = True
    r.message = "לא מצאתי תלמידה בשם הזה." if name else ""
    if name:
        r.miss("student")
    return r


DEBTS_LINK = "/coordinator/makeup-lookup"


def debts_by_nid(db: Session, nid: str) -> Result:
    """בדיקת חובות לפי ת"ז: תלמידה שנמצאה – למסך בקשות ההשלמה עם הת"ז. לא נמצאה – למסך, עם הודעה."""
    r = Result("check_debts", DEBTS_LINK)
    nid = str(nid or "").strip()[:20]
    st = student_by_nid(db, nid) if nid else None
    if st is not None:
        r.fill("student", "search", st.national_id)
        r.message = "פתחתי את בקשות ההשלמה של התלמידה."
    else:
        r.miss("student")
        r.message = "לא מצאתי תלמידה עם ת\"ז הזו. אפשר לבדוק את המספר במסך."
    return r


def _navigate(user: User, a: dict[str, Any]) -> Result:
    pages = allowed_pages(user)
    page = a.get("page")
    if page not in pages:
        r = Result("none", None, "לא מצאתי דף מתאים מבין הדפים שלך.")
        r.miss("page")
        return r
    return Result("navigate", page, f"עברתי לדף: {pages[page]}.")


def interpret(db: Session, user: User, text: str) -> dict[str, Any]:
    """המשפט ← פעולה, קישור ושדות ממולאים. שירות AI לא זמין – AssistantUnavailable."""
    text = " ".join(str(text or "").split())[:MAX_TEXT]
    actions = allowed_actions(user)
    if not text or not actions:
        return Result("none", None, cannot_help(actions)).out()
    masked, numbers = mask_numbers(text)
    pages = allowed_pages(user)
    try:
        answer = ai.provider().complete(instructions(today(), actions, pages), masked, schema(actions, list(pages)))
    except ai.AIError as exc:
        raise AssistantUnavailable(str(exc)) from None
    action = answer.get("action")
    if action not in actions:
        # גם אם ה-AI החזיר פעולה שלא נשלחה לו: ההרשאה נבדקת כאן, בשרת
        # none (או ערך לא מוכר) – מה כן אפשר לבקש
        msg = "הפעולה הזו לא זמינה לך." if action in ACTIONS else cannot_help(actions)
        return Result("none", None, msg).out()
    if action == "create_event":
        return _create_event(db, user, answer, numbers).out()
    if action == "find_student":
        return _find_student(db, user, answer).out()
    if action == "check_debts":
        return _check_debts(db, user, answer, numbers).out()
    return _navigate(user, answer).out()
