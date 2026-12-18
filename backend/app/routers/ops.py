"""נוכחות, ייבוא, לוח המוסד, דוחות, מסכי בית, קבצים וכלי דמו."""
from datetime import date, timedelta

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel
from sqlalchemy import or_
from sqlalchemy.orm import Session

from ..clock import now
from ..services import app_settings
from ..db import get_db
from ..models import (
    AttStatus, CallLog, Debt, DebtStatus, EmailOutbox, Event, ImportJob, ImportRow,
    PostponeRequest, QuizRecord, Role, StoredFile, Student,
    StudentSpecialization, User,
)
from ..security import (
    STAFF, WORKERS, acting_ids, bad, can_download_file, can_manage_event, forbid, has_role, is_secretary,
    my_subject_ids, require_roles, scope_filter,
)
from ..services import after_exam as ae
from ..services import home as hm
from ..services import importer
from ..services.digest import info_items
from ..services import files
from ..services.groups import participant_ids
from ..services.jobs import run_job
from ..services.util import ATT_LABEL, DEBT_REASON_LABEL, DEBT_STATUS_LABEL

router = APIRouter()
SEC = require_roles(Role.secretary)
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def _xlsx(data: bytes, name: str) -> Response:
    return Response(data, media_type=XLSX, headers={"Content-Disposition": f"attachment; filename={name}"})


# ---------------- נוכחות ותוצאות (019–021, 024) ----------------

def _event_for_results(db: Session, user: User, eid: int) -> Event:
    e = db.get(Event, eid)
    if e is None:
        raise HTTPException(404, "לא נמצא")
    if not (is_secretary(user) or can_manage_event(db, user, e) or e.subject_id in my_subject_ids(db, user)):
        forbid("מרכזת רואה רק מבחנים שלה")
    return e


@router.get("/events/{eid}/attendance")
def attendance(eid: int, user: User = Depends(require_roles(Role.coordinator, Role.secretary)), db: Session = Depends(get_db)):
    e = _event_for_results(db, user, eid)
    res = ae.results_for(db, e)
    db.commit()
    appr = ae.approver_for_list(db, e)
    return {
        "list_status": e.list_status.value, "can_approve": appr is not None and appr.id in acting_ids(db, user),
        "counts": ae.list_counts(db, e),
        "rows": [{"student_id": r.student_id, "name": r.student.full_name, "national_id": r.student.national_id,
                  "status": r.status.value, "status_label": ATT_LABEL[r.status.value], "source": r.source}
                 for r in sorted(res, key=lambda r: r.student.full_name)],
    }


@router.get("/events/{eid}/attendance/template.xlsx")
def attendance_template(eid: int, user: User = Depends(require_roles(Role.coordinator, Role.secretary)),
                        db: Session = Depends(get_db)):
    e = _event_for_results(db, user, eid)
    rows = sorted([[s.national_id, s.full_name, "", "", ""] for s in
                   db.query(Student).filter(Student.id.in_(participant_ids(e))).all()], key=lambda r: r[1])
    return _xlsx(importer.template_xlsx(["ת\"ז", "שם", "נוכחות", "תוצאה", "ציון"], rows), f"attendance-{e.id}.xlsx")


class AttIn(BaseModel):
    student_id: int
    status: AttStatus


@router.post("/events/{eid}/attendance")
def set_att(eid: int, body: AttIn, user: User = Depends(require_roles(Role.coordinator, Role.secretary)),
            db: Session = Depends(get_db)):
    e = _event_for_results(db, user, eid)
    if body.student_id not in participant_ids(e):
        bad("התלמידה אינה משתתפת")
    if body.status == AttStatus.postponed:
        bad("\"נדחה באישור\" נקבע רק מבקשת דחייה")
    ae.set_attendance(db, e, body.student_id, body.status, user, "manual")
    ae.mark_list_pending(db, e)
    db.commit()
    return {"ok": True}


@router.post("/events/{eid}/attendance/approve")
def approve_att(eid: int, user: User = Depends(require_roles(Role.coordinator)), db: Session = Depends(get_db)):
    e = _event_for_results(db, user, eid)
    appr = ae.approver_for_list(db, e)
    if appr is None or appr.id not in acting_ids(db, user):
        forbid("רק מרכזת המקצוע מאשרת את הרשימה")
    counts = ae.approve_list(db, e, user)
    db.commit()
    return counts


# ---------------- בקשת דחייה – צד המרכזת (099) ----------------

class DecideIn(BaseModel):
    approve: bool
    note: str | None = None


@router.post("/postpone/{rid}/decide")
def postpone_decide(rid: int, body: DecideIn, user: User = Depends(require_roles(Role.coordinator)), db: Session = Depends(get_db)):
    r = db.get(PostponeRequest, rid)
    if r is None:
        raise HTTPException(404, "לא נמצא")
    appr = ae.approver_for_list(db, r.event)
    if appr is None or appr.id not in acting_ids(db, user):
        forbid("רק מרכזת המקצוע מחליטה על בקשת דחייה")
    ae.decide_postpone(db, r, user, body.approve, body.note)
    db.commit()
    return {"ok": True}


@router.get("/postpone")
def postpone_list(user: User = Depends(require_roles(Role.coordinator, Role.secretary)), db: Session = Depends(get_db)):
    out = []
    for r in db.query(PostponeRequest).order_by(PostponeRequest.id.desc()).limit(300).all():
        appr = ae.approver_for_list(db, r.event)
        if not is_secretary(user) and (appr is None or appr.id not in acting_ids(db, user)):
            continue
        out.append({"id": r.id, "student": r.student.full_name, "event": r.event.title, "event_id": r.event_id,
                    "event_date": r.event.date.isoformat(), "reason": r.reason, "reason_text": r.reason_text,
                    "status": r.status.value, "decision_note": r.decision_note,
                    "by_secretary": r.submitted_by_id is not None})
    return out


# ---------------- ייבוא (010, 011, 052, 080) ----------------

IMPORT_ROLES = {"attendance": (Role.coordinator, Role.secretary), "quiz": (Role.coordinator, Role.secretary),
                "viewing": (Role.coordinator, Role.secretary), "makeup_results": (Role.secretary,),
                "board": (Role.secretary,), "students": (Role.secretary,)}


@router.post("/imports/preview")
async def import_preview(kind: str = Form(...), context: str = Form("{}"), file: UploadFile = File(...),
                         user: User = Depends(require_roles(*WORKERS)), db: Session = Depends(get_db)):
    """העלאה: הקובץ נשמר ונרשם ייבוא. קובץ קטן מפוענח מיד; גדול – ברקע (processing=true, GET /imports/{id})."""
    import json
    if kind not in IMPORT_ROLES or not has_role(user, *IMPORT_ROLES[kind]):
        forbid("אין הרשאה לייבוא מהסוג הזה")
    ctx = json.loads(context or "{}")
    if kind == "attendance":
        _event_for_results(db, user, int(ctx["event_id"]))
    exts = importer.template(kind).extensions  # לוח המבחנים: גם CSV (E8, החלטה 555)
    label = "קובץ Excel (xlsx)" + (" או CSV" if ".csv" in exts else "")
    _, content = await files.read_checked_upload(file, exts, label)
    job = importer.create(db, kind, content, file.filename or "file.xlsx", user, ctx)
    db.commit()
    return importer.view(db, job)


def _own_import(db: Session, iid: int, user: User) -> ImportJob:
    """פעולה על ייבוא (שמירה, ביטול): רק מי שהעלתה אותו."""
    job = db.get(ImportJob, iid)
    if job is None or job.user_id != user.id:
        forbid()
    assert job is not None
    return job


@router.post("/imports/{iid}/commit")
def import_commit(iid: int, user: User = Depends(require_roles(*WORKERS)), db: Session = Depends(get_db)):
    _own_import(db, iid, user)
    out = importer.commit(db, iid, user)
    db.commit()  # טרנזקציה אחת: השורות התקינות, התור, ההיסטוריה וההתראות (אפיון טכנולוגי §9)
    return out


@router.post("/imports/{iid}/cancel")
def import_cancel(iid: int, user: User = Depends(require_roles(*WORKERS)), db: Session = Depends(get_db)):
    importer.cancel(db, _own_import(db, iid, user))
    db.commit()
    return {"ok": True}


@router.get("/imports/templates/{kind}.xlsx")
def import_template(kind: str, user: User = Depends(require_roles(*WORKERS)), db: Session = Depends(get_db)):
    t = importer.TEMPLATES.get(kind)
    if t is None:
        raise HTTPException(404, "לא נמצא")
    if kind in IMPORT_ROLES and not has_role(user, *IMPORT_ROLES[kind]):
        forbid()  # תבנית רק למי שמורשית לייבא את הסוג
    cols = list(t.columns)
    if kind == "board":
        cols += ["מורה", "ימים חסומים לפני"]
    return _xlsx(importer.template_xlsx(cols, []), f"{kind}-template.xlsx")


@router.get("/imports")
def import_list(user: User = Depends(SEC), db: Session = Depends(get_db)):
    return [{"id": j.id, "kind": j.kind, "title": importer.TEMPLATES[j.kind].title, "filename": j.filename,
             "user": j.user.full_name, "user_id": j.user_id, "at": j.created_at.isoformat(),
             "status": j.status.value, "counts": j.counts,
             "committed_at": j.committed_at.isoformat() if j.committed_at else None, "error": j.error}
            for j in db.query(ImportJob).order_by(ImportJob.id.desc()).limit(100).all()]


@router.get("/imports/queue")
def import_queue(user: User = Depends(SEC), db: Session = Depends(get_db)):
    """תור "שורות לטיפול" של המזכירות (אפיון טכנולוגי §10, §9 שלב 7)."""
    return [{"id": r.id, "import_id": r.import_id, "row_no": r.row_no, "kind": r.import_job.kind,
             "title": importer.TEMPLATES[r.import_job.kind].title, "raw": r.raw, "error": r.error,
             "filename": r.import_job.filename, "uploaded_by": r.import_job.user.full_name,
             "at": (r.import_job.committed_at or r.created_at).isoformat()}
            for r in importer.queue_query(db).order_by(ImportRow.id).all()]


@router.get("/imports/{iid}")
def import_get(iid: int, user: User = Depends(require_roles(*WORKERS)), db: Session = Depends(get_db)):
    """תצוגה מקדימה של ייבוא (גם אחרי פענוח ברקע): מי שהעלתה, ומזכירות."""
    job = db.get(ImportJob, iid)
    if job is None:
        raise HTTPException(404, "לא נמצא")
    if job.user_id != user.id and not is_secretary(user):
        forbid()
    return importer.view(db, job)


class ResolveIn(BaseModel):
    target_id: int | None = None  # תלמידה (בלוח: מרכזת)
    reject: bool = False


@router.patch("/import-rows/{rid}")
def import_row_resolve(rid: int, body: ResolveIn, user: User = Depends(SEC), db: Session = Depends(get_db)):
    """טיפול ידני בשורה מהתור: שיוך (השורה נשמרת) או דחייה."""
    r = db.get(ImportRow, rid)
    if r is None:
        raise HTTPException(404, "לא נמצא")
    importer.resolve_row(db, r, body.target_id, user, body.reject)
    db.commit()
    return {"ok": True}


@router.get("/quiz-records")
def quiz_records(kind: str | None = None, subject_id: int | None = None, student_id: int | None = None,
                 q: str | None = None, start: date | None = None, end: date | None = None,
                 present: bool | None = None, limit: int = 500,
                 user: User = Depends(require_roles(*STAFF)), db: Session = Depends(get_db)):
    """רשומות בחנים ונוכחות בצפייה שנקלטו (052). מרכזת – רק המקצועות שלה; מזכירות והנהלה – הכול.
    q: חיפוש בשם הפריט או בשם התלמידה. total = כל מה שעונה לסינון, items = עד limit שורות."""
    if kind is not None and kind not in ae.QUIZ_KIND_LABEL:
        bad("סוג לא מוכר (quiz / viewing)")
    query = (db.query(QuizRecord).join(Student, Student.id == QuizRecord.student_id)
             .outerjoin(ImportJob, ImportJob.id == QuizRecord.import_id))
    query = scope_filter(db, user, query, subject_col=QuizRecord.subject_id)
    if kind:
        query = query.filter(QuizRecord.kind == kind)
    if subject_id:
        query = query.filter(QuizRecord.subject_id == subject_id)
    if student_id:
        query = query.filter(QuizRecord.student_id == student_id)
    if start:
        query = query.filter(QuizRecord.date >= start)
    if end:
        query = query.filter(QuizRecord.date <= end)
    if present is not None:
        query = query.filter(QuizRecord.present.is_(present))
    if q and q.strip():
        like = f"%{q.strip()}%"
        query = query.filter(or_(QuizRecord.item_name.ilike(like), Student.first_name.ilike(like),
                                 Student.last_name.ilike(like),
                                 (Student.first_name + " " + Student.last_name).ilike(like)))
    total = query.count()
    rows = (query.order_by(QuizRecord.date.desc(), QuizRecord.item_name, Student.last_name, Student.first_name)
            .limit(max(1, min(limit, 2000))).all())
    return {"total": total, "items": [
        {"id": r.id, "kind": r.kind, "kind_label": ae.QUIZ_KIND_LABEL[r.kind], "item": r.item_name,
         "date": r.date.isoformat(), "subject_id": r.subject_id, "subject": r.subject.name if r.subject else None,
         "student_id": r.student_id, "student": r.student.full_name, "national_id": r.student.national_id,
         "present": r.present, "import_id": r.import_id,
         "filename": r.import_job.filename if r.import_job else None} for r in rows]}


# לוח המוסד (014, 079): routers/calendar.py


# ---------------- דוחות (049, 054) ----------------

def _report_subjects(db: Session, user: User) -> set[int] | None:
    if is_secretary(user) or has_role(user, Role.management):
        return None
    return my_subject_ids(db, user)


@router.get("/reports/missing")
def missing_report(start: date | None = None, end: date | None = None, home_class_id: int | None = None,
                   specialization_id: int | None = None, export: bool = False,
                   user: User = Depends(require_roles(Role.coordinator, Role.secretary, Role.management)),
                   db: Session = Depends(get_db)):
    """שורה לכל תלמידה עם מספר החוסרים לפי סוג. מרכזת – רק המקצוע שלה."""
    subj = _report_subjects(db, user)
    q = db.query(Student).filter(Student.status == "active")
    if home_class_id:
        q = q.filter(Student.home_class_id == home_class_id)
    if specialization_id:
        q = q.join(StudentSpecialization).filter(StudentSpecialization.specialization_id == specialization_id)
    rows = []
    for s in q.order_by(Student.last_name).all():
        items = ae.missing_for_student(db, s.id, start, end, subj)
        if not items:
            continue
        rows.append({"student_id": s.id, "name": s.full_name, "home_class": s.home_class.name if s.home_class else "",
                     "exam": sum(1 for i in items if i["kind"] == "exam" and not i["completed"]),
                     "quiz": sum(1 for i in items if i["kind"] == "quiz"),
                     "viewing": sum(1 for i in items if i["kind"] == "viewing"),
                     "completed": sum(1 for i in items if i["completed"]), "items": items})
    if export:
        data = importer.template_xlsx(["שם", "כיתה", "מבחנים", "בחנים", "צפייה", "הושלמו"],
                                      [[r["name"], r["home_class"], r["exam"], r["quiz"], r["viewing"], r["completed"]] for r in rows])
        return _xlsx(data, "missing-report.xlsx")
    return rows


@router.get("/reports/old-debts")
def old_debts(subject_id: int | None = None, home_class_id: int | None = None, export: bool = False,
              user: User = Depends(require_roles(Role.coordinator, Role.secretary, Role.management)),
              db: Session = Depends(get_db)):
    subj = _report_subjects(db, user)
    months = app_settings.get("makeups.old_duty_months", db)
    limit = now() - timedelta(days=30 * months)
    q = db.query(Debt).filter(Debt.status.in_([DebtStatus.open, DebtStatus.in_progress]), Debt.created_at < limit)
    rows = []
    for d in q.order_by(Debt.created_at).all():
        if subj is not None and d.subject_id not in subj:
            continue
        if subject_id and d.subject_id != subject_id:
            continue
        if home_class_id and d.student.home_class_id != home_class_id:
            continue
        rows.append({"id": d.id, "student": d.student.full_name, "home_class": d.student.home_class.name if d.student.home_class else "",
                     "subject": d.subject.name if d.subject else d.event.title, "reason": DEBT_REASON_LABEL[d.reason.value],
                     "date": d.created_at.date().isoformat(), "status": DEBT_STATUS_LABEL[d.status.value]})
    if export:
        data = importer.template_xlsx(["תלמידה", "כיתה", "מקצוע", "עילה", "תאריך", "סטטוס"],
                                      [[r["student"], r["home_class"], r["subject"], r["reason"], r["date"], r["status"]] for r in rows])
        return _xlsx(data, "old-debts.xlsx")
    return {"months": months, "rows": rows}


# ---------------- מסכי בית ----------------

@router.get("/home/coordinator")
def coordinator_home(user: User = Depends(require_roles(Role.coordinator)), db: Session = Depends(get_db)):
    days = int((user.settings or {}).get("board_days", 10))
    archive = info_items(db, user)
    actions = hm.action_items(db, user)
    return {
        "actions": actions,
        "groups": hm.group_items(actions),
        "info": [{"id": n.id, "kind": n.kind, "title": n.title, "body": n.body, "link": n.link,
                  "created_at": n.created_at.isoformat(), "action_label": n.action_label,
                  "needs_action": n.needs_action, "handled_at": n.handled_at.isoformat() if n.handled_at else None}
                 for n in archive],
        "info_since": user.updates_read_at.isoformat() if user.updates_read_at else None,
        "sent": hm.sent_requests(db, user),
        "board": hm.two_weeks(db, user, days),
        "counters": hm.counters(db, user),
        "unavailable": hm.is_unavailable(db, user) is not None,
    }


@router.get("/home/count")
def home_count(user: User = Depends(require_roles(*STAFF)), db: Session = Depends(get_db)):
    if has_role(user, Role.coordinator):
        return {"count": len(hm.action_items(db, user))}
    if is_secretary(user):
        return {"count": sum(x["value"] for x in hm.secretary_today(db))}
    return {"count": 0}


@router.get("/home/secretary")
def secretary_home(user: User = Depends(SEC), db: Session = Depends(get_db)):
    groups = hm.secretary_today(db)
    return {"groups": groups, "empty": all(g["value"] == 0 for g in groups)}


# ---------------- קבצים ----------------

@router.get("/files/{fid}/url")
def download_link(fid: int, user: User = Depends(require_roles(*STAFF)), db: Session = Depends(get_db)):
    """קישור חתום לזמן קצר להורדת קובץ, אחרי בדיקת הרשאה (אפיון טכנולוגי §8.3)."""
    f = db.get(StoredFile, fid)
    if f is None:
        raise HTTPException(404, "הקובץ לא נמצא")
    if not can_download_file(db, user, f):
        forbid()
    url, seconds = files.signed_url(f)
    return {"url": url, "name": f.name, "mime": f.mime, "size": f.size, "expires_in": seconds}


@router.get("/files/signed/{key}")
def download_signed(key: str, exp: int, sig: str, db: Session = Depends(get_db)):
    """ההורדה עצמה. בלי התחברות: החתימה היא ההרשאה, והיא תקפה רק כמה דקות."""
    if not files.KEY_RE.match(key) or not files.verify_signature(key, exp, sig):
        raise HTTPException(403, {"code": "link_expired", "message_he": "הקישור להורדה לא תקף או שפג תוקפו. אפשר לבקש אותו שוב", "details": None})
    f = db.query(StoredFile).filter(StoredFile.path == key).first()
    if f is None:
        raise HTTPException(404, "הקובץ לא נמצא")
    try:
        data = files.read_file(f)
    except OSError:
        raise HTTPException(404, "הקובץ לא נמצא באחסון")
    from urllib.parse import quote
    return Response(data, media_type=f.mime, headers={
        "Content-Disposition": f"attachment; filename*=UTF-8''{quote(f.name)}",
        "X-Content-Type-Options": "nosniff", "Cache-Control": "private, no-store"})


# ---------------- כלי דמו: הרצת המשימות היומיות ותיבת דואר ----------------

@router.post("/demo/run-daily")
def demo_run_daily(user: User = Depends(require_roles(*WORKERS))):
    """הרצה ידנית של המשימות היומיות והסיכום, דרך תשתית משימות הרקע (כל ריצה נרשמת ב-job_runs)."""
    daily = run_job("lifecycle.daily", trigger="manual")
    digest = run_job("digest.daily", trigger="manual")
    if daily.status != "ok" or digest.status != "ok":
        raise HTTPException(500, "הרצת המשימות נכשלה. הפרטים נשמרו ביומן הריצות")
    res = dict(daily.result)
    res["digest"] = digest.result["sent"]
    return res


@router.get("/demo/outbox")
def demo_outbox(user: User = Depends(require_roles(*STAFF)), db: Session = Depends(get_db)):
    return {
        "emails": [{"id": m.id, "to": m.to, "subject": m.subject, "html": m.html, "at": m.created_at.isoformat()}
                   for m in db.query(EmailOutbox).order_by(EmailOutbox.id.desc()).limit(100).all()],
        "calls": [{"id": c.id, "phone": c.phone, "text": c.text, "at": c.created_at.isoformat(),
                   "student": c.student.full_name if c.student else None, "status": c.status,
                   "attempts": c.attempts, "error": c.error}
                  for c in db.query(CallLog).order_by(CallLog.id.desc()).limit(100).all()],
    }


# ייבוא לוח המבחנים – דוח ההתנגשויות והמסך המרכז (E8, #157): routers/board_import.py.
# נרשם כאן ולא ב-main.py, כדי לא לגעת ברשימת ה-routers המשותפת (החלטה 561)
from . import board_import as _board_import  # noqa: E402

router.include_router(_board_import.router)
