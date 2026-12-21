"""תפקיד-על מאשרת או דוחה במקום מרכזת (R1 #201; open-questions ט32; החלטות 801–803).

נקודה אחת לכל סוגי הבקשות: אישור התנגשות (approvals), בקשת דחייה, בקשת השלמה (יום וסיבה) והחלפה או ביטול של
יום השלמה. הכללים:
- אישור או דחייה.
- רק כשהבקשה דחופה, או כשהמרכזת לא ענתה בזמן (בבקשת התנגשות: מאמצע זמן התגובה). אחרת 403.
- סיבה חובה (400). הסיבה נשמרת בהיסטוריה ונשלחת למרכזת, והתלמידה רואה רק את ההחלטה.
- המרכזת מקבלת הודעה מיד, וההיסטוריה נרשמת בשם בעלת התפקיד.
- אי אפשר להכריע בבקשה שבעלת התפקיד שלחה בעצמה.
הביצוע עצמו נשאר במודול של כל בקשה (אותן פונקציות שהמרכזת מפעילה).
"""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime

from fastapi import HTTPException
from sqlalchemy.orm import Session, selectinload

from ..clock import now
from ..models import (
    ApprovalDecision, ApprovalRequest, Availability, Debt, Event, MakeupRequest, MRStatus, PostponeRequest,
    PostponeStatus, RequestKind, RequestStatus, SlotChangeRequest, Subject, User,
)
from ..security import active_availabilities, bad, forbid
from . import app_settings, approvals
from . import makeup_placement as placement
from .after_exam import approver_for_list
from .postponements import decide as decide_postpone, handled_message
from .history import already_handled, record
from .notify import notify
from .school_calendar import SchoolDays
from .util import REQ_KIND_LABEL, fmt_date

TOO_EARLY = "אפשר להחליט במקום המרכזת רק בקשה דחופה, או בקשה שהמרכזת לא ענתה עליה בזמן"
OWN_REQUEST = "אי אפשר להחליט בבקשה ששלחת בעצמך"

HISTORY = {True: "אישור של תפקיד-על במקום המרכזת", False: "דחייה של תפקיד-על במקום המרכזת"}
NOT_APPROVED = "ניסיון אישור של תפקיד-על במקום המרכזת: הבקשה לא אושרה, כי המצב השתנה והיא בוטלה"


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
    submitters: set[int | None]
    history: tuple[str, int]
    link: str | None
    run: Callable[[User, bool, str], bool | None]  # False = ההחלטה לא בוצעה (בקשה שהתבטלה בבדיקה החוזרת)


def answer_late(db: Session, created_at: datetime, sd: SchoolDays | None = None) -> bool:
    """עבר זמן התגובה לבקשה רגילה. לבקשת דחייה ולהשלמה אין יעד משלהן, ולכן לפי ההגדרה הקיימת (החלטה 802)."""
    hours = app_settings.get("approval.response_hours.normal", db)
    return now() >= approvals.deadline_after(db, created_at, hours, sd)


def _approval(db: Session, r: ApprovalRequest, sd: SchoolDays) -> Pending:
    # מי שממתינים לה: המחליפה שעונה במקום (acting), או המאשרת עצמה. דרך הקשרים שכבר נטענו, ולא db.get לכל קול (FIX76)
    waiting = {(v.acting_id or v.approver_id): (v.acting if v.acting_id else v.approver)
               for v in r.decisions if v.decision is None}
    return Pending(
        "approval", r.id, f"{REQ_KIND_LABEL.get(r.kind.value, r.kind.value)}: {r.event.title}",
        f"{r.requester.full_name} · {fmt_date(approvals._target_date(r))}", r.created_at, r.urgent,
        approvals.half_time_passed(r), [u for uid in sorted(waiting) if (u := waiting[uid])],
        # מי שהגישה: המבקשת ומי שהקלידה בשמה (החלטה 1221). ביצירה – גם מי שהקלידה את האירוע
        {r.requester_id, r.typed_by_id, r.event.typed_by_id if r.kind == RequestKind.create else None},
        ("approval", r.id), approvals.request_link(r),
        lambda actor, ok, reason: approvals.decide_instead(db, r, actor, ok, reason))


def _postpone(db: Session, r: PostponeRequest, sd: SchoolDays) -> Pending:
    coord = approver_for_list(db, r.event)
    urgent = approvals.is_auto_urgent(db, r.event.date, sd)
    return Pending(
        "postpone", r.id, f"בקשת דחייה: {r.student.full_name}",
        f"{r.event.title} · {fmt_date(r.event.date)} · עילה: {r.reason}", r.created_at, urgent,
        answer_late(db, r.created_at, sd), [coord] if coord else [], {r.submitted_by_id},
        ("postpone", r.id), f"/events/{r.event_id}",
        lambda actor, ok, reason: decide_postpone(db, r, actor, ok, reason, private=True))


def _eligibility(db: Session, mr: MakeupRequest, sd: SchoolDays,
                 active: dict[int, Availability] | None = None) -> Pending:
    day = mr.slot.date if mr.slot else None
    urgent = placement.is_urgent(db, mr.slot, sd)
    return Pending(
        "eligibility", mr.id, f"בקשת השלמה: {mr.debt.student.full_name}",
        mr.debt.event.title + (f" · יום ההשלמה {fmt_date(day)}" if day else "")
        + (f" · סיבה: {mr.request_reason}" if mr.request_reason else ""),
        mr.created_at, urgent, answer_late(db, mr.created_at, sd), placement.approvers(db, mr.debt, active),
        {mr.opened_by_id}, ("makeup_request", mr.id), None,
        lambda actor, ok, reason: placement.decide(db, [mr], actor, ok, reason, private=True))


def _change(db: Session, cr: SlotChangeRequest, sd: SchoolDays,
            active: dict[int, Availability] | None = None) -> Pending:
    mr = cr.request
    slot = cr.new_slot or mr.slot
    day = slot.date if slot else None
    urgent = placement.is_urgent(db, slot, sd)
    what = "החלפת יום השלמה" if cr.kind == "change" else "ביטול שיבוץ להשלמה"
    return Pending(
        "makeup_change", cr.id, f"{what}: {mr.debt.student.full_name}",
        mr.debt.event.title + (f" · {fmt_date(day)}" if day else ""), cr.created_at, urgent,
        answer_late(db, cr.created_at, sd), placement.approvers(db, mr.debt, active), set(),
        ("makeup_request", mr.id), None,
        lambda actor, ok, reason: placement.decide_change(db, cr, actor, ok, reason))


def _handled(db: Session, type_: str, id_: int) -> str:
    """"הבקשה כבר טופלה על ידי X" לכל סוג (FIX70, החלטה 1421)."""
    if type_ == "approval":
        r = db.get(ApprovalRequest, id_)
        return already_handled(approvals.closed_by_name(db, r), approvals.STATUS_LABEL[r.status.value])
    if type_ == "postpone":
        return handled_message(db, db.get(PostponeRequest, id_))
    if type_ == "eligibility":
        return placement.eligibility_handled_message(db, db.get(MakeupRequest, id_))
    return placement.change_handled_message(db, db.get(SlotChangeRequest, id_))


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
    raise HTTPException(409, _handled(db, type_, id_))


def pending(db: Session, user: User) -> list[dict]:
    """כל הבקשות שממתינות למרכזות, בכל המקצועות. קודם מה שאפשר להחליט בו עכשיו, ואז לפי ותק."""
    # FIX76 (החלטה 1480): כל הקשרים שהשורות קוראות נטענים מראש בכמה שאילתות לכל סוג, ו-SchoolDays
    # וההיעדרויות הפעילות (שרשרת המחליפות) נטענים פעם אחת לכל המסך – ולא שאילתות לכל בקשה.
    sd = SchoolDays(db)
    active = active_availabilities(db)
    event_load = (selectinload(Event.subject).selectinload(Subject.coordinator), selectinload(Event.owner))
    approvals_q = db.query(ApprovalRequest).filter_by(status=RequestStatus.pending).options(
        selectinload(ApprovalRequest.event), selectinload(ApprovalRequest.requester),
        selectinload(ApprovalRequest.decisions).selectinload(ApprovalDecision.approver),
        selectinload(ApprovalRequest.decisions).selectinload(ApprovalDecision.acting))
    rows = [_approval(db, r, sd) for r in approvals_q]
    postpone_q = db.query(PostponeRequest).join(Event).filter(PostponeRequest.status == PostponeStatus.pending).options(
        selectinload(PostponeRequest.student), selectinload(PostponeRequest.event).options(*event_load))
    rows += [_postpone(db, r, sd) for r in postpone_q]
    debt_load = (selectinload(Debt.student), selectinload(Debt.event).options(*event_load),
                 selectinload(Debt.subject).selectinload(Subject.coordinator))
    eligibility_q = db.query(MakeupRequest).filter_by(status=MRStatus.awaiting_eligibility).options(
        selectinload(MakeupRequest.slot), selectinload(MakeupRequest.debt).options(*debt_load))
    rows += [_eligibility(db, r, sd, active) for r in eligibility_q]
    change_q = db.query(SlotChangeRequest).filter_by(status="pending").options(
        selectinload(SlotChangeRequest.new_slot),
        selectinload(SlotChangeRequest.request).options(selectinload(MakeupRequest.slot),
                                                        selectinload(MakeupRequest.debt).options(*debt_load)))
    rows += [_change(db, r, sd, active) for r in change_q]
    out = [{"type": p.type, "id": p.id, "title": p.title, "subtitle": p.subtitle, "urgent": p.urgent, "late": p.late,
            "can_decide": (p.urgent or p.late) and user.id not in p.submitters,
            "coordinators": [u.full_name for u in p.coordinators], "created_at": p.created_at.isoformat(),
            "link": p.link} for p in rows]
    return sorted(out, key=lambda x: (not x["can_decide"], x["created_at"]))


def decide(db: Session, type_: str, id_: int, actor: User, approve: bool, reason: str | None) -> dict:
    """אישור או דחייה במקום המרכזת. בלי commit.
    מחזירה את התוצאה: approved, ‏rejected, או cancelled כשהבדיקה החוזרת (F5) ביטלה את הבקשה במקום לאשר.
    בביטול אין "אישור" בהיסטוריה ואין "אישרה במקומך": כולן כבר קיבלו הודעה שהבקשה בוטלה (החלטות 502, 1001)."""
    if type_ == "approval":
        approvals.lock_decisions(db)  # לפני הבדיקה: המרכזת אולי עונה באותו רגע (החלטה 1220)
    p = _load(db, type_, id_)
    if actor.id in p.submitters:
        forbid(OWN_REQUEST)
    if not (p.urgent or p.late):
        forbid(TOO_EARLY)
    reason = (reason or "").strip()
    if not reason:
        bad("סיבה היא שדה חובה")
    coordinators = p.coordinators  # לפני הביצוע: אחריו כבר אין קולות פתוחים
    on_behalf = {"on_behalf_of": ", ".join(u.full_name for u in coordinators)}
    if p.run(actor, approve, reason) is False:
        req = db.get(ApprovalRequest, id_)
        stale = req.close_reason if req else None
        record(db, p.history[0], p.history[1], NOT_APPROVED, actor=actor, reason=reason,
               new={**on_behalf, "stale": stale})
        return {"status": "cancelled", "reason": stale}
    record(db, p.history[0], p.history[1], HISTORY[approve], actor=actor, approver=actor,
           reason=reason, new=on_behalf)
    for u in coordinators:
        if u.id != actor.id:
            notify(db, u, "decided_by_super_role", f"{actor.full_name} {"אישרה" if approve else "דחתה"} במקומך: {p.title}",
                   body=f"{p.subtitle}\nסיבה: {reason}", link=p.link)
    return {"status": "approved" if approve else "rejected", "reason": None}
