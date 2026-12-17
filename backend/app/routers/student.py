"""צד התלמידה: הלוח שלי, פרטי אירוע, בקשת דחייה, ההשלמות שלי, החוסרים והתוצאות (089–103)."""
from datetime import date

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ..clock import now, today
from ..db import get_db
from ..models import (
    CallPref, Debt, DebtStatus, Event, EventParticipant, EventSource, EventStatus, InstitutionDay, MakeupRequest,
    MakeupSlot, MRStatus, PostponeRequest, PostponeStatus, Role, SlotChangeRequest, SlotStatus, Student, User,
)
from ..security import bad, forbid, require_roles
from ..services import makeup as mk
from ..services.after_exam import (
    cancel_postpone, missing_for_student, my_results, postpone_state, submit_postpone,
)
from ..services.groups import group_name
from ..services.school_calendar import school_year_bounds
from ..services.util import CALL_PREF_LABEL, DEBT_REASON_STUDENT, EVENT_TYPE_LABEL, POSTPONE_STATUS_LABEL, fmt_time

router = APIRouter(prefix="/me")
STUDENT = require_roles(Role.student, Role.secretary)


def _student(db: Session, user: User, student_id: int | None = None) -> Student:
    """תלמידה – את עצמה. מזכירה – בשם תלמידה (student_id)."""
    if user.has(Role.student):
        return user.student
    if student_id is None:
        bad("יש לבחור תלמידה")
    s = db.get(Student, student_id)
    if s is None:
        raise HTTPException(404, "לא נמצא")
    return s


def _student_view(db: Session, e: Event, p: EventParticipant | None, student: Student) -> dict:
    """שדות להצגה בלבד: בלי הערות פנימיות, קבצים ורשימת משתתפות."""
    d = {"id": e.id, "kind": "event", "type": e.type.value, "type_label": EVENT_TYPE_LABEL[e.type.value],
         "title": e.title, "date": e.date.isoformat(), "time": fmt_time(e.time),
         "group": group_name(db, e.group_type, e.group_id), "group_type": e.group_type.value, "group_id": e.group_id,
         "is_new": p is not None and p.seen_at is None and e.source != EventSource.import_, "moved": e.moved}
    if e.duration_minutes:
        d["duration_minutes"] = e.duration_minutes
    if e.teacher_name:
        d["teacher_name"] = e.teacher_name
    if e.description:
        d["description"] = e.description
    if e.type.value == "project" and e.prep_start:
        d["work_period"] = {"from": e.prep_start.isoformat(), "to": e.date.isoformat()}
    return d


@router.get("/events")
def my_events(start: date | None = None, end: date | None = None, user: User = Depends(require_roles(Role.student)),
              db: Session = Depends(get_db)):
    st = user.student
    ys, ye = school_year_bounds(today())
    start = max(start or ys, ys)
    end = min(end or ye, ye)
    items = []
    rows = (db.query(Event, EventParticipant).join(EventParticipant, EventParticipant.event_id == Event.id)
            .filter(EventParticipant.student_id == st.id, EventParticipant.manually_excluded.is_(False),
                    EventParticipant.pending_add.is_(False), Event.status == EventStatus.published,
                    Event.date.between(start, end)).all())
    for e, p in rows:
        items.append(_student_view(db, e, p, st))
    for d in db.query(InstitutionDay).filter(InstitutionDay.date.between(start, end)).all():
        items.append({"id": f"day-{d.id}", "kind": "holiday", "type": d.type.value,
                      "type_label": "חג" if d.type.value == "holiday" else "חופשה", "title": d.name,
                      "date": d.date.isoformat()})
    mine_slots = {}
    for mr in (db.query(MakeupRequest).join(Debt, Debt.id == MakeupRequest.debt_id)
               .filter(Debt.student_id == st.id, MakeupRequest.status == MRStatus.placed).all()):
        if mr.slot and start <= mr.slot.date <= end:
            mine_slots.setdefault(mr.slot.id, []).append(mr)
            items.append({"id": f"mk-{mr.id}", "kind": "makeup_mine", "type": "makeup", "type_label": "מבחן השלמה",
                          "title": f"{mr.debt.event.title} - השלמה", "date": mr.slot.date.isoformat(),
                          "time": fmt_time(mr.slot.time), "group": ""})
    for s in db.query(MakeupSlot).filter(MakeupSlot.date.between(start, end),
                                         MakeupSlot.status.in_([SlotStatus.published, SlotStatus.changed])).all():
        if s.id in mine_slots:
            continue
        names = ", ".join([x.name for x in s.subjects] + [x.title for x in s.events])
        items.append({"id": f"slot-{s.id}", "kind": "makeup_general", "type": "makeup_general",
                      "type_label": "מועד השלמה", "title": "מועד השלמה" + (f": {names}" if names else ""),
                      "date": s.date.isoformat(), "time": fmt_time(s.time)})
    items.sort(key=lambda x: (x["date"], x.get("time") or ""))
    tabs = [{"key": "all", "label": "הכול"}]
    if st.home_class:
        tabs.append({"key": f"home_class-{st.home_class_id}", "label": st.home_class.name})
    for sp in st.specializations:
        tabs.append({"key": f"specialization-{sp.id}", "label": sp.name})
    return {"items": items, "tabs": tabs, "year": {"start": ys.isoformat(), "end": ye.isoformat()},
            "student": {"name": st.full_name, "home_class": st.home_class.name if st.home_class else None,
                        "specializations": [s.name for s in st.specializations]}}


@router.get("/events/{eid}")
def my_event(eid: int, user: User = Depends(require_roles(Role.student)), db: Session = Depends(get_db)):
    st = user.student
    p = db.query(EventParticipant).filter_by(event_id=eid, student_id=st.id, manually_excluded=False, pending_add=False).first()
    e = db.get(Event, eid)
    if p is None or e is None or e.status != EventStatus.published:
        raise HTTPException(404, "האירוע לא נמצא")
    d = _student_view(db, e, p, st)
    if p.seen_at is None:
        p.seen_at = now()  # תגית "חדש" נעלמת בפתיחה
        db.commit()
    d["postpone"] = postpone_state(db, e, st.id)
    return d


class PostponeIn(BaseModel):
    event_id: int
    reason: str
    reason_text: str | None = None
    student_id: int | None = None


@router.post("/postpone")
def postpone(body: PostponeIn, user: User = Depends(STUDENT), db: Session = Depends(get_db)):
    st = _student(db, user, body.student_id)
    e = db.get(Event, body.event_id)
    if e is None:
        raise HTTPException(404, "לא נמצא")
    r = submit_postpone(db, e, st, body.reason, body.reason_text, user)
    db.commit()
    return {"id": r.id, "status": r.status.value, "message": "עד שתתקבל תשובה, המבחן מתקיים במועדו"}


@router.post("/postpone/{rid}/cancel")
def postpone_cancel(rid: int, user: User = Depends(require_roles(Role.student)), db: Session = Depends(get_db)):
    r = db.get(PostponeRequest, rid)
    if r is None or r.student_id != user.student_id:
        forbid()
    cancel_postpone(db, r, user)
    db.commit()
    return {"ok": True}


@router.get("/requests")
def my_requests(user: User = Depends(require_roles(Role.student)), db: Session = Depends(get_db)):
    out = []
    for r in db.query(PostponeRequest).filter_by(student_id=user.student_id).order_by(PostponeRequest.id.desc()).all():
        out.append({"id": r.id, "event_id": r.event_id, "event": r.event.title, "event_date": r.event.date.isoformat(),
                    "reason": r.reason, "status": r.status.value, "status_label": POSTPONE_STATUS_LABEL[r.status.value],
                    "decision_note": r.decision_note if r.status == PostponeStatus.rejected else None,
                    "created_at": r.created_at.isoformat(), "by_secretary": r.submitted_by_id is not None})
    return out


# ---------------- ההשלמות שלי (028–035, 040, 043) ----------------

def student_status_label(debt: Debt) -> tuple[str, str | None]:
    """מיפוי אחד מהסטטוסים הפנימיים לניסוח לתלמידה, והפעולה הבאה."""
    a = mk.active_request(debt)
    if a is None:
        return "טרם הוגשה בקשה", "request"
    return {
        MRStatus.awaiting_eligibility: ("ממתינה לאישור המרכזת", None),
        MRStatus.awaiting_session_choice: ("אפשר לבחור מועד", "pick"),
        MRStatus.awaiting_exception: ("ממתינה לאישור המרכזת", None),  # מבחן שלישי ביום (BR-16)
        MRStatus.awaiting_placement: ("ממתינה לאישור המזכירות", None),
        MRStatus.placed: ("שובצת", "assigned"),
    }[a.status]


def debt_card(db: Session, d: Debt) -> dict:
    label, action = student_status_label(d)
    a = mk.active_request(d)
    card = {"id": d.id, "subject": d.subject.name if d.subject else d.event.title, "event": d.event.title,
            "event_date": d.event.date.isoformat(), "reason": DEBT_REASON_STUDENT[d.reason.value],
            "status_label": label, "next_action": action, "attempts": len(d.requests),
            "request_opened_at": a.created_at.isoformat() if a else None, "request_id": a.id if a else None}
    if a and a.status == MRStatus.placed and a.slot:
        card["slot"] = {"date": a.slot.date.isoformat(), "time": fmt_time(a.slot.time)}
        card["call_pref"] = a.call_pref.value
        card["can_request_change"] = (a.slot.date - today()).days >= 1
        card["change_request_pending"] = db.query(SlotChangeRequest).filter_by(request_id=a.id, status="pending").first() is not None
    if a and a.status == MRStatus.awaiting_placement and a.slot:
        card["slot"] = {"date": a.slot.date.isoformat(), "time": fmt_time(a.slot.time)}
    return card


@router.get("/makeups")
def my_makeups(user: User = Depends(require_roles(Role.student)), db: Session = Depends(get_db)):
    """רק חובות שעוד צריך להשלים. בלי היסטוריית ניסיונות ובלי חובות שנסגרו."""
    debts = db.query(Debt).filter(Debt.student_id == user.student_id,
                                  Debt.status.in_([DebtStatus.open, DebtStatus.in_progress])).order_by(Debt.created_at).all()
    return {"cards": [debt_card(db, d) for d in debts],
            "call_options": [{"value": k, "label": v} for k, v in CALL_PREF_LABEL.items()]}


class DebtIdsIn(BaseModel):
    debt_ids: list[int]


@router.post("/makeups/request")
def my_open_request(body: DebtIdsIn, user: User = Depends(require_roles(Role.student)), db: Session = Depends(get_db)):
    debts = db.query(Debt).filter(Debt.id.in_(body.debt_ids), Debt.student_id == user.student_id).all()
    if not debts or len(debts) != len(body.debt_ids):
        bad("יש לסמן חובות")
    mk.open_requests(db, debts, user)
    db.commit()
    return {"ok": True}


@router.get("/makeups/{did}/slots")
def slots_for_debt(did: int, user: User = Depends(require_roles(Role.student)), db: Session = Depends(get_db)):
    d = db.get(Debt, did)
    if d is None or d.student_id != user.student_id:
        forbid()
    return [{"id": s.id, "date": s.date.isoformat(), "time": fmt_time(s.time),
             "needs_approval": len(mk.makeups_on_day(db, d.student_id, s.date)) >= 2}
            for s in mk.slots_for(db, d)]


class PickIn(BaseModel):
    slot_id: int


@router.post("/makeups/{did}/pick")
def pick(did: int, body: PickIn, user: User = Depends(require_roles(Role.student)), db: Session = Depends(get_db)):
    d = db.get(Debt, did)
    if d is None or d.student_id != user.student_id:
        forbid()
    a = mk.active_request(d)
    if a is None:
        bad("אין בקשה פעילה")
    res = mk.pick_slot(db, a, db.get(MakeupSlot, body.slot_id), user)
    db.commit()
    return res


class CallPrefIn(BaseModel):
    pref: CallPref


@router.post("/makeups/{did}/call-pref")
def call_pref(did: int, body: CallPrefIn, user: User = Depends(require_roles(Role.student)), db: Session = Depends(get_db)):
    d = db.get(Debt, did)
    if d is None or d.student_id != user.student_id:
        forbid()
    a = mk.active_request(d)
    if a is None or a.status != MRStatus.placed:
        bad("אפשר לבחור מועד צינתוק אחרי השיבוץ")
    mk.set_call_pref(db, a, body.pref)
    db.commit()
    return {"ok": True}


class ChangeIn(BaseModel):
    kind: str
    reason: str


@router.post("/makeups/{did}/change")
def change_request(did: int, body: ChangeIn, user: User = Depends(require_roles(Role.student)), db: Session = Depends(get_db)):
    d = db.get(Debt, did)
    if d is None or d.student_id != user.student_id:
        forbid()
    a = mk.active_request(d)
    if a is None:
        bad("אין שיבוץ")
    mk.request_slot_change(db, a, body.kind, body.reason, user)
    db.commit()
    return {"ok": True}


@router.get("/missing")
def my_missing(user: User = Depends(require_roles(Role.student)), db: Session = Depends(get_db)):
    ys, ye = school_year_bounds(today())
    return missing_for_student(db, user.student_id, ys, ye)


@router.get("/results")
def my_results_api(user: User = Depends(require_roles(Role.student)), db: Session = Depends(get_db)):
    return my_results(db, user.student_id)
