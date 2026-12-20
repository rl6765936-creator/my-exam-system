"""המרת ישויות ל-JSON לפי מי שצופה."""
from sqlalchemy.orm import Session

from .models import Event, Student, User
from .security import (
    ManageScope, can_manage_event, can_upload_form, can_view_results, full_event_view, has_role, is_secretary,
    user_roles,
)
from .services.groups import group_name, participant_ids
from .services.util import EVENT_STATUS_LABEL, EVENT_TYPE_LABEL, fmt_time


def user_out(u: User) -> dict:
    return {"id": u.id, "username": u.username, "full_name": u.full_name, "roles": sorted(user_roles(u)),
            "perms": u.perms or [], "phone": u.phone, "email": u.email, "student_id": u.student_id,
            "active": u.active}


def student_out(s: Student, with_contact=True) -> dict:
    d = {"id": s.id, "first_name": s.first_name, "last_name": s.last_name, "full_name": s.full_name,
         "national_id": s.national_id, "status": s.status.value, "home_class_id": s.home_class_id,
         "home_class": s.home_class.name if s.home_class else None,
         "specializations": [{"id": x.id, "name": x.name} for x in s.specializations],
         "graduation_year": s.graduation_year,
         "grad_status": s.grad_status.value if s.grad_status else None, "stop_reminders": s.stop_reminders}
    if with_contact:
        d.update({"phone": s.phone, "email": s.email})
    return d


def event_out(db: Session, viewer: User, e: Event, *, scope: ManageScope | None = None,
              with_participants: bool = True) -> dict:
    """scope – הרשאות הצופה שכבר חושבו (manage_scope), לרשימה של הרבה אירועים.
    with_participants=False – בלי רשימת המשתתפות המלאה (ברשימות מספיק students_count; FIX76, החלטה 1480)."""
    full = full_event_view(db, viewer, e, scope)
    d = {
        "id": e.id, "type": e.type.value, "type_label": EVENT_TYPE_LABEL[e.type.value], "title": e.title,
        "subject_id": e.subject_id, "subject": e.subject.name if e.subject else None,
        "group_type": e.group_type.value, "group_id": e.group_id, "group": group_name(db, e.group_type, e.group_id),
        "date": e.date.isoformat(), "time": fmt_time(e.time), "students_count": len(participant_ids(e)),
        "blocked_before": e.blocked_before, "blocked_after": e.blocked_after, "fixed": e.fixed,
        "status": e.status.value, "status_label": EVENT_STATUS_LABEL[e.status.value],
        "owner": {"id": e.owner.id, "name": e.owner.full_name, "phone": e.owner.phone},
        "full": full, "can_manage": can_manage_event(db, viewer, e, scope), "moved": e.moved,
        "source": e.source.value, "partial_class": e.partial_class,
    }
    if full:
        d.update({
            "prep_start": e.prep_start.isoformat() if e.prep_start else None,
            "duration_minutes": e.duration_minutes, "teacher_name": e.teacher_name, "description": e.description,
            "internal_notes": e.internal_notes, "postponable": e.postponable,
            "max_postpone_days": e.max_postpone_days, "allow_advance": e.allow_advance,
            "max_advance_days": e.max_advance_days,
            # מה השרת יתיר, כדי שהלקוח לא יציג לשונית או כפתור שנכשלים ב-403 (FIX67, החלטות 1371–1372)
            "can_results": can_view_results(db, viewer, e, scope),
            "can_upload_form": can_upload_form(db, viewer, e, scope),
            "typed_by": e.typed_by.full_name if e.typed_by and e.typed_by_id != e.owner_id else None,
            "needs_attention": e.needs_attention, "list_status": e.list_status.value,
            "files": [{"id": f.id, "name": f.name, "size": f.size} for f in e.files],
        })
    if full and with_participants:
        d.update({
            "participants": sorted([
                {"student_id": p.student_id, "name": p.student.full_name, "national_id": p.student.national_id,
                 "home_class": p.student.home_class.name if p.student.home_class else None,
                 "origin": p.origin.value, "manually_excluded": p.manually_excluded, "pending_add": p.pending_add,
                 # השמות הישנים, עד שכל הלקוחות עוברים (החלטה 160)
                 "excluded": p.manually_excluded, "how": p.origin.value}
                for p in e.participants], key=lambda x: x["name"]),
        })
    return d


def is_staff(u: User) -> bool:
    return has_role(u, "coordinator", "secretary", "super_role")


__all__ = ["user_out", "student_out", "event_out", "is_staff", "is_secretary"]
