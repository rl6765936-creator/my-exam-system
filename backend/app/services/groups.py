"""קבוצות, שיוך בפועל ורשימות משתתפות (משימות 002, 018, 061)."""
from sqlalchemy.orm import Session

from ..models import (
    Event, EventParticipant, GroupType, HomeClass, Specialization, Student, StudentSpecialization, StudentStatus,
)


def effective_groups(student: Student) -> list[tuple[str, int]]:
    """השיוך בפועל של תלמידה: כיתת האם וכל ההתמחויות שלה."""
    out = []
    if student.home_class_id:
        out.append((GroupType.home_class.value, student.home_class_id))
    out += [(GroupType.specialization.value, s.id) for s in student.specializations]
    return out


def group_students(db: Session, group_type: GroupType, group_id: int | None) -> list[Student]:
    q = db.query(Student).filter(Student.status == StudentStatus.active)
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


def participant_ids(event: Event) -> set[int]:
    return {p.student_id for p in event.participants if not p.excluded and not p.pending_add}


def build_participants(db: Session, event: Event, exclude_ids: set[int] | None = None,
                       extra_ids: set[int] | None = None) -> None:
    """ברירת מחדל: כל הקבוצה. אפשר להוציא, ולהוסיף (הבדיקה שהתוספת מקבוצה שבאחריות נעשית בנתיב)."""
    exclude_ids = exclude_ids or set()
    existing = {p.student_id: p for p in event.participants}
    for s in group_students(db, event.group_type, event.group_id):
        if s.id in existing:
            continue
        p = EventParticipant(student_id=s.id, how="group", excluded=s.id in exclude_ids)
        event.participants.append(p)
        existing[s.id] = p
    for sid in extra_ids or set():
        if sid in existing:
            existing[sid].excluded = False
        else:
            p = EventParticipant(student_id=sid, how="manual")
            event.participants.append(p)
            existing[sid] = p
