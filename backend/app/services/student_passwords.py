"""סיסמאות זמניות לתלמידות: לתלמידה אחת ("איפוס סיסמה", משימה 107) או לכיתות אם שלמות (U13, #454).

שני המסלולים משתמשים באותו מנגנון: סיסמה אקראית (`auth_security.temp_password`), גיבוב Argon2 ו-
`must_change_password`, כך שבכניסה הראשונה התלמידה חייבת לבחור סיסמה חדשה. הסיסמה הגלויה מוחזרת פעם אחת
למי שיצרה אותה, ולא נשמרת: לא במסד, לא בהיסטוריה ולא בלוג (החלטות 155, 1640).
"""
from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy.orm import Session, selectinload

from ..models import HomeClass, Role, Student, StudentStatus, User
from . import auth_security
from .history import record

BULK_ACTION = "יצירת סיסמאות זמניות לכיתות"


def student_user(db: Session, s: Student) -> User | None:
    return db.query(User).filter(User.student_id == s.id).first()


def ensure_account(db: Session, s: Student, actor: User, user: User | None = None) -> User:
    """חשבון הכניסה של התלמידה. לתלמידה בלי חשבון נפתח חשבון (`student-<ת"ז>`, החלטה 155)."""
    u = user or student_user(db, s)
    if u is None:
        u = User(username=f"student-{s.national_id}", full_name=s.full_name, password_hash="",
                 roles=[Role.student.value], student_id=s.id)
        db.add(u)
        db.flush()
        record(db, "user", u.id, "יצירת חשבון", actor=actor, new={"roles": u.roles})
    return u


def give_temp_password(db: Session, s: Student, actor: User, *, user: User | None = None,
                       reason: str | None = None) -> str:
    """סיסמה זמנית חדשה לתלמידה. מחזירה את הסיסמה הגלויה, שלא נשמרת בשום מקום.
    גם משחררת נעילה. ההיסטוריה נרשמת בלי הסיסמה. בלי commit."""
    u = ensure_account(db, s, actor, user)
    temp = auth_security.temp_password()
    auth_security.set_password(u, temp, temporary=True)
    record(db, "user", u.id, "איפוס סיסמה", actor=actor, reason=reason)
    return temp


def has_active_account(u: User | None) -> bool:
    """חשבון פעיל = יש חשבון, יש לו סיסמה, והתלמידה כבר נכנסה איתו לפחות פעם אחת (החלטה 1641).
    תלמידה שקיבלה סיסמה זמנית ועוד לא נכנסה – עדיין בלי חשבון פעיל (הפתק כנראה לא הגיע אליה)."""
    return u is not None and bool(u.password_hash) and u.last_login_at is not None


def has_password(u: User | None) -> bool:
    return u is not None and bool(u.password_hash)


@dataclass
class Target:
    student: Student
    user: User | None


def select_targets(db: Session, home_class_ids: list[int], only_without_account: bool) -> list[Target]:
    """התלמידות הפעילות (לא בוגרות) בכיתות האם שנבחרו, לפי כיתה ושם. בוגרת לא נכנסת למערכת (החלטה 155)."""
    students = (db.query(Student).options(selectinload(Student.home_class))
                .filter(Student.home_class_id.in_(home_class_ids), Student.status == StudentStatus.active)
                .all())
    users = {u.student_id: u for u in db.query(User).filter(User.student_id.in_([s.id for s in students])).all()}
    out = [Target(s, users.get(s.id)) for s in students]
    if only_without_account:
        out = [t for t in out if not has_active_account(t.user)]
    out.sort(key=lambda t: (t.student.home_class.name if t.student.home_class else "",
                            t.student.last_name, t.student.first_name))
    return out


def class_summary(db: Session) -> list[dict]:
    """כיתות האם, ולכל כיתה: כמה תלמידות פעילות, וכמה מהן כבר עם חשבון פעיל."""
    classes = db.query(HomeClass).order_by(HomeClass.name).all()
    students = (db.query(Student.id, Student.home_class_id)
                .filter(Student.status == StudentStatus.active, Student.home_class_id.isnot(None)).all())
    users = {u.student_id: u for u in db.query(User).filter(User.student_id.isnot(None)).all()}
    out = []
    for c in classes:
        mine = [sid for sid, hc in students if hc == c.id]
        active = sum(1 for sid in mine if has_active_account(users.get(sid)))
        out.append({"id": c.id, "name": c.name, "students": len(mine), "with_active_account": active,
                    "without_active_account": len(mine) - active})
    return out


def create_for(db: Session, targets: list[Target], actor: User, *, class_names: list[str],
               only_without_account: bool) -> list[tuple[Target, str]]:
    """סיסמאות זמניות לכל התלמידות שנבחרו. ההיסטוריה: רשומה לכל חשבון, ורשומת סיכום על המזכירה
    (מי יצרה, לכמה תלמידות ולאילו כיתות) – בלי הסיסמאות עצמן. בלי commit."""
    replaced = sum(1 for t in targets if has_password(t.user))
    out = [(t, give_temp_password(db, t.student, actor, user=t.user, reason=BULK_ACTION)) for t in targets]
    record(db, "user", actor.id, BULK_ACTION, actor=actor,
           new={"count": len(targets), "replaced": replaced, "home_classes": class_names,
                "only_without_account": only_without_account})
    return out
