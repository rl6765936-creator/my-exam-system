"""E5 (#151): הלוח המרכזי לצוות – אירועים, מועדי השלמה, חגים ועומס, לפי תפקיד ותחום אחריות.

עסקי §4 ("צפייה בלוח המרכזי"), §5.1, §8.1 · טכנולוגי §5.2, §10.2 (`GET /calendar/central`) · החלטות 340–349.

בדיקות השירות עובדות בטרנזקציה שמתבטלת בסוף, עם קבוצות ותלמידות משלהן, ומסננות לפי המזהים שלהן.
"""
from datetime import timedelta

import pytest
from fastapi import HTTPException

from app.models import (
    ApprovalRequest, DayType, EventParticipant, EventStatus, EventType, GroupType, InstitutionDay, MakeupRequest, MRStatus, ParticipantOrigin,
    RequestKind, RequestStatus, SlotStatus, Subject,
)
from app.services import app_settings, clash
from app.services import staff_calendar as svc
from app.services.groups import group_students
from app.services.school_calendar import SchoolDays
from app.clock import now
from tests.test_clash_engine import _event, _home_class, _placed_makeup, _quiet_sunday, _spec, _students, _user

STUDENT, COORD, KODESH, SEC, SUPER, MGMT = "talmida", "miriam", "bracha", "sara", "rivka", "leah"


@pytest.fixture()
def tx(db):
    yield db
    db.rollback()


@pytest.fixture()
def sun(tx):
    return _quiet_sunday(SchoolDays(tx))


def _board(db, who, d, **kw):
    with_load = kw.pop("with_load", False)
    return svc.central(db, _user(db, who), d, d + timedelta(days=6), svc.Filters(**kw), with_load=with_load)


def _ids(board) -> set[int]:
    return {e["id"] for e in board["events"]}


# ---------------- מה מופיע ----------------

def test_published_and_pending_shown_cancelled_rejected_expired_not(tx, sun):
    sts = _students(tx, 2)
    shown = [_event(tx, sun, students=sts, status=s) for s in (EventStatus.published, EventStatus.pending_approval)]
    hidden = [_event(tx, sun, students=sts, status=s)
              for s in (EventStatus.cancelled, EventStatus.rejected, EventStatus.expired)]
    for who in (COORD, SEC, MGMT):  # מרכזת אחרת (chana) לא רואה אירוע שלא נוגע אליה: test_coordinator_board_*
        ids = _ids(_board(tx, who, sun))
        assert {e.id for e in shown} <= ids, who
        assert not ({e.id for e in hidden} & ids), who


def test_draft_only_for_owner_and_who_typed_it(tx, sun):
    """מועד לא סופי (עסקי §5.1.2, החלטה 405): בעלת האירוע, ומזכירה שהקלידה אותו בשמה."""
    e = _event(tx, sun, students=_students(tx, 1), status=EventStatus.draft, owner=COORD)
    e.typed_by_id = _user(tx, SEC).id
    tx.flush()
    assert e.id in _ids(_board(tx, COORD, sun))
    assert e.id in _ids(_board(tx, SEC, sun))
    for who in ("chana", KODESH, SUPER, MGMT):
        assert e.id not in _ids(_board(tx, who, sun)), who


def test_planning_fields_and_students_count(tx, sun):
    """מספר התלמידות = בלי מי שהוצאה ידנית ובלי הוספה שממתינה לאישור. בלי הערות פנימיות ובלי שמות."""
    sp = _spec(tx)
    sts = _students(tx, 5, specs=(sp,))
    e = _event(tx, sun, group=sp, title="E5 מבחן")
    e.internal_notes = "סוד"
    e.duration_minutes = 90
    e.partial_class = True
    e.participants[0].manually_excluded = True
    extra = _students(tx, 1)[0]
    e.participants.append(EventParticipant(student_id=extra.id, origin=ParticipantOrigin.manual, pending_add=True))
    tx.flush()
    [item] = [x for x in _board(tx, SEC, sun)["events"] if x["id"] == e.id]
    assert item["students_count"] == len(sts) - 1
    assert item["group"] == sp.name and item["group_type"] == "specialization"
    assert item["title"] == "E5 מבחן" and item["owner"]["name"] == _user(tx, COORD).full_name
    assert item["duration_minutes"] == 90 and item["partial_class"] is True and item["type_label"] and item["status_label"]
    assert "internal_notes" not in item and "participants" not in item and "files" not in item


def _can_move(db, who, d, eid) -> bool:
    items = [x for x in _board(db, who, d)["events"] if x["id"] == eid]
    return bool(items) and items[0]["can_move"]  # מי שהאירוע לא נוגע אליה לא רואה אותו, ולכן גם לא גוררת


def test_can_move_only_what_she_may_change(tx, sun):
    """U7 (#446): גרירה בלוח – רק אירוע שפורסם, שהיא רשאית לשנות (can_manage_event), ובלי בקשה פתוחה."""
    e = _event(tx, sun, students=_students(tx, 1), owner=COORD)
    assert _can_move(tx, COORD, sun, e.id) is True
    for who in ("chana", MGMT, SUPER, SEC):  # מרכזת אחרת, הנהלה, תפקיד-על, ומזכירה שלא הקלידה אותו
        assert _can_move(tx, who, sun, e.id) is False, who
    draft = _event(tx, sun, students=_students(tx, 1), status=EventStatus.draft, owner=COORD)
    pending = _event(tx, sun, students=_students(tx, 1), status=EventStatus.pending_approval, owner=COORD)
    assert _can_move(tx, COORD, sun, draft.id) is False  # טיוטה עורכים בטופס, לא מזיזים
    assert _can_move(tx, COORD, sun, pending.id) is False


def test_can_move_false_while_request_open(tx, sun):
    """בקשת אישור פתוחה נועלת את האירוע (approvals.assert_unlocked), ולכן אי אפשר לגרור אותו."""
    e = _event(tx, sun, students=_students(tx, 1), owner=COORD)
    req = ApprovalRequest(event_id=e.id, kind=RequestKind.date, requester_id=_user(tx, COORD).id,
                          due_at=now() + timedelta(days=2))
    tx.add(req)
    tx.flush()
    assert _can_move(tx, COORD, sun, e.id) is False
    req.status = RequestStatus.cancelled
    tx.flush()
    assert _can_move(tx, COORD, sun, e.id) is True


def test_holidays_marked(tx, sun):
    d = sun + timedelta(days=2)
    tx.add(InstitutionDay(date=d, type=DayType.holiday, name="E5 חג"))
    tx.flush()
    hol = _board(tx, SEC, sun)["holidays"]
    assert {"date": d.isoformat(), "name": "E5 חג", "type": "holiday"} in hol


# ---------------- סינונים ----------------

def test_filters_type_group_owner(tx, sun):
    h1, h2 = _home_class(tx), _home_class(tx)
    _students(tx, 2, h1)
    _students(tx, 2, h2)
    a = _event(tx, sun, group=h1, owner=KODESH)
    b = _event(tx, sun, group=h2, owner=KODESH, typ=EventType.trip)
    c = _event(tx, sun, group=h1, owner="chana", typ=EventType.trip)
    mine = {a.id, b.id, c.id}
    assert _ids(_board(tx, SEC, sun, type="trip")) & mine == {b.id, c.id}
    assert _ids(_board(tx, SEC, sun, group_type="home_class", group_id=h1.id)) & mine == {a.id, c.id}
    assert _ids(_board(tx, SEC, sun, group_type="home_class")) & mine == mine
    assert _ids(_board(tx, SEC, sun, owner_id=_user(tx, "chana").id)) & mine == {c.id}
    assert _ids(_board(tx, SEC, sun, type="trip", group_type="home_class", group_id=h1.id)) & mine == {c.id}


def test_scope_mine_uses_scope_filter(tx, sun):
    """"המבחנים שלי" (החלטה 342): המקצועות שלה, ואירוע בלי מקצוע – שלה. מזכירה והנהלה: הכול."""
    miriam = _user(tx, COORD)
    subj = tx.query(Subject).filter_by(coordinator_id=miriam.id).first()
    sts = _students(tx, 2)
    own = _event(tx, sun, students=sts, owner=COORD)
    by_subject = _event(tx, sun, students=sts, owner="chana")
    by_subject.subject_id = subj.id
    other = _event(tx, sun, students=sts, owner="chana")
    tx.flush()
    ids = _ids(_board(tx, COORD, sun, scope="mine"))
    assert own.id in ids and by_subject.id in ids and other.id not in ids
    # "הכול" למרכזת = כל מה שנוגע אליה, לא כל המוסד: האירוע של מרכזת אחרת לתלמידות זרות לא מופיע
    all_ids = _ids(_board(tx, COORD, sun, scope="all"))
    assert {own.id, by_subject.id} <= all_ids and other.id not in all_ids
    for who in (SEC, MGMT):
        assert {own.id, by_subject.id, other.id} <= _ids(_board(tx, who, sun, scope="mine")), who


def test_scope_my_students_and_my_spec(tx, sun):
    miriam = _user(tx, COORD)
    sp = sorted(miriam.specializations, key=lambda s: s.id)[0]
    mine = group_students(tx, GroupType.specialization, sp.id)[:1]
    stranger = _students(tx, 1)
    shared = _event(tx, sun, students=mine, owner="chana")
    foreign = _event(tx, sun, students=stranger, owner="chana")
    spec_event = _event(tx, sun, group=sp, owner="chana")
    ids = _ids(_board(tx, COORD, sun, scope="my_students"))
    assert shared.id in ids and foreign.id not in ids
    ids = _ids(_board(tx, COORD, sun, scope="my_spec"))
    assert spec_event.id in ids and foreign.id not in ids
    # מזכירה: הטווח לא חל עליה
    assert foreign.id in _ids(_board(tx, SEC, sun, scope="my_students"))
    # FIX2 (#197): מזכירה שבוחרת "ההתמחות שלי" לא מקבלת לוח ריק – הטווח לא חל עליה (החלטה 342). הוצע על ידי רות
    sec_spec = _ids(_board(tx, SEC, sun, scope="my_spec"))
    assert {shared.id, foreign.id, spec_event.id} <= sec_spec


@pytest.mark.parametrize("kw", [{"scope": "bogus"}, {"group_type": "bogus"}])
def test_bad_filter_is_400(tx, sun, kw):
    with pytest.raises(HTTPException) as e:
        _board(tx, SEC, sun, **kw)
    assert e.value.status_code == 400


def test_bad_range_is_400(tx, sun):
    sec = _user(tx, SEC)
    for start, end in ((sun, sun - timedelta(days=1)), (sun, sun + timedelta(days=svc.MAX_RANGE_DAYS + 1))):
        with pytest.raises(HTTPException) as e:
            svc.central(tx, sec, start, end, svc.Filters())
        assert e.value.status_code == 400


# ---------------- מועדי השלמה ----------------

def test_makeup_sessions_separate_with_students_count(tx, sun):
    """מועדי השלמה בנפרד מהאירועים (עסקי §8.1). נספרות מי ששובצה ומי שממתינה לאישור המרכזת (מאז M4: awaiting_eligibility)."""
    a, b, c = _students(tx, 3)
    slot = _placed_makeup(tx, a, sun)
    _placed_makeup(tx, b, sun, status=MRStatus.awaiting_eligibility)
    # שתי בקשות נוספות לאותו מועד: אחת ממתינה לאישור המרכזת, אחת בוטלה
    other_b = tx.query(MakeupRequest).join(MakeupRequest.debt).filter_by(student_id=b.id).one()
    other_b.slot_id = slot.id
    c_slot = _placed_makeup(tx, c, sun, status=MRStatus.cancelled)
    tx.query(MakeupRequest).filter(MakeupRequest.slot_id == c_slot.id).one().slot_id = slot.id
    cancelled = _placed_makeup(tx, a, sun + timedelta(days=1), slot_status=SlotStatus.cancelled)
    tx.flush()
    board = _board(tx, SEC, sun)
    sessions = {s["id"]: s for s in board["makeup_sessions"]}
    assert sessions[slot.id]["students"] == 2
    assert sessions[slot.id]["date"] == sun.isoformat() and sessions[slot.id]["time"] == "14:00"
    assert cancelled.id not in sessions
    assert slot.id not in _ids(board), "מועד השלמה לא מופיע כאירוע"


# ---------------- הלוח של מרכזת: רק מה שנוגע אליה (STAFF-v6-all, החלטה 1690) ----------------

def test_coordinator_board_is_not_the_whole_institution(tx, sun):
    """מרכזת (מרים) לא רואה אירוע של מרכזת אחרת לתלמידות שלא שלה, גם ב-scope=all. מזכירה והנהלה רואות הכול."""
    foreign = _event(tx, sun, students=_students(tx, 2), owner="chana")
    assert foreign.id not in _ids(_board(tx, COORD, sun))
    assert foreign.id not in _ids(_board(tx, COORD, sun, scope="all"))
    for who in (SEC, MGMT, SUPER):
        assert foreign.id in _ids(_board(tx, who, sun)), who


def test_coordinator_board_includes_other_track_exam_of_her_students(tx, sun):
    """מבחן של מסלול אחר (מרכזת אחרת, התמחות אחרת) שתלמידות שלה משתתפות בו – מופיע אצלה, כדי לראות התנגשויות."""
    miriam = _user(tx, COORD)
    sp = sorted(miriam.specializations, key=lambda s: s.id)[0]
    hers = group_students(tx, GroupType.specialization, sp.id)[:1]
    other_track = _event(tx, sun, students=hers, owner="chana")
    assert other_track.id in _ids(_board(tx, COORD, sun))
    # והיא לא רואה אותו לגבי תלמידות זרות לה
    unrelated = _event(tx, sun, students=_students(tx, 1), owner="chana")
    assert unrelated.id not in _ids(_board(tx, COORD, sun))


def test_coordinator_board_includes_her_specialization_and_own_events(tx, sun):
    miriam = _user(tx, COORD)
    sp = sorted(miriam.specializations, key=lambda s: s.id)[0]
    spec_event = _event(tx, sun, group=sp, owner="chana")
    own = _event(tx, sun, students=_students(tx, 1), owner=COORD)
    typed = _event(tx, sun, students=_students(tx, 1), owner="chana")
    typed.typed_by_id = miriam.id
    tx.flush()
    assert {spec_event.id, own.id, typed.id} <= _ids(_board(tx, COORD, sun))


def test_coordinator_filters_only_narrow_never_widen(tx, sun):
    """סינון לפי מרכזת או קבוצה לא מרחיב את מה שמותר לה לראות."""
    foreign = _event(tx, sun, students=_students(tx, 2), owner="chana")
    chana = _user(tx, "chana").id
    assert foreign.id not in _ids(_board(tx, COORD, sun, owner_id=chana))
    assert foreign.id not in _ids(_board(tx, COORD, sun, group_type="institution"))
    assert foreign.id in _ids(_board(tx, SEC, sun, owner_id=chana))


def test_coordinator_board_makeup_sessions_only_hers(tx, sun):
    miriam = _user(tx, COORD)
    sp = sorted(miriam.specializations, key=lambda s: s.id)[0]
    mine_st = group_students(tx, GroupType.specialization, sp.id)[:1]
    mine_slot = _placed_makeup(tx, mine_st[0], sun)
    foreign_slot = _placed_makeup(tx, _students(tx, 1)[0], sun)
    tx.flush()
    ids = {s["id"] for s in _board(tx, COORD, sun)["makeup_sessions"]}
    assert mine_slot.id in ids and foreign_slot.id not in ids
    all_ids = {s["id"] for s in _board(tx, SEC, sun)["makeup_sessions"]}
    assert {mine_slot.id, foreign_slot.id} <= all_ids


def test_coordinator_board_api_not_whole_institution(client, as_):
    """דרך ה-API (לא רק השירות): הלוח של מרכזת קטן מזה של מזכירה על אותו טווח, והוא תת-קבוצה שלו."""
    q = "/api/calendar/central?start=2026-12-01&end=2027-02-28"
    sec = {e["id"] for e in client.get(q, headers=as_(SEC)).json()["events"]}
    # טיוטות פרטיות הן רק של בעלת האירוע, ולכן לא בהשוואה
    mir = {e["id"] for e in client.get(q + "&scope=all", headers=as_(COORD)).json()["events"] if e["status"] != "draft"}
    assert mir <= sec and len(mir) < len(sec)


# ---------------- עומס ----------------

def test_load_off_by_default(tx, sun):
    assert _board(tx, SEC, sun)["load"] is None


def test_load_uses_e3_scores_and_thresholds(tx, sun):
    """אותו ניקוד (החלטה 5) ואותם ספים מההגדרות (החלטה 401) כמו בלוח העומס של E3."""
    sp = _spec(tx)
    sts = _students(tx, 4, specs=(sp,))
    _event(tx, sun, group=sp)  # מבחן: 2 נקודות × 4 = 8, כלומר 200% – כבד
    _event(tx, sun + timedelta(days=1), students=sts[:1], typ=EventType.trip)  # 1/4 = 25% – קל
    b = _board(tx, SEC, sun, group_type="specialization", group_id=sp.id, with_load=True)
    ids = {s.id for s in sts}
    expected = clash.load_by_day(tx, sun, sun + timedelta(days=6), ids)
    assert {d: v["score"] for d, v in b["load"].items()} == {d.isoformat(): v for d, v in expected.items()}
    assert b["load"][sun.isoformat()] == {"score": 8, "level": 3}
    assert b["load"][(sun + timedelta(days=1)).isoformat()] == {"score": 1, "level": 1}
    assert app_settings.get("load.heavy_from_percent") == 200


def test_load_population_by_role(tx, sun):
    """בלי סינון קבוצה: מרכזת – התלמידות שלה; מזכירות והנהלה – כל התלמידות הפעילות (החלטה 344)."""
    from app.models import Student, StudentStatus
    active = {i for (i,) in tx.query(Student.id).filter(Student.status == StudentStatus.active)}
    assert svc.load_population(tx, _user(tx, SEC), svc.Filters()) == active
    assert svc.load_population(tx, _user(tx, MGMT), svc.Filters()) == active
    coord = svc.load_population(tx, _user(tx, COORD), svc.Filters())
    assert coord == svc.coordinator_students(tx, _user(tx, COORD)) and 0 < len(coord) < len(active)
    h = _home_class(tx)
    sts = _students(tx, 3, h)
    assert svc.load_population(tx, _user(tx, COORD), svc.Filters(group_type="home_class", group_id=h.id)) == {
        s.id for s in sts}
    assert svc.load_population(tx, _user(tx, COORD), svc.Filters(group_type="institution")) >= active


# ---------------- דרך ה-API ----------------

def test_api_shape_and_no_private_fields(client, as_):
    r = client.get("/api/calendar/central?start=2026-12-01&end=2027-01-11&with_load=true", headers=as_(KODESH))
    assert r.status_code == 200, r.text
    body = r.json()
    assert set(body) == {"events", "makeup_sessions", "holidays", "load"}
    assert body["events"], "בנתוני הדמו יש אירועים בטווח"
    for e in body["events"]:
        assert not ({"internal_notes", "participants", "files", "description"} & set(e))
        assert e["status"] in ("published", "pending_approval", "draft")
        assert isinstance(e["can_move"], bool)
        assert not e["can_move"] or e["status"] == "published"
    assert all(set(v) == {"score", "level"} for v in body["load"].values())


def test_api_unauthenticated_is_401(client):
    assert client.get("/api/calendar/central?start=2026-12-01&end=2026-12-07").status_code == 401


@pytest.mark.parametrize("who", [STUDENT, COORD, KODESH, SEC, SUPER, MGMT])
def test_api_roles(client, as_, who):
    r = client.get("/api/calendar/central?start=2026-12-01&end=2026-12-07&scope=mine", headers=as_(who))
    assert r.status_code == (403 if who == STUDENT else 200), f"{who}: {r.status_code}"


def test_api_bad_type_is_422(client, as_):
    r = client.get("/api/calendar/central?start=2026-12-01&end=2026-12-07&type=bogus", headers=as_(SEC))
    assert r.status_code in (400, 422)


def test_old_board_endpoint_removed(client, as_):
    """FIX2 (#197, החלטה 577): הלוח הישן GET /api/board הוסר. הלוח המרכזי לצוות הוא /api/calendar/central."""
    r = client.get("/api/board?start=2026-01-01&end=2026-01-31", headers=as_("miriam"))
    assert r.status_code in (404, 405)
