"""נוכחות, ייבוא, לוח המוסד, דוחות, מסכי בית, קבצים וכלי דמו."""
from datetime import date

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel
from sqlalchemy import or_
from sqlalchemy.orm import Session, contains_eager, selectinload

from ..config import settings
from ..db import get_db
from ..models import (
    CallLog, Debt, EmailOutbox, Event, ImportJob, ImportRow,
    QuizRecord, Role, StoredFile, Student,
    User,
)
from ..security import (
    STAFF, WORKERS, bad, can_download_file, forbid, has_role, is_secretary,
    require_roles, scope_filter,
)
from ..services import after_exam as ae
from ..services import home as hm
from ..services import makeup as mk
from ..services import importer
from ..services.board_import import OPTIONAL_COLUMNS
from ..services.digest import info_items
from ..services import files
from ..services.jobs import run_job
from ..services.util import DEBT_REASON_LABEL, DEBT_STATUS_LABEL

router = APIRouter()
SEC = require_roles(Role.secretary)
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def _xlsx(data: bytes, name: str) -> Response:
    return Response(data, media_type=XLSX, headers={"Content-Disposition": f"attachment; filename={name}"})


# נוכחות ותוצאות של המבחן המקורי (019–021): routers/attendance.py

# ---------------- ייבוא (010, 011, 052, 080) ----------------

IMPORT_ROLES = {"attendance": (Role.coordinator, Role.secretary), "quiz": (Role.coordinator, Role.secretary),
                "viewing": (Role.coordinator, Role.secretary), "makeup_results": (Role.secretary,),
                "board": (Role.secretary,), "students": (Role.secretary,),
                "calendar": (Role.secretary,),  # כמו עריכת לוח המוסד (U15, #456)
                "staff": (Role.super_role,),  # U14: המסך והנקודות ב-routers/staff_import.py
                # U12 (#453): קליטת תלמידות ששומרת – כמו הוספת תלמידה ידנית (POST /students)
                "student_roster": (Role.secretary,)}


BAD_CONTEXT = "הקשר הייבוא לא תקין"


def _import_context(context: str) -> dict:
    """השדה context של ההעלאה: אובייקט JSON. כל ערך אחר – 400 ולא 500 (FIX40, החלטה 1140)."""
    import json
    try:
        ctx = json.loads(context or "{}")
    except ValueError:
        bad(BAD_CONTEXT)
    if not isinstance(ctx, dict):
        bad(BAD_CONTEXT)
    return ctx


def _ctx_id(ctx: dict, key: str) -> int:
    """מזהה מספרי חובה בהקשר הייבוא (למשל event_id בייבוא נוכחות)."""
    v = ctx.get(key)
    if isinstance(v, bool) or not isinstance(v, (int, str)) or not str(v).strip().isdigit():
        bad(BAD_CONTEXT)
    return int(v)


@router.post("/imports/preview")
async def import_preview(kind: str = Form(...), context: str = Form("{}"), file: UploadFile = File(...),
                         user: User = Depends(require_roles(*WORKERS)), db: Session = Depends(get_db)):
    """העלאה: הקובץ נשמר ונרשם ייבוא. קובץ קטן מפוענח מיד; גדול – ברקע (processing=true, GET /imports/{id})."""
    if kind not in IMPORT_ROLES or not has_role(user, *IMPORT_ROLES[kind]):
        forbid("אין הרשאה לייבוא מהסוג הזה")
    ctx = _import_context(context)
    if kind == "attendance":
        from ..services.attendance import check_results_event
        from .attendance import event_for_results
        ctx["event_id"] = _ctx_id(ctx, "event_id")  # התבנית קוראת אותו מההקשר
        check_results_event(event_for_results(db, user, ctx["event_id"], enter=True))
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
    cols = t.template_columns()
    if kind == "board":
        cols += OPTIONAL_COLUMNS
    return _xlsx(importer.template_xlsx(cols, t.sample(db, {})), f"{kind}-template.xlsx")


@router.get("/imports")
def import_list(user: User = Depends(SEC), db: Session = Depends(get_db)):
    return [{"id": j.id, "kind": j.kind, "title": importer.TEMPLATES[j.kind].title, "filename": j.filename,
             "user": j.user.full_name, "user_id": j.user_id, "at": j.created_at.isoformat(),
             "status": j.status.value, "counts": j.counts,
             "committed_at": j.committed_at.isoformat() if j.committed_at else None, "error": j.error}
            for j in db.query(ImportJob).filter(ImportJob.kind != "staff")  # ייבוא צוות: רק תפקיד-על (U14)
            .order_by(ImportJob.id.desc()).limit(100).all()]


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
    if job.kind == "staff" and not has_role(user, Role.super_role):
        forbid()  # ייבוא צוות (U14): רק תפקיד-על, גם לא מזכירה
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
    """רשומות בחנים ונוכחות בצפייה שנקלטו (052). מרכזת – רק המקצועות שלה; מזכירות ותפקיד-על – הכול.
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
         "present": r.present, "result": r.result.value if r.result else None, "import_id": r.import_id,
         "filename": r.import_job.filename if r.import_job else None} for r in rows]}


# לוח המוסד (014, 079): routers/calendar.py


# ---------------- דוחות (049, 054) ----------------

@router.get("/reports/old-debts")
def old_debts(subject_id: int | None = None, home_class_id: int | None = None, export: bool = False,
              user: User = Depends(require_roles(Role.coordinator, Role.secretary, Role.super_role)),
              db: Session = Depends(get_db)):
    """049: חובות פתוחות (פתוחה או בתהליך) שנוצרו לפני יותר מ-makeups.old_duty_months חודשים.
    מזכירות ותפקיד-על – כל המוסד; מרכזת – רק המקצועות שלה (ושל מי שהיא מחליפה), בשאילתה (החלטה 307)."""
    months, cutoff = mk.old_duty_cutoff(db)
    q = (db.query(Debt).join(Debt.event).join(Debt.student)
         .filter(Debt.status.in_(list(mk.OPEN_DEBT)), Debt.created_at < cutoff))
    q = scope_filter(db, user, q, subject_col=Debt.subject_id, owner_col=Event.owner_id)
    if subject_id:
        q = q.filter(Debt.subject_id == subject_id)
    if home_class_id:
        q = q.filter(Student.home_class_id == home_class_id)
    # FIX76 (החלטה 1480): האירוע והתלמידה כבר בתוך ה-join, ואת הכיתה והמקצוע טוענים בשאילתה אחת לכל הדוח
    q = q.options(contains_eager(Debt.event), contains_eager(Debt.student).selectinload(Student.home_class),
                  selectinload(Debt.subject))
    rows = []
    for d in q.order_by(Debt.created_at, Debt.id).all():
        rows.append({"id": d.id, "student": d.student.full_name, "home_class": d.student.home_class.name if d.student.home_class else "",
                     "subject": d.subject.name if d.subject else d.event.title, "event": d.event.title,
                     "event_date": d.event.date.isoformat(), "reason": DEBT_REASON_LABEL[d.reason.value],
                     "date": d.created_at.date().isoformat(), "status": DEBT_STATUS_LABEL[d.status.value]})
    if export:
        data = importer.template_xlsx(["תלמידה", "כיתה", "מקצוע", "מבחן", "תאריך המבחן", "עילה", "נוצרה", "סטטוס"],
                                      [[r["student"], r["home_class"], r["subject"], r["event"], date.fromisoformat(r["event_date"]),
                                        r["reason"], date.fromisoformat(r["date"]), r["status"]] for r in rows])  # תאריך: עברי ולועזי (FIX80)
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
        return {"count": hm.secretary_today(db, user)["total"]}
    return {"count": 0}


@router.get("/home/secretary")
def secretary_home(only_mine: bool = False, user: User = Depends(SEC), db: Session = Depends(get_db)):
    """"מה מחכה לי היום": קודם הפריטים של המרכזות ששויכו אליה; only_mine=true – רק הם (U5, #412)."""
    return hm.secretary_today(db, user, only_mine)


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

def demo_only():
    """כלי הדמו לא קיימים בסביבה פרוסה (FIX32, החלטה 1026): 404 עוד לפני בדיקת ההתחברות."""
    if settings.is_deployed:
        raise HTTPException(404, "Not Found")


@router.post("/demo/run-daily", dependencies=[Depends(demo_only)])
def demo_run_daily(user: User = Depends(require_roles(*WORKERS))):
    """הרצה ידנית של המשימות היומיות והסיכום, דרך תשתית משימות הרקע (כל ריצה נרשמת ב-job_runs)."""
    daily = run_job("lifecycle.daily", trigger="manual")
    grads = run_job("graduates.semiannual", trigger="manual")
    digest = run_job("digest.daily", trigger="manual", payload={"force": True})  # בלי לחכות לשעה של כל מרכזת
    if daily.status != "ok" or grads.status != "ok" or digest.status != "ok":
        raise HTTPException(500, "הרצת המשימות נכשלה. הפרטים נשמרו ביומן הריצות")
    res = dict(daily.result)
    res["digest"] = digest.result["sent"]
    return res


@router.get("/demo/outbox", dependencies=[Depends(demo_only)])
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
