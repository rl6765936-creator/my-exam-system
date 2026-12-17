"""אחרי המבחן: נוכחות ותוצאות, אישור רשימה, בחנים וצפייה, בקשות דחייה, חוסרים.

משימות 019–021, 052–056, 098–101.
"""
from __future__ import annotations

from datetime import date, timedelta

from sqlalchemy.orm import Session

from ..clock import now, today
from . import app_settings
from ..models import (
    Attendance, AttendanceResult, Debt, DebtReason, DebtStatus, Event, EventStatus, ListStatus, MakeupRequest,
    MRStatus, PostponeRequest, PostponeStatus, QuizRecord, ResultStatus, Student, Subject, User,
)
from ..security import bad
from . import bus
from .events import POSTPONE_TYPES, student_event_link
from .groups import participant_ids
from .history import record
from .importer import Template, normalize_nid, register, student_by_nid
from .makeup import create_debt, set_result
from .notify import notify
from .util import fmt_date

# נוכחות ותוצאות של המבחן המקורי ואישור הרשימה עברו למודול attendance (services/attendance.py, #144).
# השמות נשארים זמינים מכאן לקוד קיים (seed, בדיקות, דחיות).
from .attendance import (  # noqa: E402,F401
    approve_list, approver_for_list, list_counts, mark_list_pending, mark_postponed, results_for, set_attendance,
)


class _QuizBase(Template):
    columns = ["ת\"ז", "פריט", "תאריך", "מקצוע", "נכחה"]
    rec_kind = "quiz"

    def key(self, row):
        return (normalize_nid(row.get("ת\"ז")), row.get("פריט"), row.get("תאריך"))

    def classify(self, db, row, ctx):
        st = student_by_nid(db, row.get("ת\"ז"))
        if st is None:
            return "unknown", "ת\"ז לא קיימת במערכת"
        try:
            d = date.fromisoformat(row.get("תאריך")[:10])
        except (TypeError, ValueError):
            return "error", "תאריך לא תקין (YYYY-MM-DD)"
        subj = db.query(Subject).filter(Subject.name == row.get("מקצוע")).first()
        if subj is None:
            return "error", "מקצוע לא מוכר"
        present = (row.get("נכחה") or "").strip() in ("כן", "נכחה", "1", "V", "v")
        return "ok", {"student_id": st.id, "item": row.get("פריט"), "date": d.isoformat(), "subject_id": subj.id,
                      "present": present, "name": st.full_name}

    def save(self, db, items, ctx, user):
        for it in items:
            db.add(QuizRecord(kind=self.rec_kind, item=it["item"], date=date.fromisoformat(it["date"]),
                              subject_id=it["subject_id"], student_id=it["student_id"], present=it["present"]))
        return len(items)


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
                      MakeupRequest.status == MRStatus.assigned).first())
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
        mark_postponed(db, r.event, r.student_id, actor)
        create_debt(db, r.student, r.event, DebtReason.postponed, actor)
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
         .filter(AttendanceResult.student_id == student_id, AttendanceResult.status == ResultStatus.entered,
                 AttendanceResult.attendance == Attendance.absent, Event.list_status == ListStatus.approved))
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
        out.append({"kind": qr.kind, "kind_label": "בוחן" if qr.kind == "quiz" else "צפייה", "item": qr.item,
                    "date": qr.date.isoformat(), "subject": qr.subject.name if qr.subject else None,
                    "subject_id": qr.subject_id, "completed": False})
    out.sort(key=lambda x: x["date"])
    return out


def my_results(db: Session, student_id: int) -> list[dict]:
    """תוצאות ונוכחות לתלמידה – services/attendance.student_results (רק אחרי אישור, בלי ציון)."""
    from .attendance import student_results
    return student_results(db, student_id)
