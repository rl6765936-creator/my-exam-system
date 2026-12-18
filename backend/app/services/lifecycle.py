"""מאזינים לאירועים פנימיים, ייבוא הלוח, בוגרות ומשימות מתוזמנות.

משימות 036, 044–048, 078–081, 097.
"""
from __future__ import annotations

from datetime import date, timedelta

from sqlalchemy.orm import Session, selectinload

from ..clock import today
from ..config import settings
from . import app_settings
from ..models import (
    EXAM_TYPES, Clash, Debt, Event, EventParticipant, ParticipantOrigin, EventStatus, GradReminder,
    GradReminderRecipient, GradStatus, GroupType, MakeupForm, MakeupRequest, MakeupSlot, MRStatus, SlotStatus,
    Specialization, Student, StudentStatus, User,
)
from . import bus
from .events import check_event
from .history import record
from .makeup import OPEN_DEBT, slot_examinees, subject_coordinator
from .notify import notify, secretaries
from .school_calendar import SchoolDays
from .util import fmt_date


# ---------------- שינוי שיוך (078, 097) ----------------

def membership_impact(db: Session, student: Student, new_home_class: int | None, new_specs: set[int]) -> dict:
    """הצגת השפעה לפני שמירת שיוך (אפיון הרשאות 4.4)."""
    old_groups = {(GroupType.home_class, student.home_class_id)} | {(GroupType.specialization, s.id) for s in student.specializations}
    new_groups = {(GroupType.home_class, new_home_class)} | {(GroupType.specialization, s) for s in new_specs}
    joined, left = new_groups - old_groups, old_groups - new_groups
    add = remove = 0
    for gt, gid in joined:
        add += _future_events(db, gt, gid).count()
    for gt, gid in left:
        remove += _future_events(db, gt, gid).count()
    return {"events_added": add, "events_removed": remove}


def _future_events(db: Session, gt: GroupType, gid: int | None):
    return db.query(Event).filter(Event.group_type == gt, Event.group_id == gid, Event.date >= today(),
                                  Event.status.in_([EventStatus.published, EventStatus.pending_approval, EventStatus.draft]))


@bus.subscribe(bus.GroupMembershipChanged)
def on_membership_changed(db: Session, ev: bus.GroupMembershipChanged) -> None:
    student, joined, left = ev.student, ev.joined, ev.left
    added_events: list[Event] = []
    for gt, gid in joined:
        for e in _future_events(db, GroupType(gt), gid).options(selectinload(Event.participants)).all():
            existing = next((p for p in e.participants if p.student_id == student.id), None)
            if existing is not None:
                continue  # כולל מי שהוצאה ידנית – נשארת בחוץ
            e.participants.append(EventParticipant(student_id=student.id, origin=ParticipantOrigin.group, seen_at=None))
            added_events.append(e)
    for gt, gid in left:
        for e in _future_events(db, GroupType(gt), gid).options(selectinload(Event.participants)).all():
            for p in list(e.participants):
                # נוספה ידנית – נשארת. הוצאה ידנית – השורה נשארת כסימון, כדי שלא תחזור אם תצטרף שוב (עסקי §5.1.4.3)
                if p.student_id == student.id and p.origin != ParticipantOrigin.manual and not p.manually_excluded:
                    e.participants.remove(p)
    db.flush()
    if not added_events:
        return
    # התנגשויות לתלמידה שנכנסה, והודעה למרכזות בסיכום היומי
    by_owner: dict[int, list[Event]] = {}
    for e in added_events:
        by_owner.setdefault(e.owner_id, []).append(e)
        if e.type in EXAM_TYPES and e.status == EventStatus.published:
            for f in check_event(db, e, student_ids={student.id}):
                if f.kind == "clash":
                    db.add(Clash(event_id=e.id, existing_event_id=f.event_id, kind="clash", subkind=f.subkind,
                                 student_ids=[student.id], source="join"))
                    for uid in {e.owner_id, f.approver_id}:
                        notify(db, db.get(User, uid), "join_clash", f"התנגשות אחרי צירוף תלמידה: {student.full_name}",
                               body=f"{e.title} מול {f.title}, {fmt_date(f.date)}", channels=("digest",))
    for owner_id, evs in by_owner.items():
        notify(db, db.get(User, owner_id), "student_joined", f"{student.full_name} נוספה ל-{len(evs)} אירועים שלך",
               body=", ".join(e.title for e in evs[:5]), link=f"/events/{evs[0].id}", channels=("digest",))
    # תלמידה שצורפה להתמחות: התראה אחת בלבד
    names = []
    for gt, gid in joined:
        if gt == GroupType.specialization.value:
            sp = db.get(Specialization, gid)
            names.append(sp.name if sp else "")
    pub = [e for e in added_events if e.status == EventStatus.published]
    if pub:
        notify(db, student, "joined_group", f"צורפת ל{('התמחות ' + ', '.join(names)) if names else 'קבוצה חדשה'}",
               body=f"{len(pub)} אירועים נוספו ללוח שלך", link="/me")


# ---------------- שינוי בלוח המוסד (079) ----------------

def calendar_snapshot(db: Session, around: list[date]) -> dict[int, set[tuple]]:
    if not around:
        return {}
    lo, hi = min(around) - timedelta(days=30), max(around) + timedelta(days=30)
    snap = {}
    evs = db.query(Event).options(selectinload(Event.participants)).filter(
        Event.status == EventStatus.published, Event.date.between(max(lo, today()), hi),
        Event.type.in_(list(EXAM_TYPES))).all()
    for e in evs:
        snap[e.id] = {(f.event_id, f.subkind) for f in check_event(db, e) if f.kind == "clash"}
    return snap


@bus.subscribe(bus.InstitutionCalendarChanged)
def on_calendar_changed(db: Session, ev: bus.InstitutionCalendarChanged) -> None:
    before, added_off = ev.before, ev.added_off
    after = calendar_snapshot(db, ev.dates)
    for eid, new in after.items():
        diff = new - before.get(eid, set())
        if diff:
            e = db.get(Event, eid)
            for other_id, sub in diff:
                db.add(Clash(event_id=eid, existing_event_id=other_id, kind="clash", subkind=sub,
                             student_ids=[], source="calendar"))
            notify(db, e.owner, "calendar_clash", f"שינוי בלוח המוסד יצר התנגשות: {e.title}",
                   body=fmt_date(e.date), link=f"/events/{e.id}", channels=("in_app", "digest"))
    for d, name in added_off:
        for e in db.query(Event).filter(Event.date == d, Event.status.in_([EventStatus.published, EventStatus.pending_approval])).all():
            e.needs_attention = f"האירוע נופל על {name}"
            notify(db, e.owner, "calendar_holiday", f"{e.title} נופל על {name}", body=fmt_date(d),
                   link=f"/events/{e.id}", channels=("in_app",))


# ---------------- ייבוא הלוח מ-Google Sheets (080, 081) ----------------
# הועבר ל-services/board_import.py (E8, #157). הייבוא כאן רושם את התבנית "board" ואת המאזינים שלה.
from .board_import import BoardTemplate  # noqa: E402,F401


# ---------------- בוגרות (044–047) ----------------

def suggested_graduates(db: Session) -> list[Student]:
    """רשימה מוצעת: תלמידות שמסיימות השנה ויש להן חובות פתוחות."""
    from .school_calendar import school_year_bounds
    _, end = school_year_bounds(today())
    out = []
    for s in db.query(Student).filter(Student.status == StudentStatus.active,
                                      Student.graduation_year == end.year).order_by(Student.last_name).all():
        if db.query(Debt).filter(Debt.student_id == s.id, Debt.status.in_(list(OPEN_DEBT))).count():
            out.append(s)
    return out


def make_graduates(db: Session, students: list[Student], actor: User) -> int:
    for s in students:
        if s.status == StudentStatus.graduate:
            continue
        s.status = StudentStatus.graduate
        s.grad_status = GradStatus.no_cert
        s.grad_since = today()
        # החשבון ננעל מיד (ההתחברות נחסמת לפי הסטטוס). שיבוצים פעילים נשארים.
        record(db, "student", s.id, "מעבר לסטטוס בוגרת", actor=actor)
    return len(students)


def remaining_debts(db: Session, student_id: int) -> int:
    return db.query(Debt).filter(Debt.student_id == student_id, Debt.status.in_(list(OPEN_DEBT))).count()


def next_reminder_date(d: date) -> date:
    cands = []
    for y in (d.year, d.year + 1):
        for day, month in app_settings.get("graduates.reminder_dates"):
            cands.append(date(y, month, day))
    return min(c for c in cands if c >= d)


def prepare_grad_reminders(db: Session) -> GradReminder | None:
    """שבוע לפני: הרשימה מגיעה למזכירות, ואפשר להוריד ממנה בוגרות."""
    target = next_reminder_date(today())
    if (target - today()).days > 7:
        return None
    rem = db.query(GradReminder).filter_by(date=target).first()
    if rem:
        return rem
    rem = GradReminder(date=target)
    db.add(rem)
    db.flush()
    for s in db.query(Student).filter(Student.status == StudentStatus.graduate,
                                      Student.grad_status == GradStatus.no_cert,
                                      Student.stop_reminders.is_(False)).all():
        rem.recipients.append(GradReminderRecipient(student_id=s.id))
    for sec in secretaries(db):
        notify(db, sec, "grad_reminder_ready", f"תזכורת חצי-שנתית לבוגרות מוכנה ({len(rem.recipients)} בוגרות)",
               body=f"תישלח ב-{fmt_date(target)}. אפשר להוריד בוגרות מהרשימה", link="/secretary/graduates")
    return rem


def send_grad_reminder(db: Session, rem: GradReminder) -> int:
    n = 0
    for r in rem.recipients:
        if r.removed:
            continue
        x = remaining_debts(db, r.student_id)
        notify(db, r.student, "grad_reminder", "טרם קיבלת תעודה",
               body=f"נותרו לך {x} השלמות. לפרטים פני למזכירות בטלפון {settings.secretary_phone}",
               channels=("email", "call"))
        n += 1
    rem.status = "sent"
    return n


# ---------------- משימות יומיות ----------------

def missing_forms(db: Session) -> list[tuple[MakeupSlot, Event, int]]:
    sd = SchoolDays(db)
    out = []
    for slot in db.query(MakeupSlot).filter(MakeupSlot.status.in_([SlotStatus.published, SlotStatus.changed]),
                                            MakeupSlot.date >= today()).all():
        if sd.between(today(), slot.date) > app_settings.get("makeups.missing_form_school_days", db):
            continue
        by_event: dict[int, int] = {}
        for mr in slot_examinees(db, slot, (MRStatus.placed, MRStatus.awaiting_placement)):
            by_event[mr.debt.event_id] = by_event.get(mr.debt.event_id, 0) + 1
        for eid, cnt in by_event.items():
            if not db.query(MakeupForm).filter_by(event_id=eid).first():
                out.append((slot, db.get(Event, eid), cnt))
    return out


def mark_past_sessions(db: Session) -> None:
    """מועד שעבר: "התקיים – ממתין לתוצאות", או "הושלם" כשאין בו אף נבחנת משובצת (החלטה 175)."""
    from .makeup import set_session_status
    for slot in db.query(MakeupSlot).filter(MakeupSlot.status.in_([SlotStatus.published, SlotStatus.changed]),
                                            MakeupSlot.date < today()).all():
        set_session_status(db, slot, SlotStatus.held if slot_examinees(db, slot) else SlotStatus.completed, None)


def run_daily(db: Session) -> dict:
    from .after_exam import remind_pending_lists
    from .events import expire_and_remind
    from .makeup import run_calls
    res = {"approvals": expire_and_remind(db), "lists": remind_pending_lists(db), "calls": run_calls(db)}
    mark_past_sessions(db)
    # טופס חסר
    for slot, e, cnt in missing_forms(db):
        coord = db.get(User, e.subject.coordinator_id) if e.subject and e.subject.coordinator_id else e.owner
        notify(db, coord, "missing_form", f"חסר טופס השלמה: {e.title}",
               body=f"מועד ההשלמה {fmt_date(slot.date)}, {cnt} נבחנות", link=f"/events/{e.id}?tab=makeup",
               group_key=f"missing-form-{e.id}-{slot.id}")
    # תזכורת על בקשת זכאות שממתינה
    sd = SchoolDays(db)
    from ..models import Notification
    for mr in db.query(MakeupRequest).filter(MakeupRequest.status == MRStatus.awaiting_eligibility).all():
        if sd.between(mr.created_at.date(), today()) >= app_settings.get("makeups.eligibility_reminder_days", db):
            key = f"elig-remind-{mr.id}"
            if not db.query(Notification).filter_by(group_key=key).first():
                coord = subject_coordinator(db, mr.debt)
                if coord:
                    notify(db, coord, "eligibility_reminder", f"תזכורת: בקשת זכאות ממתינה – {mr.debt.student.full_name}",
                           body=mr.debt.event.title, channels=("digest",), group_key=key)
    # בוגרות
    prepare_grad_reminders(db)
    for rem in db.query(GradReminder).filter(GradReminder.status == "prepared", GradReminder.date <= today()).all():
        send_grad_reminder(db, rem)
    db.commit()
    return res
