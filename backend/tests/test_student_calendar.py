"""הלוח של התלמידה (S1 #149, משימות 089–093; עסקי §5.2.1–§5.2.2, טכנולוגי §3.2).

- רק אירועים מפורסמים שהיא משתתפת בהם.
- חגים וחופשות, כל מועדי ההשלמה ככלליים, ושיבוצים שלה עם "- השלמה".
- אין שדות פנימיים בתשובה (הערות פנימיות, קבצים, רשימת משתתפות).
- לשוניות לפי השיוכים שלה, ולכל פריט הלשונית שלו ותגית התמחות.
- חלונית הפרטים: שדות לפי הכללים, ובפרויקט תקופת עבודה.
- הרשאות: רק תלמידה, ורק הנתונים שלה.
"""
from datetime import date, datetime, time, timedelta

import pytest

from app.clock import frozen
from app.models import (
    DayType, Debt, DebtReason, Event, EventParticipant, EventStatus, EventType, GroupType, InstitutionDay,
    MakeupRequest, MakeupSlot, MRStatus, SlotStatus, Student, User,
)
from app.services import student_calendar as cal

STUDENT, COORD, KODESH, SEC, SUPER, MGMT = "talmida", "miriam", "bracha", "sara", "rivka", "hanhala"
NOW = datetime(2026, 12, 17, 10, 0)  # שנת הלימודים: 1.9.2026 – 31.8.2027
WIN = (date(2027, 6, 1), date(2027, 6, 30))  # חלון בדיקה בתוך השנה
D1 = date(2027, 6, 14)

ALLOWED_KEYS = {"id", "kind", "type", "type_label", "title", "date", "time", "group", "group_type", "group_id", "tab",
                "specialization", "is_new", "moved", "duration_minutes", "teacher_name", "description", "work_period",
                "pending"}  # pending: השלמה שממתינה לאישור המרכזת – באפור (M4)


def _user(db, username) -> User:
    return db.query(User).filter_by(username=username).one()


def _me(db) -> Student:
    return _user(db, STUDENT).student


@pytest.fixture()
def tx(db):
    """בדיקה שכותבת רק בטרנזקציה שלה – מתבטלת בסוף."""
    yield db
    db.rollback()


def _event(db, st: Student | None = None, *, gt=GroupType.home_class, gid=None, d=D1, status=EventStatus.published,
           type_=EventType.internal_exam, title="מבחן בדיקה S1", join=True, **kw) -> Event:
    if gid is None and gt == GroupType.home_class and st is not None:
        gid = st.home_class_id
    e = Event(type=type_, title=title, group_type=gt, group_id=gid, date=d, time=time(9, 0), status=status,
              owner_id=_user(db, COORD).id, **kw)
    db.add(e)
    db.flush()
    if join and st is not None:
        db.add(EventParticipant(event_id=e.id, student_id=st.id))
        db.flush()
    return e


def _items(db, st=None, win=WIN):
    return cal.board_items(db, st or _me(db), *win)


def _ids(items, kind="event"):
    return {i["id"] for i in items if i["kind"] == kind}


# ---------- 089: מה מופיע בלוח ----------

def test_only_published_events_she_participates_in(tx):
    st = _me(tx)
    other = tx.query(Student).filter(Student.id != st.id).order_by(Student.id).first()
    shown = _event(tx, st, title="מפורסם")
    hidden = [
        _event(tx, st, status=EventStatus.draft, title="טיוטה"),
        _event(tx, st, status=EventStatus.pending_approval, title="ממתין"),
        _event(tx, other, gt=GroupType.home_class, gid=other.home_class_id, title="של אחרת"),
    ]
    cancelled = _event(tx, st, title="יבוטל")
    cancelled.status = EventStatus.cancelled
    excluded = _event(tx, st, title="הוצאה ידנית", join=False)
    tx.add(EventParticipant(event_id=excluded.id, student_id=st.id, manually_excluded=True))
    pending = _event(tx, st, title="ממתינה להוספה", join=False)
    tx.add(EventParticipant(event_id=pending.id, student_id=st.id, pending_add=True))
    tx.flush()
    ids = _ids(_items(tx, st))
    assert shown.id in ids
    for e in [*hidden, cancelled, excluded, pending]:
        assert e.id not in ids, e.title


def test_holidays_and_vacations_appear_in_every_tab(tx):
    taken = {d for (d,) in tx.query(InstitutionDay.date).filter(InstitutionDay.date.between(*WIN))}
    free = [WIN[0] + timedelta(days=i) for i in range(30) if WIN[0] + timedelta(days=i) not in taken][:2]
    tx.add_all([InstitutionDay(date=free[0], type=DayType.holiday, name="חג בדיקה"),
                InstitutionDay(date=free[1], type=DayType.vacation, name="חופשת בדיקה")])
    tx.flush()
    days = {i["title"]: i for i in _items(tx) if i["kind"] == "holiday"}
    assert days["חג בדיקה"]["type_label"] == "חג" and days["חג בדיקה"]["tab"] is None
    assert days["חופשת בדיקה"]["type_label"] == "חופשה"


def _session(db, d=D1, status=SlotStatus.published) -> MakeupSlot:
    s = MakeupSlot(date=d, time=time(14, 0))
    db.add(s)
    db.flush()
    if status != SlotStatus.published:
        s.status = status
        db.flush()
    return s


def _placed(db, st: Student, slot: MakeupSlot, status=MRStatus.placed) -> tuple[Event, MakeupRequest]:
    orig = _event(db, st, d=date(2027, 5, 3), title="אנטומיה")  # המבחן המקורי
    debt = Debt(student_id=st.id, event_id=orig.id, reason=DebtReason.absent)
    db.add(debt)
    db.flush()
    # M4: placed, או awaiting_eligibility = ממתינה לאישור המרכזת עם יום (באפור)
    mr = MakeupRequest(debt_id=debt.id, attempt_no=1, slot_id=slot.id,
                       status=MRStatus.awaiting_eligibility if status == MRStatus.awaiting_eligibility
                       else MRStatus.placed)
    db.add(mr)
    db.flush()
    return orig, mr


def test_all_makeup_sessions_appear_as_general(tx):
    sessions = {st: _session(tx, status=st) for st in SlotStatus}
    ids = _ids(_items(tx), "makeup_general")
    for status, s in sessions.items():
        assert (f"slot-{s.id}" in ids) == (status != SlotStatus.cancelled), status
    general = next(i for i in _items(tx) if i["id"] == f"slot-{sessions[SlotStatus.published].id}")
    assert general["tab"] is None and general["title"].startswith("מועד השלמה")


def test_her_placement_appears_as_her_exam_with_makeup_suffix(tx):
    st = _me(tx)
    slot = _session(tx)
    orig, mr = _placed(tx, st, slot)
    items = _items(tx, st)
    mine = next(i for i in items if i["id"] == f"mk-{mr.id}")
    assert mine["kind"] == "makeup_mine"
    assert mine["title"] == "אנטומיה - השלמה"
    assert mine["date"] == D1.isoformat() and mine["time"] == "14:00"
    assert mine["tab"] == f"home_class-{st.home_class_id}"  # בלשונית של הקבוצה של המבחן המקורי
    # המועד שלה לא מופיע שוב כמועד כללי
    assert f"slot-{slot.id}" not in _ids(items, "makeup_general")


def test_request_not_yet_approved_appears_grey(tx):
    """M4 (הצעה §4): עד שהמרכזת מאשרת, היום שבחרה מוצג אצלה באפור (pending), ולא כמועד כללי."""
    st = _me(tx)
    slot = _session(tx)
    _, mr = _placed(tx, st, slot, status=MRStatus.awaiting_eligibility)
    items = _items(tx, st)
    mine = next(i for i in items if i["id"] == f"mk-{mr.id}")
    assert mine["pending"] is True
    assert f"slot-{slot.id}" not in _ids(items, "makeup_general")
    _, placed = _placed(tx, st, _session(tx))
    assert next(i for i in _items(tx, st) if i["id"] == f"mk-{placed.id}")["pending"] is False


def test_another_students_placement_is_not_hers(tx):
    me = _me(tx)
    other = tx.query(Student).filter(Student.id != me.id).order_by(Student.id).first()
    slot = _session(tx)
    _, mr = _placed(tx, other, slot)
    items = _items(tx, me)
    assert f"mk-{mr.id}" not in _ids(items, "makeup_mine")
    assert f"slot-{slot.id}" in _ids(items, "makeup_general")


# ---------- 091: לשוניות ----------

def test_tabs_follow_her_groups(tx):
    st = _me(tx)
    tabs = cal.board_tabs(st)
    assert tabs[0] == {"key": "all", "label": "הכול"}
    assert tabs[1] == {"key": f"home_class-{st.home_class_id}", "label": st.home_class.name}
    assert {t["key"] for t in tabs[2:]} == {f"specialization-{s.id}" for s in st.specializations}
    assert len(st.specializations) >= 1


def test_each_item_knows_its_tab_and_specialization(tx):
    st = _me(tx)
    sp = st.specializations[0]
    home = _event(tx, st, title="כיתת אם")
    spec = _event(tx, st, gt=GroupType.specialization, gid=sp.id, type_=EventType.activity, title="פעילות התמחות")
    inst = _event(tx, st, gt=GroupType.institution, gid=None, type_=EventType.trip, title="טיול מוסדי")
    by_id = {i["id"]: i for i in _items(tx, st)}
    assert by_id[home.id]["tab"] == f"home_class-{st.home_class_id}" and by_id[home.id]["specialization"] is None
    # פעילות של התמחות מופיעה תחת ההתמחות, ומסומנת בשם ההתמחות
    assert by_id[spec.id]["tab"] == f"specialization-{sp.id}" and by_id[spec.id]["specialization"] == sp.name
    assert by_id[inst.id]["tab"] is None and by_id[inst.id]["group"] == "כל המוסד"


# ---------- 093: שדות החלונית ----------

def test_event_view_shows_optional_fields_only_when_filled(tx):
    st = _me(tx)
    bare = cal.event_view(tx, _event(tx, st), None)
    assert "duration_minutes" not in bare and "teacher_name" not in bare and "description" not in bare
    assert bare["group"] == st.home_class.name and bare["title"] and bare["date"] and bare["time"] == "09:00"
    full = cal.event_view(tx, _event(tx, st, duration_minutes=90, teacher_name="המורה לוי", description="פרקים 1–3",
                                     internal_notes="סוד"), None)
    assert (full["duration_minutes"], full["teacher_name"], full["description"]) == (90, "המורה לוי", "פרקים 1–3")
    assert "סוד" not in str(full)


def test_project_shows_work_period(tx):
    st = _me(tx)
    p = cal.event_view(tx, _event(tx, st, type_=EventType.project, prep_start=date(2027, 6, 1)), None)
    assert p["work_period"] == {"from": "2027-06-01", "to": D1.isoformat()}
    assert p["date"] == D1.isoformat()  # בלוח מופיע רק תאריך ההגשה
    exam = cal.event_view(tx, _event(tx, st, prep_start=date(2027, 6, 1)), None)
    assert "work_period" not in exam


# ---------- דרך ה-API: שדות, טווח ושנה, הרשאות ----------

@pytest.fixture()
def committed(db):
    """אירועים שנשמרים באמת (ה-API עובד בחיבור משלו), ונמחקים בסוף."""
    made: list[Event] = []

    def make(**kw) -> Event:
        e = _event(db, _me(db), **kw)
        db.commit()
        made.append(e)
        return e
    yield make
    for e in made:
        db.delete(e)
    db.commit()


def test_api_has_no_internal_fields(client, as_, committed):
    e = committed(internal_notes="הערה פנימית סודית", teacher_name="המורה כץ", type_=EventType.project,
                  prep_start=date(2027, 6, 1))
    with frozen(NOW):
        board = client.get(f"/api/me/events?start={WIN[0]}&end={WIN[1]}", headers=as_(STUDENT)).json()
        detail = client.get(f"/api/me/events/{e.id}", headers=as_(STUDENT)).json()
    for it in board["items"]:
        assert set(it) <= ALLOWED_KEYS, set(it) - ALLOWED_KEYS
    mine = next(i for i in board["items"] if i["id"] == e.id)
    assert mine["work_period"] == {"from": "2027-06-01", "to": D1.isoformat()}
    assert set(detail) <= ALLOWED_KEYS | {"postpone"}
    for forbidden in ("internal_notes", "files", "participants", "owner_id", "fixed", "blocked_before"):
        assert forbidden not in detail
    assert "הערה פנימית סודית" not in str(board) + str(detail)
    assert detail["teacher_name"] == "המורה כץ" and detail["group"]


def test_api_range_is_limited_to_current_school_year(client, as_, committed):
    inside = committed(d=date(2027, 8, 31), title="סוף שנה")
    outside = committed(d=date(2027, 9, 1), title="שנה הבאה")
    with frozen(NOW):
        r = client.get("/api/me/events?start=2027-08-01&end=2027-12-31", headers=as_(STUDENT)).json()
        whole = client.get("/api/me/events", headers=as_(STUDENT)).json()
    ids = {i["id"] for i in r["items"]}
    assert inside.id in ids and outside.id not in ids
    assert r["year"] == {"start": "2026-09-01", "end": "2027-08-31"}
    assert inside.id in {i["id"] for i in whole["items"]} and outside.id not in {i["id"] for i in whole["items"]}
    assert all("2026-09-01" <= i["date"] <= "2027-08-31" for i in whole["items"])


def test_api_reversed_range_returns_empty_list(client, as_):
    with frozen(NOW):
        r = client.get("/api/me/events?start=2027-08-01&end=2026-09-01", headers=as_(STUDENT))
    assert r.status_code == 200 and r.json()["items"] == []


def test_detail_of_event_she_is_not_in_is_404(client, as_, db, committed):
    e = committed(join=False, title="לא שלה")
    assert client.get(f"/api/me/events/{e.id}", headers=as_(STUDENT)).status_code == 404
    draft = committed(status=EventStatus.draft, title="טיוטה")
    assert client.get(f"/api/me/events/{draft.id}", headers=as_(STUDENT)).status_code == 404


@pytest.mark.parametrize("who", [STUDENT, COORD, KODESH, SEC, SUPER, MGMT])
def test_detail_permissions_by_role(client, as_, committed, who):
    e = committed(title="הרשאות")
    r = client.get(f"/api/me/events/{e.id}", headers=as_(who))
    assert r.status_code == (200 if who == STUDENT else 403), (who, r.text[:200])


def test_board_requires_login(client):
    assert client.get("/api/me/events").status_code == 401
