"""נוכחות ותוצאות של המבחן המקורי (מודול attendance, טכנולוגי §2.2, §4.5; עסקי §6.1.5, §6.2.4).

משימות 019 (ייבוא), 020 (מסך ותיקון ידני), 021 (אישור רשימה ותזכורת), 056 (צד התלמידה) – Issue #144.

- כל כתיבה לנוכחות ולתוצאה עוברת כאן (UML §11: "כל כתיבה דרך פונקציה אחת של המודול שבבעלותו"):
  set_attendance (ייבוא ותיקון ידני) ו-mark_postponed (בקשת דחייה שאושרה).
- "נדחה באישור" לא משתנה בייבוא (ממצא F3): השורה מוצגת בתצוגה המקדימה כאזהרה ולא נשמרת.
- אישור הרשימה (approve_list) שומר שורה ב-result_list_approvals ושולח AttendanceListApproved.
  יצירת החובות היא של מודול ההשלמות, שמאזין לאירוע (ממצא F1); המודול הזה לא כותב לטבלאות שלו.
- התלמידה רואה את התוצאה רק אחרי האישור, בלי ציון (student_results).
"""
from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from ..clock import now, today
from ..models import (
    EXAM_TYPES, AttendanceResult, AttStatus, Event, EventStatus, ListStatus, ResultListApproval, Student, User,
)
from ..security import acting_ids, bad
from . import app_settings, bus
from .groups import participant_ids
from .history import record
from .importer import Template, register, student_by_nid
from .notify import notify, secretaries
from .school_calendar import SchoolDays
from .util import ATT_LABEL, fmt_date

PRESENCE = {"נכחה": "present", "נעדרה": "absent"}
RESULT = {"עברה": "passed", "לא עברה": "failed"}
TEMPLATE_COLUMNS = ["ת\"ז", "שם", "נוכחות", "תוצאה"]
SCORE_COLUMN = "ציון"
# מה תלמידה רואה (עסקי §6.2.4): עברה / לא עברה / נעדרה, ובלי ציון
STUDENT_LABEL = {AttStatus.passed: "עברה", AttStatus.failed: "לא עברה", AttStatus.absent: "נעדרה",
                 AttStatus.present: "נכחה", AttStatus.postponed: "נדחה באישור"}
POSTPONED_WARNING = "לתלמידה יש דחייה מאושרת במבחן הזה. השורה לא תיקלט, והסטטוס נשאר \"נדחה באישור\""


# ---------------- קריאה ----------------

def check_results_event(event: Event) -> None:
    """נוכחות ותוצאות – רק למבחן שפורסם ושהתקיים (היום או לפני כן). החלטה 204."""
    if event.type not in EXAM_TYPES:
        bad("נוכחות ותוצאות מוזנות רק למבחנים")
    if event.status != EventStatus.published:
        bad("נוכחות ותוצאות מוזנות רק למבחן שפורסם")
    if event.date > today():
        bad("המבחן עוד לא התקיים")


def results_for(db: Session, event: Event) -> list[AttendanceResult]:
    """שורה לכל משתתפת (groups.participant_ids). מי שאין לה שורה – נוצרת "טרם הוזן"."""
    rows = {r.student_id: r for r in db.query(AttendanceResult).filter_by(event_id=event.id).all()}
    out = []
    for sid in sorted(participant_ids(event)):
        r = rows.get(sid)
        if r is None:
            r = AttendanceResult(event_id=event.id, student_id=sid)
            db.add(r)
            rows[sid] = r
        out.append(r)
    db.flush()
    return out


def list_counts(db: Session, event: Event) -> dict[str, int]:
    c = {s.value: 0 for s in AttStatus}
    for r in results_for(db, event):
        c[r.outcome.value] += 1
    return c


def approver_for_list(db: Session, event: Event) -> User | None:
    """מי מאשרת את הרשימה: מרכזת המקצוע, ובלי מקצוע – בעלת האירוע (החלטה 3)."""
    if event.subject and event.subject.coordinator_id:
        return db.get(User, event.subject.coordinator_id)
    return event.owner


def can_approve(db: Session, user: User, event: Event) -> bool:
    """מרכזת המקצוע, או מי שמחליפה אותה (acting_ids)."""
    appr = approver_for_list(db, event)
    return appr is not None and appr.id in acting_ids(db, user)


def approval_of(db: Session, event: Event) -> ResultListApproval | None:
    return db.get(ResultListApproval, event.id)


def row_view(r: AttendanceResult) -> dict[str, Any]:
    return {"id": r.id, "student_id": r.student_id, "name": r.student.full_name,
            "national_id": r.student.national_id, "status": r.outcome.value,
            "status_label": ATT_LABEL[r.outcome.value], "source": r.source,
            "score": r.score, "updated_at": r.updated_at.isoformat() if r.updated_at else None}


def results_view(db: Session, event: Event, user: User, status: AttStatus | None = None) -> dict[str, Any]:
    """המסך (020): הסטטוס של הרשימה, המונים, ושורה לכל משתתפת. status – סינון (למשל "טרם הוזן")."""
    res = results_for(db, event)
    counts = {s.value: 0 for s in AttStatus}
    for r in res:
        counts[r.outcome.value] += 1
    appr = approval_of(db, event)
    rows = [row_view(r) for r in sorted(res, key=lambda r: r.student.full_name)
            if status is None or r.outcome == status]
    return {
        "event_id": event.id, "list_status": event.list_status.value,
        "can_approve": event.list_status == ListStatus.pending and can_approve(db, user, event),
        "approver": (a.full_name if (a := approver_for_list(db, event)) else None),
        "approved_by": appr.approved_by.full_name if appr else None,
        "approved_at": appr.approved_at.isoformat() if appr else None,
        "store_score": bool(app_settings.get("results.store_score", db)),
        "counts": counts, "rows": rows,
    }


# ---------------- כתיבה ----------------

def _row(db: Session, event: Event, student_id: int, actor: User | None) -> AttendanceResult:
    r = db.query(AttendanceResult).filter_by(event_id=event.id, student_id=student_id).first()
    if r is None:
        r = AttendanceResult(event_id=event.id, student_id=student_id,
                             created_by_id=actor.id if actor else None)
        db.add(r)
        db.flush()
    return r


def set_attendance(db: Session, event: Event, student_id: int, status: AttStatus, actor: User, source: str,
                   score: float | None = None, import_row_id: int | None = None,
                   reason: str | None = None) -> AttendanceResult | None:
    """עדכון נוכחות ותוצאה של תלמידה אחת (ייבוא או תיקון ידני). מחזירה None אם השורה לא שונתה בגלל
    דחייה מאושרת בייבוא (F3). שינוי נרשם בהיסטוריה של המבחן, ואחרי אישור הרשימה – AttendanceStatusCorrected."""
    status = AttStatus(status)
    if status == AttStatus.postponed:
        bad("\"נדחה באישור\" נקבע רק מבקשת דחייה")
    r = _row(db, event, student_id, actor)
    old = r.outcome
    if old == AttStatus.postponed:
        if source == "import":
            return None  # ממצא F3: ייבוא לא משנה "נדחה באישור"
        bad("לתלמידה יש דחייה מאושרת במבחן הזה")
    if not app_settings.get("results.store_score", db):
        score = None  # ⏳ שאלה 11: ציון נשמר רק אם הוגדר
    r.set_outcome(status)
    if status in (AttStatus.passed, AttStatus.failed):
        r.score = score
    elif status != old:
        r.score = None
    r.source = source
    r.import_row_id = import_row_id if source == "import" else r.import_row_id
    r.updated_at = now()
    r.updated_by_id = actor.id if actor else None
    if old != status:
        record(db, "event", event.id, "תיקון נוכחות/תוצאה" if source == "manual" else "ייבוא נוכחות/תוצאה",
               actor=actor, reason=reason,
               old={"student_id": student_id, "student": r.student.full_name if r.student else None,
                    "status": ATT_LABEL[old.value]},
               new={"student_id": student_id, "student": r.student.full_name if r.student else None,
                    "status": ATT_LABEL[status.value]})
        if event.list_status == ListStatus.approved:
            # תיקון אחרי האישור – עדכון למודול ההשלמות (ביטול או יצירת חובה, עסקי §6.1.5.5)
            bus.publish(db, bus.AttendanceStatusCorrected(event=event, result=r, old_status=old, actor=actor))
    return r


def mark_postponed(db: Session, event: Event, student_id: int, actor: User | None) -> AttendanceResult:
    """בקשת דחייה שאושרה: "נדחה באישור" במבחן המקורי (עסקי §6.1.4.3). לא נספר כחוסר."""
    r = _row(db, event, student_id, actor)
    old = r.outcome
    r.set_outcome(AttStatus.postponed)
    r.score = None
    r.source = "postpone"
    r.updated_at = now()
    r.updated_by_id = actor.id if actor else None
    db.flush()
    if old != AttStatus.postponed:
        record(db, "event", event.id, "נדחה באישור", actor=actor,
               old={"student_id": student_id, "status": ATT_LABEL[old.value]},
               new={"student_id": student_id, "status": ATT_LABEL[AttStatus.postponed.value]})
    return r


def mark_list_pending(db: Session, event: Event) -> None:
    """אחרי ייבוא או תיקון: הרשימה "ממתינה לאישור מרכזת" (אם עוד לא אושרה)."""
    if event.list_status == ListStatus.none:
        event.list_status = ListStatus.pending
        event.list_pending_since = today()
        event.list_secretary_reminded = False


def notify_list_pending(db: Session, event: Event) -> None:
    """התראה למרכזת בפעמון. פעם אחת ביום לכל מבחן (group_key). בסיכום היומי הרשימה מופיעה מהספק
    "list" של "בקשות ממתינות", ולכן לא נשלחת כאן בערוץ digest (החלטה 203)."""
    owner = approver_for_list(db, event)
    if owner and event.list_status == ListStatus.pending:
        notify(db, owner, "list_pending", f"רשימת נוכחות ממתינה לאישור: {event.title}",
               body=fmt_date(event.date), link=f"/events/{event.id}?tab=attendance",
               group_key=f"list-pending-{event.id}", ref_type="event", ref_id=event.id)


def approve_list(db: Session, event: Event, actor: User) -> dict[str, int]:
    """אישור רשימת הנעדרות ומי שלא עברו (021). נשמר ב-result_list_approvals ונשלח AttendanceListApproved.
    המודול הזה לא יוצר חובות: מודול ההשלמות מאזין לאירוע (ממצא F1)."""
    if event.list_status == ListStatus.approved or approval_of(db, event) is not None:
        bad("הרשימה כבר אושרה")
    if event.list_status != ListStatus.pending:
        bad("אין עדיין רשימה לאשר. קודם מייבאים או מזינים נוכחות")
    res = results_for(db, event)
    counts = {s.value: 0 for s in AttStatus}
    for r in res:
        counts[r.outcome.value] += 1
    event.list_status = ListStatus.approved
    db.add(ResultListApproval(event_id=event.id, approved_by_id=actor.id, approved_at=now(),
                              absent_count=counts["absent"], failed_count=counts["failed"]))
    db.flush()
    record(db, "event", event.id, "אישור רשימת נעדרות ולא-עברו", actor=actor,
           new={"absent": counts["absent"], "failed": counts["failed"], "not_entered": counts["not_entered"]})
    bus.publish(db, bus.AttendanceListApproved(event=event, results=res, actor=actor))
    return counts


# ---------------- תזכורת למזכירות (021, משימה attendance.unapproved_lists) ----------------

def remind_unapproved_lists(db: Session) -> int:
    """רשימה שממתינה attendance.list_reminder_school_days ימי לימודים ← התראה לכל המזכירות, פעם אחת לרשימה.
    רק ביום לימודים (כמו הסיכום היומי). בלי commit – תשתית המשימות עושה commit (החלטה 205)."""
    sd = SchoolDays(db)
    if not sd.is_school_day(today()):
        return 0
    days = app_settings.get("attendance.list_reminder_school_days", db)
    n = 0
    for e in db.query(Event).filter(Event.list_status == ListStatus.pending,
                                    Event.list_secretary_reminded.is_(False)).all():
        if e.list_pending_since is None or sd.between(e.list_pending_since, today()) < days:
            continue
        appr = approver_for_list(db, e)
        for s in secretaries(db):
            notify(db, s, "list_not_approved", f"רשימה לא אושרה {days} ימי לימודים: {e.title}",
                   body=f"{fmt_date(e.date)} · מרכזת: {appr.full_name if appr else '-'}",
                   link=f"/events/{e.id}?tab=attendance", group_key=f"list-not-approved-{e.id}",
                   ref_type="event", ref_id=e.id)
        e.list_secretary_reminded = True
        n += 1
    return n


# ---------------- צד התלמידה (056) ----------------

def student_results(db: Session, student_id: int) -> list[dict[str, Any]]:
    """נוכחות ותוצאה בכל מבחן – רק אחרי שהמרכזת אישרה את הרשימה, ובלי ציון (עסקי §6.2.4)."""
    rows = (db.query(AttendanceResult, Event).join(Event, Event.id == AttendanceResult.event_id)
            .join(ResultListApproval, ResultListApproval.event_id == Event.id)
            .filter(AttendanceResult.student_id == student_id, Event.list_status == ListStatus.approved)
            .order_by(Event.date.desc(), Event.id.desc()).all())
    out = []
    for r, e in rows:
        if r.outcome == AttStatus.not_entered:
            continue
        out.append({"event_id": e.id, "title": e.title, "date": e.date.isoformat(),
                    "subject": e.subject.name if e.subject else None,
                    "status": r.outcome.value, "result": STUDENT_LABEL[r.outcome]})
    return out


# ---------------- תבנית הייבוא (019) ----------------

def status_from_row(presence: str | None, result: str | None) -> tuple[AttStatus | None, str | None]:
    """(מצב, שגיאה). עברה / לא עברה = נכחה עם תוצאה; נעדרה בלי תוצאה; נכחה בלי תוצאה = "נכחה"."""
    p = (presence or "").strip()
    res = (result or "").strip()
    if p and p not in PRESENCE:
        return None, "נוכחות חייבת להיות: נכחה / נעדרה"
    if res and res not in RESULT:
        return None, "תוצאה חייבת להיות: עברה / לא עברה"
    if not p and not res:
        return None, "חסרים נוכחות ותוצאה (התלמידה נשארת \"טרם הוזן\")"
    if p == "נעדרה":
        if res:
            return None, "נעדרה, ובכל זאת יש תוצאה"
        return AttStatus.absent, None
    if res:
        return AttStatus(RESULT[res]), None
    return AttStatus.present, None


def _score(v: Any) -> tuple[float | None, str | None]:
    s = str(v or "").strip()
    if not s:
        return None, None
    try:
        return float(s), None
    except ValueError:
        return None, "ציון לא תקין"


@register
class AttendanceTemplate(Template):
    """נוכחות ותוצאות במבחן המקורי. context: {"event_id": ...}. זיהוי לפי ת"ז, רק מבין משתתפות המבחן;
    ת"ז שאינה משתתפת – לתור הטיפול הידני."""
    kind = "attendance"
    title = "נוכחות ותוצאות במבחן"
    columns = TEMPLATE_COLUMNS

    def classify(self, db, row, ctx):
        event = db.get(Event, ctx["event_id"])
        st = student_by_nid(db, row.get("ת\"ז"))
        if st is None:
            return "unknown", "ת\"ז לא קיימת במערכת"
        if st.id not in participant_ids(event):
            return "unknown", "התלמידה אינה משתתפת במבחן"
        status, err = status_from_row(row.get("נוכחות"), row.get("תוצאה"))
        if status is None:
            return "error", err
        score = None
        if app_settings.get("results.store_score", db) and status in (AttStatus.passed, AttStatus.failed):
            score, err = _score(row.get(SCORE_COLUMN))
            if err:
                return "error", err
        data = {"student_id": st.id, "status": status.value, "score": score, "name": st.full_name}
        cur = db.query(AttendanceResult).filter_by(event_id=event.id, student_id=st.id).first()
        if cur is not None and cur.outcome == AttStatus.postponed:
            data["warning"] = POSTPONED_WARNING  # F3: מוצג כאזהרה ולא נשמר
        return "ok", data

    def save(self, db, items, ctx, user):
        event = db.get(Event, ctx["event_id"])
        check_results_event(event)
        saved = 0
        for it in items:
            r = set_attendance(db, event, it["student_id"], AttStatus(it["status"]), user, "import",
                               it.get("score"), import_row_id=it.get("_row_id"))
            saved += r is not None
        if saved:
            mark_list_pending(db, event)
            notify_list_pending(db, event)
        results_for(db, event)
        return saved

    def sample(self, db, ctx):
        event = db.get(Event, ctx["event_id"]) if ctx.get("event_id") else None
        return template_rows(db, event) if event else []


def template_columns(db: Session) -> list[str]:
    return TEMPLATE_COLUMNS + ([SCORE_COLUMN] if app_settings.get("results.store_score", db) else [])


def template_rows(db: Session, event: Event) -> list[list]:
    """תבנית ריקה למבחן: שם ות"ז של כל משתתפת, ועמודות ריקות למילוי המורה."""
    extra = len(template_columns(db)) - 2
    sts = db.query(Student).filter(Student.id.in_(participant_ids(event))).all() if participant_ids(event) else []
    return sorted(([s.national_id, s.full_name] + [""] * extra for s in sts), key=lambda r: r[1])
