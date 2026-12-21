"""התחברות, "מי אני", התראות, נתוני בסיס, ניהול משתמשות (משימות 003, 005, 007, אפיון הרשאות)."""
from datetime import timedelta
from typing import Any

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy.orm import Session, selectinload

from ..clock import now, today
from ..config import settings
from ..services import app_settings, approvals, auth_security, catalog, coordinator_prefs
from ..services import postpone_details, secretary_assignment
from ..db import get_db
from ..models import (
    Availability, Channel, Event, EventStatus, HomeClass, Notification, Perm, Role, Specialization, Student,
    GroupType, StudentSpecialization, StudentStatus, Subject, User, Debt, PostponeRequest,
)
from ..security import (
    STAFF, bad, create_token, forbid, get_current_user, has_role, hash_password,
    find_login_user, is_secretary, login_block_reason, needs_rehash, my_specialization_ids, my_subject_ids,
    require_roles, verify_password, verify_password_or_dummy,
    allowed_groups,
)
from ..serializers import student_out, user_out
from ..services import bus
from ..services.groups import STUDENT_DISPLAY, GroupNames, group_students
from ..services.history import changed_fields, record
from ..services.lifecycle import membership_impact
from ..services.notify import notify, users_with
from ..services.input_rules import (
    FirstName, FullName, GraduationYear, LastName, StudentEmail, StudentPhone, UserEmail, UserPerms, UserPhone,
    UserRoles, Username,
)
from ..services.util import hebrew_year_name, normalize_national_id, plural_he, valid_national_id

router = APIRouter()


# ---------------- התחברות ----------------

class LoginIn(BaseModel):
    username: str  # ת"ז לתלמידה, מייל לצוות (או שם משתמשת של אב הטיפוס)
    password: str


def _client_address(request: Request) -> str | None:
    """מזהה הלקוחה להגבלת הקצב (FIX58, החלטה 1280).

    ב-Render הכתובת נלקחת מהכותרת CLIENT_IP_HEADER (CF-Connecting-IP), ש-Cloudflare קובע ויש בה כתובת אחת.
    X-Forwarded-For לא מתאים: את ראש הרשימה יכולה לכתוב מי ששולחת את הבקשה (וזו הכתובת ש-uvicorn שם
    ב-request.client), ובסופה עלולה להיות כתובת של פרוקסי שמשותפת לכולן.
    """
    if settings.client_ip_header:
        address = request.headers.get(settings.client_ip_header, "").strip()
        if address:
            return address
    return request.client.host if request.client else None


@router.post("/auth/login")
def login(body: LoginIn, request: Request, db: Session = Depends(get_db)):
    auth_security.check_rate("login", _client_address(request), db)
    u = find_login_user(db, body.username)
    if u is not None:
        u = auth_security.lock_row(db, u)  # בקשות מקבילות לאותו חשבון – אחת אחרי השנייה (FIX58)
    # נעילה (משימה 107): נבדקת לפני הסיסמה, ונראית אותו דבר גם למזהה שלא קיים
    auth_security.ensure_not_locked(db, u, body.username)
    # גם בלי משתמשת Argon2 רץ, כדי שזמן התגובה לא יגלה מי רשומה (החלטה 151, FIX58)
    ok = verify_password_or_dummy(body.password, u.password_hash if u is not None else None)
    if u is None or not ok:
        auth_security.register_failure(db, u, body.username)
        raise HTTPException(401, "פרטי הכניסה או הסיסמה שגויים")
    auth_security.register_success(u)
    if needs_rehash(u.password_hash):
        u.password_hash = hash_password(body.password)
    reason = login_block_reason(u)
    if reason == "graduate":
        db.commit()
        raise HTTPException(403, f"הגישה למערכת הסתיימה. לפרטים אפשר לפנות למזכירות בטלפון {settings.secretary_phone}")
    if reason:
        db.commit()
        raise HTTPException(403, reason)
    from ..services.school_calendar import school_year_bounds
    sy = school_year_bounds(today())[0].year  # שנת הלימודים (תשפ"ז מתחילה בספטמבר 2026)
    first_in_year = u.first_login_year != sy
    u.first_login_year = sy
    prev = u.last_login_at
    u.last_login_at = now()
    db.commit()
    # FIX70 (#358, החלטה 1423): שם השנה העברית מחושב מהתאריך, לבאנר "ברוכה הבאה לשנת ..." – לא קבוע בלקוח
    return {"token": create_token(u), "user": me_payload(db, u), "previous_login": prev.isoformat() if prev else None,
            "first_in_year": first_in_year, "school_year_name": hebrew_year_name(sy)}


class ChangePasswordIn(BaseModel):
    current_password: str
    new_password: str


@router.post("/auth/change-password")
def change_password(body: ChangePasswordIn, request: Request, user: User = Depends(get_current_user),
                    db: Session = Depends(get_db)):
    """החלפת סיסמה. חובה בכניסה הראשונה עם סיסמה זמנית (משימה 107).

    ניחוש הסיסמה הנוכחית נספר כמו בהתחברות: הגבלת קצב, ונעילה אחרי auth.lockout_attempts (FIX58, החלטה 1281).
    """
    auth_security.check_rate("change-password", _client_address(request), db)
    user = auth_security.lock_row(db, user)
    auth_security.ensure_not_locked(db, user, user.username)
    if not verify_password(body.current_password, user.password_hash):
        auth_security.register_failure(db, user, user.username)  # בסף: נעילה ו-423
        bad("הסיסמה הנוכחית שגויה")
    problem = auth_security.password_problem(db, body.new_password, body.current_password)
    if problem:
        bad(problem)
    auth_security.set_password(user, body.new_password, temporary=False)
    record(db, "user", user.id, "החלפת סיסמה", actor=user)
    db.commit()
    return {"ok": True, "user": me_payload(db, user)}


class ForgotPasswordIn(BaseModel):
    email: str = ""


@router.post("/auth/reset-request")
def forgot_password(body: ForgotPasswordIn, request: Request, background: BackgroundTasks,
                    db: Session = Depends(get_db)):
    """שכחתי סיסמה – צוות: קישור במייל. התשובה זהה תמיד, כדי לא לגלות מי רשומה (משימה 107).

    הקישור והמייל נוצרים אחרי שהתשובה נשלחה, כדי שגם זמן התגובה לא יגלה מי רשומה (FIX58, החלטה 1280).
    """
    auth_security.check_rate("forgot", _client_address(request), db)
    u = auth_security.staff_by_email(db, body.email)
    if u is not None:
        background.add_task(_send_reset_link, u.id)
    return {"ok": True, "message": auth_security.FORGOT_MESSAGE}


def _send_reset_link(user_id: int) -> None:
    """רצה אחרי התשובה, בחיבור משלה למסד."""
    from ..db import SessionLocal
    with SessionLocal() as db:
        u = db.get(User, user_id)
        if u is None or not u.active:
            return
        raw = auth_security.create_reset_token(db, u)
        auth_security.send_reset_email(db, u, raw)
        record(db, "user", u.id, "בקשת קישור לאיפוס סיסמה", actor=None)
        db.commit()


class ResetPasswordIn(BaseModel):
    token: str
    new_password: str


@router.post("/auth/reset")
def reset_password(body: ResetPasswordIn, request: Request, db: Session = Depends(get_db)):
    auth_security.check_rate("reset", _client_address(request), db)
    u = auth_security.consume_reset_token(db, body.token)
    if u is None:
        db.rollback()
        bad(auth_security.BAD_LINK_MESSAGE)
    problem = auth_security.password_problem(db, body.new_password)
    if problem:
        db.rollback()  # הקישור לא נוצל – אפשר לנסות שוב עם סיסמה אחרת
        bad(problem)
    auth_security.set_password(u, body.new_password, temporary=False)
    record(db, "user", u.id, "איפוס סיסמה בקישור", actor=u)
    db.commit()
    return {"ok": True}


def me_payload(db: Session, u: User) -> dict:
    d = user_out(u)
    d["must_change_password"] = bool(u.must_change_password)
    d["settings"] = u.settings or {}
    d["subjects"] = [{"id": s.id, "name": s.name} for s in db.query(Subject).filter(Subject.id.in_(my_subject_ids(db, u))).all()]
    d["specializations"] = [{"id": s.id, "name": s.name, "color": s.color}
                            for s in db.query(Specialization).filter(Specialization.id.in_(my_specialization_ids(db, u))).all()]
    groups = []
    names = GroupNames(db)  # כל השמות בשאילתה אחת לסוג, לא שאילתה לכל כיתה (FIX77)
    for gt, gid in sorted(allowed_groups(db, u), key=lambda x: (x[0], x[1] or 0)):
        groups.append({"group_type": gt, "group_id": gid, "name": names(gt, gid)})
    d["groups"] = groups
    av = db.query(Availability).filter(Availability.user_id == u.id, Availability.unavailable_until >= today()).first()
    d["unavailable"] = {"until": av.unavailable_until.isoformat(), "substitute": av.substitute.full_name} if av else None
    subbing = []
    for a in db.query(Availability).filter(Availability.substitute_id == u.id, Availability.unavailable_until >= today()).all():
        subbing.append({"name": db.get(User, a.user_id).full_name, "until": a.unavailable_until.isoformat()})
    d["substituting"] = subbing
    if u.student:
        d["student"] = student_out(u.student)
    d["secretary_phone"] = settings.secretary_phone
    d["postpone_reasons"] = list(app_settings.get("postponement.reasons", db))
    d["postpone_detail_kinds"] = dict(postpone_details.DETAIL_KIND_BY_REASON)
    # ניתוק אחרי חוסר פעילות (החלטה 92): רק לתלמידה, כי היא נכנסת ממחשבים משותפים
    idle = app_settings.get("auth.student_idle_logout_minutes", db) if "student" in d.get("roles", []) else None
    d["idle_logout_minutes"] = idle or None
    d["coordinator_setup_needed"] = coordinator_prefs.setup_needed(db, u)  # כניסה ראשונה של מרכזת (R2, #241)
    return d


@router.get("/me")
def me(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return me_payload(db, user)


class SettingsIn(BaseModel):
    settings: dict


@router.put("/me/settings")
def save_settings(body: SettingsIn, user: User = Depends(require_roles(*STAFF)), db: Session = Depends(get_db)):
    allowed = {"landing", "board_days", "sort", "collapsed", "board_filter", "board_view", "approval_email"}
    user.settings = {k: v for k, v in body.settings.items() if k in allowed}
    db.commit()
    return user.settings


# ---------------- ההגדרות האישיות של המרכזת (U2, #185) ----------------
# כל מרכזת רואה ומשנה רק את שלה: אין מזהה משתמשת בכתובת, וכל תפקיד אחר מקבל 403 (החלטה 567).

class CoordinatorPrefsIn(BaseModel):
    values: dict[str, Any]


@router.get("/me/coordinator-settings")
def my_coordinator_settings(user: User = Depends(require_roles(Role.coordinator)), db: Session = Depends(get_db)):
    return coordinator_prefs.listing(db, user)


@router.put("/me/coordinator-settings")
def save_my_coordinator_settings(body: CoordinatorPrefsIn, user: User = Depends(require_roles(Role.coordinator)),
                                 db: Session = Depends(get_db)):
    try:
        coordinator_prefs.set_values(db, user, body.values, actor=user)
    except coordinator_prefs.PrefError as exc:
        db.rollback()
        bad(str(exc))
    db.commit()
    return coordinator_prefs.listing(db, user)


@router.post("/me/coordinator-settings/onboarding")
def complete_my_onboarding(body: CoordinatorPrefsIn, user: User = Depends(require_roles(Role.coordinator)),
                           db: Session = Depends(get_db)):
    """הכניסה הראשונה (R2, #241): שומרת את הבחירות וסוגרת את המסך. פעם אחת בחיי החשבון (ט62)."""
    try:
        coordinator_prefs.complete_setup(db, user, body.values)
    except coordinator_prefs.PrefError as exc:
        db.rollback()
        bad(str(exc))
    db.commit()
    return coordinator_prefs.listing(db, user)


# ---------------- המזכירות של המרכזת (U5, #412) ----------------

class SecretariesIn(BaseModel):
    secretary_ids: list[int] = []  # ריק = בלי מזכירה: המרכזת עושה את העבודה בעצמה


@router.get("/me/secretaries")
def my_secretaries(user: User = Depends(require_roles(Role.coordinator)), db: Session = Depends(get_db)):
    """המזכירות שפועלות בשמי, ומי אפשר לבחור. כל מרכזת – רק שלה (בלי מזהה בכתובת)."""
    return secretary_assignment.view(db, user)


@router.put("/me/secretaries")
def save_my_secretaries(body: SecretariesIn, user: User = Depends(require_roles(Role.coordinator)),
                        db: Session = Depends(get_db)):
    secretary_assignment.set_secretaries(db, user, body.secretary_ids, actor=user)
    db.commit()
    return secretary_assignment.view(db, user)


# ---------------- זמינות ומחליפה (072) ----------------

class AvailabilityIn(BaseModel):
    until: str | None = None
    substitute_id: int | None = None


@router.put("/me/availability")
def set_availability(body: AvailabilityIn, user: User = Depends(require_roles(Role.coordinator)),
                     db: Session = Depends(get_db)):
    """"לא זמינה עד" ומחליפה (072). המימוש: services/approvals.set_availability (E4)."""
    from datetime import date
    until = None
    if body.until:
        try:
            until = date.fromisoformat(body.until)
        except ValueError:
            bad("תאריך לא תקין")
    approvals.set_availability(db, user, until, body.substitute_id)
    db.commit()
    return {"ok": True}


# ---------------- התראות (007, 095) ----------------

def _notif_out(n: Notification) -> dict:
    return {"id": n.id, "kind": n.kind, "title": n.title, "body": n.body, "link": n.link, "read": n.read,
            "urgent": n.urgent, "created_at": n.created_at.isoformat(), "action_label": n.action_label,
            "needs_action": n.needs_action, "handled_at": n.handled_at.isoformat() if n.handled_at else None}


# הנתיבים תחת /me הם השמות מהאפיון הטכנולוגי (§7.2, §10). הנתיבים הישנים נשארים ללקוח הקיים.
@router.get("/notifications")
@router.get("/me/notifications")
def my_notifications(archive: bool = False, unread: bool = False, user: User = Depends(get_current_user),
                     db: Session = Depends(get_db)):
    """ההתראות שלי (רק של המשתמשת המחוברת) ומספר שלא נקראו."""
    q = db.query(Notification).filter(Notification.user_id == user.id, Notification.channel == Channel.in_app)
    if unread:
        q = q.filter(Notification.read.is_(False))
    elif archive:
        q = q.filter(Notification.read.is_(True), Notification.created_at >= now() - timedelta(days=30))
    items = q.order_by(Notification.created_at.desc()).limit(200).all()
    unread_count = db.query(Notification).filter(Notification.user_id == user.id, Notification.channel == Channel.in_app,
                                                 Notification.read.is_(False)).count()
    return {"items": [_notif_out(n) for n in items], "unread": unread_count,
            "since": user.updates_read_at.isoformat() if user.updates_read_at else None}


@router.post("/notifications/{nid}/read")
@router.post("/me/notifications/{nid}/read")
def read_one(nid: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    n = db.get(Notification, nid)
    if n is None or n.user_id != user.id:
        raise HTTPException(404, "לא נמצא")
    n.read = True
    db.commit()
    return {"ok": True}


@router.post("/me/notifications/{nid}/handled")
def mark_handled(nid: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """"טופל" על התראה שדורשת טיפול (משימה 015, החלטה 144). רק בעלת ההתראה. בלי זה היא חוזרת בסיכום היומי."""
    n = db.get(Notification, nid)
    if n is None:
        raise HTTPException(404, "לא נמצא")
    if n.user_id != user.id:
        forbid()
    if not n.needs_action:
        bad("ההתראה הזו לא דורשת טיפול")
    if n.handled_at is None:
        n.handled_at, n.handled_by_id = now(), user.id
    n.read = True
    db.commit()
    return {"ok": True, "handled_at": n.handled_at.isoformat()}


@router.post("/notifications/read-all")
@router.post("/me/notifications/read-all")
def read_all(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    db.query(Notification).filter(Notification.user_id == user.id, Notification.read.is_(False)).update({"read": True})
    user.updates_read_at = now()
    db.commit()
    return {"ok": True}


# ---------------- נתוני בסיס (002) ----------------

@router.get("/basedata")
def basedata(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    # ההתמחויות של המרכזות והמרכזת של כל מקצוע נטענות יחד, לא שאילתה לכל אחת (FIX77, החלטה 1490)
    coords = users_with(db, Role.coordinator, options=(selectinload(User.specializations),))
    return {
        "home_classes": [{"id": h.id, "name": h.name} for h in db.query(HomeClass).order_by(HomeClass.name).all()],
        # גם מה שהורד מהבחירה (active=false), בשביל השמות במבחנים הישנים; הטפסים מסננים (החלטה 1431)
        "specializations": [{"id": s.id, "name": s.name, "color": s.color, "active": s.active}
                            for s in db.query(Specialization).order_by(Specialization.name).all()],
        "subjects": [{"id": s.id, "name": s.name, "specialization_id": s.specialization_id,
                      "coordinator_id": s.coordinator_id, "coordinator": s.coordinator.full_name if s.coordinator else None,
                      "is_kodesh": s.is_kodesh, "active": s.active}
                     for s in db.query(Subject).options(selectinload(Subject.coordinator)).order_by(Subject.name).all()],
        "coordinators": [{"id": u.id, "name": u.full_name, "phone": u.phone, "kodesh": u.has_perm(Perm.kodesh),
                          "specialization_ids": [s.id for s in u.specializations]} for u in coords]
        if has_role(user, *STAFF) else [],
    }


@router.get("/groups/{group_type}/{group_id}/students")
def group_students_api(group_type: GroupType, group_id: int, user: User = Depends(require_roles(*STAFF)),
                       db: Session = Depends(get_db)):
    # ערך לא מוכר בכתובת: 422 בפורמט האחיד, ולא 500 (FIX58)
    return [student_out(s, with_contact=False)
            for s in group_students(db, group_type, group_id or None, for_display=True)]


@router.get("/students")
def list_students(q: str = "", status: StudentStatus | None = None, home_class_id: int | None = None,
                  specialization_id: int | None = None,
                  user: User = Depends(require_roles(*STAFF)), db: Session = Depends(get_db)):
    query = db.query(Student).options(*STUDENT_DISPLAY)
    if status:
        query = query.filter(Student.status == status)
    if home_class_id:
        query = query.filter(Student.home_class_id == home_class_id)
    if specialization_id:
        query = query.join(StudentSpecialization).filter(StudentSpecialization.specialization_id == specialization_id)
    if q:
        # כל מילה בחיפוש חייבת להתאים לשם הפרטי, לשם המשפחה או לת"ז (שם מלא "שרה כהן" וגם ת"ז מלאה או חלקית)
        for word in q.split():
            like = f"%{word}%"
            query = query.filter((Student.first_name.ilike(like)) | (Student.last_name.ilike(like)) |
                                 (Student.national_id.ilike(like)))
    return [student_out(s, with_contact=is_secretary(user)) for s in query.order_by(Student.last_name, Student.first_name).limit(500).all()]


class StudentIn(BaseModel):
    """קלט תלמידה. בדיקות תקינות ואורכי עמודות ב-`services/input_rules.py` (QA397/QA398): שגיאה היא 400 בעברית."""
    first_name: FirstName
    last_name: LastName
    national_id: str
    phone: StudentPhone = None
    email: StudentEmail = None
    home_class_id: int | None = None
    specialization_ids: list[int] = []
    graduation_year: GraduationYear = None
    stop_reminders: bool | None = None


@router.post("/students/impact")
def student_impact(body: StudentIn, student_id: int | None = None,
                   user: User = Depends(require_roles(Role.secretary)), db: Session = Depends(get_db)):
    """הצגת השפעה לפני שמירת שיוך."""
    if student_id is None:
        return {"events_added": 0, "events_removed": 0, "clashes": []}
    s = db.get(Student, student_id)
    if s is None:
        raise HTTPException(404, "לא נמצא")
    return membership_impact(db, s, body.home_class_id, set(body.specialization_ids))


@router.post("/students")
def create_student(body: StudentIn, user: User = Depends(require_roles(Role.secretary)), db: Session = Depends(get_db)):
    nid = _checked_national_id(body.national_id)
    if db.query(Student).filter(Student.national_id == nid).first():
        bad("כבר קיימת תלמידה עם ת\"ז זו")
    s = Student(first_name=body.first_name, last_name=body.last_name, national_id=nid,
                phone=body.phone, email=body.email, graduation_year=body.graduation_year)
    db.add(s)
    db.flush()
    record(db, "student", s.id, "הוספת תלמידה", actor=user)
    # כיתת האם נקבעת רק כאן, כדי שתיחשב הצטרפות ותפרסם GroupMembershipChanged (החלטה 83)
    _set_membership(db, s, body.home_class_id, body.specialization_ids, user)
    db.commit()
    return student_out(s)


@router.post("/students/{sid}/reset-password")
def reset_student_password(sid: int, user: User = Depends(require_roles(Role.secretary)),
                           db: Session = Depends(get_db)):
    """איפוס סיסמה לתלמידה בידי המזכירות (משימה 107; לתלמידות אין בהכרח מייל).

    נוצרת סיסמה זמנית אקראית, שמוצגת פעם אחת למזכירה ולא נשמרת. בכניסה הבאה התלמידה חייבת להחליף אותה.
    האיפוס גם משחרר נעילה. לתלמידה בלי חשבון – נפתח חשבון.
    """
    s = db.get(Student, sid)
    if s is None:
        raise HTTPException(404, "לא נמצא")
    if s.status != StudentStatus.active:
        bad("בוגרת לא נכנסת למערכת, ולכן אין לה סיסמה")
    temp = auth_security.temp_password()
    u = db.query(User).filter(User.student_id == s.id).first()
    if u is None:
        u = User(username=f"student-{s.national_id}", full_name=s.full_name, password_hash="",
                 roles=[Role.student.value], student_id=s.id)
        db.add(u)
        db.flush()
        record(db, "user", u.id, "יצירת חשבון", actor=user, new={"roles": u.roles})
    auth_security.set_password(u, temp, temporary=True)
    record(db, "user", u.id, "איפוס סיסמה", actor=user)
    db.commit()
    return {"ok": True, "temp_password": temp, "login": s.national_id}


def _checked_national_id(raw: str) -> str:
    """ת"ז נבדקת לפי ספרת ביקורת ונשמרת כ-9 ספרות."""
    if not valid_national_id(raw):
        bad("מספר תעודת הזהות אינו תקין. בדקי את הספרות ונסי שוב")
    return normalize_national_id(raw)


def _membership_snapshot(s: Student) -> dict:
    return {"home_class_id": s.home_class_id, "specializations": sorted(x.id for x in s.specializations)}


def _set_membership(db: Session, s: Student, home_class_id, spec_ids, user):
    old = {("home_class", s.home_class_id)} if s.home_class_id else set()
    old |= {("specialization", x.id) for x in s.specializations}
    before = _membership_snapshot(s)
    # מזהה שלא קיים נדחה לפני כל שינוי, ולא נשלח ב-GroupMembershipChanged כאילו שויכה (FIX62, החלטה 1323)
    if home_class_id is not None and db.get(HomeClass, home_class_id) is None:
        bad("כיתת האם לא נמצאה")
    found = db.query(Specialization).filter(Specialization.id.in_(spec_ids or [])).all()
    if len(found) != len(set(spec_ids or [])):
        bad("התמחות לא נמצאה")
    s.home_class_id = home_class_id
    s.specializations = found
    new = {("home_class", home_class_id)} if home_class_id else set()
    new |= {("specialization", x.id) for x in found}
    db.flush()
    if old != new:
        old_diff, new_diff = changed_fields(before, _membership_snapshot(s))
        if new_diff:
            record(db, "student", s.id, "שינוי שיוך", actor=user, old=old_diff, new=new_diff)
        # אירוע פנימי "השיוך השתנה"
        bus.publish(db, bus.GroupMembershipChanged(student=s, joined=sorted(new - old, key=str),
                                                   left=sorted(old - new, key=str), actor=user))


# כל השדות שנערכים בפרטי תלמידה; כל שינוי בהם נרשם בהיסטוריה (החלטה 1180)
STUDENT_FIELDS = ("first_name", "last_name", "national_id", "phone", "email", "graduation_year", "stop_reminders")


@router.put("/students/{sid}")
def update_student(sid: int, body: StudentIn, user: User = Depends(require_roles(Role.secretary)),
                   db: Session = Depends(get_db)):
    s = db.get(Student, sid)
    if s is None:
        raise HTTPException(404, "לא נמצא")
    old = {f: getattr(s, f) for f in STUDENT_FIELDS}
    for f in ("first_name", "last_name", "phone", "email", "graduation_year"):
        setattr(s, f, getattr(body, f))
    if body.stop_reminders is not None:
        s.stop_reminders = body.stop_reminders
    nid = _checked_national_id(body.national_id)
    if nid != s.national_id:
        if db.query(Student).filter(Student.national_id == nid).first():
            bad("כבר קיימת תלמידה עם ת\"ז זו")
        s.national_id = nid
    old_diff, new_diff = changed_fields(old, {f: getattr(s, f) for f in STUDENT_FIELDS})
    if new_diff:
        record(db, "student", s.id, "עריכת פרטים", actor=user, old=old_diff, new=new_diff)
    _set_membership(db, s, body.home_class_id, body.specialization_ids, user)
    db.commit()
    return student_out(s)


# ---------------- ניהול משתמשות ורשימת מקצועות (תפקיד-על) ----------------

SUPER = require_roles(Role.super_role)


# ---------------- הגדרות מערכת (משימה 106; אפיון טכנולוגי §14) ----------------
# תפקיד admin = תפקיד-על (DECISIONS.md, החלטה 73)

class SettingIn(BaseModel):
    value: Any = None


# FIX36 (#289, החלטה 1060): גם מזכירה, אבל רק להגדרות שב-app_settings.SECRETARY_EDITABLE (צינתוק סוף השנה)
SETTINGS_EDITORS = require_roles(Role.super_role, Role.secretary)


@router.get("/settings")
def settings_list(user: User = Depends(SETTINGS_EDITORS), db: Session = Depends(get_db)):
    return [x for x in app_settings.listing(db) if app_settings.can_edit(user, x["key"])]


@router.put("/settings/{key}")
def settings_update(key: str, body: SettingIn, user: User = Depends(SETTINGS_EDITORS), db: Session = Depends(get_db)):
    if key not in app_settings.REGISTRY:
        raise HTTPException(404, "הגדרה לא מוכרת")
    if not app_settings.can_edit(user, key):
        forbid()
    try:
        app_settings.set_value(db, key, body.value, actor=user)
    except app_settings.SettingError as exc:
        db.rollback()
        raise HTTPException(422, str(exc))
    db.commit()
    return next(x for x in app_settings.listing(db) if x["key"] == key)


@router.get("/admin/users")
def admin_users(user: User = Depends(SUPER), db: Session = Depends(get_db)):
    out = []
    by_coord, by_sec = secretary_assignment.assignment_map(db)
    for u in db.query(User).order_by(User.full_name).all():
        if u.has(Role.student):
            continue
        d = user_out(u)
        # שיוך מזכירות למרכזות (U5, #412): למרכזת – המזכירות שלה; למזכירה – המרכזות שלה
        d["secretary_ids"] = by_coord.get(u.id, [])
        d["coordinator_ids"] = by_sec.get(u.id, [])
        d["subjects"] = [s.name for s in db.query(Subject).filter(Subject.coordinator_id == u.id).all()]
        d["specialization_ids"] = [s.id for s in u.specializations]
        out.append(d)
    return out


class UserIn(BaseModel):
    """קלט משתמשת. בדיקות תקינות ואורכי עמודות ב-`services/input_rules.py` (QA397/QA398): שגיאה היא 400 בעברית."""
    username: Username
    full_name: FullName
    password: str | None = None
    roles: UserRoles
    perms: UserPerms = []
    phone: UserPhone = None
    email: UserEmail = None
    specialization_ids: list[int] = []


def _notify_substitute_gone(db: Session, sub: User, what: str) -> None:
    """מי שבחרה את sub כמחליפה, וההיעדרות שלה עוד לא נגמרה, צריכה לבחור מחליפה אחרת."""
    for a in db.query(Availability).filter(Availability.substitute_id == sub.id,
                                           Availability.unavailable_until >= today()).all():
        notify(db, db.get(User, a.user_id), "substitute_gone", f"{sub.full_name} {what}. יש לבחור מחליפה אחרת",
               link="/settings")


def _notify_perm_change(db: Session, target: User, actor: User, what: str):
    notify(db, target, "perm_change", f"ההרשאות שלך עודכנו: {what}", channels=("in_app", "digest"))
    if target.id == actor.id:
        for u in users_with(db, Role.super_role):
            if u.id != actor.id:
                notify(db, u, "perm_change", f"{actor.full_name} שינתה הרשאות של עצמה: {what}")


@router.post("/admin/users")
def admin_create_user(body: UserIn, user: User = Depends(SUPER), db: Session = Depends(get_db)):
    if db.query(User).filter(User.username == body.username).first():
        bad("שם המשתמשת תפוס")
    email = (body.email or "").strip() or None
    if auth_security.email_taken(db, email):  # FIX48, החלטה 1170
        bad("המייל כבר רשום אצל משתמשת אחרת")
    if not body.password:
        bad("יש לקבוע סיסמה ראשונית")
    problem = auth_security.password_problem(db, body.password)  # FIX32, החלטה 1028
    if problem:
        bad(problem)
    # הסיסמה שנקבעת כאן היא זמנית: חובה להחליף בכניסה הראשונה (משימה 107)
    u = User(username=body.username, full_name=body.full_name, password_hash=hash_password(body.password),
             must_change_password=True, roles=[r for r in body.roles if r in Role._value2member_map_ and r != "student"],
             perms=[p for p in body.perms if p in Perm._value2member_map_], phone=body.phone, email=email)
    u.specializations = db.query(Specialization).filter(Specialization.id.in_(body.specialization_ids)).all()
    db.add(u)
    db.flush()
    record(db, "user", u.id, "יצירת חשבון", actor=user, new={"roles": u.roles, "perms": u.perms})
    db.commit()
    return user_out(u)


def _access_snapshot(u: User) -> dict:
    return {"roles": sorted(u.roles or []), "perms": sorted(u.perms or []),
            "specializations": sorted(s.id for s in u.specializations)}


@router.put("/admin/users/{uid}")
def admin_update_user(uid: int, body: UserIn, user: User = Depends(SUPER), db: Session = Depends(get_db)):
    u = db.get(User, uid)
    if u is None:
        raise HTTPException(404, "לא נמצא")
    if body.password:
        problem = auth_security.password_problem(db, body.password)  # FIX32, החלטה 1028
        if problem:
            bad(problem)
    email = (body.email or "").strip() or None
    if u.active and auth_security.email_taken(db, email, except_id=uid):  # FIX48, החלטה 1170
        bad("המייל כבר רשום אצל משתמשת אחרת")
    new_roles = [r for r in body.roles if r in Role._value2member_map_ and r != "student"]
    coordinator_removed = u.has(Role.coordinator) and Role.coordinator.value not in new_roles
    if coordinator_removed and db.query(Subject).filter(Subject.coordinator_id == uid).count():  # החלטה 1173
        bad("אי אפשר להסיר תפקיד מרכזת ממי שעדיין יש לה מקצועות. קודם מעבירים אותם")
    if Role.super_role.value in (u.roles or []) and Role.super_role.value not in new_roles:
        if len(users_with(db, Role.super_role)) <= 2:
            bad("במערכת צריכות להיות לפחות שתי בעלות תפקיד-על")
    old = _access_snapshot(u)
    old_details, new_details = changed_fields(
        {"full_name": u.full_name, "phone": u.phone, "email": u.email},
        {"full_name": body.full_name, "phone": body.phone, "email": email})
    u.full_name, u.phone, u.email = body.full_name, body.phone, email
    if new_details:
        record(db, "user", u.id, "עריכת פרטים", actor=user, old=old_details, new=new_details)
    u.roles = new_roles
    u.perms = [p for p in body.perms if p in Perm._value2member_map_]
    u.specializations = db.query(Specialization).filter(Specialization.id.in_(body.specialization_ids)).all()
    if body.password:
        auth_security.set_password(u, body.password, temporary=True)  # גם משחרר נעילה
        record(db, "user", u.id, "איפוס סיסמה", actor=user)
    old_diff, new_diff = changed_fields(old, _access_snapshot(u))
    if new_diff:
        record(db, "user", u.id, "שינוי הרשאות", actor=user, old=old_diff, new=new_diff)
        _notify_perm_change(db, u, user, "תפקידים, הרשאות או התמחויות")
    if coordinator_removed:
        _notify_substitute_gone(db, u, "כבר לא מרכזת")
    db.commit()
    return user_out(u)


@router.put("/admin/users/{uid}/secretaries")
def admin_set_secretaries(uid: int, body: SecretariesIn, user: User = Depends(SUPER), db: Session = Depends(get_db)):
    """תפקיד-על משייכת מזכירות למרכזת (U5, #412). רשימה ריקה = בלי מזכירה."""
    u = db.get(User, uid)
    if u is None:
        raise HTTPException(404, "לא נמצא")
    secretary_assignment.set_secretaries(db, u, body.secretary_ids, actor=user)
    db.commit()
    return secretary_assignment.view(db, u)


@router.post("/admin/users/{uid}/deactivate")
def admin_deactivate(uid: int, user: User = Depends(SUPER), db: Session = Depends(get_db)):
    u = db.get(User, uid)
    if u is None:
        raise HTTPException(404, "לא נמצא")
    if db.query(Subject).filter(Subject.coordinator_id == uid).count():
        bad("אי אפשר להשבית מרכזת שעדיין יש לה מקצועות. קודם מעבירים אותם")
    if u.has(Role.super_role) and len(users_with(db, Role.super_role)) <= 2:
        bad("במערכת צריכות להיות לפחות שתי בעלות תפקיד-על")
    u.active = False
    record(db, "user", u.id, "השבתת חשבון", actor=user)
    _notify_substitute_gone(db, u, "הושבתה")
    db.commit()
    return {"ok": True}


class SubjectIn(BaseModel):
    name: str
    specialization_id: int | None = None
    is_kodesh: bool = False


@router.post("/admin/subjects")
def admin_create_subject(body: SubjectIn, user: User = Depends(SUPER), db: Session = Depends(get_db)):
    s = Subject(name=body.name, specialization_id=body.specialization_id, is_kodesh=body.is_kodesh)
    db.add(s)
    db.flush()
    record(db, "subject", s.id, "הוספת מקצוע", actor=user)
    db.commit()
    return {"id": s.id}


class SpecIn(BaseModel):
    name: str
    color: str | None = None


@router.post("/admin/specializations")
def admin_create_spec(body: SpecIn, user: User = Depends(SUPER), db: Session = Depends(get_db)):
    s = Specialization(name=body.name, color=body.color)
    db.add(s)
    db.flush()
    record(db, "specialization", s.id, "הוספת התמחות", actor=user)
    db.commit()
    return {"id": s.id}


# עריכה והורדה מהבחירה (FIX71 #359, החלטה 1431) – הכללים ב-services/catalog.py

class SubjectEditIn(BaseModel):
    name: str
    specialization_id: int | None = None
    is_kodesh: bool = False


class ActiveIn(BaseModel):
    active: bool


def _get_or_404(db: Session, model, oid: int, what: str):
    obj = db.get(model, oid)
    if obj is None:
        raise HTTPException(404, f"{what} לא נמצא")
    return obj


@router.put("/admin/subjects/{sid}")
def admin_update_subject(sid: int, body: SubjectEditIn, user: User = Depends(SUPER), db: Session = Depends(get_db)):
    s = _get_or_404(db, Subject, sid, "המקצוע")
    catalog.edit_subject(db, s, body.name, body.specialization_id, body.is_kodesh, user)
    db.commit()
    return {"ok": True}


@router.post("/admin/subjects/{sid}/active")
def admin_subject_active(sid: int, body: ActiveIn, user: User = Depends(SUPER), db: Session = Depends(get_db)):
    """הורדת מקצוע מהבחירה (active=false) או החזרה. אי אפשר להוריד כשיש מבחנים עתידיים או חובות פתוחות."""
    s = _get_or_404(db, Subject, sid, "המקצוע")
    catalog.set_subject_active(db, s, body.active, user)
    db.commit()
    return {"ok": True}


@router.put("/admin/specializations/{sid}")
def admin_update_spec(sid: int, body: SpecIn, user: User = Depends(SUPER), db: Session = Depends(get_db)):
    s = _get_or_404(db, Specialization, sid, "ההתמחות")
    catalog.edit_spec(db, s, body.name, body.color, user)
    db.commit()
    return {"ok": True}


@router.post("/admin/specializations/{sid}/active")
def admin_spec_active(sid: int, body: ActiveIn, user: User = Depends(SUPER), db: Session = Depends(get_db)):
    """הורדת התמחות מהבחירה (active=false) או החזרה, באותם כללים כמו מקצוע."""
    s = _get_or_404(db, Specialization, sid, "ההתמחות")
    catalog.set_spec_active(db, s, body.active, user)
    db.commit()
    return {"ok": True}


class TransferIn(BaseModel):
    to_user_id: int


@router.post("/admin/subjects/{sid}/transfer")
def transfer_subject(sid: int, body: TransferIn, user: User = Depends(SUPER), db: Session = Depends(get_db)):
    """העברת מקצוע: מבחנים, בקשות ממתינות וחובות עוברים. טיוטות נשארות אצל הקודמת (5.2)."""
    subj = db.get(Subject, sid)
    to = db.get(User, body.to_user_id)
    if subj is None or to is None or not to.active or not to.has(Role.coordinator):  # החלטה 1172
        bad("מרכזת לא תקינה")
    frm_id = subj.coordinator_id
    subj.coordinator_id = to.id
    moved: set[int] = set()
    approvals_moved = 0
    if frm_id and frm_id != to.id:
        for e in db.query(Event).filter(Event.subject_id == sid, Event.owner_id == frm_id,
                                        Event.status != EventStatus.draft).all():
            e.owner_id = to.id
            moved.add(e.id)
            record(db, "event", e.id, "העברת מקצוע", actor=user, old={"owner_id": frm_id}, new={"owner_id": to.id})
        # הקולות עוברים (עם היסטוריה והודעה) ב-transfer_votes – FIX48, החלטה 1171
        approvals_moved = approvals.transfer_votes(db, moved, db.get(User, frm_id), to, user)
    debts = db.query(Debt).filter(Debt.subject_id == sid, Debt.status.in_(["open", "in_progress"])).count()
    pending_pp = db.query(PostponeRequest).join(Event).filter(Event.subject_id == sid, PostponeRequest.status == "pending").count()
    record(db, "subject", sid, "העברת מקצוע", actor=user, old={"coordinator_id": frm_id}, new={"coordinator_id": to.id})
    notify(db, to, "subject_transfer", f"המקצוע {subj.name} הועבר אלייך",
           body=f"{plural_he(len(moved), 'אירוע אחד', 'אירועים')}, {plural_he(debts, 'חוב פתוח אחד', 'חובות פתוחים')}, "
                f"{plural_he(pending_pp, 'בקשת דחייה אחת ממתינה', 'בקשות דחייה ממתינות')}, "
                f"{plural_he(approvals_moved, 'בקשת אישור אחת ממתינה', 'בקשות אישור ממתינות')}", link="/",
           channels=("in_app", "digest"))
    if frm_id:
        notify(db, db.get(User, frm_id), "subject_transfer", f"המקצוע {subj.name} הועבר ל{to.full_name}",
               channels=("in_app",))
    db.commit()
    return {"events": len(moved), "debts": debts, "postpone": pending_pp, "approvals": approvals_moved}
