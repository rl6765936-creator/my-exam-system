"""שינויים במבחן שפורסם: מה קורה מסביב (Issue #163, C1; משימות 082–085).

הליבה של השינויים (`apply_date_change`, `cancel_event`, `change_list`) נמצאת ב-`services/events.py`, ובקשות
האישור ב-`services/approvals.py` (E4). כאן נמצא מה שהשינוי גורר אצל מודולים אחרים, כמאזינים ל-`bus` (אפיון
טכנולוגי §2.3: מודול לא כותב לטבלאות של מודול אחר ישירות מהליבה):

- `EventDateChanged`: בקשות דחייה ממתינות של תלמידות מתבטלות; חובת "דחייה מאושרת" של המבחן מתבטלת (F7);
  תלמידה שמשובצת להשלמה ביום שאליו המבחן זז עוברת ליום השלמה אחר, עם צינתוק; מבחן חיצוני שהגוף החיצוני
  הזיז – המרכזת של מבחן אחר באותו יום מקבלת הודעה שצריך להעביר אותו (הצעת האפיון 18.12 §6.1).
- `EventCancelled`: אותו ביטול של בקשות דחייה וחובות "דחייה מאושרת".
- `EventPublished` / `EventDateChanged` של טיול או מחנה: מרכזות של מבחנים שנפגעים מקבלות התראה, בלי הזזה
  אוטומטית. כל מקרה לגופו (החלטה 20.12, #183 פרק ט; החלטה 765).

רישום השינויים בהיסטוריה ובטבלת `event_changes` נעשה ב-`services/event_edit.record_change` (E6, החלטה 766).
"""
from __future__ import annotations

from datetime import date

from sqlalchemy.orm import Session

from ..models import (
    EXAM_TYPES, Debt, DebtReason, DebtStatus, Event, EventStatus, EventType, MakeupRequest, MakeupSlot, MRStatus,
    OPEN_DEBT, PostponeRequest, PostponeStatus, User,
)
from . import app_settings, bus
from . import clash as engine
from .groups import participant_ids
from .history import record
from .notify import mark_handled, notify
from .school_calendar import SchoolDays
from .util import fmt_date, fmt_time, plural_he


# ---------------- בקשות של תלמידות על מבחן שזז או בוטל ----------------

def drop_student_requests(db: Session, event: Event, actor: User | None, what: str,
                          student_ids: set[int] | None = None, reset_approved: bool = False) -> dict:
    """בקשת דחייה ממתינה מתבטלת; חובה בעילה "דחייה מאושרת" של המבחן הזה מתבטלת ביחד עם הבקשה שלה (F7).
    `reset_approved` – בהזזת תאריך ובהוצאה מהרשימה: גם הבקשה שאושרה מתבטלת, ו"נדחה באישור" מתאפס (FIX16,
    החלטות 950, 1500). בביטול המבחן לא: אין מועד שבו התלמידה תיבחן.
    `what` – "המבחן הוזז ל-…", "המבחן בוטל" או "הוצאת מהרשימה"; `student_ids` – רק התלמידות האלה (הוצאה מהרשימה). התלמידה מקבלת הודעה, והיא יכולה להגיש בקשה חדשה."""
    from . import makeup  # ייבוא מאוחר: makeup מייבא את events

    out = {"postpone": 0, "duties": 0, "approved_postpone": 0}
    cancelled_duty: set[int] = set()  # תלמידות שהחובה שלהן בעילה "דחייה מאושרת" בוטלה עכשיו
    pq = db.query(PostponeRequest).filter_by(event_id=event.id, status=PostponeStatus.pending)
    if student_ids is not None:
        pq = pq.filter(PostponeRequest.student_id.in_(student_ids))
    for p in pq.all():
        p.status = PostponeStatus.cancelled
        out["postpone"] += 1
        record(db, "postpone", p.id, f"הבקשה בוטלה: {what}", actor=actor, new={"status": p.status})
        # הטיפול בבקשה הסתיים: ההתראה למרכזת לא נשארת "דורש טיפול" (החלטות 144, 1000)
        mark_handled(db, "postpone", p.id, actor, kind="postpone_new")
        notify(db, p.student, "postpone_cancelled", f"בקשת הדחייה שלך ב{event.title} בוטלה",
               body=f"{what}. אפשר להגיש בקשה חדשה אם צריך", link=f"/me?event={event.id}" if event.status == EventStatus.published else "/me",
               ref_type="event", ref_id=event.id)
    if app_settings.get("changes.cancel_approved_postponement_duties", db):
        dq = db.query(Debt).filter(Debt.event_id == event.id, Debt.reason == DebtReason.postponement_approved,
                                   Debt.status.in_(OPEN_DEBT))
        if student_ids is not None:
            dq = dq.filter(Debt.student_id.in_(student_ids))
        for d in dq.all():
            makeup.cancel_debt(db, d, actor, what)  # התלמידה והמרכזת מקבלות הודעה
            cancelled_duty.add(d.student_id)
            out["duties"] += 1
    if reset_approved:
        out["approved_postpone"] = _cancel_approved_postponements(db, event, actor, what, student_ids, cancelled_duty)
    return out


def _cancel_approved_postponements(db: Session, event: Event, actor: User | None, what: str,
                                   student_ids: set[int] | None, cancelled_duty: set[int]) -> int:
    """בהזזת תאריך ובהוצאה מהרשימה (`student_ids`): בקשת דחייה שאושרה מתבטלת יחד עם החובה שלה (החלטות 950, 1500,
    שאלה ט95). אחרת "נדחה באישור" נשאר, ובמועד החדש (או אחרי החזרה לרשימה) אי אפשר להזין לתלמידה נוכחות ואי
    אפשר להגיש בקשה חדשה.
    רק כשהחובה אכן בוטלה (ההגדרה `changes.cancel_approved_postponement_duties`): בלי ההגדרה, או כשהחובה כבר
    נסגרה (למשל עברה את ההשלמה), הדחייה נשארת כמו שהיא. "נדחה באישור" מתאפס במודול הנוכחות (`PostponementCancelled`).
    `cancelled_duty` – תלמידות שהחובה שלהן בוטלה עכשיו. גם בלי בקשת דחייה (תלמידה שעברה להשלמה של מבחן קודש
    בשרשרת החלפות, החלטה 834), "נדחה באישור" שלה חוזר ל"טרם הוזן" (FIX34, החלטה 1040)."""
    from . import attendance
    if not app_settings.get("changes.cancel_approved_postponement_duties", db):
        return 0
    aq = db.query(PostponeRequest).filter_by(event_id=event.id, status=PostponeStatus.approved)
    if student_ids is not None:
        aq = aq.filter(PostponeRequest.student_id.in_(student_ids))
    n = 0
    for p in aq.all():
        if db.query(Debt).filter(Debt.event_id == event.id, Debt.student_id == p.student_id,
                                 Debt.reason == DebtReason.postponement_approved,
                                 Debt.status != DebtStatus.cancelled).first():
            continue  # החובה עוד פתוחה או כבר נסגרה: לא נוגעים בדחייה
        p.status = PostponeStatus.cancelled
        n += 1
        record(db, "postpone", p.id, f"הדחייה המאושרת בוטלה: {what}", actor=actor, new={"status": p.status})
        bus.publish(db, bus.PostponementCancelled(request=p, actor=actor))
        if student_ids is not None:  # הוצאה מהרשימה: המבחן כבר לא בלוח שלה
            body, link = f"{what}. אם תוחזרי לרשימה, תיבחני כרגיל", "/me/requests"
        else:
            body = f"{what}. במועד החדש את נבחנת כרגיל. אם צריך, אפשר להגיש בקשת דחייה חדשה"
            link = f"/me?event={event.id}"
        notify(db, p.student, "postpone_cancelled", f"הדחייה שאושרה לך ב{event.title} בוטלה", body=body,
               link=link, ref_type="event", ref_id=event.id)
    # מי שהייתה לה בקשה כבר אופסה דרך המאזין; לשאר – אותו איפוס ישירות (שורה שאינה "נדחה באישור" לא משתנה)
    for sid in sorted(cancelled_duty):
        attendance.clear_postponed(db, event, sid, actor)
    return n


def count_student_requests(db: Session, event: Event) -> dict:
    """לתצוגת ההשפעה: כמה בקשות דחייה ממתינות וכמה חובות "דחייה מאושרת" יתבטלו."""
    pend = db.query(PostponeRequest).filter_by(event_id=event.id, status=PostponeStatus.pending).count()
    duties = 0
    if app_settings.get("changes.cancel_approved_postponement_duties", db):
        duties = db.query(Debt).filter(Debt.event_id == event.id, Debt.reason == DebtReason.postponement_approved,
                                       Debt.status.in_(OPEN_DEBT)).count()
    return {"postpone_requests": pend, "approved_postponement_duties": duties}


# ---------------- תלמידה שמשובצת להשלמה ביום שאליו המבחן זז ----------------

# משובצת, או ממתינה לאישור המרכזת עם יום שנבחר (מאז M4 אין שלבים נוספים)
_ON_SLOT = (MRStatus.placed, MRStatus.awaiting_eligibility, MRStatus.approved_unpaid)


def _other_slot(db: Session, mr: MakeupRequest, avoid: date) -> MakeupSlot | None:
    """יום השלמה אחר לאותה בקשה: מועד פתוח שמתאים לחובה, לא ביום `avoid`, ושאינו מלא לתלמידה (makeups.max_per_day).
    מעדיפה את הקרוב ביותר אחרי המועד הקודם, ואם אין – את הקרוב לפניו."""
    from . import makeup

    old = mr.slot.date if mr.slot else avoid
    options = [s for s in makeup.slots_for(db, mr.debt)
               if s.date != avoid and s.id != mr.slot_id
               and not makeup.day_is_full(db, mr.debt.student_id, s.date, exclude_mr=mr.id)]
    after = sorted((s for s in options if s.date >= old), key=lambda s: (s.date, s.time))
    before = sorted((s for s in options if s.date < old), key=lambda s: (s.date, s.time), reverse=True)
    ordered = after or before
    return ordered[0] if ordered else None


def makeups_on_day_of(db: Session, event: Event, d: date) -> list[MakeupRequest]:
    """השלמות של תלמידות המבחן (של מבחנים אחרים) שמשובצות ליום d."""
    ids = participant_ids(event)
    if not ids:
        return []
    return (db.query(MakeupRequest).join(Debt, Debt.id == MakeupRequest.debt_id)
            .join(MakeupSlot, MakeupSlot.id == MakeupRequest.slot_id)
            .filter(Debt.student_id.in_(ids), Debt.event_id != event.id, MakeupSlot.date == d,
                    MakeupRequest.status.in_(_ON_SLOT)).all())


def move_makeups_off_day(db: Session, event: Event, new_date: date, actor: User | None) -> list[MakeupRequest]:
    """מבחן זז ליום שבו תלמידה שלו כבר משובצת להשלמה (של מבחן אחר): היא עוברת אוטומטית ליום השלמה אחר, עם
    הודעה וצינתוק. אין יום מתאים – השיבוץ מתבטל והיא חוזרת לבחור יום. היא יכולה לבחור גם את יום המבחן."""
    from . import makeup

    if not app_settings.get("changes.auto_move_makeup", db):
        return []
    rows = makeups_on_day_of(db, event, new_date)
    for mr in rows:
        student, exam = mr.debt.student, mr.debt.event
        alt = _other_slot(db, mr, new_date)
        placed = mr.status == MRStatus.placed
        makeup.cancel_calls_for(db, mr)
        if alt is not None:
            mr.slot_id = alt.id
            db.flush()
            db.refresh(mr, ["slot"])
            if placed:
                makeup.schedule_call(db, mr)
            record(db, "makeup_request", mr.id, "הועברה ליום השלמה אחר (מבחן הוזז ליום ההשלמה)", actor=actor,
                   new={"slot_id": alt.id, "date": alt.date})
            notify(db, student, "makeup_auto_moved", f"יום ההשלמה שלך ב{exam.title} הוחלף",
                   body=f"{event.title} הוזז ל-{fmt_date(new_date)}, יום ההשלמה שלך. עברת ל-{fmt_date(alt.date)} "
                        f"בשעה {fmt_time(alt.time)}. אפשר לבחור יום אחר",
                   link="/me/makeups", channels=("in_app", "call"), action_label="לבחירת יום אחר",
                   ref_type="event", ref_id=event.id)
        else:
            if mr.status in (MRStatus.placed, MRStatus.approved_unpaid):
                makeup.set_mr_status(db, mr, MRStatus.awaiting_session_choice, actor, "המבחן הוזז ליום ההשלמה")
                mr.payment_due_at = None
            mr.slot_id = None
            mr.placement_approved_by_id = None
            mr.placement_approved_at = None
            record(db, "makeup_request", mr.id, "היום הוסר: מבחן הוזז ליום ההשלמה", actor=actor)
            notify(db, student, "makeup_auto_moved", f"יום ההשלמה שלך ב{exam.title} בוטל",
                   body=f"{event.title} הוזז ל-{fmt_date(new_date)}, יום ההשלמה שלך, ואין יום השלמה אחר שמתאים. "
                        "אפשר לבחור יום",
                   link="/me/makeups", channels=("in_app", "call"), action_label="לבחירת יום",
                   ref_type="event", ref_id=event.id)
    return rows


# ---------------- התראות למרכזות ----------------

def alert_clashing_owners(db: Session, event: Event, *, kind: str, title: str, body: str, subkinds: set[str] | None = None,
                          email: bool = False, on_date: date | None = None) -> list[Event]:
    """התראה (עם "דורש טיפול") לבעלת כל מבחן אחר שהאירוע, בתאריכו הנוכחי, מתנגש איתו או נופל עליו. לא מזיזה כלום:
    המרכזות מחליטות מה זז, בתהליך הרגיל של שינוי תאריך. on_date: בודקים כאילו האירוע ביום הזה (למשל היום שאחרי
    הטיול, FIX54); {date} בגוף ההודעה נשאר התאריך של האירוע עצמו."""
    from .events import event_link

    seen: dict[int, tuple[Event, int]] = {}
    for f in engine.check(db, engine.ProposedEvent.from_event(event, on_date=on_date)):
        if f.event_id is None or EventType(f.type) not in EXAM_TYPES:
            continue
        if subkinds is not None and f.subkind not in subkinds:
            continue
        other = db.get(Event, f.event_id)
        if other is None or other.status not in (EventStatus.published, EventStatus.pending_approval):
            continue
        seen[other.id] = (other, len(f.student_ids))
    for other, n in seen.values():
        notify(db, other.owner, kind, title.format(other=other.title, event=event.title),
               body=body.format(other=other.title, event=event.title, date=fmt_date(event.date), n=n,
                                  students=plural_he(n, "תלמידה אחת משותפת", "תלמידות משותפות"),
                                  and_students=("ו" if n == 1 else "ו-") + plural_he(n, "תלמידה אחת משותפת", "תלמידות משותפות")),
               link=f"{event_link(other)}?change=1", channels=("in_app", "email") if email else ("in_app",),
               needs_action=True, action_label="לשינוי תאריך", ref_type="event", ref_id=other.id,
               group_key=f"{kind}-{other.id}-{event.id}")
    return [o for o, _ in seen.values()]


def _alert_external_move(db: Session, event: Event) -> None:
    alert_clashing_owners(
        db, event, kind="external_moved_clash", email=True, subkinds={"same_day"},
        title="מבחן חיצוני הוזז ליום של {other}",
        body="{event} הוזז על ידי הגוף החיצוני ל-{date}, {and_students} עם {other}. צריך להעביר את {other}")


def _alert_late_trip(db: Session, event: Event) -> None:
    if event.type != EventType.trip or event.status != EventStatus.published:
        return
    if not app_settings.get("changes.late_trip_alert", db):
        return
    alert_clashing_owners(
        db, event, kind="trip_late_set", subkinds={"load_event"},
        title="נקבע טיול או מחנה ביום של {other}",
        body="{event} נקבע ל-{date}, {and_students} עם {other}. לא זז כלום אוטומטית: להחליט אם להעביר")
    # גם מבחנים בימי הלימודים שאחרי הטיול (תשובות המרכזות 20.12, ט74; changes.late_trip_alert_days_after)
    sd = SchoolDays(db)
    for k in range(1, app_settings.get("changes.late_trip_alert_days_after", db) + 1):
        when = "ביום שאחריו" if k == 1 else f"{k} ימי לימודים אחריו"
        alert_clashing_owners(
            db, event, kind="trip_late_set", subkinds={"load_event"}, on_date=sd.add(event.date, k),
            title="נקבע טיול או מחנה לפני {other}",
            body="{event} נקבע ל-{date}, ו-{other} " + when + ", עם {students}. "
                 "לא זז כלום אוטומטית: להחליט אם להעביר")


# ---------------- מאזינים ----------------

@bus.subscribe(bus.EventDateChanged)
def on_date_changed(db: Session, ev: bus.EventDateChanged) -> None:
    e = ev.event
    drop_student_requests(db, e, ev.actor, f"המבחן הוזז ל-{fmt_date(ev.new_date)}", reset_approved=True)
    if e.type in EXAM_TYPES:
        move_makeups_off_day(db, e, ev.new_date, ev.actor)
    if e.type == EventType.external_exam:
        _alert_external_move(db, e)
    _alert_late_trip(db, e)


@bus.subscribe(bus.EventCancelled)
def on_cancelled(db: Session, ev: bus.EventCancelled) -> None:
    drop_student_requests(db, ev.event, ev.actor, "המבחן בוטל")


@bus.subscribe(bus.EventPublished)
def on_published(db: Session, ev: bus.EventPublished) -> None:
    _alert_late_trip(db, ev.event)


# התראות "דורש טיפול" על מבחן שצריך להזיז בגלל אירוע אחר: המבחן זז או בוטל, והטיפול הסתיים (החלטות 144, 1031)
CLASH_ALERT_KINDS = ("external_moved_clash", "trip_late_set")


def _close_clash_alerts(db: Session, event: Event, actor: User | None) -> None:
    for kind in CLASH_ALERT_KINDS:
        mark_handled(db, "event", event.id, actor, kind=kind)


@bus.subscribe(bus.EventDateChanged)
def close_clash_alerts_on_move(db: Session, ev: bus.EventDateChanged) -> None:
    _close_clash_alerts(db, ev.event, ev.actor)


@bus.subscribe(bus.EventCancelled)
def close_clash_alerts_on_cancel(db: Session, ev: bus.EventCancelled) -> None:
    _close_clash_alerts(db, ev.event, ev.actor)
