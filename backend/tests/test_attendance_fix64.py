"""FIX64 (#347, סריקה 7): נוכחות – הזנה וטעינה במקביל, הזזת מבחן אחרי הזנת נוכחות, ת"ז עם תו כיווניות,
ושיוך מהתור לתלמידה ב"נדחה באישור". החלטות 1340–1344."""
import threading
import time as _time
from datetime import datetime, time

from fastapi import HTTPException

from app.clock import today
from app.db import SessionLocal
from app.models import AttStatus, Debt, DebtStatus, Event, ImportRow, User
from app.services import app_settings, jobs
from app.services.attendance import enter_failed, mark_list_pending, mark_postponed, results_for, set_attendance
from app.services.importer import normalize_nid
from app.services.school_calendar import SchoolDays

from tests.test_attendance import COORD, SEC, _entered_exam, _sec_reminders, _user, import_rows, make_exam, students_of


def _all_present(db, eid):
    e = db.get(Event, eid)
    sec = _user(db, SEC)
    for s in students_of(db, eid):
        set_attendance(db, e, s.id, AttStatus.present, sec, "manual")
    mark_list_pending(db, e)
    db.commit()


def _race(first, second):
    """first רץ בסשן A בלי commit; second רץ בסשן B בתהליכון ונחסם; אחרי שנייה A עושה commit.
    מחזיר את החריגה של B (או None)."""
    a = SessionLocal()
    out: dict = {}
    first(a)

    def run():
        b = SessionLocal()
        try:
            second(b)
            b.commit()
        except Exception as ex:  # noqa: BLE001
            out["exc"] = ex
            b.rollback()
        finally:
            b.close()

    t = threading.Thread(target=run)
    t.start()
    _time.sleep(1.5)
    a.commit()
    a.close()
    t.join(20)
    return out.get("exc")


# 1. שתי הזנות במקביל של רשימת מי שלא עברה (לחיצה כפולה / שתי מזכירות) – השנייה מקבלת 400 ולא 500
def test_concurrent_enter_failed_second_gets_400_not_500(db):
    eid = make_exam(db)
    _all_present(db, eid)

    def go(s):
        enter_failed(s, s.get(Event, eid), set(), s.query(User).filter_by(username=SEC).one())

    exc = _race(go, go)
    assert isinstance(exc, HTTPException) and exc.status_code == 400, repr(exc)


# 2. שתי טעינות במקביל של מסך התוצאות (או טעינה + שמירת ייבוא) – בלי הפרת ייחודיות
def test_concurrent_results_view_does_not_crash(db):
    eid = make_exam(db)  # אין עדיין שורות: results_for יוצרת "טרם הוזן" לכל משתתפת

    def go(s):
        results_for(s, s.get(Event, eid))

    exc = _race(go, go)
    assert exc is None, repr(exc)


# 3. הזזת מבחן של היום אחרי שהוזנה לו נוכחות – נחסמת
def test_change_date_blocked_after_attendance_entered(client, as_, db):
    eid = make_exam(db, days_ago=0)
    e = db.get(Event, eid)
    e.postponable, e.max_postpone_days = True, None
    db.commit()
    a = students_of(db, eid)[0]
    rid = by_row(client, as_, eid, a.id)
    r = client.patch(f"/api/results/{rid}", headers=as_(SEC), json={"status": "absent"})
    assert r.status_code == 200, r.text
    assert db.query(Debt).filter_by(event_id=eid, student_id=a.id).filter(
        Debt.status != DebtStatus.cancelled).count() == 1
    new_date = SchoolDays(db).add(today(), 3)
    r = client.post(f"/api/events/{eid}/change-date", headers=as_(COORD),
                    json={"date": new_date.isoformat(), "reason": "בדיקה"})
    db.expire_all()
    moved = db.get(Event, eid)
    assert r.status_code == 400, r.text
    assert "כבר הוזנה נוכחות" in r.text
    assert moved.date == today()


def by_row(client, as_, eid, sid):
    v = client.get(f"/api/events/{eid}/results", headers=as_(SEC)).json()
    return next(x["id"] for x in v["rows"] if x["student_id"] == sid)


# 4. ת"ז עם תו כיווניות בלתי נראה (העתקה מ-Word/Excel בעברית): השרת מזהה כמו הלקוח
def test_failed_list_nid_with_rtl_mark_matches_like_client(client, as_, db):
    eid = make_exam(db)
    _all_present(db, eid)
    a = students_of(db, eid)[0]
    r = client.post(f"/api/events/{eid}/results/failed", headers=as_(SEC),
                    json={"national_ids": ["\u200f" + a.national_id]})
    assert r.status_code == 200, r.text
    assert r.json()["failed"] == 1


# 5. שיוך שורה מהתור לתלמידה ב"נדחה באישור" – 400
def test_resolve_queue_row_to_postponed_student_is_rejected(client, as_, db):
    eid = make_exam(db)
    a = students_of(db, eid)[0]
    p, saved = import_rows(client, as_(SEC), eid, [("999999990", "לא קיימת", "נעדרה")])
    assert saved["queued"] == 1
    mark_postponed(db, db.get(Event, eid), a.id, _user(db, COORD))
    db.commit()
    row = db.query(ImportRow).filter_by(import_id=p["import_id"]).one()
    r = client.patch(f"/api/import-rows/{row.id}", headers=as_(SEC), json={"target_id": a.id})
    db.expire_all()
    row = db.get(ImportRow, row.id)
    # כמו בתיקון ידני (החלטה 207): 400, והשורה נשארת בתור
    assert r.status_code == 400 and row.resolution is None, (r.status_code, row.resolution)
    assert "דחייה מאושרת" in r.json()["message_he"]


def test_normalize_nid_keeps_only_digits():
    assert normalize_nid("\u200f012345678\u200e") == "12345678"
    assert normalize_nid(" 300-000-007 ") == "300000007"
    assert normalize_nid(None) == "" and normalize_nid("\u200f") == ""


# 3ב. תזכורת למזכירות רק על מבחן שפורסם ושכבר התקיים (מצב שנשאר ממבחן שהוזז לפני התיקון)
def test_no_reminder_for_exam_in_the_future(client, as_, db):
    eid, _ = _entered_exam(client, as_, db)
    e = db.get(Event, eid)
    sd = SchoolDays(db)
    due = sd.add(e.list_pending_since, app_settings.get("attendance.list_reminder_school_days", db))
    e.date = sd.add(due, 3)
    db.commit()
    r = jobs.run_job("attendance.unapproved_lists", at=datetime.combine(due, time(7)))
    assert r.status == "ok", r.error
    assert _sec_reminders(client, as_, eid) == []
