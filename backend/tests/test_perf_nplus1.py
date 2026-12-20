"""בדיקות ביצועים בנפח (סריקה 9ג, FIX77, החלטה 1490): מספר השאילתות לא גדל עם הנתונים (N+1) באירוע בודד
ובתוצאות, בלוח התלמידה, ב-/me, בבקשות הדחייה, ברשימת התלמידות, במועדי ההשלמה ובנתוני הבסיס.
כל הנתונים נבנים בטרנזקציה חיצונית שמתבטלת בסוף, ונקודות הקצה עובדות עליה.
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
    Debt, Event, EventParticipant, EventStatus, EventType, GroupType,
    MakeupRequest, MakeupSlot, PostponeRequest, Specialization, Student, StudentSpecialization, Subject, User,
)
from app.services.school_calendar import SchoolDays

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

def test_postpone_list_queries_flat(tx, api):
    """routers/postponements.py:104: approver_for_list + r.event + r.student לכל בקשה במוסד."""
    other = _subject_of(tx, "chana")
    q = Queries()

    def add(n):
        for sid in _students(tx, n, other.specialization_id):
            eid = _event(tx, _uid(tx, "chana"), other, today() + timedelta(days=6))
            tx.execute(insert(PostponeRequest), [{"event_id": eid, "student_id": sid, "reason": "מחלה",
                                                  "status": "pending", "urgent": False}])
        tx.flush()
    before, after = _growth(q, lambda: api("miriam", "/api/postpone"), add)
    assert after <= before + 5, (before, after)


def test_students_list_queries_flat(tx, api):
    """serializers.py:19–20 (student_out): התמחויות וכיתה לכל תלמידה ברשימה (עד 500)."""
    spec = tx.execute(select(Specialization.id).order_by(Specialization.id)).scalars().first()
    q = Queries()
    before, after = _growth(q, lambda: api("sara", "/api/students"), lambda n: _students(tx, n, spec))
    assert after <= before + 5, (before, after)


def test_student_board_queries_flat(tx, api):
    """student_calendar.py:42 (_group_fields -> groups.group_name -> db.get): שם הקבוצה נטען לכל אירוע."""
    st = tx.execute(select(User.student_id).where(User.username == "talmida")).scalar_one()
    specs = list(tx.execute(select(StudentSpecialization.specialization_id)
                            .where(StudentSpecialization.student_id == st)).scalars())
    owner = _uid(tx, "miriam")
    q = Queries()

    def add(n):
        for k in range(n):
            eid = _event(tx, owner, None, today() + timedelta(days=3 + k % 20), gt=GroupType.specialization,
                         gid=specs[k % len(specs)], typ=EventType.activity)
            tx.execute(insert(EventParticipant), [{"event_id": eid, "student_id": st, "origin": "group"}])
        tx.flush()
        tx.expunge_all()  # כמו בבקשה אמיתית: אין אובייקטים חיים במטמון של הסשן
    before, after = _growth(q, lambda: api("talmida", "/api/me/events"), add)
    assert after <= before + 5, (before, after)


def test_makeup_sessions_list_queries_flat(tx, api):
    """routers/makeup_sessions.py:65–67 (session_out): מקצועות, מבחנים ונבחנות לכל מועד ברשימה."""
    from app.models import SlotSubject
    subj = _subject_of(tx, "miriam")
    sd = SchoolDays(tx)
    q = Queries()

    def add(n):
        for k in range(n):
            sid = tx.execute(insert(MakeupSlot).returning(MakeupSlot.id), [{
                "date": sd.add(today(), 2 + k), "time": time(14, 0), "status": "published"}]).scalar_one()
            tx.execute(insert(SlotSubject), [{"slot_id": sid, "subject_id": subj.id}])
        tx.flush()
    before, after = _growth(q, lambda: api("sara", "/api/makeup-sessions"), add, small=2, big=15)
    assert after <= before + 5, (before, after)


def test_me_queries_flat_with_home_classes(tx, api):
    """core.py:142 -> groups.group_name (groups.py:34): שם כל כיתת אם בשאילתה נפרדת (למרכזת קודש)."""
    from app.models import HomeClass
    q = Queries()

    def add(n):
        tx.execute(insert(HomeClass), [{"name": f"P-כיתה {next(_seq)}"} for _ in range(n)])
        tx.flush()
        tx.expunge_all()
    before, after = _growth(q, lambda: api("bracha", "/api/me"), add)
    assert after <= before + 5, (before, after)


def test_event_detail_and_results_queries_flat_with_participants(tx, api):
    """serializers.py:52–53 (event_out, משתתפות: תלמידה וכיתה לכל אחת) ו-services/attendance.py:140
    (results_view: r.student לכל שורה). במבחן של כל המוסד – שאילתה לכל אחת מ-1,500 התלמידות."""
    from app.models import AttendanceResult
    subj = _subject_of(tx, "miriam")
    eid = _event(tx, _uid(tx, "miriam"), subj, today() - timedelta(days=2))
    q = Queries()

    def add(n):
        sids = _students(tx, n, subj.specialization_id, home_class_id=None)
        tx.execute(insert(EventParticipant), [{"event_id": eid, "student_id": x, "origin": "group"} for x in sids])
        tx.execute(insert(AttendanceResult), [{"event_id": eid, "student_id": x, "status": "not_entered",
                                               "source": "manual"} for x in sids])
        tx.flush()
        tx.expunge_all()
    before, after = _growth(q, lambda: (api("miriam", f"/api/events/{eid}"), api("miriam", f"/api/events/{eid}/results")),
                            add)
    assert after <= before + 5, (before, after)


def test_makeup_session_detail_queries_flat(tx, api):
    """routers/makeup_sessions.py:74–77 (session_out full): חובה, תלמידה ואירוע לכל נבחנת משובצת."""
    subj = _subject_of(tx, "miriam")
    sid = tx.execute(insert(MakeupSlot).returning(MakeupSlot.id), [{
        "date": SchoolDays(tx).add(today(), 3), "time": time(14, 0), "status": "published"}]).scalar_one()
    q = Queries()

    def add(n):
        dids = _debts(tx, n, subj, "miriam", mr_status="placed")
        tx.query(MakeupRequest).filter(MakeupRequest.debt_id.in_(dids)).update({"slot_id": sid})
        tx.flush()
        tx.expunge_all()
    before, after = _growth(q, lambda: api("sara", f"/api/makeup-sessions/{sid}"), add)
    assert after <= before + 5, (before, after)


def test_basedata_queries_flat_with_coordinators(tx, api):
    """routers/core.py:314 (basedata): u.specializations לכל מרכזת. נקרא בכל טעינה של הלקוח."""
    from app.models import CoordinatorSpecialization
    spec = tx.execute(select(Specialization.id).order_by(Specialization.id)).scalars().first()
    q = Queries()

    def add(n):
        ids = list(tx.execute(insert(User).returning(User.id), [{
            "username": f"p-coord-{(i := next(_seq))}", "full_name": f"מרכזת {i}", "password_hash": "x",
            "roles": ["coordinator"], "perms": [], "settings": {}, "active": True} for _ in range(n)]).scalars())
        tx.execute(insert(CoordinatorSpecialization), [{"user_id": u, "specialization_id": spec} for u in ids])
        tx.flush()
        tx.expunge_all()
    before, after = _growth(q, lambda: api("chana", "/api/basedata"), add)
    assert after <= before + 5, (before, after)

