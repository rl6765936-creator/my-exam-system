"""אחרי המבחן: נוכחות ותוצאות, אישור רשימה, בחנים וצפייה, בקשות דחייה, חוסרים.

משימות 019–021, 052–056, 098–101.
"""
from __future__ import annotations

from datetime import date, timedelta

from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from ..clock import now, today
from . import app_settings
from ..models import (
    AttendanceResult, AttStatus, Debt, DebtReason, DebtStatus, Event, EventStatus, ListStatus, MakeupRequest,
    MRStatus, PostponeRequest, PostponeStatus, QuizRecord, Student, Subject, User,
)
from ..security import bad, in_scope
from . import bus
from .events import POSTPONE_TYPES, student_event_link
from .groups import participant_ids
from .history import record
from .importer import Template, normalize_nid, register, student_by_nid
from .makeup import create_debt, set_result
from .notify import notify, secretaries
from .school_calendar import SchoolDays
from .util import fmt_date

ATT_FROM_TEXT = {"נכחה": "present", "נעדרה": "absent", "עברה": "passed", "לא עברה": "failed"}


def results_for(db: Session, event: Event) -> list[AttendanceResult]:
    """לכל משתתפת שורה. מי שאין לה שורה – "טרם הוזן"."""
    rows = {r.student_id: r for r in db.query(AttendanceResult).filter_by(event_id=event.id).all()}
    out = []
    for sid in sorted(participant_ids(event)):
        r = rows.get(sid)
        if r is None:
            r = AttendanceResult(event_id=event.id, student_id=sid, status=AttStatus.not_entered)
            db.add(r)
            rows[sid] = r
        out.append(r)
    db.flush()
    return out


def status_from_row(presence: str, result: str) -> AttStatus | None:
    presence = (presence or "").strip()
    result = (result or "").strip()
    if presence == "נעדרה":
        return AttStatus.absent
    if result in ("עברה", "לא עברה"):
        return AttStatus.passed if result == "עברה" else AttStatus.failed
    if presence == "נכחה":
        return AttStatus.present
    return None


def set_attendance(db: Session, event: Event, student_id: int, status: AttStatus, actor: User, source: str,
                   grade: float | None = None) -> AttendanceResult:
    r = db.query(AttendanceResult).filter_by(event_id=event.id, student_id=student_id).first()
    if r is None:
        r = AttendanceResult(event_id=event.id, student_id=student_id, status=AttStatus.not_entered)
        db.add(r)
        db.flush()
    old = r.status
    if old == AttStatus.postponed and status != AttStatus.postponed:
        bad("לתלמידה יש דחייה מאושרת במבחן הזה")
    r.status = status
    r.grade = grade
    r.source = source
    r.updated_at = now()
    if old != status:
        record(db, "event", event.id, "תיקון נוכחות/תוצאה" if source == "manual" else "ייבוא נוכחות/תוצאה",
               actor=actor, old={"student_id": student_id, "status": old}, new={"student_id": student_id, "status": status})
    if event.list_status == ListStatus.approved and old != status:
        # תיקון אחרי האישור – עדכון לזוג 3 (ביטול או יצירת חובה)
        bus.publish(db, bus.AttendanceStatusCorrected(event=event, result=r, old_status=old, actor=actor))
    return r


def mark_list_pending(db: Session, event: Event) -> None:
    if event.list_status != ListStatus.approved:
        if event.list_status != ListStatus.pending:
            event.list_status = ListStatus.pending
            event.list_pending_since = today()
            event.list_secretary_reminded = False


def list_counts(db: Session, event: Event) -> dict:
    res = results_for(db, event)
    c = {s.value: 0 for s in AttStatus}
    for r in res:
        c[r.status.value] += 1
    return c


def approve_list(db: Session, event: Event, actor: User) -> dict:
    if event.list_status == ListStatus.approved:
        bad("הרשימה כבר אושרה")
    res = results_for(db, event)
    event.list_status = ListStatus.approved
    event.list_approved_at = now()
    event.list_approved_by_id = actor.id
    counts = list_counts(db, event)
    record(db, "event", event.id, "אישור רשימת נעדרות ולא-עברו", actor=actor,
           new={"absent": counts["absent"], "failed": counts["failed"]})
    bus.publish(db, bus.AttendanceListApproved(event=event, results=res, actor=actor))
    return counts


@register
class AttendanceTemplate(Template):
    kind = "attendance"
    title = "נוכחות ותוצאות במבחן"
    columns = ["ת\"ז", "שם", "נוכחות", "תוצאה"]

    def classify(self, db, row, ctx):
        event = db.get(Event, ctx["event_id"])
        st = student_by_nid(db, row.get("ת\"ז"))
        if st is None:
            return "unknown", "ת\"ז לא קיימת במערכת"
        if st.id not in participant_ids(event):
            return "unknown", "התלמידה אינה משתתפת במבחן"
        status = status_from_row(row.get("נוכחות"), row.get("תוצאה"))
        if status is None:
            return "error", "חסרים נוכחות או תוצאה"
        grade = row.get("ציון") or None
        try:
            grade = float(grade) if grade else None
        except ValueError:
            grade = None
        return "ok", {"student_id": st.id, "status": status.value, "grade": grade, "name": st.full_name}

    def save(self, db, items, ctx, user):
        event = db.get(Event, ctx["event_id"])
        for it in items:
            set_attendance(db, event, it["student_id"], AttStatus(it["status"]), user, "import", it.get("grade"))
        mark_list_pending(db, event)
        results_for(db, event)
        owner = approver_for_list(db, event)
        if owner and items:
            notify(db, owner, "list_pending", f"רשימת נוכחות ממתינה לאישור: {event.title}",
                   body=fmt_date(event.date), link=f"/events/{event.id}?tab=attendance", channels=("digest",))
        return len(items)

    # שיוך ידני מהתור: Template.resolve (סיווג מחדש עם הת"ז של התלמידה שנבחרה, ואותה שמירה)


def approver_for_list(db: Session, event: Event) -> User | None:
    if event.subject and event.subject.coordinator_id:
        return db.get(User, event.subject.coordinator_id)
    return event.owner


# ---------------- בחנים ונוכחות בצפייה (052) ----------------

QUIZ_COLUMNS = ["ת\"ז", "פריט", "תאריך", "מקצוע", "נכחה"]
PRESENT_VALUES = {"כן", "נכחה", "1", "v", "✓", "+"}
ABSENT_VALUES = {"לא", "חסרה", "נעדרה", "0", "x", "-"}
QUIZ_KIND_LABEL = {"quiz": "בוחן", "viewing": "צפייה"}


def parse_presence(value) -> bool | None:
    """כן / לא (וגם נכחה / חסרה, 1 / 0, V / X). ערך לא מוכר: None (שגיאה, לא "חסרה" – החלטה 192)."""
    v = str(value or "").strip().lower()
    if v in PRESENT_VALUES:
        return True
    if v in ABSENT_VALUES:
        return False
    return None


def parse_day(value) -> date | None:
    """YYYY-MM-DD (גם תא תאריך באקסל) או DD/MM/YYYY (גם DD.MM.YYYY)."""
    v = str(value or "").strip()
    try:
        return date.fromisoformat(v[:10])
    except ValueError:
        pass
    for sep in ("/", ".", "-"):
        parts = v.split(sep)
        if len(parts) == 3 and all(p.isdigit() for p in parts):
            d, m, y = (int(p) for p in parts)
            try:
                return date(y + 2000 if y < 100 else y, m, d)
            except ValueError:
                return None
    return None


class _QuizBase(Template):
    """בחנים ונוכחות בצפייה: שורה לכל תלמידה ופריט (אפיון עסקי §6.1.6, אפיון טכנולוגי §4.5)."""
    columns = QUIZ_COLUMNS
    rec_kind = "quiz"

    def key(self, row):
        return (normalize_nid(row.get("ת\"ז")), (row.get("פריט") or "").strip(), parse_day(row.get("תאריך")),
                (row.get("מקצוע") or "").strip())

    def classify(self, db, row, ctx):
        item = (row.get("פריט") or "").strip()
        if not item:
            return "error", "חסר שם הפריט"
        d = parse_day(row.get("תאריך"))
        if d is None:
            return "error", "תאריך לא תקין (YYYY-MM-DD או DD/MM/YYYY)"
        if d > today():
            return "error", "התאריך עוד לא הגיע"
        subj = db.query(Subject).filter(Subject.name == (row.get("מקצוע") or "").strip()).first()
        if subj is None:
            return "error", "מקצוע לא מוכר"
        uploader = db.get(User, ctx.get("uploader_id")) if ctx.get("uploader_id") else None
        if uploader is None or not in_scope(db, uploader, subj.id):
            return "error", "המקצוע אינו באחריותך"
        raw_presence = (row.get("נכחה") or "").strip()
        present = parse_presence(raw_presence)
        if present is None:
            return "error", ("חסר ערך" if not raw_presence else "ערך לא מוכר") + " בעמודה נכחה (כן / לא)"
        st = student_by_nid(db, row.get("ת\"ז"))
        if st is None:
            return "unknown", "ת\"ז לא קיימת במערכת"
        if db.query(QuizRecord.id).filter_by(kind=self.rec_kind, student_id=st.id, subject_id=subj.id,
                                             item_name=item[:200], date=d).first():
            return "duplicate", "השורה כבר נקלטה בייבוא קודם"
        return "ok", {"student_id": st.id, "item": item[:200], "date": d.isoformat(), "subject_id": subj.id,
                      "subject": subj.name, "present": present, "name": st.full_name}

    def save(self, db, items, ctx, user):
        """הוספה בלבד. שורה שנקלטה בינתיים (ייבוא מקביל) מדולגת ולא נספרת (ON CONFLICT DO NOTHING)."""
        saved = 0
        for it in items:
            res = db.execute(pg_insert(QuizRecord).values(
                kind=self.rec_kind, item_name=it["item"], date=date.fromisoformat(it["date"]),
                subject_id=it["subject_id"], student_id=it["student_id"], present=it["present"],
                import_id=ctx.get("import_id"),
            ).on_conflict_do_nothing(constraint="uq_quiz_records_fact").returning(QuizRecord.id))
            saved += res.first() is not None
        return saved


@register
class QuizTemplate(_QuizBase):
    kind = "quiz"
    title = "בחנים"
    rec_kind = "quiz"


@register
class ViewingTemplate(_QuizBase):
    kind = "viewing"
    title = "נוכחות בצפייה"
    rec_kind = "viewing"


@register
class MakeupResultsTemplate(Template):
    kind = "makeup_results"
    title = "תוצאות מועד השלמה"
    columns = ["ת\"ז", "תוצאה"]
    queue_unknown = False  # שורה לא מתאימה – שגיאה
    MAP = {"עברה": "passed", "לא עברה": "failed", "לא הגיעה": "no_show"}

    def classify(self, db, row, ctx):
        st = student_by_nid(db, row.get("ת\"ז"))
        if st is None:
            return "error", "ת\"ז לא קיימת במערכת"
        mr = (db.query(MakeupRequest).join(Debt, Debt.id == MakeupRequest.debt_id)
              .filter(MakeupRequest.slot_id == ctx["slot_id"], Debt.student_id == st.id,
                      MakeupRequest.status == MRStatus.placed).first())
        if mr is None:
            return "error", "התלמידה לא משובצת במועד הזה"
        res = self.MAP.get((row.get("תוצאה") or "").strip())
        if res is None:
            return "error", "תוצאה חייבת להיות: עברה / לא עברה / לא הגיעה"
        if res == "no_show" and not (row.get("סיבה") or "").strip():
            return "error", "חסרה סיבה לאי-הגעה"
        return "ok", {"request_id": mr.id, "result": res, "reason": row.get("סיבה"), "name": st.full_name}

    def save(self, db, items, ctx, user):
        for it in items:
            set_result(db, db.get(MakeupRequest, it["request_id"]), it["result"], user, it.get("reason"))
        return len(items)


# ---------------- תזכורת לרשימה שלא אושרה (021) ----------------

def remind_pending_lists(db: Session) -> int:
    sd = SchoolDays(db)
    n = 0
    for e in db.query(Event).filter(Event.list_status == ListStatus.pending,
                                    Event.list_secretary_reminded.is_(False)).all():
        if e.list_pending_since and sd.between(e.list_pending_since, today()) >= app_settings.get("attendance.list_reminder_school_days", db):
            for s in secretaries(db):
                notify(db, s, "list_not_approved", f"רשימה לא אושרה {app_settings.get("attendance.list_reminder_school_days", db)} ימי לימודים: {e.title}",
                       body=f"מרכזת: {e.owner.full_name}", link=f"/events/{e.id}?tab=attendance")
            e.list_secretary_reminded = True
            n += 1
    db.commit()
    return n


# ---------------- בקשת דחייה (098–101) ----------------

def postpone_state(db: Session, event: Event, student_id: int) -> dict:
    """מה מוצג בחלונית: הכפתור, או סטטוס הבקשה במקום הכפתור."""
    reqs = db.query(PostponeRequest).filter_by(event_id=event.id, student_id=student_id).order_by(
        PostponeRequest.id.desc()).all()
    latest = reqs[0] if reqs else None
    rejected = any(r.status == PostponeStatus.rejected for r in reqs)
    deadline_ok = today() <= event.date - timedelta(days=1)
    allowed = (event.type in POSTPONE_TYPES and event.postponable and event.status == EventStatus.published)
    can_submit = allowed and deadline_ok and not rejected and not (latest and latest.status in (
        PostponeStatus.pending, PostponeStatus.approved))
    return {
        "show_button": allowed and (latest is None or latest.status == PostponeStatus.cancelled) and not rejected,
        "can_submit": can_submit,
        "deadline_passed": not deadline_ok,
        "request": None if latest is None else {
            "id": latest.id, "status": latest.status.value, "reason": latest.reason,
            "decision_note": latest.decision_note if latest.status == PostponeStatus.rejected else None,
        },
    }


def submit_postpone(db: Session, event: Event, student: Student, reason: str, reason_text: str | None,
                    actor: User) -> PostponeRequest:
    if student.id not in participant_ids(event):
        bad("התלמידה אינה משתתפת במבחן")
    st = postpone_state(db, event, student.id)
    if not st["can_submit"]:
        if st["deadline_passed"]:
            bad("אפשר להגיש בקשת דחייה עד יום לפני המבחן")
        bad("אי אפשר להגיש בקשת דחייה למבחן הזה")
    if reason not in app_settings.get("postponement.reasons", db):
        bad("יש לבחור עילה מהרשימה")
    by_secretary = actor.student_id != student.id
    r = PostponeRequest(student_id=student.id, event_id=event.id, reason=reason, reason_text=reason_text,
                        submitted_by_id=actor.id if by_secretary else None)
    db.add(r)
    db.flush()
    record(db, "postpone", r.id, "הוגשה בקשת דחייה" + (" (על ידי מזכירה)" if by_secretary else ""), actor=actor)
    if by_secretary:
        notify(db, student, "postpone_by_secretary", f"המזכירות הגישה בשמך בקשת דחייה: {event.title}",
               body="עד שתתקבל תשובה, המבחן מתקיים במועדו", link="/me/requests")
    coord = approver_for_list(db, event)
    if coord:
        notify(db, coord, "postpone_new", f"בקשת דחייה: {student.full_name}", body=f"{event.title}, {fmt_date(event.date)}",
               link="/", channels=("digest",), ref_type="postpone", ref_id=r.id)
    return r


def cancel_postpone(db: Session, r: PostponeRequest, actor: User) -> None:
    if r.status != PostponeStatus.pending:
        bad("אפשר לבטל רק בקשה שממתינה")
    r.status = PostponeStatus.cancelled
    record(db, "postpone", r.id, "התלמידה ביטלה", actor=actor)
    coord = approver_for_list(db, r.event)
    if coord:
        notify(db, coord, "postpone_cancelled", f"{r.student.full_name} ביטלה בקשת דחייה", body=r.event.title,
               channels=("digest",))


def decide_postpone(db: Session, r: PostponeRequest, actor: User, approve: bool, note: str | None) -> None:
    if r.status != PostponeStatus.pending:
        bad("הבקשה כבר טופלה" + (" (התלמידה ביטלה)" if r.status == PostponeStatus.cancelled else ""))
    if not approve and not (note or "").strip():
        bad("דחייה מחייבת נימוק")
    r.status = PostponeStatus.approved if approve else PostponeStatus.rejected
    r.decided_by_id = actor.id
    r.decision_note = note
    r.decided_at = now()
    record(db, "postpone", r.id, "אושרה" if approve else "נדחתה", actor=actor, reason=note, approver=actor)
    if approve:
        # "נדחה באישור" במבחן המקורי, לא נספר כחוסר, וחובה בעילה "דחייה מאושרת"
        res = db.query(AttendanceResult).filter_by(event_id=r.event_id, student_id=r.student_id).first()
        if res is None:
            res = AttendanceResult(event_id=r.event_id, student_id=r.student_id)
            db.add(res)
        res.status = AttStatus.postponed
        res.source = "postpone"
        db.flush()
        create_debt(db, r.student, r.event, DebtReason.postponement_approved, actor)
        notify(db, r.student, "postpone_decision", f"בקשת הדחייה ב{r.event.title} אושרה",
               body="אפשר לבחור מועד השלמה", link="/me/makeups", action_label="לבחירת מועד")
        bus.publish(db, bus.PostponementApproved(request=r, actor=actor))
    else:
        notify(db, r.student, "postpone_decision", f"בקשת הדחייה ב{r.event.title} נדחתה",
               body=f"נימוק: {note}", link=student_event_link(r.event))


# ---------------- חוסרים (053) ----------------

def missing_for_student(db: Session, student_id: int, start: date | None = None, end: date | None = None,
                        subject_ids: set[int] | None = None) -> list[dict]:
    """שירות אחד: מבחן שנעדרה בו ברשימה שאושרה, בוחן או צפייה שחסרה. דחייה מאושרת לא נספרת."""
    out = []
    q = (db.query(AttendanceResult, Event).join(Event, Event.id == AttendanceResult.event_id)
         .filter(AttendanceResult.student_id == student_id, AttendanceResult.status == AttStatus.absent,
                 Event.list_status == ListStatus.approved))
    if start:
        q = q.filter(Event.date >= start)
    if end:
        q = q.filter(Event.date <= end)
    for r, e in q.all():
        if subject_ids is not None and e.subject_id not in subject_ids:
            continue
        done = db.query(Debt).filter(Debt.student_id == student_id, Debt.event_id == e.id,
                                     Debt.status == DebtStatus.closed_passed).first() is not None
        out.append({"kind": "exam", "kind_label": "מבחן", "item": e.title, "date": e.date.isoformat(),
                    "subject": e.subject.name if e.subject else None, "subject_id": e.subject_id, "completed": done})
    q2 = db.query(QuizRecord).filter(QuizRecord.student_id == student_id, QuizRecord.present.is_(False))
    if start:
        q2 = q2.filter(QuizRecord.date >= start)
    if end:
        q2 = q2.filter(QuizRecord.date <= end)
    for qr in q2.all():
        if subject_ids is not None and qr.subject_id not in subject_ids:
            continue
        out.append({"kind": qr.kind, "kind_label": QUIZ_KIND_LABEL.get(qr.kind, qr.kind), "item": qr.item_name,
                    "date": qr.date.isoformat(), "subject": qr.subject.name if qr.subject else None,
                    "subject_id": qr.subject_id, "completed": False})
    out.sort(key=lambda x: x["date"])
    return out


def my_results(db: Session, student_id: int) -> list[dict]:
    """תוצאות ונוכחות – רק אחרי שהמרכזת אישרה את הרשימה, בלי ציון."""
    rows = (db.query(AttendanceResult, Event).join(Event, Event.id == AttendanceResult.event_id)
            .filter(AttendanceResult.student_id == student_id, Event.list_status == ListStatus.approved)
            .order_by(Event.date.desc()).all())
    out = []
    for r, e in rows:
        if r.status == AttStatus.not_entered:
            continue
        label = {"passed": "עברה", "failed": "לא עברה", "absent": "נעדרה", "present": "נכחה",
                 "postponed": "נדחה באישור"}[r.status.value]
        out.append({"event_id": e.id, "title": e.title, "date": e.date.isoformat(), "result": label})
    return out
