"""ייבוא צוות מאקסל (U14, #455): רק תפקיד-על. הלוגיקה בתבנית `services/staff_import.StaffTemplate`,
והתהליך (תצוגה מקדימה, שמירה, ביטול) הוא של שירות הייבוא המשותף (`services/importer.py`).

נקודות קצה משלו (ולא /imports/...), כי שם הן פתוחות רק למרכזות ולמזכירות, ותפקיד-על לבדו אינו אחת מהן."""
from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from fastapi.responses import Response
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import ImportJob, Role, User
from ..security import forbid, require_roles
from ..services import files, importer
from ..services import staff_import as svc

router = APIRouter(prefix="/admin/staff-import")
SUPER = require_roles(Role.super_role)
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def _job(db: Session, iid: int, user: User, own: bool = False) -> ImportJob:
    """ייבוא צוות קיים. צפייה – כל תפקיד-על; שמירה וביטול – רק מי שהעלתה (כמו בשאר הייבואים)."""
    job = db.get(ImportJob, iid)
    if job is None or job.kind != svc.KIND:
        raise HTTPException(404, "לא נמצא")
    if own and job.user_id != user.id:
        forbid()
    return job


@router.get("/template.xlsx")
def staff_template(user: User = Depends(SUPER)):
    return Response(svc.template_xlsx(), media_type=XLSX,
                    headers={"Content-Disposition": "attachment; filename=staff-template.xlsx"})


@router.post("/preview")
async def staff_preview(file: UploadFile = File(...), user: User = Depends(SUPER), db: Session = Depends(get_db)):
    """העלאה ותצוגה מקדימה. שום משתמשת לא נוצרת ולא משתנה עד השמירה."""
    _, content = await files.read_checked_upload(file, (".xlsx",), "קובץ Excel (xlsx)")
    job = importer.create(db, svc.KIND, content, file.filename or "staff.xlsx", user, {})
    db.commit()
    return importer.view(db, job)


@router.get("/{iid}")
def staff_get(iid: int, user: User = Depends(SUPER), db: Session = Depends(get_db)):
    return importer.view(db, _job(db, iid, user))


@router.post("/{iid}/commit")
def staff_commit(iid: int, user: User = Depends(SUPER), db: Session = Depends(get_db)):
    """שמירה בטרנזקציה אחת. ב-report: מונים, והסיסמאות הזמניות של החדשות – פעם אחת בלבד, להדפסה."""
    _job(db, iid, user, own=True)
    try:
        out = importer.commit(db, iid, user)
        db.commit()
    finally:
        svc.forget(iid)  # שמירה שנכשלה לא משאירה סיסמאות בזיכרון
    return out


@router.post("/{iid}/cancel")
def staff_cancel(iid: int, user: User = Depends(SUPER), db: Session = Depends(get_db)):
    importer.cancel(db, _job(db, iid, user, own=True))
    db.commit()
    return {"ok": True}
