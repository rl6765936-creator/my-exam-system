"""מוני מסך הבית של המרכזת (FIX22, #262, החלטה 975): המונים סופרים בדיוק את מה שהרשימה
/api/debts והדוח /reports/old-debts מציגים, שהמונים מקשרים אליהם."""
from datetime import datetime, time, timedelta

from app.clock import frozen, today
from app.models import Debt, DebtReason, DebtStatus, Event, EventStatus, Student, Subject, User
from app.services import makeup as mk

COORD, OTHER_COORD = "miriam", "chana"
# יום שבו 30 יום לחודש ו"חודש קלנדרי" נותנים נקודות חיתוך שונות (3 חודשים לפני 20.12 הם 20.9, ו-90 יום הם 21.9)
FROZEN = datetime(2026, 12, 20, 10, 0)


def _user(db, username) -> User:
    return db.query(User).filter_by(username=username).one()


def _exam(db, coordinator=COORD, *, with_subject=True) -> Event:
    """מבחן שעבר. בלי מקצוע: אירוע של המרכזת שאין לו מקצוע (החלטה 307)."""
    owner = _user(db, coordinator)
    subj = db.query(Subject).filter_by(coordinator_id=owner.id).order_by(Subject.id).first()
    e = Event(type="internal_exam", title="מבחן בדיקה למונים", subject_id=subj.id if with_subject else None,
              group_type="specialization", group_id=subj.specialization_id, date=today() - timedelta(days=3),
              time=time(9, 0), teacher_name="המורה לבדיקה", owner_id=owner.id, status=EventStatus.published)
    db.add(e)
    db.flush()
    return e


def _duty(db, e: Event, created_at: datetime | None = None) -> Debt:
    taken = {d.student_id for d in db.query(Debt).filter(Debt.event_id == e.id)}
    s = (db.query(Student).filter(Student.status == "active", Student.id.notin_(taken or {0}))
         .order_by(Student.id).first())
    d = Debt(student_id=s.id, event_id=e.id, reason=DebtReason.absent, subject_id=e.subject_id)
    if created_at is not None:
        d.created_at = created_at
    db.add(d)
    db.flush()
    return d


def _counters(client, headers) -> dict[str, int]:
    return {c["key"]: c["value"] for c in client.get("/api/home/coordinator", headers=headers).json()["counters"]}


def test_old_counter_uses_calendar_months_like_the_report(client, as_, db):
    h = as_(COORD)  # הטוקן נוצר לפני השעון המזויף
    with frozen(FROZEN):
        months, cutoff = mk.old_duty_cutoff(db)
        assert months and cutoff != FROZEN - timedelta(days=30 * months)  # אחרת הבדיקה לא מבחינה בין השיטות
        e = _exam(db)
        just_after = _duty(db, e, cutoff + timedelta(hours=1))
        just_before = _duty(db, e, cutoff - timedelta(hours=1))
        db.commit()
        try:
            counters = _counters(client, h)
            report = {r["id"] for r in client.get("/api/reports/old-debts", headers=h).json()["rows"]}
        finally:
            db.delete(just_after)
            db.delete(just_before)
            db.delete(e)
            db.commit()
    assert just_before.id in report and just_after.id not in report
    # חובה שנוצרה שעה אחרי נקודת החיתוך אינה ותיקה, והמונה מתאים לדוח שהוא מקשר אליו
    assert counters["old_debts"] == len(report)


def test_debts_counter_counts_exam_without_subject_like_the_list(client, as_, db):
    h = as_(COORD)
    e = _exam(db, with_subject=False)
    foreign = _exam(db, OTHER_COORD, with_subject=False)
    d = _duty(db, e)
    other = _duty(db, foreign)
    db.commit()
    try:
        listed = {x["id"] for x in client.get("/api/debts", headers=h).json()}
        counters = _counters(client, h)
        old = {r["id"] for r in client.get("/api/reports/old-debts", headers=h).json()["rows"]}
    finally:
        for x in (d, other, e, foreign):
            db.delete(x)
        db.commit()
    # החובה של המבחן בלי מקצוע, שהמרכזת היא בעלת האירוע שלו, ברשימה ובמונה. של מרכזת אחרת – לא
    assert d.id in listed and other.id not in listed
    assert counters["debts"] == len(listed)
    assert counters["old_debts"] == len(old)


def test_counters_follow_status(client, as_, db):
    """חובה סגורה לא נספרת, ו"בתהליך" נספרת – כמו ברשימה."""
    h = as_(COORD)
    e = _exam(db, with_subject=False)
    a, b = _duty(db, e), _duty(db, e)
    db.commit()
    try:
        before = _counters(client, h)["debts"]
        a.status = DebtStatus.in_progress
        b.status = DebtStatus.closed_manual
        db.commit()
        after = _counters(client, h)["debts"]
        listed = client.get("/api/debts", headers=h).json()
    finally:
        for x in (a, b, e):
            db.delete(x)
        db.commit()
    assert after == before - 1 == len(listed)
