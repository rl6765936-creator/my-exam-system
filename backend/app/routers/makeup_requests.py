"""בקשות השלמה וזכאות (משימה M3, #148). נקודות הקצה לפי טכנולוגי §10.2:

- GET  /me/duties                    – כרטיסי החובות הפתוחות של התלמידה (028)
- POST /makeup-requests              – פתיחת בקשה לחובה אחת או כמה: התלמידה, או המזכירות בשמה (029, 030)
- GET  /makeup-requests/eligibility  – הבקשות שממתינות לזכאות בתחום של המרכזת (031)
- POST /makeup-requests/eligibility  – אישור מרוכז, או דחייה אחת עם נימוק (031)

M4 (#153): הבקשה כוללת יום וסיבה, והאישור משבץ (החלטה 310). נוספו:
- POST /makeup-requests/{id}/see-me            – "תגשי אליי"
- POST /makeup-requests/changes/{id}/decide    – החלפת יום או ביטול של שיבוץ מאושר
- GET  /makeup-requests/by-student?national_id – "חובה להגיע אליה": הבקשות של תלמידה לפי ת"ז
"""
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import Debt, MakeupRequest, Role, SlotChangeRequest, Student, User
from ..security import acting_ids, bad, forbid, has_role, in_coordinator_scope, is_super, my_subject_ids, require_roles
from ..services import makeup_placement as placement
from ..services import makeup_requests as svc
from ..services.school_calendar import SchoolDays
from ..services.util import CALL_PREF_LABEL, MR_STATUS_LABEL

router = APIRouter()
STUDENT = require_roles(Role.student)
OPENERS = require_roles(Role.student, Role.secretary)
COORD = require_roles(Role.coordinator)
COORD_OR_SUPER = require_roles(Role.coordinator, Role.super_role)


def _cards(db: Session, user: User) -> dict:
    from ..services.makeup_placement import OTHER_REASON, reasons
    return {"cards": [svc.duty_card(db, d) for d in svc.open_duties(db, user.student_id)],
            "call_options": [{"value": k, "label": v} for k, v in CALL_PREF_LABEL.items()],
            "reasons": reasons(db), "other_reason": OTHER_REASON}


@router.get("/me/duties")
def my_duties(user: User = Depends(STUDENT), db: Session = Depends(get_db)):
    """רק חובות שעוד צריך להשלים, בלי חובות סגורות ובלי היסטוריית ניסיונות (עסקי §7.2.1)."""
    return _cards(db, user)


@router.get("/me/makeups", deprecated=True)
def my_makeups_legacy(user: User = Depends(STUDENT), db: Session = Depends(get_db)):
    """השם של אב הטיפוס. נשאר זמנית לענפים מקבילים; קוד חדש משתמש ב-/me/duties (החלטה 261)."""
    return _cards(db, user)


class OpenIn(BaseModel):
    duty_ids: list[int]
    student_id: int | None = None  # מזכירה: בשם איזו תלמידה. תלמידה: לא נדרש


def request_out(mr: MakeupRequest) -> dict:
    return {"id": mr.id, "duty_id": mr.debt_id, "attempt": mr.attempt_no, "status": mr.status.value,
            "status_label": MR_STATUS_LABEL[mr.status.value], "batch_id": mr.batch_id,
            "opened_by": mr.opened_by.full_name if mr.opened_by else None, "created_at": mr.created_at.isoformat()}


@router.post("/makeup-requests")
def open_requests(body: OpenIn, user: User = Depends(OPENERS), db: Session = Depends(get_db)):
    """בקשה נפרדת לכל חובה שסומנה, עם batch_id משותף. הכול או כלום."""
    if has_role(user, Role.student):
        if body.student_id not in (None, user.student_id):
            forbid()
        student_id = user.student_id
    else:
        if body.student_id is None:
            bad("יש לבחור תלמידה")
        if db.get(Student, body.student_id) is None:
            raise HTTPException(404, "התלמידה לא נמצאה")
        student_id = body.student_id
    if not body.duty_ids:
        bad("יש לסמן חובות")
    duties = db.query(Debt).filter(Debt.id.in_(body.duty_ids)).all()
    if len(duties) != len(set(body.duty_ids)):
        raise HTTPException(404, "חובה לא נמצאה")
    if any(d.student_id != student_id for d in duties):
        if has_role(user, Role.student):
            forbid()
        bad("החובה אינה של התלמידה שנבחרה")
    mrs = svc.open_requests(db, duties, user)
    db.commit()
    return {"batch_id": mrs[0].batch_id, "requests": [request_out(m) for m in mrs]}


@router.get("/makeup-requests/eligibility")
def eligibility_queue(user: User = Depends(COORD_OR_SUPER), db: Session = Depends(get_db)):
    """בקשות שממתינות לזכאות במקצועות של המרכזת (ושל מי שהיא מחליפה), עם הניסיונות הקודמים.
    תפקיד-על (#201): כל הבקשות במוסד, ובכל שורה super_may_decide (דחוף או שהמרכזת לא ענתה בזמן)."""
    sd = SchoolDays(db)
    if is_super(user) and not has_role(user, Role.coordinator):
        mrs = svc.all_awaiting_eligibility(db)
    else:
        mrs = svc.eligibility_queue(db, my_subject_ids(db, user), acting_ids(db, user))
    rows = [svc.queue_row(db, mr, sd) for mr in mrs]
    if is_super(user):
        for mr, row in zip(mrs, rows):
            row["super_may_decide"] = svc.super_may_decide(db, mr, row)
    return rows


class EligibilityIn(BaseModel):
    ids: list[int]
    approve: bool
    note: str | None = None


@router.post("/makeup-requests/eligibility")
def eligibility_decide(body: EligibilityIn, user: User = Depends(COORD_OR_SUPER), db: Session = Depends(get_db)):
    """אישור מרוכז, או דחייה של בקשה אחת עם נימוק חובה. מרכזת המקצוע (או המחליפה שלה).
    תפקיד-על (#201): בקשה שאינה בתחום שלה – רק כשהיא דחופה או שהמרכזת לא ענתה בזמן, עם סיבה חובה (note)."""
    ids = list(dict.fromkeys(body.ids))
    if not ids:
        bad("יש לסמן בקשות")
    mrs = db.query(MakeupRequest).filter(MakeupRequest.id.in_(ids)).all()
    if len(mrs) != len(ids):
        raise HTTPException(404, "בקשה לא נמצאה")
    others = [mr for mr in mrs if not in_coordinator_scope(db, user, mr.debt.subject_id, mr.debt.event.owner_id)]
    if others and not is_super(user):
        forbid("הבקשה אינה במקצוע שלך")
    if others:
        svc.decide_eligibility_by_super(db, mrs, user, body.approve, body.note, others)
    else:
        svc.decide_eligibility(db, mrs, user, body.approve, body.note)
    db.commit()
    return {"ok": True, "count": len(mrs)}


# ---------------- M4: "תגשי אליי", החלפת יום, חיפוש לפי ת"ז ----------------

def _coord_request(db: Session, user: User, rid: int) -> MakeupRequest:
    mr = db.get(MakeupRequest, rid)
    if mr is None:
        raise HTTPException(404, "בקשה לא נמצאה")
    if not in_coordinator_scope(db, user, mr.debt.subject_id, mr.debt.event.owner_id):
        forbid("הבקשה אינה במקצוע שלך")
    return mr


@router.post("/makeup-requests/{rid}/see-me")
def see_me(rid: int, user: User = Depends(COORD), db: Session = Depends(get_db)):
    """"תגשי אליי": הבקשה נשארת ממתינה, והתלמידה מקבלת הודעה להגיע למרכזת."""
    placement.see_me(db, _coord_request(db, user, rid), user)
    db.commit()
    return {"ok": True}


class ChangeDecideIn(BaseModel):
    approve: bool
    note: str | None = None


@router.post("/makeup-requests/changes/{cid}/decide")
def change_decide(cid: int, body: ChangeDecideIn, user: User = Depends(COORD), db: Session = Depends(get_db)):
    """מרכזת המקצוע (או המחליפה) מאשרת או דוחה החלפת יום או ביטול של שיבוץ שאישרה (החלטה 317)."""
    cr = db.get(SlotChangeRequest, cid)
    if cr is None:
        raise HTTPException(404, "בקשה לא נמצאה")
    _coord_request(db, user, cr.request_id)
    placement.decide_change(db, cr, user, body.approve, body.note)
    db.commit()
    return {"ok": True}


@router.get("/makeup-requests/by-student")
def by_student(national_id: str, user: User = Depends(COORD), db: Session = Depends(get_db)):
    """"חובה להגיע אליה": המרכזת פותחת לפי ת"ז את הבקשות הממתינות של התלמידה, בתחום שלה בלבד."""
    st, mrs = placement.requests_for_national_id(db, user, national_id)
    if st is None:
        return {"student": None, "requests": []}  # ת"ז לא מוכרת: אין מה להראות (ולא חושפים כלום)
    sd = SchoolDays(db)
    return {"student": {"id": st.id, "name": st.full_name, "national_id": st.national_id,
                        "home_class": st.home_class.name if st.home_class else None},
            "requests": [svc.queue_row(db, mr, sd) for mr in mrs]}
