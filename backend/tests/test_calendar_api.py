"""משימה 014: מסך לוח המוסד דרך ה-API – הזנה ועריכה בטווח תאריכים, הרשאות, היסטוריה ואירוע פנימי.

הבדיקות שומרות ב-commit, ולכן עובדות על תאריכים בשנת 2031 (אין בה נתוני דמו) ומנקות אחריהן.
"""
from datetime import date

import pytest

from app.models import Event, EventStatus
from app.services import bus

STUDENT, COORD, KODESH, SEC, SUPER, MGMT = "talmida", "miriam", "bracha", "sara", "rivka", "hanhala"
ALL = (STUDENT, COORD, KODESH, SEC, SUPER, MGMT)
EDITORS = {SEC, SUPER}

HANUKKAH = {"start": "2031-12-14", "end": "2031-12-19", "type": "vacation", "name": "חופשת חנוכה"}


@pytest.fixture()
def clean(client, as_):
    """מוחקת בסוף הבדיקה כל מה שנוסף ללוח ב-2031."""
    yield
    client.delete("/api/calendar/period?start=2031-01-01&end=2031-12-31", headers=as_(SEC))


@pytest.fixture()
def captured():
    got: list[bus.InstitutionCalendarChanged] = []

    def listener(db, ev):
        got.append(ev)
    bus.subscribe(bus.InstitutionCalendarChanged)(listener)
    yield got
    bus._subs[bus.InstitutionCalendarChanged].remove(listener)


def _days(client, as_, who=SEC):
    r = client.get("/api/calendar?start=2031-01-01&end=2031-12-31", headers=as_(who))
    return {d["date"]: d for d in r.json()}


def test_secretary_adds_a_vacation_range(client, as_, clean):
    r = client.post("/api/calendar", json=HANUKKAH, headers=as_(SEC))
    assert r.status_code == 200, r.text
    assert r.json()["days"] == 6
    days = _days(client, as_)
    assert sorted(days) == [f"2031-12-{d}" for d in range(14, 20)]
    assert {(d["type"], d["name"]) for d in days.values()} == {("vacation", "חופשת חנוכה")}


def test_secretary_adds_a_single_holiday_without_end(client, as_, clean):
    r = client.post("/api/calendar", json={"start": "2031-03-09", "type": "holiday", "name": "פורים"},
                    headers=as_(SEC))
    assert r.status_code == 200, r.text
    assert list(_days(client, as_)) == ["2031-03-09"]


def test_school_days_endpoint_skips_saturday_holidays_and_vacations(client, as_, clean):
    client.post("/api/calendar", json=HANUKKAH, headers=as_(SEC))
    rows = client.get("/api/school-days?from=2031-12-12&to=2031-12-22", headers=as_(STUDENT)).json()
    # 12 = שישי, 13 = שבת, 14–19 חופשה, 20 = שבת, 21–22 = א'–ב'
    assert [r["date"] for r in rows] == ["2031-12-12", "2031-12-21", "2031-12-22"]
    assert rows[1]["ordinal"] == rows[0]["ordinal"] + 1


def test_edit_period_changes_range_name_and_type(client, as_, clean):
    client.post("/api/calendar", json=HANUKKAH, headers=as_(SEC))
    r = client.put("/api/calendar/period", headers=as_(SEC), json={
        "old_start": "2031-12-14", "old_end": "2031-12-19",
        "start": "2031-12-16", "end": "2031-12-22", "type": "holiday", "name": "חנוכה"})
    assert r.status_code == 200, r.text
    days = _days(client, as_)
    assert sorted(days) == [f"2031-12-{d}" for d in range(16, 23)]
    assert {(d["type"], d["name"]) for d in days.values()} == {("holiday", "חנוכה")}


def test_remove_period_and_single_day(client, as_, clean):
    client.post("/api/calendar", json=HANUKKAH, headers=as_(SEC))
    assert client.delete("/api/calendar/period?start=2031-12-14&end=2031-12-15", headers=as_(SEC)).status_code == 200
    days = _days(client, as_)
    assert sorted(days) == [f"2031-12-{d}" for d in range(16, 20)]
    assert client.delete(f"/api/calendar/{days['2031-12-16']['id']}", headers=as_(SEC)).status_code == 200
    assert sorted(_days(client, as_)) == [f"2031-12-{d}" for d in range(17, 20)]


@pytest.mark.parametrize("body,msg", [
    ({**HANUKKAH, "end": "2031-12-01"}, "טווח"),
    ({**HANUKKAH, "name": "  "}, "שם"),
    ({**HANUKKAH, "start": "2031-01-01", "end": "2032-12-31"}, "עד"),
])
def test_invalid_input_is_400_in_hebrew(client, as_, clean, body, msg):
    r = client.post("/api/calendar", json=body, headers=as_(SEC))
    assert r.status_code == 400
    assert msg in r.json()["message_he"]
    assert _days(client, as_) == {}


def test_every_change_publishes_institution_calendar_changed(client, as_, clean, captured):
    client.post("/api/calendar", json=HANUKKAH, headers=as_(SEC))
    client.put("/api/calendar/period", headers=as_(SEC), json={
        "old_start": "2031-12-14", "old_end": "2031-12-19",
        "start": "2031-12-15", "end": "2031-12-19", "type": "vacation", "name": "חנוכה"})
    client.delete("/api/calendar/period?start=2031-12-15&end=2031-12-19", headers=as_(SEC))
    assert len(captured) == 3
    added, edited, removed = captured
    assert added.dates == [date(2031, 12, d) for d in range(14, 20)]
    assert added.added_off[0] == (date(2031, 12, 14), "חופשת חנוכה")
    assert added.actor is not None and added.actor.username == SEC
    assert date(2031, 12, 14) in edited.dates  # היום שיצא מהחופשה גם הוא "השתנה"
    assert removed.added_off == []


def test_changes_are_recorded_in_history(client, as_, clean):
    client.post("/api/calendar", json=HANUKKAH, headers=as_(SEC))
    client.delete("/api/calendar/period?start=2031-12-14&end=2031-12-19", headers=as_(SEC))
    rows = client.get("/api/history/calendar/0", headers=as_(SEC)).json()
    add, remove = rows[-2], rows[-1]
    assert add["action"] == "הוספת ימים ללוח המוסד"
    assert add["new"]["name"] == "חופשת חנוכה" and add["new"]["start"] == "2031-12-14"
    assert remove["action"] == "הסרת ימים מלוח המוסד"
    assert len(remove["old"]["days"]) == 6


def test_vacation_on_existing_event_marks_it_for_attention(client, as_, db):
    """שינוי בלוח מגיע למאזין של ההתנגשויות (משימה 079) באותה טרנזקציה. אירוע שאינו מבחן פנימי – כי מבחן פנימי
    לא מסומן אלא זז אוטומטית (E7, החלטה 550; נבדק ב-test_auto_sync)."""
    from app.models import EventType
    e = (db.query(Event).filter(Event.status == EventStatus.published, Event.type != EventType.internal_exam)
         .order_by(Event.date.desc()).first())
    day = e.date.isoformat()
    try:
        r = client.post("/api/calendar", json={"start": day, "type": "vacation", "name": "יום חירום"},
                        headers=as_(SEC))
        assert r.status_code == 200
        db.expire_all()
        assert db.get(Event, e.id).needs_attention == "האירוע נופל על יום חירום"
    finally:
        client.delete(f"/api/calendar/period?start={day}&end={day}", headers=as_(SEC))
        db.expire_all()
        db.get(Event, e.id).needs_attention = None
        db.commit()


# ---------- הרשאות: רק מזכירות עורכות, כולן קוראות ----------

@pytest.mark.parametrize("who", ALL)
def test_everyone_reads(client, as_, who):
    assert client.get("/api/calendar", headers=as_(who)).status_code == 200
    assert client.get("/api/school-days?from=2031-12-01&to=2031-12-31", headers=as_(who)).status_code == 200


@pytest.mark.parametrize("who", ALL)
def test_only_secretaries_edit(client, as_, clean, who):
    h = as_(who)
    expected = 200 if who in EDITORS else 403
    assert client.post("/api/calendar", json=HANUKKAH, headers=h).status_code == expected
    edit = {"old_start": "2031-12-14", "old_end": "2031-12-19", **HANUKKAH, "name": "חנוכה"}
    assert client.put("/api/calendar/period", json=edit, headers=h).status_code == expected
    assert client.delete("/api/calendar/period?start=2031-12-14&end=2031-12-19", headers=h).status_code == expected


def test_reading_requires_login(client):
    assert client.get("/api/calendar").status_code == 401
    assert client.get("/api/school-days?from=2031-12-01&to=2031-12-31").status_code == 401


def test_school_days_range_is_limited(client, as_):
    r = client.get("/api/school-days?from=2031-01-01&to=2033-01-01", headers=as_(SEC))
    assert r.status_code == 400


def test_students_see_holidays_in_their_calendar(client, as_):
    from app.clock import today
    from app.services.school_calendar import school_year_bounds
    _, end = school_year_bounds(today())
    day = end.isoformat()  # היום האחרון של שנת הלימודים – אין בו אירועים בנתוני הדמו
    try:
        client.post("/api/calendar", json={"start": day, "type": "vacation", "name": "סוף שנה"}, headers=as_(SEC))
        items = client.get("/api/me/events", headers=as_(STUDENT)).json()["items"]
        assert any(i["kind"] == "holiday" and i["date"] == day and i["title"] == "סוף שנה" for i in items)
    finally:
        client.delete(f"/api/calendar/period?start={day}&end={day}", headers=as_(SEC))
