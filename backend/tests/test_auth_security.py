"""משימה 107: אבטחת התחברות – נעילה, הגבלת קצב, סיסמה ראשונה ואיפוס (אפיון טכנולוגי §3.3)."""
import re
from datetime import timedelta
from uuid import uuid4

import pytest

from app import seed
from app.clock import frozen, now
from app.models import EmailOutbox, History, PasswordResetToken, Setting, Student, StudentStatus, User
from app.services import app_settings, auth_security
from app.services import notify as notify_mod

LOCKED_CODE = "account_locked"
WRONG = "פרטי הכניסה או הסיסמה שגויים"


def _login(client, ident, password=None):
    return client.post("/api/auth/login", json={"username": ident, "password": password or seed.PASSWORD})


def _user(db, username) -> User:
    return db.query(User).filter_by(username=username).one()


def _auth(token):
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture()
def setting(db):
    """שינוי זמני של הגדרה בטבלת settings, והחזרה לברירת המחדל בסוף."""
    changed = []

    def _set(key, value):
        row = db.get(Setting, key)
        row.value = value
        db.commit()
        app_settings.invalidate()
        changed.append(key)
    yield _set
    db.rollback()
    for k in changed:
        db.get(Setting, k).value = app_settings.REGISTRY[k].default
    db.commit()
    app_settings.invalidate()


@pytest.fixture()
def fresh(db):
    """משתמשת בלי ניסיונות כושלים, נעילה או חובת החלפה; ומחזירה את הסיסמה בסוף."""
    used = []

    def _get(username):
        u = _user(db, username)
        u.failed_logins, u.locked_until, u.must_change_password = 0, None, False
        db.commit()
        used.append(username)
        return u
    yield _get
    db.rollback()
    from app.security import hash_password
    h = hash_password(seed.PASSWORD)
    for name in used:
        u = _user(db, name)
        u.failed_logins, u.locked_until, u.must_change_password, u.password_hash = 0, None, False, h
    db.commit()


@pytest.fixture()
def mails(monkeypatch):
    """ספק מייל מקליט במקום הספק האמיתי (אותו ממשק כמו ב-test_email.py)."""
    class Recorder(notify_mod.EmailProvider):
        name = "recorder"

        def __init__(self):
            self.sent: list[dict] = []

        def send(self, to, subject, html, text):
            self.sent.append({"to": to, "subject": subject, "html": html, "text": text})
    rec = Recorder()
    monkeypatch.setattr(notify_mod, "email_provider", lambda: rec)
    return rec


# ---------------- נעילה אחרי ניסיונות כושלים ----------------

def test_five_failures_lock_the_account_even_with_the_right_password(client, fresh):
    fresh("student30")
    for _ in range(4):
        r = _login(client, "student30", "wrong")
        assert r.status_code == 401 and r.json()["detail"] == WRONG
    r = _login(client, "student30", "wrong")  # החמישי נועל
    assert r.status_code == 423
    assert r.json()["code"] == LOCKED_CODE
    assert "15 דקות" in r.json()["message_he"]
    r = _login(client, "student30")  # גם הסיסמה הנכונה לא נכנסת בזמן הנעילה
    assert r.status_code == 423 and "token" not in r.json()


def test_lock_released_after_15_minutes(client, fresh):
    fresh("student31")
    t0 = now()
    with frozen(t0):
        for _ in range(5):
            _login(client, "student31", "wrong")
        assert _login(client, "student31").status_code == 423
    with frozen(t0 + timedelta(minutes=14, seconds=59)):
        assert _login(client, "student31").status_code == 423
    with frozen(t0 + timedelta(minutes=15, seconds=1)):
        assert _login(client, "student31").status_code == 200


def test_successful_login_resets_the_failure_count(client, fresh):
    fresh("student32")
    for _ in range(4):
        _login(client, "student32", "wrong")
    assert _login(client, "student32").status_code == 200
    for _ in range(4):
        assert _login(client, "student32", "wrong").status_code == 401  # הספירה התחילה מחדש


def test_lockout_values_come_from_settings(client, fresh, setting):
    setting("auth.lockout_attempts", 3)
    setting("auth.lockout_minutes", 60)
    fresh("student33")
    t0 = now()
    with frozen(t0):
        for _ in range(3):
            _login(client, "student33", "wrong")
        assert _login(client, "student33").status_code == 423
    with frozen(t0 + timedelta(minutes=30)):
        assert _login(client, "student33").status_code == 423
    with frozen(t0 + timedelta(minutes=61)):
        assert _login(client, "student33").status_code == 200


def test_unknown_identifier_gets_the_same_lock_answer(client):
    """אסור לגלות אם משתמשת קיימת: גם מזהה שלא קיים "ננעל" אחרי אותו מספר ניסיונות."""
    ident = "ghost-107@example.org"
    answers = [_login(client, ident, "wrong") for _ in range(6)]
    assert [a.status_code for a in answers] == [401, 401, 401, 401, 423, 423]
    assert answers[-1].json()["message_he"] == _locked_message_for_existing(client)


def _locked_message_for_existing(client):
    from app.services.auth_security import locked_message
    return locked_message(15)


# ---------------- הגבלת קצב בכתובת ההתחברות ----------------

def test_login_rate_limit_per_address(client, fresh, setting):
    setting("auth.login_rate_per_minute", 3)
    fresh("student34")
    t0 = now()
    with frozen(t0):
        assert [_login(client, "student34").status_code for _ in range(3)] == [200, 200, 200]
        r = _login(client, "student34")
        assert r.status_code == 429
        assert r.json()["code"] == "rate_limited" and "דקה" in r.json()["message_he"]
    with frozen(t0 + timedelta(seconds=61)):
        assert _login(client, "student34").status_code == 200


def test_forgot_password_is_rate_limited_too(client, setting):
    setting("auth.login_rate_per_minute", 2)
    codes = [client.post("/api/auth/reset-request", json={"email": "x@example.org"}).status_code for _ in range(3)]
    assert codes == [200, 200, 429]


# ---------------- סיסמה ראשונה: חובה להחליף ----------------

def _temp_user(client, as_, username="temp107"):
    r = client.post("/api/admin/users", headers=as_("rivka"), json={
        "username": username, "full_name": "משתמשת זמנית", "password": "Temp-1234", "roles": ["secretary"],
        "email": f"{username}@example.org"})
    assert r.status_code == 200, r.text
    return r.json()


def test_new_user_must_change_temporary_password(client, as_, db):
    _temp_user(client, as_, "temp107a")
    r = _login(client, "temp107a", "Temp-1234")
    assert r.status_code == 200
    assert r.json()["user"]["must_change_password"] is True
    h = _auth(r.json()["token"])
    # עד ההחלפה: רק "מי אני" והחלפת סיסמה
    assert client.get("/api/me", headers=h).status_code == 200
    blocked = client.get("/api/students", headers=h)
    assert blocked.status_code == 403 and blocked.json()["code"] == "password_change_required"
    r = client.post("/api/auth/change-password", headers=h,
                    json={"current_password": "Temp-1234", "new_password": "My-new-pass-107"})
    assert r.status_code == 200, r.text
    assert r.json()["user"]["must_change_password"] is False
    assert client.get("/api/students", headers=h).status_code == 200
    assert _login(client, "temp107a", "Temp-1234").status_code == 401
    assert _login(client, "temp107a", "My-new-pass-107").status_code == 200
    u = _user(db, "temp107a")
    assert db.query(History).filter_by(entity_type="user", entity_id=u.id, action="החלפת סיסמה").count() == 1


def test_existing_users_are_not_forced_to_change(client):
    assert _login(client, "sara").json()["user"]["must_change_password"] is False


def test_password_set_by_admin_is_temporary(client, as_, db):
    u = _temp_user(client, as_, "temp107b")
    body = {"username": "temp107b", "full_name": "משתמשת זמנית", "password": "Other-1234", "roles": ["secretary"]}
    assert client.put(f"/api/admin/users/{u['id']}", headers=as_("rivka"), json=body).status_code == 200
    assert _login(client, "temp107b", "Other-1234").json()["user"]["must_change_password"] is True


def test_admin_create_user_rejects_short_password(client, as_, db):
    """FIX32 (#284): גם תפקיד-על לא קובעת סיסמה קצרה מ-auth.password_min_length."""
    r = client.post("/api/admin/users", headers=as_("rivka"), json={
        "username": "fix32-short", "full_name": "בדיקה", "password": "1", "roles": ["secretary"]})
    assert r.status_code == 400 and "8 תווים לפחות" in r.text
    assert db.query(User).filter_by(username="fix32-short").first() is None


def test_admin_update_user_rejects_short_password(client, as_, db):
    u = _temp_user(client, as_, "fix32-upd")
    body = {"username": "fix32-upd", "full_name": "משתמשת זמנית", "password": "1", "roles": ["secretary"]}
    r = client.put(f"/api/admin/users/{u['id']}", headers=as_("rivka"), json=body)
    assert r.status_code == 400 and "8 תווים לפחות" in r.text
    assert _login(client, "fix32-upd", "Temp-1234").status_code == 200  # הסיסמה הקודמת לא השתנתה
    body["password"] = ""  # בלי סיסמה: עדכון רגיל, בלי בדיקת אורך
    assert client.put(f"/api/admin/users/{u['id']}", headers=as_("rivka"), json=body).status_code == 200


@pytest.mark.parametrize("current,new,msg", [
    ("Temp-1234", "short", "8 תווים לפחות"),
    ("Temp-1234", "Temp-1234", "שונה"),
    ("not-the-pass", "Good-pass-1234", "הנוכחית"),
])
def test_change_password_rules(client, as_, current, new, msg):
    name = f"temp107c-{uuid4().hex[:6]}"
    _temp_user(client, as_, name)
    token = _login(client, name, "Temp-1234").json()["token"]
    r = client.post("/api/auth/change-password", headers=_auth(token),
                    json={"current_password": current, "new_password": new})
    assert r.status_code == 400
    assert msg in r.json()["message_he"]


def test_change_password_requires_login(client):
    r = client.post("/api/auth/change-password", json={"current_password": "a", "new_password": "b" * 10})
    assert r.status_code == 401


# ---------------- שכחתי סיסמה: צוות, קישור במייל לשעה ----------------

GENERIC = "אם הכתובת רשומה במערכת, נשלח אליה קישור לאיפוס הסיסמה"


def _token_from(mail) -> str:
    m = re.search(r"/reset-password#token=([A-Za-z0-9_\-]+)", mail["text"])
    assert m, mail["text"]
    return m.group(1)


def test_staff_gets_reset_link_by_email(client, db, mails, fresh):
    u = fresh("dvora")
    r = client.post("/api/auth/reset-request", json={"email": u.email.upper()})
    assert r.status_code == 200 and r.json()["message"] == GENERIC
    assert [m["to"] for m in mails.sent] == [u.email]
    raw = _token_from(mails.sent[0])
    # במסד נשמר רק גיבוב של הקישור, לא הקישור עצמו
    rows = db.query(PasswordResetToken).filter_by(user_id=u.id).all()
    assert rows and all(raw not in (t.token_hash or "") for t in rows)
    assert raw not in db.query(EmailOutbox).order_by(EmailOutbox.id.desc()).first().html
    r = client.post("/api/auth/reset", json={"token": raw, "new_password": "Reset-pass-107"})
    assert r.status_code == 200, r.text
    assert _login(client, u.email, "Reset-pass-107").status_code == 200
    assert _login(client, u.email).status_code == 401


def test_reset_link_is_single_use(client, mails, fresh):
    u = fresh("dvora")
    client.post("/api/auth/reset-request", json={"email": u.email})
    raw = _token_from(mails.sent[-1])
    assert client.post("/api/auth/reset", json={"token": raw, "new_password": "First-pass-107"}).status_code == 200
    r = client.post("/api/auth/reset", json={"token": raw, "new_password": "Second-pass-107"})
    assert r.status_code == 400 and "הקישור" in r.json()["message_he"]


def test_reset_link_expires_after_an_hour(client, mails, fresh):
    u = fresh("dvora")
    t0 = now()
    with frozen(t0):
        client.post("/api/auth/reset-request", json={"email": u.email})
    raw = _token_from(mails.sent[-1])
    with frozen(t0 + timedelta(minutes=61)):
        r = client.post("/api/auth/reset", json={"token": raw, "new_password": "Late-pass-107"})
    assert r.status_code == 400


def test_new_reset_link_cancels_the_previous_one(client, mails, fresh):
    u = fresh("dvora")
    client.post("/api/auth/reset-request", json={"email": u.email})
    first = _token_from(mails.sent[-1])
    client.post("/api/auth/reset-request", json={"email": u.email})
    second = _token_from(mails.sent[-1])
    assert client.post("/api/auth/reset", json={"token": first, "new_password": "Pass-one-107"}).status_code == 400
    assert client.post("/api/auth/reset", json={"token": second, "new_password": "Pass-two-107"}).status_code == 200


def test_reset_also_unlocks_the_account(client, mails, fresh):
    u = fresh("dvora")
    for _ in range(5):
        _login(client, u.email, "wrong")
    assert _login(client, u.email).status_code == 423
    client.post("/api/auth/reset-request", json={"email": u.email})
    raw = _token_from(mails.sent[-1])
    client.post("/api/auth/reset", json={"token": raw, "new_password": "Unlock-pass-107"})
    assert _login(client, u.email, "Unlock-pass-107").status_code == 200


@pytest.mark.parametrize("email", ["nobody-107@example.org", "", "student1@example.org"])
def test_forgot_password_never_reveals_who_exists(client, mails, email):
    """כתובת לא קיימת, ריקה, או של תלמידה (תלמידות מאפסות במזכירות): אותה תשובה, ושום מייל לא יוצא."""
    r = client.post("/api/auth/reset-request", json={"email": email})
    assert r.status_code == 200 and r.json()["message"] == GENERIC
    assert mails.sent == []


def test_reset_with_garbage_token(client):
    r = client.post("/api/auth/reset", json={"token": "not-a-real-token", "new_password": "Whatever-107"})
    assert r.status_code == 400


def test_reset_password_enforces_password_rules(client, mails, fresh):
    u = fresh("dvora")
    client.post("/api/auth/reset-request", json={"email": u.email})
    raw = _token_from(mails.sent[-1])
    r = client.post("/api/auth/reset", json={"token": raw, "new_password": "short"})
    assert r.status_code == 400 and "לפחות" in r.json()["message_he"]


def test_token_and_password_are_not_logged(client, mails, fresh, caplog):
    u = fresh("dvora")
    with caplog.at_level("DEBUG"):
        client.post("/api/auth/reset-request", json={"email": u.email})
        raw = _token_from(mails.sent[-1])
        client.post("/api/auth/reset", json={"token": raw, "new_password": "Secret-pass-107"})
    assert raw not in caplog.text and "Secret-pass-107" not in caplog.text


def test_console_email_does_not_log_the_reset_link(client, fresh, caplog):
    """ספק ה-console (פיתוח) כותב ללוג. מייל איפוס נרשם בלי התוכן."""
    u = fresh("dvora")
    with caplog.at_level("DEBUG"):
        r = client.post("/api/auth/reset-request", json={"email": u.email})
    assert r.status_code == 200
    assert "reset-password" not in caplog.text


# ---------------- תלמידה: המזכירות מאפסות ----------------

def test_secretary_resets_student_password(client, as_, db, fresh):
    u = fresh("student35")
    r = client.post(f"/api/students/{u.student_id}/reset-password", headers=as_("sara"))
    assert r.status_code == 200, r.text
    temp = r.json()["temp_password"]
    assert len(temp) >= 8
    assert _login(client, "student35").status_code == 401  # הסיסמה הישנה לא עובדת
    r = _login(client, u.student.national_id, temp)
    assert r.status_code == 200 and r.json()["user"]["must_change_password"] is True
    h = db.query(History).filter_by(entity_type="user", entity_id=u.id, action="איפוס סיסמה").one()
    assert h.actor.username == "sara"
    assert temp not in str(h.new_value) and temp not in str(h.old_value)


def test_secretary_reset_unlocks_a_locked_student(client, as_, fresh):
    u = fresh("student36")
    for _ in range(5):
        _login(client, "student36", "wrong")
    temp = client.post(f"/api/students/{u.student_id}/reset-password", headers=as_("sara")).json()["temp_password"]
    assert _login(client, "student36", temp).status_code == 200


def test_secretary_reset_creates_an_account_for_a_student_without_one(client, as_, db):
    st = Student(first_name="בלי", last_name="חשבון", national_id="000001073")
    db.add(st)
    db.commit()
    r = client.post(f"/api/students/{st.id}/reset-password", headers=as_("sara"))
    assert r.status_code == 200
    assert _login(client, "000001073", r.json()["temp_password"]).json()["user"]["student"]["id"] == st.id


def test_graduate_password_is_not_reset(client, as_, db):
    grad = db.query(Student).filter_by(status=StudentStatus.graduate).first()
    r = client.post(f"/api/students/{grad.id}/reset-password", headers=as_("sara"))
    assert r.status_code == 400


def test_unknown_student_reset_is_404(client, as_):
    assert client.post("/api/students/999999/reset-password", headers=as_("sara")).status_code == 404


@pytest.mark.parametrize("who,code", [
    ("talmida", 403), ("miriam", 403), ("bracha", 403), ("leah", 403), ("sara", 200), ("rivka", 200),
])
def test_student_reset_permissions_per_role(client, as_, db, fresh, who, code):
    u = fresh("student37")
    r = client.post(f"/api/students/{u.student_id}/reset-password", headers=as_(who))
    assert r.status_code == code


def test_temp_passwords_are_random():
    assert len({auth_security.temp_password() for _ in range(50)}) == 50


@pytest.mark.parametrize("who", ["talmida", "miriam", "bracha", "sara", "rivka", "leah"])
def test_every_role_may_change_her_own_password(client, as_, fresh, who):
    """החלפת סיסמה פתוחה לכל משתמשת מחוברת (כאן עם סיסמה נוכחית שגויה, כדי לא לשנות את משתמשות הדמו).

    ניחוש שגוי נספר עכשיו בנעילה (FIX58, החלטה 1281), ולכן מתחילות ממונה נקי ומאפסות בסוף.
    """
    fresh(who)
    r = client.post("/api/auth/change-password", headers=as_(who),
                    json={"current_password": "not-mine", "new_password": "Whatever-1234"})
    assert r.status_code == 400 and r.json()["message_he"] == "הסיסמה הנוכחית שגויה"


@pytest.mark.parametrize("raw, base", [("exam-web.onrender.com", "https://exam-web.onrender.com"),
                                       ("http://localhost:5173/", "http://localhost:5173")])
def test_reset_link_always_has_scheme(monkeypatch, raw, base):
    # FIX20 (#252, החלטה 940): Render מעביר ב-FRONTEND_URL שם מארח בלי סכמה
    from app.config import settings

    monkeypatch.setattr(settings, "frontend_url", raw)
    assert auth_security.reset_link("tok") == f"{base}/reset-password#token=tok"
