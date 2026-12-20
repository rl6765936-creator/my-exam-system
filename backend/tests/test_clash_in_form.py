"""Issue #150 (E3): בדיקת התנגשויות ביצירה – חיבור לטופס, מועדים חלופיים, לוח עומס צבוע ומועד לא סופי.

עסקי §5.1.1, §5.1.2, §8.1 · טכנולוגי §2.3, §5.2, §5.3, §10.2 · UML §7.1, §12 (BR-02, BR-03, BR-07, BR-20).

שני סוגי בדיקות:
- מנוע וסרוויס – בטרנזקציה שמתבטלת בסוף, עם תלמידות ואירועים משלה (הכלים של test_clash_engine).
- API – מול נתוני הדמו, בתאריכים שאין בהם אירועי דמו (מרץ–יוני 2027), וכל אירוע שנוצר בבדיקה נמחק בסופה.
"""
from datetime import date, time, timedelta

import pytest
from sqlalchemy import func, text

from app.models import (
    Event, EventStatus, EventType, GroupType, Notification, Specialization, Student, Subject,
)
from app.services import app_settings, clash, create_flow
from app.services import events as svc
from app.services.clash import ProposedEvent
from app.services.groups import build_participants, group_students, participant_ids
from app.services.school_calendar import SchoolDays
from tests.test_clash_engine import _event, _ids, _quiet_sunday, _spec, _students, _user


@pytest.fixture()
def tx(db):
    """סשן שכל מה שנכתב בו מתבטל בסוף הבדיקה."""
    yield db
    db.rollback()


@pytest.fixture()
def sun(tx):
    return _quiet_sunday(SchoolDays(tx))


# ======================================================================
# מנוע: מועדים חלופיים (טכנולוגי §5.3)
# ======================================================================


def _school_days_around(sd: SchoolDays, d: date, n: int) -> list[date]:
    """n ימי לימודים אחרי d (לא כולל d)."""
    return [sd.add(d, k) for k in range(1, n + 1)]


def test_alternatives_sorted_by_load_then_distance_over_whole_window(tx, sun):
    """§5.3: סורקים את כל החלון, מסננים התנגשויות, ממיינים לפי עומס ואז לפי מרחק, ומחזירים 3."""
    sd = SchoolDays(tx)
    sp = _spec(tx)
    st = _students(tx, 4, specs=(sp,))
    _event(tx, sun, group=sp)  # מבחן ביום המבוקש – התנגשות
    near = [sd.add(sun, k) for k in (-2, -1, 1, 2)]
    for d in near:  # הימים הקרובים עמוסים (טיול – עומס, לא התנגשות)
        _event(tx, d, typ=EventType.trip, group=sp)
    alts = clash.alternatives(tx, target=sun, student_ids=_ids(st), event_type=EventType.internal_exam,
                              window=4, count=3)
    got = [date.fromisoformat(a["date"]) for a in alts]
    # הפנויים (±3, ±4) קודמים לעמוסים, ובתוכם הקרוב קודם
    assert got[:2] == sorted([sd.add(sun, 3), sd.add(sun, -3)], key=lambda d: (abs((d - sun).days), d))
    assert got[2] in (sd.add(sun, 4), sd.add(sun, -4))
    assert all(a["load"] == 0 and a["level"] == 0 for a in alts)


def test_alternatives_include_loaded_days_when_no_free_day(tx, sun):
    sd = SchoolDays(tx)
    sp = _spec(tx)
    st = _students(tx, 2, specs=(sp,))
    _event(tx, sun, group=sp)
    _event(tx, sd.add(sun, 1), typ=EventType.trip, group=sp)
    _event(tx, sd.add(sun, -1), typ=EventType.trip, group=sp)
    _event(tx, sd.add(sun, -1), typ=EventType.activity, group=sp)
    alts = clash.alternatives(tx, target=sun, student_ids=_ids(st), event_type=EventType.internal_exam,
                              window=1, count=3)
    # שני הימים בחלון עמוסים: הקל קודם
    assert [a["date"] for a in alts] == [sd.add(sun, 1).isoformat(), sd.add(sun, -1).isoformat()]
    assert alts[0]["load"] < alts[1]["load"]


def test_alternatives_skip_clash_and_blocked_days(tx, sun):
    sd = SchoolDays(tx)
    sp = _spec(tx)
    st = _students(tx, 2, specs=(sp,))
    _event(tx, sun, group=sp, before=1, after=1)  # חוסם יום לפני ויום אחרי
    alts = clash.alternatives(tx, target=sun, student_ids=_ids(st), event_type=EventType.internal_exam,
                              window=3, count=3)
    got = {date.fromisoformat(a["date"]) for a in alts}
    assert not got & {sun, sd.add(sun, -1), sd.add(sun, 1)}
    assert len(got) == 3


def test_no_alternative_in_window_returns_empty(tx, sun):
    """אין תאריך פנוי בטווח – רשימה ריקה (והתצוגה אומרת "אין תאריך פנוי בטווח")."""
    sd = SchoolDays(tx)
    sp = _spec(tx)
    st = _students(tx, 2, specs=(sp,))
    for d in (sd.add(sun, -1), sun, sd.add(sun, 1)):
        _event(tx, d, group=sp)
    assert clash.alternatives(tx, target=sun, student_ids=_ids(st), event_type=EventType.internal_exam,
                              window=1, count=3) == []


def test_alternatives_count_and_window_come_from_settings(tx, sun, monkeypatch):
    sd = SchoolDays(tx)
    sp = _spec(tx)
    st = _students(tx, 2, specs=(sp,))
    _event(tx, sun, group=sp)
    real = app_settings.get
    values = {"alternatives.count": 2, "alternatives.window_school_days": 1}
    monkeypatch.setattr(app_settings, "get", lambda k, db=None: values.get(k, real(k, db)))
    alts = clash.alternatives(tx, target=sun, student_ids=_ids(st), event_type=EventType.internal_exam)
    assert {a["date"] for a in alts} == {sd.add(sun, 1).isoformat(), sd.add(sun, -1).isoformat()}


def test_alternatives_allowed_filter_is_reusable(tx, sun):
    """אותה פונקציה משמשת שינוי תאריך: allowed מסנן (למשל "לא מותר להקדים")."""
    sp = _spec(tx)
    st = _students(tx, 2, specs=(sp,))
    _event(tx, sun, group=sp)
    alts = clash.alternatives(tx, target=sun, student_ids=_ids(st), event_type=EventType.internal_exam,
                              window=5, count=3, allowed=lambda d: d > sun)
    assert alts and all(date.fromisoformat(a["date"]) > sun for a in alts)


# ======================================================================
# מנוע: לוח עומס צבוע (טכנולוגי §5.2 "לוח עומס צבוע")
# ======================================================================

def test_load_map_scores_events_and_expected_kind(tx, sun):
    sd = SchoolDays(tx)
    sp = _spec(tx)
    st = _students(tx, 2, specs=(sp,))
    _event(tx, sun, group=sp, after=1)  # מבחן: 2 נקודות לכל תלמידה, וחוסם את היום שאחריו
    _event(tx, sd.add(sun, 3), typ=EventType.trip, group=sp)
    start, end = sun - timedelta(days=1), sd.add(sun, 4)
    days = {d["date"]: d for d in create_flow.load_map(
        tx, start, end, _ids(st), event_type=EventType.internal_exam)}
    assert days[sun.isoformat()]["score"] == 4 and days[sun.isoformat()]["events"] == 1
    assert days[sun.isoformat()]["expected"] == "clash"  # עוד מבחן באותו יום
    assert days[sd.add(sun, 1).isoformat()]["expected"] == "clash"  # בימים החסומים
    assert days[sd.add(sun, 3).isoformat()]["expected"] == "load"  # מבחן מול טיול
    assert days[sd.add(sun, 2).isoformat()]["expected"] is None
    assert days[sd.add(sun, 2).isoformat()]["level"] == 0
    sat = next(d for d in days.values() if date.fromisoformat(d["date"]).weekday() == 5)
    assert sat["school_day"] is False and sat["holiday"] == "שבת" and sat["expected"] is None


def test_load_map_without_type_has_no_expected(tx, sun):
    sp = _spec(tx)
    st = _students(tx, 1, specs=(sp,))
    _event(tx, sun, group=sp)
    days = create_flow.load_map(tx, sun, sun, _ids(st))
    assert days[0]["expected"] is None and days[0]["score"] == 2


def test_load_map_ignores_drafts(tx, sun):
    sp = _spec(tx)
    st = _students(tx, 1, specs=(sp,))
    _event(tx, sun, group=sp, status=EventStatus.draft)
    day = create_flow.load_map(tx, sun, sun, _ids(st), event_type=EventType.internal_exam)[0]
    assert day["score"] == 0 and day["events"] == 0 and day["expected"] is None


def test_load_level_thresholds_come_from_settings(monkeypatch):
    real = app_settings.get
    assert clash.load_level(10, 10) == 2
    values = {"load.heavy_from_percent": 100}
    monkeypatch.setattr(app_settings, "get", lambda k, db=None: values.get(k, real(k, db)))
    assert clash.load_level(10, 10) == 3


# ======================================================================
# שירות: פרטי ההתנגשות (עסקי §8.1 "מה מוצג", BR-20)
# ======================================================================

def test_report_names_only_owner_students_and_who_approves(tx, sun):
    miriam, chana = _user(tx, "miriam"), _user(tx, "chana")
    spec1 = tx.query(Specialization).filter_by(name="חינוך מיוחד").one()
    mine = {s.id for s in group_students(tx, GroupType.specialization, spec1.id)}
    sp = _spec(tx)
    strangers = _students(tx, 2, specs=(sp,))
    both = list(tx.query(Student).filter(Student.id.in_(mine)).limit(2)) + strangers
    other = _event(tx, sun, group=sp, students=both, owner="chana", title="מבחן של חנה")
    p = ProposedEvent(date=sun, student_ids=_ids(both), type=EventType.internal_exam)
    r = create_flow.report(tx, miriam, p, clash.check(tx, p))
    assert r["status"] == "clash" and r["has_clash"] and not r["load_only"]
    # מחפשים את הממצא של המבחן שיצרנו, ולא את הראשון ברשימה: בהרצה המלאה בדיקות אחרות
    # יכולות להשאיר אירוע שמור באותו יום, וסדר הממצאים לא מובטח.
    f = next(x for x in r["findings"] if x["event_id"] == other.id)
    assert f["title"] == "מבחן של חנה" and f["date"] == sun.isoformat() and f["type"] == "internal_exam"
    assert f["count"] == 4 and f["group"] == sp.name
    names = {s.full_name for s in both if s.id in mine}
    assert set(f["my_student_names"]) == names  # רק התלמידות של מרים
    assert f["approver_name"] == chana.full_name and f["own_event"] is False
    assert chana.full_name in r["needs_approval_from"]
    assert "student_ids" not in f


def test_report_own_event_clash_is_marked(tx, sun):
    sp = _spec(tx)
    st = _students(tx, 2, specs=(sp,))
    _event(tx, sun, group=sp, owner="miriam")
    p = ProposedEvent(date=sun, student_ids=_ids(st), type=EventType.internal_exam)
    r = create_flow.report(tx, _user(tx, "miriam"), p, clash.check(tx, p))
    assert r["has_clash"] and r["findings"][0]["own_event"] is True
    assert r["needs_approval_from"] == []  # מאשרת במקום (E4 מטפל באישור עצמו)


def test_report_load_only_and_free(tx, sun):
    sp = _spec(tx)
    st = _students(tx, 2, specs=(sp,))
    _event(tx, sun, typ=EventType.trip, group=sp)
    p = ProposedEvent(date=sun, student_ids=_ids(st), type=EventType.internal_exam)
    r = create_flow.report(tx, _user(tx, "miriam"), p, clash.check(tx, p))
    assert r["status"] == "load" and r["load_only"] and not r["has_clash"]
    assert r["alternatives"] == [] and r["no_alternative"] is False
    assert r["findings"][0]["approver_name"] is None  # לעומס אין מאשרת
    free = ProposedEvent(date=SchoolDays(tx).add(sun, 1), student_ids=_ids(st), type=EventType.internal_exam)
    r = create_flow.report(tx, _user(tx, "miriam"), free, clash.check(tx, free))
    assert r["status"] == "free" and r["findings"] == []


def test_report_clash_without_alternative(tx, sun, monkeypatch):
    sd = SchoolDays(tx)
    sp = _spec(tx)
    st = _students(tx, 2, specs=(sp,))
    for d in (sd.add(sun, -1), sun, sd.add(sun, 1)):
        _event(tx, d, group=sp)
    real = app_settings.get
    monkeypatch.setattr(app_settings, "get",
                        lambda k, db=None: 1 if k == "alternatives.window_school_days" else real(k, db))
    p = ProposedEvent(date=sun, student_ids=_ids(st), type=EventType.internal_exam)
    r = create_flow.report(tx, _user(tx, "miriam"), p, clash.check(tx, p))
    assert r["alternatives"] == [] and r["no_alternative"] is True


def test_form_participants_like_build_participants(tx):
    sp = _spec(tx)
    st = _students(tx, 3, specs=(sp,))
    extra = _students(tx, 1)
    ids = create_flow.form_participants(tx, GroupType.specialization, sp.id, exclude=[st[0].id],
                                        add=[extra[0].id])
    assert ids == {st[1].id, st[2].id, extra[0].id}


# ======================================================================
# שירות: מועד לא סופי – "היום נתפס" (עסקי §5.1.2 סעיף 3)
# ======================================================================

def _taken(tx, draft: Event) -> list[Notification]:
    tx.flush()
    return tx.query(Notification).filter(Notification.user_id == draft.owner_id,
                                         Notification.kind == "draft_taken",
                                         Notification.ref_id == draft.id).all()


def test_draft_owner_notified_when_other_coordinator_takes_the_day(tx, sun):
    sp = _spec(tx)
    st = _students(tx, 2, specs=(sp,))
    draft = _event(tx, sun, group=sp, owner="miriam", status=EventStatus.draft)
    taker = _event(tx, sun, group=sp, owner="chana")
    svc.notify_draft_owners(tx, taker)
    n = _taken(tx, draft)
    assert len(n) == 1 and draft.title in n[0].title
    svc.notify_draft_owners(tx, taker)  # בלי כפילות
    assert len(_taken(tx, draft)) == 1
    assert st


def test_draft_owner_notified_when_new_exam_blocks_the_draft_day(tx, sun):
    sd = SchoolDays(tx)
    sp = _spec(tx)
    _students(tx, 2, specs=(sp,))
    draft = _event(tx, sun, group=sp, owner="miriam", status=EventStatus.draft)
    taker = _event(tx, sd.add(sun, 1), group=sp, owner="chana", before=1)  # היום של הטיוטה חסום
    svc.notify_draft_owners(tx, taker)
    assert len(_taken(tx, draft)) == 1


@pytest.mark.parametrize("case", ["same_owner", "no_shared_students", "load_only", "other_day"])
def test_draft_owner_not_notified(tx, sun, case):
    sd = SchoolDays(tx)
    sp, sp2 = _spec(tx), _spec(tx)
    _students(tx, 2, specs=(sp,))
    _students(tx, 2, specs=(sp2,))
    draft = _event(tx, sun, group=sp, owner="miriam", status=EventStatus.draft)
    taker = {
        "same_owner": lambda: _event(tx, sun, group=sp, owner="miriam"),
        "no_shared_students": lambda: _event(tx, sun, group=sp2, owner="chana"),
        "load_only": lambda: _event(tx, sun, typ=EventType.trip, group=sp, owner="chana"),
        "other_day": lambda: _event(tx, sd.add(sun, 2), group=sp, owner="chana"),
    }[case]()
    svc.notify_draft_owners(tx, taker)
    assert _taken(tx, draft) == []


# ======================================================================
# API – מול נתוני הדמו
# ======================================================================

STUDENT, COORD, KODESH, SEC, SUPER, MGMT = "talmida", "miriam", "bracha", "sara", "rivka", "leah"
ALL = (STUDENT, COORD, KODESH, SEC, SUPER, MGMT)


@pytest.fixture()
def fresh(db):
    """כל אירוע שנוצר בבדיקה נמחק בסופה, כדי שהבדיקות לא ישפיעו זו על זו."""
    top = db.query(func.coalesce(func.max(Event.id), 0)).scalar()
    yield
    db.rollback()
    db.execute(text("DELETE FROM events WHERE id > :top"), {"top": top})
    db.commit()


def _day(db, iso: str) -> date:
    return SchoolDays(db).next_school_day(date.fromisoformat(iso))


def _body(db, subject: str, spec: str, d: date, **kw) -> dict:
    subj = db.query(Subject).filter_by(name=subject).one()
    sp = db.query(Specialization).filter_by(name=spec).one()
    b = {"type": "internal_exam", "title": f"E3 – {subject}", "subject_id": subj.id, "group_type": "specialization",
         "group_id": sp.id, "date": d.isoformat(), "time": "09:00", "blocked_before": 0, "fixed": False,
         "postponable": True}
    b.update(kw)
    return b


def _miriam(db, d, **kw):
    return _body(db, "לקויות למידה", "חינוך מיוחד", d, **kw)


def _chana(db, d, **kw):
    return _body(db, "מבני נתונים", "מחשבים", d, **kw)


def _count_events(db) -> int:
    db.expire_all()
    return db.query(Event).count()


def test_api_clean_event_published_and_participants_notified(client, as_, db, fresh):
    d = _day(db, "2027-03-15")
    r = client.post("/api/events", headers=as_(COORD), json=_miriam(db, d))
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["saved"] and out["status"] == "published" and out["findings"] == []
    db.expire_all()
    e = db.get(Event, out["event"]["id"])
    notified = {n.student_id for n in db.query(Notification).filter_by(kind="event_new", ref_id=e.id)}
    assert notified == participant_ids(e)


def test_publish_sends_event_published_and_listener_notifies(db, fresh, monkeypatch):
    """§2.3: הפרסום שולח EventPublished, וההתראה לתלמידות נשלחת מהמאזין (ולא בייבוא)."""
    from app.services import bus
    seen = []
    monkeypatch.setitem(bus._subs, bus.EventPublished, list(bus._subs[bus.EventPublished]) + [
        lambda _db, ev: seen.append(ev.event.id)])
    miriam = _user(db, COORD)
    spec1 = db.query(Specialization).filter_by(name="חינוך מיוחד").one()
    e = Event(type=EventType.internal_exam, title="E3 bus", group_type=GroupType.specialization, group_id=spec1.id,
              date=_day(db, "2027-03-22"), time=time(9, 0), owner_id=miriam.id,
              status=EventStatus.draft, fixed=False, blocked_before=0, blocked_after=0)
    db.add(e)
    db.flush()
    build_participants(db, e)
    db.flush()
    svc.publish(db, e, miriam, notify_students=False)
    assert seen == [e.id]
    assert db.query(Notification).filter_by(kind="event_new", ref_id=e.id).count() == 0
    svc.publish(db, e, miriam)
    assert db.query(Notification).filter_by(kind="event_new", ref_id=e.id).count() == len(participant_ids(e))
    db.commit()


def test_api_load_only_warns_then_saves_on_confirm(client, as_, db, fresh):
    d = _day(db, "2027-03-29")
    r = client.post("/api/events", headers=as_(COORD), json=_miriam(db, d, type="trip", title="E3 טיול"))
    assert r.json()["status"] == "published"
    before = _count_events(db)
    r = client.post("/api/events", headers=as_(COORD), json=_miriam(db, d))
    out = r.json()
    assert out["saved"] is False and out["load_only"] and out["status"] == "load"
    assert out["findings"][0]["kind"] == "load" and _count_events(db) == before
    r = client.post("/api/events", headers=as_(COORD), json=_miriam(db, d, confirm_load=True))
    assert r.json()["saved"] and r.json()["status"] == "published"


def test_api_clash_shows_details_and_is_not_saved(client, as_, db, fresh):
    d = _day(db, "2027-05-02")
    r = client.post("/api/events", headers=as_(COORD), json=_miriam(db, d, title="E3 של מרים"))
    assert r.json()["status"] == "published"
    before = _count_events(db)
    r = client.post("/api/events", headers=as_("chana"), json=_chana(db, d))
    out = r.json()
    assert out["saved"] is False and out["status"] == "clash" and out["has_clash"]
    assert _count_events(db) == before  # האירוע לא נשמר
    f = next(x for x in out["findings"] if x["kind"] == "clash")
    assert f["title"] == "E3 של מרים" and f["date"] == d.isoformat() and f["group"] == "חינוך מיוחד"
    assert f["approver_name"] == "מרים דהן" and f["count"] > 0 and f["subkind"] == "same_day"
    chana_students = {s.full_name for s in group_students(db, GroupType.specialization, 2)} | {
        s.full_name for s in group_students(db, GroupType.specialization, 3)}
    assert f["my_student_names"] and set(f["my_student_names"]) <= chana_students
    assert out["needs_approval_from"] == ["מרים דהן"]
    assert len(out["alternatives"]) == 3 and out["no_alternative"] is False
    assert all(date.fromisoformat(a["date"]) != d for a in out["alternatives"])


def test_api_clash_with_own_event_is_not_saved_silently(client, as_, db, fresh):
    """התנגשות עם אירוע של המרכזת עצמה: מוצגים הפרטים, והאירוע לא נשמר בלי אישור שלה (E4 #154)."""
    d = _day(db, "2027-05-16")
    client.post("/api/events", headers=as_(COORD), json=_miriam(db, d, title="E3 ראשון"))
    before = _count_events(db)
    out = client.post("/api/events", headers=as_(COORD), json=_miriam(db, d, title="E3 שני")).json()
    assert out["saved"] is False and out["has_clash"] and out["needs_approval_from"] == []
    assert out["findings"][0]["own_event"] is True
    assert _count_events(db) == before


def test_api_secretary_on_behalf_sees_names_of_the_coordinator_students(client, as_, db, fresh):
    d = _day(db, "2027-05-30")
    client.post("/api/events", headers=as_("chana"), json=_chana(db, d, title="E3 של חנה"))
    miriam = _user(db, COORD)
    out = client.post("/api/events", headers=as_(SEC), json=_miriam(db, d, on_behalf_of=miriam.id)).json()
    assert out["saved"] is False and out["has_clash"]
    f = out["findings"][0]
    spec1 = {s.full_name for s in group_students(db, GroupType.specialization, 1)}
    assert f["my_student_names"] and set(f["my_student_names"]) <= spec1
    assert out["needs_approval_from"] == ["חנה וולף"]


def test_api_pick_alternative_runs_check_again(client, as_, db, fresh):
    d = _day(db, "2027-06-13")
    client.post("/api/events", headers=as_(COORD), json=_miriam(db, d))
    out = client.post("/api/events", headers=as_("chana"), json=_chana(db, d)).json()
    alt = out["alternatives"][0]["date"]
    r = client.post("/api/conflicts/check", headers=as_("chana"), json=_chana(db, date.fromisoformat(alt)))
    assert r.status_code == 200, r.text
    assert r.json()["has_clash"] is False
    r = client.post("/api/events", headers=as_("chana"), json=_chana(db, date.fromisoformat(alt), confirm_load=True))
    assert r.json()["saved"] is True


# ---------------- POST /conflicts/check ----------------

def test_conflicts_check_does_not_save(client, as_, db, fresh):
    d = _day(db, "2027-03-08")
    client.post("/api/events", headers=as_(COORD), json=_miriam(db, d))
    before = _count_events(db)
    r = client.post("/api/conflicts/check", headers=as_("chana"), json=_chana(db, d))
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "clash" and r.json()["findings"]
    assert _count_events(db) == before
    free = client.post("/api/conflicts/check", headers=as_("chana"), json=_chana(db, SchoolDays(db).add(d, 5))).json()
    assert free["status"] == "free" and free["findings"] == []


def test_conflicts_check_uses_the_form_participant_list(client, as_, db, fresh):
    """הוצאה ידנית של התלמידות המשותפות מבטלת את ההתנגשות – הבדיקה לפי הרשימה בטופס."""
    d = _day(db, "2027-03-08")
    client.post("/api/events", headers=as_(COORD), json=_miriam(db, d))
    common = sorted({s.id for s in group_students(db, GroupType.specialization, 1)}
                    & {s.id for s in group_students(db, GroupType.specialization, 2)})
    r = client.post("/api/conflicts/check", headers=as_("chana"), json=_chana(db, d, exclude_ids=common))
    assert r.json()["status"] == "free"


def test_conflicts_check_existing_event_does_not_clash_with_itself(client, as_, db, fresh):
    d = _day(db, "2027-03-08")
    out = client.post("/api/events", headers=as_(COORD), json=_miriam(db, d, draft=True)).json()
    eid = out["event"]["id"]
    r = client.post("/api/conflicts/check", headers=as_(COORD), json={**_miriam(db, d), "event_id": eid})
    assert r.json()["status"] == "free"


def test_conflicts_check_not_school_day_is_400(client, as_, db):
    d = date(2027, 3, 13)  # שבת
    assert d.weekday() == 5
    r = client.post("/api/conflicts/check", headers=as_(COORD), json=_miriam(db, d))
    assert r.status_code == 400 and r.json()["code"] == "not_school_day"


@pytest.mark.parametrize("who", ALL)
def test_conflicts_check_permissions(client, as_, db, who):
    body = _miriam(db, _day(db, "2027-03-08"))
    if who in (SEC, SUPER):
        body["on_behalf_of"] = _user(db, COORD).id
    r = client.post("/api/conflicts/check", headers=as_(who), json=body)
    # מרכזת אחרת (ברכה) – קבוצה שאינה באחריותה: 403. תלמידה והנהלה: 403
    expected = 200 if who in (COORD, SEC, SUPER) else 403
    assert r.status_code == expected, f"{who}: {r.status_code} {r.text[:200]}"


def test_conflicts_check_existing_event_of_other_owner_is_403(client, as_, db, fresh):
    d = _day(db, "2027-03-08")
    eid = client.post("/api/events", headers=as_(COORD), json=_miriam(db, d, draft=True)).json()["event"]["id"]
    r = client.post("/api/conflicts/check", headers=as_("chana"), json={**_chana(db, d), "event_id": eid})
    assert r.status_code in (403, 404)


# ---------------- GET /conflicts/load-map ----------------

def test_load_map_api_month(client, as_, db, fresh):
    d = _day(db, "2027-03-15")
    client.post("/api/events", headers=as_(COORD), json=_miriam(db, d))
    spec1 = db.query(Specialization).filter_by(name="חינוך מיוחד").one()
    r = client.get(f"/api/conflicts/load-map?month=2027-03&group_type=specialization&group_id={spec1.id}"
                   "&type=internal_exam&blocked_before=0&blocked_after=0", headers=as_(COORD))
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["month"] == "2027-03" and len(out["days"]) == 31
    assert out["students"] == len(group_students(db, GroupType.specialization, spec1.id))
    day = next(x for x in out["days"] if x["date"] == d.isoformat())
    assert day["score"] == 2 * out["students"] and day["level"] > 0 and day["events"] == 1
    assert day["expected"] == "clash"
    sat = next(x for x in out["days"] if x["date"] == "2027-03-13")
    assert sat["school_day"] is False and sat["holiday"] == "שבת"


def test_load_map_api_marks_institution_holidays(client, as_, db):
    r = client.get("/api/conflicts/load-map?month=2027-04&group_type=specialization&group_id=1", headers=as_(COORD))
    pesach = next(x for x in r.json()["days"] if x["date"] == "2027-04-26")
    assert pesach["school_day"] is False and pesach["holiday"] == "חופשת פסח"


def test_load_map_api_participant_list_and_event(client, as_, db, fresh):
    d = _day(db, "2027-03-15")
    out = client.post("/api/events", headers=as_(COORD), json=_miriam(db, d)).json()
    eid = out["event"]["id"]
    one = sorted({s.id for s in group_students(db, GroupType.specialization, 1)})[:1]
    r = client.get(f"/api/conflicts/load-map?month=2027-03&participants={one[0]}", headers=as_(COORD)).json()
    assert r["students"] == 1
    assert next(x for x in r["days"] if x["date"] == d.isoformat())["score"] == 2
    # של אירוע קיים, בלי האירוע עצמו (שינוי תאריך)
    r = client.get(f"/api/conflicts/load-map?month=2027-03&event_id={eid}&type=internal_exam", headers=as_(COORD))
    day = next(x for x in r.json()["days"] if x["date"] == d.isoformat())
    assert day["score"] == 0 and day["expected"] is None
    # אירוע של מרכזת אחרת – 403
    assert client.get(f"/api/conflicts/load-map?month=2027-03&event_id={eid}", headers=as_("chana")).status_code == 403


def test_load_map_api_bad_month_is_400(client, as_):
    assert client.get("/api/conflicts/load-map?month=2027-13", headers=as_(COORD)).status_code in (400, 422)


@pytest.mark.parametrize("who", ALL)
def test_load_map_permissions(client, as_, who):
    r = client.get("/api/conflicts/load-map?month=2027-03&group_type=specialization&group_id=1", headers=as_(who))
    expected = 200 if who in (COORD, KODESH, SEC, SUPER) else 403
    assert r.status_code == expected, f"{who}: {r.status_code}"


def test_old_load_endpoint_removed(client, as_):
    r = client.post("/api/load", headers=as_(COORD), json={"start": "2027-03-01", "end": "2027-03-31"})
    assert r.status_code in (404, 405)


# ---------------- מועד לא סופי (עסקי §5.1.2) ----------------

def test_api_draft_private_not_counted_and_message(client, as_, db, fresh):
    d = _day(db, "2027-04-05")
    out = client.post("/api/events", headers=as_(COORD), json=_miriam(db, d, draft=True, title="E3 טיוטה")).json()
    assert out["saved"] and out["status"] == "draft"
    eid = out["event"]["id"]
    db.expire_all()
    n = db.query(Notification).filter_by(kind="draft_saved", user_id=_user(db, COORD).id).order_by(
        Notification.id.desc()).first()
    assert n.title == "קבעת מועד לא סופי לE3 טיוטה" and n.body == "כדאי לברר ולאשר"
    # רק היוצרת רואה
    assert client.get(f"/api/events/{eid}", headers=as_(COORD)).status_code == 200
    for who in ("chana", KODESH, SEC, MGMT):
        assert client.get(f"/api/events/{eid}", headers=as_(who)).status_code == 404, who
    board = client.get(f"/api/calendar/central?start={d}&end={d}", headers=as_("chana")).json()
    assert eid not in {e["id"] for e in board["events"]}
    mine = client.get(f"/api/calendar/central?start={d}&end={d}", headers=as_(COORD)).json()
    assert eid in {e["id"] for e in mine["events"]}
    assert client.get(f"/api/me/events?start={d}&end={d}", headers=as_(STUDENT)).status_code == 200
    me = client.get(f"/api/me/events?start={d}&end={d}", headers=as_(STUDENT)).json()
    assert eid not in {i.get("event_id", i.get("id")) for i in me.get("items", [])}
    # לא נספרת: מרכזת אחרת קובעת באותו יום בלי התנגשות
    r = client.post("/api/events", headers=as_("chana"), json=_chana(db, d)).json()
    assert r["saved"] and r["status"] == "published"


def test_api_draft_owner_notified_when_day_is_taken(client, as_, db, fresh):
    d = _day(db, "2027-04-12")
    eid = client.post("/api/events", headers=as_(COORD), json=_miriam(db, d, draft=True)).json()["event"]["id"]
    client.post("/api/events", headers=as_("chana"), json=_chana(db, d, title="E3 תופסת"))
    db.expire_all()
    n = db.query(Notification).filter_by(kind="draft_taken", ref_id=eid).all()
    assert len(n) == 1 and n[0].user_id == _user(db, COORD).id and "E3 תופסת" in n[0].body


def test_api_secretary_who_typed_the_draft_sees_it(client, as_, db, fresh):
    d = _day(db, "2027-04-12")
    miriam = _user(db, COORD)
    out = client.post("/api/events", headers=as_(SEC), json=_miriam(db, d, draft=True, on_behalf_of=miriam.id)).json()
    eid = out["event"]["id"]
    assert client.get(f"/api/events/{eid}", headers=as_(SEC)).status_code == 200
    assert client.get(f"/api/events/{eid}", headers=as_(COORD)).status_code == 200
    assert client.get(f"/api/events/{eid}", headers=as_(SUPER)).status_code == 404


def test_api_publish_draft_runs_the_regular_check(client, as_, db, fresh):
    d = _day(db, "2027-04-19")
    eid = client.post("/api/events", headers=as_(COORD), json=_miriam(db, d, draft=True)).json()["event"]["id"]
    client.post("/api/events", headers=as_("chana"), json=_chana(db, d))
    r = client.post(f"/api/events/{eid}/publish", headers=as_(COORD), json={})
    out = r.json()
    assert out["saved"] is False and out["has_clash"] and out["status"] == "clash"
    assert out["alternatives"] and out["findings"][0]["approver_name"] == "חנה וולף"
    db.expire_all()
    assert db.get(Event, eid).status == EventStatus.draft
    # מרכזת אחרת לא מפרסמת טיוטה של מרים
    assert client.post(f"/api/events/{eid}/publish", headers=as_("chana"), json={}).status_code in (403, 404)


def test_api_publish_draft_clean_publishes(client, as_, db, fresh):
    d = _day(db, "2027-06-06")
    eid = client.post("/api/events", headers=as_(COORD), json=_miriam(db, d, draft=True)).json()["event"]["id"]
    out = client.post(f"/api/events/{eid}/publish", headers=as_(COORD), json={}).json()
    assert out["saved"] and out["status"] == "published"
    db.expire_all()
    assert db.query(Notification).filter_by(kind="event_new", ref_id=eid).count() > 0


def test_api_publish_draft_own_clash_not_published_silently(client, as_, db, fresh):
    d = _day(db, "2027-06-06")
    client.post("/api/events", headers=as_(COORD), json=_miriam(db, d, title="E3 קיים"))
    eid = client.post("/api/events", headers=as_(COORD), json=_miriam(db, d, draft=True)).json()["event"]["id"]
    out = client.post(f"/api/events/{eid}/publish", headers=as_(COORD), json={}).json()
    assert out["saved"] is False and out["has_clash"]
