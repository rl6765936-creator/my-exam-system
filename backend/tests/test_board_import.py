"""E8 (#157): ייבוא לוח המבחנים מ-Google Sheets (080) ודוח ההתנגשויות אחריו (081).

עסקי §5.1.7 · טכנולוגי §8.4, §9 · UML F12. בלי Google API: הגיליון מגיע כ-XLSX או CSV (החלטה 555).
קובץ הדוגמה נבנה מ-`tests/fixtures/make_fixtures.board_sample`, עם תאריכים יחסיים להיום כמו נתוני הדמו.
"""
from __future__ import annotations

import importlib.util
import io
import itertools
import os
from datetime import date, timedelta

import pytest
from openpyxl import Workbook, load_workbook

from app.clock import today
from app.models import (
    Clash, Event, EventSource, EventStatus, EventType, History, ImportRow, Notification, Role, Specialization, User,
)
from app.security import hash_password
from app.services import board_import, bus
from app.services.groups import participant_ids
from app.services.school_calendar import SchoolDays

_spec = importlib.util.spec_from_file_location(
    "make_fixtures", os.path.join(os.path.dirname(__file__), "fixtures", "make_fixtures.py"))
assert _spec and _spec.loader
fx = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(fx)

STUDENT, COORD, KODESH, SEC, SUPER, MGMT = "talmida", "miriam", "bracha", "sara", "rivka", "leah"
ALL = (STUDENT, COORD, KODESH, SEC, SUPER, MGMT)
HEADER = fx.BOARD_HEADER
_uniq = itertools.count(1)


# ---------------- עזרים ----------------

def _day(db, n: int) -> date:
    """n ימי לימודים מהיום. כל בדיקה ביום משלה, כדי שבדיקות לא ייראו כפולות זו של זו."""
    return SchoolDays(db).add(today(), n)


def _saturday_after(d: date) -> date:
    d += timedelta(days=1)
    while d.weekday() != 5:
        d += timedelta(days=1)
    return d


def _xlsx(rows) -> bytes:
    wb = Workbook()
    ws = wb.active
    for r in rows:
        ws.append(r)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _csv(rows, date_fmt=None) -> bytes:
    """ייצוא CSV כמו של Google Sheets (UTF-8, כאן עם BOM כמו אחרי פתיחה ב-Excel)."""
    import csv
    buf = io.StringIO()
    w = csv.writer(buf)
    for r in rows:
        w.writerow(["" if v is None else (v.strftime(date_fmt) if date_fmt and isinstance(v, date) else v) for v in r])
    return ("﻿" + buf.getvalue()).encode("utf-8")


def _upload(client, h, rows, *, name="board.xlsx", content=None):
    content = content if content is not None else _xlsx(rows)
    return client.post("/api/imports/preview", headers=h, data={"kind": "board", "context": "{}"},
                       files={"file": (name, content)})


def _preview(client, as_, rows, **kw) -> dict:
    r = _upload(client, as_(SEC), rows, **kw)
    assert r.status_code == 200, r.text
    return r.json()


def _commit(client, as_, p) -> dict:
    r = client.post(f"/api/imports/{p['import_id']}/commit", headers=as_(SEC))
    assert r.status_code == 200, r.text
    return r.json()


def _user(db, username) -> User:
    return db.query(User).filter_by(username=username).one()


def _teacher() -> str:
    return f"מורה E8-{next(_uniq)}"  # תוכן שונה = file_hash שונה בין הבדיקות


def _imported(db, title, d) -> Event:
    db.expire_all()
    return db.query(Event).filter(Event.title == title, Event.date == d, Event.source == EventSource.import_).one()


# ---------------- 080: תצוגה מקדימה ----------------

def test_preview_sorts_rows_into_ok_unknown_duplicates_and_errors(client, as_, db):
    d = _day(db, 21)
    t = _teacher()
    rows = [HEADER,
            ["מבחן פנימי", "תכנות", "מחשבים", d.isoformat(), "09:00", t, 2],               # תקינה
            ["מבחן פנימי", "תכנות", "מחשבים", d.isoformat(), "11:00", t, 2],               # כפולה בקובץ
            ["מבחן פנימי", "תכנות", "קבוצה שלא קיימת", d.isoformat(), "09:00", t, 2],      # לא זוהתה
            ["ישיבת צוות", "משהו", "מחשבים", d.isoformat(), "09:00", t, 0],                # סוג לא מוכר
            ["מבחן פנימי", "מבני נתונים", "מחשבים", "לא תאריך", "09:00", t, 0],            # תאריך לא תקין
            ["מבחן פנימי", "מבני נתונים", "מחשבים", _saturday_after(d).isoformat(), "09:00", t, 0],  # לא יום לימודים
            ["פעילות", "יום כיף", "מחשבים", (today() + timedelta(days=800)).isoformat(), "09:00", t, 0],  # שנה אחרת
            ["מבחן פנימי", "לקויות למידה", "מחשבים", d.isoformat(), "09:00", t, 0],        # המקצוע של מרים, ההתמחות לא שלה
            ["מבחן פנימי", "עיצוב גרפי", "גרפיקה", d.isoformat(), "9:5", t, -1]]          # ימים חסומים שליליים
    before = db.query(Event).count()
    p = _preview(client, as_, rows)
    assert len(p["ok"]) == 1, p
    assert len(p["duplicates"]) == 1 and len(p["unknown"]) == 1
    assert len(p["errors"]) == 6, p["errors"]
    ok = p["ok"][0]["data"]
    assert ok["owner_id"] == _user(db, "chana").id and ok["owner"] == "חנה וולף"
    assert ok["fixed"] is False and ok["source"] == "import"
    reasons = " | ".join(e["reason"] for e in p["errors"])
    for frag in ("סוג אירוע לא מוכר", "תאריך לא תקין", "אינו יום לימודים", "שנת הלימודים", "אינה באחריות",
                 "שלילי"):
        assert frag in reasons, reasons
    assert p["unknown"][0]["reason"] == "הקבוצה לא זוהתה"
    db.expire_all()
    assert db.query(Event).count() == before  # תצוגה מקדימה לא כותבת אירועים


def test_template_has_all_board_columns(client, as_):
    r = client.get("/api/imports/templates/board.xlsx", headers=as_(SEC))
    assert r.status_code == 200
    ws = load_workbook(io.BytesIO(r.content)).active
    assert [c.value for c in ws[1]] == [*HEADER, "משך משוער"]


# ---------------- R1 (#201): עמודת רשות "משך משוער" בשעות ----------------

def _with_duration(db, n, cell):
    rows = list(load_workbook(io.BytesIO(_xlsx(fx.board_sample(_day(db, n), _teacher())))).active.values)
    return [[*rows[0], "משך משוער"], [*rows[1], cell]]


@pytest.mark.parametrize("n,cell,minutes", [(38, "1.5", 90), (39, 2, 120), (40, None, None)])
def test_optional_duration_is_saved(client, as_, db, n, cell, minutes):
    p = _preview(client, as_, _with_duration(db, n, cell))
    assert len(p["ok"]) == 1, p
    assert _commit(client, as_, p)["saved"] == 1
    db.expire_all()
    ev = db.query(Event).filter(Event.source == EventSource.import_).order_by(Event.id.desc()).first()
    assert ev.duration_minutes == minutes


@pytest.mark.parametrize("cell", ["שעתיים", "-1", "0", "nan", "1e99"])
def test_invalid_duration_is_an_error_row(client, as_, db, cell):
    p = _preview(client, as_, _with_duration(db, 41, cell))
    assert not p["ok"] and "משך משוער" in str(p["errors"])


# ---------------- 080: שמירה – מקור "ייבוא", שיוך למרכזת, "גמיש" ----------------

def test_commit_sample_file_creates_import_events_assigned_by_subject_or_specialization(client, as_, db):
    d = _day(db, 24)
    p = _preview(client, as_, fx.board_sample(d, _teacher()))
    assert len(p["ok"]) == 4, p
    out = _commit(client, as_, p)
    assert out["saved"] == 4 and out["queued"] == 0
    sara = _user(db, SEC)
    expected = {  # כותרת -> (בעלת האירוע, קבוע?)
        "מבני נתונים": ("chana", False),      # לפי המקצוע
        "דקדוק אנגלי": ("esther", True),      # מבחן חיצוני: קבוע
        "סדנת גן": ("dvora", False),          # לא מקצוע: לפי ההתמחות
        "טיול שנתי": ("bracha", False),       # כיתת אם: אחראית הקודש
    }
    for title, (owner, fixed) in expected.items():
        e = _imported(db, title, d)
        assert e.source == EventSource.import_
        assert e.status == EventStatus.published
        assert e.owner_id == _user(db, owner).id, title
        assert e.typed_by_id == sara.id  # המזכירה שייבאה
        assert e.fixed is fixed, title
        assert participant_ids(e), title
        actions = {h.action for h in db.query(History).filter_by(entity_type="event", entity_id=e.id)}
        assert {"ייבוא מהלוח", "פרסום"} <= actions
    assert _imported(db, "מבני נתונים", d).blocked_before == 1
    assert _imported(db, "דקדוק אנגלי", d).time.strftime("%H:%M") == "09:00"

    # אותן שורות בקובץ אחר: האירועים כבר בלוח – כפולות, לא נוצרים שוב
    p2 = _preview(client, as_, fx.board_sample(d, _teacher()))
    assert len(p2["ok"]) == 0 and len(p2["duplicates"]) == 4
    assert all(x["reason"] == "האירוע כבר קיים בלוח" for x in p2["duplicates"])


def test_imported_events_send_no_student_notifications(client, as_, db):
    d = _day(db, 27)
    last = db.query(Notification.id).order_by(Notification.id.desc()).limit(1).scalar() or 0
    p = _preview(client, as_, [HEADER, ["מבחן פנימי", "תכנות", "מחשבים", d.isoformat(), "09:00", _teacher(), 0],
                                       ["הגשה", "פרויקט גמר", "מחשבים", d.isoformat(), "13:00", _teacher(), None]])
    _commit(client, as_, p)
    events = [_imported(db, "תכנות", d), _imported(db, "פרויקט גמר", d)]
    pids = set().union(*(participant_ids(e) for e in events))
    assert pids
    student_users = [u.id for u in db.query(User).filter(User.student_id.in_(pids))]
    new = db.query(Notification).filter(Notification.id > last)
    assert new.filter(Notification.kind == "event_new").count() == 0
    assert new.filter((Notification.student_id.in_(pids)) | (Notification.user_id.in_(student_users))).count() == 0


def test_csv_export_with_day_first_dates(client, as_, db):
    d = _day(db, 29)
    rows = [HEADER, ["פעילות", "הרצאת אורח", "חינוך מיוחד", d, "8:30", _teacher(), None]]
    p = _preview(client, as_, rows, name="לוח מבחנים - גיליון1.csv", content=_csv(rows, "%d/%m/%Y"))
    assert len(p["ok"]) == 1, p
    _commit(client, as_, p)
    e = _imported(db, "הרצאת אורח", d)
    assert e.owner_id == _user(db, "miriam").id and e.time.strftime("%H:%M") == "08:30"


def test_file_that_is_not_csv_or_xlsx_is_rejected(client, as_):
    r = _upload(client, as_(SEC), None, name="board.csv", content=b"\x00\x01\x02binary")
    assert r.status_code == 415
    r = _upload(client, as_(SEC), None, name="board.pdf", content=b"%PDF-1.4")
    assert r.status_code == 415


def test_csv_only_for_board(client, as_):
    r = client.post("/api/imports/preview", headers=as_(SEC), data={"kind": "students", "context": "{}"},
                    files={"file": ("s.csv", "ת\"ז,שם\n1,א\n".encode())})
    assert r.status_code == 415


# ---------------- 080: שורה שלא זוהתה – טיפול ידני ----------------

@pytest.fixture()
def shared_spec(db):
    """התמחות עם שתי מרכזות (שיוך לא חד-משמעי) והתמחות בלי מרכזת."""
    n = next(_uniq)
    two = Specialization(name=f"E8 משותפת {n}")
    none_ = Specialization(name=f"E8 בלי מרכזת {n}")
    db.add_all([two, none_])
    db.flush()
    coords = []
    for i in range(2):
        u = User(username=f"e8coord{n}_{i}", full_name=f"מרכזת E8 {n}-{i}", password_hash=hash_password("x" * 12),
                 roles=[Role.coordinator.value], perms=[])
        u.specializations = [two]
        db.add(u)
        coords.append(u)
    db.commit()
    return two, none_, coords


def test_unmatched_row_goes_to_queue_and_secretary_assigns_coordinator(client, as_, db, shared_spec):
    two, none_, (c1, c2) = shared_spec
    d = _day(db, 33)
    p = _preview(client, as_, [HEADER, ["פעילות", "מפגש פתיחה", two.name, d.isoformat(), "10:00", _teacher(), None],
                                       ["פעילות", "מפגש סיום", none_.name, d.isoformat(), "10:00", _teacher(), None]])
    reasons = sorted(u["reason"] for u in p["unknown"])
    assert len(reasons) == 2 and "כמה מרכזות" in reasons[1] + reasons[0] and any("לא נמצאה מרכזת" in r for r in reasons)
    out = _commit(client, as_, p)
    assert out["queued"] == 2 and out["saved"] == 0
    rid = next(u["id"] for u in p["unknown"] if "כמה מרכזות" in u["reason"])
    q = client.get("/api/imports/queue", headers=as_(SEC)).json()
    assert rid in {r["id"] for r in q}
    # שיוך למי שאינה מרכזת – 400; שיוך למרכזת שהקבוצה לא באחריותה – 400
    assert client.patch(f"/api/import-rows/{rid}", headers=as_(SEC), json={"target_id": _user(db, SEC).id}).status_code == 400
    assert client.patch(f"/api/import-rows/{rid}", headers=as_(SEC), json={"target_id": _user(db, "chana").id}).status_code == 400
    # FIX57 (#325): שיוך למרכזת לא פעילה – 400
    c2.active = False
    db.commit()
    assert client.patch(f"/api/import-rows/{rid}", headers=as_(SEC), json={"target_id": c2.id}).status_code == 400
    c2.active = True
    db.commit()
    r = client.patch(f"/api/import-rows/{rid}", headers=as_(SEC), json={"target_id": c2.id})
    assert r.status_code == 200, r.text
    e = _imported(db, "מפגש פתיחה", d)
    assert e.owner_id == c2.id and e.typed_by_id == _user(db, SEC).id and e.status == EventStatus.published
    assert db.get(ImportRow, rid).resolution == "assigned"


# ---------------- 081: דוח התנגשויות והודעה לכל מרכזת ----------------

def test_clash_report_after_import_and_each_coordinator_notified(client, as_, db):
    d = _day(db, 31)
    # מבחן לכיתת אם (ברכה) ומבחן להתמחות מחשבים (חנה) באותו יום: יש תלמידות משותפות
    rows = [HEADER, ["מבחן פנימי", "תנ\"ך", "שנה א' – כיתה 1", d.isoformat(), "09:00", _teacher(), 0],
                    ["מבחן פנימי", "תכנות", "מחשבים", d.isoformat(), "11:00", _teacher(), 0]]
    p = _preview(client, as_, rows)
    assert len(p["ok"]) == 2, p
    out = _commit(client, as_, p)  # התנגשויות לא חוסמות את הייבוא
    assert out["saved"] == 2
    iid = p["import_id"]
    tanach, prog = _imported(db, "תנ\"ך", d), _imported(db, "תכנות", d)
    pair = {tanach.id, prog.id}
    assert any({x["event_id"], x["other_id"]} == pair for x in out["report"]), out["report"]

    clashes = db.query(Clash).filter(Clash.import_id == iid).all()
    assert clashes and all(c.source == "import" and not c.resolved for c in clashes)
    assert len({frozenset((c.event_id, c.existing_event_id)) for c in clashes}) == len(clashes)  # בלי כפילות זוגות

    rep = client.get(f"/api/imports/{iid}/clash-report", headers=as_(SEC))
    assert rep.status_code == 200, rep.text
    rep = rep.json()
    assert rep["total"] == len(clashes) and rep["unresolved"] == len(clashes)
    item = next(x for x in rep["items"] if {x["event_id"], x["other_id"]} == pair)
    assert item["subkind"] == "same_day" and item["students"] > 0 and item["resolved"] is False
    assert {item["owner"], item["other_owner"]} == {"ברכה שרייבר", "חנה וולף"}

    # כל מרכזת מקבלת הודעה אחת (בסיכום היומי) על ההתנגשויות שלה בלבד
    involved = set()
    for c in clashes:
        involved |= {c.event.owner_id, c.existing_event.owner_id}
    notes = db.query(Notification).filter(Notification.group_key == f"import-clashes-{iid}").all()
    assert {n.user_id for n in notes} == involved
    assert {_user(db, "bracha").id, _user(db, "chana").id} <= involved
    for n in notes:
        assert n.kind == "import_clash" and n.delivery.value == "digest" and n.link == "/import-clashes"
    # המזכירה שייבאה מקבלת קישור לדוח
    sec_note = db.query(Notification).filter_by(user_id=_user(db, SEC).id, kind="import_clash_report", ref_id=iid).one()
    assert (str(len(clashes)) in sec_note.title) or (len(clashes) == 1 and "התנגשות אחת" in sec_note.title)

    # המסך המרכז (F12): מזכירות רואות הכול; מרכזת רואה רק את שלה
    allc = client.get("/api/import-clashes", headers=as_(SEC)).json()
    assert {c.id for c in clashes} <= {x["id"] for x in allc["items"]}
    mine = client.get("/api/import-clashes", headers=as_("chana")).json()["items"]
    chana = _user(db, "chana").id
    assert mine and all(chana in (x["owner_id"], x["other_owner_id"]) for x in mine)
    miriam = client.get("/api/import-clashes", headers=as_(COORD)).json()["items"]
    mid = _user(db, COORD).id
    assert all(mid in (x["owner_id"], x["other_owner_id"]) for x in miriam)

    # "השאר כך": הדגל יורד, והשורה יוצאת מהרשימה של הלא מטופלות
    cid = item["id"]
    assert client.post(f"/api/clashes/{cid}/keep", headers=as_("chana")).status_code == 200
    after = client.get("/api/import-clashes", headers=as_(SEC)).json()["items"]
    assert cid not in {x["id"] for x in after}
    rep2 = client.get(f"/api/imports/{iid}/clash-report", headers=as_(SEC)).json()
    assert next(x for x in rep2["items"] if x["id"] == cid)["resolved"] is True


def test_moved_or_cancelled_event_resolves_its_clashes(db):
    assert board_import.on_event_moved in bus.listeners(bus.EventDateChanged)
    assert board_import.on_event_cancelled in bus.listeners(bus.EventCancelled)
    e1, e2 = db.query(Event).filter(Event.status == EventStatus.published,
                                    Event.type == EventType.internal_exam).order_by(Event.id).limit(2).all()
    c = Clash(event_id=e1.id, existing_event_id=e2.id, kind="clash", subkind="same_day", student_ids=[],
              source="import")
    c2 = Clash(event_id=e2.id, existing_event_id=e1.id, kind="clash", subkind="same_day", student_ids=[],
               source="import")
    db.add_all([c, c2])
    db.flush()
    board_import.on_event_moved(db, bus.EventDateChanged(event=e2, old_date=e2.date, new_date=e2.date))
    assert c.resolved and c2.resolved
    c.resolved = c2.resolved = False
    board_import.on_event_cancelled(db, bus.EventCancelled(event=e1, reason="בדיקה"))
    assert c.resolved and c2.resolved
    db.rollback()


# ---------------- הרשאות לכל תפקיד ----------------

@pytest.mark.parametrize("who", ALL + ("esther", "chana"))
def test_board_import_only_secretaries(client, as_, db, who):
    d = _day(db, 35)
    rows = [HEADER, ["פעילות", f"בדיקת הרשאות {who}", "מחשבים", d.isoformat(), "09:00", _teacher(), None]]
    r = _upload(client, as_(who), rows)
    allowed = who in (SEC, SUPER, "esther")  # אסתר: מרכזת וגם מזכירה
    assert r.status_code == (200 if allowed else 403), r.text


@pytest.mark.parametrize("who", ALL)
def test_clash_report_permissions(client, as_, db, who):
    d = _day(db, 36)
    p = _preview(client, as_, [HEADER, ["פעילות", "בדיקת דוח", "גרפיקה", d.isoformat(), "09:00", _teacher(), None]])
    r = client.get(f"/api/imports/{p['import_id']}/clash-report", headers=as_(who))
    assert r.status_code == (200 if who in (SEC, SUPER) else 403)


def test_clash_report_of_other_kind_is_404(client, as_, db):
    from app.models import ImportJob
    other = db.query(ImportJob).filter(ImportJob.kind != "board").first()
    if other is None:
        pytest.skip("אין ייבוא מסוג אחר")
    assert client.get(f"/api/imports/{other.id}/clash-report", headers=as_(SEC)).status_code == 404
    assert client.get("/api/imports/999999/clash-report", headers=as_(SEC)).status_code == 404


def test_commit_only_by_uploader(client, as_, db):
    d = _day(db, 37)
    p = _preview(client, as_, [HEADER, ["פעילות", "בדיקת שמירה", "גרפיקה", d.isoformat(), "09:00", _teacher(), None]])
    assert client.post(f"/api/imports/{p['import_id']}/commit", headers=as_(SUPER)).status_code == 403


# ---------------- FIX25: אותו לוח בשני קבצים ----------------

def _count(db, title, d) -> int:
    db.expire_all()
    return db.query(Event).filter(Event.title == title, Event.date == d, Event.source == EventSource.import_,
                                  Event.status.notin_(board_import.INACTIVE)).count()


def test_two_previews_of_same_board_do_not_duplicate_events(client, as_, db):
    """שתי תצוגות מקדימות של אותו לוח (קובץ שונה, hash שונה). שומרים את הראשונה ואז את השנייה:
    בשנייה כל השורות כבר בלוח – נספרות ככפולות, ולא נוצרות שוב."""
    d = _day(db, 51)
    p1 = _preview(client, as_, fx.board_sample(d, _teacher()))
    p2 = _preview(client, as_, fx.board_sample(d, _teacher()))  # תוקן שם מורה בגיליון
    assert len(p1["ok"]) == 4 and len(p2["ok"]) == 4, (p1["errors"], p1["duplicates"], p1["unknown"])
    assert _commit(client, as_, p1)["saved"] == 4
    r = _commit(client, as_, p2)
    assert r["saved"] == 0 and r["duplicates"] == 4, r
    assert _count(db, "מבני נתונים", d) == 1
    db.expire_all()
    rows = db.query(ImportRow).filter(ImportRow.import_id == p2["import_id"]).all()
    assert rows and all(x.status == "duplicate" and x.error == board_import.ALREADY_ON_BOARD for x in rows)


def test_concurrent_saves_of_same_board_do_not_duplicate(as_, db, monkeypatch):
    """שתי שמירות בו-זמנית של אותו לוח משני קבצים: הנעילה לפי מפתח האירוע מונעת כפילות."""
    import threading
    import time as _t

    from fastapi.testclient import TestClient

    from app.main import app

    real = board_import.record_clashes

    def slow(*a, **kw):  # הטרנזקציה נשארת פתוחה אחרי יצירת האירועים, כדי לפתוח חלון למרוץ
        out = real(*a, **kw)
        _t.sleep(1)
        return out
    monkeypatch.setattr(board_import, "record_clashes", slow)
    d = _day(db, 53)
    p1 = _preview(TestClient(app), as_, fx.board_sample(d, _teacher()))
    p2 = _preview(TestClient(app), as_, fx.board_sample(d, _teacher()))
    out: dict = {}

    def go(p):
        out[p["import_id"]] = TestClient(app).post(f"/api/imports/{p['import_id']}/commit", headers=as_(SEC))
    ths = [threading.Thread(target=go, args=(p,)) for p in (p1, p2)]
    for t in ths:
        t.start()
    for t in ths:
        t.join()
    assert all(r.status_code == 200 for r in out.values()), [r.text for r in out.values()]
    assert sorted(r.json()["saved"] for r in out.values()) == [0, 4]
    assert _count(db, "מבני נתונים", d) == 1
