"""ייבוא לוח המבחנים (E8, #157): דוח ההתנגשויות אחרי הייבוא והמסך שמרכז את כל ההתנגשויות הלא מטופלות (F12).

הייבוא עצמו עובר בתשתית הרגילה (`/api/imports/preview`, `/commit`, התור) עם התבנית "board"
(`services/board_import.py`). נקודות הקצה כאן נרשמות דרך `routers/ops.py` (החלטה 561).
"""
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import Clash, ImportJob, Role, User
from ..security import acting_ids, is_secretary, require_roles
from ..services import board_import as bi

router = APIRouter()
SEC = require_roles(Role.secretary)  # מזכירת-על נחשבת גם מזכירה


@router.get("/imports/{iid}/clash-report")
def clash_report(iid: int, user: User = Depends(SEC), db: Session = Depends(get_db)):
    """דוח ההתנגשויות של ייבוא לוח אחד (עסקי §5.1.7.4): למזכירות."""
    job = db.get(ImportJob, iid)
    if job is None or job.kind != bi.BoardTemplate.kind:
        raise HTTPException(404, "לא נמצא")
    items = bi.report_items(db, iid)
    return {"import_id": iid, "filename": job.filename, "status": job.status.value, "total": len(items),
            "unresolved": sum(1 for x in items if not x["resolved"]), "items": items}


@router.get("/import-clashes")
def import_clashes(import_id: int | None = None, include_resolved: bool = False,
                   user: User = Depends(require_roles(Role.coordinator, Role.secretary)),
                   db: Session = Depends(get_db)):
    """המסך שמרכז את ההתנגשויות מהלוח המיובא (F12): כברירת מחדל רק "לא מטופלות". מזכירות – הכול;
    מרכזת – רק התנגשויות שאחד משני האירועים בהן שלה (או של מי שהיא מחליפה)."""
    q = db.query(Clash).filter(Clash.source == "import")
    if import_id is not None:
        q = q.filter(Clash.import_id == import_id)
    if not include_resolved:
        q = q.filter(Clash.resolved.is_(False))
    ids = None if is_secretary(user) else acting_ids(db, user)
    items = []
    for c in q.order_by(Clash.id.desc()).limit(1000).all():
        if c.event is None:
            continue
        other_owner = c.existing_event.owner_id if c.existing_event else None
        if ids is not None and c.event.owner_id not in ids and other_owner not in ids:
            continue
        items.append(bi.clash_out(db, c))
    return {"total": len(items), "items": items}
