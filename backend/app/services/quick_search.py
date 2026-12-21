"""חיפוש מהיר בכל המערכת לצוות (U6, #445; החלטות 1600–1604).

שאילתה אחת לכל סוג (תלמידות, אירועים, כיתות וקבוצות, משתמשות), עד `LIMIT` תוצאות לכל סוג. ההשוואה לא תלויה
באותיות סופיות, בגרשיים ובאותיות גדולות: אותו נרמול רץ על הטקסט שהוקלד (בפייתון) ועל העמודה (`translate` במסד).
כמה מילים – כל מילה צריכה להופיע (למשל שם פרטי ושם משפחה בכל סדר).

ההרשאות כמו בשאר המערכת: אירועים דרך `scope_filter` (ובלי טיוטות פרטיות של אחרות), תלמידות לכל הצוות כמו
`GET /students`, כיתות וקבוצות כמו `GET /basedata`, ומרכזות לכל הצוות; שאר המשתמשות רק לתפקיד-על.
הקישור של כל תוצאה נקבע כאן לפי התפקיד, כך שהלקוח לא מוביל למסך שהמשתמשת לא רשאית לפתוח.
"""
from __future__ import annotations

from typing import Any

from sqlalchemy import String, and_, func, literal, or_
from sqlalchemy.orm import Session

from ..models import Event, EventStatus, HomeClass, Role, Specialization, Student, Subject, User
from ..security import has_role, is_secretary, scope_filter
from .util import EVENT_STATUS_LABEL, EVENT_TYPE_LABEL

LIMIT = 8  # תוצאות לכל סוג
MIN_LEN = 2  # מינימום תווים (אחרי נרמול)
MAX_LEN = 100

# אותיות סופיות ← רגילות; גרשיים, מירכאות ומקף נמחקים (translate מוחק תו שאין לו מקביל ברשימה השנייה)
_FROM = "ךםןףץ״׳\"'`־-"
_TO = "כמנפצ"
_TABLE = str.maketrans({**dict(zip(_FROM[:len(_TO)], _TO, strict=True)), **{c: None for c in _FROM[len(_TO):]}})


def normalize(text: str) -> str:
    """הנרמול של הטקסט שהוקלד: אותיות סופיות, גרשיים, רווחים כפולים ואותיות גדולות."""
    return " ".join(text.lower().translate(_TABLE).split())


def _norm_col(col):
    """אותו נרמול במסד, על עמודה (או צירוף עמודות)."""
    return func.translate(func.lower(col), _FROM, _TO)


def _escape(term: str) -> str:
    return term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _match(col, terms: list[str]):
    """כל מילה מופיעה בעמודה המנורמלת."""
    n = _norm_col(col)
    return and_(*[n.ilike(f"%{_escape(t)}%", escape="\\") for t in terms])


def _item(kind: str, id_: int, title: str, link: str, sub: str | None = None, **extra: Any) -> dict:
    return {"kind": kind, "id": id_, "title": title, "sub": sub, "link": link,
            "prefill": extra.get("prefill"), "national_id": extra.get("national_id"), "date": extra.get("date")}


def _student_link(user: User) -> str | None:
    """לאן מובילה תלמידה: מזכירה – לרשימת התלמידות; מרכזת – ל"חובה להגיע אליה" (לפי ת"ז). תפקיד-על לבדו – אין מסך."""
    if is_secretary(user):
        return "/secretary/students"
    if has_role(user, Role.coordinator):
        return "/coordinator/makeup-lookup"
    return None


def _students(db: Session, user: User, terms: list[str]) -> list[dict]:
    link = _student_link(user)
    if link is None:
        return []
    hay = func.concat_ws(" ", Student.first_name, Student.last_name, Student.national_id)
    rows = (db.query(Student.id, Student.first_name, Student.last_name, Student.national_id, HomeClass.name)
            .outerjoin(HomeClass, HomeClass.id == Student.home_class_id)
            .filter(_match(hay, terms))
            .order_by(Student.last_name, Student.first_name).limit(LIMIT).all())
    out = []
    for sid, first, last, nid, home in rows:
        name = f"{first} {last}"
        # למזכירה: השם לשדה החיפוש ברשימה; למרכזת: הת"ז לשדה של "חובה להגיע אליה". עובר ב-state, לא בכתובת
        prefill = name if link == "/secretary/students" else nid
        out.append(_item("student", sid, name, link, home, prefill=prefill, national_id=nid))
    return out


def _events(db: Session, user: User, terms: list[str]) -> list[dict]:
    q = (db.query(Event.id, Event.title, Event.type, Event.status, Event.date, Subject.name)
         .outerjoin(Subject, Subject.id == Event.subject_id)
         .filter(or_(_match(Event.title, terms), _match(func.coalesce(Subject.name, ""), terms)))
         # טיוטה פרטית רק לבעלת האירוע ולמי שהקלידה אותה (is_hidden_draft, החלטה 985)
         .filter(or_(Event.status != EventStatus.draft, Event.owner_id == user.id, Event.typed_by_id == user.id)))
    q = scope_filter(db, user, q, subject_col=Event.subject_id, owner_col=Event.owner_id)
    rows = q.order_by(Event.date.desc(), Event.id.desc()).limit(LIMIT).all()
    return [_item("event", eid, title, f"/events/{eid}",
                  " · ".join(x for x in (EVENT_TYPE_LABEL[t.value], subj if subj != title else None,
                                         EVENT_STATUS_LABEL[s.value]) if x),
                  date=d.isoformat())
            for eid, title, t, s, d, subj in rows]


def _groups(db: Session, terms: list[str]) -> list[dict]:
    """כיתות אם והתמחויות, בשאילתה אחת (UNION). מובילות ללוח המרכזי מסונן לקבוצה."""
    hc = db.query(literal("home_class", String).label("gt"), HomeClass.id.label("gid"), HomeClass.name.label("gname")).filter(_match(HomeClass.name, terms))
    sp = (db.query(literal("specialization", String).label("gt"), Specialization.id.label("gid"), Specialization.name.label("gname"))
          .filter(_match(Specialization.name, terms)))
    u = hc.union_all(sp).subquery()
    rows = db.query(u.c.gt, u.c.gid, u.c.gname).order_by(u.c.gname).limit(LIMIT).all()
    return [_item("group", gid, name, f"/board?group={gt}:{gid}", gt) for gt, gid, name in rows]


def _users(db: Session, user: User, terms: list[str]) -> list[dict]:
    """מרכזות – לכל הצוות (כמו basedata), ומובילות ללוח מסונן לאירועים שלה. שאר הצוות – רק לתפקיד-על (ניהול)."""
    admin = has_role(user, Role.super_role)
    # התפקידים שמורים כ-JSON, לכן הסינון לפי תפקיד אחרי השאילתה; מגבלה רחבה כדי לא לחתוך לפני הסינון
    rows = (db.query(User).filter(User.active.is_(True), _match(User.full_name, terms))
            .order_by(User.full_name).limit(LIMIT * 5).all())
    out = []
    for u in rows:
        if u.has(Role.student):
            continue
        if u.has(Role.coordinator):
            out.append(_item("user", u.id, u.full_name, f"/board?owner={u.id}", "coordinator"))
        elif admin:
            role = "super_role" if u.has(Role.super_role) and not u.has(Role.secretary) else "secretary"
            out.append(_item("user", u.id, u.full_name, "/admin", role))
        if len(out) >= LIMIT:
            break
    return out


def search(db: Session, user: User, q: str) -> dict:
    text = normalize(q[:MAX_LEN])
    empty: dict[str, list[dict]] = {"students": [], "events": [], "groups": [], "users": []}
    if len(text.replace(" ", "")) < MIN_LEN:
        return {"q": text, **empty}
    terms = text.split()
    return {"q": text, "students": _students(db, user, terms), "events": _events(db, user, terms),
            "groups": _groups(db, terms), "users": _users(db, user, terms)}
