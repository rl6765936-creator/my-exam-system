"""אירועים, לוח מרכזי, לוח עומס, בקשות אישור (משימות 017–018, 059–087)."""
from datetime import date as Date, time as Time
from typing import Protocol

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from pydantic import BaseModel, ConfigDict
from sqlalchemy import or_
from sqlalchemy.orm import Session, object_session, selectinload

from ..clock import today
from ..db import get_db
from ..models import (
    EVENT_DELETABLE, EXAM_TYPES, ApprovalRequest, Clash, Debt, Event, EventFile, EventParticipant, EventStatus, EventType,
    GroupType, History, HomeClass, Note, Role, Specialization, Student, Subject, User,
)
from ..security import (
    STAFF, WORKERS, acting_for, acting_ids, bad, manage_scope, manageable_events, can_manage_event, can_use_group, forbid, full_event_view, has_role, is_kodesh, is_secretary, my_subject_ids, require_roles,
    NOT_ASSIGNED, created_on_behalf, secretary_serves,
    require_visible_event,
)
from ..serializers import event_out
from ..services import clash as engine
from ..services import create_flow
from ..services import events as svc
from ..services import event_edit
from ..services.files import save_upload
from ..services import app_settings, approvals, chain, published_changes
from ..services.groups import addable_ids, addable_students, build_participants, participant_ids
from ..services.history import ENTITY_TYPES, record
from ..services.history import can_view as can_view_history
from ..services.history import entries as history_entries
from ..services.history_view import action as history_action
from ..services.history_view import changes as history_changes
from ..services.notify import notify
from ..services.util import ATT_LABEL, fmt_date

router = APIRouter()


class EventIn(BaseModel):
    type: EventType
    title: str
    subject_id: int | None = None
    group_type: GroupType
    group_id: int | None = None
    date: Date
    time: Time
    prep_start: Date | None = None
    duration_minutes: int | None = None
    teacher_name: str | None = None
    description: str | None = None
    internal_notes: str | None = None
    fixed: bool | None = None  # חובה (חוץ ממבחן חיצוני, שהוא קבוע אוטומטית). נבדק ב-normalize_fields
    blocked_before: int | None = None  # חובה במבחן
    blocked_after: int | None = None  # ברירת מחדל 0
    postponable: bool = False
    max_postpone_days: int | None = None
    allow_advance: bool = False
    max_advance_days: int | None = None  # U3: ריק = בלי הגבלה
    partial_class: bool = False  # U3: מבחן לחלק מהכיתה
    exclude_ids: list[int] = []
    add_ids: list[int] = []
    on_behalf_of: int | None = None
    draft: bool = False
    send_request: bool = False
    urgent: bool = False
    confirm_load: bool = False
    confirm_friday: bool = False  # FIX36: אישור מפורש של "מקרה חריג" – מבחן ביום שישי (החלטה 1060)


FIELDS = ["type", "title", "subject_id", "group_type", "group_id", "date", "time", "prep_start", "duration_minutes",
          "teacher_name", "description", "internal_notes", "fixed", "blocked_before", "blocked_after", "postponable",
          "max_postpone_days", "allow_advance", "max_advance_days", "partial_class"]




def _resolve_owner(db: Session, user: User, body: EventIn) -> tuple[User, User | None]:
    return _owner_for(db, user, body.on_behalf_of)


def _owner_for(db: Session, user: User, on_behalf_of: int | None) -> tuple[User, User | None]:
    """בשם מי האירוע: מרכזת – בשמה; מזכירה – רק בשם מרכזת שבחרה. מחזיר (בעלת האירוע, מי הקלידה)."""
    if on_behalf_of and is_secretary(user):
        owner = db.get(User, on_behalf_of)
        # FIX57 (#325): לא בשם מרכזת לא פעילה – היא לא יכולה להתחבר, לאשר התנגשויות או לנהל את הרשימה
        if owner is None or not owner.has(Role.coordinator) or not owner.active:
            bad("יש לבחור מרכזת")
        if owner.id != user.id and not secretary_serves(db, user, owner.id):
            forbid(NOT_ASSIGNED)  # U5 (#412): מזכירה פועלת רק בשם המרכזות ששויכו אליה
        return owner, user
    if has_role(user, Role.coordinator):
        return user, None
    if is_secretary(user):
        bad("מזכירה יוצרת אירוע רק בשם מרכזת")
    forbid()


ADD_OUT_OF_SCOPE = "אפשר להוסיף רק תלמידות מקבוצות שבאחריות המרכזת"


def _check_selectable(db: Session, body, existing: Event | None) -> None:
    """מקצוע או התמחות שהורדו מהבחירה (החלטה 1431) לא נבחרים למבחן חדש. מבחן קיים שכבר משויך אליהם נשאר כמו שהוא,
    ואפשר לערוך אותו."""
    if body.subject_id and not (existing and existing.subject_id == body.subject_id):
        subj = db.get(Subject, body.subject_id)
        if subj is not None and not subj.active:
            bad(f"המקצוע {subj.name} הורד מהבחירה")
    if (body.group_type == GroupType.specialization and body.group_id
            and not (existing and existing.group_type == GroupType.specialization
                     and existing.group_id == body.group_id)):
        spec = db.get(Specialization, body.group_id)
        if spec is not None and not spec.active:
            bad(f"ההתמחות {spec.name} הורדה מהבחירה")


class ScopeFields(Protocol):
    """השדות ש-_validate_scope בודקת: גם EventIn וגם הקלט של "מצאי לי יום" (conflicts.FindDayIn, U4)."""
    type: EventType
    subject_id: int | None
    group_type: GroupType
    group_id: int | None
    add_ids: list[int]


def _validate_scope(db: Session, owner: User, body: ScopeFields, existing: Event | None = None) -> None:
    _check_selectable(db, body, existing)
    if not can_use_group(db, owner, body.group_type, body.group_id, body.type):
        forbid("אי אפשר ליצור אירוע לקבוצה שאינה באחריות המרכזת")
    if body.subject_id and body.subject_id not in my_subject_ids(db, owner):
        subj = db.get(Subject, body.subject_id)
        if not (subj and subj.is_kodesh and is_kodesh(owner)):
            forbid("המקצוע אינו באחריות המרכזת")
    if body.add_ids and set(body.add_ids) - addable_ids(db, owner, body.type):
        forbid(ADD_OUT_OF_SCOPE)


def _analysis(db: Session, user: User, e: Event, findings, on_date: Date | None = None, allowed=None) -> dict:
    """תצוגת ההתנגשות (create_flow.report): שמות רק של התלמידות של בעלת האירוע, גם כשמזכירה מקלידה."""
    p = engine.ProposedEvent.from_event(e, on_date=on_date)
    return create_flow.report(db, e.owner, p, findings, allowed=allowed)


def _notify_on_behalf(db: Session, owner: User, typed_by: User | None, e: Event, created: bool) -> None:
    """מזכירה (או מחליפה) יצרה או ערכה אירוע בשם המרכזת: המרכזת מקבלת הודעה בסיכום היומי (עסקי §5.1.6)."""
    if typed_by is None:
        return
    what = "נוצר בשמך" if created else "עודכן בשמך"
    notify(db, owner, "on_behalf", f"אירוע {what} על ידי {typed_by.full_name}: {e.title}",
           body=fmt_date(e.date), link=f"/events/{e.id}", channels=("digest",))


def _create_or_check(db: Session, user: User, body: EventIn, existing: Event | None = None) -> dict:
    owner, typed_by = (existing.owner, (user if user.id != existing.owner_id else None)) if existing else _resolve_owner(db, user, body)
    data = svc.normalize_fields(body.model_dump())
    _validate_scope(db, owner, body, existing)
    svc.check_not_past(body.type, body.date)  # QA399 (#399)
    svc.check_school_day(db, body.type, body.date)
    # FIX36 (#289): מבחן ביום שישי רק במקרה חריג – לא נשמר בלי אישור מפורש. מועד לא סופי נשמר, והאישור נדרש בפרסום
    exc = None if body.draft else svc.exceptional_day(db, body.type, body.date)
    if exc and not body.confirm_friday:
        db.rollback()
        return {"saved": False, "status": "exceptional_day", "exceptional_day": exc}
    if existing is None:
        e = Event(owner_id=owner.id, typed_by_id=(typed_by or owner).id, status=EventStatus.draft)
        db.add(e)
    else:
        e = existing
        e.participants.clear()
        db.flush()
    for f in FIELDS:
        setattr(e, f, data[f])
    db.flush()
    build_participants(db, e, set(body.exclude_ids), set(body.add_ids))
    db.flush()
    if body.draft:
        e.status = EventStatus.draft
        record(db, "event", e.id, "יצירה כמועד לא סופי" if existing is None else "עריכה", actor=owner, typed_by=typed_by)
        _notify_on_behalf(db, owner, typed_by, e, existing is None)
        notify(db, owner, "draft_saved", f"קבעת מועד לא סופי ל{e.title}", body="כדאי לברר ולאשר",
               link=f"/events/{e.id}")
        db.commit()
        return {"saved": True, "status": "draft", "event": event_out(db, user, e)}
    findings = svc.check_event(db, e)
    a = _analysis(db, user, e, findings)
    other_approvers = svc.approvers_needed(findings, owner)
    # E3: התנגשות (גם עם אירוע של המרכזת עצמה) – לא נשמר, ומוחזרת תצוגת ההתנגשות. send_request הוא
    # נקודת החיבור של בקשת האישור (#154, E4)
    if a["has_clash"] and not body.send_request:
        db.rollback()
        return {"saved": False, **a}
    if a["load_only"] and not body.confirm_load:
        db.rollback()
        return {"saved": False, **a}
    record(db, "event", e.id, "יצירה" if existing is None else "עריכה לפני פרסום", actor=owner, typed_by=typed_by,
           new=svc.creation_snapshot(e))
    if exc:
        svc.record_exceptional_day(db, e, e.date, owner, typed_by)
    _notify_on_behalf(db, owner, typed_by, e, existing is None)
    if other_approvers:
        e.status = EventStatus.pending_approval
        req = svc.create_request(db, event=e, kind=svc.RequestKind.create, findings=findings, requester=owner,
                                 reason=None, urgent_flag=body.urgent, typed_by=typed_by)
        svc.notify_draft_owners(db, e)  # ממתין לאישור כבר נספר במנוע – "תופס את היום"
        db.commit()
        return {**a, "saved": True, "status": "pending_approval", "request_id": req.id, "event": event_out(db, user, e)}
    approvals.record_self_approval(db, e, findings, owner, typed_by)  # התנגשות עם אירוע שלה – מאשרת במקום (E4)
    svc.publish(db, e, owner)
    db.commit()
    return {**a, "saved": True, "status": "published", "event": event_out(db, user, e)}


@router.post("/events")
def create_event(body: EventIn, user: User = Depends(require_roles(*WORKERS)), db: Session = Depends(get_db)):
    return _create_or_check(db, user, body)


def _get_event(db: Session, eid: int, with_students: bool = False) -> Event:
    """with_students – גם התלמידות וכיתות האם של המשתתפות בשאילתה אחת (המסך המלא, FIX77, החלטה 1490)."""
    part = selectinload(Event.participants)
    if with_students:
        part = part.selectinload(EventParticipant.student).selectinload(Student.home_class)
    e = db.query(Event).options(part).get(eid)
    if e is None:
        raise HTTPException(404, "האירוע לא נמצא")
    return e


def _visible(db: Session, user: User, e: Event) -> None:
    """טיוטה פרטית של אחרת: 404 (security.require_visible_event)."""
    require_visible_event(user, e)


def _manage(db: Session, user: User, e: Event) -> User | None:
    """בדיקת ניהול לכל פעולה על אירוע: קודם נראות (טיוטה פרטית של אחרת – 404, החלטה 985), ואז
    can_manage_event (403). מחזיר typed_by (אם מזכירה פועלת בשם מרכזת)."""
    _visible(db, user, e)
    if not can_manage_event(db, user, e):
        if is_secretary(user) and created_on_behalf(e):
            forbid(NOT_ASSIGNED)  # U5 (#412): אירוע בשם מרכזת שלא שויכה למזכירה הזו
        forbid("רק המרכזת האחראית רשאית לשנות את האירוע")
    return user if user.id != e.owner_id else None


def _acting(db: Session, user: User, e: Event) -> tuple[User, User | None]:
    """(בשם מי נרשם השינוי, מי הקלידה – רק כשזו מישהי אחרת), החלטות 535, 1580."""
    actor = acting_for(db, user, e)
    return actor, user if user.id != actor.id else None


@router.get("/events/{eid}")
def get_event(eid: int, user: User = Depends(require_roles(*STAFF)), db: Session = Depends(get_db)):
    e = _get_event(db, eid, with_students=True)
    _visible(db, user, e)
    d = event_out(db, user, e)
    if d["full"]:
        reqs = db.query(ApprovalRequest).filter_by(event_id=e.id).order_by(ApprovalRequest.id.desc()).all()
        d["requests"] = [{
            "id": r.id, "kind": r.kind.value, "status": r.status.value, "urgent": r.urgent, "due_at": r.due_at.isoformat(),
            "requester": r.requester.full_name, "requester_id": r.requester_id, "new_value": r.new_value, "reason": r.reason,
            "approvers": [{"name": d.approver.full_name, "phone": (d.acting or d.approver).phone,
                           "substitute": d.acting.full_name if d.acting and d.acting_id != d.approver_id else None,
                           "decision": d.decision, "note": d.note} for d in r.decisions],
        } for r in reqs]
        d["notes"] = [{"author": n.author.full_name, "text": n.text, "created_at": n.created_at.isoformat()}
                      for n in db.query(Note).filter_by(target_type="event", target_id=e.id).all()]
    return d


@router.put("/events/{eid}")
def edit_before_publish(eid: int, body: EventIn, user: User = Depends(require_roles(*WORKERS)), db: Session = Depends(get_db)):
    """עריכה מלאה לפני הפרסום. עריכה של אירוע ממתין מבטלת את הבקשה הישנה ומריצה בדיקה מחדש (076)."""
    approvals.lock_decisions(db)  # מאשרת אולי עונה באותו רגע: הסטטוס נבדק אחרי שההחלטה שלה נשמרה (החלטה 1220)
    e = _get_event(db, eid)
    _manage(db, user, e)
    if e.status not in (EventStatus.draft, EventStatus.pending_approval, EventStatus.rejected, EventStatus.expired):
        bad("אחרי הפרסום משנים רק פרטים, או דרך שינוי תאריך / ביטול / רשימה")
    approvals.cancel_for_edit(db, e, user)  # הבקשה הישנה מתבטלת, והבדיקה רצה מחדש (E4)
    return _create_or_check(db, user, body, existing=e)


@router.delete("/events/{eid}")
def delete_before_publish(eid: int, user: User = Depends(require_roles(*WORKERS)), db: Session = Depends(get_db)):
    """מחיקה רק לפני פרסום (טכנולוגי §4). אחרי פרסום – ביטול, שהוא שינוי סטטוס."""
    approvals.lock_decisions(db)  # כמו בעריכה (החלטה 1220)
    e = _get_event(db, eid)
    typed_by = _manage(db, user, e)
    if e.status not in EVENT_DELETABLE:
        raise HTTPException(409, {"code": "event_published",
                                  "message_he": "אירוע שפורסם לא מוחקים. אפשר לבטל אותו",
                                  "details": {"status": e.status.value}})
    if db.query(Debt.id).filter(Debt.event_id == e.id).first() is not None:
        # מבחן קודש שממתין לאישור, ושרשרת העבירה ממנו תלמידות להשלמה: לא מוחקים חובות בשקט (החלטה 1291)
        raise HTTPException(409, {"code": "event_has_duties",
                                  "message_he": "אי אפשר למחוק: כבר נפתחו לתלמידות חובות השלמה על המבחן הזה"})
    record(db, "event", e.id, "מחיקה", actor=e.owner, typed_by=typed_by,
           old={**svc.creation_snapshot(e), "status": e.status})
    # FIX70 (#358): מזכירה (או השותפה לקודש) מחקה בשם המרכזת – המרכזת יודעת. בלי קישור: האירוע נמחק
    svc.notify_owner_of_change(db, e, e.owner, typed_by, "מחקה", fmt_date(e.date), link=None)
    db.delete(e)
    db.commit()
    return {"ok": True}


class PublishDraftIn(BaseModel):
    send_request: bool = False
    urgent: bool = False
    confirm_load: bool = False
    confirm_friday: bool = False  # FIX36 (החלטה 1060)


@router.post("/events/{eid}/publish")
def publish_draft(eid: int, body: PublishDraftIn, user: User = Depends(require_roles(*WORKERS)), db: Session = Depends(get_db)):
    """"לאשר ולפרסם" מועד לא סופי: בדיקה רגילה."""
    approvals.lock_decisions(db)  # הסטטוס נקרא אחרי שפעולה מקבילה נשמרה (החלטה 1380)
    e = _get_event(db, eid)
    typed_by = _manage(db, user, e)
    if e.status not in (EventStatus.draft, EventStatus.rejected, EventStatus.expired):
        bad("האירוע אינו טיוטה")
    svc.check_not_past(e.type, e.date)  # QA399 (#399): טיוטה שהתאריך שלה עבר בינתיים לא מתפרסמת
    svc.check_school_day(db, e.type, e.date)  # FIX23 (#264): היום של הטיוטה הפך בינתיים לחג או לחופשה
    exc = svc.exceptional_day(db, e.type, e.date)  # FIX36: מבחן ביום שישי – רק באישור מפורש
    if exc and not body.confirm_friday:
        return {"saved": False, "status": "exceptional_day", "exceptional_day": exc}
    findings = svc.check_event(db, e)
    a = _analysis(db, user, e, findings)
    others = svc.approvers_needed(findings, e.owner)
    if a["has_clash"] and not body.send_request:  # כמו ביצירה (נקודת החיבור ל-E4)
        return {"saved": False, **a}
    if a["load_only"] and not body.confirm_load:
        return {"saved": False, **a}
    if exc:
        svc.record_exceptional_day(db, e, e.date, e.owner, user if user.id != e.owner_id else None)
    if others:
        e.status = EventStatus.pending_approval
        req = svc.create_request(db, event=e, kind=svc.RequestKind.create, findings=findings, requester=e.owner,
                                 reason=None, urgent_flag=body.urgent, typed_by=typed_by)
        svc.notify_draft_owners(db, e)
        db.commit()
        return {**a, "saved": True, "status": "pending_approval", "request_id": req.id}
    approvals.record_self_approval(db, e, findings, e.owner, typed_by)
    svc.publish(db, e, e.owner)
    db.commit()
    return {**a, "saved": True, "status": "published"}


class DetailsIn(BaseModel):
    title: str | None = None
    description: str | None = None
    duration_minutes: int | None = None
    teacher_name: str | None = None
    internal_notes: str | None = None
    time: Time | None = None
    notify_students: bool = True  # התיבה "לעדכן את התלמידות", מסומנת כברירת מחדל (עסקי §12 #8)
    model_config = ConfigDict(extra="allow")  # שדה אחר (תאריך, קבוצה...) – 400 עם field_not_editable (החלטה 525)


@router.patch("/events/{eid}/details")
def edit_after_publish(eid: int, body: DetailsIn, user: User = Depends(require_roles(*WORKERS)), db: Session = Depends(get_db)):
    """תיקון פרטים אחרי הפרסום: שם, תיאור, משך, מורה, הערות, ושעה באותו יום (077, services/event_edit)."""
    approvals.lock_decisions(db)  # הסטטוס נקרא אחרי שפעולה מקבילה נשמרה (החלטה 1380)
    e = _get_event(db, eid)
    _manage(db, user, e)
    if body.model_extra:
        event_edit.not_editable_error(body.model_extra)
    sent = {f: getattr(body, f) for f in body.model_fields_set if f != "notify_students"}
    actor, typed_by = _acting(db, user, e)
    res = event_edit.fix_details(db, e, sent, actor=actor, typed_by=typed_by, notify_students=body.notify_students)
    if res["new"]:
        db.commit()
    return event_out(db, user, e)


# ---------------- שינוי תאריך ושרשרת ----------------

class DateIn(BaseModel):
    date: Date
    reason: str | None = None
    send_request: bool = False
    urgent: bool = False
    confirm_friday: bool = False  # FIX36: הזזה ליום שישי – רק באישור מפורש (החלטה 1060)


def _kodesh_approvers(e: Event, kodesh: list[dict]) -> set[int]:
    """מרכזות הקודש שצריכות לאשר הזזה רגילה (FIX69). מבחן חיצוני: אין בקשת אישור (הצעת 18.12 §6.1)."""
    if e.type == EventType.external_exam or e.owner_id is None:
        return set()
    return chain.kodesh_approvers(kodesh, e.owner_id)


def _kodesh_view(e: Event, a: dict, kodesh: list[dict]) -> dict:
    """FIX69: מבחני הקודש ביום החדש, האם צריך בקשת אישור (גם בלי התנגשות של ממש), וממי."""
    others = _kodesh_approvers(e, kodesh)
    names = {k["coordinator"] or "" for k in kodesh if k["coordinator_id"] in others}
    return {"kodesh_makeups": kodesh, "needs_request": bool(a["has_clash"] or others),
            "needs_approval_from": sorted({*a["needs_approval_from"], *names})}


@router.post("/events/{eid}/change-date/preview")
def change_date_preview(eid: int, body: DateIn, user: User = Depends(require_roles(*WORKERS)), db: Session = Depends(get_db)):
    e = _get_event(db, eid)
    _manage(db, user, e)
    imp = svc.change_date_impact(db, e, body.date)
    findings = imp.pop("findings")
    a = _analysis(db, user, e, findings, on_date=body.date, allowed=svc.date_rules_checker(db, e))
    chains = chain.preview(db, e, body.date) if a["has_clash"] and chain.movable(e) else []
    explanation = chain.explain_none(db, e, body.date) if a["has_clash"] and not chains else None
    # FIX69: הזזה רגילה ליום של מבחן קודש – מי עוברת להשלמה, ומרכזת הקודש צריכה לאשר (החלטה 1390)
    kodesh = chain.kodesh_for_move(db, e, body.date)
    a.update(_kodesh_view(e, a, kodesh))
    return {**imp, **a, "chains": chains, "chain_ceiling": app_settings.get("chain.max_swaps", db),
            "chain_explanation": explanation,
            "exceptional_day": svc.exceptional_day(db, e.type, body.date),
            **published_changes.count_student_requests(db, e),
            "makeups_on_new_day": len(published_changes.makeups_on_day_of(db, e, body.date))}


@router.post("/events/{eid}/change-date")
def change_date(eid: int, body: DateIn, user: User = Depends(require_roles(*WORKERS)), db: Session = Depends(get_db)):
    approvals.lock_decisions(db)  # הסטטוס נקרא אחרי שפעולה מקבילה נשמרה (החלטה 1380)
    e = _get_event(db, eid)
    _manage(db, user, e)
    actor, typed_by = _acting(db, user, e)
    approvals.assert_unlocked(db, e)
    if e.status != EventStatus.published:
        bad("שינוי תאריך רק לאירוע שפורסם. לפני הפרסום עורכים את האירוע")
    if not (body.reason or "").strip():
        bad("סיבה היא שדה חובה")
    err = svc.date_rules_error(db, e, body.date)
    if err:
        bad(err)
    exc = svc.exceptional_day(db, e.type, body.date)
    if exc and not body.confirm_friday:
        return {"saved": False, "status": "exceptional_day", "exceptional_day": exc}
    findings = svc.check_event(db, e, on_date=body.date)
    requester = e.owner  # קובעת מי מאשרת, גם כשמרכזת אחרת פעלה (החלטה 1580)
    # FIX69: מבחן קודש באותו יום – התלמידות המשותפות עוברות להשלמה שלו, כמו בשרשרת (החלטות 834, 1390)
    kodesh = chain.kodesh_for_move(db, e, body.date)
    # מבחן חיצוני שהגוף החיצוני הזיז: אין למי לחסום, ולכן אין בקשת אישור. המרכזות של מבחנים שנפגעים מקבלות הודעה
    others = (set() if e.type == EventType.external_exam
              else svc.approvers_needed(findings, requester) | _kodesh_approvers(e, kodesh))
    if others:
        if not body.send_request:
            a = _analysis(db, user, e, findings, on_date=body.date, allowed=svc.date_rules_checker(db, e))
            return {"saved": False, **a, **_kodesh_view(e, a, kodesh)}
        if exc:
            svc.record_exceptional_day(db, e, body.date, actor, typed_by)
        req = svc.create_request(db, event=e, kind=svc.RequestKind.date, findings=findings, requester=requester,
                                 reason=body.reason, urgent_flag=body.urgent, old={"date": e.date.isoformat()},
                                 new={"date": body.date.isoformat()}, target_date=body.date, typed_by=typed_by,
                                 approver_ids=others, sent_actor=actor)
        if kodesh:
            chain.attach_single_move(db, req, e, body.date, kodesh)
        if typed_by is not None or actor.id != requester.id:
            # FIX70 (#358): בקשה שמישהי אחרת שלחה – בעלת האירוע יודעת, עם השם של מי שפעלה (#260, החלטה 1581)
            event_edit.notify_change(db, e, actor, typed_by, "שלחה בקשת שינוי תאריך",
                                     f"{fmt_date(e.date)} ← {fmt_date(body.date)}. סיבה: {body.reason}")
        db.commit()
        return {"saved": True, "status": "pending", "request_id": req.id}
    # FIX23 (#264): התנגשות עם מבחן שלה – מאשרת במקום ונרשם בהיסטוריה, כמו ביצירה ובפרסום (עסקי §8.2 #8, החלטה 506)
    approvals.record_self_approval(db, e, findings, requester, typed_by, actor=actor)
    if exc:
        svc.record_exceptional_day(db, e, body.date, actor, typed_by)
    old_date = e.date
    svc.apply_date_change(db, e, body.date, body.reason, actor, typed_by=typed_by)
    if kodesh:
        db.flush()
        chain.move_now_with_kodesh(db, e, old_date, kodesh, actor, typed_by=typed_by)
    db.commit()
    return {"saved": True, "status": "published", "event": event_out(db, user, e)}


class ChainIn(BaseModel):
    steps: list[dict]
    reason: str
    urgent: bool = False


class ChainPreviewIn(BaseModel):
    date: Date


@router.post("/events/{eid}/chain/preview")
def chain_preview(eid: int, body: ChainPreviewIn, user: User = Depends(require_roles(*WORKERS)),
                  db: Session = Depends(get_db)):
    """תחזית שרשרת החלפות להזזת המבחן ליום תפוס: השרשראות האפשריות (מבחנים, מרכזות, תלמידות, השלמות קודש), או
    הסבר ומועדים פנויים כשאין. לא משנה כלום (עסקי §6.1.2 סעיף 4)."""
    e = _get_event(db, eid)
    _manage(db, user, e)
    ceiling = app_settings.get("chain.max_swaps", db)
    if e.status != EventStatus.published:
        bad("שרשרת החלפות רק למבחן שפורסם")
    chains = chain.preview(db, e, body.date)
    out: dict = {"chains": chains, "ceiling": ceiling, "explanation": None, "alternatives": []}
    if not chains:
        out["explanation"] = chain.explain_none(db, e, body.date)
        if chain.movable(e) and not svc.date_rules_error(db, e, body.date):
            out["alternatives"] = svc.alternatives_for(db, e, body.date, allowed=svc.date_rules_checker(db, e))
    return out


@router.post("/events/{eid}/chain")
def send_chain(eid: int, body: ChainIn, user: User = Depends(require_roles(*WORKERS)), db: Session = Depends(get_db)):
    approvals.lock_decisions(db)  # הסטטוס נקרא אחרי שפעולה מקבילה נשמרה (החלטה 1380)
    e = _get_event(db, eid)
    _manage(db, user, e)
    actor, typed_by = _acting(db, user, e)
    approvals.assert_unlocked(db, e)
    if e.status != EventStatus.published:
        bad("שרשרת החלפות רק למבחן שפורסם")
    if not body.reason.strip():
        bad("סיבה היא שדה חובה")
    req = svc.chain_request(db, e, body.steps, body.reason, e.owner, body.urgent, typed_by=typed_by,
                            sent_actor=actor)
    db.commit()
    return {"request_id": req.id, "status": req.status.value}


class ReasonIn(BaseModel):
    reason: str


@router.get("/events/{eid}/cancel/preview")
def cancel_preview(eid: int, user: User = Depends(require_roles(*WORKERS)), db: Session = Depends(get_db)):
    e = _get_event(db, eid)
    _manage(db, user, e)
    adj = svc.adjacent_coordinators(db, e, [e.date])
    return {"students": len(participant_ids(e)),
            "adjacent": [{"coordinator": u.full_name, "event": x.title, "date": x.date.isoformat(), "common": c} for u, x, c in adj],
            **published_changes.count_student_requests(db, e)}


@router.post("/events/{eid}/cancel")
def cancel(eid: int, body: ReasonIn, user: User = Depends(require_roles(*WORKERS)), db: Session = Depends(get_db)):
    e = _get_event(db, eid)
    _manage(db, user, e)
    actor, typed_by = _acting(db, user, e)
    approvals.assert_unlocked(db, e)
    if e.status != EventStatus.published:
        bad("אפשר לבטל רק אירוע שפורסם")
    # #260 (החלטה 1580): בשם מי שפעלה בזכות עצמה (security.acting_for); מזכירה ומחליפה – ב-typed_by
    svc.cancel_event(db, e, body.reason, actor, typed_by=typed_by)
    db.commit()
    return {"ok": True}


class ListIn(BaseModel):
    add: list[int] = []
    remove: list[int] = []
    reason: str
    urgent: bool = False


@router.post("/events/{eid}/participants")
def change_participants(eid: int, body: ListIn, user: User = Depends(require_roles(*WORKERS)), db: Session = Depends(get_db)):
    approvals.lock_decisions(db)  # הסטטוס נקרא אחרי שפעולה מקבילה נשמרה (החלטה 1380)
    e = _get_event(db, eid)
    _manage(db, user, e)
    actor, typed_by = _acting(db, user, e)
    approvals.assert_unlocked(db, e)
    if e.status != EventStatus.published:
        bad("לפני הפרסום משנים את הרשימה בעריכת האירוע")
    if body.add and set(body.add) - addable_ids(db, e.owner, e.type):
        forbid(ADD_OUT_OF_SCOPE)
    res = svc.change_list(db, e, set(body.add), set(body.remove), body.reason, actor, typed_by=typed_by,
                          urgent=body.urgent, requester=e.owner)
    db.commit()
    return res


def _candidates_out(rows) -> list[dict]:
    return [{"student_id": s.id, "name": s.full_name, "national_id": s.national_id,
             "home_class": s.home_class.name if s.home_class else None, "groups": groups} for s, groups in rows]


@router.get("/participant-candidates")
def participant_candidates(event_type: EventType, on_behalf_of: int | None = None,
                           user: User = Depends(require_roles(*WORKERS)), db: Session = Depends(get_db)):
    """018: מי אפשר להוסיף לאירוע חדש – תלמידות הקבוצות שבאחריות המרכזת (או המרכזת שהמזכירה פועלת בשמה)."""
    owner, _ = _owner_for(db, user, on_behalf_of)
    return _candidates_out(addable_students(db, owner, event_type))


@router.get("/events/{eid}/candidates")
def event_candidates(eid: int, user: User = Depends(require_roles(*WORKERS)), db: Session = Depends(get_db)):
    """018: מי אפשר להוסיף לאירוע קיים – לפי המרכזת האחראית. רק מי שמנהלת את האירוע."""
    e = _get_event(db, eid)
    _manage(db, user, e)
    return _candidates_out(addable_students(db, e.owner, e.type))


@router.get("/events/{eid}/history")
def event_history(eid: int, user: User = Depends(require_roles(*STAFF)), db: Session = Depends(get_db)):
    e = _get_event(db, eid)
    _visible(db, user, e)
    if not full_event_view(db, user, e):
        forbid()
    return [history_out(h) for h in history_entries(db, "event", eid)]


def _readable(v):
    if isinstance(v, dict):
        out = {}
        for k, x in v.items():
            if k == "status" and isinstance(x, str):
                from ..services.util import EVENT_STATUS_LABEL
                x = EVENT_STATUS_LABEL.get(x, ATT_LABEL.get(x, x))
            out[k] = x
        return out
    return v


def history_out(h: History) -> dict:
    """actor – בשם מי; typed_by – מי הקלידה, רק כשזו מישהי אחרת (למשל מזכירה בשם מרכזת)."""
    return {"id": h.id, "action": history_action(h), "at": h.created_at.isoformat(),
            "actor": h.actor.full_name if h.actor else "המערכת",
            "typed_by": h.typed_by.full_name if h.typed_by and h.typed_by_id != h.actor_id else None,
            "approver": h.approver.full_name if h.approver else None, "old": _readable(h.old_value),
            "new": _readable(h.new_value), "reason": h.reason,
            "changes": history_changes(object_session(h), h)}  # E6: כל שדה בעברית קריאה (services/history_view)


@router.get("/history/{etype}/{eid}")
def generic_history(etype: str, eid: int, user: User = Depends(require_roles(*STAFF)), db: Session = Depends(get_db)):
    """ההיסטוריה של ישות, מהישנה לחדשה (משימה 006). ההרשאה לפי סוג הישות: services/history.can_view."""
    if etype not in ENTITY_TYPES:
        raise HTTPException(404, "סוג ישות לא מוכר")
    if etype == "event" and (e := db.get(Event, eid)) is not None:
        _visible(db, user, e)  # מועד לא סופי הוא טיוטה פרטית, גם בהיסטוריה (החלטה 534)
    if not can_view_history(db, user, etype, eid):
        forbid()
    return [history_out(h) for h in history_entries(db, etype, eid)]


@router.post("/events/{eid}/files")
async def upload_event_file(eid: int, file: UploadFile = File(...), user: User = Depends(require_roles(*WORKERS)),
                            db: Session = Depends(get_db)):
    e = _get_event(db, eid)
    _manage(db, user, e)
    event_edit.require_files_editable(e)  # אירוע שבוטל: 400, לפני השמירה באחסון (FIX61)
    f = await save_upload(db, file, user)
    db.add(EventFile(event_id=e.id, file_id=f.id))
    event_edit.record_file(db, e, user, new={"file": f.name})
    db.commit()
    return {"id": f.id, "name": f.name}


class NoteIn(BaseModel):
    text: str


@router.post("/events/{eid}/notes")
def event_note(eid: int, body: NoteIn, user: User = Depends(require_roles(Role.super_role)), db: Session = Depends(get_db)):
    """הערת תפקיד-על על אירוע – מגיעה למרכזת של האירוע בסיכום היומי."""
    e = _get_event(db, eid)
    _visible(db, user, e)  # טיוטה פרטית של אחרת: 404 (החלטה 985)
    db.add(Note(author_id=user.id, target_type="event", target_id=e.id, text=body.text))
    notify(db, e.owner, "management_note", f"הערת תפקיד-על על {e.title}", body=body.text, link=f"/events/{e.id}",
           channels=("digest",))
    db.commit()
    return {"ok": True}


# ---------------- רשימות ולוחות ----------------

@router.get("/events")
def list_events(scope: str = "mine", filter: str | None = None, user: User = Depends(require_roles(*STAFF)),
                db: Session = Depends(get_db)):
    # FIX76 (החלטה 1480): כל מה ש-event_out קורא נטען מראש בכמה שאילתות לכל הרשימה. את המשתתפות טוענים רק
    # בשביל students_count, כי הרשימה לא מחזירה אותן (הן ב-GET /events/{id}).
    q = db.query(Event).options(selectinload(Event.participants), selectinload(Event.files), selectinload(Event.owner),
                                selectinload(Event.subject), selectinload(Event.typed_by))
    missing_ids: set[int] | None = None
    if filter == "missing_form":
        from ..services.makeup_sessions import missing_forms, missing_forms_by_event
        if scope == "mine" and has_role(user, Role.coordinator):
            # למרכזת: רק מבחנים שהיא מרכזת המבחן שלהם, כמו המונה ואזור 1 במסך הבית (FIX56, החלטה 1260)
            missing_ids = set(missing_forms_by_event(db, acting_ids(db, user)))
        else:
            missing_ids = {e.id for _, e, _ in missing_forms(db)}
        # מסננים לפני המגבלה של 500: אחרת מבחן קרוב נדחק החוצה על ידי מבחנים עתידיים (FIX53, החלטה 1224)
        q = q.filter(Event.id.in_(missing_ids))
    if scope == "mine":
        q = manageable_events(db, user, q).filter(or_(Event.status != EventStatus.draft, Event.owner_id == user.id))
        evs = q.order_by(Event.date.desc(), Event.time.desc()).all()
    else:
        evs = q.order_by(Event.date.desc()).limit(500).all()
    if filter == "no_attendance":
        from ..models import ListStatus
        from ..services.attendance import all_postponed
        evs = [e for e in evs if e.date < today() and e.status == EventStatus.published and e.type in EXAM_TYPES
               and e.list_status == ListStatus.none]
        nothing = all_postponed(db, evs)  # כל הנבחנות "נדחה באישור": אין מה להזין (FIX34, החלטה 1041)
        evs = [e for e in evs if e.id not in nothing]
    elif filter == "pending_list":
        from ..models import ListStatus
        evs = [e for e in evs if e.list_status == ListStatus.pending]
    rights = manage_scope(db, user)
    # כיתות האם וההתמחויות (טבלאות קטנות) נטענות פעם אחת, כדי ש-group_name ימצא אותן בזיכרון ולא ישאל לכל קבוצה.
    # המשתנה מחזיק אותן עד סוף הבנייה (ה-identity map לא מחזיק אובייקטים בלי הפניה)
    groups = db.query(HomeClass).all() + db.query(Specialization).all()  # noqa: F841
    return [event_out(db, user, e, scope=rights, with_participants=False)
            for e in evs if not (e.status == EventStatus.draft and e.owner_id != user.id)]


# הלוח הישן GET /board הוסר: הלוח המרכזי לצוות הוא GET /calendar/central (E5, החלטה 340; FIX2 #197, החלטה 577).


# ---------------- בקשות אישור ----------------

class DecideIn(BaseModel):
    decision: str  # approved / rejected
    note: str | None = None


@router.post("/approvals/{rid}/decide")
def decide_request(rid: int, body: DecideIn, user: User = Depends(require_roles(Role.coordinator)), db: Session = Depends(get_db)):
    req = db.get(ApprovalRequest, rid)
    if req is None:
        raise HTTPException(404, "לא נמצא")
    if body.decision not in ("approved", "rejected"):
        bad("החלטה לא תקינה")
    svc.decide(db, req, user, body.decision, body.note)
    db.commit()
    return {"status": req.status.value}


@router.post("/approvals/{rid}/cancel")
def cancel_my_request(rid: int, user: User = Depends(require_roles(*WORKERS)), db: Session = Depends(get_db)):
    req = db.get(ApprovalRequest, rid)
    if req is None:
        raise HTTPException(404, "לא נמצא")
    if req.requester_id != user.id and not can_manage_event(db, user, req.event):
        forbid()
    svc.cancel_request(db, req, user)  # user = מי שביטלה בפועל; ההיסטוריה בשם המבקשת (FIX9)
    db.commit()
    return {"ok": True}


@router.post("/clashes/{cid}/keep")
def keep_clash(cid: int, user: User = Depends(require_roles(Role.coordinator)), db: Session = Depends(get_db)):
    """התנגשות מהלוח המיובא: "השאר כך"."""
    c = db.get(Clash, cid)
    if c is None:
        raise HTTPException(404, "לא נמצא")
    ids = acting_ids(db, user)
    if c.event.owner_id not in ids and (c.existing_event is None or c.existing_event.owner_id not in ids):
        forbid()
    c.resolved = True
    record(db, "event", c.event_id, "התנגשות מהלוח – הושארה כך", actor=user)
    db.commit()
    return {"ok": True}
