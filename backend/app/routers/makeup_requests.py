"""בקשות השלמה וזכאות (משימה M3, #148). נקודות הקצה לפי טכנולוגי §10.2:

- GET  /me/duties                    – כרטיסי החובות הפתוחות של התלמידה (028)
- GET  /makeup-requests/eligibility  – הבקשות שממתינות לזכאות בתחום של המרכזת (031)
- POST /makeup-requests/eligibility  – אישור מרוכז, או דחייה אחת עם נימוק (031). partial=true (U9, #448): כל בקשה לחוד

M4 (#153): הבקשה כוללת יום וסיבה, והאישור משבץ (החלטה 310). נוספו:
- POST /makeup-requests/{id}/see-me            – "תגשי אליי"
- POST /makeup-requests/changes/{id}/decide    – החלפת יום או ביטול של שיבוץ מאושר
- GET  /makeup-requests/by-student?national_id – "חובה להגיע אליה": הבקשות של תלמידה לפי ת"ז

FIX7 (#207): המזכירות פותחת בשם תלמידה באותו מסלול של התלמידה (יום וסיבה, החלטה 312). ה-POST /makeup-requests
הישן (בלי יום ובלי סיבה) הוסר לגמרי (R4, #388, החלטה 1410):
- GET  /makeup-requests/duties/{id}/slots    – הימים האפשריים לחובה, ורשימת הסיבות
- POST /makeup-requests/duties/{id}/request  – בקשה בשם התלמידה: יום וסיבה בשלב אחד
"""
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import Debt, MakeupRequest, MakeupSlot, Role, SlotChangeRequest, User
from ..security import acting_ids, bad, forbid, in_coordinator_scope, my_subject_ids, require_roles
from ..services import bulk
from ..services import makeup_placement as placement
from ..services import postpone_details
from ..services import secretary_approval as sa
from ..services.makeup import subject_coordinator
from ..services import makeup_requests as svc
from ..services.school_calendar import SchoolDays

router = APIRouter()
STUDENT = require_roles(Role.student)
SECRETARY = require_roles(Role.secretary)  # מזכירת-על נחשבת מזכירה
COORD = require_roles(Role.coordinator)
COORD_OR_SECRETARY = require_roles(Role.coordinator, Role.secretary)  # מזכירה: רק אישור, ורק מה שהמרכזת התירה (R2)


def _cards(db: Session, user: User) -> dict:
    from ..services.makeup_placement import OTHER_REASON, reasons
    return {"cards": [svc.duty_card(db, d) for d in svc.open_duties(db, user.student_id)],
            "reasons": reasons(db), "other_reason": OTHER_REASON,
            "detail_kinds": dict(postpone_details.DETAIL_KIND_BY_REASON)}


@router.get("/me/duties")
def my_duties(user: User = Depends(STUDENT), db: Session = Depends(get_db)):
    """רק חובות שעוד צריך להשלים, בלי חובות סגורות ובלי היסטוריית ניסיונות (עסקי §7.2.1)."""
    return _cards(db, user)


@router.get("/me/makeups", deprecated=True)
def my_makeups_legacy(user: User = Depends(STUDENT), db: Session = Depends(get_db)):
    """השם של אב הטיפוס. נשאר זמנית לענפים מקבילים; קוד חדש משתמש ב-/me/duties (החלטה 261)."""
    return _cards(db, user)


# ---------------- FIX7: המזכירות פותחת בשם התלמידה במסלול של M4 ----------------

def _duty(db: Session, did: int) -> Debt:
    d = db.get(Debt, did)
    if d is None:
        raise HTTPException(404, "חובה לא נמצאה")
    return d


@router.get("/makeup-requests/duties/{did}/slots")
def duty_slots(did: int, user: User = Depends(SECRETARY), db: Session = Depends(get_db)):
    """מה שהתלמידה רואה בכפתור "השלמה": הימים שכוללים את המבחן (יום מלא מסומן), והסיבות לבחירה."""
    return {"slots": placement.slot_options(db, _duty(db, did)), "reasons": placement.reasons(db),
            "other_reason": placement.OTHER_REASON, "detail_kinds": dict(postpone_details.DETAIL_KIND_BY_REASON)}


class OnBehalfIn(BaseModel):
    slot_id: int
    reason: str | None = None  # מהרשימה (postponement.reasons)
    reason_text: str | None = None  # סיבה חופשית, או פירוט ל"אחר"
    details: dict | None = None  # כמו בבקשת התלמידה (services/postpone_details)
    note: str | None = None


@router.post("/makeup-requests/duties/{did}/request")
def request_on_behalf(did: int, body: OnBehalfIn, user: User = Depends(SECRETARY), db: Session = Depends(get_db)):
    """המזכירות פותחת בשם התלמידה בדיוק כמו התלמידה (החלטה 312): "נעדרה" – ממתינה לאישור המרכזת עם היום
    והסיבה; "לא עברה" ו"דחייה מאושרת" – שובצה מיד. ההיסטוריה וההודעה לתלמידה רושמות שהמזכירות פתחה."""
    mr = placement.request_makeup(db, _duty(db, did), db.get(MakeupSlot, body.slot_id), body.reason,
                                  body.reason_text, user, details=body.details, note=body.note)
    db.commit()
    return {"request_id": mr.id, "status": mr.status.value}


@router.get("/makeup-requests/eligibility")
def eligibility_queue(user: User = Depends(COORD), db: Session = Depends(get_db)):
    """בקשות שממתינות לזכאות במקצועות של המרכזת (ושל מי שהיא מחליפה), עם הניסיונות הקודמים."""
    sd = SchoolDays(db)
    return [svc.queue_row(db, mr, sd) for mr in
            svc.eligibility_queue(db, my_subject_ids(db, user), acting_ids(db, user))]


class EligibilityIn(BaseModel):
    ids: list[int]
    approve: bool
    note: str | None = None
    show_note_to_student: bool = False  # בדחייה: התלמידה תראה את ההערה (ט29, החלטה 1240)
    # U9 (#448): כל בקשה לחוד, בעסקה משלה – כשל באחת לא מבטל את האחרות, ובתשובה סיכום לכל בקשה.
    # כך אפשר גם לדחות כמה בקשות עם נימוק אחד (כל אחת נדחית לבד, כמו דחייה בודדת)
    partial: bool = False


def _eligibility_decide(db: Session, user: User, mrs: list[MakeupRequest], body: EligibilityIn) -> None:
    """ההחלטה עצמה, בלי commit: אותה בדיקה ואותה לוגיקה לבקשה בודדת, לכמה יחד ולפעולה המרוכזת (U9)."""
    if sa.acts_as_secretary(user):
        by_coord: dict[int, tuple[User, list[MakeupRequest]]] = {}
        for mr in mrs:
            coord = subject_coordinator(db, mr.debt)
            sa.check(db, user, coord, "eligibility", approve=body.approve)
            assert coord is not None
            by_coord.setdefault(coord.id, (coord, []))[1].append(mr)
        for coord, group in by_coord.values():
            svc.decide_eligibility(db, group, coord, True, body.note, typed_by=user)
            for mr in group:
                sa.finish(db, user, coord, "makeup_request", mr.id,
                          f"בקשת השלמה של {mr.debt.student.full_name}: {mr.debt.event.title}", "/coordinator/eligibility")
        return
    for mr in mrs:
        if not in_coordinator_scope(db, user, mr.debt.subject_id, mr.debt.event.owner_id):
            forbid("הבקשה אינה במקצוע שלך")
    svc.decide_eligibility(db, mrs, user, body.approve, body.note, show_note=body.show_note_to_student)


@router.post("/makeup-requests/eligibility")
def eligibility_decide(body: EligibilityIn, user: User = Depends(COORD_OR_SECRETARY), db: Session = Depends(get_db)):
    """אישור מרוכז, או דחייה של בקשה אחת עם נימוק חובה. רק מרכזת המקצוע (או המחליפה שלה).
    מזכירה: רק אישור, ורק אם מרכזת המקצוע התירה (R2, #241); ההיסטוריה בשם המרכזת.
    partial (U9, #448): כל בקשה בעסקה משלה, עד bulk.LIMIT בקשות, והתשובה – סיכום (done, failed, results)."""
    if body.partial:
        def one(rid: int) -> None:
            mr = db.get(MakeupRequest, rid)
            if mr is None:
                raise HTTPException(404, "בקשה לא נמצאה")
            _eligibility_decide(db, user, [mr], body)
        return {"ok": True, **bulk.run_each(db, body.ids, one)}
    ids = list(dict.fromkeys(body.ids))
    if not ids:
        bad("יש לסמן בקשות")
    mrs = db.query(MakeupRequest).filter(MakeupRequest.id.in_(ids)).all()
    if len(mrs) != len(ids):
        raise HTTPException(404, "בקשה לא נמצאה")
    _eligibility_decide(db, user, mrs, body)
    db.commit()
    return {"ok": True, "count": len(mrs)}


@router.get("/makeup-requests/on-behalf")
def on_behalf_queue(user: User = Depends(SECRETARY), db: Session = Depends(get_db)):
    """מה שהמזכירה רשאית לאשר בשם מרכזת (R2, #241): בקשות זכאות, ובקשות לשינוי או ביטול של יום השלמה,
    רק של מרכזות ששויכו אליה (U5, #412) ושהתירו את הסוג הזה. אישור: POST /makeup-requests/eligibility ו-.../changes/{id}/decide."""
    sd = SchoolDays(db)
    return {"eligibility": [svc.queue_row(db, mr, sd) for mr in svc.eligibility_queue_for_secretary(db, user)],
            "changes": placement.changes_for_secretary(db, user)}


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
def change_decide(cid: int, body: ChangeDecideIn, user: User = Depends(COORD_OR_SECRETARY),
                  db: Session = Depends(get_db)):
    """מרכזת המקצוע (או המחליפה) מאשרת או דוחה החלפת יום או ביטול של שיבוץ שאישרה (החלטה 317).
    מזכירה: רק אישור, ורק אם מרכזת המקצוע התירה (R2, #241); ההיסטוריה בשם המרכזת."""
    cr = db.get(SlotChangeRequest, cid)
    if cr is None:
        raise HTTPException(404, "בקשה לא נמצאה")
    if sa.acts_as_secretary(user):
        coord = subject_coordinator(db, cr.request.debt)
        sa.check(db, user, coord, "makeup_change", approve=body.approve)
        assert coord is not None
        placement.decide_change(db, cr, coord, True, body.note, typed_by=user)
        sa.finish(db, user, coord, "makeup_request", cr.request_id,
                  f"{'החלפת יום' if cr.kind == 'change' else 'ביטול יום'} השלמה: {cr.request.debt.event.title}",
                  "/coordinator/eligibility")
        db.commit()
        return {"ok": True}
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
