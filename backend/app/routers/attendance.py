"""נוכחות ותוצאות של המבחן המקורי (טכנולוגי §10.2, מודול attendance; Issue #144).

מי מורשית (עסקי §4): ייבוא, צפייה ותיקון ידני – מרכזת (רק מבחנים שלה) ומזכירות; אישור הרשימה – רק מרכזת
המקצוע (או מי שמחליפה אותה). תלמידה רואה את שלה ב-GET /api/me/results (routers/student.py).
"""
from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import AttendanceResult, AttStatus, Event, Role, User
from ..security import bad, can_manage_event, forbid, is_secretary, my_subject_ids, require_roles
from ..services import attendance as att
from ..services import files, importer

router = APIRouter()
RESULTS_ROLES = require_roles(Role.coordinator, Role.secretary)
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def event_for_results(db: Session, user: User, eid: int) -> Event:
    """המבחן, אם המשתמשת רשאית לראות את התוצאות שלו: מזכירה – כל מבחן; מרכזת – רק מבחנים שלה
    (שלה או של מי שהיא מחליפה, או במקצוע שלה). אחרת 403."""
    e = db.get(Event, eid)
    if e is None:
        raise HTTPException(404, "לא נמצא")
    if not (is_secretary(user) or can_manage_event(db, user, e) or e.subject_id in my_subject_ids(db, user)):
        forbid("מרכזת רואה רק מבחנים שלה")
    return e


@router.get("/events/{eid}/results")
def results(eid: int, status: AttStatus | None = None, user: User = Depends(RESULTS_ROLES),
            db: Session = Depends(get_db)):
    """טבלת המשתתפות (020): נוכחות ותוצאה לכל אחת, מונים וסטטוס הרשימה. status=not_entered – רק "טרם הוזן"."""
    e = event_for_results(db, user, eid)
    out = att.results_view(db, e, user, status)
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
    e = event_for_results(db, user, eid)
    att.check_results_event(e)
    _, content = await files.read_checked_upload(file, (".xlsx",), "קובץ Excel (xlsx)")
    job = importer.create(db, "attendance", content, file.filename or "results.xlsx", user, {"event_id": e.id})
    db.commit()
    return importer.view(db, job)


class ResultPatch(BaseModel):
    status: AttStatus
    score: float | None = None
    reason: str | None = None


@router.patch("/results/{rid}")
def patch_result(rid: int, body: ResultPatch, user: User = Depends(RESULTS_ROLES), db: Session = Depends(get_db)):
    """תיקון ידני של שורה אחת (020). נרשם בהיסטוריה; אחרי אישור הרשימה – גם עדכון למודול ההשלמות."""
    r = db.get(AttendanceResult, rid)
    if r is None:
        raise HTTPException(404, "לא נמצא")
    e = event_for_results(db, user, r.event_id)
    att.check_results_event(e)
    if r.student_id not in att.participant_ids(e):
        bad("התלמידה אינה משתתפת במבחן")
    att.set_attendance(db, e, r.student_id, body.status, user, "manual", body.score, reason=body.reason)
    att.mark_list_pending(db, e)
    db.commit()
    db.refresh(r)
    return att.row_view(r)


@router.post("/events/{eid}/results/approve")
def approve_results(eid: int, user: User = Depends(require_roles(Role.coordinator)), db: Session = Depends(get_db)):
    """אישור רשימת הנעדרות ומי שלא עברו (021): רק מרכזת המקצוע או המחליפה שלה."""
    e = event_for_results(db, user, eid)
    if not att.can_approve(db, user, e):
        forbid("רק מרכזת המקצוע מאשרת את הרשימה")
    counts = att.approve_list(db, e, user)
    db.commit()
    return {"absent": counts["absent"], "failed": counts["failed"], "not_entered": counts["not_entered"]}
