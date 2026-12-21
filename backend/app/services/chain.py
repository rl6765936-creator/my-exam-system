"""שרשרת החלפות: חיפוש, הצעה, אישור וביצוע (Issue #166, C2; משימות 086, 087).

אפיון: עסקי §6.1.2, §8.2 · טכנולוגי §4.4, §5.4, §15.3 · UML §7.2, BR-09, F5 · הצעת האפיון 18.12 §3, §6.2 · החלטות 830–840.

מתי: שינוי תאריך נתקל בהתנגשות, והמערכת מציעה (לא מזיזה לבד) מבחנים נוספים שאפשר להזיז כדי שהמבחן יוכל לזוז.

חיפוש (`search`, לא כותבת כלום)
-------------------------------
- מבחן 1 עובר ליום המבוקש. כל מבחן שמתנגש איתו חייב לזוז (או שהמבחן שנבחר לו תאריך אחר), וכן הלאה, עד התקרה
  `chain.max_swaps` (בטבלת settings, ברירת מחדל 3 מבחנים **כולל הראשון**; ⏳ ט3). זה חיפוש לרוחב לפי מספר
  המבחנים שזזים, ובכל שלב מנסים את כל התאריכים המותרים למבחן המתנגש, כולל היום שהמבחן הקודם פינה
  (החלפה ממש: "מבחן 1 עובר למקום של מבחן 2, ומבחן 2 למקום של מבחן 3").
- רק מבחנים פנימיים שפורסמו, "ניתן לדחייה" ולא "קבוע", ורק בטווח הדחייה וההקדמה שלהם (`events.date_rules_error`).
  מבחן חיצוני לא זז. **מבחן קודש לא זז** (החלטה 834): תלמידה שמבחן הקודש שלה נופל באותו יום עם מבחן שהוזז
  עוברת אוטומטית להשלמה של מבחן הקודש, ואם לפי השעות והמשך אפשר לעשות את שניהם – היא יכולה לבחור לחזור ליום
  המקורי (`return_to_kodesh_day`). המרכזת של מבחן הקודש מאשרת כמו כל מרכזת שנפגעת.
  אותו כלל חל גם בהזזה רגילה של מבחן אחד, בלי שרשרת (`kodesh_for_move`, FIX69, החלטה 1390).
- כל תצורה נבדקת במנוע ההתנגשויות (`clash.classify`) כשכל המבחנים שזזו נבדקים יחד, כולל הימים החסומים (UML §7.2).
- התוצאה: עד `alternatives.count` שרשראות, ממוינות לפי מספר המבחנים, אחר כך כמה תלמידות עוברות להשלמת קודש,
  אחר כך כמה תלמידות מושפעות, ובסוף סך ההזזה בימים. כל שרשרת מחזירה תחזית (מבחנים, מרכזות, תלמידות).

הצעה, אישור וביצוע
------------------
`request` שולחת בקשת אישור אחת (kind=chain) עם ישות `Chain` (הצעדים לפי הסדר, והשלמות הקודש), לכל המרכזות
שמבחן שלהן זז (ולמרכזת הקודש). כולן אישרו ← בדיקה חוזרת (F5, `stale_reason`: מבחן שהשתנה או התנגשות חדשה) ← ביצוע
בטרנזקציה אחת (`apply`): כל ההזזות דרך `events.apply_date_change`, וההשלמות של מבחן הקודש (התלמידות מחושבות
מחדש בביצוע, החלטה 1120). מרכזת אחת דחתה ←
אף מבחן לא זז, והמבחנים שלה לא יוצעו שוב באותו יום יעד: מחשבים פתרון אחר ומציעים אותו למבקשת (`propose_again`).
"""
from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import date, timedelta
from typing import Any

from sqlalchemy import or_
from sqlalchemy.orm import Session, selectinload

from ..clock import today
from ..models import (
    EXAM_TYPES, ApprovalRequest, AttStatus, Chain, Debt, DebtReason, DebtStatus, Event, EventStatus, EventType, RequestKind,
    RequestStatus, Student, User,
)
from ..security import bad, is_kodesh_domain
from . import app_settings, bus
from . import clash as engine
from .event_edit import notify_change
from .groups import participant_ids
from .history import record
from .notify import mark_handled, notify
from .school_calendar import SchoolDays
from .util import fmt_date

MAX_STATES = 4000  # הגנה: כמה תצורות נבדקות לכל היותר בחיפוש אחד
HORIZON_DAYS = 150  # אילו מבחנים נטענים לחיפוש: סביב התאריכים הרלוונטיים
CLASH_SUBKINDS = {"same_day", "blocked_existing", "blocked_new"}


# ======================= כללי זכאות להזזה =======================

def is_kodesh_exam(e: Event) -> bool:
    return e.type in EXAM_TYPES and (is_kodesh_domain(e) or bool(e.subject and e.subject.is_kodesh))


def movable(e: Event) -> bool:
    """רק מבחן פנימי שפורסם, "ניתן לדחייה" ולא "קבוע" (עסקי §6.1.2 סעיף 3). חיצוני וקודש לא זזים."""
    return (e.type in EXAM_TYPES and e.type != EventType.external_exam and e.status == EventStatus.published
            and bool(e.postponable) and not e.fixed and not is_kodesh_exam(e))


def chain_allowed_for(e: Event) -> bool:
    return movable(e)


# ======================= העולם: המבחנים הפעילים =======================

@dataclass
class Eval:
    blockers: set[int] = field(default_factory=set)  # מבחנים שזזים-אפשר שצריכים לזוז
    dead: bool = False  # התנגשות שאי אפשר לפתור בהוספת הזזה
    kodesh: dict[int, tuple[set[int], bool]] = field(default_factory=dict)  # מבחן קודש ← (תלמידות, אפשר לחזור)


class World:
    """המבחנים הפעילים (פורסמו או ממתינים לאישור) בסביבת התאריכים של הבקשה, נטענים פעם אחת."""

    def __init__(self, db: Session, event: Event, target: date):
        from . import events as ev_svc
        self.db, self.ev_svc = db, ev_svc
        self.sd = SchoolDays(db)
        lo = min(event.date, target) - timedelta(days=HORIZON_DAYS)
        hi = max(event.date, target) + timedelta(days=HORIZON_DAYS)
        rows = (db.query(Event).options(selectinload(Event.participants), selectinload(Event.owner),
                                        selectinload(Event.subject))
                .filter(Event.status.in_(engine.ACTIVE), Event.type.in_(list(EXAM_TYPES)),
                        Event.date.between(lo, hi)).all())
        self.events: dict[int, Event] = {e.id: e for e in rows}
        self.events.setdefault(event.id, event)
        self.ex: dict[int, engine.Existing] = {i: engine.Existing.of(e) for i, e in self.events.items()}
        self._neighbors: dict[int, list[engine.Existing]] = {}
        self._cands: dict[int, list[date]] = {}
        self._rules: dict[tuple[int, date], bool] = {}

    def neighbors(self, i: int) -> list[engine.Existing]:
        if i not in self._neighbors:
            mine = self.ex[i].student_ids
            self._neighbors[i] = [o for o in self.ex.values() if o.id != i and o.student_ids & mine]
        return self._neighbors[i]

    def ok_date(self, e: Event, d: date) -> bool:
        key = (e.id, d)
        if key not in self._rules:
            self._rules[key] = d > today() and self.ev_svc.date_rules_error(self.db, e, d) is None
        return self._rules[key]

    def candidates(self, i: int) -> list[date]:
        """התאריכים שמותר להזיז אליהם את המבחן (ימי לימודים עתידיים, בטווח הדחייה וההקדמה), מהקרוב לרחוק."""
        if i not in self._cands:
            e = self.events[i]
            window = app_settings.get("alternatives.window_school_days", self.db)
            days = {self.sd.add(e.date, k) for k in range(-window, window + 1) if k}
            self._cands[i] = sorted((d for d in days if d != e.date and self.ok_date(e, d)),
                                    key=lambda d: (abs((d - e.date).days), d))
        return self._cands[i]

    def evaluate(self, moves: dict[int, date]) -> Eval:
        """כל המבחנים שזזו נבדקים יחד, כולל הימים החסומים: מי מתנגש עם מי, ומה אפשר לפתור בהזזה נוספת."""
        out = Eval()
        for m, nd in moves.items():
            me = self.ex[m]
            p = engine.ProposedEvent(date=nd, student_ids=me.student_ids, type=me.type,
                                     blocked_before=me.blocked_before, blocked_after=me.blocked_after, event_id=m,
                                     time=me.time, duration_minutes=me.duration_minutes)
            for o in self.neighbors(m):
                od = moves.get(o.id, o.date)
                oe = replace(o, date=od) if od != o.date else o
                sub = engine.classify(p, oe, self.sd)
                if sub is None:
                    continue
                oev = self.events[o.id]
                if o.id in moves:
                    if sub in CLASH_SUBKINDS:
                        out.dead = True  # שניהם כבר זזו, ואי אפשר לפתור בהוספת הזזה (תאריך אחר – ענף אחר)
                    continue
                if is_kodesh_exam(oev) and sub in ("same_day", "same_day_ok"):
                    stu, back = out.kodesh.get(o.id, (set(), True))
                    out.kodesh[o.id] = (stu | (me.student_ids & o.student_ids), back and sub == "same_day_ok")
                    continue
                if sub not in CLASH_SUBKINDS:
                    continue
                if movable(oev):
                    out.blockers.add(o.id)
                else:
                    out.dead = True
        return out


# ======================= חיפוש =======================

def _option(world: World, moves: dict[int, date], ev: Eval, requester_id: int | None) -> dict[str, Any]:
    steps: list[dict[str, Any]] = []
    students: set[int] = set()
    shift = 0
    for i, nd in moves.items():
        e = world.events[i]
        ids = set(participant_ids(e))
        students |= ids
        shift += abs((nd - e.date).days)
        steps.append({"event_id": i, "title": e.title, "from": e.date.isoformat(), "to": nd.isoformat(),
                      "coordinator": e.owner.full_name if e.owner else None, "coordinator_id": e.owner_id,
                      "students": len(ids)})
    kodesh: list[dict[str, Any]] = []
    for kid, (stu, back) in sorted(ev.kodesh.items()):
        k = world.events[kid]
        kodesh.append({"event_id": kid, "title": k.title, "date": k.date.isoformat(),
                       "coordinator": k.owner.full_name if k.owner else None, "coordinator_id": k.owner_id,
                       "student_ids": sorted(stu), "students": len(stu), "can_return": back})
        students |= stu
    owners: dict[int, str] = {s["coordinator_id"]: s["coordinator"] for s in steps if s["coordinator_id"]}
    owners.update({k["coordinator_id"]: k["coordinator"] for k in kodesh if k["coordinator_id"]})
    approvers: list[str] = sorted(n for uid, n in owners.items() if uid != requester_id)
    return {
        "steps": steps, "kodesh_makeups": kodesh, "exams": len(steps),
        "coordinators": sorted(owners.values()), "approvers": approvers,
        "students": len(students), "kodesh_students": sum(k["students"] for k in kodesh), "shift_days": shift,
    }


def search(db: Session, event: Event, target: date, *, max_exams: int | None = None, limit: int | None = None,
           avoid: set[tuple[int, date]] | None = None) -> list[dict[str, Any]]:
    """שרשראות אפשריות להזזת `event` ל-`target`, מהטובה לפחות טובה. לא משנה נתונים.

    max_exams – התקרה (ברירת מחדל מההגדרה chain.max_swaps). avoid – זוגות (מבחן, תאריך) שלא להציע
    (מרכזת שדחתה אותם)."""
    from . import events as ev_svc
    if not movable(event) or target == event.date:
        return []
    if ev_svc.date_rules_error(db, event, target):
        return []
    ceiling = max_exams or app_settings.get("chain.max_swaps", db)
    limit = limit or app_settings.get("alternatives.count", db)
    avoid = avoid or set()
    world = World(db, event, target)
    first = {event.id: target}
    seen = {frozenset(first.items())}
    level = [first]
    found: list[tuple[dict[int, date], Eval]] = []
    states = 0
    for n in range(1, ceiling + 1):
        nxt: list[dict[int, date]] = []
        for moves in level:
            states += 1
            if states > MAX_STATES:
                break
            ev = world.evaluate(moves)
            if ev.dead:
                continue
            if not ev.blockers:
                if n > 1:
                    found.append((moves, ev))
                continue
            if n >= ceiling:
                continue
            b = min(ev.blockers)  # מספיק לפצל על מתנגש אחד: כל פתרון מזיז אותו, או שהמבחן שהתנגש איתו קיבל תאריך אחר
            for d in world.candidates(b):
                if (b, d) in avoid:
                    continue
                new = {**moves, b: d}
                key = frozenset(new.items())
                if key not in seen:
                    seen.add(key)
                    nxt.append(new)
        if len(found) >= limit or states > MAX_STATES:
            break
        level = nxt
    options = [_option(world, m, ev, event.owner_id) for m, ev in found]
    options.sort(key=lambda o: (o["exams"], o["kodesh_students"], o["students"], o["shift_days"],
                                [s["to"] for s in o["steps"]]))
    return options[:limit]


def option_signature(steps: list[dict]) -> list[tuple[int, str]]:
    return [(int(s["event_id"]), str(s["to"])) for s in steps]


def avoided_after_rejections(db: Session, event: Event, target: date) -> set[tuple[int, date]]:
    """"מרכזת אחת מסרבת: מחפשים פתרון אחר" (הצעת האפיון §6.2). בקשות שרשרת קודמות של אותו מבחן ליום הזה שנדחו:
    ההזזות של המבחנים של המרכזת שדחתה (המבחן והיום שהוצעו לו) לא יוצעו שוב."""
    out: set[tuple[int, date]] = set()
    reqs = (db.query(ApprovalRequest).filter_by(event_id=event.id, kind=RequestKind.chain,
                                                status=RequestStatus.rejected).all())
    for req in reqs:
        if (req.new_value or {}).get("date") != target.isoformat():
            continue
        refusers = {v.approver_id for v in req.decisions if v.decision == "rejected"}
        chain = db.query(Chain).filter_by(request_id=req.id).first()
        for s in chain.steps if chain else []:
            e = db.get(Event, s["event_id"])
            if e is not None and e.owner_id in refusers:
                out.add((e.id, date.fromisoformat(s["to"])))
        for k in (chain.kodesh_makeups if chain else None) or []:
            ke = db.get(Event, k["event_id"])
            if ke is not None and ke.owner_id in refusers:
                # מרכזת הקודש סירבה להשלמה: אי אפשר לדעת איזה מבחן יצר אותה, ולכן נמנעים מכל הצעד של המבחן הזה
                out |= {(int(s["event_id"]), date.fromisoformat(s["to"])) for s in chain.steps
                        if int(s["event_id"]) != event.id}
    return out


def preview(db: Session, event: Event, target: date) -> list[dict[str, Any]]:
    return search(db, event, target, avoid=avoided_after_rejections(db, event, target))


def explain_none(db: Session, event: Event, target: date) -> str:
    """למה אין שרשרת (כשל, עסקי §6.1.2 סעיף 5): ההסבר שמוצג למרכזת, לפני הצעת תאריכים פנויים."""
    from . import events as ev_svc
    if event.type == EventType.external_exam:
        return "מבחן חיצוני לא זז ביוזמת המוסד"
    if is_kodesh_exam(event):
        return "מבחן קודש לא זז: התלמידה עוברת להשלמה"
    if not movable(event):
        return "המבחן מוגדר קבוע או לא ניתן לדחייה"
    err = ev_svc.date_rules_error(db, event, target)
    if err:
        return err
    ceiling = app_settings.get("chain.max_swaps", db)
    return (f"לא נמצאה שרשרת של עד {ceiling} מבחנים שפותרת את ההתנגשות: היא גוררת שינויים רבים מדי, "
            "או שיש מבחן שאי אפשר להזיז")


# ======================= הצעה: בקשת האישור =======================

def _locked_steps(db: Session, steps: list[dict]) -> Event | None:
    """מבחן בשרשרת (חוץ מהראשון, שנבדק בנקודת הקצה) שיש עליו בקשת אישור פתוחה – לא אפשר לשלוח שרשרת."""
    for s in steps:
        r = db.query(ApprovalRequest).filter_by(event_id=s["event_id"], status=RequestStatus.pending).first()
        if r is not None:
            return db.get(Event, s["event_id"])
    return None


def request(db: Session, event: Event, steps: list[dict], reason: str, actor: User, urgent: bool,
            typed_by: User | None = None, sent_actor: User | None = None) -> ApprovalRequest:
    """שליחת שרשרת שהוצעה בתחזית. השרת מחשב מחדש ומקבל רק שרשרת שעדיין מוצעת (השרשרת עלולה להשתנות בין
    התחזית לשליחה). הבקשה נשלחת לכל המרכזות שמבחן שלהן זז, והשרשרת נשמרת בישות `Chain`.
    actor – המבקשת (בעלת המבחן הראשון). sent_actor / typed_by – מי שלחה בפועל (החלטה 1580)."""
    from . import events as ev_svc
    if not (reason or "").strip():
        bad("סיבה היא שדה חובה")
    if not steps:
        bad("השרשרת ריקה")
    if int(steps[0]["event_id"]) != event.id:
        bad("הצעד הראשון בשרשרת חייב להיות המבחן שמזיזים")
    from . import approvals
    approvals.lock_schedule(db)  # FIX68 (החלטה 1380): השרשרת מחושבת אחרי שיצירה או שינוי במקביל נשמרו
    target = date.fromisoformat(steps[0]["to"])
    options = search(db, event, target, limit=50, avoid=avoided_after_rejections(db, event, target))
    wanted = option_signature(steps)
    chosen = next((o for o in options if option_signature(o["steps"]) == wanted), None)
    if chosen is None:
        bad("השרשרת כבר לא אפשרית. נסי שוב")
    locked = _locked_steps(db, chosen["steps"])
    if locked is not None:
        from fastapi import HTTPException
        raise HTTPException(409, {"code": "event_locked",
                                  "message_he": f"יש על המבחן {locked.title} בקשת אישור פתוחה. אפשר להמתין לה או לבקש לבטל אותה",
                                  "details": {"event_id": locked.id}})
    approvers = {s["coordinator_id"] for s in chosen["steps"] if s["coordinator_id"]}
    approvers |= {k["coordinator_id"] for k in chosen["kodesh_makeups"] if k["coordinator_id"]}
    approvers -= {actor.id}
    close_chain_again(db, event, sent_actor or actor)  # נשלחה שרשרת חדשה: ההצעה הקודמת טופלה (החלטה 1032)
    req = ev_svc.create_request(db, event=event, kind=RequestKind.chain, findings=[], requester=actor, reason=reason,
                                urgent_flag=urgent, old={"date": event.date.isoformat()},
                                new={"date": target.isoformat(), "exams": chosen["exams"]},
                                approver_ids=approvers, target_date=target, typed_by=typed_by, sent_actor=sent_actor,
                                # FIX69: דחיפות לפי התאריך המוקדם מכל הצעדים (החלטה 1391)
                                urgent_dates=[date.fromisoformat(s[x]) for s in chosen["steps"] for x in ("from", "to")])
    db.add(Chain(request_id=req.id,
                 steps=[{"event_id": s["event_id"], "from": s["from"], "to": s["to"]} for s in chosen["steps"]],
                 kodesh_makeups=[{"event_id": k["event_id"], "student_ids": k["student_ids"],
                                  "can_return": k["can_return"]} for k in chosen["kodesh_makeups"]] or None))
    if typed_by is not None:
        record(db, "approval", req.id, "נשלחה בשם המרכזת", actor=req.actor, typed_by=typed_by)
    if approvers and (typed_by is not None or req.sent_actor is not None):
        # FIX70 (#358): בעלת המבחן יודעת שמישהי אחרת שלחה שרשרת. בלי מאשרות השרשרת מתבצעת מיד, וההודעה
        # יוצאת בביצוע (למטה). #260: עם השם של מי שפעלה (החלטה 1581)
        notify_change(db, event, req.actor, typed_by, "שלחה בקשת שרשרת החלפות",
                      f"{fmt_date(event.date)} ← {fmt_date(target)}. סיבה: {reason}")
    if not approvers:
        db.flush()  # autoflush כבוי: בלי זה apply לא מוצא את ה-Chain ושום מבחן לא זז (FIX3)
        req.status = RequestStatus.approved
        ev_svc.apply_request(db, req, req.actor)
        # אין מאשרות, ולכן אין תשובה לבקשה: בעלת המבחן יודעת מההודעה הזו (החלטה 1581)
        notify_change(db, event, req.actor, typed_by, "ביצעה שרשרת החלפות", f"{len(chosen['steps'])} מבחנים זזו")
    return req


# ======================= בדיקה חוזרת וביצוע =======================

def current_steps(db: Session, req: ApprovalRequest) -> list[dict]:
    chain = db.query(Chain).filter_by(request_id=req.id).first()
    return list(chain.steps) if chain else []


def stale_reason(db: Session, req: ApprovalRequest) -> str | None:
    """F5, טכנולוגי §5.4: מבחן בשרשרת השתנה בזמן ההמתנה (סטטוס, תאריך, או לא מותר יותר להזיז אותו), או שנוצרה
    התנגשות שלא הייתה. מחזיר את הסיבה, או None. לא כותבת כלום."""
    steps = current_steps(db, req)
    if not steps:
        return "השרשרת ריקה"
    moves: dict[int, date] = {}
    for s in steps:
        e = db.get(Event, s["event_id"])
        if e is None or e.status != EventStatus.published or e.date.isoformat() != s["from"]:
            return f"מבחן בשרשרת השתנה בינתיים{': ' + e.title if e else ''}"
        if not movable(e):
            return f"המבחן {e.title} כבר לא ניתן להזזה"
        moves[e.id] = date.fromisoformat(s["to"])
    first = db.get(Event, steps[0]["event_id"])
    assert first is not None
    world = World(db, first, moves[first.id])
    for i, nd in moves.items():
        e = world.events[i]
        if i == first.id:
            # FIX23 (#264): גם היום של המבחן הראשון יכול להפוך בינתיים לחג – עם הסיבה המדויקת
            err = world.ev_svc.date_rules_error(db, e, nd)
            if err:
                return f"התאריך החדש של {e.title} כבר לא מותר: {err}"
        elif not world.ok_date(e, nd):
            return f"התאריך החדש של {e.title} כבר לא מותר"
    ev = world.evaluate(moves)
    if ev.dead or ev.blockers:
        names = ", ".join(world.events[i].title for i in sorted(ev.blockers)) or "מבחן אחר"
        return f"נוצרה התנגשות חדשה בשרשרת: {names}"
    chain = db.query(Chain).filter_by(request_id=req.id).first()
    # רק מבחן קודש חדש מבטל (מרכזת הקודש שלו לא אישרה). שינוי בתלמידות של מבחן קודש ידוע לא מבטל:
    # הן מחושבות מחדש בביצוע (FIX41, החלטה 1120)
    known = {int(k["event_id"]) for k in (chain.kodesh_makeups if chain else None) or []}
    new_kodesh = [world.events[k].title for k in ev.kodesh if k not in known]
    if new_kodesh:
        return "נוצרה התנגשות חדשה עם מבחן קודש: " + ", ".join(new_kodesh)
    return None


def apply(db: Session, req: ApprovalRequest, approver: User | None) -> None:
    """כולן אישרו: כל ההזזות באותה טרנזקציה (הכול או כלום – חריגה באמצע מבטלת את הכול), ואחריהן ההשלמות של מבחן
    הקודש. כל הזזה היא `events.apply_date_change`, עם כל מה שהיא גוררת (הודעות, ביטול בקשות, צינתוק, התראות)."""
    from . import events as ev_svc
    chain = db.query(Chain).filter_by(request_id=req.id).first()
    if chain is None:
        return
    steps = chain.steps
    plans = _current_kodesh_makeups(db, chain)  # לפני ההזזות: התלמידות כפי שהן עכשיו (FIX41)
    for s in steps:
        e = db.get(Event, s["event_id"])
        assert e is not None
        ev_svc.apply_date_change(db, e, date.fromisoformat(s["to"]), req.reason or "שרשרת החלפות", req.actor,
                                 typed_by=req.typed_by, tell_owner=False,
                                 approver=approver, by_chain=True)
    db.flush()
    _apply_kodesh_makeups(db, chain, plans, req.actor, approver, req.id, typed_by=req.typed_by)
    record(db, "approval", req.id, "שרשרת בוצעה", actor=req.actor, typed_by=req.typed_by, approver=approver,
           new={"steps": [{"event_id": s["event_id"], "to": s["to"]} for s in steps]})


def _apply_kodesh_makeups(db: Session, chain: Chain, plans: list[dict], actor: User, approver: User | None,
                          request_id: int | None, typed_by: User | None = None) -> None:
    """actor / typed_by – בשם מי נרשם בהיסטוריה ומי הקלידה (#260, החלטה 1580).

    ההשלמות של מבחני הקודש (`plans`, מחושבות מחדש – `_current_kodesh_makeups`), ומספרי החובות שנפתחו (בשביל
    "לחזור ליום המקורי"). משותף לשרשרת ולהזזה רגילה של מבחן אחד (FIX69)."""
    applied = []
    for k in plans:
        debt_ids = _send_to_kodesh_makeup(db, k, actor, approver, request_id, single=len(chain.steps) == 1,
                                          typed_by=typed_by)
        applied.append({**k, "debt_ids": debt_ids})
    if applied or chain.kodesh_makeups:
        chain.kodesh_makeups = applied or None


def _current_kodesh_makeups(db: Session, chain: Chain) -> list[dict]:
    """FIX41 (#294, החלטה 1120): התלמידות שעוברות להשלמת קודש מחושבות מחדש בביצוע, ולא נלקחות מהרשימה ששמורה
    מזמן השליחה. תלמידה שנוספה בינתיים למבחן בשרשרת (או למבחן הקודש) עוברת להשלמה, ותלמידה שהוצאה לא עוברת.
    גם "אפשר לחזור" מחושב מחדש. רק מבחני קודש שמרכזת הקודש שלהם כבר אישרה (השמורים): מבחן קודש חדש מבטל את
    השרשרת עוד בבדיקה החוזרת (`stale_reason`), ומבחן קודש שכבר לא נופל באותו יום עם מבחן שהוזז – נשמט."""
    known = [int(k["event_id"]) for k in chain.kodesh_makeups or []]
    if not known or not chain.steps:
        return []
    moves = {int(s["event_id"]): date.fromisoformat(s["to"]) for s in chain.steps}
    first = db.get(Event, int(chain.steps[0]["event_id"]))
    assert first is not None
    fresh = World(db, first, moves[first.id]).evaluate(moves).kodesh
    out = []
    for kid in known:
        if kid in fresh and fresh[kid][0]:
            stu, back = fresh[kid]
            out.append({"event_id": kid, "student_ids": sorted(stu), "can_return": back})
    return out


def _send_to_kodesh_makeup(db: Session, k: dict, actor: User, approver: User | None, request_id: int | None,
                           *, single: bool = False, typed_by: User | None = None) -> list[int]:
    """תלמידה שמבחן הקודש שלה נופל ביום של מבחן שהוזז: "נדחה באישור" במבחן הקודש וחובה של השלמה (החלטה 834).
    single – הזזה רגילה של מבחן אחד, ולא שרשרת (FIX69): רק הנוסח בהיסטוריה שונה."""
    from . import attendance, makeup
    from . import events as ev_svc
    kodesh = db.get(Event, k["event_id"])
    assert kodesh is not None
    ids: list[int] = []
    for s in ev_svc.students_of(db, k.get("student_ids", [])):
        attendance.mark_postponed(db, kodesh, s.id, actor)
        # ההודעה לתלמידה היא "עבר להשלמה" שלמטה, בלי "נפתחה לך השלמה" נוספת (החלטה 1034)
        debt = makeup.create_debt(db, s, kodesh, DebtReason.postponement_approved, actor, notify_student=False)
        if debt is None:
            continue
        ids.append(debt.id)
        back = " אם תרצי, אפשר לחזור ליום המקורי של המבחן (השעות מאפשרות לעשות את שניהם)." if k.get("can_return") else ""
        notify(db, s, "chain_kodesh_makeup", f"{kodesh.title} עבר להשלמה",
               body=f"בגלל הזזת מבחנים, יש לך מבחן נוסף ב-{fmt_date(kodesh.date)} והמבחן ב{kodesh.title} עובר "
                    f"להשלמה. אפשר לבחור מועד השלמה.{back}",
               link="/me/makeups", action_label="לבחירת מועד השלמה", ref_type="event", ref_id=kodesh.id)
    if ids:
        what = "הזזת מבחן" if single else "שרשרת החלפות"
        record(db, "event", kodesh.id, f"תלמידות עברו להשלמה ({what})", actor=actor, typed_by=typed_by,
               approver=approver, new={"students": k.get("student_ids"), "request_id": request_id})
    return ids


# ======================= הזזה רגילה של מבחן אחד ליום של מבחן קודש (FIX69) =======================

def kodesh_for_move(db: Session, event: Event, target: date) -> list[dict[str, Any]]:
    """הזזה רגילה (מבחן אחד, בלי שרשרת) ליום שיש בו מבחן קודש שלא זז: אותו כלל כמו בשרשרת (החלטה 834). התלמידות
    המשותפות עוברות להשלמה של מבחן הקודש, ואם השעות מאפשרות לעשות את שניהם (`same_day_ok`) הן יכולות לחזור ליום
    המקורי. מחזירה את מבחני הקודש באותו מבנה כמו `kodesh_makeups` בתחזית השרשרת. לא כותבת כלום.
    מבחן קודש שזז בעצמו לא נכלל (אין כלל מי מהשניים עובר להשלמה), וגם לא אירוע שאינו מבחן."""
    if event.type not in EXAM_TYPES or is_kodesh_exam(event) or target == event.date:
        return []
    world = World(db, event, target)
    moves = {event.id: target}
    return _option(world, moves, world.evaluate(moves), event.owner_id)["kodesh_makeups"]


def kodesh_approvers(kodesh: list[dict[str, Any]], requester_id: int) -> set[int]:
    """מרכזות הקודש שצריכות לאשר, כמו כל מרכזת שנפגעת (החלטה 834). המבקשת עצמה לא."""
    return {int(k["coordinator_id"]) for k in kodesh if k.get("coordinator_id")} - {requester_id}


def _stored(kodesh: list[dict[str, Any]]) -> list[dict[str, Any]] | None:
    return [{"event_id": k["event_id"], "student_ids": k["student_ids"], "can_return": k["can_return"]}
            for k in kodesh] or None


def attach_single_move(db: Session, req: ApprovalRequest, event: Event, target: date,
                       kodesh: list[dict[str, Any]]) -> None:
    """בקשת שינוי תאריך רגילה (kind=date) שהמבחן בה נופל ביום של מבחן קודש: ההשלמות נשמרות ב-`Chain` של הבקשה
    (צעד אחד), ומתבצעות כשהבקשה מאושרת (`apply_single_move`)."""
    db.add(Chain(request_id=req.id, steps=[{"event_id": event.id, "from": event.date.isoformat(),
                                            "to": target.isoformat()}], kodesh_makeups=_stored(kodesh)))
    db.flush()


def single_move_plans(db: Session, req: ApprovalRequest) -> list[dict]:
    """לפני הביצוע של בקשת שינוי תאריך: מי עוברת להשלמת קודש, מחושב מחדש כמו בשרשרת (FIX41, החלטה 1120)."""
    row = db.query(Chain).filter_by(request_id=req.id).first()
    return _current_kodesh_makeups(db, row) if row is not None else []


def apply_single_move(db: Session, req: ApprovalRequest, approver: User | None, plans: list[dict]) -> None:
    """בקשת שינוי תאריך אושרה והמבחן כבר זז: ההשלמות של מבחני הקודש שבבקשה (אם יש)."""
    row = db.query(Chain).filter_by(request_id=req.id).first()
    if row is not None:
        _apply_kodesh_makeups(db, row, plans, req.actor, approver, req.id, typed_by=req.typed_by)


def move_now_with_kodesh(db: Session, event: Event, old_date: date, kodesh: list[dict[str, Any]],
                         actor: User, typed_by: User | None = None) -> None:
    """הזזה שנשמרה מיד, בלי בקשת אישור (מבחן חיצוני שהגוף החיצוני הזיז, או מבחן הקודש של המרכזת עצמה): ההשלמות
    נפתחות עכשיו. ה-`Chain` נשמר בלי בקשה, כדי שהתלמידה תוכל לחזור ליום המקורי (`_plan_for`)."""
    row = Chain(request_id=None, steps=[{"event_id": event.id, "from": old_date.isoformat(),
                                         "to": event.date.isoformat()}], kodesh_makeups=_stored(kodesh))
    db.add(row)
    db.flush()
    _apply_kodesh_makeups(db, row, list(row.kodesh_makeups or []), actor, None, None, typed_by=typed_by)


def new_kodesh_reason(db: Session, req: ApprovalRequest) -> str | None:
    """F5 לבקשת שינוי תאריך: נוצר ביום היעד מבחן קודש שלא היה בבקשה (גם בשעות שלא חופפות, שאינו "התנגשות" במנוע).
    מחזירה את הסיבה, או None."""
    target = date.fromisoformat((req.new_value or {}).get("date") or req.event.date.isoformat())
    row = db.query(Chain).filter_by(request_id=req.id).first()
    known = {int(k["event_id"]) for k in (row.kodesh_makeups if row else None) or []}
    known |= {c.get("event_id") for c in (req.clashes or [])}
    fresh = [k["title"] for k in kodesh_for_move(db, req.event, target) if k["event_id"] not in known]
    return "נוצרה התנגשות חדשה עם מבחן קודש: " + ", ".join(fresh) if fresh else None


def return_to_kodesh_day(db: Session, student: Student, event: Event, actor: User) -> Debt:
    """תלמידה שהועברה להשלמה של מבחן קודש בגלל שרשרת, ואפשר לעשות את שני המבחנים באותו יום לפי השעות: היא יכולה
    לבחור לחזור ליום המקורי של מבחן הקודש. החובה מתבטלת, והנוכחות חוזרת ל"טרם הוזן". לפני יום המבחן בלבד."""
    if event.date <= today():
        bad("אפשר לחזור ליום המקורי רק לפני יום המבחן")
    plan = _plan_for(db, student.id, event.id)
    if plan is None:
        bad("אין לך החלפה כזו")
    assert plan is not None
    if not plan["can_return"]:
        bad("השעות של שני המבחנים לא מאפשרות לעשות את שניהם באותו יום")
    debt = db.query(Debt).filter(Debt.student_id == student.id, Debt.event_id == event.id,
                                 Debt.status.in_((DebtStatus.open, DebtStatus.in_progress))).first()
    if debt is None:
        bad("אין חובת השלמה פתוחה למבחן הזה")
    assert debt is not None
    _back_to_kodesh(db, debt, actor, "התלמידה בחרה לחזור ליום המקורי של המבחן")
    record(db, "event", event.id, "תלמידה חזרה ליום המקורי (שרשרת החלפות)", actor=actor,
           new={"student_id": student.id})
    return debt


def _back_to_kodesh(db: Session, debt: Debt, actor: User | None, reason: str, *, quiet: bool = False) -> None:
    """התלמידה חוזרת לרשימת הנבחנות של מבחן הקודש: חובת ההשלמה מתבטלת, והנוכחות חוזרת ל"טרם הוזן". משותף לחזרה
    שהתלמידה בחרה (`return_to_kodesh_day`, עם ההודעות של `cancel_debt`) ולחזרה האוטומטית (`release_kodesh_makeups`,
    quiet=True: היא שולחת הודעה אחת משלה לתלמידה ולמרכזת הקודש, במקום "חובת ההשלמה בוטלה")."""
    from . import attendance, makeup
    if quiet:
        makeup._cancel_dependents(db, debt, actor, reason)
        makeup.set_debt_status(db, debt, DebtStatus.cancelled, actor, reason)
    else:
        makeup.cancel_debt(db, debt, actor, reason)
    attendance._row(db, debt.event, debt.student_id, actor).set_outcome(AttStatus.not_entered)
    db.flush()


def _kodesh_plans(db: Session) -> list[dict]:
    """כל העברות התלמידות להשלמת קודש שבוצעו, בשרשרת או בהזזה של מבחן אחד, נשמרות ב-`Chain.kodesh_makeups`
    (החלטה 834). `debt_ids` נכתב רק בביצוע, ולכן אין תלות בבקשת האישור (הזזה שנשמרה מיד היא בלי בקשה, FIX69)."""
    return [k for c in db.query(Chain).filter(Chain.kodesh_makeups.isnot(None)).all()
            for k in (c.kodesh_makeups or []) if k.get("debt_ids")]


def _busy_that_day(db: Session, kodesh: Event) -> set[int]:
    """התלמידות שיש להן עוד מבחן פעיל (פורסם או ממתין לאישור) ביום של מבחן הקודש."""
    rows = (db.query(Event).options(selectinload(Event.participants))
            .filter(Event.date == kodesh.date, Event.id != kodesh.id, Event.status.in_(engine.ACTIVE),
                    Event.type.in_(list(EXAM_TYPES))).all())
    return {sid for e in rows for sid in participant_ids(e)}


def release_kodesh_makeups(db: Session, moved: Event, old_date: date, actor: User | None, why: str) -> int:
    """המבחן שהוזז ליום של מבחן קודש בוטל, או זז שוב ליום אחר (תשובת המרכזות לשאלה 3, החלטה 1430): תלמידה שעברה
    בגללו להשלמת הקודש, ואין לה עוד מבחן אחר ביום הזה, חוזרת אוטומטית לרשימת הנבחנות של מבחן הקודש, וחובת ההשלמה
    מתבטלת. לא נוגעים כשכבר הוזנה תוצאה בהשלמה, כשהחובה כבר נסגרה, או כשיום מבחן הקודש כבר הגיע.
    מחזירה כמה תלמידות חזרו."""
    mine = participant_ids(moved)
    back: dict[int, list[Debt]] = {}
    for k in _kodesh_plans(db):
        kodesh = db.get(Event, k["event_id"])
        if kodesh is None or kodesh.date != old_date or kodesh.date <= today() or kodesh.status not in engine.ACTIVE:
            continue
        busy = _busy_that_day(db, kodesh)
        for debt_id in k["debt_ids"]:
            debt = db.get(Debt, debt_id)
            if (debt is None or debt.student_id not in mine
                    or debt.status not in (DebtStatus.open, DebtStatus.in_progress)
                    or any(r.result is not None for r in debt.requests)
                    or debt.student_id in busy):
                continue
            back.setdefault(kodesh.id, []).append(debt)
    total = 0
    for kid, debts in back.items():
        kodesh = db.get(Event, kid)
        assert kodesh is not None
        reason = (f"המבחן {moved.title} {why}, ולכן חזרת לרשימת הנבחנות של {kodesh.title} "
                  f"ב-{fmt_date(kodesh.date)}. אין צורך בהשלמה.")
        for debt in debts:
            _back_to_kodesh(db, debt, actor, f"המבחן {moved.title} {why}, והתלמידה חזרה ל{kodesh.title}", quiet=True)
            notify(db, debt.student, "kodesh_back", f"חזרת למבחן ב{kodesh.title}", body=reason,
                   link="/me", ref_type="event", ref_id=kodesh.id)
        names = ", ".join(sorted(d.student.full_name for d in debts))
        notify(db, kodesh.owner, "kodesh_back", (f"תלמידה חזרה למבחן {kodesh.title}" if len(debts) == 1 else f"תלמידות חזרו למבחן {kodesh.title}"),
               body=(f"המבחן {moved.title} {why}, ולכן תלמידה אחת חזרה לרשימת הנבחנות וההשלמה שלה בוטלה: {names}"
                     if len(debts) == 1 else
                     f"המבחן {moved.title} {why}, ולכן {len(debts)} תלמידות חזרו לרשימת הנבחנות וההשלמה שלהן "
                     f"בוטלה: {names}"), link=f"/events/{kodesh.id}", ref_type="event", ref_id=kodesh.id)
        record(db, "event", kodesh.id, "תלמידות חזרו למבחן הקודש", actor=actor,
               new={"students": sorted(d.student_id for d in debts), "moved_event_id": moved.id,
                    "debt_ids": sorted(d.id for d in debts)})
        total += len(debts)
    return total


def _plan_for(db: Session, student_id: int, event_id: int) -> dict | None:
    """השלמת קודש שנוצרה בשרשרת שבוצעה, או בהזזה רגילה (בבקשה שאושרה או בהזזה שנשמרה מיד, בלי בקשה – FIX69),
    ושכוללת את התלמידה הזו."""
    rows = (db.query(Chain).outerjoin(ApprovalRequest, ApprovalRequest.id == Chain.request_id)
            .filter(or_(ApprovalRequest.status == RequestStatus.approved, Chain.request_id.is_(None)))
            .order_by(Chain.id.desc()).all())
    for c in rows:
        for k in c.kodesh_makeups or []:
            if int(k["event_id"]) == event_id and student_id in (k.get("student_ids") or []) and k.get("debt_ids"):
                return k
    return None


def can_return(db: Session, student_id: int, event: Event) -> bool:
    """לתצוגה במסך ההשלמות של התלמידה: האם היא יכולה לחזור ליום המקורי של מבחן הקודש הזה."""
    plan = _plan_for(db, student_id, event.id)
    if not plan or not plan.get("can_return") or event.date <= today():
        return False
    return db.query(Debt).filter(Debt.student_id == student_id, Debt.event_id == event.id,
                                 Debt.status.in_((DebtStatus.open, DebtStatus.in_progress))).first() is not None


# ======================= כישלון: פתרון אחר =======================

def propose_again(db: Session, req: ApprovalRequest, outcome: str) -> None:
    """הבקשה נדחתה (מרכזת סירבה), פקעה או התבטלה כי המצב השתנה: מחשבים שרשרת אחרת ומציעים אותה למבחן, בלי לשלוח
    כלום ובלי לבטל את מה שכבר אושר. ההזזות שנדחו לא יוצעו שוב (`avoided_after_rejections`)."""
    event = req.event
    target = date.fromisoformat((req.new_value or {}).get("date") or event.date.isoformat())
    if event.status != EventStatus.published:
        return
    options = preview(db, event, target) if event.date != target else []
    if options:
        o = options[0]
        body = ("נמצא פתרון אחר: " + "; ".join(f"{s['title']} ל-{fmt_date(date.fromisoformat(s['to']))}"
                                              for s in o["steps"]) + f". מאשרות: {', '.join(o['approvers']) or '-'}")
    else:
        body = "לא נמצא פתרון אחר בשרשרת. אפשר לבחור תאריך אחר"
    notify(db, req.requester, "chain_again", f"שרשרת ההחלפות לא יצאה לפועל: {event.title}", body=body,
           link=f"/events/{event.id}?change=1&date={target.isoformat()}", needs_action=bool(options),
           action_label="לשרשרת החדשה" if options else None, ref_type="approval", ref_id=req.id,
           group_key=f"chain-again-{req.id}")


def close_chain_again(db: Session, event: Event, actor: User | None) -> None:
    """ההתראות "שרשרת ההחלפות לא יצאה לפועל" של המבחן טופלו: נשלחה שרשרת חדשה, או שהמבחן זז או בוטל
    (החלטות 144, 1032)."""
    for (rid,) in db.query(ApprovalRequest.id).filter(ApprovalRequest.event_id == event.id).all():
        mark_handled(db, "approval", rid, actor, kind="chain_again")


@bus.subscribe(bus.EventDateChanged)
def _on_date_changed(db: Session, ev: bus.EventDateChanged) -> None:
    close_chain_again(db, ev.event, ev.actor)
    release_kodesh_makeups(db, ev.event, ev.old_date, ev.actor, f"זז ל-{fmt_date(ev.new_date)}")


@bus.subscribe(bus.EventCancelled)
def _on_cancelled(db: Session, ev: bus.EventCancelled) -> None:
    close_chain_again(db, ev.event, ev.actor)
    release_kodesh_makeups(db, ev.event, ev.event.date, ev.actor, "בוטל")


# ======================= תצוגה =======================

def request_view(db: Session, req: ApprovalRequest) -> dict | None:
    """הצעדים וההשלמות לדף הבקשה (`approvals.request_out`)."""
    chain = db.query(Chain).filter_by(request_id=req.id).first()
    if chain is None:
        return None
    steps = []
    for s in chain.steps:
        e = db.get(Event, s["event_id"])
        steps.append({"event_id": s["event_id"], "title": e.title if e else "?", "from": s["from"], "to": s["to"],
                      "coordinator": e.owner.full_name if e and e.owner else None,
                      "students": len(participant_ids(e)) if e else 0})
    kodesh = []
    for k in chain.kodesh_makeups or []:
        e = db.get(Event, k["event_id"])
        kodesh.append({"event_id": k["event_id"], "title": e.title if e else "?",
                       "date": e.date.isoformat() if e else None,
                       "coordinator": e.owner.full_name if e and e.owner else None,
                       "students": len(k.get("student_ids") or []), "can_return": bool(k.get("can_return"))})
    return {"steps": steps, "kodesh_makeups": kodesh, "fail_reason": chain.fail_reason}
