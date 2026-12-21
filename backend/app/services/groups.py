"""קבוצות, שיוך בפועל ורשימות משתתפות (משימות 002, 018, 061)."""
from sqlalchemy.orm import Session, selectinload

from ..models import (
    Event, EventParticipant, EventType, GroupType, HomeClass, ParticipantOrigin, Specialization, Student,
    StudentSpecialization, StudentStatus, User,
)


# כיתת האם וההתמחויות של תלמידה, לרשימות שעוברות דרך serializers.student_out (FIX77, החלטה 1490)
STUDENT_DISPLAY = (selectinload(Student.home_class), selectinload(Student.specializations))


def effective_groups(student: Student) -> list[tuple[str, int]]:
    """השיוך בפועל של תלמידה: כיתת האם וכל ההתמחויות שלה."""
    out = []
    if student.home_class_id:
        out.append((GroupType.home_class.value, student.home_class_id))
    out += [(GroupType.specialization.value, s.id) for s in student.specializations]
    return out


def group_students(db: Session, group_type: GroupType, group_id: int | None, *, for_display: bool = False) -> list[Student]:
    """for_display – גם כיתת האם וההתמחויות, לרשימה שמוצגת (serializers.student_out), בלי שאילתה לכל תלמידה."""
    q = db.query(Student).filter(Student.status == StudentStatus.active)
    if for_display:
        q = q.options(*STUDENT_DISPLAY)
    if group_type == GroupType.home_class:
        q = q.filter(Student.home_class_id == group_id)
    elif group_type == GroupType.specialization:
        q = q.join(StudentSpecialization, StudentSpecialization.student_id == Student.id).filter(
            StudentSpecialization.specialization_id == group_id)
    return q.order_by(Student.last_name, Student.first_name).all()


def group_name(db: Session, group_type: GroupType | str, group_id: int | None) -> str:
    gt = GroupType(group_type)
    if gt == GroupType.institution:
        return "כל המוסד"
    if gt == GroupType.home_class:
        h = db.get(HomeClass, group_id)
        return h.name if h else "?"
    s = db.get(Specialization, group_id)
    return s.name if s else "?"


class GroupNames:
    """שמות קבוצות למסך שמציג הרבה קבוצות, כמו group_name, אבל בלי שאילתה לכל שם: כל כיתות האם וכל
    ההתמחויות נטענות פעם אחת (כל סוג רק אם צריך אותו). מפת הזהויות של הסשן לא שומרת את האובייקטים, ולכן
    db.get חוזר למסד שוב ושוב (FIX77, החלטה 1490). אובייקט לבקשה אחת – לא נשמר בין בקשות."""

    def __init__(self, db: Session) -> None:
        self.db = db
        self._homes: dict[int, str] | None = None
        self._specs: dict[int, str] | None = None

    def __call__(self, group_type: GroupType | str, group_id: int | None) -> str:
        gt = GroupType(group_type)
        if gt == GroupType.institution:
            return "כל המוסד"
        if gt == GroupType.home_class:
            if self._homes is None:
                self._homes = dict(self.db.query(HomeClass.id, HomeClass.name).all())  # type: ignore[arg-type]
            names = self._homes
        else:
            if self._specs is None:
                self._specs = dict(self.db.query(Specialization.id, Specialization.name).all())  # type: ignore[arg-type]
            names = self._specs
        return names.get(group_id or 0, "?")


def participant_ids(event: Event) -> set[int]:
    """המשתתפות שהמנוע עובד איתן: בלי מי שהוצאה ידנית ובלי הוספה שממתינה לאישור (טכנולוגי §4.3)."""
    return {p.student_id for p in event.participants if not p.manually_excluded and not p.pending_add}


def build_participants(db: Session, event: Event, exclude_ids: set[int] | None = None,
                       extra_ids: set[int] | None = None) -> None:
    """ברירת מחדל: כל הקבוצה. אפשר להוציא, ולהוסיף (הבדיקה שהתוספת מקבוצה שבאחריות נעשית בנתיב)."""
    exclude_ids = exclude_ids or set()
    existing = {p.student_id: p for p in event.participants}
    for s in group_students(db, event.group_type, event.group_id):
        if s.id in existing:
            continue
        p = EventParticipant(student_id=s.id, origin=ParticipantOrigin.group, manually_excluded=s.id in exclude_ids)
        event.participants.append(p)
        existing[s.id] = p
    for sid in extra_ids or set():
        if sid in existing:
            existing[sid].manually_excluded = False
        else:
            p = EventParticipant(student_id=sid, origin=ParticipantOrigin.manual)
            event.participants.append(p)
            existing[sid] = p


def addable_students(db: Session, owner: User, event_type: EventType | None = None) -> list[tuple[Student, list[str]]]:
    """עסקי §5.1.4.1: מי אפשר להוסיף לאירוע של owner – תלמידות הקבוצות שבאחריותה (בלי "כל המוסד"),
    כל אחת עם שמות הקבוצות שלה מתוכן. ממוין לפי שם."""
    from ..security import allowed_groups
    found: dict[int, tuple[Student, list[str]]] = {}
    groups = sorted(g for g in allowed_groups(db, owner, event_type) if g[0] != GroupType.institution.value)
    for gt, gid in groups:
        name = group_name(db, gt, gid)
        for s in group_students(db, GroupType(gt), gid):
            found.setdefault(s.id, (s, []))[1].append(name)
    return sorted(found.values(), key=lambda x: (x[0].last_name, x[0].first_name))


def addable_ids(db: Session, owner: User, event_type: EventType | None = None) -> set[int]:
    return {s.id for s, _ in addable_students(db, owner, event_type)}
