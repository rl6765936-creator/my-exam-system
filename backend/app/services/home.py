| 1153 || 1152 || 1151 || 1150 |"""מסך הבית של המרכזת ("בקשות ממתינות"), ומסך "מה מחכה לי היום" של המזכירות.
| 1153 || 1152 || 1151 || 1150 |
| 1153 || 1152 || 1151 || 1150 |action_items(db, user) – אזור 1 "דורש טיפול ממך". אותה שאילתה משמשת את הסיכום היומי.
| 1153 || 1152 || 1151 || 1150 |group_items(items) – אותם פריטים מקובצים לפי סוג, עם מונה, והקבוצות הדחופות ראשונות.
| 1153 || 1152 || 1151 || 1150 |
| 1153 || 1152 || 1151 || 1150 |כל סוג בקשה הוא "ספק" (Provider) ברשימה PROVIDERS: סוג, שם בעברית ופונקציה
| 1153 || 1152 || 1151 || 1150 |(db, user, acting_ids) -> list[dict] שמחזירה פריטים שנבנו ב-_item(type_=<הסוג>, ...).
| 1153 || 1152 || 1151 || 1150 |רישום ספק חדש: register_provider("type", "שם בעברית")(fn), או כדקורטור על הפונקציה.
| 1153 || 1152 || 1151 || 1150 |"""
| 1153 || 1152 || 1151 || 1150 |from __future__ import annotations
| 1153 || 1152 || 1151 || 1150 |
| 1153 || 1152 || 1151 || 1150 |from dataclasses import dataclass
| 1153 || 1152 || 1151 || 1150 |from datetime import date, datetime, timedelta
| 1153 || 1152 || 1151 || 1150 |from typing import Any, Callable
| 1153 || 1152 || 1151 || 1150 |
| 1153 || 1152 || 1151 || 1150 |from sqlalchemy.orm import Session, selectinload
| 1153 || 1152 || 1151 || 1150 |
| 1153 || 1152 || 1151 || 1150 |from ..clock import now, today
| 1153 || 1152 || 1151 || 1150 |from . import app_settings
| 1153 || 1152 || 1151 || 1150 |from ..models import (
| 1153 || 1152 || 1151 || 1150 |    EXAM_TYPES, OPEN_DEBT, ApprovalRequest, Availability, Clash, Debt, Event, EventStatus,
| 1153 || 1152 || 1151 || 1150 |    GroupType, InstitutionDay, ListStatus, MakeupSlot,
| 1153 || 1152 || 1151 || 1150 |    MRStatus, PostponeRequest, PostponeStatus, RequestStatus, SlotChangeRequest, SlotStatus, User,
| 1153 || 1152 || 1151 || 1150 |)
| 1153 || 1152 || 1151 || 1150 |from ..security import acting_ids, has_role, is_kodesh, my_specialization_ids, my_subject_ids, scope_filter
| 1153 || 1152 || 1151 || 1150 |from . import clash as engine
| 1153 || 1152 || 1151 || 1150 |from .events import can_decide
| 1153 || 1152 || 1151 || 1150 |from .groups import group_name, participant_ids
| 1153 || 1152 || 1151 || 1150 |from .makeup import old_duty_cutoff, slot_examinees
| 1153 || 1152 || 1151 || 1150 |from .school_calendar import SchoolDays
| 1153 || 1152 || 1151 || 1150 |from .util import REQ_KIND_LABEL, fmt_date, fmt_time
| 1153 || 1152 || 1151 || 1150 |
| 1153 || 1152 || 1151 || 1150 |
| 1153 || 1152 || 1151 || 1150 |def _item(type_, id_, title, subtitle=None, *, urgent=False, due=None, link=None, actions=(), data=None,
| 1153 || 1152 || 1151 || 1150 |          for_name=None, created=None, tag=None):
| 1153 || 1152 || 1151 || 1150 |    return {"type": type_, "id": id_, "title": title, "subtitle": subtitle, "urgent": urgent,
| 1153 || 1152 || 1151 || 1150 |            "due_at": due.isoformat() if isinstance(due, (datetime, date)) else due, "link": link,
| 1153 || 1152 || 1151 || 1150 |            "actions": list(actions), "data": data or {}, "for_name": for_name,
| 1153 || 1152 || 1151 || 1150 |            "created_at": (created or now()).isoformat(), "tag": tag}
| 1153 || 1152 || 1151 || 1150 |
| 1153 || 1152 || 1151 || 1150 |
| 1153 || 1152 || 1151 || 1150 |def _for_name(db, user, owner_id):
| 1153 || 1152 || 1151 || 1150 |    if owner_id and owner_id != user.id:
| 1153 || 1152 || 1151 || 1150 |        u = db.get(User, owner_id)
| 1153 || 1152 || 1151 || 1150 |        return u.full_name if u else None
| 1153 || 1152 || 1151 || 1150 |    return None
| 1153 || 1152 || 1151 || 1150 |
| 1153 || 1152 || 1151 || 1150 |
| 1153 || 1152 || 1151 || 1150 |def p_approvals(db: Session, user: User, ids: set[int]) -> list[dict]:
| 1153 || 1152 || 1151 || 1150 |    out = []
| 1153 || 1152 || 1151 || 1150 |    reqs = db.query(ApprovalRequest).filter(ApprovalRequest.status == RequestStatus.pending).all()
| 1153 || 1152 || 1151 || 1150 |    for r in reqs:
| 1153 || 1152 || 1151 || 1150 |        for d in r.decisions:
| 1153 || 1152 || 1151 || 1150 |            if d.decision is not None:
| 1153 || 1152 || 1151 || 1150 |                continue
| 1153 || 1152 || 1151 || 1150 |            mine = d.acting_id == user.id or (d.approver_id == user.id and d.acting_id is None) or (
| 1153 || 1152 || 1151 || 1150 |                d.acting_id is None and d.approver_id != user.id and can_decide(db, user, d) and user.has_perm("kodesh"))
| 1153 || 1152 || 1151 || 1150 |            if not mine:
| 1153 || 1152 || 1151 || 1150 |                continue
| 1153 || 1152 || 1151 || 1150 |            ev = r.event
| 1153 || 1152 || 1151 || 1150 |            my_events = [c for c in (r.clashes or []) if c.get("approver_id") == d.approver_id]
| 1153 || 1152 || 1151 || 1150 |            target = (r.new_value or {}).get("date") or ev.date.isoformat()
| 1153 || 1152 || 1151 || 1150 |            affected = sum(len(c.get("student_ids", [])) for c in my_events)
| 1153 || 1152 || 1151 || 1150 |            out.append(_item(
| 1153 || 1152 || 1151 || 1150 |                "approval", r.id, f"{r.requester.full_name} מבקשת {REQ_KIND_LABEL[r.kind.value]}: {ev.title}",
| 1153 || 1152 || 1151 || 1150 |                (f"מול {', '.join(c['title'] for c in my_events)} · " if my_events else "")
| 1153 || 1152 || 1151 || 1150 |                + f"{fmt_date(date.fromisoformat(target))} · {affected} תלמידות מושפעות",
| 1153 || 1152 || 1151 || 1150 |                urgent=r.urgent, due=r.due_at, link=f"/approvals/{r.id}", actions=["approve", "reject", "details"],
| 1153 || 1152 || 1151 || 1150 |                data={"kind": r.kind.value, "requester_phone": r.requester.phone},
| 1153 || 1152 || 1151 || 1150 |                for_name=_for_name(db, user, d.approver_id), created=r.created_at))
| 1153 || 1152 || 1151 || 1150 |            break
| 1153 || 1152 || 1151 || 1150 |    return out
| 1153 || 1152 || 1151 || 1150 |
| 1153 || 1152 || 1151 || 1150 |
| 1153 || 1152 || 1151 || 1150 |def p_postpone(db: Session, user: User, ids: set[int]) -> list[dict]:
| 1153 || 1152 || 1151 || 1150 |    subj = my_subject_ids(db, user)
| 1153 || 1152 || 1151 || 1150 |    out = []
| 1153 || 1152 || 1151 || 1150 |    for r in db.query(PostponeRequest).filter(PostponeRequest.status == PostponeStatus.pending).all():
| 1153 || 1152 || 1151 || 1150 |        e = r.event
| 1153 || 1152 || 1151 || 1150 |        if not ((e.subject_id and e.subject_id in subj) or (not e.subject_id and e.owner_id in ids)):
| 1153 || 1152 || 1151 || 1150 |            continue
| 1153 || 1152 || 1151 || 1150 |        passed = e.date < today()
| 1153 || 1152 || 1151 || 1150 |        st = r.student
| 1153 || 1152 || 1151 || 1150 |        out.append(_item(
| 1153 || 1152 || 1151 || 1150 |            "postpone", r.id, f"בקשת דחייה: {st.full_name}" + (f" ({st.home_class.name})" if st.home_class else ""),
| 1153 || 1152 || 1151 || 1150 |            f"{e.title} · {fmt_date(e.date)} · עילה: {r.reason}" + (f" ({r.reason_text})" if r.reason_text else ""),
| 1153 || 1152 || 1151 || 1150 |            link=f"/events/{e.id}", actions=["approve", "reject"], urgent=r.urgent,
| 1153 || 1152 || 1151 || 1150 |            tag="המבחן כבר עבר" if passed else ("דחופה: המבחן קרוב" if r.urgent else None),
| 1153 || 1152 || 1151 || 1150 |            for_name=_for_name(db, user, (e.subject.coordinator_id if e.subject else e.owner_id)), created=r.created_at,
| 1153 || 1152 || 1151 || 1150 |            data={"submitted_by_secretary": r.submitted_by_id is not None}))
| 1153 || 1152 || 1151 || 1150 |    return out
| 1153 || 1152 || 1151 || 1150 |
| 1153 || 1152 || 1151 || 1150 |
| 1153 || 1152 || 1151 || 1150 |def p_eligibility(db: Session, user: User, ids: set[int]) -> list[dict]:
| 1153 || 1152 || 1151 || 1150 |    return _eligibility(db, user, ids, in_person=False)
| 1153 || 1152 || 1151 || 1150 |
| 1153 || 1152 || 1151 || 1150 |
| 1153 || 1152 || 1151 || 1150 |def p_eligibility_in_person(db: Session, user: User, ids: set[int]) -> list[dict]:
| 1153 || 1152 || 1151 || 1150 |    return _eligibility(db, user, ids, in_person=True)
| 1153 || 1152 || 1151 || 1150 |
| 1153 || 1152 || 1151 || 1150 |
| 1153 || 1152 || 1151 || 1150 |def _eligibility(db: Session, user: User, ids: set[int], in_person: bool) -> list[dict]:
| 1153 || 1152 || 1151 || 1150 |    """בקשות השלמה (M3, ומאז M4 עם יום וסיבה): פריט אחד מקובץ, עם שורה לכל בקשה, ופעולות מאושר / לא מאושר /
| 1153 || 1152 || 1151 || 1150 |    "תגשי אליי". בקשות של מרכזת שבחרה "חובה להגיע אליה" (U2) – בפריט נפרד, עם קישור לחיפוש לפי ת"ז.
| 1153 || 1152 || 1151 || 1150 |    היעד: יום לפני יום ההשלמה הקרוב שנבחר (אחרי זה הבקשה פגה), ואם אין – הוותיקה + makeups.eligibility_reminder_days."""
| 1153 || 1152 || 1151 || 1150 |    from .coordinator_prefs import APPROVAL_IN_PERSON
| 1153 || 1152 || 1151 || 1150 |    from .makeup_placement import approval_mode
| 1153 || 1152 || 1151 || 1150 |    from .makeup_requests import eligibility_queue, queue_row
| 1153 || 1152 || 1151 || 1150 |    sd = SchoolDays(db)
| 1153 || 1152 || 1151 || 1150 |    mrs = eligibility_queue(db, my_subject_ids(db, user), ids)
| 1153 || 1152 || 1151 || 1150 |    out: list[dict] = []
| 1153 || 1152 || 1151 || 1150 |    group = [mr for mr in mrs if (approval_mode(db, mr.debt) == APPROVAL_IN_PERSON) == in_person]
| 1153 || 1152 || 1151 || 1150 |    if group:
| 1153 || 1152 || 1151 || 1150 |        rows = [queue_row(db, mr, sd) for mr in group]
| 1153 || 1152 || 1151 || 1150 |        oldest = min(datetime.fromisoformat(r["created_at"]) for r in rows)
| 1153 || 1152 || 1151 || 1150 |        days = [mr.slot.date for mr in group if mr.slot is not None]
| 1153 || 1152 || 1151 || 1150 |        due = (min(days) - timedelta(days=1)) if days else sd.add(oldest.date(),
| 1153 || 1152 || 1151 || 1150 |                                                                  app_settings.get("makeups.eligibility_reminder_days", db))
| 1153 || 1152 || 1151 || 1150 |        overdue = sum(1 for r in rows if r["overdue"])
| 1153 || 1152 || 1151 || 1150 |        if in_person:
| 1153 || 1152 || 1151 || 1150 |            out.append(_item("eligibility_in_person", 0, f"{len(rows)} בקשות השלמה – התלמידות צריכות להגיע אלייך",
| 1153 || 1152 || 1151 || 1150 |                             ", ".join(r["student"] for r in rows), actions=["open"], data={"rows": rows},
| 1153 || 1152 || 1151 || 1150 |                             due=datetime.combine(due, datetime.min.time()), created=oldest,
| 1153 || 1152 || 1151 || 1150 |                             link="/coordinator/makeup-lookup"))
| 1153 || 1152 || 1151 || 1150 |        else:
| 1153 || 1152 || 1151 || 1150 |            out.append(_item("eligibility", 0, f"{len(rows)} בקשות השלמה", None,
| 1153 || 1152 || 1151 || 1150 |                             actions=["approve_all", "approve", "reject", "see_me"],
| 1153 || 1152 || 1151 || 1150 |                             due=datetime.combine(due, datetime.min.time()), data={"rows": rows}, created=oldest,
| 1153 || 1152 || 1151 || 1150 |                             link="/coordinator/eligibility", tag=f"תזכורת: {overdue} ממתינות זמן רב" if overdue else None))
| 1153 || 1152 || 1151 || 1150 |    return out
| 1153 || 1152 || 1151 || 1150 |
| 1153 || 1152 || 1151 || 1150 |
| 1153 || 1152 || 1151 || 1150 |def p_makeup_changes(db: Session, user: User, ids: set[int]) -> list[dict]:
| 1153 || 1152 || 1151 || 1150 |    """בקשות להחלפת יום או לביטול של שיבוץ להשלמה שהמרכזת אישרה (M4, החלטה 317)."""
| 1153 || 1152 || 1151 || 1150 |    subj = my_subject_ids(db, user)
| 1153 || 1152 || 1151 || 1150 |    out = []
| 1153 || 1152 || 1151 || 1150 |    for cr in db.query(SlotChangeRequest).filter(SlotChangeRequest.status == "pending").all():
| 1153 || 1152 || 1151 || 1150 |        mr = cr.request
| 1153 || 1152 || 1151 || 1150 |        d = mr.debt
| 1153 || 1152 || 1151 || 1150 |        if not ((d.subject_id is not None and d.subject_id in subj) or (d.subject_id is None and d.event.owner_id in ids)):
| 1153 || 1152 || 1151 || 1150 |            continue
| 1153 || 1152 || 1151 || 1150 |        old = f"{fmt_date(mr.slot.date)} {fmt_time(mr.slot.time)}" if mr.slot else "—"
| 1153 || 1152 || 1151 || 1150 |        if cr.kind == "change" and cr.new_slot is not None:
| 1153 || 1152 || 1151 || 1150 |            title = f"החלפת יום השלמה: {d.student.full_name}"
| 1153 || 1152 || 1151 || 1150 |            sub = f"{d.event.title} · מ-{old} ל-{fmt_date(cr.new_slot.date)} {fmt_time(cr.new_slot.time)}"
| 1153 || 1152 || 1151 || 1150 |            due = cr.new_slot.date - timedelta(days=1)
| 1153 || 1152 || 1151 || 1150 |        else:
| 1153 || 1152 || 1151 || 1150 |            title = f"ביטול שיבוץ להשלמה: {d.student.full_name}"
| 1153 || 1152 || 1151 || 1150 |            sub = f"{d.event.title} · {old} · סיבה: {cr.reason}"
| 1153 || 1152 || 1151 || 1150 |            due = mr.slot.date - timedelta(days=1) if mr.slot else None
| 1153 || 1152 || 1151 || 1150 |        out.append(_item("makeup_change", cr.id, title, sub, actions=["approve", "reject"],
| 1153 || 1152 || 1151 || 1150 |                         due=datetime.combine(due, datetime.min.time()) if due else None, created=cr.created_at,
| 1153 || 1152 || 1151 || 1150 |                         for_name=_for_name(db, user, d.subject.coordinator_id if d.subject else d.event.owner_id)))
| 1153 || 1152 || 1151 || 1150 |    return out
| 1153 || 1152 || 1151 || 1150 |
| 1153 || 1152 || 1151 || 1150 |
| 1153 || 1152 || 1151 || 1150 |def p_drafts(db: Session, user: User, ids: set[int]) -> list[dict]:
| 1153 || 1152 || 1151 || 1150 |    out = []
| 1153 || 1152 || 1151 || 1150 |    for e in db.query(Event).options(selectinload(Event.participants)).filter(
| 1153 || 1152 || 1151 || 1150 |            Event.status == EventStatus.draft, Event.owner_id == user.id).all():
| 1153 || 1152 || 1151 || 1150 |        f = engine.check(db, engine.ProposedEvent.from_event(e))
| 1153 || 1152 || 1151 || 1150 |        taken = any(x.kind == "clash" and x.subkind == "same_day" for x in f)
| 1153 || 1152 || 1151 || 1150 |        out.append(_item("draft", e.id, f"מועד לא סופי: {e.title}", fmt_date(e.date), link=f"/events/{e.id}",
| 1153 || 1152 || 1151 || 1150 |                         actions=["publish", "cancel"], tag="היום נתפס" if taken else None, created=e.created_at))
| 1153 || 1152 || 1151 || 1150 |    return out
| 1153 || 1152 || 1151 || 1150 |
| 1153 || 1152 || 1151 || 1150 |
| 1153 || 1152 || 1151 || 1150 |def p_missing_forms(db: Session, user: User, ids: set[int]) -> list[dict]:
| 1153 || 1152 || 1151 || 1150 |    from .makeup_sessions import missing_forms
| 1153 || 1152 || 1151 || 1150 |    out = []
| 1153 || 1152 || 1151 || 1150 |    for slot, e, cnt in missing_forms(db):
| 1153 || 1152 || 1151 || 1150 |        coord_id = e.subject.coordinator_id if e.subject and e.subject.coordinator_id else e.owner_id
| 1153 || 1152 || 1151 || 1150 |        if coord_id not in ids:
| 1153 || 1152 || 1151 || 1150 |            continue
| 1153 || 1152 || 1151 || 1150 |        out.append(_item("missing_form", e.id, f"חסר טופס השלמה: {e.title}",
| 1153 || 1152 || 1151 || 1150 |                         f"מועד ההשלמה {fmt_date(slot.date)} · {cnt} נבחנות",
| 1153 || 1152 || 1151 || 1150 |                         due=datetime.combine(slot.date, datetime.min.time()), link=f"/events/{e.id}?tab=makeup",
| 1153 || 1152 || 1151 || 1150 |                         actions=["upload"], for_name=_for_name(db, user, coord_id)))
| 1153 || 1152 || 1151 || 1150 |    return out
| 1153 || 1152 || 1151 || 1150 |
| 1153 || 1152 || 1151 || 1150 |
| 1153 || 1152 || 1151 || 1150 |def p_import_clashes(db: Session, user: User, ids: set[int]) -> list[dict]:
| 1153 || 1152 || 1151 || 1150 |    out = []
| 1153 || 1152 || 1151 || 1150 |    for c in db.query(Clash).filter(Clash.resolved.is_(False), Clash.source.in_(["import", "calendar", "join"])).all():
| 1153 || 1152 || 1151 || 1150 |        e, other = c.event, c.existing_event
| 1153 || 1152 || 1151 || 1150 |        if e is None or (e.owner_id not in ids and (other is None or other.owner_id not in ids)):
| 1153 || 1152 || 1151 || 1150 |            continue
| 1153 || 1152 || 1151 || 1150 |        if e.status != EventStatus.published:
| 1153 || 1152 || 1151 || 1150 |            continue
| 1153 || 1152 || 1151 || 1150 |        label = {"import": "התנגשות מהלוח המיובא", "calendar": "התנגשות אחרי שינוי בלוח המוסד",
| 1153 || 1152 || 1151 || 1150 |                 "join": "התנגשות אחרי צירוף תלמידה"}[c.source]
| 1153 || 1152 || 1151 || 1150 |        out.append(_item("import_clash", c.id, f"{label}: {e.title} מול {other.title if other else ''}",
| 1153 || 1152 || 1151 || 1150 |                         f"{fmt_date(e.date)} · {len(c.student_ids or [])} תלמידות", link=f"/events/{e.id}",
| 1153 || 1152 || 1151 || 1150 |                         actions=["move", "keep"], created=c.created_at))
| 1153 || 1152 || 1151 || 1150 |    return out
| 1153 || 1152 || 1151 || 1150 |
| 1153 || 1152 || 1151 || 1150 |
| 1153 || 1152 || 1151 || 1150 |@dataclass(frozen=True)
| 1153 || 1152 || 1151 || 1150 |class Provider:
| 1153 || 1152 || 1151 || 1150 |    """ספק בקשות ממתינות: מחזיר את הפריטים מסוג אחד שממתינים למשתמשת."""
| 1153 || 1152 || 1151 || 1150 |    type: str
| 1153 || 1152 || 1151 || 1150 |    label: str
| 1153 || 1152 || 1151 || 1150 |    fn: Callable[[Session, User, set[int]], list[dict]]
| 1153 || 1152 || 1151 || 1150 |
| 1153 || 1152 || 1151 || 1150 |
| 1153 || 1152 || 1151 || 1150 |PROVIDERS: list[Provider] = []
| 1153 || 1152 || 1151 || 1150 |
| 1153 || 1152 || 1151 || 1150 |
| 1153 || 1152 || 1151 || 1150 |def register_provider(type_: str, label: str):
| 1153 || 1152 || 1151 || 1150 |    """רושם ספק חדש. אפשר כקריאה רגילה או כדקורטור. סוג שכבר רשום מוחלף (אותו מקום בסדר)."""
| 1153 || 1152 || 1151 || 1150 |    def deco(fn):
| 1153 || 1152 || 1151 || 1150 |        prov = Provider(type_, label, fn)
| 1153 || 1152 || 1151 || 1150 |        for i, p in enumerate(PROVIDERS):
| 1153 || 1152 || 1151 || 1150 |            if p.type == type_:
| 1153 || 1152 || 1151 || 1150 |                PROVIDERS[i] = prov
| 1153 || 1152 || 1151 || 1150 |                break
| 1153 || 1152 || 1151 || 1150 |        else:
| 1153 || 1152 || 1151 || 1150 |            PROVIDERS.append(prov)
| 1153 || 1152 || 1151 || 1150 |        return fn
| 1153 || 1152 || 1151 || 1150 |    return deco
| 1153 || 1152 || 1151 || 1150 |
| 1153 || 1152 || 1151 || 1150 |
| 1153 || 1152 || 1151 || 1150 |def unregister_provider(type_: str) -> None:
| 1153 || 1152 || 1151 || 1150 |    PROVIDERS[:] = [p for p in PROVIDERS if p.type != type_]
| 1153 || 1152 || 1151 || 1150 |
| 1153 || 1152 || 1151 || 1150 |
| 1153 || 1152 || 1151 || 1150 |for _t, _l, _f in [
| 1153 || 1152 || 1151 || 1150 |    ("approval", "אישור התנגשות", p_approvals),
| 1153 || 1152 || 1151 || 1150 |    ("postpone", "בקשת דחייה", p_postpone),
| 1153 || 1152 || 1151 || 1150 |    ("eligibility", "בקשות השלמה", p_eligibility),
| 1153 || 1152 || 1151 || 1150 |    ("eligibility_in_person", "בקשות השלמה – להגיע אלייך", p_eligibility_in_person),
| 1153 || 1152 || 1151 || 1150 |    ("makeup_change", "החלפת יום השלמה", p_makeup_changes),
| 1153 || 1152 || 1151 || 1150 |    ("draft", "מועד לא סופי", p_drafts),
| 1153 || 1152 || 1151 || 1150 |    ("missing_form", "טופס השלמה", p_missing_forms),
| 1153 || 1152 || 1151 || 1150 |    ("import_clash", "התנגשות מהלוח המיובא", p_import_clashes),
| 1153 || 1152 || 1151 || 1150 |]:
| 1153 || 1152 || 1151 || 1150 |    register_provider(_t, _l)(_f)
| 1153 || 1152 || 1151 || 1150 |
| 1153 || 1152 || 1151 || 1150 |
| 1153 || 1152 || 1151 || 1150 |def is_urgent(it: dict, limit: datetime | None = None) -> bool:
| 1153 || 1152 || 1151 || 1150 |    """דחוף: סומן כדחוף, או שמועד התגובה בעוד פחות מ-24 שעות (תוספת מסך הבית, אזור 1)."""
| 1153 || 1152 || 1151 || 1150 |    limit = limit or now() + timedelta(hours=24)
| 1153 || 1152 || 1151 || 1150 |    due = datetime.fromisoformat(it["due_at"]) if it["due_at"] else None
| 1153 || 1152 || 1151 || 1150 |    return bool(it["urgent"]) or (due is not None and due <= limit)
| 1153 || 1152 || 1151 || 1150 |
| 1153 || 1152 || 1151 || 1150 |
| 1153 || 1152 || 1151 || 1150 |def _sort_key(it: dict, limit: datetime):
| 1153 || 1152 || 1151 || 1150 |    due = datetime.fromisoformat(it["due_at"]) if it["due_at"] else None
| 1153 || 1152 || 1151 || 1150 |    if is_urgent(it, limit):
| 1153 || 1152 || 1151 || 1150 |        return (0, due or datetime.max, it["created_at"])
| 1153 || 1152 || 1151 || 1150 |    if due:
| 1153 || 1152 || 1151 || 1150 |        return (1, due, it["created_at"])
| 1153 || 1152 || 1151 || 1150 |    return (2, datetime.max, it["created_at"])
| 1153 || 1152 || 1151 || 1150 |
| 1153 || 1152 || 1151 || 1150 |
| 1153 || 1152 || 1151 || 1150 |def sort_items(items: list[dict]) -> list[dict]:
| 1153 || 1152 || 1151 || 1150 |    limit = now() + timedelta(hours=24)
| 1153 || 1152 || 1151 || 1150 |    return sorted(items, key=lambda it: _sort_key(it, limit))
| 1153 || 1152 || 1151 || 1150 |
| 1153 || 1152 || 1151 || 1150 |
| 1153 || 1152 || 1151 || 1150 |def group_items(items: list[dict]) -> list[dict]:
| 1153 || 1152 || 1151 || 1150 |    """מקבץ לפי סוג. בכל קבוצה הפריטים לפי דחיפות; הקבוצות לפי הפריט הדחוף ביותר שבהן.
| 1153 || 1152 || 1151 || 1150 |
| 1153 || 1152 || 1151 || 1150 |    `order` הוא מקום הספק ברישום, לתצוגה "לפי סוג" (הגדרת המיון של המרכזת).
| 1153 || 1152 || 1151 || 1150 |    """
| 1153 || 1152 || 1151 || 1150 |    limit = now() + timedelta(hours=24)
| 1153 || 1152 || 1151 || 1150 |    labels = {p.type: (i, p.label) for i, p in enumerate(PROVIDERS)}
| 1153 || 1152 || 1151 || 1150 |    by_type: dict[str, list[dict]] = {}
| 1153 || 1152 || 1151 || 1150 |    for it in sort_items(items):
| 1153 || 1152 || 1151 || 1150 |        by_type.setdefault(it["type"], []).append(it)
| 1153 || 1152 || 1151 || 1150 |    groups = []
| 1153 || 1152 || 1151 || 1150 |    for t, its in by_type.items():
| 1153 || 1152 || 1151 || 1150 |        order, label = labels.get(t, (len(labels), t))
| 1153 || 1152 || 1151 || 1150 |        groups.append({"type": t, "label": label, "order": order, "count": len(its),
| 1153 || 1152 || 1151 || 1150 |                       "urgent_count": sum(1 for it in its if is_urgent(it, limit)), "items": its})
| 1153 || 1152 || 1151 || 1150 |    groups.sort(key=lambda g: (_sort_key(g["items"][0], limit), g["order"]))
| 1153 || 1152 || 1151 || 1150 |    return groups
| 1153 || 1152 || 1151 || 1150 |
| 1153 || 1152 || 1151 || 1150 |
| 1153 || 1152 || 1151 || 1150 |def is_unavailable(db: Session, user: User) -> Availability | None:
| 1153 || 1152 || 1151 || 1150 |    return db.query(Availability).filter(Availability.user_id == user.id,
| 1153 || 1152 || 1151 || 1150 |                                         Availability.unavailable_until >= today()).first()
| 1153 || 1152 || 1151 || 1150 |
| 1153 || 1152 || 1151 || 1150 |
| 1153 || 1152 || 1151 || 1150 |def action_items(db: Session, user: User) -> list[dict]:
| 1153 || 1152 || 1151 || 1150 |    if not has_role(user, "coordinator"):
| 1153 || 1152 || 1151 || 1150 |        return []
| 1153 || 1152 || 1151 || 1150 |    ids = acting_ids(db, user)
| 1153 || 1152 || 1151 || 1150 |    if is_unavailable(db, user):
| 1153 || 1152 || 1151 || 1150 |        ids.discard(user.id)  # הכול אצל המחליפה
| 1153 || 1152 || 1151 || 1150 |        if not ids:
| 1153 || 1152 || 1151 || 1150 |            return []
| 1153 || 1152 || 1151 || 1150 |    items = []
| 1153 || 1152 || 1151 || 1150 |    for p in PROVIDERS:
| 1153 || 1152 || 1151 || 1150 |        if p.type == "draft" and user.id not in ids:
| 1153 || 1152 || 1151 || 1150 |            continue
| 1153 || 1152 || 1151 || 1150 |        items += p.fn(db, user, ids)
| 1153 || 1152 || 1151 || 1150 |    return sort_items(items)
| 1153 || 1152 || 1151 || 1150 |
| 1153 || 1152 || 1151 || 1150 |
| 1153 || 1152 || 1151 || 1150 |# ---------------- אזור 3: בקשות ששלחתי ----------------
| 1153 || 1152 || 1151 || 1150 |
| 1153 || 1152 || 1151 || 1150 |def sent_requests(db: Session, user: User) -> list[dict]:
| 1153 || 1152 || 1151 || 1150 |    out = []
| 1153 || 1152 || 1151 || 1150 |    for r in db.query(ApprovalRequest).filter(ApprovalRequest.requester_id == user.id,
| 1153 || 1152 || 1151 || 1150 |                                              ApprovalRequest.status == RequestStatus.pending).all():
| 1153 || 1152 || 1151 || 1150 |        appr = []
| 1153 || 1152 || 1151 || 1150 |        for d in r.decisions:
| 1153 || 1152 || 1151 || 1150 |            u = db.get(User, d.approver_id)
| 1153 || 1152 || 1151 || 1150 |            acting = db.get(User, d.acting_id) if d.acting_id and d.acting_id != d.approver_id else None
| 1153 || 1152 || 1151 || 1150 |            appr.append({"name": u.full_name, "phone": (acting or u).phone,
| 1153 || 1152 || 1151 || 1150 |                         "status": "אישרה" if d.decision == "approved" else "ממתינה",
| 1153 || 1152 || 1151 || 1150 |                         "substitute": acting.full_name if acting else None})
| 1153 || 1152 || 1151 || 1150 |        out.append({"id": r.id, "event_id": r.event_id, "title": r.event.title, "kind": REQ_KIND_LABEL[r.kind.value],
| 1153 || 1152 || 1151 || 1150 |                    "target": (r.new_value or {}).get("date") or r.event.date.isoformat(), "urgent": r.urgent,
| 1153 || 1152 || 1151 || 1150 |                    "due_at": r.due_at.isoformat(), "approvers": appr})
| 1153 || 1152 || 1151 || 1150 |    return out
| 1153 || 1152 || 1151 || 1150 |
| 1153 || 1152 || 1151 || 1150 |
| 1153 || 1152 || 1151 || 1150 |# ---------------- אזור 4: השבועיים הקרובים ----------------
| 1153 || 1152 || 1151 || 1150 |
| 1153 || 1152 || 1151 || 1150 |def my_scope_events(db: Session, user: User, start: date, end: date) -> list[Event]:
| 1153 || 1152 || 1151 || 1150 |    specs = my_specialization_ids(db, user)
| 1153 || 1152 || 1151 || 1150 |    q = db.query(Event).options(selectinload(Event.participants)).filter(Event.date.between(start, end))
| 1153 || 1152 || 1151 || 1150 |    evs = []
| 1153 || 1152 || 1151 || 1150 |    for e in q.all():
| 1153 || 1152 || 1151 || 1150 |        if e.status in (EventStatus.cancelled, EventStatus.rejected, EventStatus.expired):
| 1153 || 1152 || 1151 || 1150 |            continue
| 1153 || 1152 || 1151 || 1150 |        if e.status == EventStatus.draft and e.owner_id != user.id:
| 1153 || 1152 || 1151 || 1150 |            continue
| 1153 || 1152 || 1151 || 1150 |        mine = (e.group_type == GroupType.specialization and e.group_id in specs) or (
| 1153 || 1152 || 1151 || 1150 |            is_kodesh(user) and e.group_type in (GroupType.home_class, GroupType.institution))
| 1153 || 1152 || 1151 || 1150 |        if mine:
| 1153 || 1152 || 1151 || 1150 |            evs.append(e)
| 1153 || 1152 || 1151 || 1150 |    return evs
| 1153 || 1152 || 1151 || 1150 |
| 1153 || 1152 || 1151 || 1150 |
| 1153 || 1152 || 1151 || 1150 |def two_weeks(db: Session, user: User, days: int = 10) -> dict:
| 1153 || 1152 || 1151 || 1150 |    sd = SchoolDays(db)
| 1153 || 1152 || 1151 || 1150 |    start = today()
| 1153 || 1152 || 1151 || 1150 |    dates = []
| 1153 || 1152 || 1151 || 1150 |    cur = start
| 1153 || 1152 || 1151 || 1150 |    while len(dates) < days:
| 1153 || 1152 || 1151 || 1150 |        if sd.is_school_day(cur):
| 1153 || 1152 || 1151 || 1150 |            dates.append(cur)
| 1153 || 1152 || 1151 || 1150 |        cur += timedelta(days=1)
| 1153 || 1152 || 1151 || 1150 |    end = dates[-1]
| 1153 || 1152 || 1151 || 1150 |    span = [start + timedelta(days=i) for i in range((end - start).days + 1)]
| 1153 || 1152 || 1151 || 1150 |    evs = my_scope_events(db, user, start - timedelta(days=30), end + timedelta(days=30))
| 1153 || 1152 || 1151 || 1150 |    my_students = set().union(*[participant_ids(e) for e in evs]) if evs else set()
| 1153 || 1152 || 1151 || 1150 |    blocked = set()
| 1153 || 1152 || 1151 || 1150 |    # ימים חסומים ועומס – כמו המנוע: מבחנים שפורסמו וגם ממתינים לאישור, ומבחני השלמה (החלטה 1153)
| 1153 || 1152 || 1151 || 1150 |    for e in evs:
| 1153 || 1152 || 1151 || 1150 |        if e.type in EXAM_TYPES and e.status in engine.ACTIVE:
| 1153 || 1152 || 1151 || 1150 |            for i in range(1, e.blocked_before + 1):
| 1153 || 1152 || 1151 || 1150 |                blocked.add(sd.add(e.date, -i))
| 1153 || 1152 || 1151 || 1150 |            for i in range(1, e.blocked_after + 1):
| 1153 || 1152 || 1151 || 1150 |                blocked.add(sd.add(e.date, i))
| 1153 || 1152 || 1151 || 1150 |    subj = my_subject_ids(db, user)
| 1153 || 1152 || 1151 || 1150 |    off = {d.date: d for d in db.query(InstitutionDay).filter(InstitutionDay.date.between(start, end)).all()}
| 1153 || 1152 || 1151 || 1150 |    scores = engine.load_by_day(db, start, end, my_students)
| 1153 || 1152 || 1151 || 1150 |    days_out = []
| 1153 || 1152 || 1151 || 1150 |    for d in span:
| 1153 || 1152 || 1151 || 1150 |        day_evs = [e for e in evs if e.date == d]
| 1153 || 1152 || 1151 || 1150 |        score = scores.get(d, 0)
| 1153 || 1152 || 1151 || 1150 |        slots = []
| 1153 || 1152 || 1151 || 1150 |        for s in db.query(MakeupSlot).filter(MakeupSlot.date == d, MakeupSlot.status != SlotStatus.cancelled).all():
| 1153 || 1152 || 1151 || 1150 |            cnt = len([m for m in slot_examinees(db, s, (MRStatus.placed,))
| 1153 || 1152 || 1151 || 1150 |                       if m.debt.subject_id in subj])
| 1153 || 1152 || 1151 || 1150 |            if cnt:
| 1153 || 1152 || 1151 || 1150 |                slots.append({"id": s.id, "time": fmt_time(s.time), "count": cnt})
| 1153 || 1152 || 1151 || 1150 |        days_out.append({
| 1153 || 1152 || 1151 || 1150 |            "date": d.isoformat(), "school_day": sd.is_school_day(d), "holiday": off[d].name if d in off else None,
| 1153 || 1152 || 1151 || 1150 |            "blocked": d in blocked, "level": engine.load_level(score, len(my_students) or 1),
| 1153 || 1152 || 1151 || 1150 |            "events": [event_brief(db, e) for e in day_evs], "makeup_slots": slots,
| 1153 || 1152 || 1151 || 1150 |        })
| 1153 || 1152 || 1151 || 1150 |    return {"days": days_out}
| 1153 || 1152 || 1151 || 1150 |
| 1153 || 1152 || 1151 || 1150 |
| 1153 || 1152 || 1151 || 1150 |def event_brief(db: Session, e: Event) -> dict:
| 1153 || 1152 || 1151 || 1150 |    spec_color = None
| 1153 || 1152 || 1151 || 1150 |    if e.group_type == GroupType.specialization:
| 1153 || 1152 || 1151 || 1150 |        from ..models import Specialization
| 1153 || 1152 || 1151 || 1150 |        sp = db.get(Specialization, e.group_id)
| 1153 || 1152 || 1151 || 1150 |        spec_color = sp.color if sp else None
| 1153 || 1152 || 1151 || 1150 |    return {"id": e.id, "title": e.title, "type": e.type.value, "date": e.date.isoformat(), "time": fmt_time(e.time),
| 1153 || 1152 || 1151 || 1150 |            "status": e.status.value, "group": group_name(db, e.group_type, e.group_id), "color": spec_color,
| 1153 || 1152 || 1151 || 1150 |            "students": len(participant_ids(e)), "owner_id": e.owner_id, "moved": e.moved}
| 1153 || 1152 || 1151 || 1150 |
| 1153 || 1152 || 1151 || 1150 |
| 1153 || 1152 || 1151 || 1150 |# ---------------- אזור 5: תמונת מצב ----------------
| 1153 || 1152 || 1151 || 1150 |
| 1153 || 1152 || 1151 || 1150 |def counters(db: Session, user: User) -> list[dict]:
| 1153 || 1152 || 1151 || 1150 |    subj = my_subject_ids(db, user)
| 1153 || 1152 || 1151 || 1150 |    ids = acting_ids(db, user)
| 1153 || 1152 || 1151 || 1150 |    # אותה שאילתה כמו הרשימה /api/debts והדוח /reports/old-debts: גם חובות של מבחנים בלי מקצוע שהאירוע
| 1153 || 1152 || 1151 || 1150 |    # שלהם של המרכזת, והוותיקות לפי חודשים קלנדריים (החלטות 306, 975)
| 1153 || 1152 || 1151 || 1150 |    open_debts = scope_filter(db, user, db.query(Debt).join(Debt.event), subject_col=Debt.subject_id,
| 1153 || 1152 || 1151 || 1150 |                              owner_col=Event.owner_id).filter(Debt.status.in_(list(OPEN_DEBT)))
| 1153 || 1152 || 1151 || 1150 |    _, old_limit = old_duty_cutoff(db)
| 1153 || 1152 || 1151 || 1150 |    no_att = db.query(Event).filter(Event.owner_id.in_(ids), Event.date < today(), Event.status == EventStatus.published,
| 1153 || 1152 || 1151 || 1150 |                                    Event.type.in_(list(EXAM_TYPES)), Event.list_status == ListStatus.none).count()
| 1153 || 1152 || 1151 || 1150 |    from .makeup_sessions import missing_forms
| 1153 || 1152 || 1151 || 1150 |    mf = len({e.id for slot, e, c in missing_forms(db) if (e.subject_id in subj) or e.owner_id in ids})
| 1153 || 1152 || 1151 || 1150 |    return [
| 1153 || 1152 || 1151 || 1150 |        {"key": "debts", "label": "חובות השלמה פתוחות", "value": open_debts.count(), "link": "/coordinator/debts"},
| 1153 || 1152 || 1151 || 1150 |        {"key": "old_debts", "label": "מתוכן – ותיקות", "value": open_debts.filter(Debt.created_at < old_limit).count(),
| 1153 || 1152 || 1151 || 1150 |         "link": "/reports/old-debts"},
| 1153 || 1152 || 1151 || 1150 |        {"key": "no_attendance", "label": "מבחנים שעברו בלי נוכחות", "value": no_att, "link": "/coordinator/events?filter=no_attendance"},
| 1153 || 1152 || 1151 || 1150 |        {"key": "missing_forms", "label": "מבחנים קרובים בלי טופס השלמה", "value": mf, "link": "/coordinator/events?filter=missing_form"},
| 1153 || 1152 || 1151 || 1150 |    ]
| 1153 || 1152 || 1151 || 1150 |
| 1153 || 1152 || 1151 || 1150 |
| 1153 || 1152 || 1151 || 1150 |# ---------------- מזכירות: "מה מחכה לי היום" (M8, החלטות 850–859) ----------------
| 1153 || 1152 || 1151 || 1150 |
| 1153 || 1152 || 1151 || 1150 |def _s_lists(db: Session) -> list[dict]:
| 1153 || 1152 || 1151 || 1150 |    """חלק 1: רשימות שמחכות להזנה – נוכחות, רשימת מי שלא עברה (שני שלבי U1), ותוצאות של מועד השלמה שהתקיים."""
| 1153 || 1152 || 1151 || 1150 |    out: list[dict] = []
| 1153 || 1152 || 1151 || 1150 |    exams = db.query(Event).filter(Event.status == EventStatus.published, Event.type.in_(list(EXAM_TYPES)),
| 1153 || 1152 || 1151 || 1150 |                                   Event.date < today(), Event.list_status.in_([ListStatus.none, ListStatus.pending]))
| 1153 || 1152 || 1151 || 1150 |    for e in exams.order_by(Event.date, Event.id).all():
| 1153 || 1152 || 1151 || 1150 |        if not participant_ids(e):
| 1153 || 1152 || 1151 || 1150 |            continue
| 1153 || 1152 || 1151 || 1150 |        link = f"/events/{e.id}?tab=attendance"
| 1153 || 1152 || 1151 || 1150 |        due = datetime.combine(e.date, datetime.min.time())
| 1153 || 1152 || 1151 || 1150 |        if e.list_status == ListStatus.none:
| 1153 || 1152 || 1151 || 1150 |            out.append(_item("attendance", e.id, f"להזין נוכחות: {e.title}", fmt_date(e.date), link=link,
| 1153 || 1152 || 1151 || 1150 |                             due=due, actions=["open"]))
| 1153 || 1152 || 1151 || 1150 |        else:
| 1153 || 1152 || 1151 || 1150 |            out.append(_item("failed_list", e.id, f"להזין רשימת מי שלא עברה: {e.title}", fmt_date(e.date), link=link,
| 1153 || 1152 || 1151 || 1150 |                             due=due, actions=["open"], tag="נשלחה תזכורת" if e.list_secretary_reminded else None))
| 1153 || 1152 || 1151 || 1150 |    for s in db.query(MakeupSlot).filter(MakeupSlot.status == SlotStatus.held).order_by(MakeupSlot.date).all():
| 1153 || 1152 || 1151 || 1150 |        out.append(_item("makeup_results", s.id, f"להזין תוצאות של מועד השלמה: {fmt_date(s.date)} {fmt_time(s.time)}",
| 1153 || 1152 || 1151 || 1150 |                         ", ".join(x.name for x in s.subjects) or None, link=f"/slots/{s.id}", actions=["open"],
| 1153 || 1152 || 1151 || 1150 |                         due=datetime.combine(s.date, datetime.min.time())))
| 1153 || 1152 || 1151 || 1150 |    return out
| 1153 || 1152 || 1151 || 1150 |
| 1153 || 1152 || 1151 || 1150 |
| 1153 || 1152 || 1151 || 1150 |def _s_makeup_days(db: Session) -> list[dict]:
| 1153 || 1152 || 1151 || 1150 |    """חלק 2: ימי השלמה קרובים (עד makeups.missing_form_school_days ימי לימודים), עם מספר נבחנות וטפסים שחסרים."""
| 1153 || 1152 || 1151 || 1150 |    from .makeup_sessions import ASSIGNED, OPEN_SESSION, missing_forms
| 1153 || 1152 || 1151 || 1150 |    sd = SchoolDays(db)
| 1153 || 1152 || 1151 || 1150 |    window = app_settings.get("makeups.missing_form_school_days", db)
| 1153 || 1152 || 1151 || 1150 |    missing: dict[int, int] = {}
| 1153 || 1152 || 1151 || 1150 |    for slot, _e, _cnt in missing_forms(db):
| 1153 || 1152 || 1151 || 1150 |        missing[slot.id] = missing.get(slot.id, 0) + 1
| 1153 || 1152 || 1151 || 1150 |    out = []
| 1153 || 1152 || 1151 || 1150 |    for s in (db.query(MakeupSlot).filter(MakeupSlot.status.in_(list(OPEN_SESSION)), MakeupSlot.date >= today())
| 1153 || 1152 || 1151 || 1150 |              .order_by(MakeupSlot.date, MakeupSlot.time).all()):
| 1153 || 1152 || 1151 || 1150 |        if sd.between(today(), s.date) > window:
| 1153 || 1152 || 1151 || 1150 |            continue
| 1153 || 1152 || 1151 || 1150 |        n = len(slot_examinees(db, s, ASSIGNED))
| 1153 || 1152 || 1151 || 1150 |        miss = missing.get(s.id, 0)
| 1153 || 1152 || 1151 || 1150 |        out.append(_item("makeup_day", s.id, f"יום השלמה {fmt_date(s.date)} {fmt_time(s.time)}",
| 1153 || 1152 || 1151 || 1150 |                         f"{n} נבחנות" + (f" · חסר טופס ל-{miss} מבחנים" if miss else ""),
| 1153 || 1152 || 1151 || 1150 |                         link=f"/slots/{s.id}", actions=["open"], due=datetime.combine(s.date, datetime.min.time()),
| 1153 || 1152 || 1151 || 1150 |                         tag="חסר טופס" if miss else None, data={"examinees": n, "missing_forms": miss}))
| 1153 || 1152 || 1151 || 1150 |    return out
| 1153 || 1152 || 1151 || 1150 |
| 1153 || 1152 || 1151 || 1150 |
| 1153 || 1152 || 1151 || 1150 |def _s_overdue_requests(db: Session) -> list[dict]:
| 1153 || 1152 || 1151 || 1150 |    """חלק 3: בקשות שהמרכזת לא ענתה להן בזמן, והמזכירה רשאית לאשר במקומה (#154, החלטה 505)."""
| 1153 || 1152 || 1151 || 1150 |    from .approvals import secretary_may_approve
| 1153 || 1152 || 1151 || 1150 |    out = []
| 1153 || 1152 || 1151 || 1150 |    for r in db.query(ApprovalRequest).filter(ApprovalRequest.status == RequestStatus.pending).order_by(ApprovalRequest.due_at).all():
| 1153 || 1152 || 1151 || 1150 |        if not secretary_may_approve(db, r):
| 1153 || 1152 || 1151 || 1150 |            continue
| 1153 || 1152 || 1151 || 1150 |        waiting = [db.get(User, d.acting_id or d.approver_id) for d in r.decisions if d.decision is None]
| 1153 || 1152 || 1151 || 1150 |        names = [u.full_name for u in waiting if u is not None]
| 1153 || 1152 || 1151 || 1150 |        out.append(_item("overdue_approval", r.id, f"{r.requester.full_name} מבקשת {REQ_KIND_LABEL[r.kind.value]}: {r.event.title}",
| 1153 || 1152 || 1151 || 1150 |                         "ממתינה למענה של " + ", ".join(names) if names else None, urgent=r.urgent, due=r.due_at,
| 1153 || 1152 || 1151 || 1150 |                         link=f"/approvals/{r.id}", actions=["approve"], created=r.created_at))
| 1153 || 1152 || 1151 || 1150 |    return out
| 1153 || 1152 || 1151 || 1150 |
| 1153 || 1152 || 1151 || 1150 |
| 1153 || 1152 || 1151 || 1150 |# (מפתח, כותרת, קישור לרשימה המלאה, פונקציה). סדר החלקים במסך
| 1153 || 1152 || 1151 || 1150 |SECRETARY_SECTIONS: list[tuple[str, str, str, Callable[[Session], list[dict]]]] = [
| 1153 || 1152 || 1151 || 1150 |    ("lists", "רשימות שמחכות להזנה", "/board", _s_lists),
| 1153 || 1152 || 1151 || 1150 |    ("makeup_days", "ימי השלמה קרובים", "/makeup-sessions", _s_makeup_days),
| 1153 || 1152 || 1151 || 1150 |    ("overdue_requests", "בקשות שלא נענו בזמן", "/approvals", _s_overdue_requests),
| 1153 || 1152 || 1151 || 1150 |]
| 1153 || 1152 || 1151 || 1150 |
| 1153 || 1152 || 1151 || 1150 |
| 1153 || 1152 || 1151 || 1150 |def secretary_today(db: Session) -> dict:
| 1153 || 1152 || 1151 || 1150 |    sections: list[dict[str, Any]] = []
| 1153 || 1152 || 1151 || 1150 |    for key, title, link, fn in SECRETARY_SECTIONS:
| 1153 || 1152 || 1151 || 1150 |        items = fn(db)
| 1153 || 1152 || 1151 || 1150 |        sections.append({"key": key, "title": title, "link": link, "count": len(items), "items": items})
| 1153 || 1152 || 1151 || 1150 |    total = sum(int(s["count"]) for s in sections)
| 1153 || 1152 || 1151 || 1150 |    return {"sections": sections, "total": total, "empty": total == 0}
