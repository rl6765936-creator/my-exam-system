"""Issue #409 (U4): "מצאי לי יום" בטופס יצירת המבחן, בלי בינה מלאכותית.

החיפוש הוא clash.alternatives עם allowed(d) וחלון שמכסה את הטווח (החלטות 1542–1546). נבדקים: הטווח וימי השבוע
שסומנו, חלק היום, שאין הצעה ביום עם התנגשות / יום חסום / יום שאינו יום לימודים, הסדר (עומס ואז קרבה), ההסבר
מהנתונים, "אין יום פנוי" עם הטווח הבא, וההרשאות.

שני סוגים, כמו ב-test_clash_in_form: שירות בטרנזקציה שמתבטלת, ו-API מול נתוני הדמו בתאריכים בלי אירועי דמו.
"""
from datetime import date, time, timedelta

import pytest

from app.models import EventType
from app.services import create_flow
from app.services.school_calendar import SchoolDays
from tests.test_clash_engine import _event, _ids, _quiet_sunday, _spec, _students, _user
from tests.test_clash_in_form import ALL, COORD, SEC, SUPER, _day, _miriam, fresh  # noqa: F401

EXAM = EventType.internal_exam
MON, TUE, WED, THU, FRI = 0, 1, 2, 3, 4


@pytest.fixture()
def tx(db):
    yield db
    db.rollback()


@pytest.fixture()
def sun(tx):
    return _quiet_sunday(SchoolDays(tx))


def _dates(days: list[dict]) -> list[date]:
    return [date.fromisoformat(d["date"]) for d in days]


# ======================================================================
# הטווח
# ======================================================================

def test_period_ranges():
    tue = date(2027, 3, 9)
    assert tue.weekday() == TUE
    f = create_flow.find_day_range
    assert f("this_week", tue) == (date(2027, 3, 10), date(2027, 3, 13))  # עד שבת
    assert f("next_week", tue) == (date(2027, 3, 14), date(2027, 3, 20))  # ראשון עד שבת
    assert f("two_weeks", tue) == (date(2027, 3, 10), date(2027, 3, 23))
    assert f("month", tue) == (date(2027, 3, 10), date(2027, 4, 8))
    assert f("custom", tue, date(2027, 3, 1), date(2027, 3, 31)) == (date(2027, 3, 10), date(2027, 3, 31))
    # ביום ראשון "השבוע הבא" הוא השבוע שמתחיל בעוד שבוע
    assert f("next_week", date(2027, 3, 14)) == (date(2027, 3, 21), date(2027, 3, 27))


@pytest.mark.parametrize("start,end", [(None, date(2027, 3, 20)), (date(2027, 3, 20), date(2027, 3, 10)),
                                       (date(2027, 3, 10), date(2027, 9, 10))])
def test_custom_range_errors(start, end):
    with pytest.raises(ValueError):
        create_flow.find_day_range("custom", date(2027, 3, 9), start, end)


# ======================================================================
# שירות
# ======================================================================

def test_range_and_skipped_weekdays_are_respected(tx, sun):
    sp = _spec(tx)
    st = _students(tx, 3, specs=(sp,))
    end = sun + timedelta(days=13)
    days = create_flow.find_days(tx, sun, end, _ids(st), event_type=EXAM, skip_weekdays={MON, TUE})
    got = _dates(days)
    assert len(got) == 3
    assert all(sun <= d <= end and d.weekday() not in (MON, TUE) for d in got)
    # אין עומס בכלל: הקרובים לתחילת הטווח
    assert got == [sun, sun + timedelta(days=3), sun + timedelta(days=4)]


def test_part_of_day(tx, sun):
    """מבחן קיים ב-09:00 לשעה: "אחר הצהריים" (13:00, שעה) לא חופף – היום מוצע; בלי שעה – התנגשות."""
    sp = _spec(tx)
    st = _students(tx, 2, specs=(sp,))
    e = _event(tx, sun, group=sp)
    e.duration_minutes = 60
    tx.flush()
    afternoon = create_flow.find_days(tx, sun, sun, _ids(st), event_type=EXAM, time=time(13, 0),
                                      duration_minutes=60)
    assert _dates(afternoon) == [sun]
    assert create_flow.find_days(tx, sun, sun, _ids(st), event_type=EXAM) == []
    morning = create_flow.find_days(tx, sun, sun, _ids(st), event_type=EXAM, time=time(9, 30), duration_minutes=60)
    assert morning == []


def test_no_day_with_clash_blocked_or_not_school_day(tx, sun):
    sd = SchoolDays(tx)
    sp = _spec(tx)
    st = _students(tx, 2, specs=(sp,))
    _event(tx, sun, group=sp, after=1)  # ראשון: מבחן; שני: יום חסום שלו
    days = create_flow.find_days(tx, sun - timedelta(days=1), sun + timedelta(days=6), _ids(st), event_type=EXAM)
    got = _dates(days)
    assert got == [sun + timedelta(days=2), sun + timedelta(days=3), sun + timedelta(days=4)]
    assert all(sd.is_school_day(d) for d in got)


def test_order_is_load_then_closeness_and_reasons(tx, sun):
    sp = _spec(tx)
    st = _students(tx, 2, specs=(sp,))
    _event(tx, sun, typ=EventType.trip, group=sp)  # עומס, לא התנגשות
    _event(tx, sun + timedelta(days=1), typ=EventType.trip, group=sp)
    _event(tx, sun + timedelta(days=8), group=sp)  # מבחן בשבוע הבא
    days = create_flow.find_days(tx, sun, sun + timedelta(days=10), _ids(st), event_type=EXAM)
    got = _dates(days)
    # הפנויים קודמים לעמוסים, ובתוכם הקרוב לתחילת הטווח
    assert got == [sun + timedelta(days=2), sun + timedelta(days=3), sun + timedelta(days=4)]
    first = days[0]
    assert first["level"] == 0 and first["load"] == 0 and first["events"] == 0 and first["week_exams"] == 0
    assert first["reasons"] == ["closest", "no_load", "no_exam_this_week"]
    assert "closest" not in days[1]["reasons"]
    # רק ימים עמוסים בטווח: הקל קודם, והעומס בהסבר
    loaded = create_flow.find_days(tx, sun, sun + timedelta(days=1), _ids(st), event_type=EXAM)
    assert _dates(loaded) == [sun, sun + timedelta(days=1)]
    assert loaded[0]["level"] > 0 and loaded[0]["events"] == 1 and "no_load" not in loaded[0]["reasons"]
    # מבחן באותו שבוע – בלי "אין מבחן נוסף השבוע"
    nxt = create_flow.find_days(tx, sun + timedelta(days=7), sun + timedelta(days=7), _ids(st), event_type=EXAM)
    assert nxt[0]["week_exams"] == 1 and "no_exam_this_week" not in nxt[0]["reasons"]


def test_no_free_day_offers_next_period(tx, sun):
    sp = _spec(tx)
    st = _students(tx, 2, specs=(sp,))
    for k in range(6):  # ראשון עד שישי: מבחנים. שבת – לא יום לימודים
        _event(tx, sun + timedelta(days=k), group=sp)
    out = create_flow.find_day(tx, sun, sun + timedelta(days=6), _ids(st), event_type=EXAM)
    assert out["no_day"] is True and out["days"] == [], out
    nxt = out["next_period"]
    assert nxt["start"] == (sun + timedelta(days=7)).isoformat()
    assert nxt["end"] == (sun + timedelta(days=13)).isoformat()
    assert nxt["date"] == (sun + timedelta(days=7)).isoformat()  # ראשון של השבוע הבא פנוי


@pytest.mark.exceptional_day
def test_exam_not_offered_on_exceptional_day(tx, sun):
    """שישי הוא "מקרה חריג" למבחן (FIX69): כמו במועדים החלופיים, החיפוש לא מציע אותו."""
    sp = _spec(tx)
    st = _students(tx, 2, specs=(sp,))
    for k in range(5):  # ראשון עד חמישי: מבחנים
        _event(tx, sun + timedelta(days=k), group=sp)
    assert create_flow.find_days(tx, sun, sun + timedelta(days=6), _ids(st), event_type=EXAM) == []
    trip = create_flow.find_days(tx, sun, sun + timedelta(days=6), _ids(st), event_type=EventType.trip)
    assert _dates(trip)[0] == sun + timedelta(days=5)  # טיול אינו מבחן: שישי מוצע, והימים עם מבחן הם רק עומס


def test_edited_event_is_not_counted(tx, sun):
    sp = _spec(tx)
    st = _students(tx, 2, specs=(sp,))
    e = _event(tx, sun, group=sp)
    assert create_flow.find_days(tx, sun, sun, _ids(st), event_type=EXAM) == []
    got = create_flow.find_days(tx, sun, sun, _ids(st), event_type=EXAM, exclude_event_ids={e.id})
    assert _dates(got) == [sun]


# ======================================================================
# API
# ======================================================================

def _find(db, d: date, **kw) -> dict:
    b = _miriam(db, d)
    out = {k: b[k] for k in ("type", "subject_id", "group_type", "group_id", "blocked_before")}
    out.update({"period": "custom", "start": d.isoformat(), "end": (d + timedelta(days=13)).isoformat()})
    out.update(kw)
    return out


@pytest.mark.usefixtures("fresh")
def test_api_returns_days_and_part_of_day_time(client, as_, db):
    d = _day(db, "2027-03-07")
    r = client.post("/api/conflicts/find-day", headers=as_(COORD),
                    json=_find(db, d, part_of_day="morning", duration_minutes=90, skip_weekdays=["mon"]))
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["time"] == "08:30" and out["no_day"] is False and 1 <= len(out["days"]) <= 3
    assert out["students"] > 0
    for x in out["days"]:
        x_d = date.fromisoformat(x["date"])
        assert d <= x_d <= d + timedelta(days=13) and x_d.weekday() != MON
        assert set(x) >= {"date", "load", "level", "events", "week_exams", "reasons"}
    r = client.post("/api/conflicts/find-day", headers=as_(COORD), json=_find(db, d, part_of_day="afternoon"))
    assert r.json()["time"] == "13:00"
    assert client.post("/api/conflicts/find-day", headers=as_(COORD), json=_find(db, d)).json()["time"] is None


@pytest.mark.usefixtures("fresh")
def test_api_existing_event_clashes_unless_edited(client, as_, db):
    d = _day(db, "2027-03-15")
    eid = client.post("/api/events", headers=as_(COORD), json=_miriam(db, d)).json()["event"]["id"]
    one_day = _find(db, d, end=d.isoformat())
    out = client.post("/api/conflicts/find-day", headers=as_(COORD), json=one_day).json()
    assert out["no_day"] is True and out["days"] == [], out
    out = client.post("/api/conflicts/find-day", headers=as_(COORD), json={**one_day, "exclude_event_id": eid}).json()
    assert [x["date"] for x in out["days"]] == [d.isoformat()]
    # אירוע של מרכזת אחרת – אין גישה
    r = client.post("/api/conflicts/find-day", headers=as_("chana"), json={**one_day, "exclude_event_id": eid})
    assert r.status_code in (403, 404)


def test_api_bad_range_is_400(client, as_, db):
    d = _day(db, "2027-03-07")
    r = client.post("/api/conflicts/find-day", headers=as_(COORD),
                    json=_find(db, d, end=(d - timedelta(days=1)).isoformat()))
    assert r.status_code == 400
    r = client.post("/api/conflicts/find-day", headers=as_(COORD), json=_find(db, d, period="this_week", start=None))
    assert r.status_code == 200
    r = client.post("/api/conflicts/find-day", headers=as_(COORD), json=_find(db, d, skip_weekdays=["sat"]))
    assert r.status_code in (400, 422)


@pytest.mark.parametrize("who", ALL)
def test_api_permissions(client, as_, db, who):
    body = _find(db, _day(db, "2027-03-07"))
    if who in (SEC, SUPER):
        body["on_behalf_of"] = _user(db, COORD).id
    r = client.post("/api/conflicts/find-day", headers=as_(who), json=body)
    # מרכזת אחרת (ברכה) – קבוצה שאינה בתחום שלה: 403. תלמידה והנהלה: 403
    expected = 200 if who in (COORD, SEC, SUPER) else 403
    assert r.status_code == expected, f"{who}: {r.status_code} {r.text[:200]}"


def test_api_secretary_without_coordinator_is_400(client, as_, db):
    r = client.post("/api/conflicts/find-day", headers=as_(SEC), json=_find(db, _day(db, "2027-03-07")))
    assert r.status_code == 400
