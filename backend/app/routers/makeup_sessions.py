"""מועדי השלמה (M2, #147): /makeup-sessions לפי טכנולוגי §10.2, וטופס מבחן השלמה למבחן מקורי.

הרשאות: יצירה, שינוי וביטול – מזכירות. צפייה – כל הצוות. הערה – מרכזות ומזכירות.
טופס – מרכזת המקצוע (או מי שמחליפה אותה) ומזכירות. הלוגיקה ב-services/makeup_sessions.py.
"""
from datetime import date as Date, time as Time
from typing import Literal

from fastapi import APIRouter, Depends, File, HTTPException, Response, UploadFile
from pydantic import BaseModel
from sqlalchemy.orm import Session, selectinload

from ..clock import today
from ..db import get_db
from ..models import (
    EXAM_TYPES, Debt, Event, EventStatus, JobRun, MakeupForm, MakeupRequest, MakeupSlot, MRStatus, Role, SlotStatus, StoredFile, User,
)
from ..security import (
    NOT_ASSIGNED, STAFF, can_upload_form, manage_scope, forbid, in_coordinator_scope, in_scope, is_secretary, require_roles, require_visible_event,
)
from ..services import makeup as mk
from ..services import jobs
from ..services import makeup_results as mkr
from ..services import makeup_sessions as ms
from ..services.files import save_upload
from ..services.importer import template_xlsx
from ..services.util import MR_STATUS_LABEL, SLOT_STATUS_LABEL, fmt_time

router = APIRouter()
SEC = require_roles(Role.secretary)
VIEW = require_roles(*STAFF)
WRITE_COMMENT = require_roles(Role.coordinator, Role.secretary)
FORM_ROLES = require_roles(Role.coordinator, Role.secretary)
FORM_EXTENSIONS = (".pdf", ".docx")
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"

# סטטוסי בקשה שמוצגים ברשימת הנבחנות של מועד. מי שלא הגיעה חזרה לבחירת מועד (§5.6), אבל נשארת ברשימת
# המועד שהחמיצה עד שתבחר מועד חדש (החלטה 176)
# M4: בקשה שממתינה לאישור המרכזת לא מופיעה ברשימת היום (הצעה §4)
SHOWN = (MRStatus.placed, MRStatus.passed, MRStatus.failed, MRStatus.no_show, MRStatus.awaiting_session_choice)


def _get(db: Session, sid: int) -> MakeupSlot:
    s = db.get(MakeupSlot, sid)
    if s is None:
        raise HTTPException(404, "מועד ההשלמה לא נמצא")
    return s


def _form_out(f: MakeupForm | None) -> dict | None:
    if f is None:
        return None
    return {"file": {"id": f.file.id, "name": f.file.name}, "uploaded_by": f.uploaded_by.full_name,
            "uploaded_at": f.uploaded_at.isoformat()}


def session_out(db: Session, s: MakeupSlot, user: User | None = None, full: bool = False, *,
                counts: dict[int, int] | None = None, with_results: set[int] | None = None) -> dict:
    """counts ו-with_results – מספרי הנבחנות והמועדים עם תוצאות, שחושבו פעם אחת לכל הרשימה (FIX77, החלטה 1490)."""
    d = {"id": s.id, "date": s.date.isoformat(), "time": fmt_time(s.time), "status": s.status.value,
         "status_label": SLOT_STATUS_LABEL[s.status.value], "reason": s.reason,
         "subjects": [{"id": x.id, "name": x.name} for x in s.subjects],
         "events": [{"id": x.id, "title": x.title, "date": x.date.isoformat()} for x in s.events],
         "count": counts.get(s.id, 0) if counts is not None else len(mk.slot_examinees(db, s, (MRStatus.placed,))),
         "pending": 0,  # מאז M4 אין שיבוץ שממתין למזכירות (החלטה 311); השדה נשאר לתאימות הלקוח
         "editable": ms.is_editable(db, s, with_results)}
    if not full:
        return d
    # מרכזת רואה רק נבחנות במקצועות שלה (BR-20). מזכירות ותפקיד-על – הכול.
    # התשובה לכל (מקצוע, בעלת מבחן) נשמרת, כדי שלא תהיה בדיקת היקף לכל נבחנת (FIX77)
    scope: dict[tuple[int | None, int | None], bool] = {}

    def visible(subject_id: int | None, owner_id: int | None) -> bool:
        if user is None:
            return True
        if (subject_id, owner_id) not in scope:
            scope[(subject_id, owner_id)] = in_scope(db, user, subject_id, owner_id)
        return scope[(subject_id, owner_id)]

    shown = mk.slot_examinees(db, s, SHOWN, detailed=True)  # החובה, התלמידה והמבחן יחד, לא לכל נבחנת
    exs = [m for m in shown if visible(m.debt.subject_id, m.debt.event.owner_id)]
    exam_ids = ms.session_exam_ids(db, s)
    forms = {f.event_id: f for f in db.query(MakeupForm).filter(MakeupForm.event_id.in_(exam_ids))}
    d["results_open"] = s.status != SlotStatus.cancelled and s.date <= today()
    d["examinees"] = [{"request_id": m.id, "student": m.debt.student.full_name,
                       "national_id": m.debt.student.national_id, "event": m.debt.event.title,
                       "subject": m.debt.subject.name if m.debt.subject else None,
                       "event_id": m.debt.event_id, "status": mk.shown_status(m).value,
                       "status_label": MR_STATUS_LABEL[mk.shown_status(m).value], "teacher": ms.teacher_of(m),
                       "result_note": m.no_show_reason, "result": m.result.value if m.result else None,
                       "correctable": mkr.correctable(m, s) and (user is None or can_correct(db, user, m)),
                       "has_form": m.debt.event_id in forms} for m in exs]
    d["comments"] = [{"id": c.id, "user": c.user.full_name, "text": c.text, "at": c.created_at.isoformat()}
                     for c in sorted(s.comments, key=lambda c: c.id)]
    d["forms"] = []
    # מבחנים ומשובצות בשאילתה אחת, לא לכל מבחן (ASSIGNED כלולים ב-SHOWN, ולכן החובות שלהן כבר טעונות)
    assigned = mk.slot_examinees(db, s, ms.ASSIGNED)
    exam_events = {e.id: e for e in db.query(Event).options(selectinload(Event.subject)).filter(Event.id.in_(exam_ids))}
    rights = manage_scope(db, user) if user is not None else None  # פעם אחת למועד, לא לכל מבחן (גם השיוך, U5)
    for eid in exam_ids:
        e = exam_events[eid]
        if not visible(e.subject_id, e.owner_id):
            continue
        d["forms"].append({"event_id": e.id, "event": e.title, "event_date": e.date.isoformat(),
                           "subject": e.subject.name if e.subject else None,
                           "examinees": len([m for m in assigned if m.debt.event_id == e.id]),
                           "form": _form_out(forms.get(e.id)),
                           "can_upload": user is not None and can_upload_form(db, user, e, rights)})
    return d


# ---------------- רשימה וצפייה ----------------

@router.get("/makeup-sessions")
def list_sessions(status: Literal["upcoming", "all", "cancelled", "past"] = "upcoming", subject_id: int | None = None,
                  date_from: Date | None = None, date_to: Date | None = None,
                  user: User = Depends(VIEW), db: Session = Depends(get_db)):
    """רשימת מועדים עם סינון: קרובים (פורסם / שונה, מהיום), עברו, בוטלו או הכול; מקצוע; טווח תאריכים."""
    q = db.query(MakeupSlot).options(selectinload(MakeupSlot.subjects), selectinload(MakeupSlot.events))
    if status == "upcoming":
        q = q.filter(MakeupSlot.status.in_(list(ms.OPEN_SESSION)), MakeupSlot.date >= today())
    elif status == "past":
        q = q.filter(MakeupSlot.status.in_([SlotStatus.held, SlotStatus.completed]) | (MakeupSlot.date < today()))
        q = q.filter(MakeupSlot.status != SlotStatus.cancelled)
    elif status == "cancelled":
        q = q.filter(MakeupSlot.status == SlotStatus.cancelled)
    if date_from:
        q = q.filter(MakeupSlot.date >= date_from)
    if date_to:
        q = q.filter(MakeupSlot.date <= date_to)
    rows = q.order_by(MakeupSlot.date.desc() if status == "past" else MakeupSlot.date, MakeupSlot.time).all()
    if subject_id:
        rows = [s for s in rows if any(x.id == subject_id for x in s.subjects)
                or any(e.subject_id == subject_id for e in s.events)]
    ids = [s.id for s in rows]
    counts, with_results = mk.slot_counts(db, ids), ms.sessions_with_results(db, ids)
    return [session_out(db, s, counts=counts, with_results=with_results) for s in rows]


@router.get("/makeup-sessions/exam-options")
def exam_options(user: User = Depends(SEC), db: Session = Depends(get_db)):
    """מבחנים מקוריים שאפשר לקבוע להם מועד: מבחנים שיש בהם חובות פתוחות (לבורר במסך היצירה)."""
    rows = (db.query(Event).join(Debt, Debt.event_id == Event.id)
            .filter(Debt.status.in_(list(mk.OPEN_DEBT)), Event.type.in_(list(EXAM_TYPES)),
                    Event.status != EventStatus.cancelled)
            .distinct().order_by(Event.date.desc()).all())
    return [{"id": e.id, "title": e.title, "date": e.date.isoformat(), "subject_id": e.subject_id,
             "subject": e.subject.name if e.subject else None,
             "open_duties": db.query(Debt).filter(Debt.event_id == e.id, Debt.status.in_(list(mk.OPEN_DEBT))).count()}
            for e in rows]


@router.get("/makeup-sessions/{sid}")
def get_session(sid: int, user: User = Depends(VIEW), db: Session = Depends(get_db)):
    return session_out(db, _get(db, sid), user, full=True)


# ---------------- יצירה, שינוי וביטול ----------------

class SessionIn(BaseModel):
    date: Date
    time: Time
    subject_ids: list[int] = []
    event_ids: list[int] = []


class SessionChangeIn(SessionIn):
    reason: str = ""


class ReasonIn(BaseModel):
    reason: str


@router.post("/makeup-sessions")
def create_session(body: SessionIn, user: User = Depends(SEC), db: Session = Depends(get_db)):
    s = ms.create_session(db, body.date, body.time, body.subject_ids, body.event_ids, user)
    db.commit()
    return session_out(db, s, user, full=True)


def _plan_out(plan: ms.ChangePlan) -> dict:
    def who(mr: MakeupRequest) -> dict:
        return {"request_id": mr.id, "student": mr.debt.student.full_name, "event": mr.debt.event.title,
                "status": mr.status.value, "status_label": MR_STATUS_LABEL[mr.status.value]}
    return {"date_changed": plan.date_changed, "targets_changed": plan.targets_changed,
            "notified": [who(m) for m in plan.keep] if plan.date_changed else [],
            "released": [who(m) for m in plan.release], "over_limit": [who(m) for m in plan.over_limit],
            "pending_released": [who(m) for m in plan.pending_release]}


@router.post("/makeup-sessions/{sid}/preview")
def preview_change(sid: int, body: SessionIn, user: User = Depends(SEC), db: Session = Depends(get_db)):
    """תצוגת השפעה לפני שינוי (טכנולוגי §10.1), בלי לשמור: מי תקבל הודעה, מי תחזור לבחירת מועד,
    אילו בקשות ממתינות יאבדו את היום, ומי תעבור בתאריך החדש את מספר מבחני ההשלמה ביום."""
    s = _get(db, sid)
    ms.ensure_not_started(db, s)
    subjects, events = ms._load_targets(db, body.subject_ids, body.event_ids)
    return _plan_out(ms.plan_change(db, s, body.date, body.time, subjects, events))


@router.patch("/makeup-sessions/{sid}")
def change_session(sid: int, body: SessionChangeIn, user: User = Depends(SEC), db: Session = Depends(get_db)):
    s = _get(db, sid)
    plan = ms.change_session(db, s, body.date, body.time, body.subject_ids, body.event_ids, body.reason, user)
    db.commit()
    return {**session_out(db, s, user, full=True), "impact": _plan_out(plan)}


@router.post("/makeup-sessions/{sid}/cancel")
def cancel_session(sid: int, body: ReasonIn, user: User = Depends(SEC), db: Session = Depends(get_db)):
    s = _get(db, sid)
    n = ms.cancel_session(db, s, body.reason, user)
    db.commit()
    return {**session_out(db, s, user, full=True), "released": n}


# ---------------- תוצאות, רשימת נבחנות וערכת PDF (M5, #158) ----------------

class ResultItem(BaseModel):
    """שורה אחת: מזהה בקשה (לחיצה על שורה), או ת"ז (ועם מבחן כשיש כמה). תוצאה: passed / failed / no_show."""
    result: Literal["passed", "failed", "no_show"]
    reason: str | None = None
    request_id: int | None = None
    national_id: str | None = None
    event_id: int | None = None


class ResultsIn(BaseModel):
    items: list[ResultItem]


class CorrectIn(BaseModel):
    result: Literal["passed", "failed", "no_show"]
    reason: str


@router.post("/makeup-sessions/{sid}/results")
def enter_results(sid: int, body: ResultsIn, user: User = Depends(SEC), db: Session = Depends(get_db)):
    """הזנת תוצאות: רק מזכירה. הכול או כלום. הזיהוי לפי ת"ז (או מזהה בקשה). שגיאה בשורה: 400 עם `details.errors`."""
    s = _get(db, sid)
    entries = []
    for it in body.items:
        if it.request_id is None and not (it.national_id or "").strip():
            raise HTTPException(400, "יש לציין ת\"ז לכל שורה")
        entries.append(mkr.Entry(result=it.result, reason=it.reason, request_id=it.request_id,
                                 national_id=it.national_id, event_id=it.event_id))
    n = mkr.enter(db, s, entries, user)
    db.commit()
    db.refresh(s)
    return {**session_out(db, s, user, full=True), "entered": n}


def can_correct(db: Session, user: User, mr: MakeupRequest) -> bool:
    """מי מתקנת תוצאת השלמה: המזכירה, וגם מרכזת המקצוע של המבחן (או המחליפה שלה). תשובות המרכזות 20.12
    (ט50; החלטות 710, 1240)."""
    return is_secretary(user) or in_coordinator_scope(db, user, mr.debt.subject_id, mr.debt.event.owner_id)


@router.post("/makeup-sessions/{sid}/results/{rid}/correct")
def correct_result(sid: int, rid: int, body: CorrectIn, user: User = Depends(WRITE_COMMENT),
                   db: Session = Depends(get_db)):
    """תיקון תוצאה שהוזנה בטעות (F10): נימוק חובה, החובה נפתחת מחדש לפי התוצאה הנכונה, והכול בהיסטוריה.
    המזכירה, או מרכזת המקצוע של המבחן (FIX54). מרכזת של מקצוע אחר – 403."""
    s = _get(db, sid)
    mr = db.get(MakeupRequest, rid)
    if mr is None or mr.slot_id != sid:
        raise HTTPException(404, "הנבחנת לא נמצאה במועד הזה")
    if not can_correct(db, user, mr):
        forbid("הנבחנת אינה במקצוע שלך")
    mkr.correct(db, s, mr, body.result, body.reason, user)
    db.commit()
    db.refresh(s)
    return session_out(db, s, user, full=True)


def _visible_examinees(db: Session, user: User, s: MakeupSlot) -> list[MakeupRequest]:
    """מרכזת רואה ומקבלת רק את הנבחנות במקצועות שלה (BR-20); מזכירות – כולן."""
    return [m for m in mk.slot_examinees(db, s, (MRStatus.placed,))
            if in_scope(db, user, m.debt.subject_id, m.debt.event.owner_id)]


@router.get("/makeup-sessions/{sid}/examinees.xlsx")
def examinees_xlsx(sid: int, user: User = Depends(WRITE_COMMENT), db: Session = Depends(get_db)):
    """ייצוא רשימת הנבחנות לאקסל."""
    s = _get(db, sid)
    # המקצוע והמורה של כל נבחנת, כדי שהמזכירה תכין לכל אחת את המבחן שלה (תשובות המרכזות 20.12; החלטה 1240)
    rows = [[m.debt.student.full_name, m.debt.student.national_id, m.debt.subject.name if m.debt.subject else "",
             m.debt.event.title, ms.teacher_of(m) or "", MR_STATUS_LABEL[m.status.value]]
            for m in _visible_examinees(db, user, s)]
    data = template_xlsx(["שם", "ת\"ז", "מקצוע", "מבחן", "מורה", "סטטוס"], rows)
    return Response(data, media_type=XLSX, headers={"Content-Disposition": f"attachment; filename=examinees-{s.date.isoformat()}.xlsx"})


@router.get("/makeup-sessions/{sid}/results-template.xlsx")
def results_template(sid: int, user: User = Depends(SEC), db: Session = Depends(get_db)):
    """תבנית ייבוא התוצאות (kind=makeup_results), ממולאת בנבחנות המשובצות: ת"ז, שם, מבחן, תוצאה, סיבה."""
    s = _get(db, sid)
    rows = [[m.debt.student.national_id, m.debt.student.full_name, m.debt.event.title, "", ""]
            for m in mk.slot_examinees(db, s, (MRStatus.placed,))]
    data = template_xlsx(["ת\"ז", "שם", "מבחן", "תוצאה", "סיבה"], rows)
    return Response(data, media_type=XLSX, headers={"Content-Disposition": f"attachment; filename=results-template-{s.date.isoformat()}.xlsx"})


def _kit_run(db: Session, sid: int, user: User, name: str = "pdf.session_kit"):
    """הריצה האחרונה של הפקת ערכה למועד הזה על ידי המשתמשת (המשימה רצה ברקע: pdf.session_kit,
    או pdf.day_print להדפסה ליום ההשלמה)."""
    for r in db.query(JobRun).filter(JobRun.name == name).order_by(JobRun.id.desc()).limit(200):
        if (r.payload or {}).get("slot_id") == sid and (r.payload or {}).get("user_id") == user.id:
            return r
    return None


def _kit_out(db: Session, run) -> dict:
    if run is None:
        return {"status": "none", "file": None}
    res = run.result or {}
    f = db.get(StoredFile, res.get("file_id")) if run.status == "ok" and res.get("file_id") else None
    return {"status": run.status, "file": {"id": f.id, "name": f.name} if f else None,
            "examinees": res.get("examinees"), "error": "ההפקה נכשלה, אפשר לנסות שוב" if run.status == "failed" else None}


@router.post("/makeup-sessions/{sid}/kit")
def request_kit(sid: int, user: User = Depends(WRITE_COMMENT), db: Session = Depends(get_db)):
    """הפקת ערכת PDF למועד (רשימת חתימות, טפסי המבחנים, רשימת נבחנות לכל מורה) כמשימת רקע `pdf.session_kit`.
    הבקשה חוזרת מיד; `GET /makeup-sessions/{id}/kit` מראה מתי היא מוכנה, וההורדה דרך `/files/{id}/url`."""
    _get(db, sid)
    cur = _kit_run(db, sid, user)
    if cur is None or cur.status not in ("queued", "running"):
        cur = jobs.enqueue(db, "pdf.session_kit", slot_id=sid, user_id=user.id)
    db.commit()
    return _kit_out(db, cur)


@router.get("/makeup-sessions/{sid}/kit")
def kit_status(sid: int, user: User = Depends(WRITE_COMMENT), db: Session = Depends(get_db)):
    _get(db, sid)
    return _kit_out(db, _kit_run(db, sid, user))


# ---------------- הדפסה ליום ההשלמה (U8, #447) ----------------

DAY_PRINT = require_roles(*STAFF)  # מזכירה, תפקיד-על, ומרכזת – רק הנבחנות במבחנים שלה (במשימה, in_scope)
DayPart = Literal["attendance", "signs", "labels"]


class DayPrintIn(BaseModel):
    """אילו חלקים להדפיס. ברירת מחדל: כולם."""
    parts: list[DayPart] = ["attendance", "signs", "labels"]


def _day_print_out(db: Session, run) -> dict:
    out = _kit_out(db, run)
    out["parts"] = (run.payload or {}).get("parts") if run is not None else None
    return out


@router.post("/makeup-sessions/{sid}/day-print")
def request_day_print(sid: int, body: DayPrintIn, user: User = Depends(DAY_PRINT), db: Session = Depends(get_db)):
    """הפקת קובץ PDF אחד ליום ההשלמה, כמשימת רקע `pdf.day_print`: רשימת נוכחות לכל כיתה, שלט לדלת לכל כיתה
    ודף מדבקות שמות (3×8). החזרה מיידית; `GET .../day-print` מראה מתי מוכן, וההורדה דרך `/files/{id}/url`.
    בקשה חוזרת כשהפקה עם אותם חלקים עוד רצה לא נכנסת שוב לתור. אין חלקים שנבחרו: 400."""
    _get(db, sid)
    if not body.parts:
        raise HTTPException(400, "יש לבחור לפחות דבר אחד להדפסה")
    parts = [p for p in ("attendance", "signs", "labels") if p in body.parts]
    cur = _kit_run(db, sid, user, "pdf.day_print")
    if cur is None or cur.status not in ("queued", "running") or (cur.payload or {}).get("parts") != parts:
        cur = jobs.enqueue(db, "pdf.day_print", slot_id=sid, user_id=user.id, parts=parts)
    db.commit()
    return _day_print_out(db, cur)


@router.get("/makeup-sessions/{sid}/day-print")
def day_print_status(sid: int, user: User = Depends(DAY_PRINT), db: Session = Depends(get_db)):
    _get(db, sid)
    return _day_print_out(db, _kit_run(db, sid, user, "pdf.day_print"))


# ---------------- הערות ----------------

class CommentIn(BaseModel):
    text: str


@router.post("/makeup-sessions/{sid}/comments")
def comment_session(sid: int, body: CommentIn, user: User = Depends(WRITE_COMMENT), db: Session = Depends(get_db)):
    s = _get(db, sid)
    ms.add_comment(db, s, body.text, user)
    db.commit()
    db.refresh(s)
    return session_out(db, s, user, full=True)


# ---------------- טופס מבחן השלמה (036) ----------------

def _exam(db: Session, eid: int, user: User) -> Event:
    e = db.get(Event, eid)
    if e is None:
        raise HTTPException(404, "המבחן לא נמצא")
    require_visible_event(user, e)  # טיוטה פרטית של אחרת: 404 (החלטה 985)
    return e


@router.post("/events/{eid}/makeup-form")
async def upload_form(eid: int, file: UploadFile = File(...), user: User = Depends(FORM_ROLES),
                      db: Session = Depends(get_db)):
    """העלאה או החלפה של טופס ההשלמה של מבחן מקורי. מותר: מרכזת המקצוע או מזכירה משויכת (U5)."""
    e = _exam(db, eid, user)
    if not can_upload_form(db, user, e):
        # U5 (#412): מזכירה – רק למבחן של מרכזת ששויכה אליה
        forbid(NOT_ASSIGNED if is_secretary(user) else "רק מרכזת המקצוע או מזכירה")
    ms.require_exam(e)  # לפני השמירה באחסון, כדי שלא יישאר קובץ יתום (FIX61, החלטה 1311)
    f = await save_upload(db, file, user, FORM_EXTENSIONS, "PDF או Word (DOCX)")
    form, replaced = ms.save_form(db, e, f, user)
    db.commit()
    return {"ok": True, "replaced": replaced, **(_form_out(form) or {})}


@router.get("/events/{eid}/makeup-form")
def get_form(eid: int, user: User = Depends(VIEW), db: Session = Depends(get_db)):
    """הטופס פתוח לצפייה לכל הצוות, כמו ההורדה שלו (security.can_download_file)."""
    _exam(db, eid, user)
    form = db.get(MakeupForm, eid)
    out = _form_out(form)
    if out is not None:
        out["can_upload"] = can_upload_form(db, user, db.get(Event, eid))
    return out

