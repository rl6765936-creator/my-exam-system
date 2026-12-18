"""השלמות ובוגרות – צד המרכזות והמזכירות (משימות 022–050)."""

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ..clock import today
from ..db import get_db
from ..models import (
    Call, CallItem, Debt, DebtStatus, Event, ExceptionRequest, GradReminder, GradReminderRecipient, GradStatus,
    MakeupForm, MakeupRequest, MakeupSlot, MRStatus, Role, SlotChangeRequest, Student,
    StudentStatus, Subject, User, Note,
)
from ..security import (
    STAFF, acting_ids, bad, forbid, has_role, in_coordinator_scope, is_secretary, my_subject_ids,
    require_roles, scope_filter,
)
from ..services import makeup as mk
from .makeup_sessions import session_out
from ..services.history import record
from ..services.importer import template_xlsx
from ..services.kit import build_kit
from ..services.lifecycle import make_graduates, remaining_debts, suggested_graduates, send_grad_reminder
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


def debt_out(d: Debt, with_requests=True) -> dict:
    out = {"id": d.id, "student_id": d.student_id, "student": d.student.full_name, "national_id": d.student.national_id,
           "home_class": d.student.home_class.name if d.student.home_class else None,
           "student_status": d.student.status.value,
           "event_id": d.event_id, "event": d.event.title, "event_date": d.event.date.isoformat(),
           "subject": d.subject.name if d.subject else None, "reason": d.reason.value,
           "reason_label": DEBT_REASON_LABEL[d.reason.value], "status": d.status.value,
           "status_label": DEBT_STATUS_LABEL[d.status.value], "teacher": d.teacher_name,
           "close_reason": d.close_reason, "created_at": d.created_at.isoformat()}
    if with_requests:
        out["requests"] = [mr_out(r) for r in d.requests]
        a = mk.active_request(d)
        out["active_request"] = mr_out(a) if a else None
    return out


# ---------------- חובות ----------------

@router.get("/debts")
def list_debts(status: str = "open", subject_id: int | None = None, home_class_id: int | None = None,
               user: User = Depends(require_roles(*STAFF)), db: Session = Depends(get_db)):
    q = scope_filter(db, user, db.query(Debt).join(Debt.event), subject_col=Debt.subject_id, owner_col=Event.owner_id)
    if status == "open":
        q = q.filter(Debt.status.in_([DebtStatus.open, DebtStatus.in_progress]))
    if subject_id:
        q = q.filter(Debt.subject_id == subject_id)
    rows = q.order_by(Debt.created_at.desc()).all()
    if home_class_id:
        rows = [d for d in rows if d.student.home_class_id == home_class_id]
    return [debt_out(d) for d in rows]


class ReasonIn(BaseModel):
    reason: str


@router.post("/debts/{did}/close")
def close_debt(did: int, body: ReasonIn, user: User = Depends(COORD), db: Session = Depends(get_db)):
    d = db.get(Debt, did)
    if d is None:
        raise HTTPException(404, "לא נמצא")
    if not in_coordinator_scope(db, user, d.subject_id, d.event.owner_id):
        forbid("רק מרכזת המקצוע יכולה לסגור חובה")
    mk.close_manually(db, d, user, body.reason)
    db.commit()
    return debt_out(d)


@router.get("/students/{sid}/debts")
def student_debts(sid: int, user: User = Depends(SEC), db: Session = Depends(get_db)):
    return [debt_out(d) for d in db.query(Debt).filter(Debt.student_id == sid).order_by(Debt.created_at.desc()).all()]


class OpenIn(BaseModel):
    debt_ids: list[int]


@router.post("/students/{sid}/requests")
def open_on_behalf(sid: int, body: OpenIn, user: User = Depends(SEC), db: Session = Depends(get_db)):
    """המזכירות פותחת בקשת השלמה בשם תלמידה או בוגרת (030, 045)."""
    debts = db.query(Debt).filter(Debt.id.in_(body.debt_ids), Debt.student_id == sid).all()
    if len(debts) != len(body.debt_ids):
        bad("חובה לא נמצאה")
    mrs = mk.open_requests(db, debts, user)
    db.commit()
    return [mr_out(m) for m in mrs]


# ---------------- זכאות (031) ----------------

class EligIn(BaseModel):
    ids: list[int]
    approve: bool
    note: str | None = None


@router.post("/eligibility/decide")
def eligibility_decide(body: EligIn, user: User = Depends(COORD), db: Session = Depends(get_db)):
    mrs = db.query(MakeupRequest).filter(MakeupRequest.id.in_(body.ids)).all()
    for mr in mrs:
        if not in_coordinator_scope(db, user, mr.debt.subject_id, mr.debt.event.owner_id):
            forbid("הבקשה אינה במקצוע שלך")
    if not body.approve and len(mrs) != 1:
        bad("דחייה – אחת-אחת")
    mk.decide_eligibility(db, mrs, user, body.approve, body.note)
    db.commit()
    return {"ok": True}


# ---------------- חריגות (034) ----------------

class DecideIn(BaseModel):
    approve: bool
    note: str | None = None


@router.post("/exceptions/{xid}/decide")
def exception_decide(xid: int, body: DecideIn, user: User = Depends(COORD), db: Session = Depends(get_db)):
    ex = db.get(ExceptionRequest, xid)
    if ex is None or ex.approver_id not in acting_ids(db, user):
        forbid()
    mk.decide_exception(db, ex, user, body.approve, body.note)
    db.commit()
    return {"ok": True}


# ---------------- מועדי השלמה ----------------
# יצירה, צפייה, שינוי, ביטול, הערות וטופס מבחן: routers/makeup_sessions.py (/makeup-sessions, M2 #147).
# כאן נשארו רק התוצאות וההפקות של מועד (משימות 037–038).

class ResultIn(BaseModel):
    request_id: int
    result: str
    reason: str | None = None


@router.post("/slots/{sid}/results")
def slot_result(sid: int, body: ResultIn, user: User = Depends(SEC), db: Session = Depends(get_db)):
    """רק מזכירה מזינה תוצאות השלמה (038)."""
    mr = db.get(MakeupRequest, body.request_id)
    if mr is None or mr.slot_id != sid:
        bad("הנבחנת לא שייכת למועד")
    mk.set_result(db, mr, body.result, user, body.reason)
    db.commit()
    return session_out(db, db.get(MakeupSlot, sid), user, full=True)


@router.get("/slots/{sid}/kit.pdf")
def slot_kit(sid: int, user: User = Depends(require_roles(Role.coordinator, Role.secretary)), db: Session = Depends(get_db)):
    s = db.get(MakeupSlot, sid)
    exs = mk.slot_examinees(db, s, (MRStatus.placed,))
    forms = {}
    for m in exs:
        f = db.query(MakeupForm).filter_by(event_id=m.debt.event_id).first()
        if f:
            forms[m.debt.event_id] = f
    pdf = build_kit(s, exs, forms)
    return Response(pdf, media_type="application/pdf",
                    headers={"Content-Disposition": f"attachment; filename=kit-{s.date.isoformat()}.pdf"})


@router.get("/slots/{sid}/examinees.xlsx")
def slot_excel(sid: int, user: User = Depends(require_roles(Role.coordinator, Role.secretary)), db: Session = Depends(get_db)):
    s = db.get(MakeupSlot, sid)
    rows = [[m.debt.student.full_name, m.debt.student.national_id, m.debt.event.title, m.debt.teacher_name or "",
             MR_STATUS_LABEL[m.status.value]] for m in mk.slot_examinees(db, s, (MRStatus.placed,))]
    data = template_xlsx(["שם", "ת\"ז", "מבחן", "מורה", "סטטוס"], rows)
    return Response(data, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f"attachment; filename=examinees-{s.date.isoformat()}.xlsx"})


@router.get("/slots/{sid}/results-template.xlsx")
def results_template(sid: int, user: User = Depends(SEC), db: Session = Depends(get_db)):
    s = db.get(MakeupSlot, sid)
    rows = [[m.debt.student.national_id, m.debt.student.full_name, m.debt.event.title, "", ""]
            for m in mk.slot_examinees(db, s, (MRStatus.placed,))]
    data = template_xlsx(["ת\"ז", "שם", "מבחן", "תוצאה", "סיבה"], rows)
    return Response(data, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": "attachment; filename=results-template.xlsx"})


# ---------------- שיבוצים (033, 035) ----------------

@router.get("/assignments")
def pending_assignments(user: User = Depends(SEC), db: Session = Depends(get_db)):
    out = []
    for mr in db.query(MakeupRequest).filter(MakeupRequest.status == MRStatus.awaiting_placement).all():
        ex = mk.pending_exception(db, mr)
        out.append({**mr_out(mr), "student": mr.debt.student.full_name, "event": mr.debt.event.title,
                    "clean": ex is None, "exception": None if ex is None else {"status": ex.status, "reason": ex.reason}})
    changes = [{"id": r.id, "kind": r.kind, "reason": r.reason, "student": r.request.debt.student.full_name,
                "event": r.request.debt.event.title,
                "slot": {"date": r.request.slot.date.isoformat(), "time": fmt_time(r.request.slot.time)} if r.request.slot else None}
               for r in db.query(SlotChangeRequest).filter(SlotChangeRequest.status == "pending").all()]
    return {"assignments": out, "changes": changes}


class IdsIn(BaseModel):
    ids: list[int]


@router.post("/assignments/approve")
def approve_assignments(body: IdsIn, user: User = Depends(SEC), db: Session = Depends(get_db)):
    for mr in db.query(MakeupRequest).filter(MakeupRequest.id.in_(body.ids)).all():
        mk.approve_assignment(db, mr, user)
    db.commit()
    return {"ok": True}


@router.post("/slot-changes/{rid}/decide")
def slot_change_decide(rid: int, body: DecideIn, user: User = Depends(SEC), db: Session = Depends(get_db)):
    r = db.get(SlotChangeRequest, rid)
    mk.decide_slot_change(db, r, user, body.approve)
    db.commit()
    return {"ok": True}


# ---------------- צינתוק (042) ----------------

@router.get("/calls")
def list_calls(user: User = Depends(require_roles(Role.coordinator, Role.secretary)), db: Session = Depends(get_db)):
    subj = my_subject_ids(db, user) if has_role(user, Role.coordinator) else None
    out = []
    for call in db.query(Call).filter(Call.status == "scheduled").order_by(Call.send_date).all():
        for it in call.items:
            mr = it.request
            if subj is not None and not is_secretary(user) and mr.debt.subject_id not in subj:
                continue
            out.append({"item_id": it.id, "student": call.student.full_name, "send_date": call.send_date.isoformat(),
                        "morning": call.send_morning, "event": mr.debt.event.title,
                        "slot_date": mr.slot.date.isoformat() if mr.slot else None, "cancelled": it.cancelled})
    return out


@router.post("/calls/items/{iid}/cancel")
def cancel_call(iid: int, user: User = Depends(COORD), db: Session = Depends(get_db)):
    it = db.get(CallItem, iid)
    if it is None or it.request.debt.subject_id not in my_subject_ids(db, user):
        forbid("רק מרכזת המבחן יכולה לבטל")
    mk.cancel_call_item(db, it, user)
    db.commit()
    return {"ok": True}


# ---------------- בוגרות (044–047) ----------------

@router.get("/graduates")
def graduates(user: User = Depends(SEC), db: Session = Depends(get_db)):
    from ..serializers import student_out
    out = []
    for s in db.query(Student).filter(Student.status == StudentStatus.graduate).order_by(Student.last_name).all():
        d = student_out(s)
        d["grad_status_label"] = GRAD_STATUS_LABEL[s.grad_status.value] if s.grad_status else ""
        d["remaining"] = remaining_debts(db, s.id)
        d["grad_since"] = s.grad_since.isoformat() if s.grad_since else None
        out.append(d)
    return out


@router.get("/graduates/suggested")
def grads_suggested(user: User = Depends(SEC), db: Session = Depends(get_db)):
    from ..serializers import student_out
    return [{**student_out(s), "remaining": remaining_debts(db, s.id)} for s in suggested_graduates(db)]


@router.post("/graduates/transition")
def grads_transition(body: IdsIn, user: User = Depends(SEC), db: Session = Depends(get_db)):
    n = make_graduates(db, db.query(Student).filter(Student.id.in_(body.ids)).all(), user)
    db.commit()
    return {"count": n}


class RegisterIn(BaseModel):
    request_id: int
    slot_id: int


@router.post("/graduates/{sid}/assign")
def grad_assign(sid: int, body: RegisterIn, user: User = Depends(SEC), db: Session = Depends(get_db)):
    """בוגרת: המזכירות בוחרת מועד ומשבצת בפעולה אחת (045)."""
    mr = db.get(MakeupRequest, body.request_id)
    if mr is None or mr.debt.student_id != sid:
        bad("בקשה לא נמצאה")
    slot = db.get(MakeupSlot, body.slot_id)
    res = mk.pick_slot(db, mr, slot, user)
    if not res["exception"]:
        mk.approve_assignment(db, mr, user)
    db.commit()
    return {"ok": True, **res}


@router.get("/debts/{did}/slots")
def debt_slots(did: int, user: User = Depends(require_roles(Role.secretary)), db: Session = Depends(get_db)):
    d = db.get(Debt, did)
    return [{"id": s.id, "date": s.date.isoformat(), "time": fmt_time(s.time),
             "needs_approval": len(mk.makeups_on_day(db, d.student_id, s.date)) >= 2} for s in mk.slots_for(db, d)]


@router.post("/graduates/{sid}/certificate")
def grad_cert(sid: int, user: User = Depends(SEC), db: Session = Depends(get_db)):
    s = db.get(Student, sid)
    if s.grad_status != GradStatus.waiting_cert:
        bad("הבוגרת לא ממתינה לתעודה")
    s.grad_status = GradStatus.got_cert
    s.grad_cert_date = today()
    record(db, "student", s.id, "קיבלה תעודה", actor=user)
    db.commit()
    return {"ok": True}


@router.get("/graduates/reminders")
def grad_reminders(user: User = Depends(SEC), db: Session = Depends(get_db)):
    out = []
    for r in db.query(GradReminder).order_by(GradReminder.date.desc()).limit(6).all():
        out.append({"id": r.id, "date": r.date.isoformat(), "status": r.status,
                    "recipients": [{"id": x.id, "student": x.student.full_name, "removed": x.removed,
                                    "remaining": remaining_debts(db, x.student_id)} for x in r.recipients]})
    return out


@router.post("/graduates/reminders/recipients/{rid}/toggle")
def grad_reminder_toggle(rid: int, user: User = Depends(SEC), db: Session = Depends(get_db)):
    x = db.get(GradReminderRecipient, rid)
    x.removed = not x.removed
    x.removed_by_id = user.id if x.removed else None
    db.commit()
    return {"removed": x.removed}


@router.post("/graduates/reminders/{rid}/send-now")
def grad_reminder_send(rid: int, user: User = Depends(SEC), db: Session = Depends(get_db)):
    r = db.get(GradReminder, rid)
    if r.status != "prepared":
        bad("התזכורת כבר נשלחה")
    n = send_grad_reminder(db, r)
    db.commit()
    return {"sent": n}


# ---------------- הערות הנהלה על תלמידה ----------------

class NoteIn(BaseModel):
    text: str


@router.post("/students/{sid}/notes")
def student_note(sid: int, body: NoteIn, user: User = Depends(require_roles(Role.management)), db: Session = Depends(get_db)):
    """מגיעה למרכזות של המקצועות שבהם יש לה חוסרים, בסיכום היומי."""
    from ..services.after_exam import missing_for_student
    s = db.get(Student, sid)
    db.add(Note(author_id=user.id, target_type="student", target_id=sid, text=body.text))
    subj_ids = {m["subject_id"] for m in missing_for_student(db, sid) if m["subject_id"]}
    subj_ids |= {d.subject_id for d in db.query(Debt).filter(Debt.student_id == sid).all() if d.subject_id}
    coords = {x.coordinator_id for x in db.query(Subject).filter(Subject.id.in_(subj_ids)).all() if x.coordinator_id}
    for cid in coords:
        notify(db, db.get(User, cid), "management_note", f"הערת הנהלה על {s.full_name}", body=body.text,
               channels=("digest",))
    db.commit()
    return {"sent_to": len(coords)}


@router.get("/students/{sid}/notes")
def student_notes(sid: int, user: User = Depends(require_roles(*STAFF)), db: Session = Depends(get_db)):
    return [{"author": n.author.full_name, "text": n.text, "at": n.created_at.isoformat()}
            for n in db.query(Note).filter_by(target_type="student", target_id=sid).all()]
