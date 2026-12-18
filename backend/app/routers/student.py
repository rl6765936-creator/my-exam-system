"""צד התלמידה: הלוח שלי, פרטי אירוע, בקשת דחייה, ההשלמות שלי, החוסרים והתוצאות (089–103)."""
from datetime import date

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from ..clock import now, today
from ..db import get_db
from ..models import (
    CallPref, Debt, DebtStatus, Event, EventStatus, MakeupSlot, MRStatus, PostponeRequest, PostponeStatus, Role,
    SlotChangeRequest, Student, User,
)
from ..security import bad, forbid, require_roles
from ..services import makeup as mk
from ..services import student_calendar as cal
from ..services.after_exam import (
    cancel_postpone, missing_for_student, my_results, postpone_state, submit_postpone,
)
from ..services.school_calendar import school_year_bounds
from ..services.util import CALL_PREF_LABEL, DEBT_REASON_STUDENT, POSTPONE_STATUS_LABEL, fmt_time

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


class WorkPeriodOut(BaseModel):
    model_config = ConfigDict(populate_by_name=True)
    from_: str = Field(alias="from")
    to: str


class BoardItemOut(BaseModel):
    """פריט בלוח של התלמידה (S1). רק שדות להצגה: בלי הערות פנימיות, קבצים ורשימת משתתפות (עסקי §5.2.2)."""
    id: int | str
    kind: str  # event / holiday / makeup_mine / makeup_general
    type: str
    type_label: str
    title: str
    date: str
    time: str | None = None
    group: str | None = None
    group_type: str | None = None
    group_id: int | None = None
    tab: str | None = None  # הלשונית של הפריט; None = מופיע בכל הלשוניות (החלטה 241)
    specialization: str | None = None  # לתגית ההתמחות בלשונית "הכול"
    is_new: bool = False
    moved: bool = False
    duration_minutes: int | None = None
    teacher_name: str | None = None
    description: str | None = None
    work_period: WorkPeriodOut | None = None


class BoardTabOut(BaseModel):
    key: str
    label: str


class BoardYearOut(BaseModel):
    start: str
    end: str


class BoardStudentOut(BaseModel):
    name: str
    home_class: str | None
    specializations: list[str]


class BoardOut(BaseModel):
    items: list[BoardItemOut]
    tabs: list[BoardTabOut]
    year: BoardYearOut
    student: BoardStudentOut


class StudentEventOut(BoardItemOut):
    postpone: dict | None = None


@router.get("/events", response_model=BoardOut)
def my_events(start: date | None = None, end: date | None = None, user: User = Depends(require_roles(Role.student)),
              db: Session = Depends(get_db)):
    """הלוח שלי (089): כל מה שמופיע בלוח בטווח, בתוך שנת הלימודים הנוכחית. בלי טווח – כל השנה."""
    st = user.student
    start, end, ys, ye = cal.year_range(start, end)
    items = cal.board_items(db, st, start, end) if start <= end else []
    return {"items": items, "tabs": cal.board_tabs(st), "year": {"start": ys.isoformat(), "end": ye.isoformat()},
            "student": {"name": st.full_name, "home_class": st.home_class.name if st.home_class else None,
                        "specializations": [s.name for s in st.specializations]}}


@router.get("/events/{eid}", response_model=StudentEventOut)
def my_event(eid: int, user: User = Depends(require_roles(Role.student)), db: Session = Depends(get_db)):
    """חלונית פרטי אירוע (093). אירוע שהיא לא משתתפת בו, או שלא פורסם: 404."""
    st = user.student
    p = cal.visible_participation(db, st.id, eid)
    e = db.get(Event, eid)
    if p is None or e is None or e.status != EventStatus.published:
        raise HTTPException(404, "האירוע לא נמצא")
    d = cal.event_view(db, e, p)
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
