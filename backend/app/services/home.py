"""מסך הבית של המרכזת ("בקשות ממתינות"), ומסך "מה מחכה לי היום" של המזכירות.

action_items(db, user) – אזור 1 "דורש טיפול ממך". אותה שאילתה משמשת את הסיכום היומי.
group_items(items) – אותם פריטים מקובצים לפי סוג, עם מונה, והקבוצות הדחופות ראשונות.

כל סוג בקשה הוא "ספק" (Provider) ברשימה PROVIDERS: סוג, שם בעברית ופונקציה
(db, user, acting_ids) -> list[dict] שמחזירה פריטים שנבנו ב-_item(type_=<הסוג>, ...).
רישום ספק חדש: register_provider("type", "שם בעברית")(fn), או כדקורטור על הפונקציה.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any, Callable

from sqlalchemy import and_, func, or_
from sqlalchemy.orm import Session, contains_eager, selectinload

from ..clock import now, today
from . import app_settings, postpone_details
from ..models import (
    EXAM_TYPES, OPEN_DEBT, ApprovalRequest, Availability, Clash, Debt, Event, EventStatus,
    GroupType, InstitutionDay, ListStatus, MakeupRequest, MakeupSlot,
    MRStatus, PostponeRequest, PostponeStatus, RequestStatus, SlotChangeRequest, SlotStatus, Student, User,
)
from ..security import (
    acting_ids, has_role, is_kodesh, manageable_events, my_specialization_ids, my_subject_ids, scope_filter,
)
from . import clash as engine
from .attendance import all_postponed
from .events import can_decide
from .groups import group_name, participant_ids
from .makeup import old_duty_cutoff, slot_examinees, subject_coordinator
from .school_calendar import SchoolDays
from .util import REQ_KIND_LABEL, fmt_date, fmt_time, plural_he


def _item(type_, id_, title, subtitle=None, *, urgent=False, due=None, link=None, actions=(), data=None,
          for_name=None, created=None, tag=None):
    return {"type": type_, "id": id_, "title": title, "subtitle": subtitle, "urgent": urgent,
            "due_at": due.isoformat() if isinstance(due, (datetime, date)) else due, "link": link,
            "actions": list(actions), "data": data or {}, "for_name": for_name,
            "created_at": (created or now()).isoformat(), "tag": tag}


def _for_name(db, user, owner_id):
    if owner_id and owner_id != user.id:
        u = db.get(User, owner_id)
        return u.full_name if u else None
    return None


def p_approvals(db: Session, user: User, ids: set[int]) -> list[dict]:
    out = []
    reqs = (db.query(ApprovalRequest)
            .options(selectinload(ApprovalRequest.decisions), selectinload(ApprovalRequest.event),
                     selectinload(ApprovalRequest.requester))
            .filter(ApprovalRequest.status == RequestStatus.pending).all())
    for r in reqs:
        for d in r.decisions:
            if d.decision is not None:
                continue
            mine = d.acting_id == user.id or (d.approver_id == user.id and d.acting_id is None) or (
                d.acting_id is None and d.approver_id != user.id and can_decide(db, user, d) and user.has_perm("kodesh"))
            if not mine:
                continue
            ev = r.event
            my_events = [c for c in (r.clashes or []) if c.get("approver_id") == d.approver_id]
            target = (r.new_value or {}).get("date") or ev.date.isoformat()
            affected = sum(len(c.get("student_ids", [])) for c in my_events)
            out.append(_item(
                "approval", r.id, f"{r.requester.full_name} מבקשת {REQ_KIND_LABEL[r.kind.value]}: {ev.title}",
                (f"מול {', '.join(c['title'] for c in my_events)} · " if my_events else "")
                + f"{fmt_date(date.fromisoformat(target))} · {plural_he(affected, 'תלמידה אחת מושפעת', 'תלמידות מושפעות')}",
                urgent=r.urgent, due=r.due_at, link=f"/approvals/{r.id}", actions=["approve", "reject", "details"],
                data={"kind": r.kind.value, "requester_phone": r.requester.phone},
                for_name=_for_name(db, user, d.approver_id), created=r.created_at))
            break
    return out


def p_postpone(db: Session, user: User, ids: set[int]) -> list[dict]:
    subj = my_subject_ids(db, user)
    out = []
    # FIX75 (החלטה 1470): התחום מסונן בשאילתה, והאירוע, המקצוע והתלמידה נטענים יחד
    rows = (db.query(PostponeRequest).join(Event, Event.id == PostponeRequest.event_id)
            .filter(PostponeRequest.status == PostponeStatus.pending,
                    or_(Event.subject_id.in_(subj), and_(Event.subject_id.is_(None), Event.owner_id.in_(ids))))
            .options(contains_eager(PostponeRequest.event).selectinload(Event.subject),
                     selectinload(PostponeRequest.student).selectinload(Student.home_class))
            .order_by(PostponeRequest.id).all())
    for r in rows:
        e = r.event
        passed = e.date < today()
        st = r.student
        out.append(_item(
            "postpone", r.id, f"בקשת דחייה: {st.full_name}" + (f" ({st.home_class.name})" if st.home_class else ""),
            f"{e.title} · {fmt_date(e.date)} · עילה: {r.reason}" + (f" ({r.reason_text})" if r.reason_text else "")
            + (f" · {postpone_details.summary(r.details)}" if r.details else "") + (f" · הערה: {r.note}" if r.note else ""),
            link=f"/events/{e.id}", actions=["approve", "reject"], urgent=r.urgent,
            tag="המבחן כבר עבר" if passed else ("דחופה: המבחן קרוב" if r.urgent else None),
            for_name=_for_name(db, user, (e.subject.coordinator_id if e.subject else e.owner_id)), created=r.created_at,
            data={"submitted_by_secretary": r.submitted_by_id is not None}))
    return out


# מפתח ב-db.info: התור של בקשות ההשלמה ודרך האישור לכל מרכזת, בתוך action_items אחת (FIX75, החלטה 1470)
_ELIG_CACHE = "home.eligibility_queue"


def p_eligibility(db: Session, user: User, ids: set[int]) -> list[dict]:
    return _eligibility(db, user, ids, in_person=False)


def p_eligibility_in_person(db: Session, user: User, ids: set[int]) -> list[dict]:
    return _eligibility(db, user, ids, in_person=True)


def _eligibility(db: Session, user: User, ids: set[int], in_person: bool) -> list[dict]:
    """בקשות השלמה (M3, ומאז M4 עם יום וסיבה): פריט אחד מקובץ, עם שורה לכל בקשה, ופעולות מאושר / לא מאושר /
    "תגשי אליי". בקשות של מרכזת שבחרה "חובה להגיע אליה" (U2) – בפריט נפרד, עם קישור לחיפוש לפי ת"ז.
    היעד: יום לפני היום שבו הבקשה הקרובה פגה (`approval_deadline`, יום לפני ההשלמה; FIX54), ואם אין יום –
    הוותיקה + makeups.eligibility_reminder_days."""
    from .coordinator_prefs import APPROVAL_IN_PERSON
    from .makeup_placement import approval_deadline, approval_mode
    from .makeup_requests import eligibility_queue, queue_row
    sd = SchoolDays(db)
    # FIX75 (החלטה 1470): התור נבנה פעם אחת לשני הספקים בתוך action_items, ודרך האישור – פעם אחת לכל מרכזת
    cache = db.info.get(_ELIG_CACHE)
    key = (user.id, frozenset(ids))
    if cache is not None and key in cache:
        mrs, modes = cache[key]
    else:
        mrs, modes = eligibility_queue(db, my_subject_ids(db, user), ids), {}
        if cache is not None:
            cache[key] = (mrs, modes)
    out: list[dict] = []

    def mode(mr: MakeupRequest) -> str:
        coord = subject_coordinator(db, mr.debt)
        cid = coord.id if coord is not None else None
        if cid not in modes:
            modes[cid] = approval_mode(db, mr.debt)
        return modes[cid]
    group = [mr for mr in mrs if (mode(mr) == APPROVAL_IN_PERSON) == in_person]
    if group:
        rows = [queue_row(db, mr, sd) for mr in group]
        oldest = min(datetime.fromisoformat(r["created_at"]) for r in rows)
        days = [approval_deadline(db, mr, sd) for mr in group if mr.slot is not None]
        due = (min(days) - timedelta(days=1)) if days else sd.add(oldest.date(),
                                                                  app_settings.get("makeups.eligibility_reminder_days", db))
        overdue = sum(1 for r in rows if r["overdue"])
        one = len(rows) == 1
        count = plural_he(len(rows), "בקשת השלמה אחת", "בקשות השלמה")
        # FIX70 (#358, החלטה 1425): בסיכום היומי – שורה לכל בקשה עם שם התלמידה, המבחן, היום והסיבה. במסך הבית
        # הפרטים מוצגים בטבלה (data.rows), ולכן הם לא נכנסים לשורת המשנה
        detail = "; ".join(_eligibility_line(r) for r in rows)
        if in_person:
            out.append(_item("eligibility_in_person", 0,
                             count + (" – התלמידה צריכה להגיע אלייך" if one else " – התלמידות צריכות להגיע אלייך"),
                             ", ".join(r["student"] for r in rows), actions=["open"],
                             data={"rows": rows, "digest_detail": detail},
                             due=datetime.combine(due, datetime.min.time()), created=oldest,
                             link="/coordinator/makeup-lookup"))
        else:
            out.append(_item("eligibility", 0, count, None,
                             actions=["approve_all", "approve", "reject", "see_me"],
                             due=datetime.combine(due, datetime.min.time()),
                             data={"rows": rows, "digest_detail": detail}, created=oldest,
                             link="/coordinator/eligibility", tag=f"תזכורת: {plural_he(overdue, 'אחת ממתינה זמן רב', f'{overdue} ממתינות זמן רב')}" if overdue else None))
    return out


def _eligibility_line(r: dict) -> str:
    """שורה אחת בסיכום היומי לבקשת השלמה: "שם – מבחן, יום ההשלמה, סיבה"."""
    parts = [r["event"]]
    if r.get("slot"):
        parts.append(fmt_date(date.fromisoformat(r["slot"]["date"])))
    if r.get("request_reason"):
        parts.append(f"סיבה: {r['request_reason']}")
    if r.get("details"):
        parts.append(postpone_details.summary(r["details"]))
    return f"{r['student']} – {', '.join(parts)}"


def p_makeup_changes(db: Session, user: User, ids: set[int]) -> list[dict]:
    """בקשות להחלפת יום או לביטול של שיבוץ להשלמה שהמרכזת אישרה (M4, החלטה 317)."""
    subj = my_subject_ids(db, user)
    out = []
    for cr in db.query(SlotChangeRequest).filter(SlotChangeRequest.status == "pending").all():
        mr = cr.request
        d = mr.debt
        if not ((d.subject_id is not None and d.subject_id in subj) or (d.subject_id is None and d.event.owner_id in ids)):
            continue
        old = f"{fmt_date(mr.slot.date)} {fmt_time(mr.slot.time)}" if mr.slot else "—"
        if cr.kind == "change" and cr.new_slot is not None:
            title = f"החלפת יום השלמה: {d.student.full_name}"
            sub = f"{d.event.title} · מ-{old} ל-{fmt_date(cr.new_slot.date)} {fmt_time(cr.new_slot.time)}"
            due = cr.new_slot.date - timedelta(days=1)
        else:
            title = f"ביטול שיבוץ להשלמה: {d.student.full_name}"
            sub = f"{d.event.title} · {old} · סיבה: {cr.reason}"
            due = mr.slot.date - timedelta(days=1) if mr.slot else None
        out.append(_item("makeup_change", cr.id, title, sub, actions=["approve", "reject"],
                         due=datetime.combine(due, datetime.min.time()) if due else None, created=cr.created_at,
                         for_name=_for_name(db, user, d.subject.coordinator_id if d.subject else d.event.owner_id)))
    return out


def p_drafts(db: Session, user: User, ids: set[int]) -> list[dict]:
    out = []
    for e in db.query(Event).options(selectinload(Event.participants)).filter(
            Event.status == EventStatus.draft, Event.owner_id == user.id).all():
        f = engine.check(db, engine.ProposedEvent.from_event(e))
        taken = any(x.kind == "clash" and x.subkind == "same_day" for x in f)
        out.append(_item("draft", e.id, f"מועד לא סופי: {e.title}", fmt_date(e.date), link=f"/events/{e.id}",
                         actions=["publish", "cancel"], tag="היום נתפס" if taken else None, created=e.created_at))
    return out


def p_missing_forms(db: Session, user: User, ids: set[int]) -> list[dict]:
    """פריט אחד לכל מבחן (גם כשהוא בכמה מועדים קרובים), עם המועד הקרוב ביותר כיעד (FIX56, החלטה 1260)."""
    from .makeup_sessions import exam_coordinator_id, missing_forms, missing_forms_by_event
    rows = missing_forms(db)
    events = {e.id: e for _, e, _ in rows}
    out = []
    for eid, slots in missing_forms_by_event(db, ids, rows).items():
        e = events[eid]
        total = sum(n for _, n in slots)
        first = slots[0][0]
        when = (f"מועד ההשלמה {fmt_date(first.date)}" if len(slots) == 1
                else "מועדי ההשלמה " + ", ".join(fmt_date(s.date) for s, _ in slots))
        out.append(_item("missing_form", e.id, f"חסר טופס השלמה: {e.title}", f"{when} · {plural_he(total, 'נבחנת אחת', 'נבחנות')}",
                         due=datetime.combine(first.date, datetime.min.time()), link=f"/events/{e.id}?tab=files",
                         actions=["upload"], for_name=_for_name(db, user, exam_coordinator_id(e)),
                         data={"examinees": total, "slots": [{"id": s.id, "date": s.date.isoformat(), "examinees": n}
                                                             for s, n in slots]}))
    return out


def p_import_clashes(db: Session, user: User, ids: set[int]) -> list[dict]:
    out = []
    for c in db.query(Clash).filter(Clash.resolved.is_(False), Clash.source.in_(["import", "calendar", "join"])).all():
        e, other = c.event, c.existing_event
        if e is None or (e.owner_id not in ids and (other is None or other.owner_id not in ids)):
            continue
        if e.status != EventStatus.published:
            continue
        label = {"import": "התנגשות מהלוח המיובא", "calendar": "התנגשות אחרי שינוי בלוח המוסד",
                 "join": "התנגשות אחרי צירוף תלמידה"}[c.source]
        out.append(_item("import_clash", c.id, f"{label}: {e.title} מול {other.title if other else ''}",
                         f"{fmt_date(e.date)} · {plural_he(len(c.student_ids or []), 'תלמידה אחת', 'תלמידות')}", link=f"/events/{e.id}",
                         actions=["move", "keep"], created=c.created_at))
    return out


@dataclass(frozen=True)
class Provider:
    """ספק בקשות ממתינות: מחזיר את הפריטים מסוג אחד שממתינים למשתמשת."""
    type: str
    label: str
    fn: Callable[[Session, User, set[int]], list[dict]]


PROVIDERS: list[Provider] = []


def register_provider(type_: str, label: str):
    """רושם ספק חדש. אפשר כקריאה רגילה או כדקורטור. סוג שכבר רשום מוחלף (אותו מקום בסדר)."""
    def deco(fn):
        prov = Provider(type_, label, fn)
        for i, p in enumerate(PROVIDERS):
            if p.type == type_:
                PROVIDERS[i] = prov
                break
        else:
            PROVIDERS.append(prov)
        return fn
    return deco


def unregister_provider(type_: str) -> None:
    PROVIDERS[:] = [p for p in PROVIDERS if p.type != type_]


for _t, _l, _f in [
    ("approval", "אישור התנגשות", p_approvals),
    ("postpone", "בקשת דחייה", p_postpone),
    ("eligibility", "בקשות השלמה", p_eligibility),
    ("eligibility_in_person", "בקשות השלמה – להגיע אלייך", p_eligibility_in_person),
    ("makeup_change", "החלפת יום השלמה", p_makeup_changes),
    ("draft", "מועד לא סופי", p_drafts),
    ("missing_form", "טופס השלמה", p_missing_forms),
    ("import_clash", "התנגשות מהלוח המיובא", p_import_clashes),
]:
    register_provider(_t, _l)(_f)


def is_urgent(it: dict, limit: datetime | None = None) -> bool:
    """דחוף: סומן כדחוף, או שמועד התגובה בעוד פחות מ-24 שעות (תוספת מסך הבית, אזור 1)."""
    limit = limit or now() + timedelta(hours=24)
    due = datetime.fromisoformat(it["due_at"]) if it["due_at"] else None
    return bool(it["urgent"]) or (due is not None and due <= limit)


def _sort_key(it: dict, limit: datetime):
    due = datetime.fromisoformat(it["due_at"]) if it["due_at"] else None
    if is_urgent(it, limit):
        return (0, due or datetime.max, it["created_at"])
    if due:
        return (1, due, it["created_at"])
    return (2, datetime.max, it["created_at"])


def sort_items(items: list[dict]) -> list[dict]:
    limit = now() + timedelta(hours=24)
    return sorted(items, key=lambda it: _sort_key(it, limit))


def group_items(items: list[dict]) -> list[dict]:
    """מקבץ לפי סוג. בכל קבוצה הפריטים לפי דחיפות; הקבוצות לפי הפריט הדחוף ביותר שבהן.

    `order` הוא מקום הספק ברישום, לתצוגה "לפי סוג" (הגדרת המיון של המרכזת).
    """
    limit = now() + timedelta(hours=24)
    labels = {p.type: (i, p.label) for i, p in enumerate(PROVIDERS)}
    by_type: dict[str, list[dict]] = {}
    for it in sort_items(items):
        by_type.setdefault(it["type"], []).append(it)
    groups = []
    for t, its in by_type.items():
        order, label = labels.get(t, (len(labels), t))
        groups.append({"type": t, "label": label, "order": order, "count": len(its),
                       "urgent_count": sum(1 for it in its if is_urgent(it, limit)), "items": its})
    groups.sort(key=lambda g: (_sort_key(g["items"][0], limit), g["order"]))
    return groups


def is_unavailable(db: Session, user: User) -> Availability | None:
    return db.query(Availability).filter(Availability.user_id == user.id,
                                         Availability.unavailable_until >= today()).first()


def action_items(db: Session, user: User) -> list[dict]:
    if not has_role(user, "coordinator"):
        return []
    ids = acting_ids(db, user)
    if is_unavailable(db, user):
        ids.discard(user.id)  # הכול אצל המחליפה
        if not ids:
            return []
    items = []
    db.info[_ELIG_CACHE] = {}  # התור של בקשות ההשלמה משותף לשני הספקים, רק בתוך הקריאה הזו (FIX75)
    try:
        for p in PROVIDERS:
            if p.type == "draft" and user.id not in ids:
                continue
            items += p.fn(db, user, ids)
    finally:
        db.info.pop(_ELIG_CACHE, None)
    return sort_items(items)


# ---------------- אזור 3: בקשות ששלחתי ----------------

def sent_requests(db: Session, user: User) -> list[dict]:
    out = []
    for r in db.query(ApprovalRequest).filter(ApprovalRequest.requester_id == user.id,
                                              ApprovalRequest.status == RequestStatus.pending).all():
        appr = []
        for d in r.decisions:
            u = db.get(User, d.approver_id)
            acting = db.get(User, d.acting_id) if d.acting_id and d.acting_id != d.approver_id else None
            appr.append({"name": u.full_name, "phone": (acting or u).phone,
                         "status": "אישרה" if d.decision == "approved" else "ממתינה",
                         "substitute": acting.full_name if acting else None})
        out.append({"id": r.id, "event_id": r.event_id, "title": r.event.title, "kind": REQ_KIND_LABEL[r.kind.value],
                    "target": (r.new_value or {}).get("date") or r.event.date.isoformat(), "urgent": r.urgent,
                    "due_at": r.due_at.isoformat(), "approvers": appr})
    return out


# ---------------- אזור 4: השבועיים הקרובים ----------------

def my_scope_events(db: Session, user: User, start: date, end: date) -> list[Event]:
    specs = my_specialization_ids(db, user)
    q = db.query(Event).options(selectinload(Event.participants)).filter(Event.date.between(start, end))
    evs = []
    for e in q.all():
        if e.status in (EventStatus.cancelled, EventStatus.rejected, EventStatus.expired):
            continue
        if e.status == EventStatus.draft and e.owner_id != user.id:
            continue
        mine = (e.group_type == GroupType.specialization and e.group_id in specs) or (
            is_kodesh(user) and e.group_type in (GroupType.home_class, GroupType.institution))
        if mine:
            evs.append(e)
    return evs


def two_weeks(db: Session, user: User, days: int = 10) -> dict:
    sd = SchoolDays(db)
    start = today()
    dates = []
    cur = start
    while len(dates) < days:
        if sd.is_school_day(cur):
            dates.append(cur)
        cur += timedelta(days=1)
    end = dates[-1]
    span = [start + timedelta(days=i) for i in range((end - start).days + 1)]
    evs = my_scope_events(db, user, start - timedelta(days=30), end + timedelta(days=30))
    my_students = set().union(*[participant_ids(e) for e in evs]) if evs else set()
    blocked = set()
    # ימים חסומים ועומס – כמו המנוע: מבחנים שפורסמו וגם ממתינים לאישור, ומבחני השלמה (החלטה 1153)
    for e in evs:
        if e.type in EXAM_TYPES and e.status in engine.ACTIVE:
            # FIX57 (#325): עוצרים בקצה התצוגה, כדי שמספר ימים עצום לא יתקע את מסך הבית
            for i in range(1, e.blocked_before + 1):
                day = sd.add(e.date, -i)
                if day < start:
                    break
                blocked.add(day)
            for i in range(1, e.blocked_after + 1):
                day = sd.add(e.date, i)
                if day > end:
                    break
                blocked.add(day)
    off = {d.date: d for d in db.query(InstitutionDay).filter(InstitutionDay.date.between(start, end)).all()}
    scores = engine.load_by_day(db, start, end, my_students)
    slots_by_day = _board_makeup_slots(db, user, start, end)
    days_out = []
    for d in span:
        day_evs = [e for e in evs if e.date == d]
        score = scores.get(d, 0)
        slots = slots_by_day.get(d, [])
        days_out.append({
            "date": d.isoformat(), "school_day": sd.is_school_day(d), "holiday": off[d].name if d in off else None,
            "blocked": d in blocked, "level": engine.load_level(score, len(my_students) or 1),
            "events": [event_brief(db, e) for e in day_evs], "makeup_slots": slots,
        })
    return {"days": days_out}


def _board_makeup_slots(db: Session, user: User, start: date, end: date) -> dict[date, list[dict]]:
    """מועדי השלמה בטווח, עם מספר הנבחנות המשובצות שבתחום האחריות של המרכזת: חובה במקצוע שלה, וחובה בלי
    מקצוע של אירוע שלה (אותו כלל כמו scope_filter, החלטה 307). שתי שאילתות לכל הטווח (FIX56, החלטה 1260)."""
    subj = my_subject_ids(db, user)
    ids = acting_ids(db, user)
    slots = (db.query(MakeupSlot).filter(MakeupSlot.date.between(start, end), MakeupSlot.status != SlotStatus.cancelled)
             .order_by(MakeupSlot.date, MakeupSlot.time, MakeupSlot.id).all())
    if not slots:
        return {}
    counts: dict[int, int] = {}
    for sid, subject_id, owner_id, n in (
            db.query(MakeupRequest.slot_id, Debt.subject_id, Event.owner_id, func.count(MakeupRequest.id))
            .join(Debt, MakeupRequest.debt_id == Debt.id).join(Event, Debt.event_id == Event.id)
            .filter(MakeupRequest.slot_id.in_([s.id for s in slots]), MakeupRequest.status == MRStatus.placed)
            .group_by(MakeupRequest.slot_id, Debt.subject_id, Event.owner_id).all()):
        if (subject_id in subj) if subject_id is not None else (owner_id in ids):
            counts[sid] = counts.get(sid, 0) + n
    out: dict[date, list[dict]] = {}
    for s in slots:
        if counts.get(s.id):
            out.setdefault(s.date, []).append({"id": s.id, "time": fmt_time(s.time), "count": counts[s.id]})
    return out


def event_brief(db: Session, e: Event) -> dict:
    spec_color = None
    if e.group_type == GroupType.specialization:
        from ..models import Specialization
        sp = db.get(Specialization, e.group_id)
        spec_color = sp.color if sp else None
    return {"id": e.id, "title": e.title, "type": e.type.value, "date": e.date.isoformat(), "time": fmt_time(e.time),
            "status": e.status.value, "group": group_name(db, e.group_type, e.group_id), "color": spec_color,
            "students": len(participant_ids(e)), "owner_id": e.owner_id, "moved": e.moved}


# ---------------- אזור 5: תמונת מצב ----------------

def counters(db: Session, user: User) -> list[dict]:
    ids = acting_ids(db, user)
    # אותה שאילתה כמו הרשימה /api/debts והדוח /reports/old-debts: גם חובות של מבחנים בלי מקצוע שהאירוע
    # שלהם של המרכזת, והוותיקות לפי חודשים קלנדריים (החלטות 306, 975)
    open_debts = scope_filter(db, user, db.query(Debt).join(Debt.event), subject_col=Debt.subject_id,
                              owner_col=Event.owner_id).filter(Debt.status.in_(list(OPEN_DEBT)))
    _, old_limit = old_duty_cutoff(db)
    # אותה שאילתה כמו הרשימה /events?scope=mine&filter=no_attendance שהמונה מקשר אליה: האירועים שהיא מנהלת,
    # כולל אירועי קודש ומבחנים במקצועות שלה (FIX56, החלטה 1260)
    no_att_q = manageable_events(db, user, db.query(Event).options(selectinload(Event.participants))).filter(
        Event.date < today(), Event.status == EventStatus.published, Event.type.in_(list(EXAM_TYPES)),
        Event.list_status == ListStatus.none)
    # בלי מבחנים שכל הנבחנות בהם "נדחה באישור": אין בהם מה להזין (FIX34, החלטה 1041)
    no_att_evs = no_att_q.all()
    no_att = len(no_att_evs) - len(all_postponed(db, no_att_evs))
    # כלל אחד לאזור 1, למונה ולרשימה: מרכזת המבחן (FIX56, החלטה 1260)
    from .makeup_sessions import missing_forms_by_event
    mf = len(missing_forms_by_event(db, ids))
    return [
        {"key": "debts", "label": "חובות השלמה פתוחות", "value": open_debts.count(), "link": "/coordinator/debts"},
        {"key": "old_debts", "label": "מתוכן – ותיקות", "value": open_debts.filter(Debt.created_at < old_limit).count(),
         "link": "/reports/old-debts"},
        {"key": "no_attendance", "label": "מבחנים שעברו בלי נוכחות", "value": no_att, "link": "/coordinator/events?filter=no_attendance"},
        {"key": "missing_forms", "label": "מבחנים קרובים בלי טופס השלמה", "value": mf, "link": "/coordinator/events?filter=missing_form"},
    ]


# ---------------- מזכירות: "מה מחכה לי היום" (M8, החלטות 850–859) ----------------

def _s_lists(db: Session, mine: Callable[[int | None], bool]) -> list[dict]:
    """חלק 1: רשימות שמחכות להזנה – נוכחות, רשימת מי שלא עברה (שני שלבי U1), ותוצאות של מועד השלמה שהתקיים."""
    out: list[dict] = []
    exams = db.query(Event).filter(Event.status == EventStatus.published, Event.type.in_(list(EXAM_TYPES)),
                                   Event.date < today(), Event.list_status.in_([ListStatus.none, ListStatus.pending]))
    exams_l = exams.options(selectinload(Event.owner)).order_by(Event.date, Event.id).all()
    # מבחן בשלב הנוכחות שכל הנבחנות בו "נדחה באישור" לא מחכה להזנה (FIX34, החלטה 1041)
    nothing = all_postponed(db, [e for e in exams_l if e.list_status == ListStatus.none])
    for e in exams_l:
        if not participant_ids(e) or e.id in nothing:
            continue
        link = f"/events/{e.id}?tab=attendance"
        due = datetime.combine(e.date, datetime.min.time())
        if e.list_status == ListStatus.none:
            item = _item("attendance", e.id, f"להזין נוכחות: {e.title}", fmt_date(e.date), link=link,
                         due=due, actions=["open"], for_name=e.owner.full_name)
        else:
            item = _item("failed_list", e.id, f"להזין רשימת מי שלא עברה: {e.title}", fmt_date(e.date), link=link,
                         due=due, actions=["open"], tag="נשלחה תזכורת" if e.list_secretary_reminded else None,
                         for_name=e.owner.full_name)
        out.append({**item, "mine": mine(e.owner_id)})
    for s in db.query(MakeupSlot).filter(MakeupSlot.status == SlotStatus.held).order_by(MakeupSlot.date).all():
        # מועד השלמה הוא עבודה כלל-מוסדית: של כל המזכירות (U5, #412)
        out.append({**_item("makeup_results", s.id, f"להזין תוצאות של מועד השלמה: {fmt_date(s.date)} {fmt_time(s.time)}",
                            ", ".join(x.name for x in s.subjects) or None, link=f"/slots/{s.id}", actions=["open"],
                            due=datetime.combine(s.date, datetime.min.time())), "mine": True})
    return out


def _s_makeup_days(db: Session, mine: Callable[[int | None], bool]) -> list[dict]:
    """חלק 2: ימי השלמה קרובים (עד makeups.missing_form_school_days ימי לימודים), עם מספר נבחנות וטפסים שחסרים."""
    from .makeup_sessions import ASSIGNED, OPEN_SESSION, missing_forms
    sd = SchoolDays(db)
    window = app_settings.get("makeups.missing_form_school_days", db)
    missing: dict[int, int] = {}
    for slot, _e, _cnt in missing_forms(db):
        missing[slot.id] = missing.get(slot.id, 0) + 1
    out = []
    for s in (db.query(MakeupSlot).filter(MakeupSlot.status.in_(list(OPEN_SESSION)), MakeupSlot.date >= today())
              .order_by(MakeupSlot.date, MakeupSlot.time).all()):
        if sd.between(today(), s.date) > window:
            continue
        n = len(slot_examinees(db, s, ASSIGNED))
        miss = missing.get(s.id, 0)
        out.append({**_item("makeup_day", s.id, f"יום השלמה {fmt_date(s.date)} {fmt_time(s.time)}",
                         plural_he(n, "נבחנת אחת", "נבחנות") + (
                         f" · חסר טופס ל{plural_he(miss, 'מבחן אחד', '-' + str(miss) + ' מבחנים')}" if miss else ""),
                         link=f"/slots/{s.id}", actions=["open"], due=datetime.combine(s.date, datetime.min.time()),
                         tag="חסר טופס" if miss else None, data={"examinees": n, "missing_forms": miss}),
                    "mine": True})  # כלל-מוסדי (U5)
    return out


def _s_overdue_requests(db: Session, mine: Callable[[int | None], bool]) -> list[dict]:
    """חלק 3: בקשות אישור שהמרכזת התירה למזכירה לאשר בשמה (R2, #241; #154, החלטה 505).
    כל המזכירות רואות את כולן; כפתור האישור – רק כשאחת המרכזות שויכה אליה (U5, #412)."""
    from .approvals import open_requests_loaded, secretary_allowed_for, secretary_votes
    out = []
    reqs = open_requests_loaded(db)  # FIX75 (החלטה 1470): הקולות, המאשרות וההגדרות שלהן נטענים יחד
    allowed = secretary_allowed_for(db, reqs)
    for r in reqs:
        votes = secretary_votes(db, r, allowed)  # רק מרכזות שהתירו. בקשה של כמה מרכזות – גם כשרק חלקן התירו (ט890)
        if not votes:
            continue
        waiting = [d.acting or d.approver for d in r.decisions if d.decision is None]
        names = [u.full_name for u in waiting if u is not None]
        on_behalf = [v.approver.full_name for v in votes]
        is_mine = any(mine(v.approver_id) for v in votes)
        out.append({**_item("overdue_approval", r.id, f"{r.requester.full_name} מבקשת {REQ_KIND_LABEL[r.kind.value]}: {r.event.title}",
                            "ממתינה למענה של " + ", ".join(names) if names else None, urgent=r.urgent, due=r.due_at,
                            link=f"/approvals/{r.id}", actions=["approve"] if is_mine else ["open"], created=r.created_at,
                            data={"on_behalf_of": on_behalf}), "mine": is_mine})
    return out


# (מפתח, כותרת, קישור לרשימה המלאה, פונקציה). סדר החלקים במסך
SECRETARY_SECTIONS: list[tuple[str, str, str, Callable[[Session, Callable[[int | None], bool]], list[dict]]]] = [
    ("lists", "רשימות שמחכות להזנה", "/board", _s_lists),
    ("makeup_days", "ימי השלמה קרובים", "/makeup-sessions", _s_makeup_days),
    ("overdue_requests", "בקשות שלא נענו בזמן", "/approvals", _s_overdue_requests),
]


def secretary_today(db: Session, user: User, only_mine: bool = False) -> dict:
    """"מה מחכה לי היום" של המזכירה. כל פריט מסומן `mine`: של מרכזת ששויכה אליה, או עבודה כלל-מוסדית
    (U5, #412). בכל חלק הפריטים שלה ראשונים; only_mine – רק הם."""
    from ..security import secretary_serves, served_coordinator_ids
    served = served_coordinator_ids(db, user)

    def mine(coordinator_id: int | None) -> bool:
        return secretary_serves(db, user, coordinator_id, served)

    sections: list[dict[str, Any]] = []
    mine_total = 0
    for key, title, link, fn in SECRETARY_SECTIONS:
        items = sorted(fn(db, mine), key=lambda i: not i["mine"])  # יציב: בתוך כל קבוצה הסדר נשמר
        mine_total += sum(1 for i in items if i["mine"])
        if only_mine:
            items = [i for i in items if i["mine"]]
        sections.append({"key": key, "title": title, "link": link, "count": len(items), "items": items})
    total = sum(int(s["count"]) for s in sections)
    return {"sections": sections, "total": total, "empty": total == 0, "mine_total": mine_total,
            "only_mine": only_mine}
