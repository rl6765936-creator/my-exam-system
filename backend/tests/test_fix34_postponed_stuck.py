"""FIX34 (#286): "נדחה באישור" שנתקע.

1. מבחן קודש שהוזז אחרי שרשרת: התלמידה שעברה להשלמה (בלי בקשת דחייה) חוזרת ל"טרם הוזן" (החלטות 950, 1040).
2. מבחן שכל הנבחנות בו "נדחה באישור" לא מחכה להזנת נוכחות (הצעת האפיון §5, החלטה 1041).
"""
import itertools
from datetime import datetime, time, timedelta

from app.clock import frozen, today
from app.models import (
    AttendanceResult, AttStatus, Debt, DebtStatus, Event, EventParticipant, EventStatus, EventType, GroupType,
    Student, Subject, User,
)
from app.services import home
from app.services import postponements as pp
from app.services.school_calendar import SchoolDays
from app.services.util import with_check_digit
from tests.test_chain import _kodesh_chain, no_availability  # noqa: F401

_n = itertools.count(1)


# ======================= 1. מבחן קודש שהוזז אחרי שרשרת =======================

def test_kodesh_exam_moved_after_chain_clears_postponed(client, as_, db, no_availability):  # noqa: F811
    d, a, b, k, rid = _kodesh_chain(client, as_, db)
    client.post(f"/api/approvals/{rid}/vote", headers=as_("chana"), json={"decision": "approved"})
    r = client.post(f"/api/approvals/{rid}/vote", headers=as_("pessi"), json={"decision": "approved"})
    assert r.json()["status"] == "approved"
    db.expire_all()
    debts = db.query(Debt).filter(Debt.event_id == k.id).all()
    assert debts
    sid = debts[0].student_id
    row = db.query(AttendanceResult).filter_by(event_id=k.id, student_id=sid).one()
    assert row.outcome == AttStatus.postponed
    # מבחן הקודש עצמו זז
    r = client.post(f"/api/events/{k.id}/change-date", headers=as_("pessi"),
                    json={"date": d[6].isoformat(), "reason": "הזזה", "send_request": True})
    assert r.status_code == 200, r.text
    db.expire_all()
    assert db.get(Event, k.id).date == d[6]
    assert db.get(Debt, debts[0].id).status == DebtStatus.cancelled
    # החובה בוטלה, ולכן "נדחה באישור" חוזר ל"טרם הוזן": במועד החדש היא נבחנת כרגיל
    row = db.query(AttendanceResult).filter_by(event_id=k.id, student_id=sid).one()
    assert row.outcome == AttStatus.not_entered


# ======================= 2. מבחן שכל הנבחנות בו נדחו =======================

def _two_student_exam(db) -> tuple[Event, list[Student]]:
    """מבחן עתידי של מרים עם שתי משתתפות בלבד."""
    i = next(_n)
    miriam = db.query(User).filter_by(username="miriam").one()
    sts = []
    for j in range(2):
        st = Student(first_name="FIX34", last_name=f"{i}-{j}", national_id=with_check_digit(f"34{i:03d}{j:03d}"))
        db.add(st)
        sts.append(st)
    db.flush()
    d = SchoolDays(db).next_school_day(today() + timedelta(days=20))
    subj = db.query(Subject).filter_by(coordinator_id=miriam.id).order_by(Subject.id).first()
    e = Event(type=EventType.internal_exam, title=f"מבחן FIX34 #{i}", subject_id=subj.id,
              group_type=GroupType.institution, group_id=None, date=d, time=time(9), owner_id=miriam.id,
              typed_by_id=miriam.id, status=EventStatus.published, fixed=False, postponable=True,
              blocked_before=0, blocked_after=0)
    db.add(e)
    db.flush()
    for st in sts:
        db.add(EventParticipant(event_id=e.id, student_id=st.id))
    db.commit()
    return e, sts


def _postpone(db, e: Event, st: Student):
    miriam = db.query(User).filter_by(username="miriam").one()
    r = pp.submit(db, e, st, "מחלה", None, miriam, details={"from": "2026-12-01"})
    pp.decide(db, r, miriam, True, None)
    db.commit()
    return r


def _waiting(db, e: Event) -> bool:
    return any(i["id"] == e.id and i["type"] == "attendance" for i in home._s_lists(db, lambda _cid: True))


def _no_att(db) -> int:
    miriam = db.query(User).filter_by(username="miriam").one()
    return next(c["value"] for c in home.counters(db, miriam) if c["key"] == "no_attendance")


def test_exam_where_everyone_postponed_is_not_waiting_for_attendance(client, as_, db):
    e, sts = _two_student_exam(db)
    _postpone(db, e, sts[0])
    after = datetime.combine(e.date + timedelta(days=1), time(16))
    with frozen(after):
        # עוד נבחנת אחת שצריך להזין לה נוכחות
        assert _waiting(db, e)
        base = _no_att(db)
    _postpone(db, e, sts[1])
    with frozen(after):
        db.expire_all()
        assert not _waiting(db, e), "אין מה להזין: כל הנבחנות נדחו באישור"
        assert _no_att(db) == base - 1
        r = client.get("/api/events?filter=no_attendance", headers=as_("miriam"))
        assert r.status_code == 200 and e.id not in [x["id"] for x in r.json()]
        # המבחן לא נסגר: הוא נשאר בשלב הנוכחות, ואין רשימה סופית
        assert db.get(Event, e.id).list_status.value == "none"


def test_exam_reappears_when_a_postponement_is_cancelled(client, as_, db):
    """המבחן זז, הדחיות המאושרות מתבטלות, ו"נדחה באישור" חוזר ל"טרם הוזן": המבחן שוב מחכה לנוכחות."""
    e, sts = _two_student_exam(db)
    for st in sts:
        _postpone(db, e, st)
    new = SchoolDays(db).next_school_day(e.date + timedelta(days=7))
    r = client.post(f"/api/events/{e.id}/change-date", headers=as_("miriam"),
                    json={"date": new.isoformat(), "reason": "הזזה", "send_request": True})
    assert r.status_code == 200, r.text
    db.expire_all()
    e = db.get(Event, e.id)
    assert e.date == new, r.json()
    rows = db.query(AttendanceResult).filter_by(event_id=e.id).all()
    assert rows and all(r.outcome == AttStatus.not_entered for r in rows)
    with frozen(datetime.combine(new + timedelta(days=1), time(16))):
        assert _waiting(db, e)
