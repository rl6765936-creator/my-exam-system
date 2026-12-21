"""U6 (#445): חיפוש מהיר בכל המערכת – GET /api/search. נרמול, מגבלות, קישורים לפי תפקיד ותחום אחריות."""
from datetime import date, time

import pytest

from app.models import Event, EventStatus, EventType, GroupType, Student, Subject, User
from app.services.quick_search import LIMIT, normalize

STUDENT, COORD, KODESH, SEC, SUPER, MGMT = "talmida", "miriam", "bracha", "sara", "rivka", "leah"


def _search(client, as_, who, q):
    r = client.get("/api/search", params={"q": q}, headers=as_(who))
    assert r.status_code == 200, r.text
    return r.json()


@pytest.fixture()
def events(db):
    """שלושה אירועים עם "תשפ״ז" בשם: במקצוע של מרים, במקצוע של מרכזת אחרת, וטיוטה פרטית של מרכזת אחרת."""
    miriam = db.query(User).filter_by(username="miriam").one()
    other = db.query(User).filter_by(username="chana").one()
    mine = db.query(Subject).filter_by(coordinator_id=miriam.id).first()
    theirs = db.query(Subject).filter_by(coordinator_id=other.id).first()
    assert mine and theirs
    base = dict(type=EventType.internal_exam, group_type=GroupType.institution, group_id=None,
                date=date(2027, 3, 10), time=time(9, 0))
    evs = [
        Event(title="מבחן חיפוש תשפ״ז מרים", subject_id=mine.id, owner_id=miriam.id, status=EventStatus.published, **base),
        Event(title="מבחן חיפוש תשפ״ז חנה", subject_id=theirs.id, owner_id=other.id, status=EventStatus.published, **base),
        Event(title="מבחן חיפוש תשפ״ז טיוטה", subject_id=theirs.id, owner_id=other.id, status=EventStatus.draft, **base),
    ]
    db.add_all(evs)
    db.commit()
    yield {e.title.split()[-1]: e.id for e in evs}
    for e in evs:
        db.delete(e)
    db.commit()


def test_normalize_finals_quotes_and_spaces():
    assert normalize("תשפ״ז") == "תשפז"
    assert normalize('תשפ"ז') == normalize("תשפ׳ז") == "תשפז"
    assert normalize("  שלום   עולם ") == "שלומ עולמ"
    assert normalize("כהן") == normalize("כהנ")
    assert normalize("ABC") == "abc"


@pytest.mark.parametrize("who", [STUDENT, COORD, KODESH, SEC, SUPER, MGMT])
def test_roles(client, as_, who):
    """כל הצוות מחפש; תלמידה – 403."""
    r = client.get("/api/search?q=כהן", headers=as_(who))
    assert r.status_code == (403 if who == STUDENT else 200), r.text


def test_too_short_is_empty(client, as_):
    for q in ("", "כ", " כ ", "״"):
        res = _search(client, as_, SEC, q)
        assert res["students"] == res["events"] == res["groups"] == res["users"] == []


def test_students_limit_link_and_prefill_by_role(client, as_, db):
    st = db.query(Student).filter(Student.last_name == "כהן").first()
    sec = _search(client, as_, SEC, "כהן")["students"]
    assert 0 < len(sec) <= LIMIT
    assert all(s["link"] == "/secretary/students" for s in sec)
    assert any(s["prefill"] == s["title"] for s in sec)
    # בלי אות סופית ובלי תלות בה: "כהנ" מוצא את "כהן"
    assert {s["id"] for s in _search(client, as_, SEC, "כהנ")["students"]} == {s["id"] for s in sec}
    coord = _search(client, as_, COORD, f"{st.first_name} {st.last_name}")["students"]
    hit = next(s for s in coord if s["id"] == st.id)
    assert hit["link"] == "/coordinator/makeup-lookup" and hit["prefill"] == st.national_id
    # שם משפחה ואז שם פרטי – גם נמצא
    assert st.id in {s["id"] for s in _search(client, as_, COORD, f"{st.last_name} {st.first_name}")["students"]}
    # לפי ת"ז
    assert st.id in {s["id"] for s in _search(client, as_, SEC, st.national_id)["students"]}
    # תפקיד-על לבדו: אין לה מסך תלמידות, ולכן אין תוצאות מהסוג הזה
    assert _search(client, as_, MGMT, "כהן")["students"] == []


def test_events_scope_and_hidden_drafts(client, as_, events):
    ids = lambda who: {e["id"] for e in _search(client, as_, who, "חיפוש תשפז")["events"]}  # noqa: E731
    # מזכירה ותפקיד-על: כל המוסד, אבל לא טיוטה פרטית של אחרת
    assert ids(SEC) == {events["מרים"], events["חנה"]}
    assert ids(MGMT) == {events["מרים"], events["חנה"]}
    # מרכזת: רק בתחום שלה (scope_filter)
    assert ids(COORD) == {events["מרים"]}
    hit = _search(client, as_, COORD, 'תשפ"ז מרים')["events"][0]
    assert hit["link"] == f"/events/{events['מרים']}" and hit["date"] == "2027-03-10"


def test_groups_link_to_filtered_board(client, as_):
    res = _search(client, as_, COORD, "שנה א")["groups"]
    assert len(res) == 2 and all(g["sub"] == "home_class" for g in res)
    assert all(g["link"] == f"/board?group=home_class:{g['id']}" for g in res)
    # הגרש בשם הכיתה ("שנה א'") לא משנה
    assert len(_search(client, as_, COORD, "שנה א'")["groups"]) == 2


def test_users_coordinators_for_all_other_staff_for_super_only(client, as_, db):
    miriam = db.query(User).filter_by(username="miriam").one()
    for who in (COORD, SEC, MGMT):
        hit = next(u for u in _search(client, as_, who, "מרים דהן")["users"] if u["id"] == miriam.id)
        assert hit["link"] == f"/board?owner={miriam.id}" and hit["sub"] == "coordinator"
    # מזכירה (שרה גבאי) – רק תפקיד-על רואה אותה, וקישור לניהול המשתמשות
    assert _search(client, as_, COORD, "שרה גבאי")["users"] == []
    assert _search(client, as_, SEC, "שרה גבאי")["users"] == []
    sara = _search(client, as_, MGMT, "שרה גבאי")["users"]
    assert [(u["link"], u["sub"]) for u in sara] == [("/admin", "secretary")]
