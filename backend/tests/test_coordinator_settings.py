"""U2 (#185): הגדרות אישיות למרכזת ומייל יומי בשעה לכל יום (הצעת האפיון 18.12 §5).

מה נבדק: ברירות מחדל, שמירה ובדיקת ערכים, הפרדה בין מרכזות, היסטוריה, הרשאות לכל תפקיד,
השירותים שמשימות אחרות קוראות (#153, #159), המסר לתלמידות, והסיכום היומי בשעה של כל מרכזת.
"""
from datetime import datetime, timedelta
from itertools import count
from uuid import uuid4

import pytest

from app import seed
from app.clock import frozen
from app.models import CoordinatorPreference, DigestRun, History, Setting, Student, Subject, User
from app.security import hash_password
from app.services import app_settings, digest, jobs
from app.services import coordinator_prefs as cp
from app.services import notify as notify_mod
from app.services.notify import EmailProvider

URL = "/api/me/coordinator-settings"
ALL = ("talmida", "miriam", "bracha", "sara", "rivka", "leah")
COORDS = {"miriam", "bracha"}

# יום ראשון בעתיד הרחוק, שבוע חדש לכל בדיקה (digest_runs: מייל אחד למרכזת ליום)
_BASE = datetime(2032, 2, 1)
_seq = count()


@pytest.fixture
def sunday():
    d = _BASE + timedelta(days=7 * next(_seq))
    assert d.weekday() == 6
    return d


@pytest.fixture(autouse=True)
def clean_prefs(db):
    """ההגדרות האישיות של משתמשות הדמו חוזרות לברירת המחדל אחרי כל בדיקה."""
    yield
    db.rollback()
    db.query(CoordinatorPreference).delete()
    db.commit()


class Recorder(EmailProvider):
    name = "recorder"

    def __init__(self):
        self.sent: list[dict] = []

    def send(self, to, subject, html, text):
        self.sent.append({"to": to, "subject": subject, "text": text})

    def to(self, addr):
        return [m for m in self.sent if m["to"] == addr]


@pytest.fixture
def rec(monkeypatch):
    r = Recorder()
    monkeypatch.setattr(notify_mod, "email_provider", lambda: r)
    return r


@pytest.fixture
def make_coord(db):
    made: list[int] = []

    def _make() -> User:
        tag = uuid4().hex[:8]
        u = User(username=f"u2-{tag}", password_hash=hash_password(seed.PASSWORD), full_name=f"מרכזת {tag}",
                 roles=["coordinator"], perms=[], email=f"u2-{tag}@example.org")
        db.add(u)
        db.commit()
        made.append(u.id)
        return u

    yield _make
    db.rollback()
    for uid in made:
        u = db.get(User, uid)
        if u is not None:
            u.active = False  # לא להיכנס לסיכומים של בדיקות אחרות
    db.commit()


def _user(db, username) -> User:
    return db.query(User).filter_by(username=username).one()


def _by_key(items):
    return {x["key"]: x for x in items}


# ---------- ברירות מחדל ----------

def test_defaults(client, as_):
    r = client.get(URL, headers=as_("miriam"))
    assert r.status_code == 200, r.text
    s = _by_key(r.json())
    assert s["digest.times"]["value"] == {} and s["digest.times"]["default"] == "22:00"
    assert [d["value"] for d in s["digest.times"]["weekdays"]] == ["sun", "mon", "tue", "wed", "thu", "fri"]
    assert s["makeups.approval_mode"]["value"] == cp.APPROVAL_REQUESTS
    assert s["makeups.voice_reminder"]["value"] is True  # דלוק כברירת מחדל
    assert s["subject.student_message"]["value"] == ""
    assert s["subject.exam_count"]["value"] is None
    assert s["events.notify_list_and_files"]["value"] is True


def test_general_default_is_22(db):
    assert app_settings.REGISTRY["digest.send_time"].default == "22:00"
    assert app_settings.get("digest.send_time", db) == "22:00"
    u = _user(db, "miriam")
    for i in range(6):  # ראשון עד שישי
        assert cp.digest_time(db, u, (_BASE + timedelta(days=i)).date()).strftime("%H:%M") == "22:00"


# ---------- שמירה ----------

def test_save_and_read_back(client, as_, db):
    m = _user(db, "miriam")
    seen = {h.id for h in db.query(History).filter(History.entity_type == "user", History.entity_id == m.id).all()}
    db.rollback()  # היסטוריה של בדיקות אחרות (למשל test_secretary_on_behalf) לא נספרת כאן
    body = {"values": {
        "digest.times": {"sun": "14:30", "mon": "15:00", "wed": "17:00", "tue": ""},
        "makeups.approval_mode": cp.APPROVAL_IN_PERSON,
        "makeups.voice_reminder": False,
        "subject.student_message": "  לא לשכוח להביא מחשבון  ",
        "subject.exam_count": 4,
        "subject.notes": "חשוב לי שהמבחנים לא יהיו בשבוע של ההגשה",
    }}
    r = client.put(URL, json=body, headers=as_("miriam"))
    assert r.status_code == 200, r.text
    s = _by_key(r.json())
    assert s["digest.times"]["value"] == {"sun": "14:30", "mon": "15:00", "wed": "17:00"}  # יום ריק = ברירת מחדל
    assert s["subject.student_message"]["value"] == "לא לשכוח להביא מחשבון"
    assert _by_key(client.get(URL, headers=as_("miriam")).json())["subject.exam_count"]["value"] == 4

    db.expire_all()
    assert cp.approval_mode(db, m) == cp.APPROVAL_IN_PERSON
    assert cp.voice_before_makeup(db, m) is False
    assert cp.digest_time(db, m, _BASE.date()).strftime("%H:%M") == "14:30"  # ראשון
    assert cp.digest_time(db, m, (_BASE + timedelta(days=2)).date()).strftime("%H:%M") == "22:00"  # שלישי
    # היסטוריה: כל שינוי נרשם על המשתמשת, בשמה
    h = db.query(History).filter(History.entity_type == "user", History.entity_id == m.id,
                                 History.action.like("שינוי הגדרה אישית%"), History.id.notin_(seen)).all()
    assert len(h) == 6 and all(x.actor_id == m.id for x in h)


def test_each_coordinator_sees_only_her_own(client, as_, db):
    client.put(URL, json={"values": {"makeups.approval_mode": cp.APPROVAL_IN_PERSON,
                                     "digest.times": {"sun": "13:00"}}}, headers=as_("miriam"))
    s = _by_key(client.get(URL, headers=as_("bracha")).json())
    assert s["makeups.approval_mode"]["value"] == cp.APPROVAL_REQUESTS
    assert s["digest.times"]["value"] == {}
    assert cp.approval_mode(db, _user(db, "bracha")) == cp.APPROVAL_REQUESTS


@pytest.mark.parametrize("values", [
    {"digest.times": {"sun": "25:00"}},
    {"digest.times": {"sun": "7"}},
    {"digest.times": {"sat": "10:00"}},  # בשבת אין סיכום
    {"digest.times": "22:00"},
    {"makeups.approval_mode": "maybe"},
    {"makeups.voice_reminder": "yes"},
    {"subject.student_message": "א" * 1001},
    {"subject.exam_count": -1},
    {"subject.exam_count": "4"},
    {"no.such.key": 1},
])
def test_invalid_values_are_rejected_and_nothing_saved(client, as_, db, values):
    body = {"values": {"subject.notes": "נשמר?", **values}}
    r = client.put(URL, json=body, headers=as_("miriam"))
    assert r.status_code == 400, r.text
    body = r.json()  # QA407: אותו פורמט כמו שאר ה-API
    assert body["code"] == "bad_request" and body["message_he"] and body["message_he"] == body["detail"]
    assert db.query(CoordinatorPreference).filter_by(user_id=_user(db, "miriam").id).count() == 0


def test_same_as_default_is_not_stored(client, as_, db):
    """ערך זהה לברירת המחדל לא נשמר, כדי ששינוי של ברירת המחדל הכללית יחול גם עליה."""
    client.put(URL, json={"values": {"makeups.voice_reminder": True, "digest.times": {}}}, headers=as_("miriam"))
    assert db.query(CoordinatorPreference).filter_by(user_id=_user(db, "miriam").id).count() == 0


def test_voice_follows_system_default_until_she_chooses(db, monkeypatch):
    m = _user(db, "miriam")
    real_get = app_settings.get
    monkeypatch.setattr(app_settings, "get",
                        lambda key, db=None: False if key == "voice.enabled_by_default" else real_get(key, db))
    assert cp.voice_before_makeup(db, m) is False
    cp.set_values(db, m, {"makeups.voice_reminder": True}, actor=m)
    db.commit()
    assert cp.voice_before_makeup(db, m) is True


# ---------- הרשאות ----------

@pytest.mark.parametrize("who", ALL)
def test_permissions_put(client, as_, who):
    r = client.put(URL, json={"values": {"subject.notes": "x"}}, headers=as_(who))
    assert r.status_code == (200 if who in COORDS else 403), r.text


def test_requires_login(client):
    assert client.get(URL).status_code == 401
    assert client.put(URL, json={"values": {}}).status_code == 401
    assert client.get("/api/me/subject-messages").status_code == 401


# ---------- המסר הקבוע לתלמידות ----------

def test_student_sees_message_of_her_subject_coordinators(client, as_, db):
    m = _user(db, "miriam")
    cp.set_values(db, m, {"subject.student_message": "שעות קבלה: יום שני אחרי הצהריים"}, actor=m)
    db.commit()
    r = client.get("/api/me/subject-messages", headers=as_("talmida"))  # חינוך מיוחד – המקצועות של מרים
    assert r.status_code == 200, r.text
    mine = [x for x in r.json() if x["coordinator"] == m.full_name]
    assert len(mine) == 1 and mine[0]["message"] == "שעות קבלה: יום שני אחרי הצהריים"
    assert "לקויות למידה" in mine[0]["subjects"]

    # תלמידה שלא לומדת אף מקצוע של מרים – לא רואה את המסר
    spec_ids = {s.specialization_id for s in db.query(Subject).filter_by(coordinator_id=m.id).all()}
    other = next(st for st in db.query(Student).all() if not ({s.id for s in st.specializations} & spec_ids))
    assert all(x["coordinator"] != m.full_name for x in cp.messages_for_student(db, other))


def test_empty_message_is_not_shown(db):
    talmida = _user(db, "talmida").student
    assert all(x["message"] for x in cp.messages_for_student(db, talmida))
    assert cp.messages_for_student(db, talmida) == []  # אף מרכזת לא כתבה מסר


# ---------- המייל היומי בשעה של כל מרכזת ----------

def _tick(at: datetime):
    r = jobs.run_job("digest.daily", trigger="schedule", at=at)
    assert r.status == "ok", r.error
    return r


def test_digest_is_sent_at_each_coordinators_time(db, rec, make_coord, sunday):
    early, default = make_coord(), make_coord()
    cp.set_values(db, early, {"digest.times": {"sun": "14:30", "mon": "15:00"}}, actor=early)
    db.commit()

    _tick(sunday.replace(hour=14, minute=25))
    assert rec.to(early.email) == [] and rec.to(default.email) == []
    _tick(sunday.replace(hour=14, minute=30))
    assert len(rec.to(early.email)) == 1 and rec.to(default.email) == []
    _tick(sunday.replace(hour=18))  # הרצה חוזרת באותו יום – לא שולחת שוב
    assert len(rec.to(early.email)) == 1 and rec.to(default.email) == []
    _tick(sunday.replace(hour=22, minute=5))  # ברירת המחדל 22:00
    assert len(rec.to(early.email)) == 1 and len(rec.to(default.email)) == 1

    monday = sunday + timedelta(days=1)
    _tick(monday.replace(hour=15, minute=5))
    assert len(rec.to(early.email)) == 2 and len(rec.to(default.email)) == 1


def test_digest_catches_up_later_the_same_day(db, rec, make_coord, sunday):
    """Worker שהיה למטה בשעה שלה: הריצה הראשונה אחר כך באותו יום שולחת."""
    u = make_coord()
    cp.set_values(db, u, {"digest.times": {"sun": "09:00"}}, actor=u)
    db.commit()
    _tick(sunday.replace(hour=20))
    assert len(rec.to(u.email)) == 1
    assert db.query(DigestRun).filter_by(user_id=u.id, run_date=sunday.date()).count() == 1


def test_digest_not_on_saturday_even_after_her_time(db, rec, make_coord, sunday):
    u = make_coord()
    r = _tick((sunday - timedelta(days=1)).replace(hour=23))
    assert r.result.get("skipped") == "not_school_day" and rec.to(u.email) == []


def test_force_sends_to_all_now(db, rec, make_coord, sunday):
    """כלי הדמו (force) – בלי לחכות לשעה."""
    u = make_coord()
    with frozen(sunday.replace(hour=8)):
        assert digest.is_due(db, u) is False
        digest.run_digest(db, force=True)
    db.commit()
    assert len(rec.to(u.email)) == 1


def test_general_default_change_applies_to_coordinators_without_own_time(db, rec, make_coord, sunday):
    u = make_coord()
    row = db.get(Setting, "digest.send_time")
    row.value = "16:00"
    db.commit()
    app_settings.invalidate()
    try:
        _tick(sunday.replace(hour=16, minute=5))
        assert len(rec.to(u.email)) == 1
    finally:
        row.value = "22:00"
        db.commit()
        app_settings.invalidate()
