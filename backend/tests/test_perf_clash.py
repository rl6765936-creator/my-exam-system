"""FIX74 (Issue #364, סריקת ביצועים 9ג ממצא 1): מנוע ההתנגשויות במסלול ה"יבש" בנפח של מוסד גדול.

מועדים חלופיים (בדיקת התנגשויות, יצירת מבחן, שינוי תאריך) ולוח העומס הצבוע לקחו 3–6 שניות, כי לכל יום בחלון
נבנה מחדש Existing לכל אירוע מתוך אובייקטי ORM עם כל המשתתפות. הסף לזמן: PERF_MS (ברירת מחדל 1000),
כמו CLASH_PERF_MS (החלטה 237). הנתונים נבנים בטרנזקציה שמתבטלת בסוף.
"""
import os
import time as _time
from datetime import time, timedelta
from itertools import count

import pytest
from sqlalchemy import insert, select

from app.clock import today
from app.models import (
    Event, EventParticipant, EventStatus, EventType, GroupType, Specialization, Student, StudentSpecialization, User,
)
from app.services import clash, create_flow
from app.services.school_calendar import SchoolDays

PERF_MS = float(os.getenv("PERF_MS", "1000"))
_seq = count(1)


@pytest.fixture()
def tx(db):
    """סשן שכל מה שנכתב בו מתבטל בסוף הבדיקה."""
    yield db
    db.rollback()


def _students(tx, n: int, spec_id: int) -> list[int]:
    rows = [{"first_name": "תלמידה", "last_name": f"F74-{(i := next(_seq))}", "national_id": f"F74{i:07d}",
             "status": "active", "stop_reminders": False} for _ in range(n)]
    ids = list(tx.execute(insert(Student).returning(Student.id), rows).scalars())
    tx.execute(insert(StudentSpecialization), [{"student_id": s, "specialization_id": spec_id} for s in ids])
    return ids


@pytest.fixture()
def dense_year(tx):
    """1,000 תלמידות ב-10 התמחויות, 1,200 אירועים ב-±60 יום (כ-100 משתתפות לאירוע = 120,000 שורות)."""
    sd = SchoolDays(tx)
    owner = tx.execute(select(User.id).where(User.username == "miriam")).scalar_one()
    specs = list(tx.execute(insert(Specialization).returning(Specialization.id),
                            [{"name": f"F74 התמחות {next(_seq)}"} for _ in range(10)]).scalars())
    by_spec = {sp: _students(tx, 100, sp) for sp in specs}
    days = [d for d in (today() + timedelta(days=k) for k in range(-60, 61)) if sd.is_school_day(d)]
    rows = [{"type": EventType.internal_exam if k % 3 else EventType.submission, "title": f"F74 {k}",
             "group_type": GroupType.specialization, "group_id": specs[k % 10], "date": days[k % len(days)],
             "time": time(9, 0), "blocked_before": 1, "blocked_after": 0, "status": EventStatus.published,
             "owner_id": owner} for k in range(1200)]
    ev = list(tx.execute(insert(Event).returning(Event.id, Event.group_id), rows).all())
    tx.execute(insert(EventParticipant), [{"event_id": eid, "student_id": s, "origin": "group"}
                                          for eid, sp in ev for s in by_spec[sp]])
    tx.flush()
    target = next(d for d in days if d > today() + timedelta(days=10))
    return set(by_spec[specs[0]]), target


def _best_ms(fn, n=2) -> float:
    best = float("inf")
    for _ in range(n):
        t0 = _time.perf_counter()
        fn()
        best = min(best, (_time.perf_counter() - t0) * 1000)
    return best


def test_alternatives_under_threshold(tx, dense_year):
    """מועדים חלופיים (הנתיב של בדיקת התנגשויות ויצירת מבחן, create_flow.report) מתחת לסף."""
    ids, target = dense_year
    ms = _best_ms(lambda: clash.alternatives(tx, target=target, student_ids=ids, event_type=EventType.internal_exam,
                                             blocked_before=1))
    assert ms < PERF_MS, f"{ms:.0f}ms"


def test_load_map_under_threshold(tx, dense_year):
    """הלוח הצבוע (create_flow.load_map -> clash.expected_by_day) לכל יום לימודים בחודש מתחת לסף."""
    ids, target = dense_year
    start = target.replace(day=1)
    end = (start + timedelta(days=32)).replace(day=1) - timedelta(days=1)
    ms = _best_ms(lambda: create_flow.load_map(tx, start, end, ids, event_type=EventType.internal_exam,
                                               blocked_before=1))
    assert ms < PERF_MS, f"{ms:.0f}ms"


@pytest.mark.parametrize("typ", [EventType.internal_exam, EventType.trip])
def test_dry_run_results_unchanged(tx, dense_year, typ):
    """הלוח הצבוע והמועדים החלופיים מחזירים בדיוק מה שמחזירה השאילתה הרגילה (check בלי מטמון) לכל יום."""
    ids, target = dense_year
    sd = SchoolDays(tx)
    start = target.replace(day=1)
    end = (start + timedelta(days=32)).replace(day=1) - timedelta(days=1)
    school = [start + timedelta(days=i) for i in range((end - start).days + 1)]
    school = [d for d in school if sd.is_school_day(d)]
    expected = clash.expected_by_day(tx, school, student_ids=ids, event_type=typ,
                                     blocked_before=1, sd=sd)
    for d in school:
        found = clash.check(tx, clash.ProposedEvent(date=d, student_ids=ids, type=typ,
                                                    blocked_before=1), sd=sd)
        want = clash.CLASH if clash.has_clash(found) else (clash.LOAD if found else None)
        assert expected[d] == want, d
    alts = clash.alternatives(tx, target=target, student_ids=ids, event_type=typ, blocked_before=1, count=100)
    for a in alts:
        d = a["date"]
        found = clash.check(tx, clash.ProposedEvent(date=type(target).fromisoformat(d), student_ids=ids,
                                                    type=typ, blocked_before=1), sd=sd)
        assert not clash.has_clash(found), d
