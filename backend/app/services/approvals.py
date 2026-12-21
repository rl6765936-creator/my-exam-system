"""בקשות אישור על התנגשות – המודול approvals (Issue #154, E4; משימות 069–072, 076).

אפיון: עסקי §8.2, §5.1.1, §5.1.5 · טכנולוגי §4.4, §5.5, §6, §14 · UML §10.2, BR-04–BR-06, ממצאים F4, F5, F6.

הישות כללית (אירוע, סוג, ערך קודם וחדש, סיבה, דחוף, מבקשת, יעד לתשובה, סטטוס) ומשמשת גם לשינויים
(תאריך, ביטול, רשימה, שרשרת – C1). כל סוג בקשה מגדיר "מבצע" (Executor) ב-`register_executor`:

    register_executor(RequestKind.cancel,
                      apply=lambda db, req, approver: ...,       # כל המאשרות אישרו: מבצעים את השינוי
                      close=lambda db, req, outcome, actor: ...,  # נדחתה / פקעה / בוטלה: מחזירים את מה שהוחזק
                      recheck=lambda db, req: ...)               # F5: לפני הביצוע. מחזיר סיבה אם המצב השתנה

נקודת החיבור מהטופס ומהשינויים:

    req = create_approval_request(db, event=e, kind=RequestKind.create, findings=findings, requester=e.owner,
                                  urgent=body.urgent)

מחזור החיים (§5.5): נוצרת בקשה, ולכל מרכזת נפגעת קול (`ApprovalDecision`, הטבלה approval_votes). מרכזת "לא
זמינה" – הקול מנותב למחליפה (acting_id), והמאשרת המקורית נשמרת (approver_id). כולן מאשרות ← בדיקה חוזרת
(F5) ← ביצוע. אחת דוחה ← הבקשה נדחית. `tick` (המשימה approvals.tick, כל 5 דקות): דחיפות אוטומטית, תזכורת
באמצע הזמן, פקיעה בסוף, והחזרת קולות מהמחליפה כשהתקופה נגמרת. אין אישור אוטומטי בשום מקרה.
"""
from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta

from fastapi import HTTPException
from sqlalchemy import or_, text
from sqlalchemy.orm import Session, selectinload

from ..clock import now, today
from ..models import (
    ApprovalDecision, ApprovalRequest, Availability, Chain, Event, EventStatus, RequestKind, RequestStatus, Role,
    History, MakeupRequest, PostponeRequest, User,
)
from ..security import (
    NOT_ASSIGNED, ManageScope, bad, can_manage_event, forbid, has_role, is_secretary, manage_scope, secretary_serves,
    served_coordinator_ids,
)
from . import app_settings, bus, rest_days
from .coordinator_prefs import SECRETARY_CONFLICT, secretary_allowed, secretary_allowed_map
from . import clash as engine
from .history import already_handled, record
from .notify import mark_handled, notify
from .school_calendar import SchoolDays
from .util import REQ_KIND_LABEL, fmt_date, fmt_datetime

STATUS_LABEL = {"pending": "ממתינה", "approved": "אושרה", "rejected": "נדחתה", "cancelled": "בוטלה",
                "expired": "בוטלה – עבר הזמן"}
# סיבות סגירה (outcome) שמגיעות ל-close של המבצע
REJECTED, EXPIRED, CANCELLED, STALE, EDITED = "rejected", "expired", "cancelled", "stale", "edited"
CLOSE_TEXT = {CANCELLED: "בוטלה על ידי המבקשת", STALE: "בוטלה – המצב השתנה בזמן ההמתנה",
              EDITED: "בוטלה בגלל עריכת האירוע", EXPIRED: "בוטלה – עבר הזמן"}


# ======================= מבצעים לפי סוג בקשה =======================

@dataclass(frozen=True)
class Executor:
    apply: Callable[[Session, ApprovalRequest, User | None], None]
    close: Callable[[Session, ApprovalRequest, str, User | None], None] | None = None
    recheck: Callable[[Session, ApprovalRequest], str | None] | None = None


EXECUTORS: dict[RequestKind, Executor] = {}


def register_executor(kind: RequestKind, *, apply, close=None, recheck=None) -> None:
    """רושם (או מחליף) את מה שקורה כשבקשה מסוג kind מאושרת / נסגרת / נבדקת מחדש."""
    EXECUTORS[RequestKind(kind)] = Executor(apply=apply, close=close, recheck=recheck)


def _events():
    from . import events  # ייבוא מאוחר: services/events משתמש במודול הזה
    return events


def _target_date(req: ApprovalRequest) -> date:
    v = (req.new_value or {}).get("date")
    return date.fromisoformat(v) if v else req.event.date


def new_clash_reason(db: Session, req: ApprovalRequest, findings: list[engine.Finding]) -> str | None:
    """F5: יש עכשיו התנגשות עם אירוע שלא היה בבקשה (ושל מרכזת אחרת)? מחזיר את הסיבה, או None."""
    known = {c.get("event_id") for c in (req.clashes or [])}
    fresh = [f for f in findings if f.kind == engine.CLASH and f.approver_id and f.approver_id != req.requester_id
             and f.event_id not in known]
    if not fresh:
        return None
    return "נוצרה התנגשות חדשה: " + ", ".join(f"{f.title} של {f.owner_name}" for f in fresh)


# --- יצירה ---

def _create_apply(db, req, approver):
    _events().publish(db, req.event, req.requester, approver=approver)


def _create_close(db, req, outcome, actor):
    e = req.event
    if outcome == EDITED:
        return  # העריכה ממשיכה ומחליטה על הסטטוס
    e.status = {REJECTED: EventStatus.rejected, EXPIRED: EventStatus.expired}.get(outcome, EventStatus.draft)


def _create_recheck(db, req):
    # FIX23 (#264): היום הפך בינתיים לחג או לחופשה – לא מפרסמים בו (טכנולוגי §5.1, החלטה 182)
    ev = _events()
    return (ev.school_day_error(db, req.event.type, req.event.date)
            or new_clash_reason(db, req, ev.check_event(db, req.event)))


# --- שינוי תאריך ---

def _date_apply(db, req, approver):
    from . import chain
    plans = chain.single_move_plans(db, req)  # לפני ההזזה: התלמידות כפי שהן עכשיו (FIX41)
    # FIX70 (#358): מי שהקלידה את הבקשה נרשמת גם בביצוע (היסטוריה והודעה "בשמך").
    # #260: בשם מי שלחה בפועל (req.actor), ובעלת האירוע מקבלת את התשובה לבקשה במקום הודעה נוספת (החלטה 1580)
    _events().apply_date_change(db, req.event, _target_date(req), req.reason, req.actor, approver=approver,
                                typed_by=req.typed_by, tell_owner=False)
    db.flush()
    # FIX69: המבחן זז ליום של מבחן קודש – התלמידות המשותפות עוברות להשלמה, כמו בשרשרת (החלטות 834, 1390)
    chain.apply_single_move(db, req, approver, plans)


def _date_recheck(db, req):
    # FIX23 (#264): כללי התאריך נבדקים שוב לפני הביצוע, ובהם "יום לימודים" (היום החדש הפך בינתיים לחג)
    from . import chain
    ev, target = _events(), _target_date(req)
    return (ev.date_rules_error(db, req.event, target)
            or new_clash_reason(db, req, ev.check_event(db, req.event, on_date=target))
            or chain.new_kodesh_reason(db, req))


# --- שינוי רשימה ---

def _list_add(req) -> set[int]:
    return set((req.new_value or {}).get("add", []))


def _list_apply(db, req, approver):
    ev = _events()
    event, add = req.event, _list_add(req)
    for p in event.participants:
        if p.student_id in add:
            p.pending_add = False
            p.manually_excluded = False
    for s in ev.students_of(db, add):
        notify(db, s, "list_added", f"נוספת למבחן: {event.title}",
               body=f"{fmt_date(event.date)} בשעה {ev.fmt_time(event.time)}", link=ev.student_event_link(event))
    record(db, "event", event.id, "שינוי רשימה אושר", actor=req.actor, typed_by=req.typed_by, new=req.new_value, reason=req.reason,
           approver=approver)


def _list_close(db, req, outcome, actor):
    add = _list_add(req)
    for p in req.event.participants:
        if p.pending_add and p.student_id in add:
            p.pending_add = False
            p.manually_excluded = True


def _list_recheck(db, req):
    add = _list_add(req)
    if not add:
        return None
    return new_clash_reason(db, req, _events().check_event(db, req.event, student_ids=add))


# --- שרשרת ---

def _chain(db, req) -> Chain | None:
    return db.query(Chain).filter_by(request_id=req.id).first()


def _chain_apply(db, req, approver):
    from . import chain  # הכול או כלום: כל ההזזות וההשלמות של מבחן הקודש באותה טרנזקציה
    chain.apply(db, req, approver)


def _chain_close(db, req, outcome, actor):
    from . import chain
    row = _chain(db, req)
    if row is not None and not row.fail_reason:
        row.fail_reason = CLOSE_TEXT.get(outcome, STATUS_LABEL.get(outcome, outcome))
    if outcome in (REJECTED, STALE):
        db.flush()
        chain.propose_again(db, req, outcome)  # מרכזת סירבה או שהמצב השתנה: מחפשים פתרון אחר (הצעת האפיון §6.2)


def _chain_recheck(db, req):
    """טכנולוגי §5.4, F5: מבחן בשרשרת השתנה בינתיים, או נוצרה התנגשות חדשה – השרשרת נכשלת ומחושבת מחדש."""
    from . import chain
    return chain.stale_reason(db, req)


register_executor(RequestKind.create, apply=_create_apply, close=_create_close, recheck=_create_recheck)
register_executor(RequestKind.date, apply=_date_apply, recheck=_date_recheck)
register_executor(RequestKind.list, apply=_list_apply, close=_list_close, recheck=_list_recheck)
register_executor(RequestKind.chain, apply=_chain_apply, close=_chain_close, recheck=_chain_recheck)


# ======================= זמני תגובה (071, F4) =======================

def deadline_after(db: Session, start: datetime, hours: float, sd: SchoolDays | None = None) -> datetime:
    """start + hours, כשסופרים רק שעות שבהן המערכת פתוחה בימי לימודים (F4, החלטות 503 ו-960):
    חופשה לא נספרת, ושבת וחג לא נספרים לפי `rest_days` (החלטה 900) – ביום שלפני שבת או חג סופרים רק עד
    `rest.start_time`, ובמוצאי שבת או חג סופרים מ-`rest.end_time`. היעד לא נופל אף פעם בזמן מנוחה: יעד שנגמר
    בדיוק בשעת הסגירה עובר לשעת הפתיחה, כדי ש-tick יוכל לפעול בו (ושהתזכורת תצא לפני הפקיעה).
    כשההגדרה approval.school_hours_only כבויה – שעות שעון רגילות. כש-rest כבוי – כל היום נספר."""
    left = timedelta(hours=hours)
    if not app_settings.get("approval.school_hours_only", db):
        return start + left
    sd = sd or SchoolDays(db)
    rest_on = rest_days.enabled(db)
    cur = start
    for _ in range(1600):  # מעל שנה של ימים לא-לימודיים ברצף לא קורה; הגנה מלולאה אינסופית
        if rest_on and (opens := rest_days.reopens_at(db, cur)):
            cur = opens  # זמן מנוחה לא נספר
            continue
        d = cur.date()
        day_end = datetime.combine(d + timedelta(days=1), time())
        closes = rest_days.closes_at(db, d) if rest_on else None
        seg_end = closes if closes and cur < closes else day_end
        # יום לימודים, או מוצאי שבת/חג אחרי שעת הפתיחה (המערכת פתוחה, אף שזה לא יום לימודים)
        if sd.is_school_day(d) or (rest_on and rest_days.is_rest_day(db, d)):
            span = seg_end - cur
            if left < span or (left == span and seg_end == day_end):
                return cur + left
            left -= span
        cur = seg_end
    return start + timedelta(hours=hours)


def urgency_date(db: Session, req: ApprovalRequest) -> date:
    """FIX69 (#354): התאריך שלפיו נקבעת הדחיפות – המוקדם מבין כל התאריכים שבבקשה: התאריך הנוכחי של המבחן
    והתאריך החדש, ובשרשרת כל ה"מ-" וה"אל" של כל המבחנים (החלטה 1391). מבחן של מחר שמבקשים לדחות בשבועות
    הוא דחוף, כי אחרת היעד לתשובה עובר אחרי המבחן."""
    dates = {_target_date(req), req.event.date}
    row = db.query(Chain).filter_by(request_id=req.id).first() if req.id else None
    for s in (row.steps if row else None) or []:
        dates |= {date.fromisoformat(s["from"]), date.fromisoformat(s["to"])}
    return min(dates)


def is_auto_urgent(db: Session, target: date, sd: SchoolDays | None = None) -> bool:
    """דחופה אוטומטית כשהמבחן בעוד approval.urgent_if_days_before ימי לימודים או פחות ("יומיים או פחות",
    הצעת האפיון 18.12 §3; החלטה 504). between(היום, המבחן) סופר את ימי הלימודים מהיום ועד לפני המבחן."""
    sd = sd or SchoolDays(db)
    return sd.between(today(), target) <= app_settings.get("approval.urgent_if_days_before", db)


def response_due(db: Session, target: date, urgent_flag: bool) -> tuple[bool, datetime]:
    """(דחופה?, יעד לתשובה): רגילה 48 שעות, דחופה 12 (ההגדרות approval.response_hours.*)."""
    sd = SchoolDays(db)
    urgent = bool(urgent_flag) or is_auto_urgent(db, target, sd)
    hours = app_settings.get("approval.response_hours.urgent" if urgent else "approval.response_hours.normal", db)
    return urgent, deadline_after(db, now(), hours, sd)


def _set_times(db: Session, req: ApprovalRequest, start: datetime, urgent: bool) -> None:
    hours = app_settings.get("approval.response_hours.urgent" if urgent else "approval.response_hours.normal", db)
    sd = SchoolDays(db)
    req.due_at = deadline_after(db, start, hours, sd)
    req.reminder_at = deadline_after(db, start, hours / 2, sd)


# ======================= מחליפה (072, F6) =======================

def _active_availability(db: Session, user_id: int) -> Availability | None:
    return db.query(Availability).filter(Availability.user_id == user_id,
                                         Availability.unavailable_until >= today()).first()


def acting_for(db: Session, user_id: int) -> int | None:
    """מי מקבלת את הבקשות של user_id עכשיו: המחליפה, ואם גם היא לא זמינה – המחליפה שלה (F6), עם זיהוי מעגל.
    None = המרכזת עצמה זמינה."""
    seen = {user_id}
    cur, acting = user_id, None
    while True:
        av = _active_availability(db, cur)
        if av is None or av.substitute_id in seen:
            return acting
        seen.add(av.substitute_id)
        cur = acting = av.substitute_id


def is_unavailable(db: Session, user_id: int) -> bool:
    return _active_availability(db, user_id) is not None


_AWAY, _BACK = "לא זמינה עד", "חזרה מהיעדרות"  # פעולות ההיסטוריה של set_availability


def _absence_started_at(db: Session, user_id: int) -> datetime | None:
    """מתי התחילה ההיעדרות הנוכחית, לפי ההיסטוריה (FIX28, החלטה 1005). רשומת "לא זמינה עד" עם old היא עדכון
    של היעדרות פעילה (הארכה או החלפת מחליפה), ובלי old – תחילת היעדרות. הולכות אחורה מהרשומה האחרונה עד
    תחילת ההיעדרות, ולא עוברות את "חזרה מהיעדרות". None – אין רשומה (שורה שנוצרה בלי היסטוריה): סופרים הכול."""
    rows = (db.query(History)
            .filter(History.entity_type == "user", History.entity_id == user_id, History.action.in_((_AWAY, _BACK)))
            .order_by(History.id.desc()).all())  # לפי סדר הרישום
    start: datetime | None = None
    for h in rows:
        if h.action == _BACK:
            break
        start = h.created_at
        if not h.old_value:
            break
    return start


_BACK_LABELS = {  # (יחיד, רבים)
    "approval": ("בקשת אישור", "בקשות אישור"),
    "postpone": ("בקשת דחייה", "בקשות דחייה"),
    "eligibility": ("בקשת השלמה", "בקשות השלמה"),
    "makeup_change": ("בקשה להחלפה או לביטול של יום השלמה", "בקשות להחלפה או לביטול של יום השלמה"),
}
_CHANGE_DECISIONS = ("אושרה החלפת היום", "נדחתה החלפת היום", "אושרה בקשת הביטול", "נדחתה בקשת הביטול")


def _substitute_other_decisions(db: Session, user: User, sub_id: int, since: datetime | None) -> dict[str, int]:
    """FIX70 (#358, החלטה 1422): החלטות של המחליפה בזמן ההיעדרות על בקשות של המרכזת שאינן בקשות אישור –
    בקשות דחייה, זכאות להשלמה, והחלפה או ביטול של יום השלמה. רק בקשות בתחום של המרכזת (מרכזת המקצוע, ובלי
    מקצוע – בעלת המבחן), ורק מאז תחילת ההיעדרות."""
    from .after_exam import approver_for_list
    from .makeup import subject_coordinator
    pq = db.query(PostponeRequest).filter(PostponeRequest.decided_by_id == sub_id,
                                          PostponeRequest.decided_at.isnot(None))
    mq = db.query(MakeupRequest).filter(MakeupRequest.eligibility_by_id == sub_id,
                                        MakeupRequest.eligibility_at.isnot(None))
    hq = db.query(History).filter(History.entity_type == "makeup_request", History.actor_id == sub_id,
                                  History.action.in_(_CHANGE_DECISIONS))
    if since is not None:
        pq = pq.filter(PostponeRequest.decided_at >= since)
        mq = mq.filter(MakeupRequest.eligibility_at >= since)
        hq = hq.filter(History.created_at >= since)

    def mine(u: User | None) -> bool:
        return u is not None and u.id == user.id

    changes = 0
    for h in hq.all():
        mr = db.get(MakeupRequest, h.entity_id)
        changes += bool(mr is not None and mine(subject_coordinator(db, mr.debt)))
    return {
        "postpone": sum(1 for r in pq.all() if mine(approver_for_list(db, r.event))),
        "eligibility": sum(1 for mr in mq.all() if mine(subject_coordinator(db, mr.debt))),
        "makeup_change": changes,
    }


def set_availability(db: Session, user: User, until: date | None, substitute_id: int | None) -> None:
    """"לא זמינה עד" ומחליפה (עסקי §8.2 #9, BR-05, F6). until=None – "חזרתי". בלי commit."""
    av = db.query(Availability).filter_by(user_id=user.id).first()
    if until is None:
        if av:
            # רק החלטות מההיעדרות הנוכחית (§8.2 #2, BR-05; FIX28)
            q = db.query(ApprovalDecision).filter(ApprovalDecision.approver_id == user.id,
                                                  ApprovalDecision.acting_id == av.substitute_id,
                                                  ApprovalDecision.decided_at.isnot(None))
            if (since := _absence_started_at(db, user.id)) is not None:
                q = q.filter(ApprovalDecision.decided_at >= since)
            counts = {"approval": q.count(), **_substitute_other_decisions(db, user, av.substitute_id, since)}
            decided = sum(counts.values())
            if decided:
                body = ", ".join(f"{n} {_BACK_LABELS[k][n != 1]}" for k, n in counts.items() if n)
                notify(db, user, "back", "בזמן שלא היית המחליפה החליטה " + ("בעניין אחד" if decided == 1 else f"ב-{decided} עניינים"), body=body,
                       link="/approvals" if decided == counts["approval"] else "/")
            record(db, "user", user.id, _BACK, actor=user)
            db.delete(av)
            db.flush()
            reroute_votes(db)
        return
    if not substitute_id:
        bad("אי אפשר לסמן \"לא זמינה\" בלי לבחור מרכזת מחליפה")
    if until < today():
        bad("התאריך כבר עבר")
    sub = db.get(User, substitute_id)
    if sub is None or not sub.has(Role.coordinator) or sub.id == user.id or not sub.active:
        bad("יש לבחור מרכזת מחליפה אחרת")
    if is_unavailable(db, sub.id):
        bad(f"{sub.full_name} מסומנת כלא זמינה. יש לבחור מחליפה זמינה")
    # מעגל (F6): המחליפה לא יכולה להיות מי שכבר מעבירה אליי (ישירות או דרך שרשרת)
    seen, cur = {user.id}, sub.id
    while (nxt := _active_availability(db, cur)) is not None:
        if nxt.substitute_id in seen:
            bad("הבחירה יוצרת מעגל מחליפות")
        seen.add(cur)
        cur = nxt.substitute_id
    # old רק כשמעדכנות היעדרות שעדיין פעילה; היעדרות חדשה (או אחרי שהקודמת פגה) – בלי old (_absence_started_at)
    old = ({"until": av.unavailable_until, "substitute": av.substitute.full_name}
           if av is not None and av.unavailable_until >= today() else None)
    if av is None:
        av = Availability(user_id=user.id, unavailable_until=until, substitute_id=sub.id)
        db.add(av)
    else:
        av.unavailable_until, av.substitute_id = until, sub.id
    db.flush()
    record(db, "user", user.id, _AWAY, actor=user, old=old, new={"until": until, "substitute": sub.full_name})
    notify(db, sub, "substitute", f"את מחליפה את {user.full_name} עד {fmt_date(until)}", link="/approvals")
    reroute_votes(db)


def reroute_votes(db: Session) -> int:
    """מעדכן לכל קול פתוח את מי שמקבלת אותו עכשיו: למחליפה כשהמאשרת לא זמינה, וחזרה אליה בסוף התקופה."""
    n = 0
    votes = (db.query(ApprovalDecision).join(ApprovalRequest)
             .filter(ApprovalRequest.status == RequestStatus.pending, ApprovalDecision.decision.is_(None)).all())
    for v in votes:
        want = acting_for(db, v.approver_id)
        if want == v.acting_id:
            continue
        v.acting_id = want
        req = v.request
        target = db.get(User, want or v.approver_id)
        kind = "approval_returned" if want is None else "approval_request"
        title = (f"בקשת אישור חזרה אלייך: {req.event.title}" if want is None
                 else f"בקשת אישור על התנגשות (במקום {v.approver.full_name}): {req.event.title}")
        # כמו ביצירת הבקשה: דחופה – גם מייל מיד, גם למחליפה (החלטות 507, 1002)
        channels = ("in_app", "email") if _wants_email(target, req.urgent) else ("in_app",)
        notify(db, target, kind, title, body=f"יעד לתשובה: {fmt_datetime(req.due_at)}",
               link=request_link(req), channels=channels, urgent=req.urgent, ref_type="approval", ref_id=req.id)
        n += 1
    db.flush()
    return n


def _affected_event_ids(db: Session, req: ApprovalRequest) -> set[int]:
    """האירועים שבגללם נדרש אישור: האירועים המתנגשים, ובשרשרת – המבחנים שזזים והשלמות הקודש."""
    ids = {c["event_id"] for c in (req.clashes or []) if c.get("kind") == engine.CLASH and c.get("event_id")}
    row = _chain(db, req)
    if row is not None:
        ids |= {int(s["event_id"]) for s in [*(row.steps or []), *(row.kodesh_makeups or [])]}
    return ids


def transfer_votes(db: Session, event_ids: set[int], frm: User, to: User, actor: User) -> int:
    """מקצוע הועבר: הקולות הפתוחים של frm על האירועים שעברו (event_ids) עוברים ל-to, או למחליפה שלה
    (FIX48, החלטה 1171). קוראים לה אחרי שבעלות האירועים כבר התחלפה. בלי commit.

    אם הבקשה נוגעת גם לאירוע שנשאר אצל frm – הקול שלה נשאר, ונוסף קול ל-to. קול שכבר ניתן לא משתנה."""
    n = 0
    votes = (db.query(ApprovalDecision).join(ApprovalRequest)
             .filter(ApprovalRequest.status == RequestStatus.pending, ApprovalDecision.approver_id == frm.id,
                     ApprovalDecision.decision.is_(None)).all())
    for v in votes:
        req = v.request
        affected = _affected_event_ids(db, req)
        if not affected and req.event_id:  # בקשה בלי פירוט התנגשויות: האירוע של הבקשה עצמה
            affected = {req.event_id}
        moved = affected & event_ids
        if not moved:
            continue
        stays = any((e := db.get(Event, i)) is not None and e.owner_id == frm.id for i in affected - moved)
        has_open = any(d.approver_id == to.id and d.decision is None for d in req.decisions)
        acting = acting_for(db, to.id)
        if has_open:
            if not stays:
                req.decisions.remove(v)  # כבר מחכה לקול של to: קול אחד מספיק
        elif stays:
            req.decisions.append(ApprovalDecision(approver_id=to.id, acting_id=acting))
        else:
            v.approver_id, v.acting_id = to.id, acting
        req.clashes = [{**c, "approver_id": to.id, "owner_name": to.full_name} if c.get("event_id") in moved else c
                       for c in (req.clashes or [])]
        record(db, "approval", req.id, "המאשרת הוחלפה (העברת מקצוע)", actor=actor, old={"approver_id": frm.id},
               new={"approver_id": to.id})
        n += 1
        if has_open:
            continue  # היא כבר קיבלה הודעה על הבקשה הזו
        target = db.get(User, acting or to.id)
        channels = ("in_app", "email") if _wants_email(target, req.urgent) else ("in_app",)
        instead = f" (במקום {to.full_name})" if acting else ""
        notify(db, target, "approval_request", f"בקשת אישור על התנגשות{instead}: {req.event.title}",
               body=f"הועברה מ{frm.full_name} עם המקצוע. יעד לתשובה: {fmt_datetime(req.due_at)}",
               link=request_link(req), channels=channels, urgent=req.urgent, ref_type="approval", ref_id=req.id)
    db.flush()
    return n


# ======================= יצירת בקשה (069, 070) =======================

def request_link(req: ApprovalRequest) -> str:
    return f"/approvals/{req.id}"


def approvers_needed(findings: list[engine.Finding], requester: User) -> set[int]:
    """מי צריכה לאשר: בעלות האירועים המתנגשים, בלי המבקשת – היא מאשרת במקום (070)."""
    return {f.approver_id for f in findings if f.kind == engine.CLASH and f.approver_id
            and f.approver_id != requester.id}


def record_self_approval(db: Session, event: Event, findings: list[engine.Finding], owner: User,
                         typed_by: User | None = None, *, actor: User | None = None) -> bool:
    """actor – מי שאישרה בפועל, כשמרכזת אחרת פעלה בזכות עצמה (החלטה 1580). ברירת המחדל: owner.

    התנגשות עם אירוע של המרכזת עצמה: היא מאשרת במקום, בלי בקשה (עסקי §8.2 #8). נרשם בהיסטוריה."""
    own = [f for f in findings if f.kind == engine.CLASH and f.approver_id == owner.id]
    if not own:
        return False
    record(db, "event", event.id, "אישור עצמי של התנגשות", actor=actor or owner, typed_by=typed_by,
           approver=actor or owner,
           new={"clashes": [{"event_id": f.event_id, "title": f.title, "date": f.date} for f in own]})
    return True


# הערכים של "מייל על בקשת אישור" במסך /settings. הלקוח שומר "immediate"; אב הטיפוס שמר "now" (ט18, החלטה 507)
EMAIL_NOW_VALUES = ("immediate", "now")


def _wants_email(user: User, urgent: bool) -> bool:
    """הצעת האפיון 18.12 §3, §5 (החלטה 507): דחופה – מייל מיד, תמיד. רגילה – רק בסיכום היומי (הספק "approval"
    במסך הבית), אלא אם המרכזת בחרה בהגדרות "מיד" (approval_email = immediate, או now מאב הטיפוס)."""
    return urgent or (user.settings or {}).get("approval_email") in EMAIL_NOW_VALUES


def create_approval_request(db: Session, *, event: Event, kind: RequestKind, findings: list[engine.Finding],
                            requester: User, reason: str | None = None, urgent: bool = False, old=None, new=None,
                            approver_ids: set[int] | None = None, target_date: date | None = None,
                            typed_by: User | None = None, urgent_dates: Iterable[date] = (),
                            sent_actor: User | None = None) -> ApprovalRequest:
    """נקודת החיבור: שולחת בקשת אישור לכל המרכזות הנפגעות (או approver_ids), בלי commit.
    typed_by – מי שהקלידה בשם אחרת (מזכירה או מחליפה). היא לא יכולה להכריע בבקשה כתפקיד-על (החלטה 1221).

    requester – בעלת האירוע, קובעת מי מאשרת ומקבלת את התשובה. sent_actor – בשם מי נשלחה בפועל (#260, החלטה 1580).
    האירוע עצמו לא משתנה כאן – הקוראת קובעת את הסטטוס שלו (למשל pending_approval ביצירה)."""
    kind = RequestKind(kind)
    approvers = approver_ids if approver_ids is not None else approvers_needed(findings, requester)
    target = target_date or event.date
    # FIX69: הדחיפות לפי התאריך המוקדם בבקשה (החלטה 1391). urgent_dates – תאריכים נוספים (הצעדים בשרשרת)
    is_urgent, _ = response_due(db, min({target, event.date, *urgent_dates}), urgent)
    req = ApprovalRequest(event_id=event.id, kind=kind, old_value=old, new_value=new, reason=reason,
                          urgent=is_urgent, requester_id=requester.id, clashes=[f.as_dict() for f in findings],
                          typed_by_id=typed_by.id if typed_by and typed_by.id != requester.id else None,
                          sent_actor_id=sent_actor.id if sent_actor and sent_actor.id != requester.id else None,
                          created_at=now())
    _set_times(db, req, req.created_at, is_urgent)
    db.add(req)
    db.flush()
    for uid in sorted(approvers):
        db.add(ApprovalDecision(request_id=req.id, approver_id=uid, acting_id=acting_for(db, uid)))
    db.flush()
    db.refresh(req)
    for v in req.decisions:
        target_user = db.get(User, v.acting_id or v.approver_id)
        channels = ("in_app", "email") if _wants_email(target_user, is_urgent) else ("in_app",)
        instead = f" (במקום {v.approver.full_name})" if v.acting_id else ""
        notify(db, target_user, "approval_request",
               f"בקשת אישור על התנגשות{instead}: {event.title}" + (" (דחוף)" if is_urgent else ""),
               body=f"{requester.full_name} מבקשת {REQ_KIND_LABEL.get(kind.value, '')} ל-{fmt_date(target)}. "
                    f"יעד לתשובה: {fmt_datetime(req.due_at)}",
               link=request_link(req), channels=channels, urgent=is_urgent, ref_type="approval", ref_id=req.id)
    record(db, "event", event.id, f"נשלחה בקשת אישור ({kind.value})", actor=req.actor, typed_by=typed_by,
           old=old, new=new, reason=reason)
    record(db, "approval", req.id, "נשלחה", actor=req.actor, typed_by=typed_by,
           new={"approvers": [v.approver.full_name for v in req.decisions], "urgent": is_urgent})
    return req


# ======================= הרשאות ונעילה =======================

def can_vote(db: Session, user: User, v: ApprovalDecision) -> bool:
    """מי רשאית להצביע בקול: מי שהוא מנותב אליה עכשיו (המאשרת, או המחליפה כשהיא לא זמינה).
    ברכה ופסי: כל אחת רשאית לאשר במקום השנייה (החלטה 8)."""
    if not has_role(user, Role.coordinator):
        return False
    current = v.acting_id or v.approver_id
    if user.id == current or (user.id == v.approver_id and not is_unavailable(db, user.id)):
        return True
    if user.has_perm("kodesh") and user.id != v.request.requester_id:
        approver = db.get(User, v.approver_id)
        return bool(approver and approver.has_perm("kodesh"))
    return False


def _half_time(req: ApprovalRequest) -> datetime:
    return req.reminder_at or (req.created_at + (req.due_at - req.created_at) / 2)


def half_time_passed(req: ApprovalRequest) -> bool:
    """עבר חצי מזמן התגובה (מועד התזכורת, החלטה 505). מכאן המזכירה או תפקיד-על יכולות לפעול במקום המרכזת."""
    return now() >= _half_time(req)


def secretary_votes(db: Session, req: ApprovalRequest, allowed: dict[int, bool] | None = None,
                    secretary: User | None = None) -> list[ApprovalDecision]:
    """הקולות הפתוחים שהמזכירה רשאית לאשר: של מרכזת שהתירה למזכירות לאשר בשמה סוג בקשה כזה (R2, #241, ט60).
    בקשה שממתינה לכמה מרכזות: רק הקולות של מי שהתירה. השאר נשארים פתוחים, והמרכזות מאשרות בעצמן (תשובות
    המרכזות 20.12, ט890; החלטה 1350). מרכזת שלא התירה – רק היא או תפקיד-על (services/super_role).
    ההגדרה של המאשרת המקורית חלה גם כשמחליפה עונה במקומה (החלטה 890).
    allowed = secretary_allowed_for(db, reqs, secretary) שחושב מראש לרשימה שלמה (FIX75).
    secretary – רק קולות של מרכזות ששויכו אליה (U5, #412). בלי – של כל מזכירה (התור הכללי במסך הבית)."""
    if req.status != RequestStatus.pending:
        return []
    allowed = allowed or {}
    open_votes = [v for v in req.decisions if v.decision is None]
    missing = {v.approver_id: v.approver for v in open_votes if v.approver_id not in allowed}
    if missing:  # רק כשלא חושב מראש (בקשה בודדת): שאילתה אחת לשיוך, ולא אחת לכל קול
        served = served_coordinator_ids(db, secretary) if secretary is not None else set()
        allowed = {**allowed, **{uid: (secretary is None or secretary_serves(db, secretary, uid, served))
                                 and secretary_allowed(db, approver, SECRETARY_CONFLICT)
                                 for uid, approver in missing.items()}}
    return [v for v in open_votes if allowed[v.approver_id]]


def secretary_may_approve(db: Session, req: ApprovalRequest, allowed: dict[int, bool] | None = None,
                          secretary: User | None = None) -> bool:
    """יש בבקשה הפתוחה לפחות קול אחד שהמזכירה רשאית לאשר (`secretary_votes`). המזכירה מאשרת מיד, בלי
    לחכות לתזכורת."""
    return bool(secretary_votes(db, req, allowed, secretary))


def secretary_allowed_for(db: Session, reqs: list[ApprovalRequest], secretary: User | None = None) -> dict[int, bool]:
    """לכל מאשרת שעוד לא ענתה באחת הבקשות: האם התירה למזכירות לאשר בשמה. שאילתה אחת (FIX75, החלטה 1470).
    secretary – וגם ששויכה למזכירה הזו (U5, #412)."""
    ids = {v.approver_id for r in reqs for v in r.decisions if v.decision is None}
    out = secretary_allowed_map(db, ids, SECRETARY_CONFLICT)
    if secretary is not None:
        served = served_coordinator_ids(db, secretary)
        out = {uid: ok and secretary_serves(db, secretary, uid, served) for uid, ok in out.items()}
    return out


def can_secretary_vote(db: Session, user: User, req: ApprovalRequest, allowed: dict[int, bool] | None = None) -> bool:
    return is_secretary(user) and secretary_may_approve(db, req, allowed, user)


def can_view_request(db: Session, user: User, req: ApprovalRequest) -> bool:
    """המבקשת, המאשרות והמחליפות, מי שמנהלת את האירוע, מזכירות (שמתבקשות לפנות למאשרת –
    עסקי §8.2 #6) ותפקיד-על."""
    if is_secretary(user) or has_role(user, Role.super_role):
        return True
    if not has_role(user, Role.coordinator):
        return False
    if user.id == req.requester_id or any(user.id in (v.approver_id, v.acting_id) for v in req.decisions):
        return True
    return can_manage_event(db, user, req.event) or any(can_vote(db, user, v) for v in req.decisions)


def can_cancel(db: Session, user: User, req: ApprovalRequest, *, scope: ManageScope | None = None) -> bool:
    return user.id == req.requester_id or can_manage_event(db, user, req.event, scope=scope)


def open_request(db: Session, event: Event) -> ApprovalRequest | None:
    return db.query(ApprovalRequest).filter_by(event_id=event.id, status=RequestStatus.pending).first()


def assert_unlocked(db: Session, event: Event) -> None:
    """בקשה פתוחה נועלת את האירוע לשינויים נוספים עד שהיא נסגרת (טכנולוגי §5.5 #6). 409 event_locked."""
    r = open_request(db, event)
    if r is not None:
        raise HTTPException(409, {"code": "event_locked",
                                  "message_he": "יש על האירוע בקשת אישור פתוחה. אפשר לבטל אותה ואז לשנות",
                                  "details": {"request_id": r.id}})


def closed_by_name(db: Session, req: ApprovalRequest) -> str | None:
    """מי סגרה את הבקשה (FIX70, החלטה 1421): בדחייה – מי שדחתה; באישור – הקול האחרון (מי שלחצה בפועל: המאשרת,
    המחליפה, השותפה לקודש, המזכירה או תפקיד-על); בביטול – מי שביטלה. פקיעה או ביטול אוטומטי – None."""
    if req.status in (RequestStatus.approved, RequestStatus.rejected):
        votes = [v for v in req.decisions if v.decision is not None
                 and (req.status == RequestStatus.approved or v.decision == "rejected")]
        if not votes:
            return None
        last = max(votes, key=lambda v: (v.decided_at or req.created_at, v.id))
        u = db.get(User, last.recorded_by_id or last.acting_id or last.approver_id)
        return u.full_name if u else None
    if req.status == RequestStatus.cancelled:
        h = (db.query(History).filter_by(entity_type="approval", entity_id=req.id, action=CLOSE_TEXT[CANCELLED])
             .order_by(History.id.desc()).first())
        u = db.get(User, h.typed_by_id or h.actor_id) if h and (h.typed_by_id or h.actor_id) else None
        return u.full_name if u else None
    return None


def _closed(db: Session, req: ApprovalRequest):
    raise HTTPException(409, {"code": "request_closed",
                              "message_he": already_handled(closed_by_name(db, req), STATUS_LABEL[req.status.value]),
                              "details": {"status": req.status.value}})


# ======================= הצבעה, ביטול, סגירה =======================

def lock_decisions(db: Session) -> None:
    """כל ההחלטות על בקשות אישור (קול, תפקיד-על, ביטול, עריכה, tick) רצות אחת אחרי השנייה (FIX53, החלטה 1220).

    נעילת advisory עד סוף הטרנזקציה. נעילה אחת לכולן ולא נעילה לכל בקשה: ביצוע של בקשה בודק וסוגר גם בקשות
    אחרות (`recheck_others`), ושתי נעילות שורה בסדר הפוך היו חוסמות זו את זו. אחרי הנעילה קוראים הכול מחדש,
    כי ייתכן שהטרנזקציה שחיכינו לה שינתה את הבקשה, את הקולות או את האירוע."""
    db.flush()
    db.execute(text("SELECT pg_advisory_xact_lock(hashtext('approvals'))"))
    db.expire_all()


def lock_schedule(db: Session) -> None:
    """FIX68 (#352, החלטה 1380): כל בדיקת התנגשויות שאחריה כותבים (יצירה, עריכה לפני פרסום, "לאשר ולפרסם",
    שינוי תאריך, שינוי רשימה, ביצוע בקשה, שרשרת) רצה אחרי שהבדיקה הקודמת נשמרה. אחרת שתי מרכזות שיוצרות
    באותו רגע מבחן לאותו יום לא רואות זו את זו, ושתיהן מתפרסמות בלי אישור.

    זו אותה נעילה של `lock_decisions` ולא נעילה נפרדת: ביצוע בקשה (שכבר מחזיק את הנעילה) בודק התנגשויות,
    ושתי נעילות שנלקחות בסדר הפוך היו חוסמות זו את זו. הנעילה נכנסת שוב בלי המתנה כשהטרנזקציה כבר מחזיקה
    בה. רק אם חיכינו לטרנזקציה אחרת קוראים את הנתונים מחדש (כמו ב-`lock_decisions`)."""
    if not db.execute(text("SELECT pg_try_advisory_xact_lock(hashtext('approvals'))")).scalar():
        lock_decisions(db)


def _lock(db: Session, req: ApprovalRequest) -> None:
    """נעילה לפני החלטה על req. 404 אם הבקשה נמחקה בזמן ההמתנה (האירוע נמחק)."""
    rid = req.id
    lock_decisions(db)
    if db.get(ApprovalRequest, rid) is None:
        raise HTTPException(404, "הבקשה לא נמצאה")


def _all_approved(req: ApprovalRequest) -> bool:
    return bool(req.decisions) and all(v.decision == "approved" for v in req.decisions)


def _close(db: Session, req: ApprovalRequest, status: RequestStatus, outcome: str, actor: User | None,
           reason: str | None = None) -> None:
    req.status = status
    req.closed_at = now()
    req.close_reason = reason or CLOSE_TEXT.get(outcome)
    ex = EXECUTORS.get(req.kind)
    if ex and ex.close:
        ex.close(db, req, outcome, actor)


def _alternatives_text(db: Session, req: ApprovalRequest) -> str:
    ev = _events()
    event = req.event
    allowed = ev.date_rules_checker(db, event) if req.kind in (RequestKind.date, RequestKind.chain) else None
    alts = ev.alternatives_for(db, event, _target_date(req), allowed=allowed)
    return ("מועדים חלופיים: " + ", ".join(fmt_date(date.fromisoformat(a["date"])) for a in alts)) if alts \
        else "אין תאריך פנוי בטווח"


def _notify_open_voters(db: Session, req: ApprovalRequest, kind: str, title: str, body: str | None = None) -> None:
    for v in req.decisions:
        if v.decision is None:
            notify(db, db.get(User, v.acting_id or v.approver_id), kind, title, body=body, link=request_link(req),
                   ref_type="approval", ref_id=req.id)


def vote(db: Session, req: ApprovalRequest, user: User, decision: str, note: str | None) -> ApprovalRequest:
    """קול של מאשרת (או מחליפה). דחייה מחייבת נימוק. בלי commit."""
    if decision not in ("approved", "rejected"):
        bad("החלטה לא תקינה")
    _lock(db, req)  # שני קולות באותו רגע (או לחיצה כפולה): השני רואה את הראשון, והבקשה מתבצעת פעם אחת
    mine = [v for v in req.decisions if v.decision is None and can_vote(db, user, v)]
    if req.status != RequestStatus.pending:
        if mine or can_view_request(db, user, req):
            _closed(db, req)
        forbid()
    by_secretary = not mine and is_secretary(user)
    if by_secretary:
        return _vote_by_secretary(db, req, user, decision, note)
    if not mine:
        forbid("הבקשה לא ממתינה לאישור שלך")
    note = (note or "").strip() or None
    if decision == "rejected" and not note:
        bad("דחייה מחייבת נימוק")
    for v in mine:
        v.decision, v.note, v.decided_at, v.recorded_by_id = decision, note, now(), user.id
        if user.id != v.approver_id:
            v.acting_id = user.id
        on_behalf = {"on_behalf_of": v.approver.full_name} if user.id != v.approver_id else None
        record(db, "approval", req.id, "אישור" if decision == "approved" else "דחייה", actor=user, approver=user,
               reason=note, new=on_behalf)
    if decision == "rejected":
        _reject(db, req, user, note)
    elif _all_approved(req):
        execute(db, req, user)
    db.flush()
    return req


def _vote_by_secretary(db: Session, req: ApprovalRequest, user: User, decision: str,
                       note: str | None) -> ApprovalRequest:
    """המזכירה מאשרת בשם המרכזות שהתירו זאת בהגדרות שלהן (R2, ט60; החלטה 505): רק הקולות שלהן
    (`secretary_votes`), כל אחד נרשם בנפרד בהיסטוריה – מי אישרה (המזכירה) ובשם מי (המרכזת), וכל מרכזת מקבלת
    הודעה. הקולות של מי שלא התירה נשארים פתוחים, והבקשה מתבצעת רק כשכל הקולות אושרו (ט890; החלטה 1350).
    דחייה – רק המרכזת עצמה. בלי commit."""
    if decision != "approved":
        forbid("המזכירות יכולות רק לאשר במקום מרכזת שלא ענתה. דחייה – רק המרכזת")
    votes = secretary_votes(db, req, secretary=user)
    if not votes:
        if secretary_votes(db, req):
            forbid(NOT_ASSIGNED)  # U5 (#412): מרכזת שהתירה, אבל לא שויכה למזכירה הזו
        forbid("המרכזת לא התירה למזכירות לאשר בשמה בקשה כזו")
    note = (note or "").strip() or None
    t = now()
    for v in votes:
        v.decision, v.note, v.decided_at, v.recorded_by_id = "approved", note, t, user.id
        coordinator = db.get(User, v.acting_id or v.approver_id)  # מי שהקול חיכה לה (המאשרת או המחליפה)
        record(db, "approval", req.id, "אישור של המזכירות במקום המרכזת", actor=v.approver, typed_by=user,
               approver=user, reason=note, new={"on_behalf_of": v.approver.full_name, "by_secretary": user.full_name})
        notify(db, coordinator, "approval_by_secretary",
               f"{user.full_name} אישרה במקומך את בקשת האישור: {req.event.title}",
               body="בהתאם להגדרה שלך, המזכירות רשאיות לאשר בשמך בקשות כאלה", link=request_link(req),
               ref_type="approval", ref_id=req.id)
    if _all_approved(req):
        execute(db, req, user)
    db.flush()
    return req


def decide_instead(db: Session, req: ApprovalRequest, user: User, approve: bool, reason: str) -> bool:
    """תפקיד-על מכריעה בכל הקולות הפתוחים במקום המרכזות. ההרשאה, הסיבה, ההיסטוריה וההודעה למרכזת –
    services/super_role, שגם נועל לפני הבדיקה (`lock_decisions`). בלי commit.
    מחזירה False כשהאישור לא בוצע: הבדיקה החוזרת (F5) מצאה שהמצב השתנה, והבקשה בוטלה (החלטות 502, 1001)."""
    for v in req.decisions:
        if v.decision is None:
            v.decision = "approved" if approve else "rejected"
            v.note, v.decided_at, v.recorded_by_id = reason, now(), user.id
    if approve:
        done = execute(db, req, user)
    else:
        _reject(db, req, user, reason)
        done = True
    db.flush()
    return done


def _sent_by(req: ApprovalRequest) -> str:
    """בתשובה לבעלת האירוע: מי שלחה את הבקשה, כשזו לא היא (החלטה 1581)."""
    sender = req.typed_by or req.sent_actor
    return f"\nהבקשה נשלחה על ידי {sender.full_name}" if sender else ""


def _reject(db: Session, req: ApprovalRequest, user: User, note: str | None) -> None:
    event = req.event
    _close(db, req, RequestStatus.rejected, REJECTED, user, reason=note)
    record(db, "event", event.id, "בקשת אישור נדחתה", actor=user, reason=note, approver=user)
    notify(db, req.requester, "approval_result", f"הבקשה נדחתה: {event.title}",
           body=f"{user.full_name}: {note}\n{_alternatives_text(db, req)}{_sent_by(req)}", link=request_link(req),
           ref_type="approval", ref_id=req.id)
    _notify_open_voters(db, req, "approval_cancelled", f"הבקשה נסגרה (נדחתה): {event.title}")


def _cancel_stale(db: Session, req: ApprovalRequest, actor: User | None, stale: str, *, voters_title: str) -> None:
    _close(db, req, RequestStatus.cancelled, STALE, actor, reason=stale)
    record(db, "approval", req.id, CLOSE_TEXT[STALE], reason=stale)
    event = req.event
    notify(db, req.requester, "approval_stale", f"הבקשה בוטלה כי המצב השתנה: {event.title}",
           body=f"{stale}. אפשר לשלוח בקשה חדשה.\n{_alternatives_text(db, req)}", link=request_link(req),
           ref_type="approval", ref_id=req.id)
    for v in req.decisions:
        notify(db, db.get(User, v.acting_id or v.approver_id), "approval_cancelled",
               f"{voters_title}: {event.title}", body=stale, link=request_link(req),
               ref_type="approval", ref_id=req.id)


def recheck_others(db: Session, done: ApprovalRequest, actor: User | None) -> int:
    """שתי מרכזות ביקשו באותו זמן את אותו יום (הצעת האפיון 18.12 §6.2, החלטה 502): הראשונה שמאושרת תופסת,
    וכל בקשה פתוחה אחרת בטווח של המנוע עוברת מיד חישוב מחדש. אם נוצרה לה התנגשות חדשה – היא מתבטלת
    (כמו בבדיקה החוזרת לפני ביצוע), והמבקשת מקבלת מועדים חלופיים. בלי commit."""
    db.flush()
    days = {_target_date(done), done.event.date}
    chain = _chain(db, done)
    days |= {date.fromisoformat(s["to"]) for s in (chain.steps if chain else [])}
    n = 0
    for other in db.query(ApprovalRequest).filter(ApprovalRequest.status == RequestStatus.pending,
                                                  ApprovalRequest.id != done.id).all():
        if other.kind != RequestKind.chain and \
                min(abs((_target_date(other) - d).days) for d in days) > engine.WINDOW + 7:
            continue  # רחוק מדי מהיום שנתפס – לא יכולה להיווצר התנגשות (ימים חסומים עד WINDOW)
        ex = EXECUTORS.get(other.kind)
        stale = ex.recheck(db, other) if ex and ex.recheck else None
        if stale:
            _cancel_stale(db, other, actor, stale, voters_title="הבקשה בוטלה כי היום נתפס בינתיים")
            n += 1
    return n


def execute(db: Session, req: ApprovalRequest, approver: User | None, *, no_clash: bool = False) -> bool:
    """כולן אישרו: בדיקה חוזרת (F5), ואז ביצוע. אם המצב השתנה – הבקשה מתבטלת וכולן מקבלות הודעה.
    no_clash: לא נשאר מי שצריכה לאשר, כי ההתנגשויות ירדו (FIX79, החלטה 1510). ההודעה למבקשת אומרת זאת."""
    ex = EXECUTORS.get(req.kind)
    event = req.event
    stale = ex.recheck(db, req) if ex and ex.recheck else None
    if stale:
        _cancel_stale(db, req, approver, stale, voters_title="הבקשה שאישרת בוטלה כי המצב השתנה")
        return False
    req.status = RequestStatus.approved
    req.closed_at = now()
    if ex:
        ex.apply(db, req, approver)
    title = f"אין עוד התנגשות, הבקשה בוצעה: {event.title}" if no_clash else f"הבקשה אושרה: {event.title}"
    notify(db, req.requester, "approval_result", title, body=fmt_date(_target_date(req)) + _sent_by(req),
           link=request_link(req), ref_type="approval", ref_id=req.id)
    recheck_others(db, req, approver)
    return True


def _still_needed(db: Session, req: ApprovalRequest) -> set[int]:
    """מי עוד צריכה לאשר: מאשרות ההתנגשויות שנשארו, ובשרשרת גם בעלות המבחנים שזזים (שלא בוטלו)."""
    ids = {c["approver_id"] for c in (req.clashes or []) if c.get("kind") == engine.CLASH and c.get("approver_id")}
    row = _chain(db, req)
    if row is not None:
        for s in [*(row.steps or []), *(row.kodesh_makeups or [])]:
            e = db.get(Event, int(s["event_id"]))
            if e is not None and e.status != EventStatus.cancelled:
                ids.add(e.owner_id)
    return ids


def drop_cancelled_clash(db: Session, cancelled: Event, actor: User | None) -> int:
    """אירוע בוטל (FIX79, #369, החלטה 1510): בבקשות פתוחות אחרות שהוא היה בהן התנגשות, ההתנגשות יורדת,
    והקול הפתוח של מי שכבר לא נפגעת מוסר (וההתראות שלה על הבקשה נסגרות). אם לא נשאר קול פתוח – הבדיקה
    החוזרת והביצוע הרגילים. זה לא אישור אוטומטי (עסקי §8.2 #7): אין עוד התנגשות שמישהי צריכה לאשר.
    בלי commit. מחזירה כמה בקשות השתנו."""
    n = 0
    for req in db.query(ApprovalRequest).filter(ApprovalRequest.status == RequestStatus.pending,
                                                 ApprovalRequest.event_id != cancelled.id).all():
        gone = [c for c in (req.clashes or []) if c.get("event_id") == cancelled.id]
        if not gone:
            continue
        req.clashes = [c for c in (req.clashes or []) if c.get("event_id") != cancelled.id]
        needed = _still_needed(db, req)
        dropped = [v for v in req.decisions if v.decision is None and v.approver_id not in needed]
        for v in dropped:
            for uid in {v.approver_id, v.acting_id} - {None}:
                mark_handled(db, "approval", req.id, actor, user_id=uid)  # ההתראות שלה על הבקשה
            req.decisions.remove(v)
        record(db, "approval", req.id, "ההתנגשות ירדה: המבחן המתנגש בוטל", actor=actor,
               old={"event_id": cancelled.id, "title": cancelled.title,
                    "approvers": [v.approver.full_name for v in dropped]})
        n += 1
        db.flush()
        if req.decisions and any(v.decision is None for v in req.decisions):
            continue  # מחכים רק למי שעוד נפגעת
        execute(db, req, None, no_clash=True)
    db.flush()
    return n


@bus.subscribe(bus.EventCancelled)
def _on_event_cancelled(db: Session, ev: bus.EventCancelled) -> None:
    drop_cancelled_clash(db, ev.event, ev.actor)


def cancel_by_requester(db: Session, req: ApprovalRequest, user: User) -> None:
    """המבקשת (או מי שמנהלת את האירוע בשמה) מבטלת בקשה פתוחה (070). בלי commit.
    `user` היא מי שביטלה בפועל: ההיסטוריה נרשמת בשם המבקשת, ו-typed_by היא מי שהקלידה (FIX9)."""
    _lock(db, req)
    if not can_cancel(db, user, req):
        forbid("רק המבקשת יכולה לבטל את הבקשה")
    owner = req.requester
    if req.status != RequestStatus.pending:
        _closed(db, req)
    _notify_open_voters(db, req, "approval_cancelled", f"הבקשה בוטלה על ידי המבקשת: {req.event.title}")
    _close(db, req, RequestStatus.cancelled, CANCELLED, owner)
    record(db, "approval", req.id, CLOSE_TEXT[CANCELLED], actor=owner,
           typed_by=user if user.id != owner.id else None)


def cancel_for_edit(db: Session, event: Event, user: User) -> int:
    """עריכה של אירוע ממתין מבטלת את הבקשה הישנה (076). הבדיקה מחדש – בזרימת העריכה. בלי commit.
    הקוראת נועלת (`lock_decisions`) לפני שהיא בודקת את סטטוס האירוע."""
    n = 0
    for req in db.query(ApprovalRequest).filter_by(event_id=event.id, status=RequestStatus.pending).all():
        _notify_open_voters(db, req, "approval_cancelled", f"הבקשה בוטלה כי האירוע נערך: {event.title}")
        _close(db, req, RequestStatus.cancelled, EDITED, user)
        record(db, "approval", req.id, CLOSE_TEXT[EDITED], actor=user)
        n += 1
    db.flush()
    return n


# ======================= המשימה approvals.tick (071) =======================

def _notify_escalated(db: Session, req: ApprovalRequest) -> None:
    """בקשה רגילה הפכה לדחופה: מי שעוד לא ענתה מקבלת פעמון ומייל מיד, כמו בבקשה דחופה חדשה (החלטות 507, 1222)."""
    for v in req.decisions:
        if v.decision is None:
            instead = f" (במקום {v.approver.full_name})" if v.acting_id else ""
            notify(db, db.get(User, v.acting_id or v.approver_id), "approval_request",
                   f"בקשת אישור הפכה לדחופה{instead}: {req.event.title}",
                   body=f"המבחן מתקרב. יעד לתשובה: {fmt_datetime(req.due_at)}", link=request_link(req),
                   channels=("in_app", "email"), urgent=True, ref_type="approval", ref_id=req.id)


def tick(db: Session) -> dict:
    """דחיפות אוטומטית, תזכורת באמצע, פקיעה בסוף, והחזרה מהמחליפה. אידמפוטנטית, בלי commit.
    אין אישור אוטומטי בשום מקרה (עסקי §8.2 #7). בקשה שכל המאשרות כבר אישרו ונשארה פתוחה (נתקעה לפני FIX53)
    מתבצעת, ולא פוקעת (החלטה 1220)."""
    escalated = reminded = expired = completed = 0
    lock_decisions(db)
    sd = SchoolDays(db)
    t = now()
    rerouted = reroute_votes(db)
    for req in db.query(ApprovalRequest).filter(ApprovalRequest.status == RequestStatus.pending).all():
        if req.status != RequestStatus.pending:
            continue  # נסגרה בסבב הזה (recheck_others אחרי ביצוע של בקשה אחרת)
        if _all_approved(req):
            last = max(req.decisions, key=lambda v: (v.decided_at or req.created_at, v.id))
            execute(db, req, db.get(User, last.recorded_by_id or last.acting_id or last.approver_id))
            completed += 1
            continue
        if not req.urgent and is_auto_urgent(db, urgency_date(db, req), sd):
            # UML §10.2: "ממתינה – דחופה". היעד מתקצר ל-12 שעות מעכשיו, אם זה מוקדם מהיעד הקיים
            hours = app_settings.get("approval.response_hours.urgent", db)
            req.urgent = True
            due = deadline_after(db, t, hours, sd)
            if due < req.due_at:
                req.due_at = due
                req.reminder_at = min(req.reminder_at or due, deadline_after(db, t, hours / 2, sd))
            record(db, "approval", req.id, "הפכה לדחופה", new={"due_at": req.due_at})
            escalated += 1
            if t < req.due_at:
                _notify_escalated(db, req)
                if t >= _half_time(req):
                    req.reminded = True  # ההודעה הזו היא גם התזכורת: לא שולחים שני מיילים באותו סבב
        if t >= req.due_at:
            names = ", ".join(v.approver.full_name for v in req.decisions if v.decision is None)
            _close(db, req, RequestStatus.expired, EXPIRED, None)
            record(db, "approval", req.id, CLOSE_TEXT[EXPIRED], new={"not_answered": names})
            notify(db, req.requester, "approval_expired", f"הבקשה בוטלה כי לא נענתה: {req.event.title}",
                   body=f"לא ענו: {names}. {_alternatives_text(db, req)}", link=request_link(req),
                   ref_type="approval", ref_id=req.id)
            expired += 1
            continue
        if not req.reminded and t >= _half_time(req):
            req.reminded = True
            for v in req.decisions:
                if v.decision is None:
                    # מייל עכשיו, והבקשה מופיעה גם בסיכום היומי (הספק "approval" במסך הבית)
                    notify(db, db.get(User, v.acting_id or v.approver_id), "approval_reminder",
                           f"תזכורת: בקשת אישור ממתינה – {req.event.title}",
                           body=f"יעד לתשובה: {fmt_datetime(req.due_at)}", link=request_link(req),
                           channels=("in_app", "email"), urgent=req.urgent, ref_type="approval", ref_id=req.id)
            reminded += 1
    db.flush()
    return {"escalated": escalated, "reminded": reminded, "expired": expired, "rerouted": rerouted,
            "completed": completed}


# ======================= תצוגה =======================

def _person(u: User | None) -> dict | None:
    return {"id": u.id, "name": u.full_name, "phone": u.phone} if u else None


def _recorded_by(db: Session, v) -> str | None:
    """מי שרשמה את ההחלטה בשם המאשרת (מזכירה), או None. קול שעוד לא הוחלט – בלי שאילתה (FIX8 #208)."""
    if v.recorded_by_id is None or v.recorded_by_id in (v.approver_id, v.acting_id):
        return None
    rec = db.get(User, v.recorded_by_id)
    return rec.full_name if rec is not None else None


def requests_out(db: Session, reqs: list[ApprovalRequest], viewer: User) -> list[dict]:
    """request_out לרשימה: התחום של הצופה מחושב פעם אחת, ולא לכל בקשה (FIX75, החלטה 1470)."""
    scope = manage_scope(db, viewer) if has_role(viewer, Role.coordinator, Role.secretary) else None  # גם השיוך של מזכירה (U5)
    allowed = secretary_allowed_for(db, reqs, viewer) if is_secretary(viewer) else None
    return [request_out(db, r, viewer, scope=scope, allowed=allowed) for r in reqs]


def request_out(db: Session, req: ApprovalRequest, viewer: User | None = None, *,
                scope: ManageScope | None = None, allowed: dict[int, bool] | None = None) -> dict:
    e = req.event
    approvers = []
    for v in req.decisions:
        sub = db.get(User, v.acting_id) if v.acting_id and v.acting_id != v.approver_id else None
        approvers.append({
            "user_id": v.approver_id, "name": v.approver.full_name, "phone": (sub or v.approver).phone,
            "own_phone": v.approver.phone, "substitute": sub.full_name if sub else None,
            "substitute_phone": sub.phone if sub else None, "decision": v.decision, "note": v.note,
            "decided_at": v.decided_at.isoformat() if v.decided_at else None,
            "decided_by": _recorded_by(db, v),
        })
    clashes = [{"event_id": c.get("event_id"), "title": c.get("title"), "date": c.get("date"),
                "owner_name": c.get("owner_name"), "count": len(c.get("student_ids") or []),
                "subkind_label": engine.SUBKIND_LABEL.get(c.get("subkind"), c.get("subkind"))}
               for c in (req.clashes or []) if c.get("kind") == engine.CLASH]
    out = {
        "id": req.id, "kind": req.kind.value, "kind_label": REQ_KIND_LABEL.get(req.kind.value, req.kind.value),
        "status": req.status.value,
        "status_label": ("ממתינה – דחופה" if req.status == RequestStatus.pending and req.urgent
                         else STATUS_LABEL[req.status.value]),
        "urgent": req.urgent, "created_at": req.created_at.isoformat(), "due_at": req.due_at.isoformat(),
        "closed_at": req.closed_at.isoformat() if req.closed_at else None, "close_reason": req.close_reason,
        "reason": req.reason, "old_value": req.old_value, "new_value": req.new_value,
        "target_date": _target_date(req).isoformat(),
        "event": {"id": e.id, "title": e.title, "date": e.date.isoformat(), "time": e.time.strftime("%H:%M"),
                  "status": e.status.value},
        "requester": _person(req.requester), "approvers": approvers, "clashes": clashes,
        "can_vote": False, "can_cancel": False, "approve_only": False, "secretary_on_behalf": [],
    }
    if req.kind == RequestKind.chain:
        from . import chain
        out["chain"] = chain.request_view(db, req)
    elif req.kind == RequestKind.date:
        from . import chain
        view = chain.request_view(db, req)  # FIX69: הזזה רגילה ליום של מבחן קודש – מי עוברת להשלמה
        out["kodesh_makeups"] = view["kodesh_makeups"] if view else []
    if viewer is not None and req.status == RequestStatus.pending:
        out["can_vote"] = any(v.decision is None and can_vote(db, viewer, v) for v in req.decisions)
        out["can_cancel"] = can_cancel(db, viewer, req, scope=scope)
        if not out["can_vote"] and is_secretary(viewer) and (votes := secretary_votes(db, req, allowed, viewer)):
            out["can_vote"] = out["approve_only"] = True  # מזכירה: רק אישור, במקום מרכזת שלא ענתה
            # על אילו מרכזות האישור חל. מי שלא ברשימה – מאשרת בעצמה (ט890, החלטה 1350)
            out["secretary_on_behalf"] = [v.approver.full_name for v in votes]
    return out


def open_requests_loaded(db: Session) -> list[ApprovalRequest]:
    """כל הבקשות הפתוחות לפי יעד התשובה, עם הקולות, המאשרות, המחליפות, האירוע והמבקשת (FIX75, החלטה 1470)."""
    votes = selectinload(ApprovalRequest.decisions)
    return (db.query(ApprovalRequest).filter(ApprovalRequest.status == RequestStatus.pending)
            .options(votes.selectinload(ApprovalDecision.approver), votes.selectinload(ApprovalDecision.acting),
                     selectinload(ApprovalRequest.event), selectinload(ApprovalRequest.requester))
            .order_by(ApprovalRequest.due_at).all())


def pending_for(db: Session, user: User) -> list[ApprovalRequest]:
    """בקשות פתוחות שממתינות לקול שלי (כולל כמחליפה). מרכזת שלא זמינה – הכול אצל המחליפה.
    מזכירה: בקשות שהמרכזת התירה לאשר בשמה (R2, #241)."""
    reqs = open_requests_loaded(db)
    if is_secretary(user) and not has_role(user, Role.coordinator):
        allowed = secretary_allowed_for(db, reqs, user)
        return [r for r in reqs if secretary_may_approve(db, r, allowed, user)]
    return [r for r in reqs if any(v.decision is None and can_vote(db, user, v) for v in r.decisions)]


def sent_by(db: Session, user: User, limit: int = 200) -> list[ApprovalRequest]:
    """בקשות ששלחתי (או ששלחתי בשם מרכזת, כמזכירה), מהחדשה לישנה."""
    return (db.query(ApprovalRequest).join(Event, Event.id == ApprovalRequest.event_id)
            .filter(or_(ApprovalRequest.requester_id == user.id, Event.typed_by_id == user.id,
                        ApprovalRequest.typed_by_id == user.id))
            .order_by(ApprovalRequest.id.desc()).limit(limit).all())
