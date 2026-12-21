"""U15 (#456): ייבוא לוח המוסד (חגים וחופשות) מאקסל – תצוגה מקדימה, שגיאות, כפולות, אזהרת מבחנים והרשאות.

הבדיקות שומרות ב-commit, ולכן עובדות על תאריכים בשנת 2032 (אין בה נתוני דמו) ומנקות אחריהן.
"""
from __future__ import annotations

import io
from datetime import date

import pytest
from openpyxl import Workbook, load_workbook

from app.clock import today
from app.models import Event, EventStatus, EventType
from app.services.calendar_import import parse_day

STUDENT, COORD, KODESH, SEC, SUPER, MGMT = "talmida", "miriam", "bracha", "sara", "rivka", "leah"
ALL = (STUDENT, COORD, KODESH, SEC, SUPER, MGMT)
EDITORS = {SEC, SUPER}
HEADER = ["תאריך התחלה", "תאריך סיום", "סוג", "שם", "הערה"]


def _xlsx(rows, header=HEADER) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.append(header)
    for r in rows:
        ws.append(r)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _upload(client, h, content, name="calendar.xlsx"):
    return client.post("/api/imports/preview", headers=h, data={"kind": "calendar", "context": "{}"},
                       files={"file": (name, content)})


def _preview(client, as_, rows) -> dict:
    r = _upload(client, as_(SEC), _xlsx(rows))
    assert r.status_code == 200, r.text
    return r.json()


def _commit(client, as_, p) -> dict:
    r = client.post(f"/api/imports/{p['import_id']}/commit", headers=as_(SEC))
    assert r.status_code == 200, r.text
    return r.json()


def _days(client, as_, start="2032-01-01", end="2032-12-31"):
    r = client.get(f"/api/calendar?start={start}&end={end}", headers=as_(SEC))
    return {d["date"]: d for d in r.json()}


@pytest.fixture()
def clean(client, as_):
    """מוחקת בסוף הבדיקה כל מה שנוסף ללוח ב-2032."""
    yield
    client.delete("/api/calendar/period?start=2032-01-01&end=2032-12-31", headers=as_(SEC))


# ---------------- פענוח תאריכים ----------------

@pytest.mark.parametrize("raw,expected", [
    ("2032-03-05", date(2032, 3, 5)),       # תא תאריך של אקסל (importer.cell מחזיר ISO)
    ("5/3/2032", date(2032, 3, 5)),         # יום/חודש/שנה
    ("05.03.2032", date(2032, 3, 5)),
    ("5-3-32", date(2032, 3, 5)),
    ("46000", date(2025, 12, 9)),           # תא שעוצב כמספר: מספר סידורי של אקסל
    ("", None),
])
def test_parse_day(raw, expected):
    assert parse_day(raw) == expected


@pytest.mark.parametrize("raw", ["2032", "32/1/2032", "מחר", "1/13/2032"])
def test_parse_day_rejects(raw):
    with pytest.raises(ValueError):
        parse_day(raw)


# ---------------- קובץ תקין ----------------

def test_valid_file_preview_then_commit(client, as_, clean):
    p = _preview(client, as_, [
        [date(2032, 3, 21), date(2032, 3, 28), "חופשה", "חופשת פסח", "כל המוסד"],   # תאי תאריך של אקסל
        ["10/5/2032", "", "חג", "שבועות", None],                                   # טקסט, יום אחד
    ])
    assert p["can_commit"] is True
    assert [x["data"]["start"] for x in p["ok"]] == ["2032-03-21", "2032-05-10"]
    assert p["ok"][0]["data"]["days"] == 8 and p["ok"][1]["data"]["days"] == 1
    assert not p["errors"] and not p["duplicates"]
    assert _days(client, as_) == {}  # תצוגה מקדימה לא כותבת ללוח

    out = _commit(client, as_, p)
    assert out["saved"] == 2
    days = _days(client, as_)
    assert len(days) == 9
    assert days["2032-03-21"]["type"] == "vacation" and days["2032-03-21"]["name"] == "חופשת פסח"
    assert days["2032-05-10"]["type"] == "holiday" and days["2032-05-10"]["name"] == "שבועות"


def test_commit_is_recorded_in_history(client, as_, clean):
    p = _preview(client, as_, [["1/6/2032", "3/6/2032", "חופשה", "ימי גיבוש", ""]])
    _commit(client, as_, p)
    cal = client.get("/api/history/calendar/0", headers=as_(SEC)).json()
    # לא לפי המיקום ברשימה: בריצה מלאה יש בה גם שינויים של בדיקות אחרות
    mine = [h for h in cal if (h.get("new") or {}).get("name") == "ימי גיבוש"]
    assert len(mine) == 1 and mine[0]["action"] == "ייבוא ללוח המוסד מאקסל"
    assert mine[0]["new"]["start"] == "2032-06-01"
    imp = client.get(f"/api/history/import/{p['import_id']}", headers=as_(SEC)).json()
    assert imp[-1]["action"] == "שמירת ייבוא" and imp[-1]["new"]["saved"] == 1


def test_template_has_all_columns_and_example_rows(client, as_):
    r = client.get("/api/imports/templates/calendar.xlsx", headers=as_(SEC))
    assert r.status_code == 200
    ws = load_workbook(io.BytesIO(r.content)).worksheets[0]
    rows = list(ws.iter_rows(values_only=True))
    assert list(rows[0]) == HEADER
    assert len(rows) >= 2  # שורות דוגמה


# ---------------- שגיאות ----------------

@pytest.mark.parametrize("row,reason", [
    (["", "", "חג", "בלי תאריך", ""], "חסר תאריך התחלה"),
    (["31/2/2032", "", "חג", "תאריך שגוי", ""], "תאריך ההתחלה לא תקין"),
    (["1/2/2032", "מחר", "חג", "סיום שגוי", ""], "תאריך הסיום לא תקין"),
    (["5/2/2032", "1/2/2032", "חופשה", "הפוך", ""], "תאריך הסיום לפני תאריך ההתחלה"),
    (["1/2/2032", "", "יום חסום", "סוג לא קיים", ""], "סוג לא מוכר"),
    (["1/2/2032", "", "חג", "", ""], "חסר שם"),
    (["1/1/2032", "1/3/2033", "חופשה", "ארוך מדי", ""], "אפשר עד 366 ימים"),
])
def test_invalid_rows_are_errors(client, as_, clean, row, reason):
    p = _preview(client, as_, [row])
    assert not p["ok"]
    assert len(p["errors"]) == 1 and p["errors"][0]["reason"].startswith(reason)


def test_errors_are_not_saved_but_valid_rows_are(client, as_, clean):
    p = _preview(client, as_, [["1/2/2032", "", "חג", "", ""], ["2/2/2032", "", "חופשה", "יום חופש", ""]])
    assert len(p["ok"]) == 1 and len(p["errors"]) == 1
    assert _commit(client, as_, p)["saved"] == 1
    assert list(_days(client, as_)) == ["2032-02-02"]


def test_missing_required_column_is_400(client, as_):
    r = _upload(client, as_(SEC), _xlsx([["1/2/2032", "חג"]], header=["תאריך התחלה", "סוג"]))
    assert r.status_code == 400
    assert "שם" in r.json()["message_he"]


def test_optional_columns_may_be_missing(client, as_, clean):
    r = _upload(client, as_(SEC), _xlsx([["3/2/2032", "חג", "יום אחד"]], header=["תאריך התחלה", "סוג", "שם"]))
    assert r.status_code == 200, r.text
    assert len(r.json()["ok"]) == 1


# ---------------- כפולות ----------------

def test_same_row_twice_in_file_is_duplicate(client, as_, clean):
    row = ["8/2/2032", "9/2/2032", "חופשה", "כפולה", ""]
    p = _preview(client, as_, [row, row])
    assert len(p["ok"]) == 1 and len(p["duplicates"]) == 1
    assert p["duplicates"][0]["reason"] == "שורה כפולה"


def test_row_already_in_calendar_is_not_created_again(client, as_, clean):
    rows = [["15/2/2032", "17/2/2032", "חופשה", "חופשת חורף", ""]]
    _commit(client, as_, _preview(client, as_, rows))
    before = client.get("/api/history/calendar/0", headers=as_(SEC)).json()
    p = _preview(client, as_, rows)  # אותו קובץ שוב: לא נחסם, אבל השורה כבר בלוח
    assert not p["ok"] and p["duplicates"][0]["reason"] == "כבר קיים בלוח"
    assert _commit(client, as_, p)["saved"] == 0
    assert len(client.get("/api/history/calendar/0", headers=as_(SEC)).json()) == len(before)
    assert len(_days(client, as_)) == 3


def test_row_overlapping_with_another_name_updates_the_days(client, as_, clean):
    client.post("/api/calendar", json={"start": "2032-02-22", "type": "holiday", "name": "שם ישן"}, headers=as_(SEC))
    p = _preview(client, as_, [["22/2/2032", "23/2/2032", "חופשה", "שם חדש", ""]])
    assert len(p["ok"]) == 1 and "יקבלו את השם והסוג האלה" in p["ok"][0]["data"]["name"]
    _commit(client, as_, p)
    days = _days(client, as_)
    assert {d["name"] for d in days.values()} == {"שם חדש"} and len(days) == 2


# ---------------- אזהרה: מבחנים שכבר נקבעו בימים שנחסמים ----------------

def test_exams_on_blocked_days_are_listed_and_not_moved(client, as_, db):
    e = (db.query(Event).filter(Event.status == EventStatus.published, Event.type == EventType.internal_exam,
                                Event.date > today())
         .order_by(Event.date).first())
    assert e is not None
    day = e.date
    try:
        p = _preview(client, as_, [[day, "", "חופשה", "יום חירום", ""]])
        exams = p["ok"][0]["data"]["exams"]
        assert e.id in [x["id"] for x in exams]
        mine = next(x for x in exams if x["id"] == e.id)
        assert mine["title"] == e.title and mine["date"] == day.isoformat()
        assert _commit(client, as_, p)["saved"] == 1
        db.expire_all()
        moved = db.get(Event, e.id)
        assert moved.date == day  # בייבוא המבחן לא זז לבד (החלטה 1661)
        assert moved.needs_attention == "האירוע נופל על יום חירום"
    finally:
        client.delete(f"/api/calendar/period?start={day}&end={day}", headers=as_(SEC))
        db.expire_all()
        db.get(Event, e.id).needs_attention = None
        db.commit()


def test_no_exam_warning_on_free_days(client, as_, clean):
    p = _preview(client, as_, [["1/8/2032", "", "חופשה", "קיץ", ""]])
    assert p["ok"][0]["data"]["exams"] == []


# ---------------- הרשאות: כמו עריכת לוח המוסד ----------------

@pytest.mark.parametrize("who", ALL)
def test_only_secretaries_import_the_calendar(client, as_, clean, who):
    h = as_(who)
    expected = 200 if who in EDITORS else 403
    assert _upload(client, h, _xlsx([["4/2/2032", "", "חג", "הרשאות", ""]])).status_code == expected
    assert client.get("/api/imports/templates/calendar.xlsx", headers=h).status_code == expected
