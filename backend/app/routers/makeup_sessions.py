"""מועדי השלמה (M2, #147): /makeup-sessions לפי טכנולוגי §10.2, וטופס מבחן השלמה למבחן מקורי.

הרשאות: יצירה, שינוי וביטול – מזכירות. צפייה – כל הצוות. הערה – מרכזות ומזכירות.
טופס – מרכזת המקצוע (או מי שמחליפה אותה) ומזכירות. הלוגיקה ב-services/makeup_sessions.py.
"""
from datetime import date as Date, time as Time
from typing import Literal

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ..clock import today
from ..db import get_db
from ..models import (
    EXAM_TYPES, Debt, Event, EventStatus, MakeupForm, MakeupRequest, MakeupSlot, MRStatus, Role, SlotStatus, User,
)
from ..security import (
    STAFF, forbid, in_coordinator_scope, in_scope, is_secretary, require_roles,
)
from ..services import makeup as mk
from ..services import makeup_sessions as ms
from ..services.files import save_upload
from ..services.util import MR_STATUS_LABEL, SLOT_STATUS_LABEL, fmt_time

router = APIRouter()
SEC = require_roles(Role.secretary)
VIEW = require_roles(*STAFF)
WRITE_COMMENT = require_roles(Role.coordinator, Role.secretary)
FORM_ROLES = require_roles(Role.coordinator, Role.secretary)
FORM_EXTENSIONS = (".pdf", ".docx")

# סטטוסי בקשה שמוצגים ברשימת הנבחנות של מועד. מי שלא הגיעה חזרה לבחירת מועד (§5.6), אבל נשארת ברשימת
# המועד שהחמיצה עד שתבחר מועד חדש (החלטה 176)
SHOWN = (MRStatus.placed, MRStatus.awaiting_placement, MRStatus.awaiting_exception, MRStatus.passed,
         MRStatus.failed, MRStatus.no_show, MRStatus.awaiting_session_choice)


def _get(db: Session, sid: int) -> MakeupSlot:
    s = db.get(MakeupSlot, sid)
    if s is None:
        raise HTTPException(404, "מועד ההשלמה לא נמצא")
    return s


def _form_out(f: MakeupForm | None) -> dict | None:
    if f is None:
        return None
    return {"file": {"id": f.file.id, "name": f.file.name}, "uploaded_by": f.uploaded_by.full_name,
            "uploaded_at": f.uploaded_at.isoformat()}


def can_upload_form(db: Session, user: User, e: Event) -> bool:
    """מרכזת המקצוע (או בעלת המבחן כשאין לו מקצוע, כולל מחליפה) או מזכירה (עסקי §7.1.5)."""
    return is_secretary(user) or in_coordinator_scope(db, user, e.subject_id, e.owner_id)


def session_out(db: Session, s: MakeupSlot, user: User | None = None, full: bool = False) -> dict:
    d = {"id": s.id, "date": s.date.isoformat(), "time": fmt_time(s.time), "status": s.status.value,
         "status_label": SLOT_STATUS_LABEL[s.status.value], "reason": s.reason,
         "subjects": [{"id": x.id, "name": x.name} for x in s.subjects],
         "events": [{"id": x.id, "title": x.title, "date": x.date.isoformat()} for x in s.events],
         "count": len(mk.slot_examinees(db, s, (MRStatus.placed,))),
         "pending": len(mk.slot_examinees(db, s, (MRStatus.awaiting_placement, MRStatus.awaiting_exception))),
         "editable": s.status in ms.OPEN_SESSION}
    if not full:
        return d
    # מרכזת רואה רק נבחנות במקצועות שלה (BR-20). מזכירות והנהלה – הכול
    exs = [m for m in mk.slot_examinees(db, s, SHOWN)
           if user is None or in_scope(db, user, m.debt.subject_id, m.debt.event.owner_id)]
    forms = {f.event_id: f for f in db.query(MakeupForm).filter(MakeupForm.event_id.in_(ms.session_exam_ids(db, s)))}
    d["examinees"] = [{"request_id": m.id, "student": m.debt.student.full_name,
                       "national_id": m.debt.student.national_id, "event": m.debt.event.title,
                       "event_id": m.debt.event_id, "status": mk.shown_status(m).value,
                       "status_label": MR_STATUS_LABEL[mk.shown_status(m).value], "teacher": m.debt.teacher_name,
                       "result_note": m.no_show_reason, "has_form": m.debt.event_id in forms} for m in exs]
    d["comments"] = [{"id": c.id, "user": c.user.full_name, "text": c.text, "at": c.created_at.isoformat()}
                     for c in sorted(s.comments, key=lambda c: c.id)]
    d["forms"] = []
    for eid in ms.session_exam_ids(db, s):
        e = db.get(Event, eid)
        if user is not None and not in_scope(db, user, e.subject_id, e.owner_id):
            continue
        d["forms"].append({"event_id": e.id, "event": e.title, "event_date": e.date.isoformat(),
                           "subject": e.subject.name if e.subject else None,
                           "examinees": len([m for m in mk.slot_examinees(db, s, ms.ASSIGNED) if m.debt.event_id == e.id]),
                           "form": _form_out(forms.get(e.id)),
                           "can_upload": user is not None and can_upload_form(db, user, e)})
    return d


# ---------------- רשימה וצפייה ----------------

@router.get("/makeup-sessions")
def list_sessions(status: Literal["upcoming", "all", "cancelled", "past"] = "upcoming", subject_id: int | None = None,
                  date_from: Date | None = None, date_to: Date | None = None,
                  user: User = Depends(VIEW), db: Session = Depends(get_db)):
    """רשימת מועדים עם סינון: קרובים (פורסם / שונה, מהיום), עברו, בוטלו או הכול; מקצוע; טווח תאריכים."""
    q = db.query(MakeupSlot)
    if status == "upcoming":
        q = q.filter(MakeupSlot.status.in_(list(ms.OPEN_SESSION)), MakeupSlot.date >= today())
    elif status == "past":
        q = q.filter(MakeupSlot.status.in_([SlotStatus.held, SlotStatus.completed]) | (MakeupSlot.date < today()))
        q = q.filter(MakeupSlot.status != SlotStatus.cancelled)
    elif status == "cancelled":
        q = q.filter(MakeupSlot.status == SlotStatus.cancelled)
    if date_from:
        q = q.filter(MakeupSlot.date >= date_from)
    if date_to:
        q = q.filter(MakeupSlot.date <= date_to)
    rows = q.order_by(MakeupSlot.date.desc() if status == "past" else MakeupSlot.date, MakeupSlot.time).all()
    if subject_id:
        rows = [s for s in rows if any(x.id == subject_id for x in s.subjects)
                or any(e.subject_id == subject_id for e in s.events)]
    return [session_out(db, s) for s in rows]


@router.get("/makeup-sessions/exam-options")
def exam_options(user: User = Depends(SEC), db: Session = Depends(get_db)):
    """מבחנים מקוריים שאפשר לקבוע להם מועד: מבחנים שיש בהם חובות פתוחות (לבורר במסך היצירה)."""
    rows = (db.query(Event).join(Debt, Debt.event_id == Event.id)
            .filter(Debt.status.in_(list(mk.OPEN_DEBT)), Event.type.in_(list(EXAM_TYPES)),
                    Event.status != EventStatus.cancelled)
            .distinct().order_by(Event.date.desc()).all())
    return [{"id": e.id, "title": e.title, "date": e.date.isoformat(), "subject_id": e.subject_id,
             "subject": e.subject.name if e.subject else None,
             "open_duties": db.query(Debt).filter(Debt.event_id == e.id, Debt.status.in_(list(mk.OPEN_DEBT))).count()}
            for e in rows]


@router.get("/makeup-sessions/{sid}")
def get_session(sid: int, user: User = Depends(VIEW), db: Session = Depends(get_db)):
    return session_out(db, _get(db, sid), user, full=True)


# ---------------- יצירה, שינוי וביטול ----------------

class SessionIn(BaseModel):
    date: Date
    time: Time
    subject_ids: list[int] = []
    event_ids: list[int] = []


class SessionChangeIn(SessionIn):
    reason: str = ""


class ReasonIn(BaseModel):
    reason: str


@router.post("/makeup-sessions")
def create_session(body: SessionIn, user: User = Depends(SEC), db: Session = Depends(get_db)):
    s = ms.create_session(db, body.date, body.time, body.subject_ids, body.event_ids, user)
    db.commit()
    return session_out(db, s, user, full=True)


def _plan_out(plan: ms.ChangePlan) -> dict:
    def who(mr: MakeupRequest) -> dict:
        return {"request_id": mr.id, "student": mr.debt.student.full_name, "event": mr.debt.event.title,
                "status": mr.status.value, "status_label": MR_STATUS_LABEL[mr.status.value]}
    return {"date_changed": plan.date_changed, "targets_changed": plan.targets_changed,
            "notified": [who(m) for m in plan.keep] if plan.date_changed else [],
            "released": [who(m) for m in plan.release], "over_limit": [who(m) for m in plan.over_limit]}


@router.post("/makeup-sessions/{sid}/preview")
def preview_change(sid: int, body: SessionIn, user: User = Depends(SEC), db: Session = Depends(get_db)):
    """תצוגת השפעה לפני שינוי (טכנולוגי §10.1), בלי לשמור: מי תקבל הודעה, מי תחזור לבחירת מועד,
    ומי תעבור בתאריך החדש את מספר מבחני ההשלמה ביום."""
    s = _get(db, sid)
    subjects, events = ms._load_targets(db, body.subject_ids, body.event_ids)
    return _plan_out(ms.plan_change(db, s, body.date, body.time, subjects, events))


@router.patch("/makeup-sessions/{sid}")
def change_session(sid: int, body: SessionChangeIn, user: User = Depends(SEC), db: Session = Depends(get_db)):
    s = _get(db, sid)
    plan = ms.change_session(db, s, body.date, body.time, body.subject_ids, body.event_ids, body.reason, user)
    db.commit()
    return {**session_out(db, s, user, full=True), "impact": _plan_out(plan)}


@router.post("/makeup-sessions/{sid}/cancel")
def cancel_session(sid: int, body: ReasonIn, user: User = Depends(SEC), db: Session = Depends(get_db)):
    s = _get(db, sid)
    n = ms.cancel_session(db, s, body.reason, user)
    db.commit()
    return {**session_out(db, s, user, full=True), "released": n}


# ---------------- הערות ----------------

class CommentIn(BaseModel):
    text: str


@router.post("/makeup-sessions/{sid}/comments")
def comment_session(sid: int, body: CommentIn, user: User = Depends(WRITE_COMMENT), db: Session = Depends(get_db)):
    s = _get(db, sid)
    ms.add_comment(db, s, body.text, user)
    db.commit()
    db.refresh(s)
    return session_out(db, s, user, full=True)


# ---------------- טופס מבחן השלמה (036) ----------------

def _exam(db: Session, eid: int) -> Event:
    e = db.get(Event, eid)
    if e is None:
        raise HTTPException(404, "המבחן לא נמצא")
    return e


@router.post("/events/{eid}/makeup-form")
async def upload_form(eid: int, file: UploadFile = File(...), user: User = Depends(FORM_ROLES),
                      db: Session = Depends(get_db)):
    """העלאה או החלפה של טופס ההשלמה של מבחן מקורי. מותר: מרכזת המקצוע או מזכירה."""
    e = _exam(db, eid)
    if not can_upload_form(db, user, e):
        forbid("רק מרכזת המקצוע או מזכירה")
    f = await save_upload(db, file, user, FORM_EXTENSIONS, "PDF או Word (DOCX)")
    form, replaced = ms.save_form(db, e, f, user)
    db.commit()
    return {"ok": True, "replaced": replaced, **(_form_out(form) or {})}


@router.get("/events/{eid}/makeup-form")
def get_form(eid: int, user: User = Depends(VIEW), db: Session = Depends(get_db)):
    """הטופס פתוח לצפייה לכל הצוות, כמו ההורדה שלו (security.can_download_file)."""
    _exam(db, eid)
    form = db.get(MakeupForm, eid)
    out = _form_out(form)
    if out is not None:
        out["can_upload"] = can_upload_form(db, user, db.get(Event, eid))
    return out

