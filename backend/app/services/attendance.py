"""נוכחות ותוצאות של המבחן המקורי (מודול attendance, טכנולוגי §2.2, §4.5; עסקי §6.1.5, §6.2.4).

משימות 019 (ייבוא), 020 (מסך ותיקון ידני), 021 (תזכורת), 056 (צד התלמידה) – Issue #144.
U1 (#184, הצעת אפיון 18.12 §4): שני שלבים של המזכירה, בלי אישור רשימה של המרכזת (החלטות 620–629).

1. **נוכחות** (ביום המבחן): נכחה / נעדרה לכל משתתפת (ייבוא או ידני). list_status: none → pending.
   "נעדרה" נכנסת לתוקף מיד: AttendanceStatusCorrected, ומודול ההשלמות פותח חובה; התלמידה רואה
   "לא עשתה מבחן, יש להשלים". תיקון ל"נכחה" מבטל את החובה.
2. **רשימת מי שלא עברה** (enter_failed): רק ת"ז של מי שלא עברה. הן "לא עברה", וכל שאר מי שנכחו "עברה".
   list_status: pending → approved (= התוצאות סופיות), שורה ב-result_list_approvals (מי הזינה ומתי)
   ו-AttendanceListApproved (חובה לכל מי שלא עברה). התלמידות רואות "עברה בהצלחה" / "לא עברה".

- כל כתיבה לנוכחות ולתוצאה עוברת כאן (UML §11: "כל כתיבה דרך פונקציה אחת של המודול שבבעלותו"):
  set_attendance (ייבוא ותיקון ידני), enter_failed ו-mark_postponed (בקשת דחייה שאושרה).
- "נדחה באישור" לא משתנה בייבוא (ממצא F3): השורה מוצגת בתצוגה המקדימה כאזהרה ולא נשמרת.
- יצירת החובות היא של מודול ההשלמות, שמאזין לאירועים (ממצא F1); המודול הזה לא כותב לטבלאות שלו.
- התלמידה רואה תוצאה בלי ציון (student_results).
"""
from __future__ import annotations

import math
from typing import Any

from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session, selectinload

from ..clock import now, today
from ..models import (
    EXAM_TYPES, AttendanceResult, AttStatus, Event, EventStatus, ListStatus, ResultListApproval, ResultStatus, Student,
    User,
)
from ..security import bad
from . import app_settings, bus
from .groups import participant_ids
from .history import record
from .importer import Template, register, student_by_nid
from .notify import notify, secretaries
from .school_calendar import SchoolDays
from .util import ATT_LABEL, fmt_date

PRESENCE = {"נכחה": "present", "נעדרה": "absent"}
TEMPLATE_COLUMNS = ["ת\"ז", "שם", "נוכחות"]  # U1: הקובץ של המורה הוא רק נוכחות (החלטה 622)
# מה תלמידה רואה (הצעת אפיון 18.12 §4), בלי ציון
STUDENT_LABEL = {AttStatus.passed: "עברה בהצלחה", AttStatus.failed: "לא עברה",
                 AttStatus.absent: "לא עשתה מבחן, יש להשלים", AttStatus.present: "נכחה",
                 AttStatus.postponed: "נדחה באישור"}
# אילו מצבים אפשר להזין: לפני רשימת מי שלא עברה – רק נוכחות; אחריה – התוצאה הסופית (החלטה 621)
BEFORE_FINAL = (AttStatus.present, AttStatus.absent)
AFTER_FINAL = (AttStatus.passed, AttStatus.failed, AttStatus.absent)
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


def _create_missing(db: Session, event: Event, student_ids: list[int], actor: User | None = None) -> None:
    """שורות "טרם הוזן" חסרות, ב-INSERT ... ON CONFLICT DO NOTHING: שתי בקשות במקביל (שתי לשוניות, טעינה
    בזמן שמירת ייבוא) לא נופלות על uq_exam_results_event_student. השנייה ממתינה לראשונה ומדלגת (FIX64)."""
    if not student_ids:
        return
    db.flush()
    t = now()
    db.execute(insert(AttendanceResult.__table__).values([
        {"event_id": event.id, "student_id": sid, "status": ResultStatus.not_entered, "source": "manual",
         "created_at": t, "updated_at": t, "created_by_id": actor.id if actor else None}
        for sid in student_ids
    ]).on_conflict_do_nothing(index_elements=["event_id", "student_id"]))


def results_for(db: Session, event: Event) -> list[AttendanceResult]:
    """שורה לכל משתתפת (groups.participant_ids). מי שאין לה שורה – נוצרת "טרם הוזן"."""
    # התלמידות נטענות יחד עם השורות, גם לשורות שנוצרו עכשיו – לא שאילתה לכל משתתפת (FIX77, החלטה 1490)
    pids = sorted(participant_ids(event))
    rows = {r.student_id: r for r in db.query(AttendanceResult).filter_by(event_id=event.id)
            .options(selectinload(AttendanceResult.student)).all()}
    missing = [sid for sid in pids if sid not in rows]
    if missing:
        _create_missing(db, event, missing)
        rows.update({r.student_id: r for r in db.query(AttendanceResult).filter(
            AttendanceResult.event_id == event.id, AttendanceResult.student_id.in_(missing))
            .options(selectinload(AttendanceResult.student))})
    return [rows[sid] for sid in pids]


def list_counts(db: Session, event: Event) -> dict[str, int]:
    c = {s.value: 0 for s in AttStatus}
    for r in results_for(db, event):
        c[r.outcome.value] += 1
    return c


def all_postponed(db: Session, events: list[Event]) -> set[int]:
    """מזהי המבחנים שכל המשתתפות בהם "נדחה באישור": אין להן מה להזין, ולכן הם לא מחכים לנוכחות
    (הצעת האפיון §5, FIX34, החלטה 1041). מבחן בלי משתתפות לא נכלל. כשדחייה מתבטלת (`clear_postponed`)
    השורה חוזרת ל"טרם הוזן", והמבחן חוזר להמתין לנוכחות בלי שום שינוי במבחן עצמו."""
    if not events:
        return set()
    postponed: dict[int, set[int]] = {}
    for eid, sid in (db.query(AttendanceResult.event_id, AttendanceResult.student_id)
                     .filter(AttendanceResult.event_id.in_([e.id for e in events]),
                             AttendanceResult.status == ResultStatus.postponed_approved)):
        postponed.setdefault(eid, set()).add(sid)
    out = set()
    for e in events:
        pids = participant_ids(e)
        if pids and pids <= postponed.get(e.id, set()):
            out.add(e.id)
    return out


def approver_for_list(db: Session, event: Event) -> User | None:
    """מי מאשרת את הרשימה: מרכזת המקצוע, ובלי מקצוע – בעלת האירוע (החלטה 3)."""
    if event.subject and event.subject.coordinator_id:
        return db.get(User, event.subject.coordinator_id)
    return event.owner


def approval_of(db: Session, event: Event) -> ResultListApproval | None:
    return db.get(ResultListApproval, event.id)


def is_final(event: Event) -> bool:
    """הוזנה רשימת מי שלא עברה – התוצאות סופיות (U1). list_status "approved" נשאר שם הערך במסד."""
    return event.list_status == ListStatus.approved


def stage_of(event: Event) -> str:
    """attendance – עוד לא הוזנה נוכחות; failed – הוזנה נוכחות, ממתינים לרשימת מי שלא עברה; done – סופי."""
    return {ListStatus.none: "attendance", ListStatus.pending: "failed", ListStatus.approved: "done"}[event.list_status]


def row_view(r: AttendanceResult) -> dict[str, Any]:
    return {"id": r.id, "student_id": r.student_id, "name": r.student.full_name,
            "national_id": r.student.national_id, "status": r.outcome.value,
            "status_label": ATT_LABEL[r.outcome.value], "source": r.source,
            "score": r.score, "updated_at": r.updated_at.isoformat() if r.updated_at else None}


def results_view(db: Session, event: Event, user: User, status: AttStatus | None = None) -> dict[str, Any]:
    """המסך: השלב (stage), המונים, ושורה לכל משתתפת. status – סינון (למשל "טרם הוזן")."""
    res = results_for(db, event)
    counts = {s.value: 0 for s in AttStatus}
    for r in res:
        counts[r.outcome.value] += 1
    appr = approval_of(db, event)
    rows = [row_view(r) for r in sorted(res, key=lambda r: r.student.full_name)
            if status is None or r.outcome == status]
    return {
        "event_id": event.id, "list_status": event.list_status.value, "stage": stage_of(event),
        # אפשר להזין את רשימת מי שלא עברה כשכל המשתתפות סומנו נכחה / נעדרה / נדחה באישור
        "can_enter_failed": event.list_status == ListStatus.pending and counts["not_entered"] == 0,
        "allowed_statuses": [s.value for s in (AFTER_FINAL if is_final(event) else BEFORE_FINAL)],
        "approved_by": appr.approved_by.full_name if appr else None,
        "approved_at": appr.approved_at.isoformat() if appr else None,
        "store_score": bool(app_settings.get("results.store_score", db)),
        "counts": counts, "rows": rows,
    }


# ---------------- כתיבה ----------------

def _row(db: Session, event: Event, student_id: int, actor: User | None) -> AttendanceResult:
    r = db.query(AttendanceResult).filter_by(event_id=event.id, student_id=student_id).first()
    if r is None:
        _create_missing(db, event, [student_id], actor)  # במקביל לבקשה אחרת – בלי הפרת ייחודיות (FIX64)
        r = db.query(AttendanceResult).filter_by(event_id=event.id, student_id=student_id).one()
    return r


def _apply(db: Session, event: Event, r: AttendanceResult, status: AttStatus, actor: User | None, source: str,
           score: float | None, import_row_id: int | None, reason: str | None, action: str,
           publish: bool, keep_score: bool = False) -> None:
    """keep_score – הציון לא נשלח (תיקון סטטוס בלבד): הציון הקיים נשאר (FIX37, החלטה 1070)."""
    old = r.outcome
    old_score = r.score
    store = bool(app_settings.get("results.store_score", db))
    if not store:
        score = None  # ⏳ שאלה 11: ציון נשמר רק אם הוגדר
    elif keep_score:
        score = old_score
    elif score is not None and (not math.isfinite(score) or score < 0):
        bad("ציון חייב להיות מספר, 0 ומעלה")
    r.set_outcome(status)
    if status in (AttStatus.passed, AttStatus.failed):
        r.score = score
    elif status != old:
        r.score = None
    r.source = source
    r.import_row_id = import_row_id if source == "import" else r.import_row_id
    r.updated_at = now()
    r.updated_by_id = actor.id if actor else None
    score_changed = store and r.score != old_score
    if old != status or score_changed:
        name = r.student.full_name if r.student else None
        o = {"student_id": r.student_id, "student": name, "status": ATT_LABEL[old.value]}
        n = {"student_id": r.student_id, "student": name, "status": ATT_LABEL[status.value]}
        if store:
            o["score"], n["score"] = old_score, r.score
        record(db, "event", event.id, action, actor=actor, reason=reason, old=o, new=n)
    if old != status and publish:
        # U1: הנוכחות בתוקף מיד – "נעדרה" פותחת חובה, ותיקון ל"נכחה" מבטל אותה (מודול ההשלמות מאזין)
        bus.publish(db, bus.AttendanceStatusCorrected(event=event, result=r, old_status=old, actor=actor))


def set_attendance(db: Session, event: Event, student_id: int, status: AttStatus, actor: User, source: str,
                   score: float | None = None, import_row_id: int | None = None,
                   reason: str | None = None, keep_score: bool = False) -> AttendanceResult | None:
    """נוכחות של תלמידה אחת (ייבוא או ידני), ואחרי שהתוצאות סופיות – תיקון התוצאה. מחזירה None אם השורה
    לא שונתה בגלל דחייה מאושרת בייבוא (F3). כל שינוי נרשם בהיסטוריה ונשלח למודול ההשלמות מיד.
    keep_score – הציון לא נשלח, והציון הקיים נשאר (החלטה 1070)."""
    status = AttStatus(status)
    if status == AttStatus.postponed:
        bad("\"נדחה באישור\" נקבע רק מבקשת דחייה")
    r = _row(db, event, student_id, actor)
    if r.outcome == AttStatus.postponed:
        if source == "import":
            return None  # ממצא F3: ייבוא לא משנה "נדחה באישור"
        bad("לתלמידה יש דחייה מאושרת במבחן הזה")
    if is_final(event):
        if status not in AFTER_FINAL:
            bad("התוצאות כבר הוזנו. אפשר לתקן ל: עברה / לא עברה / נעדרה")
    elif status not in BEFORE_FINAL:
        bad("קודם מזינים נוכחות (נכחה / נעדרה). מי שלא עברה מוזנת ברשימת מי שלא עברה")
    action = ("תיקון נוכחות/תוצאה" if source == "manual" else "ייבוא נוכחות") if not is_final(event) else "תיקון תוצאה"
    _apply(db, event, r, status, actor, source, score, import_row_id, reason, action, publish=True,
           keep_score=keep_score)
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


def clear_postponed(db: Session, event: Event, student_id: int, actor: User | None) -> AttendanceResult | None:
    """הדחייה המאושרת בוטלה (המבחן זז): "נדחה באישור" חוזר ל"טרם הוזן", כדי שאפשר יהיה להזין נוכחות.
    שורה שכבר אינה "נדחה באישור" לא משתנה."""
    r = db.query(AttendanceResult).filter_by(event_id=event.id, student_id=student_id).first()
    if r is None or r.outcome != AttStatus.postponed:
        return r
    r.set_outcome(AttStatus.not_entered)
    r.score = None
    r.source = "manual"
    r.updated_at = now()
    r.updated_by_id = actor.id if actor else None
    db.flush()
    record(db, "event", event.id, "הדחייה המאושרת בוטלה, הנוכחות חזרה ל'טרם הוזן'", actor=actor,
           old={"student_id": student_id, "status": ATT_LABEL[AttStatus.postponed.value]},
           new={"student_id": student_id, "status": ATT_LABEL[AttStatus.not_entered.value]})
    return r


@bus.subscribe(bus.PostponementCancelled)
def on_postponement_cancelled(db: Session, ev: bus.PostponementCancelled) -> None:
    clear_postponed(db, ev.request.event, ev.request.student_id, ev.actor)


def mark_list_pending(db: Session, event: Event) -> None:
    """אחרי הזנת נוכחות: ממתינים לרשימת מי שלא עברה (אם התוצאות עוד לא סופיות)."""
    if event.list_status == ListStatus.none:
        event.list_status = ListStatus.pending
        event.list_pending_since = today()
        event.list_secretary_reminded = False


def students_by_national_ids(db: Session, event: Event, national_ids: list[str]) -> tuple[list[Student], list[str]]:
    """(משתתפות שזוהו, ת"ז שלא זוהו). זיהוי לפי ת"ז בלבד, רק מבין משתתפות המבחן (ייתכנו שמות זהים)."""
    parts = participant_ids(event)
    found: dict[int, Student] = {}
    unknown = []
    for raw in national_ids:
        if not str(raw or "").strip():
            continue
        st = student_by_nid(db, raw)
        if st is None or st.id not in parts:
            unknown.append(str(raw).strip())
        else:
            found[st.id] = st
    return list(found.values()), unknown


def enter_failed(db: Session, event: Event, failed_ids: set[int], actor: User) -> dict[str, int]:
    """שלב 2 (U1): מי שברשימה – "לא עברה", כל שאר מי שנכחו – "עברה". אחרי זה התוצאות סופיות.
    רשימה ריקה = כולן עברו. נשמר ב-result_list_approvals (מי הזינה) ונשלח AttendanceListApproved.
    FIX64: קודם נועלים את שורת המבחן ורק אז בודקים, כדי שהזנה שנייה במקביל (לחיצה כפולה, שתי מזכירות)
    תמתין לראשונה ותקבל 400 ולא הפרת ייחודיות ב-result_list_approvals."""
    db.flush()
    db.refresh(event, with_for_update=True)
    if is_final(event) or approval_of(db, event) is not None:
        bad("רשימת מי שלא עברה כבר הוזנה. תיקון – בשורה של התלמידה")
    if event.list_status != ListStatus.pending:
        bad("קודם מזינים נוכחות")
    res = results_for(db, event)
    by_sid = {r.student_id: r for r in res}
    missing = [r.student.full_name for r in res if r.outcome == AttStatus.not_entered]
    if missing:
        bad(("עוד לא הוזנה נוכחות לתלמידה אחת. קודם משלימות את הנוכחות" if len(missing) == 1
             else f"עוד לא הוזנה נוכחות ל-{len(missing)} תלמידות. קודם משלימות את הנוכחות"))
    not_present = sorted(by_sid[s].student.full_name for s in failed_ids
                         if s in by_sid and by_sid[s].outcome != AttStatus.present)
    if not_present:
        bad("ברשימה יש מי שלא נכחה במבחן: " + ", ".join(not_present))
    for r in res:
        if r.outcome != AttStatus.present:
            continue
        status = AttStatus.failed if r.student_id in failed_ids else AttStatus.passed
        # בלי AttendanceStatusCorrected לכל שורה: החובות של מי שלא עברה נפתחות מ-AttendanceListApproved
        _apply(db, event, r, status, actor, "manual", None, None, None, "רשימת מי שלא עברה", publish=False)
    counts = {s.value: 0 for s in AttStatus}
    for r in res:
        counts[r.outcome.value] += 1
    event.list_status = ListStatus.approved
    db.add(ResultListApproval(event_id=event.id, approved_by_id=actor.id, approved_at=now(),
                              absent_count=counts["absent"], failed_count=counts["failed"]))
    db.flush()
    record(db, "event", event.id, "הוזנה רשימת מי שלא עברה", actor=actor,
           new={"absent": counts["absent"], "failed": counts["failed"], "passed": counts["passed"]})
    bus.publish(db, bus.AttendanceListApproved(event=event, results=res, actor=actor))
    return counts


# ---------------- תזכורת למזכירות (021, משימה attendance.unapproved_lists) ----------------

def remind_unapproved_lists(db: Session) -> int:
    """נוכחות שהוזנה לפני attendance.list_reminder_school_days ימי לימודים, ועוד אין רשימת מי שלא עברה ←
    התראה לכל המזכירות, פעם אחת למבחן. רק ביום לימודים. בלי commit – תשתית המשימות עושה commit (החלטה 205)."""
    sd = SchoolDays(db)
    if not sd.is_school_day(today()):
        return 0
    days = app_settings.get("attendance.list_reminder_school_days", db)
    n = 0
    # FIX64: רק מבחן שפורסם ושכבר התקיים (מבחן שבוטל או הוזז לעתיד לא ממתין לרשימה)
    for e in db.query(Event).filter(Event.list_status == ListStatus.pending,
                                    Event.list_secretary_reminded.is_(False),
                                    Event.status == EventStatus.published, Event.date <= today()).all():
        if e.list_pending_since is None or sd.add(e.list_pending_since, days) > today():
            continue
        owner = approver_for_list(db, e)
        for s in secretaries(db):
            notify(db, s, "list_not_approved", f"עוד לא הוזנה רשימת מי שלא עברה ({days} ימי לימודים): {e.title}",
                   body=f"{fmt_date(e.date)} · מרכזת: {owner.full_name if owner else '-'}",
                   link=f"/events/{e.id}?tab=attendance", group_key=f"list-not-approved-{e.id}",
                   ref_type="event", ref_id=e.id)
        e.list_secretary_reminded = True
        n += 1
    return n


# ---------------- צד התלמידה (056, U1) ----------------

def student_results(db: Session, student_id: int) -> list[dict[str, Any]]:
    """"לא עשתה מבחן" – מיד כשהוזנה נוכחות. "עברה בהצלחה" / "לא עברה" – כשהוזנה רשימת מי שלא עברה.
    "נכחה" לפני כן לא מוצג (עוד לא ידוע אם עברה). בלי ציון. locked – עברה: המבחן נעול, בלי פעולות."""
    rows = (db.query(AttendanceResult, Event).join(Event, Event.id == AttendanceResult.event_id)
            .filter(AttendanceResult.student_id == student_id, Event.list_status != ListStatus.none)
            .order_by(Event.date.desc(), Event.id.desc()).all())
    out = []
    for r, e in rows:
        st = r.outcome
        if st in (AttStatus.not_entered, AttStatus.present):
            continue
        if st in (AttStatus.passed, AttStatus.failed) and not is_final(e):
            continue
        out.append({"event_id": e.id, "title": e.title, "date": e.date.isoformat(),
                    "subject": e.subject.name if e.subject else None,
                    "status": st.value, "result": STUDENT_LABEL[st], "locked": st == AttStatus.passed})
    return out


# ---------------- תבנית הייבוא (019) ----------------

def status_from_row(presence: str | None) -> tuple[AttStatus | None, str | None]:
    """(מצב, שגיאה). הקובץ הוא רק נוכחות: נכחה / נעדרה (U1)."""
    p = (presence or "").strip()
    if not p:
        return None, "חסרה נוכחות (התלמידה נשארת \"טרם הוזן\")"
    if p not in PRESENCE:
        return None, "נוכחות חייבת להיות: נכחה / נעדרה"
    return AttStatus(PRESENCE[p]), None


@register
class AttendanceTemplate(Template):
    """נוכחות במבחן המקורי. context: {"event_id": ...}. זיהוי לפי ת"ז, רק מבין משתתפות המבחן;
    ת"ז שאינה משתתפת – לתור הטיפול הידני."""
    kind = "attendance"
    title = "נוכחות במבחן"
    columns = TEMPLATE_COLUMNS

    def classify(self, db, row, ctx):
        event = db.get(Event, ctx["event_id"])
        st = student_by_nid(db, row.get("ת\"ז"))
        if st is None:
            return "unknown", "ת\"ז לא קיימת במערכת"
        if st.id not in participant_ids(event):
            return "unknown", "התלמידה אינה משתתפת במבחן"
        status, err = status_from_row(row.get("נוכחות"))
        if status is None:
            return "error", err
        data = {"student_id": st.id, "status": status.value, "score": None, "name": st.full_name}
        cur = db.query(AttendanceResult).filter_by(event_id=event.id, student_id=st.id).first()
        if cur is not None and cur.outcome == AttStatus.postponed:
            data["warning"] = POSTPONED_WARNING  # F3: מוצג כאזהרה ולא נשמר
        return "ok", data

    def save(self, db, items, ctx, user):
        event = db.get(Event, ctx["event_id"])
        check_results_event(event)
        check_attendance_stage(event)
        saved = 0
        for it in items:
            r = set_attendance(db, event, it["student_id"], AttStatus(it["status"]), user, "import",
                               import_row_id=it.get("_row_id"))
            saved += r is not None
        if saved:
            mark_list_pending(db, event)
        results_for(db, event)
        return saved

    def sample(self, db, ctx):
        event = db.get(Event, ctx["event_id"]) if ctx.get("event_id") else None
        return template_rows(db, event) if event else []


def check_attendance_stage(event: Event) -> None:
    """ייבוא קובץ הנוכחות – רק לפני שהוזנה רשימת מי שלא עברה (אחר כך: תיקון בשורה)."""
    if is_final(event):
        bad("התוצאות כבר הוזנו. תיקון נוכחות – בשורה של התלמידה")


def template_columns(db: Session) -> list[str]:
    return list(TEMPLATE_COLUMNS)


def template_rows(db: Session, event: Event) -> list[list]:
    """תבנית ריקה למבחן: שם ות"ז של כל משתתפת, ועמודת נוכחות ריקה למילוי."""
    extra = len(template_columns(db)) - 2
    sts = db.query(Student).filter(Student.id.in_(participant_ids(event))).all() if participant_ids(event) else []
    return sorted(([s.national_id, s.full_name] + [""] * extra for s in sts), key=lambda r: r[1])
