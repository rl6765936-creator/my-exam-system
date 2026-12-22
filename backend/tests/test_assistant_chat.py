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


# ---------- לא שואלים שוב על מה שכבר נכתב (החלטה 1741) ----------

def _first(client, as_, who, text="לקבוע מבחן"):
    """המשפט הראשון, ואז הצעד הראשון בשיחה – כמו בלקוח (startValues, ו-said רק עם מה שיש בו)."""
    r = client.post("/api/assistant", json={"text": text}, headers=as_(who))
    assert r.status_code == 200, r.text
    res = r.json()
    values = {k: v for k, v in (res["prefill"] or {}).items() if k != "search" and v is not None}
    said = {k: v for k, v in res["said"].items() if v}
    return res, _step(client, as_, who, values=values, said=said)


def _home(db, name):
    from app.models import HomeClass
    return db.query(HomeClass).filter_by(name=name).one()


B1, B2 = "שנה ב' – כיתה 1", "שנה ב' – כיתה 2"


@pytest.fixture()
def one_b_class(db):
    """רק כיתה אחת בשנה ב': הכיתה השנייה נקראת זמנית בשם אחר."""
    other = _home(db, B2)
    other.name = "שנה ג' – כיתה 9"
    db.commit()
    yield
    other.name = B2
    db.commit()


@pytest.mark.parametrize("who", [KODESH, SEC])
def test_all_fields_from_first_sentence_not_asked_again(client, as_, db, fake, who):
    """סוג, מקצוע, קבוצה, תאריך, שעה ומשך שזוהו בוודאות במשפט הראשון – אף אחד לא נשאל שוב: ישר לסיכום."""
    # מזכירה: מקצוע של מרים (ששרה משויכת אליה), והקבוצה – מהקבוצות של מרים
    subject, group = ('תנ"ך', B1) if who == KODESH else ("לקויות למידה", "חינוך מיוחד")
    d = _day(db).isoformat()
    fake(action="create_event", event_type="internal_exam", subject=subject, group=group, date=d, time="10:00",
         duration_hours=2)
    first, res = _first(client, as_, who)
    assert first["missing"] == [] and first["near"] == [] and not any(first["said"].values())
    assert res["ask"] is None and res["auto"] == [], res["ask"]
    items = {i["field"]: i["value"] for i in res["summary"]["items"]}
    assert items["subject"] == subject and items["group"] == group and items["date"] == d
    assert items["time"] == "10:00" and items["duration"] == 2


def test_example_tanakh_for_year_b(client, as_, db, fake, monkeypatch, one_b_class):
    """"להוסיף מבחן בתנ"ך לשנה ב'" כשיש בשנה ב' כיתה אחת: לא שואלת מקצוע ולא קבוצה – שואלת תאריך.
    הקבוצה מולאה בהתאמה קרובה, והחלונית מקבלת מה מולא (near)."""
    fake(action="create_event", event_type="internal_exam", subject='תנ"ך', group="שנה ב'")
    first, res = _first(client, as_, KODESH, "להוסיף מבחן בתנ\"ך לשנה ב'")
    b1 = _home(db, B1)
    assert first["prefill"]["group"] == f"home_class:{b1.id}"
    assert first["near"] == [{"field": "group", "said": "שנה ב'", "label": B1}]

    def no_ai():
        raise AssertionError("אסור לפנות ל-AI בשיחה")
    monkeypatch.setattr(ai, "provider", no_ai)
    res = _step(client, as_, KODESH, values={k: v for k, v in first["prefill"].items() if v is not None})
    assert res["ask"]["field"] == "date"
    assert res["values"]["subject_id"] == db.query(Subject).filter_by(name='תנ"ך').one().id


def test_example_tanakh_without_quotes(client, as_, db, fake):
    """"מבחן בתנך" בלי גרשיים: המקצוע מזוהה (שם זהה אחרי נרמול) ולא נשאל; השאלה הבאה – הקבוצה."""
    fake(action="create_event", event_type="internal_exam", subject="תנך")
    first, res = _first(client, as_, KODESH, "מבחן בתנך")
    tanakh = db.query(Subject).filter_by(name='תנ"ך').one()
    assert first["prefill"]["subject_id"] == tanakh.id and first["near"] == []
    assert res["ask"]["field"] == "group" and res["values"]["subject_id"] == tanakh.id


def test_example_group_matches_several_asks_only_near(client, as_, db, fake, monkeypatch):
    """"שנה ב'" כשיש שתי כיתות בשנה ב': שאלה עם שתיהן בלבד ("כתבת..."), וכל הרשימה ב-all_options ("אחרת").
    ההתאמה בשרת, בלי AI. אחרי הבחירה – תאריך, והקבוצה לא נשאלת שוב."""
    fake(action="create_event", event_type="internal_exam", subject='תנ"ך', group="שנה ב'")
    first, _ = _first(client, as_, KODESH, "מבחן בתנ\"ך לשנה ב'")
    assert first["said"]["group"] == "שנה ב'" and first["missing"] == []

    def no_ai():
        raise AssertionError("אסור לפנות ל-AI בשיחה")
    monkeypatch.setattr(ai, "provider", no_ai)
    values = {k: v for k, v in first["prefill"].items() if v is not None}
    res = _step(client, as_, KODESH, values=values, said={"group": "שנה ב'"})
    ask = res["ask"]
    assert ask["field"] == "group" and ask["reason"] == "ambiguous" and ask["said"] == "שנה ב'"
    b1, b2 = _home(db, B1), _home(db, B2)
    assert _values(ask) == [f"home_class:{b1.id}", f"home_class:{b2.id}"]
    assert len(ask["all_options"]) > 2 and set(_values(ask)) < {o["value"] for o in ask["all_options"]}
    assert res["said"]["group"] is None  # נבדק פעם אחת
    res = _step(client, as_, KODESH, values={**res["values"], "group": f"home_class:{b2.id}"})
    assert res["ask"]["field"] == "date"


def test_near_match_in_chat_fills_and_says_so(client, as_, db):
    """התאמה קרובה אחת בשיחה: ממולאת, וב-auto מופיע מה שנכתב (לא "האפשרות היחידה")."""
    tanakh = db.query(Subject).filter_by(name='תנ"ך').one()
    res = _step(client, as_, KODESH, values={"type": "internal_exam", "subject_id": tanakh.id},
                said={"group": "ב' כיתה 2"})
    assert res["auto"] == [{"field": "group", "label": B2, "said": "ב' כיתה 2"}]
    assert res["ask"]["field"] == "date"


def test_said_no_match_asks_with_all_options(client, as_, db):
    tanakh = db.query(Subject).filter_by(name='תנ"ך').one()
    res = _step(client, as_, KODESH, values={"type": "internal_exam", "subject_id": tanakh.id},
                said={"group": "כיתה יא"})
    assert res["ask"]["field"] == "group" and res["ask"]["reason"] == "no_match" and res["ask"]["said"] == "כיתה יא"
    assert len(res["ask"]["options"]) > 2


def test_secretary_group_said_waits_for_coordinator(client, as_, db):
    """מזכירה בטיול: הקבוצה שנכתבה נשמרת עד שנבחרה המרכזת, ורק אז מותאמת לקבוצות שלה."""
    miriam = db.query(User).filter_by(username=COORD).one()
    res = _step(client, as_, SEC, values={"type": "trip", "title": "טיול"}, said={"group": "מיוחד"})
    assert res["ask"]["field"] == "coordinator" and res["said"]["group"] == "מיוחד"
    res = _step(client, as_, SEC, values={**res["values"], "on_behalf_of": miriam.id}, said={"group": "מיוחד"})
    assert res["ask"]["field"] == "date" and res["values"]["group"].startswith("specialization:")


@pytest.mark.parametrize(("said", "expected"), [
    ("שנה ב'", ["ב' 1", "ב' 2"]),  # "שנה" לא בשם: בלי המילה הכללית
    ("לשנה ב'", ["ב' 1", "ב' 2"]),
    ("ב' 2", ["ב' 2"]),
    ("שנה ג'", []),
    ("תנך", ['תנ"ך']),
    ("בתנך", ['תנ"ך']),
    ("", []),
])
def test_near_options(said, expected):
    from app.services.assistant_chat import near_options
    opts = [{"value": i, "label": n} for i, n in enumerate(["א' 1", "ב' 1", "ב' 2", 'תנ"ך', "חינוך מיוחד"])]
    assert [o["label"] for o in near_options(opts, said)] == expected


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
