"""ציונים בתוצאות המבחן המקורי (FIX37, #296; החלטה 1070).

רק כשההגדרה results.store_score מופעלת. ציון נשמר רק אחרי שהתוצאות סופיות (עברה / לא עברה),
ולכן כל בדיקה מזינה נוכחות ואת רשימת מי שלא עברה, ורק אחר כך שולחת ציון בתיקון ידני.
"""
import pytest

from app.models import AttendanceResult
from tests.test_attendance import (  # noqa: F401
    COORD, SEC, _entered_exam, by_student, failed_list, results, store_score, upload, xlsx,
)

# כל הבדיקות כאן עם results.store_score מופעל
pytestmark = pytest.mark.usefixtures("store_score")


def _final_row(client, as_, db):
    """מבחן שהתוצאות שלו סופיות. מחזיר (eid, השורה של תלמידה שעברה)."""
    eid, (a, b, c, rest) = _entered_exam(client, as_, db)
    assert failed_list(client, as_(SEC), eid, [b.national_id]).status_code == 200
    return eid, by_student(results(client, as_(SEC), eid))[a.id]


def _patch(client, h, rid, **body):
    return client.patch(f"/api/results/{rid}", headers=h, json=body)


def _hist(client, h, eid):
    return client.get(f"/api/history/event/{eid}", headers=h).json()


@pytest.mark.parametrize("raw", ["NaN", "Infinity", "-Infinity"])
def test_non_finite_score_is_rejected_and_screen_keeps_working(client, as_, db, raw):
    """ציון שאינו מספר סופי לא נשמר, ומסך התוצאות של המבחן ממשיך לעבוד."""
    eid, row = _final_row(client, as_, db)
    h = as_(COORD)
    r = client.patch(f"/api/results/{row['id']}", headers={**h, "Content-Type": "application/json"},
                     content='{"status": "passed", "score": %s}' % raw)
    assert r.status_code == 422, r.text
    db.expire_all()
    assert db.get(AttendanceResult, row["id"]).score is None
    assert client.get(f"/api/events/{eid}/results", headers=h).status_code == 200


def test_negative_score_is_rejected(client, as_, db):
    _, row = _final_row(client, as_, db)
    assert _patch(client, as_(COORD), row["id"], status="passed", score=-500).status_code == 422
    assert _patch(client, as_(COORD), row["id"], status="passed", score=0).status_code == 200


def test_status_only_correction_keeps_the_score(client, as_, db):
    """הלקוח שולח רק סטטוס: הציון הקיים נשמר. ציון null מפורש מוחק אותו."""
    _, row = _final_row(client, as_, db)
    h = as_(COORD)
    assert _patch(client, h, row["id"], status="failed", score=54).json()["score"] == 54
    assert _patch(client, h, row["id"], status="passed").json()["score"] == 54
    assert _patch(client, h, row["id"], status="passed", score=None).json()["score"] is None


def test_absent_still_clears_the_score(client, as_, db):
    _, row = _final_row(client, as_, db)
    h = as_(COORD)
    _patch(client, h, row["id"], status="passed", score=80)
    assert _patch(client, h, row["id"], status="absent").json()["score"] is None


def test_score_change_is_recorded_in_history_with_reason(client, as_, db):
    eid, row = _final_row(client, as_, db)
    h = as_(COORD)
    assert _patch(client, h, row["id"], status="passed", score=90).status_code == 200
    n = len(_hist(client, h, eid))
    assert _patch(client, h, row["id"], status="passed", score=40, reason="טעות הקלדה").status_code == 200
    hist = _hist(client, h, eid)
    assert len(hist) == n + 1
    assert any(e.get("reason") == "טעות הקלדה" for e in hist)
    # אותו ציון שוב – אין שינוי, ואין רשומה
    assert _patch(client, h, row["id"], status="passed", score=40).status_code == 200
    assert len(_hist(client, h, eid)) == n + 1


def test_score_column_in_attendance_file_is_ignored(client, as_, db):
    """הקובץ של המורה הוא רק נוכחות (החלטה 622): עמודת ציון עם "nan" לא מפילה את התצוגה המקדימה."""
    eid, (a, *_r) = _entered_exam(client, as_, db)
    r = upload(client, as_(SEC), eid, xlsx([(a.national_id, a.full_name, "נכחה", "nan")],
                                         ("ת\"ז", "שם", "נוכחות", "ציון")))
    assert r.status_code == 200, r.text
