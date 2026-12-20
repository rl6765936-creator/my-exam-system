"""FIX76 (סריקת ביצועים 9ג, ממצאים 3, 4, 5 ו-9): רשימות שמספר השאילתות שלהן גדל עם הנתונים (N+1) – החובות,
הבקשות של תפקיד-על, האירועים שלי ודוח החובות הוותיקות. כל הנתונים נבנים בטרנזקציה חיצונית שמתבטלת בסוף,
והנקודות קצה עובדות עליה. מספר השאילתות נמדד פעמיים (נתונים מעטים ורבים), ומותר לו לגדול רק במעט.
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
    Debt, Event, EventParticipant, EventStatus, EventType, GroupType, HomeClass,
    MakeupRequest, Student, StudentSpecialization, Subject, User,
)

_seq = iter(range(10_000_000))


# ---------------- תשתית ----------------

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
def test_super_requests_queries_flat(tx, api):
    """super_role.py:91–94 (_eligibility): לכל בקשה – חובה, תלמידה, אירוע, SchoolDays חדש ומחליפות."""
    other = _subject_of(tx, "miriam")
    q = Queries()
    before, after = _growth(q, lambda: api("leah", "/api/super/requests"),
                            lambda n: _debts(tx, n, other, "miriam", mr_status="awaiting_eligibility"))
    assert after <= before + 5, (before, after)


def test_debts_list_queries_flat(tx, api):
    """routers/makeup.py:41–50 (debt_out): תלמידה, כיתה, אירוע, מקצוע ובקשות – שאילתה לכל חובה."""
    subj = _subject_of(tx, "miriam")
    q = Queries()
    before, after = _growth(q, lambda: api("sara", "/api/debts"), lambda n: _debts(tx, n, subj, "miriam"))
    assert after <= before + 5, (before, after)


def test_old_debts_report_and_export_queries_flat(tx, api):
    """routers/ops.py:236–237: הדוח ותיקות (וגם הייצוא לאקסל) טוען תלמידה/אירוע/מקצוע לכל שורה."""
    subj = _subject_of(tx, "miriam")
    q = Queries()
    before, after = _growth(q, lambda: api("sara", "/api/reports/old-debts?export=true"),
                            lambda n: _debts(tx, n, subj, "miriam", age_days=400))
    assert after <= before + 5, (before, after)


def test_coordinator_events_list_queries_flat(tx, api):
    """routers/events.py:601 (event_out): קבצים, משתתפות+תלמידה+כיתה ו-acting_ids פעמיים – לכל אירוע."""
    subj = _subject_of(tx, "miriam")
    sids = _students(tx, 20, subj.specialization_id)
    q = Queries()

    def add(n):
        for _ in range(n):
            eid = _event(tx, _uid(tx, "miriam"), subj, today() + timedelta(days=20))
            tx.execute(insert(EventParticipant), [{"event_id": eid, "student_id": s, "origin": "group"} for s in sids])
        tx.flush()
    before, after = _growth(q, lambda: api("miriam", "/api/events"), add)
    assert after <= before + 5, (before, after)



# ---------------- התשובה לא השתנתה ----------------

def test_debts_home_class_filter_in_sql(tx, api):
    """הסינון לפי כיתה עבר מפייתון ל-SQL: אותה תוצאה – רק החובות של תלמידות הכיתה."""

    subj = _subject_of(tx, "miriam")
    hc = tx.query(HomeClass).order_by(HomeClass.id).first()
    dids = _debts(tx, 3, subj, "miriam")
    tx.query(Student).filter(Student.id == tx.get(Debt, dids[0]).student_id).update({"home_class_id": hc.id})
    tx.flush()
    rows = api("sara", f"/api/debts?home_class_id={hc.id}").json()
    assert dids[0] in {r["id"] for r in rows} and not ({dids[1], dids[2]} & {r["id"] for r in rows})
    assert all(r["home_class"] == hc.name for r in rows)
    assert {"requests", "active_request", "student", "event", "subject"} <= set(rows[0])


def test_events_list_without_participants_but_with_count(tx, api):
    """ברשימה אין את רשימת המשתתפות המלאה (היא ב-GET /events/{id}), אבל המונה והשאר נשארים."""
    subj = _subject_of(tx, "miriam")
    sids = _students(tx, 4, subj.specialization_id)
    eid = _event(tx, _uid(tx, "miriam"), subj, today() + timedelta(days=20))
    tx.execute(insert(EventParticipant), [{"event_id": eid, "student_id": s, "origin": "group"} for s in sids])
    tx.flush()
    row = next(r for r in api("miriam", "/api/events").json() if r["id"] == eid)
    assert row["students_count"] == 4 and row["full"] and row["can_manage"] and row["files"] == []
    assert "participants" not in row
    assert len(api("miriam", f"/api/events/{eid}").json()["participants"]) == 4
