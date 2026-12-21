"""נוכחות ותוצאות של המבחן המקורי (טכנולוגי §10.2, מודול attendance; Issue #144, שני שלבים – U1 #184).

מי מורשית (עסקי §4): נוכחות (ייבוא ותיקון ידני), רשימת מי שלא עברה וצפייה – מרכזת (רק מבחנים שלה)
ומזכירות. אין אישור רשימה של מרכזת (U1). תלמידה רואה את שלה ב-GET /api/me/results (routers/student.py).
"""
from typing import Annotated

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import AttendanceResult, AttStatus, Event, Role, User
from ..security import NOT_ASSIGNED, bad, can_enter_results, can_view_results, forbid, require_roles, require_visible_event
from ..services import attendance as att
from ..services import files, importer

router = APIRouter()
RESULTS_ROLES = require_roles(Role.coordinator, Role.secretary)
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def event_for_results(db: Session, user: User, eid: int, *, enter: bool = False) -> Event:
    """המבחן, אם המשתמשת רשאית לראות את התוצאות שלו: מזכירה – כל מבחן; מרכזת – רק מבחנים שלה
    (שלה או של מי שהיא מחליפה, או במקצוע שלה). אחרת 403.
    enter=True – הזנה או תיקון: מזכירה רק במבחן של מרכזת ששויכה אליה (U5, #412)."""
    e = db.get(Event, eid)
    if e is None:
        raise HTTPException(404, "לא נמצא")
    require_visible_event(user, e)  # טיוטה פרטית של אחרת: 404 (החלטה 985)
    if not can_view_results(db, user, e):
        forbid("מרכזת רואה רק מבחנים שלה")
    if enter and not can_enter_results(db, user, e):
        forbid(NOT_ASSIGNED)
    return e


@router.get("/events/{eid}/results")
def results(eid: int, status: AttStatus | None = None, user: User = Depends(RESULTS_ROLES),
            db: Session = Depends(get_db)):
    """טבלת המשתתפות (020): נוכחות ותוצאה לכל אחת, מונים וסטטוס הרשימה. status=not_entered – רק "טרם הוזן"."""
    e = event_for_results(db, user, eid)
    out = att.results_view(db, e, user, status)
    # מזכירה שאינה משויכת למרכזת המבחן רואה, אבל לא מזינה (U5, #412). הלקוח מסתיר את כפתורי ההזנה
    out["can_enter"] = can_enter_results(db, user, e)
    db.commit()  # שורות "טרם הוזן" שנוצרו למשתתפות חדשות
    return out


@router.get("/events/{eid}/results/template.xlsx")
def results_template(eid: int, user: User = Depends(RESULTS_ROLES), db: Session = Depends(get_db)):
    """תבנית אקסל ריקה למבחן, עם שם ות"ז של כל משתתפת (019)."""
    e = event_for_results(db, user, eid)
    data = importer.template_xlsx(att.template_columns(db), att.template_rows(db, e))
    return Response(data, media_type=XLSX, headers={"Content-Disposition": f"attachment; filename=results-{e.id}.xlsx"})


@router.post("/events/{eid}/results/import")
async def results_import(eid: int, file: UploadFile = File(...), user: User = Depends(RESULTS_ROLES),
                         db: Session = Depends(get_db)):
    """העלאת הקובץ של המורה: תצוגה מקדימה דרך רכיב הייבוא המשותף (kind=attendance). שמירה:
    POST /api/imports/{id}/commit, כמו בכל ייבוא."""
    e = event_for_results(db, user, eid, enter=True)
    att.check_results_event(e)
    att.check_attendance_stage(e)
    _, content = await files.read_checked_upload(file, (".xlsx",), "קובץ Excel (xlsx)")
    job = importer.create(db, "attendance", content, file.filename or "results.xlsx", user, {"event_id": e.id})
    db.commit()
    return importer.view(db, job)


class ResultPatch(BaseModel):
    status: AttStatus
    # מספר סופי, 0 ומעלה: NaN / Infinity לא ניתנים לקידוד ב-JSON ומפילים את המסך (FIX37, החלטה 1070).
    # לא נשלח – הציון הקיים נשאר; null מפורש – מוחק אותו
    score: Annotated[float, Field(ge=0, allow_inf_nan=False)] | None = None
    reason: str | None = None


@router.patch("/results/{rid}")
def patch_result(rid: int, body: ResultPatch, user: User = Depends(RESULTS_ROLES), db: Session = Depends(get_db)):
    """נוכחות או תיקון ידני של שורה אחת (020). נרשם בהיסטוריה ונשלח מיד למודול ההשלמות (U1)."""
    r = db.get(AttendanceResult, rid)
    if r is None:
        raise HTTPException(404, "לא נמצא")
    e = event_for_results(db, user, r.event_id, enter=True)
    att.check_results_event(e)
    if r.student_id not in att.participant_ids(e):
        bad("התלמידה אינה משתתפת במבחן")
    att.set_attendance(db, e, r.student_id, body.status, user, "manual", body.score, reason=body.reason,
                       keep_score="score" not in body.model_fields_set)
    att.mark_list_pending(db, e)
    db.commit()
    db.refresh(r)
    return att.row_view(r)


class FailedIn(BaseModel):
    national_ids: list[str] = []  # רק מי שלא עברה. ריק = כולן עברו


@router.post("/events/{eid}/results/failed")
def enter_failed(eid: int, body: FailedIn, user: User = Depends(RESULTS_ROLES), db: Session = Depends(get_db)):
    """שלב 2 (U1): רשימת מי שלא עברה, לפי ת"ז. כל שאר מי שנכחו – "עברה", והתוצאות סופיות.
    מי שמזינה: מזכירה, או מרכזת שהמבחן שלה (אותן הרשאות כמו בהזנת הנוכחות)."""
    e = event_for_results(db, user, eid, enter=True)
    att.check_results_event(e)
    found, unknown = att.students_by_national_ids(db, e, body.national_ids)
    if unknown:
        bad("ת\"ז שאינן של משתתפות במבחן: " + ", ".join(unknown))
    counts = att.enter_failed(db, e, {s.id for s in found}, user)
    db.commit()
    return {"absent": counts["absent"], "failed": counts["failed"], "passed": counts["passed"]}
