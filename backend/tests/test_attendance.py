"""נוכחות ותוצאות של המבחן המקורי (Issue #144: משימות 019, 020, 021, 056; עסקי §6.1.5, §6.2.4; טכנולוגי §4.5).

נקודות הבדיקה (seams): נקודות הקצה של ה-API (ייבוא, מסך, תיקון, אישור, צד התלמידה), אירוע המערכת
AttendanceListApproved, והמשימה המתוזמנת attendance.unapproved_lists (jobs.run_job עם שעון מזויף).
כל בדיקה יוצרת מבחן חדש משלה, כדי לא להיות תלויה בנתוני הדמו.
"""
import io
from datetime import datetime, time, timedelta
from itertools import count

import pytest
from openpyxl import Workbook, load_workbook

from app.clock import today
from app.models import (
    Event, EventStatus, EventType, GroupType, PostponeRequest, PostponeStatus, Student, Subject, User,
)
from app.services import app_settings, bus, jobs
from app.services.groups import build_participants, participant_ids
from app.services.history import record
from app.services.school_calendar import SchoolDays

STUDENT, COORD, KODESH, SEC, SUPER, MGMT, OTHER = "talmida", "miriam", "bracha", "sara", "rivka", "hanhala", "chana"
ALL = (STUDENT, COORD, KODESH, SEC, SUPER, MGMT, OTHER)
_n = count(1)


# ---------------- עזרים ----------------

def _user(db, username) -> User:
    return db.query(User).filter_by(username=username).one()


def make_exam(db, owner=COORD, days_ago=2, status=EventStatus.published, type_=EventType.internal_exam) -> int:
    """מבחן חדש במקצוע של המרכזת, לקבוצת ההתמחות של המקצוע, עם כל הקבוצה כמשתתפות."""
    u = _user(db, owner)
    subj = (db.query(Subject).filter(Subject.coordinator_id == u.id, Subject.specialization_id.isnot(None))
            .order_by(Subject.id).first())
    e = Event(type=type_, title=f"מבחן בדיקה {next(_n)}", subject_id=subj.id, group_type=GroupType.specialization,
              group_id=subj.specialization_id, date=today() - timedelta(days=days_ago), time=time(9),
              owner_id=u.id, typed_by_id=u.id, status=status)
    db.add(e)
    db.flush()
    build_participants(db, e)
    record(db, "event", e.id, "יצירה", actor=u)
    db.commit()
    assert len(participant_ids(e)) >= 4
    return e.id


def students_of(db, eid) -> list[Student]:
    e = db.get(Event, eid)
    return sorted(db.query(Student).filter(Student.id.in_(participant_ids(e))).all(), key=lambda s: s.id)


def outsider(db, eid) -> Student:
    e = db.get(Event, eid)
    return db.query(Student).filter(Student.id.notin_(participant_ids(e))).order_by(Student.id).first()


def xlsx(rows, header=("ת\"ז", "שם", "נוכחות", "תוצאה")) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.append(list(header))
    for r in rows:
        ws.append(list(r))
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def upload(client, h, eid, content):
    return client.post(f"/api/events/{eid}/results/import", headers=h,
                       files={"file": ("results.xlsx", content)})


def import_rows(client, h, eid, rows, header=("ת\"ז", "שם", "נוכחות", "תוצאה")):
    """ייבוא מלא: תצוגה מקדימה ושמירה. מחזיר (תצוגה מקדימה, תוצאת השמירה)."""
    r = upload(client, h, eid, xlsx(rows, header))
    assert r.status_code == 200, r.text
    p = r.json()
    c = client.post(f"/api/imports/{p['import_id']}/commit", headers=h)
    assert c.status_code == 200, c.text
    return p, c.json()


def results(client, h, eid, **params):
    r = client.get(f"/api/events/{eid}/results", headers=h, params=params)
    assert r.status_code == 200, r.text
    return r.json()


def by_student(view) -> dict[int, dict]:
    return {row["student_id"]: row for row in view["rows"]}


@pytest.fixture()
def store_score(db):
    """results.store_score מופעל בבדיקה, ומוחזר בסוף."""
    admin = _user(db, SUPER)
    old = app_settings.get("results.store_score", db)
    app_settings.set_value(db, "results.store_score", True, admin)
    db.commit()
    yield
    app_settings.set_value(db, "results.store_score", old, admin)
    db.commit()


# ================= 019: ייבוא =================

def test_template_has_every_participant_with_name_and_id(client, as_, db):
    eid = make_exam(db)
    r = client.get(f"/api/events/{eid}/results/template.xlsx", headers=as_(COORD))
    assert r.status_code == 200
    ws = load_workbook(io.BytesIO(r.content)).active
    rows = list(ws.iter_rows(values_only=True))
    assert list(rows[0]) == ["ת\"ז", "שם", "נוכחות", "תוצאה"]  # בלי "ציון" כשהציון לא נשמר (⏳ שאלה 11)
    expected = {(s.national_id, s.full_name) for s in students_of(db, eid)}
    assert {(str(a), b) for a, b, *_ in rows[1:]} == expected
    assert all(c in (None, "") for *_, p, res in rows[1:] for c in (p, res))  # ריקה למילוי המורה


def test_template_has_score_column_when_scores_are_stored(client, as_, db, store_score):
    eid = make_exam(db)
    ws = load_workbook(io.BytesIO(client.get(f"/api/events/{eid}/results/template.xlsx", headers=as_(SEC)).content)).active
    assert [c.value for c in ws[1]] == ["ת\"ז", "שם", "נוכחות", "תוצאה", "ציון"]


def test_import_updates_results_and_participant_without_row_is_not_entered(client, as_, db):
    eid = make_exam(db)
    a, b, c, d, *rest = students_of(db, eid)
    p, saved = import_rows(client, as_(SEC), eid, [
        (a.national_id, a.full_name, "נכחה", "עברה"),
        (b.national_id, b.full_name, "נכחה", "לא עברה"),
        (c.national_id, c.full_name, "נעדרה", ""),
        (d.national_id, d.full_name, "נכחה", ""),
    ])
    assert len(p["ok"]) == 4 and saved["saved"] == 4
    rows = by_student(results(client, as_(COORD), eid))
    assert [rows[s.id]["status"] for s in (a, b, c, d)] == ["passed", "failed", "absent", "present"]
    assert [rows[s.id]["status_label"] for s in (a, b, c, d)] == ["עברה", "לא עברה", "נעדרה", "נכחה"]
    assert all(rows[s.id]["status"] == "not_entered" and rows[s.id]["status_label"] == "טרם הוזן" for s in rest)
    assert all(rows[s.id]["source"] == "import" for s in (a, b, c, d))


def test_student_is_identified_by_national_id_only(client, as_, db):
    eid = make_exam(db)
    a, b, *_ = students_of(db, eid)
    import_rows(client, as_(SEC), eid, [(a.national_id.zfill(9), b.full_name, "נעדרה", "")])  # השם של אחרת
    rows = by_student(results(client, as_(SEC), eid))
    assert rows[a.id]["status"] == "absent" and rows[b.id]["status"] == "not_entered"


def test_row_of_non_participant_goes_to_manual_queue(client, as_, db):
    eid = make_exam(db)
    a = students_of(db, eid)[0]
    out = outsider(db, eid)
    p, saved = import_rows(client, as_(COORD), eid, [
        (a.national_id, a.full_name, "נכחה", "עברה"),
        (out.national_id, out.full_name, "נכחה", "עברה"),
        ("999999990", "לא קיימת", "נעדרה", ""),
    ])
    assert [x["reason"] for x in p["unknown"]] == ["התלמידה אינה משתתפת במבחן", "ת\"ז לא קיימת במערכת"]
    assert saved["saved"] == 1 and saved["queued"] == 2
    queue = client.get("/api/imports/queue", headers=as_(SEC)).json()
    mine = [q for q in queue if q["import_id"] == p["import_id"]]
    assert len(mine) == 2 and all(q["kind"] == "attendance" for q in mine)
    assert out.id not in by_student(results(client, as_(SEC), eid))  # לא נוספה למבחן


def test_invalid_rows_are_errors_and_not_saved(client, as_, db):
    eid = make_exam(db)
    a, b, c, *_ = students_of(db, eid)
    p, saved = import_rows(client, as_(SEC), eid, [
        (a.national_id, a.full_name, "", ""),            # ריקה – נשארת "טרם הוזן"
        (b.national_id, b.full_name, "נעדרה", "עברה"),   # סתירה
        (c.national_id, c.full_name, "אולי", ""),        # ערך לא מוכר
    ])
    assert len(p["errors"]) == 3 and saved["saved"] == 0
    rows = by_student(results(client, as_(SEC), eid))
    assert {rows[s.id]["status"] for s in (a, b, c)} == {"not_entered"}


def test_import_does_not_change_approved_postponement_and_warns_in_preview(client, as_, db):
    """ממצא F3: ייבוא לא משנה "נדחה באישור"; השורה מוצגת בתצוגה המקדימה כאזהרה."""
    eid = make_exam(db)
    a, b, *_ = students_of(db, eid)
    e = db.get(Event, eid)
    from app.services.attendance import mark_postponed
    mark_postponed(db, e, a.id, _user(db, COORD))
    db.commit()
    r = upload(client, as_(SEC), eid, xlsx([(a.national_id, a.full_name, "נעדרה", ""),
                                           (b.national_id, b.full_name, "נכחה", "עברה")]))
    p = r.json()
    assert [w["data"]["student_id"] for w in p["warnings"]] == [a.id]
    assert "נדחה באישור" in p["warnings"][0]["reason"]
    assert [x["data"]["student_id"] for x in p["ok"]] == [b.id]
    c = client.post(f"/api/imports/{p['import_id']}/commit", headers=as_(SEC)).json()
    assert c["saved"] == 1
    rows = by_student(results(client, as_(SEC), eid))
    assert rows[a.id]["status"] == "postponed" and rows[b.id]["status"] == "passed"


def test_score_is_ignored_unless_store_score_setting(client, as_, db):
    eid = make_exam(db)
    a = students_of(db, eid)[0]
    import_rows(client, as_(SEC), eid, [(a.national_id, a.full_name, "נכחה", "עברה", "88")],
                header=("ת\"ז", "שם", "נוכחות", "תוצאה", "ציון"))
    assert by_student(results(client, as_(SEC), eid))[a.id]["score"] is None


def test_score_is_stored_when_setting_is_on(client, as_, db, store_score):
    eid = make_exam(db)
    a, b, *_ = students_of(db, eid)
    import_rows(client, as_(SEC), eid, [(a.national_id, a.full_name, "נכחה", "עברה", "88"),
                                        (b.national_id, b.full_name, "נעדרה", "", "70")],
                header=("ת\"ז", "שם", "נוכחות", "תוצאה", "ציון"))
    rows = by_student(results(client, as_(SEC), eid))
    assert rows[a.id]["score"] == 88 and rows[b.id]["score"] is None  # לנעדרת אין ציון


def test_import_marks_list_pending_and_notifies_coordinator(client, as_, db):
    eid = make_exam(db)
    a = students_of(db, eid)[0]
    assert results(client, as_(COORD), eid)["list_status"] == "none"
    import_rows(client, as_(SEC), eid, [(a.national_id, a.full_name, "נעדרה", "")])
    assert results(client, as_(COORD), eid)["list_status"] == "pending"
    items = client.get("/api/me/notifications", headers=as_(COORD)).json()["items"]
    assert any(n["kind"] == "list_pending" and n["link"] == f"/events/{eid}?tab=attendance" for n in items)


def test_cannot_import_before_the_exam_took_place(client, as_, db):
    eid = make_exam(db, days_ago=-3)
    a = students_of(db, eid)[0]
    r = upload(client, as_(SEC), eid, xlsx([(a.national_id, a.full_name, "נכחה", "עברה")]))
    assert r.status_code == 400
    assert r.json()["message_he"] == "המבחן עוד לא התקיים"


@pytest.mark.parametrize("who,expected", [(COORD, 200), (SEC, 200), (SUPER, 200), (OTHER, 403), (KODESH, 403),
                                          (MGMT, 403), (STUDENT, 403)])
def test_import_and_template_permissions(client, as_, db, who, expected):
    eid = make_exam(db)
    a = students_of(db, eid)[0]
    assert client.get(f"/api/events/{eid}/results/template.xlsx", headers=as_(who)).status_code == expected
    r = upload(client, as_(who), eid, xlsx([(a.national_id, f"{who}-{eid}", "נכחה", "עברה")]))
    assert r.status_code == expected, r.text
    # גם דרך נקודת הקצה הכללית של רכיב הייבוא
    import json
    r = client.post("/api/imports/preview", headers=as_(who), data={"kind": "attendance",
                    "context": json.dumps({"event_id": eid})},
                    files={"file": ("r.xlsx", xlsx([(a.national_id, f"g-{who}-{eid}", "נכחה", "")]))})
    assert r.status_code == expected


# ================= 020: מסך נוכחות ותוצאות ותיקון ידני =================

def test_screen_lists_every_participant_and_filters_not_entered(client, as_, db):
    eid = make_exam(db)
    a, b, *rest = students_of(db, eid)
    import_rows(client, as_(SEC), eid, [(a.national_id, a.full_name, "נכחה", "עברה"),
                                        (b.national_id, b.full_name, "נעדרה", "")])
    v = results(client, as_(COORD), eid)
    assert {r["student_id"] for r in v["rows"]} == {s.id for s in students_of(db, eid)}
    assert v["counts"]["passed"] == 1 and v["counts"]["absent"] == 1 and v["counts"]["not_entered"] == len(rest)
    only = results(client, as_(COORD), eid, status="not_entered")
    assert {r["student_id"] for r in only["rows"]} == {s.id for s in rest}
    assert only["counts"] == v["counts"]  # המונים תמיד של כל הרשימה


def test_manual_correction_is_saved_and_recorded_in_history(client, as_, db):
    eid = make_exam(db)
    a = students_of(db, eid)[0]
    row = by_student(results(client, as_(SEC), eid))[a.id]
    r = client.patch(f"/api/results/{row['id']}", headers=as_(COORD), json={"status": "failed", "reason": "טעות הקלדה"})
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "failed" and r.json()["source"] == "manual"
    v = results(client, as_(SEC), eid)
    assert by_student(v)[a.id]["status"] == "failed" and v["list_status"] == "pending"
    hist = client.get(f"/api/history/event/{eid}", headers=as_(COORD)).json()
    items = hist["items"] if isinstance(hist, dict) else hist
    h = [x for x in items if x["action"] == "תיקון נוכחות/תוצאה"]
    assert len(h) == 1 and h[0]["reason"] == "טעות הקלדה"
    assert h[0]["old"]["status"] == "טרם הוזן" and h[0]["new"]["status"] == "לא עברה"


def test_secretary_can_correct_too(client, as_, db):
    eid = make_exam(db)
    a = students_of(db, eid)[0]
    rid = by_student(results(client, as_(SEC), eid))[a.id]["id"]
    assert client.patch(f"/api/results/{rid}", headers=as_(SEC), json={"status": "absent"}).status_code == 200


def test_manual_correction_cannot_set_or_override_postponed(client, as_, db):
    eid = make_exam(db)
    a, b, *_ = students_of(db, eid)
    from app.services.attendance import mark_postponed
    mark_postponed(db, db.get(Event, eid), a.id, _user(db, COORD))
    db.commit()
    rows = by_student(results(client, as_(SEC), eid))
    r = client.patch(f"/api/results/{rows[a.id]['id']}", headers=as_(COORD), json={"status": "absent"})
    assert r.status_code == 400
    r = client.patch(f"/api/results/{rows[b.id]['id']}", headers=as_(COORD), json={"status": "postponed"})
    assert r.status_code == 400


@pytest.mark.parametrize("who,expected", [(COORD, 200), (SEC, 200), (SUPER, 200), (OTHER, 403), (KODESH, 403),
                                          (MGMT, 403), (STUDENT, 403)])
def test_screen_and_correction_permissions(client, as_, db, who, expected):
    """מרכזת רואה רק מבחנים שלה; מזכירות – הכול; הנהלה ותלמידה – לא."""
    eid = make_exam(db)
    rid = by_student(results(client, as_(SEC), eid))[students_of(db, eid)[0].id]["id"]
    assert client.get(f"/api/events/{eid}/results", headers=as_(who)).status_code == expected
    r = client.patch(f"/api/results/{rid}", headers=as_(who), json={"status": "present"})
    assert r.status_code == expected


def test_missing_result_is_404(client, as_):
    assert client.patch("/api/results/999999999", headers=as_(SEC), json={"status": "present"}).status_code == 404


# ================= 021: אישור הרשימה בידי המרכזת =================

def _entered_exam(client, as_, db, owner=COORD):
    """מבחן שיובאו לו: עברה, לא עברה, נעדרה, ושאר המשתתפות "טרם הוזן"."""
    eid = make_exam(db, owner=owner)
    a, b, c, *rest = students_of(db, eid)
    import_rows(client, as_(SEC), eid, [(a.national_id, a.full_name, "נכחה", "עברה"),
                                        (b.national_id, b.full_name, "נכחה", "לא עברה"),
                                        (c.national_id, c.full_name, "נעדרה", "")])
    return eid, (a, b, c, rest)


@pytest.fixture()
def temp_listener():
    added = []

    def _add(event_type, fn):
        bus.subscribe(event_type)(fn)
        added.append((event_type, fn))
    yield _add
    for event_type, fn in added:
        bus._subs[event_type].remove(fn)


def test_approve_shows_counts_saves_approval_and_publishes_event(client, as_, db, temp_listener):
    eid, (a, b, c, rest) = _entered_exam(client, as_, db)
    v = results(client, as_(COORD), eid)
    assert v["can_approve"] is True and v["counts"]["absent"] == 1 and v["counts"]["failed"] == 1
    seen = []
    temp_listener(bus.AttendanceListApproved,
                  lambda s, ev: seen.append((ev.event.id, sorted((r.student_id, r.outcome.value) for r in ev.results),
                                             ev.actor.username)))
    r = client.post(f"/api/events/{eid}/results/approve", headers=as_(COORD))
    assert r.status_code == 200, r.text
    assert r.json() == {"absent": 1, "failed": 1, "not_entered": len(rest)}
    assert len(seen) == 1 and seen[0][0] == eid and seen[0][2] == COORD
    assert (c.id, "absent") in seen[0][1] and (b.id, "failed") in seen[0][1] and len(seen[0][1]) == 3 + len(rest)
    v = results(client, as_(SEC), eid)
    assert v["list_status"] == "approved" and v["approved_by"] == _user(db, COORD).full_name and v["approved_at"]
    assert v["can_approve"] is False
    hist = client.get(f"/api/history/event/{eid}", headers=as_(COORD)).json()
    assert any(h["action"] == "אישור רשימת נעדרות ולא-עברו" for h in hist)


def test_cannot_approve_twice_or_before_anything_entered(client, as_, db):
    eid, _ = _entered_exam(client, as_, db)
    assert client.post(f"/api/events/{eid}/results/approve", headers=as_(COORD)).status_code == 200
    r = client.post(f"/api/events/{eid}/results/approve", headers=as_(COORD))
    assert r.status_code == 400 and r.json()["message_he"] == "הרשימה כבר אושרה"
    empty = make_exam(db)
    r = client.post(f"/api/events/{empty}/results/approve", headers=as_(COORD))
    assert r.status_code == 400


@pytest.mark.parametrize("who,expected", [(COORD, 200), (SEC, 403), (SUPER, 403), (OTHER, 403), (KODESH, 403),
                                          (MGMT, 403), (STUDENT, 403)])
def test_only_subject_coordinator_approves(client, as_, db, who, expected):
    eid, _ = _entered_exam(client, as_, db)
    assert client.post(f"/api/events/{eid}/results/approve", headers=as_(who)).status_code == expected


def test_correction_after_approval_publishes_status_corrected(client, as_, db, temp_listener):
    eid, (a, b, c, rest) = _entered_exam(client, as_, db)
    client.post(f"/api/events/{eid}/results/approve", headers=as_(COORD))
    seen = []
    temp_listener(bus.AttendanceStatusCorrected, lambda s, ev: seen.append((ev.result.student_id, ev.old_status.value,
                                                                           ev.result.outcome.value)))
    rid = by_student(results(client, as_(SEC), eid))[c.id]["id"]
    assert client.patch(f"/api/results/{rid}", headers=as_(SEC), json={"status": "passed"}).status_code == 200
    assert seen == [(c.id, "absent", "passed")]


def test_pending_list_is_in_coordinator_pending_requests_and_digest(client, as_, db):
    eid, _ = _entered_exam(client, as_, db)
    home = client.get("/api/home/coordinator", headers=as_(COORD)).json()
    item = [x for x in home["actions"] if x["type"] == "list" and x["link"] == f"/events/{eid}?tab=attendance"]
    assert len(item) == 1 and "1 נעדרו" in item[0]["subtitle"] and "1 לא עברו" in item[0]["subtitle"]
    from app.services import digest
    titles = [it.title for it in digest.collect(db, _user(db, COORD))]
    assert titles.count(item[0]["title"]) == 1  # פעם אחת: מהספק, ולא שוב מההתראה (החלטה 203)
    assert not [x for x in client.get("/api/home/coordinator", headers=as_(OTHER)).json()["actions"]
                if x["type"] == "list" and x["link"] == f"/events/{eid}?tab=attendance"]
    client.post(f"/api/events/{eid}/results/approve", headers=as_(COORD))
    home = client.get("/api/home/coordinator", headers=as_(COORD)).json()
    assert not [x for x in home["actions"] if x["type"] == "list" and x["link"] == f"/events/{eid}?tab=attendance"]


def _sec_reminders(client, as_, eid):
    return [n for n in client.get("/api/me/notifications", headers=as_(SEC)).json()["items"]
            if n["kind"] == "list_not_approved" and n["link"] == f"/events/{eid}?tab=attendance"]


def test_secretaries_are_reminded_after_three_school_days_once(client, as_, db):
    eid, _ = _entered_exam(client, as_, db)
    since = db.get(Event, eid).list_pending_since
    sd = SchoolDays(db)
    days = app_settings.get("attendance.list_reminder_school_days", db)
    before, due = sd.add(since, days - 1), sd.add(since, days)
    r = jobs.run_job("attendance.unapproved_lists", at=datetime.combine(before, time(7)))
    assert r.status == "ok", r.error
    assert _sec_reminders(client, as_, eid) == []
    r = jobs.run_job("attendance.unapproved_lists", at=datetime.combine(due, time(7)))
    assert r.status == "ok", r.error
    assert len(_sec_reminders(client, as_, eid)) == 1
    r = jobs.run_job("attendance.unapproved_lists", at=datetime.combine(sd.add(due, 1), time(7)))
    assert len(_sec_reminders(client, as_, eid)) == 1  # פעם אחת לרשימה


def test_no_reminder_on_a_non_school_day(client, as_, db):
    eid, _ = _entered_exam(client, as_, db)
    since = db.get(Event, eid).list_pending_since
    sd = SchoolDays(db)
    d = sd.add(since, 5)
    while sd.is_school_day(d):
        d += timedelta(days=1)
    r = jobs.run_job("attendance.unapproved_lists", at=datetime.combine(d, time(7)))
    assert r.status == "ok" and r.result == {"reminded": 0}
    assert _sec_reminders(client, as_, eid) == []


def test_approved_list_gets_no_reminder(client, as_, db):
    eid, _ = _entered_exam(client, as_, db)
    client.post(f"/api/events/{eid}/results/approve", headers=as_(COORD))
    sd = SchoolDays(db)
    jobs.run_job("attendance.unapproved_lists", at=datetime.combine(sd.add(today(), 5), time(7)))
    assert _sec_reminders(client, as_, eid) == []


def test_same_file_for_another_exam_is_not_a_duplicate_but_for_the_same_exam_it_is(client, as_, db):
    """חסימת קובץ שכבר נקלט (החלטה 130) – לפי הקשר: אותו קובץ למבחן אחר מותר (החלטה 206)."""
    e1, e2 = make_exam(db), make_exam(db)
    a = students_of(db, e1)[0]
    content = xlsx([(a.national_id, a.full_name, "נעדרה", "")])
    p1 = upload(client, as_(SEC), e1, content).json()
    assert client.post(f"/api/imports/{p1['import_id']}/commit", headers=as_(SEC)).status_code == 200
    p2 = upload(client, as_(SEC), e2, content).json()
    assert p2["already_imported"] is False
    assert client.post(f"/api/imports/{p2['import_id']}/commit", headers=as_(SEC)).status_code == 200
    p3 = upload(client, as_(SEC), e1, content).json()
    assert p3["already_imported"] is True
    assert client.post(f"/api/imports/{p3['import_id']}/commit", headers=as_(SEC)).status_code == 409


# ================= 056: התלמידה – תוצאות ונוכחות =================

def _username_of(db, student: Student) -> str:
    return db.query(User).filter_by(student_id=student.id).one().username


def _my(client, as_, db, st, eid):
    r = client.get("/api/me/results", headers=as_(_username_of(db, st)))
    assert r.status_code == 200, r.text
    return [x for x in r.json() if x["event_id"] == eid]


def test_student_sees_no_result_before_approval(client, as_, db):
    eid, (a, b, c, rest) = _entered_exam(client, as_, db)
    assert _my(client, as_, db, a, eid) == []
    assert _my(client, as_, db, c, eid) == []


def test_student_sees_passed_failed_absent_after_approval_without_score(client, as_, db, store_score):
    eid = make_exam(db)
    a, b, c, d, *_ = students_of(db, eid)
    import_rows(client, as_(SEC), eid, [(a.national_id, a.full_name, "נכחה", "עברה", "91"),
                                        (b.national_id, b.full_name, "נכחה", "לא עברה", "40"),
                                        (c.national_id, c.full_name, "נעדרה", "", "")],
                header=("ת\"ז", "שם", "נוכחות", "תוצאה", "ציון"))
    assert client.post(f"/api/events/{eid}/results/approve", headers=as_(COORD)).status_code == 200
    got = {s.id: _my(client, as_, db, s, eid) for s in (a, b, c, d)}
    assert [x["result"] for x in got[a.id]] == ["עברה"]
    assert [x["result"] for x in got[b.id]] == ["לא עברה"]
    assert [x["result"] for x in got[c.id]] == ["נעדרה"]
    assert got[d.id] == []  # "טרם הוזן" לא מוצג
    for x in got[a.id] + got[b.id] + got[c.id]:
        assert "score" not in x and "grade" not in x and "91" not in str(x) and "40" not in str(x)


def test_student_sees_only_her_own_results(client, as_, db):
    eid, (a, b, c, rest) = _entered_exam(client, as_, db)
    client.post(f"/api/events/{eid}/results/approve", headers=as_(COORD))
    mine = _my(client, as_, db, a, eid)
    assert len(mine) == 1 and mine[0]["result"] == "עברה"


@pytest.mark.parametrize("who", [COORD, SEC, SUPER, MGMT])
def test_my_results_is_for_students_only(client, as_, who):
    assert client.get("/api/me/results", headers=as_(who)).status_code == 403
