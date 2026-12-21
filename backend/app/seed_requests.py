"""נתוני דמו עשירים, חלק 4: בקשות אישור, בקשות דחייה, טיוטות, ביטולים והזזות. ראו seed_rich.py."""
from __future__ import annotations

from datetime import date, datetime, timedelta


from .clock import now
from .models import (
    ApprovalRequest, Event, EventStatus, EventType, GroupType, PostponeRequest, PostponeStatus, RequestKind, RequestStatus,
    Student, User,
)
from .seed_events import make_event, place_exam, school_days_between, teacher
from .seed_flows import _try, details_for, student_users
from .seed_rich import Rich
from .services import approvals, postponements
from .services import events as ev
from .services.history import record


def _owner_of_subject(r: Rich, sub) -> User:
    return r.db.get(User, sub.coordinator_id)


def _subjects_of(r: Rich, username: str):
    uid = r.user(username).id
    return [s for s in r.subjects.values() if s.coordinator_id == uid]


def ensure_exam(r: Rich, username: str, spec_name: str, window: tuple[int, int]) -> Event | None:
    """מבחן עתידי של המרכזת בהתמחות, בטווח ימים מהיום, שעוד לא משמש לבקשה אחרת. אם אין – יוצרת אחד (בלי התנגשות)."""
    spec = r.specs[spec_name]
    used = r.__dict__.setdefault("used_exam_ids", set())
    used_days = r.__dict__.setdefault("used_req_days", set())
    lo, hi = r.T + timedelta(days=window[0]), r.T + timedelta(days=window[1])
    for e in r.exams_future:
        if (e.owner_id == r.user(username).id and e.group_type == GroupType.specialization and e.group_id == spec.id
                and lo <= e.date <= hi and e.status == EventStatus.published and e.type == EventType.internal_exam
                and e.id not in used and (spec.id, e.date) not in used_days):
            used.add(e.id)
            used_days.add((spec.id, e.date))
            return e
    subs = [s for s in _subjects_of(r, username) if s.specialization_id == spec.id]
    if not subs:
        return None
    ids = r.group_ids(GroupType.specialization, spec.id)
    d = place_exam(r, ids, school_days_between(r, lo, hi), 1)
    if d is None:
        return None
    sub = r.rng.choice(subs)
    e = make_event(r, r.user(username), EventType.internal_exam, f"{sub.name} – מבחן סוף נושא", sub,
                   GroupType.specialization, spec.id, d, r.rng.choice(["09:00", "10:00"]), blocked_before=1,
                   duration_minutes=90, teacher_name=teacher(r), created_days_before=15)
    r.exams_future.append(e)
    r.events.append(e)
    used.add(e.id)
    used_days.add((spec.id, e.date))
    return e


def conflict_request(r: Rich, exist: Event, requester: str, hours_ago: float, urgent: bool = False,
                     kind: RequestKind = RequestKind.create) -> ApprovalRequest | None:
    """אירוע חדש של requester על אותה קבוצה וביום של מבחן קיים: התנגשות אמיתית וקריאה לשירות הבקשות."""
    db, rng = r.db, r.rng
    owner = r.user(requester)
    spec_id = exist.group_id if exist.group_type == GroupType.specialization else None
    subs = [s for s in _subjects_of(r, requester) if (spec_id is None or s.specialization_id == spec_id or s.is_kodesh)]
    sub = rng.choice(subs) if subs else exist.subject
    if exist.group_type == GroupType.home_class and not (sub and sub.is_kodesh):
        return None
    when = exist.date
    title = f"{sub.name} – {rng.choice(['מבחן אמצע', 'בוחן', 'מבחן סוף נושא', 'מבחן מחצית'])}"
    y = make_event(r, owner, EventType.internal_exam, title, sub, exist.group_type, exist.group_id, when,
                   exist.time.strftime("%H:%M"), status=EventStatus.pending_approval, seen=False,
                   created_days_before=0, blocked_before=1, duration_minutes=exist.duration_minutes or 90,
                   teacher_name=teacher(r))
    y.created_at = now() - timedelta(hours=hours_ago)
    findings = ev.check_event(db, y)
    if not ev.engine.has_clash(findings):
        db.delete(y)
        db.flush()
        return None
    req = approvals.create_approval_request(db, event=y, kind=kind, findings=findings, requester=owner, urgent=urgent)
    _backdate_request(req, hours_ago)
    r.events.append(y)
    from .seed_events import reserve
    reserve(r, r.group_ids(y.group_type, y.group_id), y.date, 1)
    return req


def _backdate_request(req: ApprovalRequest, hours: float) -> None:
    delta = timedelta(hours=hours)
    req.created_at = req.created_at - delta
    if req.due_at:
        req.due_at = req.due_at - delta
    if req.reminder_at:
        req.reminder_at = req.reminder_at - delta
    req.event.created_at = req.created_at - timedelta(minutes=3)


def date_request(r: Rich, e: Event, new_day: date, hours_ago: float, reason: str) -> ApprovalRequest | None:
    db = r.db
    findings = ev.check_event(db, e, on_date=new_day)
    if not ev.engine.has_clash(findings):
        return None
    owner = db.get(User, e.owner_id)
    req = approvals.create_approval_request(db, event=e, kind=RequestKind.date, findings=findings, requester=owner,
                                            reason=reason, old={"date": e.date.isoformat()},
                                            new={"date": new_day.isoformat()}, target_date=new_day)
    _backdate_request(req, hours_ago)
    return req


def approval_requests(r: Rich) -> None:
    db, rng = r.db, r.rng
    pairs = [  # (מי מאשרת, התמחות, מי מבקשת, שעות אחורה, דחוף)
        ("miriam", "חינוך מיוחד", "shoshana", 5, True), ("miriam", "חינוך מיוחד", "tehila", 20, False),
        ("miriam", "חינוך מיוחד", "shoshana", 31, False), ("miriam", "חינוך מיוחד", "tehila", 3, False),
        ("chana", "מחשבים", "yocheved", 8, False), ("chana", "גרפיקה", "naomi", 34, False),
        ("esther", "הוראת אנגלית", "ayelet", 2, True), ("esther", "הוראת אנגלית", "ayelet", 26, False),
        ("dvora", "גננות", "tzipora", 14, False), ("dvora", "גננות", "rachel", 6, False),
        ("shoshana", "חינוך מיוחד", "miriam", 10, False), ("tehila", "חינוך מיוחד", "miriam", 4, False),
        ("ayelet", "הוראת אנגלית", "esther", 22, False),
        ("malka", "ייעוץ חינוכי", "shifra", 9, False), ("batya", "הוראה יסודית", "hadassa", 12, False),
        ("sima", "הוראת מתמטיקה", "orna", 17, False), ("adina", "אמנות ויצירה", "yehudit", 7, False),
        ("leora", "מדעים וטכנולוגיה", "nechama", 28, False),
    ]
    reqs: list[tuple[ApprovalRequest, str]] = []
    for approver, spec, requester, hrs, urgent in pairs:
        queue = r.focus.get((approver, spec)) or []
        exist = queue.pop(0) if queue else ensure_exam(r, approver, spec, (3, 25))
        if exist is None:
            continue
        # הבקשה נשלחת לפני המבחן: נשארת פתוחה גם אם התאריך קרוב
        req = _try(r, "approval", conflict_request, r, exist, requester, hrs, urgent)
        if req is not None:
            reqs.append((req, approver))
    # בקשות לשינוי תאריך: מבחן קיים שמבקשים להזיז ליום של מבחן אחר
    for approver, spec, mover in (("chana", "מחשבים", "yocheved"), ("dvora", "גננות", "tzipora")):
        left = r.focus.get((approver, spec)) or []
        target = left.pop(0) if left else None
        mine = ensure_exam(r, mover, spec, (6, 24))
        if target and mine and target.id != mine.id:
            req = _try(r, "date_request", date_request, r, mine, target.date, rng.choice([6, 15]),
                       "המורה לא זמינה ביום המקורי")
            if req is not None:
                reqs.append((req, approver))
    db.flush()
    # הכרעה בחלק מהבקשות (לפי מי שביקשו מהן): אישור, דחייה, וכמה נשארות פתוחות
    decided = 0
    for req, approver in reqs:
        if approver in ("miriam", "chana", "esther", "dvora"):
            continue  # הבקשות של הדמו הראשי נשארות פתוחות
        roll = rng.random()
        if roll < 0.4:
            continue
        u = r.user(approver)
        if roll < 0.75:
            _try(r, "vote", approvals.vote, db, req, u, "approved", None)
        else:
            _try(r, "vote", approvals.vote, db, req, u, "rejected", rng.choice(["המבחן שלנו כבר נקבע מראש", "לא מתאים לתלמידות, יש להן עומס"]))
        decided += 1
    # בקשה שבוטלה על ידי המבקשת
    for req, approver in reqs[-3:-2]:
        if req.status == RequestStatus.pending:
            _try(r, "cancel_req", approvals.cancel_by_requester, db, req, req.requester)
    # בקשה ישנה שפגה (לא נענתה בזמן)
    r.counts["approvals"] = db.query(ApprovalRequest).count()


def postponement_requests(r: Rich) -> None:
    db, rng, T = r.db, r.rng, r.T
    susers = student_users(r)
    exams = [e for e in r.exams_future if e.type == EventType.internal_exam and e.status == EventStatus.published
             and e.postponable and e.date >= T + timedelta(days=2)]
    exams.sort(key=lambda e: e.date)
    soon = [e for e in exams if e.date <= T + timedelta(days=4)]
    taken: set[tuple[int, int]] = set()
    made: list[PostponeRequest] = []

    def make(e: Event, hrs: float, reason: str | None = None) -> PostponeRequest | None:
        ids = sorted(r.group_ids(e.group_type, e.group_id))
        rng.shuffle(ids)
        for sid in ids[:6]:
            if (e.id, sid) in taken:
                continue
            taken.add((e.id, sid))
            st = db.get(Student, sid)
            reason_ = reason or rng.choice(["מחלה", "מחלה", "שמחה משפחתית", "שמחה משפחתית", "התנגשות עם מבחן אחר",
                                            "צרכי הסמינר", "אחר"])
            details, free = details_for(r, reason_, e.date + timedelta(days=rng.randint(-1, 2)))
            note = rng.choice([None, "אשמח לדעת בהקדם", "יש אישור מהרופא", None]) if reason_ == "מחלה" else \
                rng.choice([None, "החתונה בעיר אחרת", "השמחה אצל אחותי", None])
            pr = _try(r, "postpone", postponements.submit, db, e, st, reason_, free, susers[sid], details=details, note=note)
            if pr is not None:
                pr.created_at = now() - timedelta(hours=hrs)
                made.append(pr)
                return pr
        return None

    for e in soon[:3]:  # דחופות: הוגשו קרוב למבחן
        make(e, rng.uniform(1, 6))
    for _ in range(30):
        make(rng.choice(exams), rng.uniform(2, 90))
    db.flush()
    # הכרעות: אישור (נפתחת השלמה), דחייה, וביטול של התלמידה
    for pr in made[6:]:
        e = pr.event
        coord = db.get(User, e.subject.coordinator_id) if e.subject else db.get(User, e.owner_id)
        roll = rng.random()
        if roll < 0.28:
            _try(r, "decide", postponements.decide, db, pr, coord, True, None)
        elif roll < 0.45:
            _try(r, "decide", postponements.decide, db, pr, coord, False,
                 rng.choice(["אין אפשרות לדחות את המבחן, המועד קבוע", "אפשר להיבחן בהשלמה במקרה של היעדרות",
                             "לא הוגש אישור"]))
        elif roll < 0.5:
            _try(r, "cancel", postponements.cancel, db, pr, susers[pr.student_id])
        if pr.decided_at:
            pr.decided_at = pr.created_at + timedelta(hours=rng.randint(2, 20))
    # בקשות היסטוריות על מבחנים שעברו (בלי תוצאה על המבחן): נדחו, פגו, בוטלו
    past = [e for e in r.exams_past if e.date >= T - timedelta(days=40)]
    for e in rng.sample(past, min(8, len(past))):
        sid = rng.choice(sorted(r.group_ids(e.group_type, e.group_id)))
        coord = db.get(User, e.subject.coordinator_id) if e.subject else db.get(User, e.owner_id)
        status = rng.choice([PostponeStatus.rejected, PostponeStatus.rejected, PostponeStatus.expired,
                             PostponeStatus.cancelled])
        if db.query(PostponeRequest).filter_by(event_id=e.id, student_id=sid).first():
            continue
        created = datetime.combine(e.date - timedelta(days=rng.randint(2, 7)), datetime.min.time()) + timedelta(hours=11)
        pr = PostponeRequest(student_id=sid, event_id=e.id, reason=rng.choice(["מחלה", "אחר", "צרכי הסמינר"]),
                             reason_text=None, status=PostponeStatus.pending, created_at=created)
        pr.reason_text = "אירוע משפחתי" if pr.reason == "אחר" else None
        db.add(pr)
        db.flush()
        pr.status = status
        if status == PostponeStatus.rejected:
            pr.decided_by_id, pr.decided_at, pr.decision_note = coord.id, created + timedelta(hours=9), "המבחן נשאר במועדו"
        record(db, "postpone", pr.id, "הוגשה בקשת דחייה", actor=db.query(User).filter_by(student_id=sid).first())
    r.counts["postponements"] = db.query(PostponeRequest).count()


def drafts_cancellations_moves(r: Rich) -> None:
    db, rng, T = r.db, r.rng, r.T
    protect = {e.id for e in (r.import_conflict or ())}
    r.events = [e for e in r.events if e.id not in protect] + [e for e in r.events if e.id in protect]
    # טיוטות ("מועד לא סופי"): מבחנים והגשות שעוד לא פורסמו
    owners = ["miriam", "chana", "esther", "dvora", "shoshana", "malka", "batya", "adina", "sima", "bracha"]
    for i, who in enumerate(owners):
        subs = _subjects_of(r, who)
        if not subs:
            continue
        sub = rng.choice(subs)
        gt, gid = ((GroupType.home_class, rng.choice(r.classes).id) if sub.is_kodesh
                   else (GroupType.specialization, sub.specialization_id))
        d = rng.choice([x for x in r.future_days if x >= T + timedelta(days=8)])
        typ = EventType.internal_exam if i % 3 else EventType.submission
        e = make_event(r, r.user(who), typ, f"{sub.name} – {'מבחן' if typ == EventType.internal_exam else 'הגשת עבודה'} (מועד לא סופי)",
                       sub, gt, gid, d, "09:00", status=EventStatus.draft, seen=False, created_days_before=3,
                       blocked_before=1 if typ == EventType.internal_exam else 0)
        r.events.append(e)
    # ביטולים (דרך השירות: הודעות לתלמידות ולמרכזות)
    cands = [e for e in r.events if e.id not in protect and e.status == EventStatus.published and e.date >= T + timedelta(days=5)
             and e.type in (EventType.activity, EventType.trip, EventType.submission, EventType.project)]
    reasons = ["המרצה לא זמינה", "מזג אוויר צפוי", "אוחד עם אירוע אחר", "חופפת לאירוע של המוסד", "אין מספיק נרשמות"]
    for e in rng.sample(cands, 7):
        _try(r, "cancel_event", ev.cancel_event, db, e, rng.choice(reasons), db.get(User, e.owner_id))
    # מבחן שבוטל
    ex = [e for e in r.exams_future if e.id not in protect and e.status == EventStatus.published and e.date >= T + timedelta(days=15)
          and e.type == EventType.internal_exam]
    for e in rng.sample(ex, 2):
        _try(r, "cancel_event", ev.cancel_event, db, e, "המורה במחלה, יתואם מועד חדש", db.get(User, e.owner_id))
    # הזזות (הודעות הזזה לתלמידות, היסטוריית שינויים)
    movable = [e for e in r.events if e.id not in protect and e.status == EventStatus.published and e.date >= T + timedelta(days=6)
               and e.type in (EventType.activity, EventType.trip, EventType.submission) and not e.moved]
    for e in rng.sample(movable, 10):
        later = [d for d in r.future_days if d > e.date and d <= e.date + timedelta(days=9)]
        if later:
            _try(r, "move", ev.apply_date_change, db, e, rng.choice(later), rng.choice(
                ["התאמה ללוח של המורה", "בקשת תלמידות", "היה חפיפה עם אירוע אחר"]), db.get(User, e.owner_id))
    # עריכות פרטים (היסטוריה): שעה, מורה והערה
    for e in rng.sample([x for x in r.events if x.id not in protect and x.status == EventStatus.published and x.date >= T], 22):
        old_t, new_t = e.time, e.time.replace(hour=min(14, e.time.hour + 1))
        e.time = new_t
        h = record(db, "event", e.id, "עדכון פרטים", actor=db.get(User, e.owner_id),
                   old={"time": old_t.strftime("%H:%M")}, new={"time": new_t.strftime("%H:%M")})
        h.created_at = e.created_at + timedelta(days=rng.randint(1, 5), hours=rng.randint(0, 6))
    db.flush()
    r.counts["drafts"] = db.query(Event).filter(Event.status == EventStatus.draft).count()
    r.counts["cancelled_events"] = db.query(Event).filter(Event.status == EventStatus.cancelled).count()


def run(r: Rich) -> None:
    approval_requests(r)
    postponement_requests(r)
    drafts_cancellations_moves(r)
