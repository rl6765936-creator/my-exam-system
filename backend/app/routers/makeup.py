"""השלמות ובוגרות – צד המרכזות והמזכירות (משימות 022–050)."""
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import (
    Call, CallItem, Debt, DebtStatus, Event,
    MakeupForm, MakeupRequest, MakeupSlot, MRStatus, Role, Student,
    Subject, User, Note,
)
from ..security import (
    STAFF, bad, forbid, has_role, in_coordinator_scope, is_secretary, my_subject_ids,
    require_roles, scope_filter,
)
from ..services import makeup as mk
from ..services import makeup_placement as placement
from .makeup_sessions import session_out
from ..services.importer import template_xlsx
from ..services.kit import build_kit
from ..services.notify import notify
from ..services.util import (
    DEBT_REASON_LABEL, DEBT_STATUS_LABEL, MR_STATUS_LABEL, fmt_time,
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
    return debt_out(d)


@router.get("/students/{sid}/debts")
def student_debts(sid: int, user: User = Depends(SEC), db: Session = Depends(get_db)):
    return [debt_out(d) for d in db.query(Debt).filter(Debt.student_id == sid).order_by(Debt.created_at.desc()).all()]


# פתיחת בקשה בשם תלמידה ואישור זכאות: routers/makeup_requests.py (POST /makeup-requests,
# GET/POST /makeup-requests/eligibility; M3).


# ---------------- חריגות (034) ----------------
# אין יותר בקשת חריגה למבחן שלישי ביום: יום מלא פשוט לא ניתן לבחירה (M4, החלטה 313).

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
# אין אישור שיבוץ של המזכירות (M4, החלטה 311). החלפת יום וביטול עוברים למרכזת: routers/makeup_requests.py.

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
# עברו ל-routers/graduates.py (G1, #164), באותם נתיבים.


@router.get("/debts/{did}/slots")
def debt_slots(did: int, user: User = Depends(require_roles(Role.secretary)), db: Session = Depends(get_db)):
    d = db.get(Debt, did)
    if d is None:
        raise HTTPException(404, "לא נמצא")
    return placement.slot_options(db, d)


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
