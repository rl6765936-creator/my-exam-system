"""בקשות דחייה (P1, #161): התלמידה מגישה, עוקבת ומבטלת; מרכזת המקצוע מחליטה. הלוגיקה: services/postponements.py.

הנתיבים נשארו כמו באב הטיפוס (`/me/postpone`, `/me/requests`, `/postpone`), ולא לפי טכנולוגי §10.2 (החלטה 740)."""
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import func
from sqlalchemy.orm import Session, selectinload

from ..db import get_db
from ..models import Event, PostponeRequest, PostponeStatus, Role, Student, Subject, User
from ..services import bulk
from ..services import secretary_approval as sa
from ..services.coordinator_prefs import SECRETARY_POSTPONE, secretary_allowed
from ..security import acting_ids, bad, forbid, is_secretary, require_roles, secretary_serves, served_coordinator_ids
from ..services import postponements as pp
from ..services.attendance import approver_for_list

student_router = APIRouter(prefix="/me")
router = APIRouter()
LIST_LIMIT = 300  # מקסימום שורות ברשימה, אחרי סינון ההיקף
STUDENT = require_roles(Role.student, Role.secretary)  # מזכירה מגישה בשם התלמידה (החלטה 21)


def _student(db: Session, user: User, student_id: int | None) -> Student:
    """תלמידה – את עצמה. מזכירה – בשם תלמידה (student_id)."""
    if user.has(Role.student):
        return user.student
    if student_id is None:
        bad("יש לבחור תלמידה")
    s = db.get(Student, student_id)
    if s is None:
        raise HTTPException(404, "לא נמצא")
    return s


class PostponeIn(BaseModel):
    event_id: int
    reason: str | None = None  # מהרשימה (postponement.reasons), או "אחר" עם טקסט חופשי
    reason_text: str | None = None
    student_id: int | None = None
    details: dict | None = None  # לפי העילה (services/postpone_details): שמחה משפחתית, מחלה
    note: str | None = None  # "להוסיף למרכזת עוד משהו", עד 500 תווים


@student_router.post("/postpone")
def submit(body: PostponeIn, user: User = Depends(STUDENT), db: Session = Depends(get_db)):
    st = _student(db, user, body.student_id)
    e = db.get(Event, body.event_id)
    if e is None:
        raise HTTPException(404, "לא נמצא")
    r = pp.submit(db, e, st, body.reason, body.reason_text, user, details=body.details, note=body.note)
    db.commit()
    return {"id": r.id, "status": r.status.value, "urgent": r.urgent, "message": pp.WAITING_MESSAGE}


@student_router.post("/postpone/{rid}/cancel")
def cancel(rid: int, user: User = Depends(require_roles(Role.student)), db: Session = Depends(get_db)):
    r = db.get(PostponeRequest, rid)
    if r is None or r.student_id != user.student_id:
        forbid()
    pp.cancel(db, r, user)
    db.commit()
    return {"ok": True}


@student_router.get("/requests")
def my_requests(user: User = Depends(require_roles(Role.student)), db: Session = Depends(get_db)):
    return pp.my_requests(db, user.student_id)


# ---------------- צד המרכזת (099) ----------------

class DecideIn(BaseModel):
    approve: bool
    note: str | None = None


def _decide(db: Session, user: User, r: PostponeRequest, body: DecideIn) -> None:
    """ההחלטה על בקשה אחת, בלי commit: אותה בדיקה ואותה לוגיקה בהחלטה בודדת ובפעולה המרוכזת (U9, #448)."""
    appr = approver_for_list(db, r.event)
    if sa.acts_as_secretary(user):
        # מזכירה: רק אישור, ורק אם מרכזת המקצוע התירה (R2, #241). ההיסטוריה בשם המרכזת, והמזכירה מקלידה
        sa.check(db, user, appr, "postpone", approve=body.approve)
        assert appr is not None
        pp.decide(db, r, appr, True, body.note, typed_by=user)
        sa.finish(db, user, appr, "postpone", r.id, f"בקשת דחייה של {r.student.full_name}: {r.event.title}", "/postpone")
        return
    if appr is None or appr.id not in acting_ids(db, user):
        forbid("רק מרכזת המקצוע מחליטה על בקשת דחייה")
    pp.decide(db, r, user, body.approve, body.note)


def _request(db: Session, rid: int) -> PostponeRequest:
    r = db.get(PostponeRequest, rid)
    if r is None:
        raise HTTPException(404, "לא נמצא")
    return r


@router.post("/postpone/{rid}/decide")
def decide(rid: int, body: DecideIn, user: User = Depends(require_roles(Role.coordinator, Role.secretary)),
           db: Session = Depends(get_db)):
    _decide(db, user, _request(db, rid), body)
    db.commit()
    return {"ok": True}


class BulkDecideIn(DecideIn):
    ids: list[int]


@router.post("/postpone/bulk-decide")
def bulk_decide(body: BulkDecideIn, user: User = Depends(require_roles(Role.coordinator, Role.secretary)),
                db: Session = Depends(get_db)):
    """U9 (#448): אישור או דחייה של כל הנבחרות (בדחייה – נימוק אחד לכולן). כל בקשה עוברת את ההחלטה הבודדת,
    בעסקה משלה: כשל באחת לא מבטל את האחרות. התשובה: done, failed, ולכל בקשה ok והסיבה."""
    return bulk.run_each(db, body.ids, lambda rid: _decide(db, user, _request(db, rid), body))


@router.get("/postpone")
def postpone_list(user: User = Depends(require_roles(Role.coordinator, Role.secretary)),
                  db: Session = Depends(get_db)):
    out = []
    mine = acting_ids(db, user)
    # המאשרת היא מרכזת המקצוע, ובלי מקצוע – בעלת האירוע (approver_for_list). הסינון לפי היקף נעשה בשאילתה
    # וקודם למגבלה, כדי שבקשות של מקצועות אחרים לא יסתירו את שלה; האירועים, התלמידות והמאשרות נטענים
    # יחד, ולא שאילתה לכל בקשה במוסד (FIX77, החלטה 1490)
    approver_id = func.coalesce(Subject.coordinator_id, Event.owner_id)
    q = (db.query(PostponeRequest, approver_id).join(Event, Event.id == PostponeRequest.event_id)
         .outerjoin(Subject, Subject.id == Event.subject_id)
         .options(selectinload(PostponeRequest.student), selectinload(PostponeRequest.event)))
    if not is_secretary(user):
        q = q.filter(approver_id.in_(list(mine)))
    rows = q.order_by(PostponeRequest.id.desc()).limit(LIST_LIMIT).all()
    approvers = {u.id: u for u in db.query(User).filter(User.id.in_(list({a for _r, a in rows if a is not None})))}
    allowed: dict[int, bool] = {}
    served = served_coordinator_ids(db, user)
    for r, aid in rows:
        appr = approvers.get(aid) if aid is not None else None
        in_scope = appr is not None and appr.id in mine
        if appr is not None and appr.id not in allowed and sa.acts_as_secretary(user):
            # U5 (#412): רק מרכזת ששויכה למזכירה, ושהתירה בקשות דחייה
            allowed[appr.id] = (secretary_serves(db, user, appr.id, served)
                                and secretary_allowed(db, appr, SECRETARY_POSTPONE))
        out.append({"id": r.id, "student": r.student.full_name, "event": r.event.title, "event_id": r.event_id,
                    "event_date": r.event.date.isoformat(), "reason": r.reason, "reason_text": r.reason_text,
                    "details": r.details, "note": r.note,
                    "status": r.status.value, "status_label": pp.POSTPONE_STATUS_LABEL[r.status.value],
                    "decision_note": r.decision_note, "urgent": r.urgent,
                    "by_secretary": r.submitted_by_id is not None,
                    "can_decide": not sa.acts_as_secretary(user) and in_scope,  # כמו ב-decide, גם למרכזת שהיא גם מזכירה
                    # R2 (#241): מזכירה רשאית לאשר בשם מרכזת המקצוע, אם היא התירה בקשות דחייה
                    "secretary_can_approve": bool(sa.acts_as_secretary(user) and r.status == PostponeStatus.pending
                                                  and appr is not None and allowed[appr.id])})
    return out
