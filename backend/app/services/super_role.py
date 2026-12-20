"""תפקיד-על מאשרת במקום מרכזת (R1 #201; open-questions ט32; החלטות 801–803).

נקודה אחת לכל סוגי הבקשות: אישור התנגשות (approvals), בקשת דחייה, בקשת השלמה (יום וסיבה) והחלפה או ביטול של
יום השלמה. הכללים:
- רק אישור. דחייה היא של המרכזת.
- רק כשהבקשה דחופה, או כשהמרכזת לא ענתה בזמן. אחרת 403.
- סיבה חובה (400). הסיבה נשמרת בהיסטוריה ונשלחת למרכזת, ולא מוצגת לתלמידה.
- המרכזת מקבלת הודעה מיד, וההיסטוריה נרשמת בשם בעלת התפקיד.
- אי אפשר לאשר בקשה שבעלת התפקיד שלחה בעצמה.
הביצוע עצמו נשאר במודול של כל בקשה (אותן פונקציות שהמרכזת מפעילה).
"""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime

from fastapi import HTTPException
from sqlalchemy.orm import Session

from ..clock import now
from ..models import (
    ApprovalRequest, Event, MakeupRequest, MRStatus, PostponeRequest, PostponeStatus, RequestStatus,
    SlotChangeRequest, User,
)
from ..security import bad, forbid
from . import app_settings, approvals
from . import makeup_placement as placement
from .after_exam import approver_for_list, decide_postpone
from .history import record
from .notify import notify
from .school_calendar import SchoolDays
from .util import REQ_KIND_LABEL, fmt_date

TOO_EARLY = "אפשר לאשר במקום המרכזת רק בקשה דחופה, או בקשה שהמרכזת לא ענתה עליה בזמן"
OWN_REQUEST = "אי אפשר לאשר בקשה ששלחת בעצמך"


@dataclass(frozen=True)
class Pending:
    """בקשה אחת שממתינה למרכזת, בצורה אחידה לכל הסוגים."""
    type: str
    id: int
    title: str
    subtitle: str
    created_at: datetime
    urgent: bool
    late: bool
    coordinators: list[User]
    requester_id: int | None
    history: tuple[str, int]
    link: str | None
    run: Callable[[User, str], None]


def answer_late(db: Session, created_at: datetime, urgent: bool, sd: SchoolDays | None = None) -> bool:
    """עבר זמן התגובה (approval.response_hours.*) בלי תשובה. לבקשות שאין להן יעד משלהן (החלטה 802)."""
    hours = app_settings.get("approval.response_hours.urgent" if urgent else "approval.response_hours.normal", db)
    return now() >= approvals.deadline_after(db, created_at, hours, sd)


def _urgent_by(db: Session, day: date | None, sd: SchoolDays) -> bool:
    return day is not None and approvals.is_auto_urgent(db, day, sd)


def _approval(db: Session, r: ApprovalRequest, sd: SchoolDays) -> Pending:
    waiting = {v.acting_id or v.approver_id for v in r.decisions if v.decision is None}
    return Pending(
        "approval", r.id, f"{REQ_KIND_LABEL.get(r.kind.value, r.kind.value)}: {r.event.title}",
        f"{r.requester.full_name} · {fmt_date(r.event.date)}", r.created_at, r.urgent,
        approvals.unanswered_in_time(r), [u for uid in sorted(waiting) if (u := db.get(User, uid))],
        r.requester_id, ("approval", r.id), approvals.request_link(r),
        lambda actor, reason: approvals.approve_instead(db, r, actor, reason))


def _postpone(db: Session, r: PostponeRequest, sd: SchoolDays) -> Pending:
    coord = approver_for_list(db, r.event)
    urgent = _urgent_by(db, r.event.date, sd)
    return Pending(
        "postpone", r.id, f"בקשת דחייה: {r.student.full_name}",
        f"{r.event.title} · {fmt_date(r.event.date)} · עילה: {r.reason}", r.created_at, urgent,
        answer_late(db, r.created_at, urgent, sd), [coord] if coord else [], r.submitted_by_id,
        ("postpone", r.id), f"/events/{r.event_id}",
        lambda actor, reason: decide_postpone(db, r, actor, True, None))


def _eligibility(db: Session, mr: MakeupRequest, sd: SchoolDays) -> Pending:
    day = mr.slot.date if mr.slot else None
    urgent = _urgent_by(db, day, sd)
    return Pending(
        "eligibility", mr.id, f"בקשת השלמה: {mr.debt.student.full_name}",
        mr.debt.event.title + (f" · יום ההשלמה {fmt_date(day)}" if day else "")
        + (f" · סיבה: {mr.request_reason}" if mr.request_reason else ""),
        mr.created_at, urgent, answer_late(db, mr.created_at, urgent, sd), placement.approvers(db, mr.debt),
        mr.opened_by_id, ("makeup_request", mr.id), None,
        lambda actor, reason: placement.decide(db, [mr], actor, True, None))


def _change(db: Session, cr: SlotChangeRequest, sd: SchoolDays) -> Pending:
    mr = cr.request
    slot = cr.new_slot or mr.slot
    day = slot.date if slot else None
    urgent = _urgent_by(db, day, sd)
    what = "החלפת יום השלמה" if cr.kind == "change" else "ביטול שיבוץ להשלמה"
    return Pending(
        "makeup_change", cr.id, f"{what}: {mr.debt.student.full_name}",
        mr.debt.event.title + (f" · {fmt_date(day)}" if day else ""), cr.created_at, urgent,
        answer_late(db, cr.created_at, urgent, sd), placement.approvers(db, mr.debt), None,
        ("makeup_request", mr.id), None, lambda actor, reason: placement.decide_change(db, cr, actor, True, None))


def _load(db: Session, type_: str, id_: int) -> Pending:
    sd = SchoolDays(db)
    if type_ == "approval" and (r := db.get(ApprovalRequest, id_)):
        if r.status == RequestStatus.pending:
            return _approval(db, r, sd)
    elif type_ == "postpone" and (p := db.get(PostponeRequest, id_)):
        if p.status == PostponeStatus.pending:
            return _postpone(db, p, sd)
    elif type_ == "eligibility" and (mr := db.get(MakeupRequest, id_)):
        if mr.status == MRStatus.awaiting_eligibility:
            return _eligibility(db, mr, sd)
    elif type_ == "makeup_change" and (cr := db.get(SlotChangeRequest, id_)):
        if cr.status == "pending":
            return _change(db, cr, sd)
    else:
        raise HTTPException(404, "הבקשה לא נמצאה")
    raise HTTPException(409, "הבקשה כבר טופלה")


def pending(db: Session, user: User) -> list[dict]:
    """כל הבקשות שממתינות למרכזות, בכל המקצועות. קודם מה שאפשר לאשר עכשיו, ואז לפי ותק."""
    sd = SchoolDays(db)
    rows = [_approval(db, r, sd) for r in db.query(ApprovalRequest).filter_by(status=RequestStatus.pending)]
    rows += [_postpone(db, r, sd) for r in db.query(PostponeRequest).join(Event).filter(
        PostponeRequest.status == PostponeStatus.pending)]
    rows += [_eligibility(db, r, sd) for r in db.query(MakeupRequest).filter_by(status=MRStatus.awaiting_eligibility)]
    rows += [_change(db, r, sd) for r in db.query(SlotChangeRequest).filter_by(status="pending")]
    out = [{"type": p.type, "id": p.id, "title": p.title, "subtitle": p.subtitle, "urgent": p.urgent, "late": p.late,
            "can_approve": (p.urgent or p.late) and p.requester_id != user.id,
            "coordinators": [u.full_name for u in p.coordinators], "created_at": p.created_at.isoformat(),
            "link": p.link} for p in rows]
    return sorted(out, key=lambda x: (not x["can_approve"], x["created_at"]))


def approve(db: Session, type_: str, id_: int, actor: User, reason: str | None) -> None:
    """אישור במקום המרכזת. בלי commit."""
    p = _load(db, type_, id_)
    if p.requester_id == actor.id:
        forbid(OWN_REQUEST)
    if not (p.urgent or p.late):
        forbid(TOO_EARLY)
    reason = (reason or "").strip()
    if not reason:
        bad("סיבה היא שדה חובה")
    coordinators = p.coordinators  # לפני הביצוע: אחריו כבר אין קולות פתוחים
    p.run(actor, reason)
    record(db, p.history[0], p.history[1], "אישור של תפקיד-על במקום המרכזת", actor=actor, approver=actor,
           reason=reason, new={"on_behalf_of": ", ".join(u.full_name for u in coordinators)})
    for u in coordinators:
        if u.id != actor.id:
            notify(db, u, "approved_by_super_role", f"{actor.full_name} אישרה במקומך: {p.title}",
                   body=f"{p.subtitle}\nסיבה: {reason}", link=p.link)
