"""התחברות והרשאות (משימות 003, 004, ואפיון ההרשאות).

איך מגינים על נקודת קצה חדשה (פירוט ב-CLAUDE.md):
    @router.get("/x")
    def x(user: User = Depends(require_roles(Role.secretary))): ...
תפקיד-על (super_role) נוסף לתפקיד אחר: רואה הכול ומנהלת את המערכת, אבל אינו נחשב מזכירה.
תחום אחריות: רשימה מסוננת ב-scope_filter (מחוץ לתחום = לא מופיע), ופעולה על פריט בודד
מחוץ לתחום מחזירה 403 (can_manage_event / in_scope + forbid).
"""
import secrets
from dataclasses import dataclass
from datetime import timedelta

import bcrypt
import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import and_, false, func, or_
from sqlalchemy.orm import Query, Session, selectinload

from .clock import today, utcnow
from .config import settings
from .db import get_db
from .models import (
    Availability, Event, EventStatus, EventType, GroupType, Perm, Role, SecretaryCoordinator, Student, StudentStatus, Subject,
    User,
)

_bearer = HTTPBearer(auto_error=False)


class GraduateLocked(Exception):
    pass


_hasher = PasswordHasher()


def hash_password(pw: str) -> str:
    """גיבוב Argon2 (אפיון טכנולוגי §3.3)."""
    return _hasher.hash(pw)


def is_legacy_hash(hashed: str) -> bool:
    """גיבוב bcrypt מאב הטיפוס. מתעדכן ל-Argon2 בהתחברות המוצלחת הבאה (החלטה 34)."""
    return hashed.startswith("$2")


def verify_password(pw: str, hashed: str) -> bool:
    if is_legacy_hash(hashed):
        try:
            return bcrypt.checkpw(pw.encode(), hashed.encode())
        except ValueError:
            return False
    try:
        return _hasher.verify(hashed, pw)
    except (VerificationError, InvalidHashError):
        return False


# גיבוב קבוע לבדיקה מדומה, כשאין משתמשת כזו: Argon2 רץ בכל מקרה, וזמן התגובה לא מגלה מי רשומה
# (FIX58, החלטה 1280). נוצר פעם אחת, בהגדרות של _hasher, ולא מתאים לאף סיסמה.
_DUMMY_HASH = _hasher.hash(secrets.token_urlsafe(32))


def verify_password_or_dummy(pw: str, hashed: str | None) -> bool:
    """כמו verify_password. בלי גיבוב (אין משתמשת) – בודקת מול גיבוב קבוע ומחזירה False."""
    if hashed is None:
        verify_password(pw, _DUMMY_HASH)
        return False
    return verify_password(pw, hashed)


def needs_rehash(hashed: str) -> bool:
    return is_legacy_hash(hashed) or _hasher.check_needs_rehash(hashed)


def find_login_user(db: Session, identifier: str) -> User | None:
    """מי מנסה להתחבר (אפיון טכנולוגי §3.1): תלמידה לפי ת"ז, צוות לפי מייל.
    שם משתמשת נשאר כדרך כניסה נוספת למשתמשות הדמו של אב הטיפוס (החלטה 35)."""
    ident = (identifier or "").strip()
    if not ident:
        return None
    if ident.isdigit():
        nid = ident.zfill(9)
        rows = (db.query(User).join(Student, User.student_id == Student.id)
                .filter(Student.national_id.in_([ident, nid])).all())
        rows = [u for u in rows if u.has(Role.student)]
    elif "@" in ident:
        rows = [u for u in db.query(User).filter(func.lower(User.email) == ident.lower()).all()
                if not u.has(Role.student)]
        rows = [u for u in rows if u.active] or rows  # חשבון ישן מושבת עם אותו מייל לא חוסם את הפעיל (החלטה 1170)
    else:
        rows = db.query(User).filter(User.username == ident).all()
    return rows[0] if len(rows) == 1 else None


def create_token(user: User) -> str:
    payload = {"sub": str(user.id), "exp": utcnow() + timedelta(hours=settings.jwt_hours)}
    return jwt.encode(payload, settings.jwt_secret, algorithm="HS256")


def login_block_reason(user: User) -> str | None:
    if not user.active:
        return "החשבון מושבת"
    if user.has(Role.student):
        if user.student is None or user.student.status != StudentStatus.active:
            return "graduate"
    return None


# מה מותר לפני החלפת סיסמה זמנית (משימה 107): "מי אני" והחלפת הסיסמה עצמה
PASSWORD_CHANGE_PATHS = {("GET", "/api/me"), ("POST", "/api/auth/change-password")}


def get_current_user(
    request: Request, cred: HTTPAuthorizationCredentials | None = Depends(_bearer), db: Session = Depends(get_db)
) -> User:
    if cred is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "לא מחוברת")
    try:
        data = jwt.decode(cred.credentials, settings.jwt_secret, algorithms=["HS256"])
    except jwt.PyJWTError:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "החיבור פג, יש להתחבר מחדש")
    user = db.get(User, int(data["sub"]))
    if user is None or login_block_reason(user):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "אין גישה")
    if user.must_change_password and (request.method, request.url.path) not in PASSWORD_CHANGE_PATHS:
        from .services.auth_security import CHANGE_REQUIRED_CODE, CHANGE_REQUIRED_MESSAGE
        raise HTTPException(status.HTTP_403_FORBIDDEN, {"code": CHANGE_REQUIRED_CODE,
                                                        "message_he": CHANGE_REQUIRED_MESSAGE})
    return user


def expand(roles) -> set[str]:
    vals = {r.value if hasattr(r, "value") else r for r in roles}
    return vals


def user_roles(user: User) -> set[str]:
    return set(user.roles or [])


def has_role(user: User, *roles) -> bool:
    return bool(user_roles(user) & expand(roles))


def require_roles(*roles: Role):
    def dep(user: User = Depends(get_current_user)) -> User:
        if not has_role(user, *roles):
            raise HTTPException(status.HTTP_403_FORBIDDEN, "אין הרשאה לפעולה הזו")
        return user
    return dep


STAFF = (Role.coordinator, Role.secretary, Role.super_role)
WORKERS = (Role.coordinator, Role.secretary)  # בלי תפקיד-על לבדו (צפייה, ואישורים דרך routers/super_role.py)


def is_secretary(user: User) -> bool:
    return has_role(user, Role.secretary)


def is_kodesh(user: User) -> bool:
    return has_role(user, Role.coordinator) and user.has_perm(Perm.kodesh)


# ---------- מחליפה ----------

def acting_ids(db: Session, user: User) -> set[int]:
    """המרכזת עצמה, ועוד כל מרכזת שהבקשות שלה מגיעות אליה כרגע (עד התאריך שהוגדר) – גם דרך שרשרת מחליפות:
    אם מרים מעבירה לדבורה ודבורה מעבירה אליי, אני פועלת גם בשם מרים (החלטות 510, 1045). עם זיהוי מעגל."""
    ids = {user.id}
    if not has_role(user, Role.coordinator):
        return ids
    frontier = {user.id}
    while frontier:
        rows = db.query(Availability.user_id).filter(Availability.substitute_id.in_(frontier),
                                                     Availability.unavailable_until >= today()).all()
        frontier = {uid for (uid,) in rows} - ids
        ids |= frontier
    return ids


def active_availabilities(db: Session) -> dict[int, Availability]:
    """כל ההיעדרויות הפעילות כרגע, לפי המרכזת, בשאילתה אחת (FIX76): לרשימות שמחשבות שרשרת מחליפות לכל שורה."""
    out: dict[int, Availability] = {}
    rows = (db.query(Availability).filter(Availability.unavailable_until >= today())
            .options(selectinload(Availability.substitute)).order_by(Availability.id).all())
    for a in rows:
        out.setdefault(a.user_id, a)
    return out


def substitute_chain(db: Session, user_id: int, active: dict[int, Availability] | None = None) -> list[User]:
    """שרשרת המחליפות של user_id לפי הסדר: המחליפה, ואם גם היא לא זמינה – המחליפה שלה, וכן הלאה
    (החלטות 510, 1045). נעצרת במי שזמינה, ובמעגל. ריקה = המרכזת זמינה.
    active – ההיעדרויות הפעילות שכבר נטענו (active_availabilities), כדי לא לשאול את המסד לכל שורה ברשימה."""
    seen, out, cur = {user_id}, [], user_id
    while True:
        if active is not None:
            a = active.get(cur)
        else:
            a = db.query(Availability).filter(Availability.user_id == cur,
                                              Availability.unavailable_until >= today()).first()
        if a is None or a.substitute_id in seen:
            return out
        seen.add(a.substitute_id)
        out.append(a.substitute)
        cur = a.substitute_id


def my_subject_ids(db: Session, user: User, acting: set[int] | None = None) -> set[int]:
    """המקצועות שלה ושל מי שהיא מחליפה. acting – acting_ids שכבר חושב באותה בקשה (FIX76)."""
    ids = acting if acting is not None else acting_ids(db, user)
    return {s.id for s in db.query(Subject).filter(Subject.coordinator_id.in_(ids)).all()}


def my_specialization_ids(db: Session, user: User) -> set[int]:
    out = {s.id for s in user.specializations}
    for uid in acting_ids(db, user) - {user.id}:
        u = db.get(User, uid)
        out |= {s.id for s in u.specializations}
    for s in db.query(Subject).filter(Subject.id.in_(my_subject_ids(db, user))).all():
        if s.specialization_id:
            out.add(s.specialization_id)
    return out


# ---------- מזכירה בשם מרכזת (U5, #412) ----------

NOT_ASSIGNED = "האירוע שייך למרכזת שאינה משויכת אלייך"


def served_coordinator_ids(db: Session, user: User) -> set[int]:
    """המרכזות ששויכו למזכירה (טבלת secretary_coordinators). מי שאינה מזכירה – ריק."""
    if not is_secretary(user):
        return set()
    return {cid for (cid,) in db.query(SecretaryCoordinator.coordinator_id)
            .filter(SecretaryCoordinator.secretary_id == user.id).all()}


def serves_all(user: User) -> bool:
    """מזכירה שהיא גם בעלת תפקיד-על פועלת בשם כל המרכזות, כמו לפני U5 ("תפקיד-על: ללא שינוי", החלטה 1563)."""
    return is_secretary(user) and has_role(user, Role.super_role)


def secretary_serves(db: Session, user: User, coordinator_id: int | None,
                     served: set[int] | frozenset[int] | None = None) -> bool:
    """האם המזכירה רשאית לפעול בשם המרכזת הזו: היא משויכת אליה (או מזכירה עם תפקיד-על).
    served – served_coordinator_ids שכבר חושב, לרשימות."""
    if coordinator_id is None or not is_secretary(user):
        return False
    if serves_all(user):
        return True
    return coordinator_id in (served if served is not None else served_coordinator_ids(db, user))


def can_act_for(db: Session, user: User, owner_id: int | None, served: set[int] | None = None) -> bool:
    """הכלל המרכזי לפעולה "בשם מרכזת" על אירוע או בקשה שלה (U5, #412; החלטות 1560–1562):
    מרכזת – בשם עצמה ומי שהיא מחליפה (acting_ids). מזכירה – רק בשם מרכזת ששויכה אליה.
    מזכירה שהיא גם מרכזת פועלת על האירועים שלה כמרכזת, ועל של אחרות רק אם שויכה אליהן.
    צפייה לא נבדקת כאן: מזכירה רואה את כל המוסד (sees_whole_institution)."""
    if owner_id is None:
        return False
    if has_role(user, Role.coordinator) and owner_id in acting_ids(db, user):
        return True
    return secretary_serves(db, user, owner_id, served)


def require_act_for(db: Session, user: User, owner_id: int | None) -> None:
    """403 עם "האירוע שייך למרכזת שאינה משויכת אלייך" כשמזכירה מנסה לפעול בשם מרכזת שאינה שלה."""
    if not can_act_for(db, user, owner_id):
        forbid(NOT_ASSIGNED)


# ---------- סינון לפי תחום אחריות (משימה 004, אפיון טכנולוגי 3.2) ----------

def sees_whole_institution(user: User) -> bool:
    """מזכירות ותפקיד-על רואות את כל המוסד."""
    return is_secretary(user) or has_role(user, Role.super_role)


def _scope_condition(db: Session, user: User, subject_col, owner_col):
    """None = בלי הגבלה. אחרת תנאי SQL: המקצוע שלה, ואם אין לשורה מקצוע – האירוע שלה (או של מי שהיא מחליפה)."""
    if sees_whole_institution(user):
        return None
    if not has_role(user, Role.coordinator) or (subject_col is None and owner_col is None):
        return false()
    conds = []
    if subject_col is not None:
        conds.append(subject_col.in_(my_subject_ids(db, user)))
    if owner_col is not None:
        mine = owner_col.in_(acting_ids(db, user))
        conds.append(and_(subject_col.is_(None), mine) if subject_col is not None else mine)
    return or_(*conds)


def scope_filter(db: Session, user: User, query: Query, *, subject_col=None, owner_col=None) -> Query:
    """מסננת שאילתה לפי תחומי האחריות של המשתמשת המחוברת.

    מזכירה ותפקיד-על: הכול. מרכזת: שורות של המקצועות שלה (subject_col), ושורות בלי מקצוע של אירועים
    שלה (owner_col). כל תפקיד אחר: רשימה ריקה (לתלמידה יש נקודות קצה משלה תחת /api/student).
    """
    cond = _scope_condition(db, user, subject_col, owner_col)
    return query if cond is None else query.filter(cond)


def in_scope(db: Session, user: User, subject_id: int | None, owner_id: int | None = None) -> bool:
    """אותו כלל כמו scope_filter, לפריט בודד (צפייה)."""
    return sees_whole_institution(user) or in_coordinator_scope(db, user, subject_id, owner_id)


def in_coordinator_scope(db: Session, user: User, subject_id: int | None, owner_id: int | None = None,
                         scope: "ManageScope | None" = None) -> bool:
    """לפעולות שהן של מרכזת המקצוע בלבד (סגירת חובה, זכאות): בלי ההרחבה של מזכירות ותפקיד-על.
    scope – מ-manage_scope, כשבודקים הרבה שורות ברצף (FIX76)."""
    if not has_role(user, Role.coordinator):
        return False
    if subject_id is not None:
        return subject_id in (scope.subjects if scope else my_subject_ids(db, user))
    return owner_id is not None and owner_id in (scope.acting if scope else acting_ids(db, user))


# ---------- אירועים ----------

def is_kodesh_domain(event: Event) -> bool:
    return event.group_type in (GroupType.home_class, GroupType.institution)


def created_on_behalf(event: Event) -> bool:
    return event.typed_by_id is not None and event.typed_by_id != event.owner_id


def is_hidden_draft(user: User, event: Event) -> bool:
    """מועד לא סופי הוא טיוטה פרטית (עסקי §5.1.2): רק בעלת האירוע, ומי שהקלידה אותו בשמה (החלטה 405)."""
    return event.status == EventStatus.draft and user.id not in (event.owner_id, event.typed_by_id)


def require_visible_event(user: User, event: Event) -> None:
    """טיוטה פרטית של אחרת: 404, גם בפעולה ולא רק בצפייה, כדי שלא יידעו שהיא קיימת (החלטה 985)."""
    if is_hidden_draft(user, event):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "האירוע לא נמצא")


@dataclass(frozen=True)
class ManageScope:
    """acting_ids ו-my_subject_ids של המשתמשת, מחושבים פעם אחת לבקשה – לרשימות שבודקות הרשאה לכל אירוע (FIX76)."""
    acting: frozenset[int]
    subjects: frozenset[int]
    served: frozenset[int] = frozenset()  # המרכזות ששויכו אליה כמזכירה (U5, #412)


def manage_scope(db: Session, user: User) -> ManageScope:
    acting = acting_ids(db, user)
    subjects = my_subject_ids(db, user, acting) if has_role(user, Role.coordinator) else set()
    return ManageScope(frozenset(acting), frozenset(subjects), frozenset(served_coordinator_ids(db, user)))


def can_manage_event(db: Session, user: User, event: Event, scope: ManageScope | None = None) -> bool:
    """מי רשאית לשנות, לבטל ולאשר התנגשות באירוע. scope – מ-manage_scope, כשבודקים הרבה אירועים ברצף
    (רשימות FIX76, ובקשות האישור במסך הבית של FIX75)."""
    if has_role(user, Role.coordinator):
        if event.owner_id in (scope.acting if scope else acting_ids(db, user)):
            return True
        if is_kodesh(user) and is_kodesh_domain(event):
            return True  # אירועי כיתות אם וכל המוסד שייכים לברכה ופסי יחד
        if event.subject_id and event.subject_id in (scope.subjects if scope else my_subject_ids(db, user)):
            return True  # מקצוע שהועבר אליה
    if is_secretary(user) and created_on_behalf(event) and secretary_serves(
            db, user, event.owner_id, scope.served if scope else None):
        return True  # מזכירה: אירוע שהקלידה מזכירה בשם מרכזת, ורק של מרכזת ששויכה אליה (U5, #412)
    return False


def acting_for(db: Session, user: User, event: Event) -> User:
    """בשם מי user פועלת באירוע שהיא מנהלת (can_manage_event), החלטה 535.

    בזכות עצמה: בעלת האירוע, השותפה לקודש (בעלות משותפת), ומרכזת שהמקצוע הועבר אליה. בשם אחרת: מחליפה –
    בשם מי שהיא מחליפה, ומזכירה – בשם בעלת האירוע.
    """
    if user.id == event.owner_id or (is_kodesh(user) and is_kodesh_domain(event)):
        return user
    coordinator = event.subject.coordinator if event.subject else None
    if has_role(user, Role.coordinator) and coordinator is not None:
        if coordinator.id == user.id:
            return user
        acting = acting_ids(db, user)
        if event.owner_id not in acting and coordinator.id in acting:
            return coordinator
    return event.owner


def manageable_events(db: Session, user: User, query: Query) -> Query:
    """אותו כלל כמו can_manage_event, כתנאי SQL לרשימות ("האירועים שלי"): האירועים שלה (ושל מי שהיא
    מחליפה), אירועי כיתות אם וכל המוסד לברכה ולפסי, אירועים במקצועות שלה, ולמזכירה – מה שנוצר בשם מרכזת
    ששויכה אליה (U5)."""
    conds = [Event.owner_id.in_(acting_ids(db, user))]
    if has_role(user, Role.coordinator):
        if is_kodesh(user):
            conds.append(Event.group_type.in_([GroupType.home_class, GroupType.institution]))
        subjects = my_subject_ids(db, user)
        if subjects:
            conds.append(Event.subject_id.in_(subjects))
    if is_secretary(user):
        on_behalf = and_(Event.typed_by_id.isnot(None), Event.typed_by_id != Event.owner_id)
        if not serves_all(user):
            on_behalf = and_(on_behalf, Event.owner_id.in_(served_coordinator_ids(db, user)))
        conds.append(on_behalf)
    return query.filter(or_(*conds))


def can_view_results(db: Session, user: User, event: Event, scope: ManageScope | None = None) -> bool:
    """נוכחות ותוצאות של מבחן (020): מזכירה – כל מבחן; מרכזת – מבחן שהיא מנהלת או במקצוע שלה.
    תפקיד-על לבדו לא מספיק. הלקוח מציג את הלשונית לפי אותו כלל (FIX67, החלטה 1371)."""
    return (is_secretary(user) or can_manage_event(db, user, event, scope)
            or (event.subject_id is not None
                and event.subject_id in (scope.subjects if scope else my_subject_ids(db, user))))


def can_enter_results(db: Session, user: User, event: Event, scope: ManageScope | None = None) -> bool:
    """הזנה ותיקון של נוכחות ותוצאות (020, U1): מרכזת – כמו בצפייה; מזכירה – רק במבחן של מרכזת ששויכה
    אליה (U5, #412). מזכירה שאינה משויכת רואה את הטבלה, אבל לא משנה אותה."""
    if has_role(user, Role.coordinator) and (
            can_manage_event(db, user, event, scope)
            or (event.subject_id is not None
                and event.subject_id in (scope.subjects if scope else my_subject_ids(db, user)))):
        return True
    return secretary_serves(db, user, event.owner_id, scope.served if scope else None)


def can_upload_form(db: Session, user: User, event: Event, scope: ManageScope | None = None) -> bool:
    """טופס מבחן השלמה: מרכזת המקצוע (או בעלת המבחן כשאין לו מקצוע, כולל מחליפה) או מזכירה (עסקי §7.1.5),
    ומזכירה רק למבחן של מרכזת ששויכה אליה (U5, #412)."""
    return (secretary_serves(db, user, event.owner_id, scope.served if scope else None)
            or in_coordinator_scope(db, user, event.subject_id, event.owner_id, scope))


def full_event_view(db: Session, user: User, event: Event, scope: ManageScope | None = None) -> bool:
    """צפייה מלאה (כולל הערות פנימיות, קבצים ושמות). אחרת – רק פרטי תכנון."""
    if is_secretary(user) or has_role(user, Role.super_role):
        return True
    return can_manage_event(db, user, event, scope)


def can_download_file(db: Session, user: User, f) -> bool:
    """הורדת קובץ (משימה 009). תלמידות לא מקבלות קבצים (אפיון עסקי: חלונית פרטי אירוע).

    מזכירות ותפקיד-על: הכול. מי שהעלתה: את הקובץ שלה. קובץ מצורף לאירוע: מי שיש לה צפייה מלאה באירוע.
    טופס מבחן להשלמה: כל הצוות, כמו הצפייה בטופס עצמו (GET /events/{id}/makeup-form).
    קובץ שמצורף רק לטיוטות פרטיות של אחרת: 404 לכולן, גם למזכירה ולתפקיד-על (require_visible_event, החלטה 985).
    זה כולל טופס השלמה של טיוטה פרטית (FIX61, החלטה 1310): גם הצפייה בטופס עצמו מחזירה להן 404.
    """
    from .models import EventFile, MakeupForm
    if not has_role(user, *STAFF):
        return False
    if f.uploaded_by_id == user.id:
        return True
    form_events = db.query(Event).join(MakeupForm, MakeupForm.event_id == Event.id).filter(MakeupForm.file_id == f.id).all()
    if any(not is_hidden_draft(user, e) for e in form_events):
        return True
    events = db.query(Event).join(EventFile, EventFile.event_id == Event.id).filter(EventFile.file_id == f.id).all()
    visible = [e for e in events if not is_hidden_draft(user, e)]
    if (events or form_events) and not visible:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "הקובץ לא נמצא")
    if sees_whole_institution(user):
        return True
    return any(full_event_view(db, user, e) for e in visible)


def allowed_groups(db: Session, user: User, event_type: EventType | None = None) -> set[tuple[str, int | None]]:
    """הקבוצות שהמשתמשת רשאית ליצור להן אירוע."""
    from .models import HomeClass
    groups: set[tuple[str, int | None]] = set()
    if not has_role(user, Role.coordinator):
        return groups
    groups |= {(GroupType.specialization.value, sid) for sid in my_specialization_ids(db, user)}
    if is_kodesh(user):
        groups |= {(GroupType.home_class.value, h.id) for h in db.query(HomeClass).all()}
        if event_type is None or event_type not in (EventType.internal_exam, EventType.external_exam):
            groups.add((GroupType.institution.value, None))
    return groups


def can_use_group(db: Session, user: User, group_type: GroupType, group_id: int | None,
                  event_type: EventType | None = None) -> bool:
    gid = None if group_type == GroupType.institution else group_id
    return (group_type.value, gid) in allowed_groups(db, user, event_type)


def forbid(msg: str = "אין הרשאה לפעולה הזו"):
    raise HTTPException(status.HTTP_403_FORBIDDEN, msg)


def bad(msg: str):
    raise HTTPException(status.HTTP_400_BAD_REQUEST, msg)
