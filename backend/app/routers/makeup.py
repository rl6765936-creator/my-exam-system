"""השלמות ובוגרות – צד המרכזות והמזכירות (משימות 022–050)."""
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session, selectinload

from ..db import get_db
from ..models import (
    Debt, DebtStatus, Event, GradReminder, GradReminderRecipient, MakeupRequest, MakeupSlot, MRStatus, Role, Student,
    StudentStatus, Subject, User, Note,
)
from ..security import (
    STAFF, ManageScope, bad, forbid, in_coordinator_scope, in_scope, manage_scope, require_roles, scope_filter,
    sees_whole_institution,
)
from ..services import bulk
from ..services import makeup as mk
from ..services import makeup_placement as placement
from ..services import graduates as grads
from ..services.graduates import make_graduates, remaining_debts, suggested_graduates, send_grad_reminder
from ..services.input_rules import StudentEmail, StudentPhone
from ..services.notify import notify
from ..services.util import (
    DEBT_REASON_LABEL, DEBT_STATUS_LABEL, GRAD_STATUS_LABEL, MR_STATUS_LABEL, fmt_time,
)

router = APIRouter()
SEC = require_roles(Role.secretary)
COORD = require_roles(Role.coordinator)


def mr_out(mr: MakeupRequest) -> dict:
    return {"id": mr.id, "attempt": mr.attempt_no, "status": mr.status.value, "status_label": MR_STATUS_LABEL[mr.status.value],
            "slot": {"id": mr.slot.id, "date": mr.slot.date.isoformat(), "time": fmt_time(mr.slot.time)} if mr.slot else None,
            "opened_by": mr.opened_by.full_name if mr.opened_by else None, "created_at": mr.created_at.isoformat(),
            "eligibility_note": mr.eligibility_note, "result_note": mr.no_show_reason,
            "call_pref": mr.call_pref.value}


def debt_out(d: Debt, with_requests=True, db: Session | None = None, user: User | None = None,
             scope: ManageScope | None = None) -> dict:
    """scope – הרשאות המשתמשת שכבר חושבו (manage_scope), לרשימה של הרבה חובות (FIX76)."""
    out = {"id": d.id, "student_id": d.student_id, "student": d.student.full_name, "national_id": d.student.national_id,
           "home_class": d.student.home_class.name if d.student.home_class else None,
           "student_status": d.student.status.value,
           "event_id": d.event_id, "event": d.event.title, "event_date": d.event.date.isoformat(),
           "subject": d.subject.name if d.subject else None, "reason": d.reason.value,
           "reason_label": DEBT_REASON_LABEL[d.reason.value], "status": d.status.value,
           "status_label": DEBT_STATUS_LABEL[d.status.value], "teacher": d.teacher_name,
           "close_reason": d.close_reason, "created_at": d.created_at.isoformat()}
    if db is not None and user is not None:
        # אותו תנאי כמו POST /duties/{id}/close: גם מבחן בלי מקצוע, לפי בעלת האירוע (FIX67, החלטה 1373)
        out["can_close"] = in_coordinator_scope(db, user, d.subject_id, d.event.owner_id, scope)
    if with_requests:
        out["requests"] = [mr_out(r) for r in d.requests]
        a = mk.active_request(d)
        out["active_request"] = mr_out(a) if a else None
    return out


# ---------------- חובות ----------------

# FIX76 (החלטה 1480): כל מה ש-debt_out קורא נטען מראש בכמה שאילתות לכל הרשימה, ולא שאילתה לכל חובה.
DEBT_OUT_LOAD = (
    selectinload(Debt.student).selectinload(Student.home_class),
    selectinload(Debt.event),
    selectinload(Debt.subject),
    selectinload(Debt.requests).selectinload(MakeupRequest.slot),
    selectinload(Debt.requests).selectinload(MakeupRequest.opened_by),
)

@router.get("/debts")
def list_debts(status: str = "open", subject_id: int | None = None, home_class_id: int | None = None,
               user: User = Depends(require_roles(*STAFF)), db: Session = Depends(get_db)):
    q = scope_filter(db, user, db.query(Debt).join(Debt.event), subject_col=Debt.subject_id, owner_col=Event.owner_id)
    if status == "open":
        q = q.filter(Debt.status.in_([DebtStatus.open, DebtStatus.in_progress]))
    if subject_id:
        q = q.filter(Debt.subject_id == subject_id)
    if home_class_id:
        # הסינון לפי כיתה במסד ולא בפייתון (FIX76)
        q = q.join(Debt.student).filter(Student.home_class_id == home_class_id)
    rows = q.options(*DEBT_OUT_LOAD).order_by(Debt.created_at.desc()).all()
    rights = manage_scope(db, user)
    return [debt_out(d, db=db, user=user, scope=rights) for d in rows]


class ReasonIn(BaseModel):
    reason: str


class CloseIn(BaseModel):
    """סגירה ידנית (025): סוג הנימוק, ופירוט (חובה ב"אחר", לא חובה בפטור ובעבודה חלופית). החלטה 304."""
    kind: Literal["exemption", "alternative_work", "other"] = "other"
    reason: str | None = None


@router.post("/duties/{did}/close")
@router.post("/debts/{did}/close", deprecated=True)  # הנתיב הישן מאב הטיפוס, נשאר לתאימות (החלטה 305)
def close_debt(did: int, body: CloseIn, user: User = Depends(COORD), db: Session = Depends(get_db)):
    """רק מרכזת המקצוע (או מי שמחליפה אותה) סוגרת חובה פתוחה, עם נימוק חובה (§10.2, עסקי §7.1.2)."""
    d = db.get(Debt, did)
    if d is None:
        raise HTTPException(404, "לא נמצא")
    if not in_coordinator_scope(db, user, d.subject_id, d.event.owner_id):
        forbid("רק מרכזת המקצוע יכולה לסגור חובה")
    mk.close_manually(db, d, user, body.reason, body.kind)
    db.commit()
    return debt_out(d, db=db, user=user)


@router.get("/students/{sid}/debts")
def student_debts(sid: int, user: User = Depends(SEC), db: Session = Depends(get_db)):
    rows = db.query(Debt).filter(Debt.student_id == sid).options(*DEBT_OUT_LOAD).order_by(Debt.created_at.desc()).all()
    rights = manage_scope(db, user)
    return [debt_out(d, db=db, user=user, scope=rights) for d in rows]


# פתיחת בקשה בשם תלמידה ואישור זכאות: routers/makeup_requests.py (POST /makeup-requests/duties/{id}/request,
# GET/POST /makeup-requests/eligibility; M3).


# ---------------- חריגות (034) ----------------
# אין יותר בקשת חריגה למבחן שלישי ביום: יום מלא פשוט לא ניתן לבחירה (M4, החלטה 313).

# ---------------- מועדי השלמה ----------------
# יצירה, צפייה, שינוי, ביטול, הערות וטופס מבחן: routers/makeup_sessions.py (/makeup-sessions, M2 #147).
# תוצאות, ערכת PDF, רשימת נבחנות ותבנית ייבוא של מועד (M5 #158): שם, תחת /makeup-sessions/{id}/results ו-/kit.


# ---------------- שיבוצים (033, 035) ----------------
# אין אישור שיבוץ של המזכירות (M4, החלטה 311). החלפת יום וביטול עוברים למרכזת: routers/makeup_requests.py.


class IdsIn(BaseModel):
    ids: list[int]


# ---------------- בוגרות (044–047, G1 #164): הלוגיקה ב-services/graduates.py ----------------

def _graduate(db: Session, sid: int) -> Student:
    s = db.get(Student, sid)
    if s is None or s.status != StudentStatus.graduate:
        raise HTTPException(404, "לא נמצא")
    return s


def _grad_out(db: Session, s: Student) -> dict:
    from ..serializers import student_out
    d = student_out(s, with_contact=True)
    d["grad_status_label"] = GRAD_STATUS_LABEL[s.grad_status.value] if s.grad_status else ""
    d["remaining"] = remaining_debts(db, s.id)
    d["grad_since"] = s.grad_since.isoformat() if s.grad_since else None
    d["grad_cert_date"] = s.grad_cert_date.isoformat() if s.grad_cert_date else None
    return d


@router.get("/graduates")
def graduates(user: User = Depends(SEC), db: Session = Depends(get_db)):
    from ..services.groups import STUDENT_DISPLAY  # כיתה והתמחויות יחד, לא לכל בוגרת (FIX77)
    return [_grad_out(db, s) for s in db.query(Student).options(*STUDENT_DISPLAY)
            .filter(Student.status == StudentStatus.graduate).order_by(Student.last_name, Student.first_name).all()]


@router.get("/graduates/suggested")
def grads_suggested(user: User = Depends(SEC), db: Session = Depends(get_db)):
    from ..serializers import student_out
    return [{**student_out(s), "remaining": remaining_debts(db, s.id)} for s in suggested_graduates(db)]


@router.post("/graduates/transition")
def grads_transition(body: IdsIn, user: User = Depends(SEC), db: Session = Depends(get_db)):
    """מעבר מרוכז. מחזירה כמה עברו בפועל; מי שכבר בוגרת מדולגת (החלטה 1401)."""
    n = make_graduates(db, db.query(Student).filter(Student.id.in_(body.ids)).all(), user)
    db.commit()
    return {"count": n}


class GraduateIn(BaseModel):
    """עריכה חלקית: רק השדות שנשלחו משתנים (עסקי §7.1.9 #2, טכנולוגי §10: PATCH /graduates/{id})."""
    phone: StudentPhone = None
    email: StudentEmail = None
    stop_reminders: bool | None = None


@router.patch("/graduates/{sid}")
def grad_update(sid: int, body: GraduateIn, user: User = Depends(SEC), db: Session = Depends(get_db)):
    s = _graduate(db, sid)
    fields = body.model_dump(exclude_unset=True)
    if fields.get("stop_reminders", False) is None:
        fields.pop("stop_reminders")
    grads.update_contact(db, s, fields, user)
    db.commit()
    return _grad_out(db, s)


@router.get("/graduates/{sid}/debts")
def grad_debts(sid: int, user: User = Depends(SEC), db: Session = Depends(get_db)):
    """החובות של בוגרת, לרישום להשלמה ממסך הבוגרות (045)."""
    s = _graduate(db, sid)
    return [debt_out(d) for d in db.query(Debt).filter(Debt.student_id == s.id).order_by(Debt.created_at.desc()).all()]


class RegisterIn(BaseModel):
    request_id: int
    slot_id: int


@router.post("/graduates/{sid}/assign")
def grad_assign(sid: int, body: RegisterIn, user: User = Depends(SEC), db: Session = Depends(get_db)):
    """בוגרת: המזכירות בוחרת יום ומשבצת בפעולה אחת (045). רק בקשה שכבר אושרה (לבחור מועד)."""
    mr = db.get(MakeupRequest, body.request_id)
    if mr is None or mr.debt.student_id != sid:
        bad("בקשה לא נמצאה")
    if mr.status != MRStatus.awaiting_session_choice:
        bad("אפשר לשבץ רק בקשה שאושרה וממתינה ליום")
    slot = db.get(MakeupSlot, body.slot_id)
    if slot is None:
        raise HTTPException(404, "לא נמצא")
    res = placement.pick(db, mr, slot, user)
    db.commit()
    return {"ok": True, **res}


@router.get("/debts/{did}/slots")
def debt_slots(did: int, user: User = Depends(require_roles(Role.secretary)), db: Session = Depends(get_db)):
    d = db.get(Debt, did)
    if d is None:
        raise HTTPException(404, "לא נמצא")
    return placement.slot_options(db, d)


@router.post("/graduates/{sid}/certificate")
def grad_cert(sid: int, user: User = Depends(SEC), db: Session = Depends(get_db)):
    grads.give_certificate(db, _graduate(db, sid), user)
    db.commit()
    return {"ok": True}


@router.get("/graduates/reminders")
def grad_reminders(user: User = Depends(SEC), db: Session = Depends(get_db)):
    out = []
    for r in db.query(GradReminder).order_by(GradReminder.date.desc()).limit(6).all():
        out.append({"id": r.id, "date": r.date.isoformat(), "status": r.status, "channels": r.channels,
                    "recipients": [{"id": x.id, "student": x.student.full_name, "removed": x.removed,
                                    "removed_by": db.get(User, x.removed_by_id).full_name if x.removed_by_id else None,
                                    "remaining": remaining_debts(db, x.student_id)} for x in r.recipients]})
    return out


@router.post("/graduates/reminders/recipients/{rid}/toggle")
def grad_reminder_toggle(rid: int, user: User = Depends(SEC), db: Session = Depends(get_db)):
    x = db.get(GradReminderRecipient, rid)
    if x is None:
        raise HTTPException(404, "לא נמצא")
    grads.toggle_recipient(db, x, user)
    db.commit()
    return {"removed": x.removed}


@router.post("/graduates/reminders/{rid}/send-now")
def grad_reminder_send(rid: int, user: User = Depends(SEC), db: Session = Depends(get_db)):
    r = db.get(GradReminder, rid)
    if r is None:
        raise HTTPException(404, "לא נמצא")
    if r.status != "prepared":
        bad("התזכורת כבר נשלחה")
    n = send_grad_reminder(db, r)
    db.commit()
    return {"sent": n}


# ---------------- הערות תפקיד-על על תלמידה ----------------

class NoteIn(BaseModel):
    text: str


@router.post("/students/{sid}/notes")
def student_note(sid: int, body: NoteIn, user: User = Depends(require_roles(Role.super_role)), db: Session = Depends(get_db)):
    """מגיעה למרכזות של המקצועות שבהם יש לה חובות, בסיכום היומי."""
    s = db.get(Student, sid)
    db.add(Note(author_id=user.id, target_type="student", target_id=sid, text=body.text))
    subj_ids = {d.subject_id for d in db.query(Debt).filter(Debt.student_id == sid).all() if d.subject_id}
    coords = {x.coordinator_id for x in db.query(Subject).filter(Subject.id.in_(subj_ids)).all() if x.coordinator_id}
    for cid in coords:
        notify(db, db.get(User, cid), "management_note", f"הערת תפקיד-על על {s.full_name}", body=body.text,
               channels=("digest",))
    db.commit()
    return {"sent_to": len(coords)}


@router.get("/students/{sid}/notes")
def student_notes(sid: int, user: User = Depends(require_roles(*STAFF)), db: Session = Depends(get_db)):
    """מזכירות ותפקיד-על: כל ההערות. מרכזת: רק על תלמידה שיש לה חובה בתחום שלה (FIX32, החלטה 1025)."""
    if not sees_whole_institution(user) and not any(
            in_scope(db, user, d.subject_id, d.event.owner_id)
            for d in db.query(Debt).filter(Debt.student_id == sid).all()):
        forbid()
    return [{"author": n.author.full_name, "text": n.text, "at": n.created_at.isoformat()}
            for n in db.query(Note).filter_by(target_type="student", target_id=sid).all()]


# ---------------- U9 (#448): פעולות על הרבה פריטים בבת אחת ----------------
# כל פריט עובר את הפעולה הבודדת, בעסקה משלו (services/bulk.run_each): כשל באחד לא מבטל את האחרים.

class BulkAssignIn(BaseModel):
    ids: list[int]  # חובות
    slot_id: int
    reason: str | None = None  # כמו בבקשה בשם התלמידה: מהרשימה (postponement.reasons)
    reason_text: str | None = None


def _assign_duty(db: Session, did: int, slot: MakeupSlot | None, body: BulkAssignIn, user: User) -> dict:
    """שיבוץ חובה אחת ליום, באותו מסלול כמו בפעולה הבודדת: בוגרת שהבקשה שלה ממתינה ליום – כמו "שיבוץ בוגרת"
    (grad_assign); אחרת – בקשה בשם התלמידה (request_on_behalf), שב"נעדרה" ממתינה לאישור המרכזת.
    בדיקת מקום פנוי: check_slot (היום כולל את המבחן, עוד לא הגיע, ולא מלא – makeups.max_per_day)."""
    d = db.get(Debt, did)
    if d is None:
        raise HTTPException(404, "חובה לא נמצאה")
    a = mk.active_request(d)
    if (a is not None and a.status == MRStatus.awaiting_session_choice
            and d.student.status == StudentStatus.graduate):
        return placement.pick(db, a, slot, user)
    mr = placement.request_makeup(db, d, slot, body.reason, body.reason_text, user)
    return {"result": "placed" if mr.status == MRStatus.placed else "pending"}


@router.post("/duties/bulk-assign")
def duties_bulk_assign(body: BulkAssignIn, user: User = Depends(SEC), db: Session = Depends(get_db)):
    """שיבוץ של כל החובות הנבחרות ליום השלמה אחד. התשובה: done, failed, ולכל חובה ok, result והסיבה."""
    return bulk.run_each(db, body.ids, lambda did: _assign_duty(db, did, db.get(MakeupSlot, body.slot_id), body, user))

