"""צד התלמידה: הלוח שלי, פרטי אירוע, בקשת דחייה, ההשלמות שלי והתוצאות (089–103)."""
from datetime import date

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from ..clock import now
from ..db import get_db
from ..models import (
    CallPref, Debt, Event, EventStatus, MakeupSlot, MRStatus, PostponeRequest, PostponeStatus, Role,
    Student, User,
)
from ..security import bad, forbid, require_roles
from ..services import chain, coordinator_prefs
from ..services import makeup as mk
from ..services import makeup_placement as placement
from ..services import student_calendar as cal
from ..services.after_exam import (
    cancel_postpone, my_results, postpone_state, submit_postpone,
)
from ..services.util import POSTPONE_STATUS_LABEL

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
    pending: bool = False  # מבחן השלמה שעוד ממתין לאישור המרכזת – באפור (M4)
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

# כרטיסי החובות (GET /me/duties) ופתיחת בקשה (POST /makeup-requests): routers/makeup_requests.py (M3).


def _my_debt(db: Session, user: User, did: int) -> Debt:
    d = db.get(Debt, did)
    if d is None or d.student_id != user.student_id:
        forbid()
    return d


@router.get("/makeups/{did}/slots")
def slots_for_debt(did: int, user: User = Depends(require_roles(Role.student)), db: Session = Depends(get_db)):
    """ימי ההשלמה האפשריים לחובה (רק כאלה שכוללים את המבחן). יום מלא מסומן full ולא ניתן לבחירה (M4)."""
    return placement.slot_options(db, _my_debt(db, user, did))


class MakeupRequestIn(BaseModel):
    slot_id: int
    reason: str | None = None  # מהרשימה (postponement.reasons)
    reason_text: str | None = None  # סיבה חופשית, או פירוט ל"אחר"


@router.post("/makeups/{did}/request")
def request_makeup(did: int, body: MakeupRequestIn, user: User = Depends(require_roles(Role.student)),
                   db: Session = Depends(get_db)):
    """כפתור "השלמה": יום וסיבה בשלב אחד (M4, הצעה §4). "נעדרה" – ממתינה לאישור המרכזת; אחרת – שובצה."""
    d = _my_debt(db, user, did)
    mr = placement.request_makeup(db, d, db.get(MakeupSlot, body.slot_id), body.reason, body.reason_text, user)
    db.commit()
    return {"request_id": mr.id, "status": mr.status.value}


@router.post("/makeups/{did}/return-to-original")
def return_to_original(did: int, user: User = Depends(require_roles(Role.student)), db: Session = Depends(get_db)):
    """C2 (#166): מבחן הקודש שלי עבר להשלמה בגלל שרשרת החלפות, והשעות מאפשרות לעשות את שני המבחנים: אני חוזרת
    ליום המקורי. החובה מתבטלת."""
    d = db.get(Debt, did)
    if d is None or d.student_id != user.student_id:
        forbid()
    assert d is not None
    chain.return_to_kodesh_day(db, d.student, d.event, user)
    db.commit()
    return {"ok": True}


class PickIn(BaseModel):
    slot_id: int


@router.post("/makeups/{did}/pick")
def pick(did: int, body: PickIn, user: User = Depends(require_roles(Role.student)), db: Session = Depends(get_db)):
    """בחירת יום או החלפת יום לבקשה פעילה. שיבוץ שהמרכזת אישרה – ההחלפה עוברת לאישורה (החלטה 317)."""
    a = mk.active_request(_my_debt(db, user, did))
    if a is None:
        bad("אין בקשה פעילה")
    res = placement.pick(db, a, db.get(MakeupSlot, body.slot_id), user)
    db.commit()
    return res


class WithdrawIn(BaseModel):
    reason: str | None = None


@router.post("/makeups/{did}/withdraw")
def withdraw(did: int, body: WithdrawIn, user: User = Depends(require_roles(Role.student)),
             db: Session = Depends(get_db)):
    """ביטול: בקשת החלפה שממתינה, בקשה שממתינה לאישור, או שיבוץ (שיבוץ מאושר – באישור המרכזת, עם סיבה)."""
    a = mk.active_request(_my_debt(db, user, did))
    if a is None:
        bad("אין בקשה פעילה")
    res = placement.withdraw(db, a, user, body.reason)
    db.commit()
    return res


class CallPrefIn(BaseModel):
    pref: CallPref


@router.post("/makeups/{did}/call-pref")
def call_pref(did: int, body: CallPrefIn, user: User = Depends(require_roles(Role.student)), db: Session = Depends(get_db)):
    a = mk.active_request(_my_debt(db, user, did))
    if a is None or a.status != MRStatus.placed:
        bad("אפשר לבחור מועד צינתוק אחרי השיבוץ")
    mk.set_call_pref(db, a, body.pref)
    db.commit()
    return {"ok": True}


@router.get("/results")
def my_results_api(user: User = Depends(require_roles(Role.student)), db: Session = Depends(get_db)):
    return my_results(db, user.student_id)


@router.get("/subject-messages")
def my_subject_messages(user: User = Depends(require_roles(Role.student)), db: Session = Depends(get_db)):
    """המסרים הקבועים של מרכזות המקצועות שלי (U2, הגדרה אישית של המרכזת)."""
    return coordinator_prefs.messages_for_student(db, user.student)
