"""העוזרת החכמה כשיחה (אפיון §8.9, החלטה 1740): משפט פתיחה, שיחה ליצירת אירוע, בחירת תלמידה וחובות לפי ת"ז.

POST /api/assistant/event-step לא פונה ל-AI ולא שומר: כל ערך נבדק מחדש מול ההרשאות, נשאלים רק שדות חובה חסרים
(אפשרות אחת – ממולאת לבד), ובסוף סיכום עם בדיקת ההתנגשויות הקיימת.
"""
from datetime import date, time, timedelta

import pytest

from app.clock import today
from app.models import Event, EventStatus, EventType, GroupType, Specialization, Student, Subject, User
from app.services import ai
from app.services.assistant_chat import parse_date, parse_duration, parse_time
from app.services.school_calendar import SchoolDays

STUDENT, COORD, KODESH, SEC, SUPER, MGMT = "talmida", "miriam", "bracha", "sara", "rivka", "leah"
STEP = "/api/assistant/event-step"


def _step(client, as_, who, status=200, **body):
    r = client.post(STEP, json=body, headers=as_(who))
    assert r.status_code == status, r.text
    return r.json()


def _values(ask):
    return [o["value"] for o in ask["options"]]


# ---------- משפט הפתיחה ----------

def test_hello_lists_only_allowed_actions(client, as_):
    r = client.get("/api/assistant/hello", headers=as_(COORD))
    assert r.json()["message"] == ("שלום מרים! אני יכולה לעזור לך לפתוח טופס אירוע ממולא, לחפש תלמידה, לבדוק חובות "
                                   "השלמה ולעבור לדפים במערכת. מה תרצי?")
    sec = client.get("/api/assistant/hello", headers=as_(SEC)).json()["message"]
    assert sec.startswith("שלום שרה!") and "חובות" not in sec
    assert client.get("/api/assistant/hello", headers=as_(MGMT)).json()["message"].endswith(
        "אני יכולה לעזור לך לעבור לדפים במערכת. מה תרצי?")
    assert client.get("/api/assistant/hello", headers=as_(STUDENT)).status_code == 403


# ---------- הרשאות ----------

@pytest.mark.parametrize("who", [STUDENT, COORD, KODESH, SEC, SUPER, MGMT])
def test_step_roles(client, as_, who):
    """רק מי שרשאית ליצור אירוע (WORKERS). תפקיד-על לבדו ותלמידה – 403."""
    r = client.post(STEP, json={}, headers=as_(who))
    assert r.status_code == (403 if who in (STUDENT, MGMT) else 200), r.text


@pytest.mark.parametrize("who", [STUDENT, COORD, KODESH, SEC, SUPER, MGMT])
def test_student_debts_roles(client, as_, who):
    r = client.post("/api/assistant/student-debts", json={"national_id": "000000000"}, headers=as_(who))
    assert r.status_code == (200 if who in (COORD, KODESH) else 403), r.text


# ---------- שאלות על שדות חובה חסרים ----------

def test_asks_type_first_without_auto(client, as_):
    res = _step(client, as_, COORD)
    assert res["ask"]["field"] == "type" and len(res["ask"]["options"]) == len(EventType)
    assert res["summary"] is None and res["auto"] == []


def test_subject_options_only_mine(client, as_, db):
    """מרכזת: רק המקצועות שלה. מרכזת קודש: רק מקצועות הקודש שלה, לא של מרכזת אחרת."""
    res = _step(client, as_, COORD, values={"type": "internal_exam"})
    assert res["ask"]["field"] == "subject"
    mine = {s.id for s in db.query(Subject).join(User, User.id == Subject.coordinator_id).filter(User.username == COORD)}
    assert set(_values(res["ask"])) == mine
    res = _step(client, as_, KODESH, values={"type": "internal_exam"})
    subjects = db.query(Subject).filter(Subject.id.in_(_values(res["ask"]))).all()
    assert subjects and all(s.is_kodesh for s in subjects)
    assert not mine & {s.id for s in subjects}


def test_single_group_filled_automatically(client, as_, db):
    """למרים יש קבוצה אחת: לא שואלים, ממלאים וכותבים מה מולא. אחר כך – תאריך עם עד 3 ימים פנויים."""
    subj = db.query(Subject).filter_by(name="לקויות למידה").one()
    res = _step(client, as_, COORD, values={"type": "internal_exam", "subject_id": subj.id})
    assert [a["field"] for a in res["auto"]] == ["group"] and res["auto"][0]["label"]
    assert res["values"]["group"].startswith("specialization:") and res["values"]["title"] == subj.name
    ask = res["ask"]
    assert ask["field"] == "date" and 1 <= len(ask["options"]) <= 3
    sd = SchoolDays(db)
    for d in _values(ask):
        assert date.fromisoformat(d) > today() and sd.is_school_day(date.fromisoformat(d))


def test_kodesh_groups_for_exam(client, as_, db):
    """מרכזת קודש במבחן: כיתות האם, בלי "כל המוסד"."""
    subj = db.query(Subject).filter_by(name="הלכה").one()
    res = _step(client, as_, KODESH, values={"type": "internal_exam", "subject_id": subj.id})
    assert res["ask"]["field"] == "group"
    assert all(v.startswith("home_class:") for v in _values(res["ask"])) and len(res["ask"]["options"]) > 1


def test_typed_answer_matched_without_ai(client, as_, monkeypatch):
    """תשובה כתובה מותאמת לאפשרויות בשרת. אין התאמה – אותה שאלה שוב, עם reason."""
    def no_ai():
        raise AssertionError("אסור לפנות ל-AI בשיחה")
    monkeypatch.setattr(ai, "provider", no_ai)
    res = _step(client, as_, COORD, values={"type": "internal_exam"}, answer={"field": "subject", "text": "לקויות"})
    assert res["ask"]["field"] == "date" and res["values"]["title"] == "לקויות למידה"
    res = _step(client, as_, COORD, values={"type": "internal_exam"}, answer={"field": "subject", "text": "אסטרונומיה"})
    assert res["ask"]["field"] == "subject" and res["ask"]["reason"] == "no_match"
    res = _step(client, as_, COORD, answer={"field": "type", "text": "פנימי"})
    assert res["values"]["type"] == "internal_exam"


def _day(db, n=20):
    """יום לימודים לא שישי, בעוד n ימים לפחות."""
    sd = SchoolDays(db)
    d = today() + timedelta(days=n)
    while not sd.is_school_day(d) or d.weekday() == 4:
        d += timedelta(days=1)
    return d


def test_past_or_not_school_day_asked_again(client, as_, db):
    subj = db.query(Subject).filter_by(name="לקויות למידה").one()
    base = {"type": "internal_exam", "subject_id": subj.id}
    res = _step(client, as_, COORD, values=base, answer={"field": "date", "text": "1.1.2020"})
    assert res["ask"]["field"] == "date" and res["ask"]["reason"] == "past"
    saturday = today() + timedelta(days=(5 - today().weekday()) % 7 or 7)
    res = _step(client, as_, COORD, values={**base, "date": saturday.isoformat()})
    assert res["ask"]["field"] == "date" and res["ask"]["reason"] == "not_school_day" and res["ask"]["reason_text"]


def test_time_and_duration_optional_then_summary(client, as_, db):
    """אחרי התאריך: שעה ומשך, לא חובה. דילוג על שניהם – סיכום עם הבדיקה, ו-prefill לטופס. בלי שמירה."""
    subj = db.query(Subject).filter_by(name="לקויות למידה").one()
    d = _day(db).isoformat()
    events = db.query(Event).count()
    res = _step(client, as_, COORD, values={"type": "internal_exam", "subject_id": subj.id, "date": d})
    assert res["ask"]["field"] == "time" and res["ask"]["optional"] and res["ask"]["options"]
    res = _step(client, as_, COORD, values=res["values"], skipped=["time"])
    assert res["ask"]["field"] == "duration" and res["ask"]["optional"]
    res = _step(client, as_, COORD, values=res["values"], skipped=["time"], answer={"field": "duration", "text": "שעה וחצי"})
    assert res["ask"] is None
    s = res["summary"]
    assert s["prefill"]["subject_id"] == subj.id and s["prefill"]["date"] == d and s["prefill"]["duration_hours"] == 1.5
    assert s["prefill"]["time"] is None and s["prefill"]["on_behalf_of"] is None
    assert s["check"]["status"] in ("free", "load", "clash")
    assert {"type", "subject", "group", "date", "time", "duration"} <= {i["field"] for i in s["items"]}
    assert "coordinator" not in s["changeable"] and "date" in s["changeable"]
    assert db.query(Event).count() == events  # הסיכום לא שומר


def test_change_asks_again_and_keeps_the_rest(client, as_, db):
    subj = db.query(Subject).filter_by(name="לקויות למידה").one()
    values = {"type": "internal_exam", "subject_id": subj.id, "date": _day(db).isoformat(), "time": "10:00",
              "duration_hours": 2}
    assert _step(client, as_, COORD, values=values)["summary"] is not None
    res = _step(client, as_, COORD, values=values, change="date")
    assert res["ask"]["field"] == "date" and res["values"]["time"] == "10:00" and res["values"]["date"] is None
    # שינוי של שדה שיש לו אפשרות אחת – נשאל בכל זאת (לא ממולא לבד)
    res = _step(client, as_, COORD, values=values, change="group")
    assert res["ask"]["field"] == "group" and len(res["ask"]["options"]) == 1


@pytest.fixture()
def miriam_exam(db):
    miriam = db.query(User).filter_by(username=COORD).one()
    subj = db.query(Subject).filter_by(name="דידקטיקה בחינוך המיוחד").one()
    spec = db.query(Specialization).filter(Specialization.id.in_([s.id for s in miriam.specializations])).first()
    e = Event(title="מבחן קיים לעוזרת", subject_id=subj.id, owner_id=miriam.id, status=EventStatus.published,
              type=EventType.internal_exam, group_type=GroupType.specialization, group_id=spec.id,
              date=_day(db, 40), time=time(9, 0), blocked_before=0, blocked_after=0)
    db.add(e)
    db.flush()
    from app.services.groups import build_participants
    build_participants(db, e, set(), set())
    db.commit()
    yield e
    db.delete(e)
    db.commit()


def test_summary_clash_with_hint(client, as_, db, miriam_exam):
    """מבחן אחר באותו יום: התנגשות, ובלי שעה ומשך – ההסבר ששעות שלא חופפות יכולות לחסוך אישור."""
    subj = db.query(Subject).filter_by(name="לקויות למידה").one()
    values = {"type": "internal_exam", "subject_id": subj.id, "date": miriam_exam.date.isoformat()}
    s = _step(client, as_, COORD, values=values, skipped=["time", "duration"])["summary"]
    c = s["check"]
    assert c["status"] == "clash" and c["own_clash"] and c["approvers"] == []
    assert any(f["title"] == "מבחן קיים לעוזרת" for f in c["findings"])
    assert c["same_day_hint"] and len(c["alternatives"]) <= 3
    s = _step(client, as_, COORD, values={**values, "time": "13:00", "duration_hours": 1})["summary"]
    assert not s["check"]["same_day_hint"]


# ---------- מזכירה: בשם מרכזת, וערכים שלא מותרים ----------

def test_secretary_values_rechecked(client, as_, db):
    """מזכירה: מקצוע של מרכזת שלא שויכה אליה, קבוצה אחרת ו"בשם" מזויף – נמחקים ונשאלים שוב."""
    not_mine = db.query(Subject).filter_by(name="השקפה").one()  # של מרכזת שלא שויכה לשרה
    res = _step(client, as_, SEC, values={"type": "internal_exam", "subject_id": not_mine.id})
    assert res["ask"]["field"] == "subject" and not_mine.id not in _values(res["ask"])
    subj = db.query(Subject).filter_by(name="לקויות למידה").one()
    res = _step(client, as_, SEC, values={"type": "internal_exam", "subject_id": subj.id, "group": "home_class:1",
                                          "on_behalf_of": not_mine.coordinator_id})
    assert res["values"]["on_behalf_of"] == subj.coordinator_id
    assert res["values"]["group"] != "home_class:1"
    res = _step(client, as_, SEC, values={"type": "trip", "on_behalf_of": not_mine.coordinator_id})
    assert res["ask"]["field"] == "coordinator" and not_mine.coordinator_id not in _values(res["ask"])


def test_secretary_trip_asks_coordinator_then_title(client, as_, db):
    miriam = db.query(User).filter_by(username=COORD).one()
    res = _step(client, as_, SEC, values={"type": "trip"})
    assert res["ask"]["field"] == "coordinator" and miriam.id in _values(res["ask"])
    res = _step(client, as_, SEC, values={"type": "trip"}, answer={"field": "coordinator", "text": "מרים"})
    assert res["values"]["on_behalf_of"] == miriam.id and res["ask"]["field"] == "title"
    res = _step(client, as_, SEC, values=res["values"], answer={"field": "title", "text": "טיול לירושלים"})
    assert res["values"]["title"] == "טיול לירושלים" and "group" in res["values"]  # למרים קבוצה אחת


# ---------- תלמידה וחובות ----------

def _shared_last_name(db):
    rows = db.query(Student.last_name).group_by(Student.last_name).having(Student.last_name.isnot(None)).all()
    for (last,) in rows:
        if db.query(Student).filter_by(last_name=last).count() > 1:
            return last
    pytest.skip("אין שם משפחה משותף בנתוני הדמו")


@pytest.fixture()
def fake(monkeypatch):
    from app.config import settings

    class Fake(ai.AIProvider):
        name = "fake"
        answer: dict = {}

        def complete(self, instructions, text, schema):
            return dict(Fake.answer)
    monkeypatch.setitem(ai.PROVIDERS, "fake", Fake)
    monkeypatch.setattr(settings, "ai_backend", "fake")

    def set_answer(**kw):
        Fake.answer = {"action": "none", **kw}
    return set_answer


def test_find_student_several_choices(client, as_, db, fake):
    """כמה תוצאות: בחירה עם הכיתה ליד כל שם, בלי מעבר. אחת – ישר לדף."""
    last = _shared_last_name(db)
    fake(action="find_student", student_name=last)
    res = client.post("/api/assistant", json={"text": "איפה"}, headers=as_(SEC)).json()
    assert len(res["choices"]) > 1 and res["link"] == "/secretary/students"
    assert all(c["label"].endswith(last) and "sub" in c for c in res["choices"])
    # מרכזת: הבחירה מחזירה ת"ז לחיפוש
    res = client.post("/api/assistant", json={"text": "איפה"}, headers=as_(COORD)).json()
    assert res["link"] == "/coordinator/makeup-lookup" and all(c["search"].isdigit() for c in res["choices"])


def test_check_debts_without_nid_asks_for_it(client, as_, db, fake):
    fake(action="check_debts")
    res = client.post("/api/assistant", json={"text": "חובות"}, headers=as_(COORD)).json()
    assert res["ask_nid"] and res["link"] is None
    st = db.query(Student).order_by(Student.id).first()
    r = client.post("/api/assistant/student-debts", json={"national_id": st.national_id}, headers=as_(COORD)).json()
    assert r["link"] == "/coordinator/makeup-lookup" and r["prefill"]["search"] == st.national_id


# ---------- פענוח תשובות כתובות ----------

TUESDAY = date(2026, 12, 22)


@pytest.mark.parametrize(("text", "expected"), [
    ("היום", TUESDAY), ("מחר", date(2026, 12, 23)), ("מחרתיים", date(2026, 12, 24)),
    ("שני הבא", date(2026, 12, 28)), ("ביום שני", date(2026, 12, 28)), ("בשלישי", date(2026, 12, 29)),
    ("יום ראשון", date(2026, 12, 27)), ("25.12", date(2026, 12, 25)), ("21/12", date(2027, 12, 21)),
    ("5/1/27", date(2027, 1, 5)), ("2027-01-05", date(2027, 1, 5)), ("ב-30.12.2026", date(2026, 12, 30)),
    ("בקרוב", None), ("31.2", None),
])
def test_parse_date(text, expected):
    assert parse_date(text, TUESDAY) == expected


@pytest.mark.parametrize(("text", "expected"), [
    ("10", "10:00"), ("10:30", "10:30"), ("8.15", "08:15"), ("בעשר", "10:00"), ("בשמונה וחצי", "08:30"),
    ("בשתיים", "14:00"), ("אחת עשרה ורבע", "11:15"), ("25:00", None), ("מתי שנוח", None),
])
def test_parse_time(text, expected):
    assert parse_time(text) == expected


@pytest.mark.parametrize(("text", "expected"), [
    ("1.5", 1.5), ("2 שעות", 2), ("שעה", 1), ("שעתיים", 2), ("שעה וחצי", 1.5), ("חצי שעה", 0.5), ("40", None),
    ("הרבה", None),
])
def test_parse_duration(text, expected):
    assert parse_duration(text) == expected
