"""בדיקות ביצועים בנפח (סריקה 9ג): נתיבים שמספר השאילתות שלהם גדל עם הנתונים (N+1).
כל הנתונים נבנים בטרנזקציה חיצונית שמתבטלת בסוף, והנקודות קצה עובדות עליה.

FIX75 (החלטה 1470): מסך הבית של המרכזת, מונה התפריט והסיכום היומי (ממצא 2), בקשות האישור ומסך המזכירה
(ממצא 11), והמשימה makeups.eligibility_reminders (ממצא 14).
"""
from datetime import date, datetime, time, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event as sa_event, insert, select

from app import seed
from app.clock import today
from app.db import engine, get_db
from app.main import app
from app.models import (
    ApprovalDecision, ApprovalRequest, Debt, Event, EventStatus, EventType, GroupType,
    MakeupRequest, PostponeRequest, Student, StudentSpecialization, Subject, User,
)
from app.services.school_calendar import SchoolDays

_seq = iter(range(10_000_000))


# ---------------- תשתית ----------------

@pytest.fixture(autouse=True)
def _pinned(settings_cache_pinned):
    """מטמון ההגדרות לא פג בין החימום למדידה (ראו settings_cache_pinned ב-conftest)."""
    yield


@pytest.fixture()
def tx():
    """טרנזקציה חיצונית שמתבטלת; גם commit של נקודת קצה הופך ל-savepoint."""
    from sqlalchemy.orm import Session
    conn = engine.connect()
    outer = conn.begin()
    s = Session(bind=conn, autoflush=False, expire_on_commit=False, join_transaction_mode="create_savepoint")
    yield s
    s.close()
    outer.rollback()
    conn.close()


@pytest.fixture()
def api(tx):
    def _db():
        yield tx
    app.dependency_overrides[get_db] = _db
    c = TestClient(app)
    tokens: dict[str, dict] = {}

    def get(username: str, path: str):
        if username not in tokens:
            r = c.post("/api/auth/login", json={"username": username, "password": seed.PASSWORD})
            assert r.status_code == 200, r.text
            tokens[username] = {"Authorization": f"Bearer {r.json()['token']}"}
        r = c.get(path, headers=tokens[username])
        assert r.status_code == 200, (path, r.status_code, r.text[:300])
        return r
    yield get
    app.dependency_overrides.pop(get_db, None)


class Queries:
    def __init__(self):
        self.n = 0

    def __call__(self, *_a, **_k):
        self.n += 1

    def run(self, fn) -> int:
        fn()  # חימום (מטמון הגדרות וכו')
        self.n = 0
        sa_event.listen(engine, "before_cursor_execute", self)
        try:
            fn()
        finally:
            sa_event.remove(engine, "before_cursor_execute", self)
        return self.n


def _uid(tx, username: str) -> int:
    return tx.execute(select(User.id).where(User.username == username)).scalar_one()


def _subject_of(tx, username: str) -> Subject:
    return tx.query(Subject).filter_by(coordinator_id=_uid(tx, username)).order_by(Subject.id).first()


def _students(tx, n: int, spec_id: int | None = None, home_class_id: int | None = None) -> list[int]:
    rows = [{"first_name": "תלמידה", "last_name": f"P{(i := next(_seq))}", "national_id": f"P{i:08d}",
             "status": "active", "stop_reminders": False, "home_class_id": home_class_id} for _ in range(n)]
    ids = list(tx.execute(insert(Student).returning(Student.id), rows).scalars())
    if spec_id:
        tx.execute(insert(StudentSpecialization), [{"student_id": s, "specialization_id": spec_id} for s in ids])
    return ids


def _event(tx, owner_id: int, subject: Subject | None, d: date, *, gt=GroupType.specialization, gid=None,
           typ=EventType.internal_exam, title="P-מבחן") -> int:
    return tx.execute(insert(Event).returning(Event.id), [{
        "type": typ, "title": f"{title} {next(_seq)}", "subject_id": subject.id if subject else None,
        "group_type": gt, "group_id": gid if gid is not None else (subject.specialization_id if subject else None),
        "date": d, "time": time(9, 0), "owner_id": owner_id, "typed_by_id": owner_id,
        "status": EventStatus.published, "blocked_before": 1, "postponable": True, "max_postpone_days": 10,
        "duration_minutes": 90}]).scalar_one()


def _debts(tx, n: int, subject: Subject, owner: str, *, mr_status: str | None = None, age_days: int = 3) -> list[int]:
    """n חובות פתוחות (תלמידה חדשה לכל אחת) על מבחן שעבר, ואם mr_status – בקשת השלמה לכל חובה."""
    eid = _event(tx, _uid(tx, owner), subject, today() - timedelta(days=age_days + 1))
    sids = _students(tx, n, subject.specialization_id)
    created = datetime.now() - timedelta(days=age_days)
    dids = list(tx.execute(insert(Debt).returning(Debt.id), [
        {"student_id": s, "event_id": eid, "reason": "absent", "subject_id": subject.id,
         "status": "in_progress" if mr_status else "open", "created_at": created} for s in sids]).scalars())
    if mr_status:
        tx.execute(insert(MakeupRequest), [{"debt_id": d, "attempt_no": 1, "status": mr_status, "call_pref": "1_day",
                                            "created_at": created, "request_reason": "מחלה"} for d in dids])
    tx.flush()
    return dids


def _growth(q: Queries, call, add, small: int = 3, big: int = 30) -> tuple[int, int]:
    add(small)
    before = q.run(call)
    add(big - small)
    after = q.run(call)
    return before, after


# ---------------- N+1 ----------------

def test_coordinator_home_queries_flat_with_pending_eligibility(tx, api):
    """home.py:117 / makeup_requests.eligibility_queue: כל בקשת השלמה ממתינה במוסד טוענת את החובה בשאילתה
    נפרדת (וגם מחוץ לתחום של המרכזת), פעמיים (p_eligibility ו-p_eligibility_in_person)."""
    mine, other = _subject_of(tx, "chana"), _subject_of(tx, "miriam")
    q = Queries()
    before, after = _growth(q, lambda: api("chana", "/api/home/coordinator"),
                            lambda n: (_debts(tx, n, mine, "chana", mr_status="awaiting_eligibility"),
                                       _debts(tx, n, other, "miriam", mr_status="awaiting_eligibility")))
    assert after <= before + 5, (before, after)


def test_coordinator_home_queries_flat_with_pending_postponements(tx, api):
    """home.py:86 (p_postpone): כל בקשת דחייה ממתינה במוסד טוענת את האירוע בשאילתה נפרדת."""
    other = _subject_of(tx, "miriam")
    q = Queries()

    def add(n):
        eid = _event(tx, _uid(tx, "miriam"), other, today() + timedelta(days=5))
        for sid in _students(tx, n, other.specialization_id):
            tx.execute(insert(PostponeRequest), [{"event_id": eid, "student_id": sid, "reason": "מחלה",
                                                  "status": "pending", "urgent": False}])
            eid = _event(tx, _uid(tx, "miriam"), other, today() + timedelta(days=5))  # מבחן נפרד לכל בקשה
        tx.flush()
    before, after = _growth(q, lambda: api("chana", "/api/home/count"), add)
    assert after <= before + 5, (before, after)


def test_digest_collect_queries_flat(tx):
    """digest.collect -> home.action_items: אותו N+1, כפול מספר המרכזות (בנפח: 33 שניות ו-57,000 שאילתות)."""
    from app.services import digest
    mine, other = _subject_of(tx, "chana"), _subject_of(tx, "miriam")
    chana = tx.get(User, _uid(tx, "chana"))
    q = Queries()
    before, after = _growth(q, lambda: digest.collect(tx, chana),
                            lambda n: (_debts(tx, n, mine, "chana", mr_status="awaiting_eligibility"),
                                       _debts(tx, n, other, "miriam", mr_status="awaiting_eligibility")))
    assert after <= before + 5, (before, after)


def test_approvals_pending_queries_flat(tx, api):
    """approvals.py:496 (can_decide -> db.get(User)) ו-851: הצבעות ומאשרות לכל בקשה פתוחה במוסד."""
    other = _subject_of(tx, "miriam")
    q = Queries()
    miriam, bracha = _uid(tx, "miriam"), _uid(tx, "bracha")

    def add(n):
        for _ in range(n):
            eid = _event(tx, miriam, other, today() + timedelta(days=8))
            rid = tx.execute(insert(ApprovalRequest).returning(ApprovalRequest.id), [{
                "event_id": eid, "kind": "create", "requester_id": miriam, "urgent": False, "status": "pending",
                "due_at": datetime.now() + timedelta(days=2), "reminded": False, "clashes": []}]).scalar_one()
            tx.execute(insert(ApprovalDecision), [{"request_id": rid, "approver_id": bracha}])
        tx.flush()
    before, after = _growth(q, lambda: api("pessi", "/api/approvals/pending"), add)
    assert after <= before + 5, (before, after)


def _pending_approvals(tx, n):
    other = _subject_of(tx, "miriam")
    miriam, bracha = _uid(tx, "miriam"), _uid(tx, "bracha")
    for _ in range(n):
        eid = _event(tx, miriam, other, today() + timedelta(days=8))
        rid = tx.execute(insert(ApprovalRequest).returning(ApprovalRequest.id), [{
            "event_id": eid, "kind": "create", "requester_id": miriam, "urgent": False, "status": "pending",
            "due_at": datetime.now() + timedelta(days=2), "reminded": False, "clashes": []}]).scalar_one()
        tx.execute(insert(ApprovalDecision), [{"request_id": rid, "approver_id": bracha}])
    tx.flush()


def test_secretary_home_queries_flat_with_pending_approvals(tx, api):
    """home.py:507 (_s_overdue_requests -> approvals.secretary_may_approve:512–513): לכל בקשה פתוחה – הצבעות,
    המאשרת וההגדרה האישית שלה, כל אחת בשאילתה."""
    q = Queries()
    before, after = _growth(q, lambda: api("sara", "/api/home/secretary"), lambda n: _pending_approvals(tx, n))
    assert after <= before + 5, (before, after)


def test_eligibility_reminders_job_queries_bounded(tx):
    """makeup_requests.py:233–243 (run_eligibility_reminders): ~7 שאילתות לכל בקשה (חובה, תלמידה, מחליפות,
    בדיקת התראה קיימת, אירוע). מותר: ההכנסה של ההתראה עצמה ועוד אחת."""
    from app.services import makeup_requests
    subj = _subject_of(tx, "miriam")
    q = Queries()
    _debts(tx, 3, subj, "miriam", mr_status="awaiting_eligibility", age_days=30)
    tx.flush()

    def run():
        return makeup_requests.run_eligibility_reminders(tx)
    sd = SchoolDays(tx)
    if not sd.is_school_day(today()):
        pytest.skip("המשימה רצה רק ביום לימודים")
    # כל ריצה יוצרת התראות, ולכן מודדים ריצה אחת אחרי כל תוספת ומשווים את התוספת לכל בקשה
    sa_event.listen(engine, "before_cursor_execute", q)
    try:
        q.n = 0
        _debts(tx, 30, subj, "miriam", mr_status="awaiting_eligibility", age_days=30)
        q.n = 0
        res = run()
    finally:
        sa_event.remove(engine, "before_cursor_execute", q)
    per_item = q.n / max(res["reminded"], 1)
    assert per_item <= 2.5, (q.n, res)
