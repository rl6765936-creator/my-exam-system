| 1141 || 1140 |"""נוכחות, ייבוא, לוח המוסד, דוחות, מסכי בית, קבצים וכלי דמו."""
| 1141 || 1140 |from datetime import date
| 1141 || 1140 |
| 1141 || 1140 |from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
| 1141 || 1140 |from fastapi.responses import Response
| 1141 || 1140 |from pydantic import BaseModel
| 1141 || 1140 |from sqlalchemy import or_
| 1141 || 1140 |from sqlalchemy.orm import Session
| 1141 || 1140 |
| 1141 || 1140 |from ..db import get_db
| 1141 || 1140 |from ..models import (
| 1141 || 1140 |    CallLog, Debt, EmailOutbox, Event, ImportJob, ImportRow,
| 1141 || 1140 |    QuizRecord, Role, StoredFile, Student,
| 1141 || 1140 |    User,
| 1141 || 1140 |)
| 1141 || 1140 |from ..security import (
| 1141 || 1140 |    STAFF, WORKERS, bad, can_download_file, forbid, has_role, is_secretary,
| 1141 || 1140 |    require_roles, scope_filter,
| 1141 || 1140 |)
| 1141 || 1140 |from ..services import after_exam as ae
| 1141 || 1140 |from ..services import home as hm
| 1141 || 1140 |from ..services import makeup as mk
| 1141 || 1140 |from ..services import importer
| 1141 || 1140 |from ..services.board_import import OPTIONAL_COLUMNS
| 1141 || 1140 |from ..services.digest import info_items
| 1141 || 1140 |from ..services import files
| 1141 || 1140 |from ..services.jobs import run_job
| 1141 || 1140 |from ..services.util import DEBT_REASON_LABEL, DEBT_STATUS_LABEL
| 1141 || 1140 |
| 1141 || 1140 |router = APIRouter()
| 1141 || 1140 |SEC = require_roles(Role.secretary)
| 1141 || 1140 |XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
| 1141 || 1140 |
| 1141 || 1140 |
| 1141 || 1140 |def _xlsx(data: bytes, name: str) -> Response:
| 1141 || 1140 |    return Response(data, media_type=XLSX, headers={"Content-Disposition": f"attachment; filename={name}"})
| 1141 || 1140 |
| 1141 || 1140 |
| 1141 || 1140 |# נוכחות ותוצאות של המבחן המקורי (019–021): routers/attendance.py
| 1141 || 1140 |
| 1141 || 1140 |# ---------------- ייבוא (010, 011, 052, 080) ----------------
| 1141 || 1140 |
| 1141 || 1140 |IMPORT_ROLES = {"attendance": (Role.coordinator, Role.secretary), "quiz": (Role.coordinator, Role.secretary),
| 1141 || 1140 |                "viewing": (Role.coordinator, Role.secretary), "makeup_results": (Role.secretary,),
| 1141 || 1140 |                "board": (Role.secretary,), "students": (Role.secretary,)}
| 1141 || 1140 |
| 1141 || 1140 |
| 1141 || 1140 |BAD_CONTEXT = "הקשר הייבוא לא תקין"
| 1141 || 1140 |
| 1141 || 1140 |
| 1141 || 1140 |def _import_context(context: str) -> dict:
| 1141 || 1140 |    """השדה context של ההעלאה: אובייקט JSON. כל ערך אחר – 400 ולא 500 (FIX40, החלטה 1140)."""
| 1141 || 1140 |    import json
| 1141 || 1140 |    try:
| 1141 || 1140 |        ctx = json.loads(context or "{}")
| 1141 || 1140 |    except ValueError:
| 1141 || 1140 |        bad(BAD_CONTEXT)
| 1141 || 1140 |    if not isinstance(ctx, dict):
| 1141 || 1140 |        bad(BAD_CONTEXT)
| 1141 || 1140 |    return ctx
| 1141 || 1140 |
| 1141 || 1140 |
| 1141 || 1140 |def _ctx_id(ctx: dict, key: str) -> int:
| 1141 || 1140 |    """מזהה מספרי חובה בהקשר הייבוא (למשל event_id בייבוא נוכחות)."""
| 1141 || 1140 |    v = ctx.get(key)
| 1141 || 1140 |    if isinstance(v, bool) or not isinstance(v, (int, str)) or not str(v).strip().isdigit():
| 1141 || 1140 |        bad(BAD_CONTEXT)
| 1141 || 1140 |    return int(v)
| 1141 || 1140 |
| 1141 || 1140 |
| 1141 || 1140 |@router.post("/imports/preview")
| 1141 || 1140 |async def import_preview(kind: str = Form(...), context: str = Form("{}"), file: UploadFile = File(...),
| 1141 || 1140 |                         user: User = Depends(require_roles(*WORKERS)), db: Session = Depends(get_db)):
| 1141 || 1140 |    """העלאה: הקובץ נשמר ונרשם ייבוא. קובץ קטן מפוענח מיד; גדול – ברקע (processing=true, GET /imports/{id})."""
| 1141 || 1140 |    if kind not in IMPORT_ROLES or not has_role(user, *IMPORT_ROLES[kind]):
| 1141 || 1140 |        forbid("אין הרשאה לייבוא מהסוג הזה")
| 1141 || 1140 |    ctx = _import_context(context)
| 1141 || 1140 |    if kind == "attendance":
| 1141 || 1140 |        from ..services.attendance import check_results_event
| 1141 || 1140 |        from .attendance import event_for_results
| 1141 || 1140 |        ctx["event_id"] = _ctx_id(ctx, "event_id")  # התבנית קוראת אותו מההקשר
| 1141 || 1140 |        check_results_event(event_for_results(db, user, ctx["event_id"]))
| 1141 || 1140 |    exts = importer.template(kind).extensions  # לוח המבחנים: גם CSV (E8, החלטה 555)
| 1141 || 1140 |    label = "קובץ Excel (xlsx)" + (" או CSV" if ".csv" in exts else "")
| 1141 || 1140 |    _, content = await files.read_checked_upload(file, exts, label)
| 1141 || 1140 |    job = importer.create(db, kind, content, file.filename or "file.xlsx", user, ctx)
| 1141 || 1140 |    db.commit()
| 1141 || 1140 |    return importer.view(db, job)
| 1141 || 1140 |
| 1141 || 1140 |
| 1141 || 1140 |def _own_import(db: Session, iid: int, user: User) -> ImportJob:
| 1141 || 1140 |    """פעולה על ייבוא (שמירה, ביטול): רק מי שהעלתה אותו."""
| 1141 || 1140 |    job = db.get(ImportJob, iid)
| 1141 || 1140 |    if job is None or job.user_id != user.id:
| 1141 || 1140 |        forbid()
| 1141 || 1140 |    assert job is not None
| 1141 || 1140 |    return job
| 1141 || 1140 |
| 1141 || 1140 |
| 1141 || 1140 |@router.post("/imports/{iid}/commit")
| 1141 || 1140 |def import_commit(iid: int, user: User = Depends(require_roles(*WORKERS)), db: Session = Depends(get_db)):
| 1141 || 1140 |    _own_import(db, iid, user)
| 1141 || 1140 |    out = importer.commit(db, iid, user)
| 1141 || 1140 |    db.commit()  # טרנזקציה אחת: השורות התקינות, התור, ההיסטוריה וההתראות (אפיון טכנולוגי §9)
| 1141 || 1140 |    return out
| 1141 || 1140 |
| 1141 || 1140 |
| 1141 || 1140 |@router.post("/imports/{iid}/cancel")
| 1141 || 1140 |def import_cancel(iid: int, user: User = Depends(require_roles(*WORKERS)), db: Session = Depends(get_db)):
| 1141 || 1140 |    importer.cancel(db, _own_import(db, iid, user))
| 1141 || 1140 |    db.commit()
| 1141 || 1140 |    return {"ok": True}
| 1141 || 1140 |
| 1141 || 1140 |
| 1141 || 1140 |@router.get("/imports/templates/{kind}.xlsx")
| 1141 || 1140 |def import_template(kind: str, user: User = Depends(require_roles(*WORKERS)), db: Session = Depends(get_db)):
| 1141 || 1140 |    t = importer.TEMPLATES.get(kind)
| 1141 || 1140 |    if t is None:
| 1141 || 1140 |        raise HTTPException(404, "לא נמצא")
| 1141 || 1140 |    if kind in IMPORT_ROLES and not has_role(user, *IMPORT_ROLES[kind]):
| 1141 || 1140 |        forbid()  # תבנית רק למי שמורשית לייבא את הסוג
| 1141 || 1140 |    cols = list(t.columns)
| 1141 || 1140 |    if kind == "board":
| 1141 || 1140 |        cols += OPTIONAL_COLUMNS
| 1141 || 1140 |    return _xlsx(importer.template_xlsx(cols, []), f"{kind}-template.xlsx")
| 1141 || 1140 |
| 1141 || 1140 |
| 1141 || 1140 |@router.get("/imports")
| 1141 || 1140 |def import_list(user: User = Depends(SEC), db: Session = Depends(get_db)):
| 1141 || 1140 |    return [{"id": j.id, "kind": j.kind, "title": importer.TEMPLATES[j.kind].title, "filename": j.filename,
| 1141 || 1140 |             "user": j.user.full_name, "user_id": j.user_id, "at": j.created_at.isoformat(),
| 1141 || 1140 |             "status": j.status.value, "counts": j.counts,
| 1141 || 1140 |             "committed_at": j.committed_at.isoformat() if j.committed_at else None, "error": j.error}
| 1141 || 1140 |            for j in db.query(ImportJob).order_by(ImportJob.id.desc()).limit(100).all()]
| 1141 || 1140 |
| 1141 || 1140 |
| 1141 || 1140 |@router.get("/imports/queue")
| 1141 || 1140 |def import_queue(user: User = Depends(SEC), db: Session = Depends(get_db)):
| 1141 || 1140 |    """תור "שורות לטיפול" של המזכירות (אפיון טכנולוגי §10, §9 שלב 7)."""
| 1141 || 1140 |    return [{"id": r.id, "import_id": r.import_id, "row_no": r.row_no, "kind": r.import_job.kind,
| 1141 || 1140 |             "title": importer.TEMPLATES[r.import_job.kind].title, "raw": r.raw, "error": r.error,
| 1141 || 1140 |             "filename": r.import_job.filename, "uploaded_by": r.import_job.user.full_name,
| 1141 || 1140 |             "at": (r.import_job.committed_at or r.created_at).isoformat()}
| 1141 || 1140 |            for r in importer.queue_query(db).order_by(ImportRow.id).all()]
| 1141 || 1140 |
| 1141 || 1140 |
| 1141 || 1140 |@router.get("/imports/{iid}")
| 1141 || 1140 |def import_get(iid: int, user: User = Depends(require_roles(*WORKERS)), db: Session = Depends(get_db)):
| 1141 || 1140 |    """תצוגה מקדימה של ייבוא (גם אחרי פענוח ברקע): מי שהעלתה, ומזכירות."""
| 1141 || 1140 |    job = db.get(ImportJob, iid)
| 1141 || 1140 |    if job is None:
| 1141 || 1140 |        raise HTTPException(404, "לא נמצא")
| 1141 || 1140 |    if job.user_id != user.id and not is_secretary(user):
| 1141 || 1140 |        forbid()
| 1141 || 1140 |    return importer.view(db, job)
| 1141 || 1140 |
| 1141 || 1140 |
| 1141 || 1140 |class ResolveIn(BaseModel):
| 1141 || 1140 |    target_id: int | None = None  # תלמידה (בלוח: מרכזת)
| 1141 || 1140 |    reject: bool = False
| 1141 || 1140 |
| 1141 || 1140 |
| 1141 || 1140 |@router.patch("/import-rows/{rid}")
| 1141 || 1140 |def import_row_resolve(rid: int, body: ResolveIn, user: User = Depends(SEC), db: Session = Depends(get_db)):
| 1141 || 1140 |    """טיפול ידני בשורה מהתור: שיוך (השורה נשמרת) או דחייה."""
| 1141 || 1140 |    r = db.get(ImportRow, rid)
| 1141 || 1140 |    if r is None:
| 1141 || 1140 |        raise HTTPException(404, "לא נמצא")
| 1141 || 1140 |    importer.resolve_row(db, r, body.target_id, user, body.reject)
| 1141 || 1140 |    db.commit()
| 1141 || 1140 |    return {"ok": True}
| 1141 || 1140 |
| 1141 || 1140 |
| 1141 || 1140 |@router.get("/quiz-records")
| 1141 || 1140 |def quiz_records(kind: str | None = None, subject_id: int | None = None, student_id: int | None = None,
| 1141 || 1140 |                 q: str | None = None, start: date | None = None, end: date | None = None,
| 1141 || 1140 |                 present: bool | None = None, limit: int = 500,
| 1141 || 1140 |                 user: User = Depends(require_roles(*STAFF)), db: Session = Depends(get_db)):
| 1141 || 1140 |    """רשומות בחנים ונוכחות בצפייה שנקלטו (052). מרכזת – רק המקצועות שלה; מזכירות ותפקיד-על – הכול.
| 1141 || 1140 |    q: חיפוש בשם הפריט או בשם התלמידה. total = כל מה שעונה לסינון, items = עד limit שורות."""
| 1141 || 1140 |    if kind is not None and kind not in ae.QUIZ_KIND_LABEL:
| 1141 || 1140 |        bad("סוג לא מוכר (quiz / viewing)")
| 1141 || 1140 |    query = (db.query(QuizRecord).join(Student, Student.id == QuizRecord.student_id)
| 1141 || 1140 |             .outerjoin(ImportJob, ImportJob.id == QuizRecord.import_id))
| 1141 || 1140 |    query = scope_filter(db, user, query, subject_col=QuizRecord.subject_id)
| 1141 || 1140 |    if kind:
| 1141 || 1140 |        query = query.filter(QuizRecord.kind == kind)
| 1141 || 1140 |    if subject_id:
| 1141 || 1140 |        query = query.filter(QuizRecord.subject_id == subject_id)
| 1141 || 1140 |    if student_id:
| 1141 || 1140 |        query = query.filter(QuizRecord.student_id == student_id)
| 1141 || 1140 |    if start:
| 1141 || 1140 |        query = query.filter(QuizRecord.date >= start)
| 1141 || 1140 |    if end:
| 1141 || 1140 |        query = query.filter(QuizRecord.date <= end)
| 1141 || 1140 |    if present is not None:
| 1141 || 1140 |        query = query.filter(QuizRecord.present.is_(present))
| 1141 || 1140 |    if q and q.strip():
| 1141 || 1140 |        like = f"%{q.strip()}%"
| 1141 || 1140 |        query = query.filter(or_(QuizRecord.item_name.ilike(like), Student.first_name.ilike(like),
| 1141 || 1140 |                                 Student.last_name.ilike(like),
| 1141 || 1140 |                                 (Student.first_name + " " + Student.last_name).ilike(like)))
| 1141 || 1140 |    total = query.count()
| 1141 || 1140 |    rows = (query.order_by(QuizRecord.date.desc(), QuizRecord.item_name, Student.last_name, Student.first_name)
| 1141 || 1140 |            .limit(max(1, min(limit, 2000))).all())
| 1141 || 1140 |    return {"total": total, "items": [
| 1141 || 1140 |        {"id": r.id, "kind": r.kind, "kind_label": ae.QUIZ_KIND_LABEL[r.kind], "item": r.item_name,
| 1141 || 1140 |         "date": r.date.isoformat(), "subject_id": r.subject_id, "subject": r.subject.name if r.subject else None,
| 1141 || 1140 |         "student_id": r.student_id, "student": r.student.full_name, "national_id": r.student.national_id,
| 1141 || 1140 |         "present": r.present, "result": r.result.value if r.result else None, "import_id": r.import_id,
| 1141 || 1140 |         "filename": r.import_job.filename if r.import_job else None} for r in rows]}
| 1141 || 1140 |
| 1141 || 1140 |
| 1141 || 1140 |# לוח המוסד (014, 079): routers/calendar.py
| 1141 || 1140 |
| 1141 || 1140 |
| 1141 || 1140 |# ---------------- דוחות (049, 054) ----------------
| 1141 || 1140 |
| 1141 || 1140 |@router.get("/reports/old-debts")
| 1141 || 1140 |def old_debts(subject_id: int | None = None, home_class_id: int | None = None, export: bool = False,
| 1141 || 1140 |              user: User = Depends(require_roles(Role.coordinator, Role.secretary, Role.super_role)),
| 1141 || 1140 |              db: Session = Depends(get_db)):
| 1141 || 1140 |    """049: חובות פתוחות (פתוחה או בתהליך) שנוצרו לפני יותר מ-makeups.old_duty_months חודשים.
| 1141 || 1140 |    מזכירות ותפקיד-על – כל המוסד; מרכזת – רק המקצועות שלה (ושל מי שהיא מחליפה), בשאילתה (החלטה 307)."""
| 1141 || 1140 |    months, cutoff = mk.old_duty_cutoff(db)
| 1141 || 1140 |    q = (db.query(Debt).join(Debt.event).join(Debt.student)
| 1141 || 1140 |         .filter(Debt.status.in_(list(mk.OPEN_DEBT)), Debt.created_at < cutoff))
| 1141 || 1140 |    q = scope_filter(db, user, q, subject_col=Debt.subject_id, owner_col=Event.owner_id)
| 1141 || 1140 |    if subject_id:
| 1141 || 1140 |        q = q.filter(Debt.subject_id == subject_id)
| 1141 || 1140 |    if home_class_id:
| 1141 || 1140 |        q = q.filter(Student.home_class_id == home_class_id)
| 1141 || 1140 |    rows = []
| 1141 || 1140 |    for d in q.order_by(Debt.created_at, Debt.id).all():
| 1141 || 1140 |        rows.append({"id": d.id, "student": d.student.full_name, "home_class": d.student.home_class.name if d.student.home_class else "",
| 1141 || 1140 |                     "subject": d.subject.name if d.subject else d.event.title, "event": d.event.title,
| 1141 || 1140 |                     "event_date": d.event.date.isoformat(), "reason": DEBT_REASON_LABEL[d.reason.value],
| 1141 || 1140 |                     "date": d.created_at.date().isoformat(), "status": DEBT_STATUS_LABEL[d.status.value]})
| 1141 || 1140 |    if export:
| 1141 || 1140 |        data = importer.template_xlsx(["תלמידה", "כיתה", "מקצוע", "מבחן", "תאריך המבחן", "עילה", "נוצרה", "סטטוס"],
| 1141 || 1140 |                                      [[r["student"], r["home_class"], r["subject"], r["event"], r["event_date"], r["reason"],
| 1141 || 1140 |                                        r["date"], r["status"]] for r in rows])
| 1141 || 1140 |        return _xlsx(data, "old-debts.xlsx")
| 1141 || 1140 |    return {"months": months, "rows": rows}
| 1141 || 1140 |
| 1141 || 1140 |
| 1141 || 1140 |# ---------------- מסכי בית ----------------
| 1141 || 1140 |
| 1141 || 1140 |@router.get("/home/coordinator")
| 1141 || 1140 |def coordinator_home(user: User = Depends(require_roles(Role.coordinator)), db: Session = Depends(get_db)):
| 1141 || 1140 |    days = int((user.settings or {}).get("board_days", 10))
| 1141 || 1140 |    archive = info_items(db, user)
| 1141 || 1140 |    actions = hm.action_items(db, user)
| 1141 || 1140 |    return {
| 1141 || 1140 |        "actions": actions,
| 1141 || 1140 |        "groups": hm.group_items(actions),
| 1141 || 1140 |        "info": [{"id": n.id, "kind": n.kind, "title": n.title, "body": n.body, "link": n.link,
| 1141 || 1140 |                  "created_at": n.created_at.isoformat(), "action_label": n.action_label,
| 1141 || 1140 |                  "needs_action": n.needs_action, "handled_at": n.handled_at.isoformat() if n.handled_at else None}
| 1141 || 1140 |                 for n in archive],
| 1141 || 1140 |        "info_since": user.updates_read_at.isoformat() if user.updates_read_at else None,
| 1141 || 1140 |        "sent": hm.sent_requests(db, user),
| 1141 || 1140 |        "board": hm.two_weeks(db, user, days),
| 1141 || 1140 |        "counters": hm.counters(db, user),
| 1141 || 1140 |        "unavailable": hm.is_unavailable(db, user) is not None,
| 1141 || 1140 |    }
| 1141 || 1140 |
| 1141 || 1140 |
| 1141 || 1140 |@router.get("/home/count")
| 1141 || 1140 |def home_count(user: User = Depends(require_roles(*STAFF)), db: Session = Depends(get_db)):
| 1141 || 1140 |    if has_role(user, Role.coordinator):
| 1141 || 1140 |        return {"count": len(hm.action_items(db, user))}
| 1141 || 1140 |    if is_secretary(user):
| 1141 || 1140 |        return {"count": hm.secretary_today(db)["total"]}
| 1141 || 1140 |    return {"count": 0}
| 1141 || 1140 |
| 1141 || 1140 |
| 1141 || 1140 |@router.get("/home/secretary")
| 1141 || 1140 |def secretary_home(user: User = Depends(SEC), db: Session = Depends(get_db)):
| 1141 || 1140 |    return hm.secretary_today(db)
| 1141 || 1140 |
| 1141 || 1140 |
| 1141 || 1140 |# ---------------- קבצים ----------------
| 1141 || 1140 |
| 1141 || 1140 |@router.get("/files/{fid}/url")
| 1141 || 1140 |def download_link(fid: int, user: User = Depends(require_roles(*STAFF)), db: Session = Depends(get_db)):
| 1141 || 1140 |    """קישור חתום לזמן קצר להורדת קובץ, אחרי בדיקת הרשאה (אפיון טכנולוגי §8.3)."""
| 1141 || 1140 |    f = db.get(StoredFile, fid)
| 1141 || 1140 |    if f is None:
| 1141 || 1140 |        raise HTTPException(404, "הקובץ לא נמצא")
| 1141 || 1140 |    if not can_download_file(db, user, f):
| 1141 || 1140 |        forbid()
| 1141 || 1140 |    url, seconds = files.signed_url(f)
| 1141 || 1140 |    return {"url": url, "name": f.name, "mime": f.mime, "size": f.size, "expires_in": seconds}
| 1141 || 1140 |
| 1141 || 1140 |
| 1141 || 1140 |@router.get("/files/signed/{key}")
| 1141 || 1140 |def download_signed(key: str, exp: int, sig: str, db: Session = Depends(get_db)):
| 1141 || 1140 |    """ההורדה עצמה. בלי התחברות: החתימה היא ההרשאה, והיא תקפה רק כמה דקות."""
| 1141 || 1140 |    if not files.KEY_RE.match(key) or not files.verify_signature(key, exp, sig):
| 1141 || 1140 |        raise HTTPException(403, {"code": "link_expired", "message_he": "הקישור להורדה לא תקף או שפג תוקפו. אפשר לבקש אותו שוב", "details": None})
| 1141 || 1140 |    f = db.query(StoredFile).filter(StoredFile.path == key).first()
| 1141 || 1140 |    if f is None:
| 1141 || 1140 |        raise HTTPException(404, "הקובץ לא נמצא")
| 1141 || 1140 |    try:
| 1141 || 1140 |        data = files.read_file(f)
| 1141 || 1140 |    except OSError:
| 1141 || 1140 |        raise HTTPException(404, "הקובץ לא נמצא באחסון")
| 1141 || 1140 |    from urllib.parse import quote
| 1141 || 1140 |    return Response(data, media_type=f.mime, headers={
| 1141 || 1140 |        "Content-Disposition": f"attachment; filename*=UTF-8''{quote(f.name)}",
| 1141 || 1140 |        "X-Content-Type-Options": "nosniff", "Cache-Control": "private, no-store"})
| 1141 || 1140 |
| 1141 || 1140 |
| 1141 || 1140 |# ---------------- כלי דמו: הרצת המשימות היומיות ותיבת דואר ----------------
| 1141 || 1140 |
| 1141 || 1140 |@router.post("/demo/run-daily")
| 1141 || 1140 |def demo_run_daily(user: User = Depends(require_roles(*WORKERS))):
| 1141 || 1140 |    """הרצה ידנית של המשימות היומיות והסיכום, דרך תשתית משימות הרקע (כל ריצה נרשמת ב-job_runs)."""
| 1141 || 1140 |    daily = run_job("lifecycle.daily", trigger="manual")
| 1141 || 1140 |    digest = run_job("digest.daily", trigger="manual", payload={"force": True})  # בלי לחכות לשעה של כל מרכזת
| 1141 || 1140 |    if daily.status != "ok" or digest.status != "ok":
| 1141 || 1140 |        raise HTTPException(500, "הרצת המשימות נכשלה. הפרטים נשמרו ביומן הריצות")
| 1141 || 1140 |    res = dict(daily.result)
| 1141 || 1140 |    res["digest"] = digest.result["sent"]
| 1141 || 1140 |    return res
| 1141 || 1140 |
| 1141 || 1140 |
| 1141 || 1140 |@router.get("/demo/outbox")
| 1141 || 1140 |def demo_outbox(user: User = Depends(require_roles(*STAFF)), db: Session = Depends(get_db)):
| 1141 || 1140 |    return {
| 1141 || 1140 |        "emails": [{"id": m.id, "to": m.to, "subject": m.subject, "html": m.html, "at": m.created_at.isoformat()}
| 1141 || 1140 |                   for m in db.query(EmailOutbox).order_by(EmailOutbox.id.desc()).limit(100).all()],
| 1141 || 1140 |        "calls": [{"id": c.id, "phone": c.phone, "text": c.text, "at": c.created_at.isoformat(),
| 1141 || 1140 |                   "student": c.student.full_name if c.student else None, "status": c.status,
| 1141 || 1140 |                   "attempts": c.attempts, "error": c.error}
| 1141 || 1140 |                  for c in db.query(CallLog).order_by(CallLog.id.desc()).limit(100).all()],
| 1141 || 1140 |    }
| 1141 || 1140 |
| 1141 || 1140 |
| 1141 || 1140 |# ייבוא לוח המבחנים – דוח ההתנגשויות והמסך המרכז (E8, #157): routers/board_import.py.
| 1141 || 1140 |# נרשם כאן ולא ב-main.py, כדי לא לגעת ברשימת ה-routers המשותפת (החלטה 561)
| 1141 || 1140 |from . import board_import as _board_import  # noqa: E402
| 1141 || 1140 |
| 1141 || 1140 |router.include_router(_board_import.router)
