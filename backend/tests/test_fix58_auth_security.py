"""FIX58 (#326): אבטחת התחברות – הגבלת קצב מאחורי פרוקסי, מרוץ בנעילה, זמני תגובה, החלפת סיסמה ושגיאות 500.

כל בדיקה כאן נכשלה מול main לפני התיקון (סריקה 6).
"""
import asyncio
import json
import threading
from pathlib import Path

import pytest
import yaml
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.testclient import TestClient
from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware

from app import clock, errors, security, seed
from app.config import settings
from app.main import app
from app.models import User
from app.services import app_settings, auth_security

ROOT = Path(__file__).resolve().parents[2]


def _reset_user(db, username):
    db.expire_all()
    u = db.query(User).filter_by(username=username).one()
    u.failed_logins, u.locked_until, u.must_change_password = 0, None, False
    db.commit()
    return u


@pytest.fixture()
def clean(db):
    """משתמשות שנגענו בהן חוזרות למצב נקי בסוף הבדיקה."""
    used: list[str] = []

    def _get(username):
        used.append(username)
        return _reset_user(db, username)
    yield _get
    for name in used:
        _reset_user(db, name)


@pytest.fixture()
def frozen_clock():
    """השעון עומד במקום בזמן שהבדיקה שולחת limit+1 בקשות (FIX81, החלטה 1530).

    המגבלה היא 60 בקשות בדקה, וכל התחברות מחשבת גיבוב סיסמה. בהרצה המלאה, כשהמחשב עמוס, 60 הבקשות לקחו
    יותר מדקה, הבקשות הראשונות יצאו מהחלון, ו-429 לא הגיע. השעון העומד שומר את כל הבקשות באותה דקה, כמו
    שהבדיקה מתכוונת, ולא משנה מה נבדק: הספירה, המפתח לפי כתובת והחסימה הם אותו קוד."""
    with clock.frozen(clock.now()):
        yield


# ---------------- 1. הגבלת קצב מאחורי הפרוקסי ----------------

def _proxied():
    """האפליקציה מאחורי uvicorn --proxy-headers --forwarded-allow-ips='*', כמו בפריסה."""
    return TestClient(ProxyHeadersMiddleware(app, trusted_hosts="*"))


def _login(c, i, headers):
    return c.post("/api/auth/login", json={"username": f"nobody{i}@x.org", "password": "x"},
                  headers=headers).status_code


def test_rate_limit_not_bypassed_with_spoofed_xff(monkeypatch, frozen_clock):
    """כתובת מזויפת בראש X-Forwarded-For לא משנה את המזהה: הוא נלקח מהכותרת של Cloudflare."""
    monkeypatch.setattr(settings, "client_ip_header", "CF-Connecting-IP")
    limit = int(app_settings.get("auth.login_rate_per_minute"))
    c = _proxied()
    codes = [_login(c, i, {"X-Forwarded-For": f"10.9.0.{i}, 203.0.113.7", "CF-Connecting-IP": "203.0.113.7"})
             for i in range(limit + 5)]
    assert 429 in codes, f"אף בקשה לא נחסמה מתוך {len(codes)} (מגבלה {limit})"
    assert codes.index(429) == limit


def test_rate_limit_separates_clients_behind_a_shared_proxy(monkeypatch, frozen_clock):
    """שתי לקוחות דרך אותו פרוקסי פנימי (סוף X-Forwarded-For זהה) נספרות כל אחת לחוד."""
    monkeypatch.setattr(settings, "client_ip_header", "CF-Connecting-IP")
    limit = int(app_settings.get("auth.login_rate_per_minute"))
    c = _proxied()

    def headers(ip):
        return {"X-Forwarded-For": f"{ip}, 10.0.0.1", "CF-Connecting-IP": ip}
    for i in range(limit):
        _login(c, i, headers("203.0.113.7"))
    assert _login(c, "a", headers("203.0.113.7")) == 429
    assert _login(c, "b", headers("203.0.113.8")) == 401


def test_without_configured_header_the_connection_address_counts(monkeypatch, frozen_clock):
    """בלי הגדרה (פיתוח מקומי) אף כותרת לא נקראת, גם לא CF-Connecting-IP."""
    monkeypatch.setattr(settings, "client_ip_header", None)
    limit = int(app_settings.get("auth.login_rate_per_minute"))
    c = TestClient(app)
    codes = [_login(c, i, {"X-Forwarded-For": f"10.0.0.{i}", "CF-Connecting-IP": f"10.0.0.{i}"})
             for i in range(limit + 1)]
    assert codes[-1] == 429


def test_render_sets_client_ip_header():
    data = yaml.safe_load((ROOT / "render.yaml").read_text(encoding="utf-8"))
    apis = [s for env in data["projects"][0]["environments"] for s in env["services"]
            if s["name"].startswith("exam-api-")]
    assert len(apis) == 2
    for api in apis:
        env = {v["key"]: v for v in api["envVars"]}
        assert env["CLIENT_IP_HEADER"]["value"] == "CF-Connecting-IP", api["name"]


def test_rate_limit_memory_is_bounded(monkeypatch):
    """הרבה כתובות שונות: המילון לא גדל מעבר לגבול, גם כשאף רשימה לא ריקה."""
    monkeypatch.setattr(auth_security, "_MAX_KEYS", 50)
    for i in range(200):
        auth_security.check_rate("login", f"10.1.{i // 250}.{i % 250}")
    assert len(auth_security._hits) <= 50
    # הכתובת האחרונה עדיין נספרת
    assert ("login", "10.1.0.199") in auth_security._hits


# ---------------- 2. מרוץ בנעילה ----------------

def _parallel_logins(username, n=20):
    results: list[int] = []
    barrier = threading.Barrier(n)

    def go(i):
        c = TestClient(app)
        barrier.wait()
        r = c.post("/api/auth/login", json={"username": username, "password": f"bad{i}"})
        results.append(r.status_code)
    th = [threading.Thread(target=go, args=(i,)) for i in range(n)]
    [x.start() for x in th]
    [x.join() for x in th]
    return results


def test_lockout_holds_under_parallel_attempts(clean):
    clean("dvora")
    attempts = int(app_settings.get("auth.lockout_attempts"))
    results = _parallel_logins("dvora")
    # כל 401 = סיסמה שנבדקה מול הגיבוב. מותר attempts-1 כאלה, והשאר 423
    assert results.count(401) == attempts - 1, sorted(results)
    assert results.count(423) == 20 - (attempts - 1)


def test_phantom_lockout_holds_under_parallel_attempts():
    """מזהה שלא קיים נראה בדיוק כמו חשבון קיים, גם במקביל (החלטה 151)."""
    attempts = int(app_settings.get("auth.lockout_attempts"))
    results = _parallel_logins("no-such-fix58@example.org")
    assert results.count(401) == attempts - 1, sorted(results)
    assert results.count(423) == 20 - (attempts - 1)


# ---------------- 3. זמני תגובה ----------------

def test_login_checks_a_hash_even_for_unknown_account(monkeypatch):
    """גם כשאין משתמשת כזו, Argon2 רץ (מול גיבוב קבוע), כדי שזמן התגובה לא יגלה מי רשומה."""
    calls: list[str] = []
    real = security.verify_password

    def spy(pw, hashed):
        calls.append(hashed)
        return real(pw, hashed)
    monkeypatch.setattr(security, "verify_password", spy)
    r = TestClient(app).post("/api/auth/login", json={"username": "nobody-fix58@example.org", "password": "x"})
    assert r.status_code == 401
    assert len(calls) == 1 and calls[0].startswith("$argon2")


def _raw_post(path: str, body: dict, on_send):
    """קריאה ישירה ל-ASGI, כדי לדעת מתי התשובה כבר נשלחה ללקוח."""
    payload = json.dumps(body).encode()
    scope = {"type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": "POST",
             "scheme": "http", "path": path, "raw_path": path.encode(), "root_path": "", "query_string": b"",
             "headers": [(b"host", b"testserver"), (b"content-type", b"application/json"),
                         (b"content-length", str(len(payload)).encode())],
             "client": ("127.0.0.1", 5000), "server": ("testserver", 80)}
    got = {"sent": False}

    async def receive():
        return {"type": "http.request", "body": payload, "more_body": False}

    async def send(message):
        if message["type"] == "http.response.body" and not message.get("more_body"):
            got["sent"] = True
        on_send(message)
    asyncio.run(app(scope, receive, send))
    return got


def test_reset_email_is_sent_after_the_response(monkeypatch, db, clean):
    """בקשת איפוס: יצירת הקישור ושליחת המייל רצות אחרי שהתשובה נשלחה, כך שזמן התגובה זהה לכתובת שלא קיימת."""
    u = clean("dvora")
    state: dict = {"sent": False, "sent_before_mail": None}

    def on_send(message):
        if message["type"] == "http.response.body":
            state["sent"] = True

    def fake_send(db_, user, raw):
        state["sent_before_mail"] = state["sent"]
        state["to"] = user.email
    monkeypatch.setattr(auth_security, "send_reset_email", fake_send)
    _raw_post("/api/auth/reset-request", {"email": u.email}, on_send)
    assert state["sent_before_mail"] is True
    assert state["to"] == u.email


# ---------------- 4. החלפת סיסמה ----------------

def _token(c, username):
    return c.post("/api/auth/login", json={"username": username, "password": seed.PASSWORD}).json()["token"]


def test_change_password_wrong_current_locks_after_threshold(clean):
    clean("chana")
    attempts = int(app_settings.get("auth.lockout_attempts"))
    c = TestClient(app)
    h = {"Authorization": f"Bearer {_token(c, 'chana')}"}
    codes = [c.post("/api/auth/change-password", headers=h,
                    json={"current_password": f"guess{i}", "new_password": "NewPassword123!"}).status_code
             for i in range(attempts + 2)]
    assert codes[:attempts - 1] == [400] * (attempts - 1)
    assert codes[attempts - 1:] == [423] * 3
    # גם הסיסמה הנכונה חסומה עד שהנעילה פגה, והתחברות חדשה נחסמת
    r = c.post("/api/auth/change-password", headers=h,
               json={"current_password": seed.PASSWORD, "new_password": "NewPassword123!"})
    assert r.status_code == 423
    assert c.post("/api/auth/login", json={"username": "chana", "password": seed.PASSWORD}).status_code == 423


def test_change_password_success_resets_failures(clean, db):
    clean("chana")
    c = TestClient(app)
    h = {"Authorization": f"Bearer {_token(c, 'chana')}"}
    c.post("/api/auth/change-password", headers=h, json={"current_password": "bad", "new_password": "NewPassword123!"})
    db.expire_all()
    assert db.query(User).filter_by(username="chana").one().failed_logins == 1
    # מחזירות לסיסמת הדמו בהחלפה מוצלחת, ובדרך בודקות שהמונה מתאפס
    from app.security import hash_password
    u = db.query(User).filter_by(username="chana").one()
    r = c.post("/api/auth/change-password", headers=h,
               json={"current_password": seed.PASSWORD, "new_password": "NewPassword123!"})
    assert r.status_code == 200, r.text
    db.expire_all()
    u = db.query(User).filter_by(username="chana").one()
    assert u.failed_logins == 0
    u.password_hash = hash_password(seed.PASSWORD)
    db.commit()


def test_change_password_is_rate_limited(clean, monkeypatch, frozen_clock):
    clean("chana")
    monkeypatch.setattr(auth_security, "_limits", lambda db: (10_000, 15))  # בלי נעילה, רק הגבלת הקצב
    limit = int(app_settings.get("auth.login_rate_per_minute"))
    c = TestClient(app)
    h = {"Authorization": f"Bearer {_token(c, 'chana')}"}
    codes = [c.post("/api/auth/change-password", headers=h,
                    json={"current_password": "x", "new_password": "NewPassword123!"}).status_code
             for _ in range(limit + 1)]
    assert codes[-1] == 429 and set(codes[:-1]) == {400}


# ---------------- 5. ערך לא תקין וטיפול בשגיאת שרת ----------------

def test_invalid_enum_in_url_returns_422():
    c = TestClient(app, raise_server_exceptions=False)
    tok = _token(c, "sara")
    h = {"Authorization": f"Bearer {tok}"}
    r1 = c.get("/api/students?status=xxx", headers=h)
    r2 = c.get("/api/groups/xxx/1/students", headers=h)
    assert r1.status_code == 422 and r1.json()["code"] == "validation_error"
    assert r2.status_code == 422 and r2.json()["code"] == "validation_error"
    assert c.get("/api/students?status=active", headers=h).status_code == 200


def test_unhandled_error_returns_uniform_500_with_cors():
    mini = FastAPI()
    mini.add_middleware(errors.ServerErrorMiddleware)
    mini.add_middleware(CORSMiddleware, allow_origins=["http://localhost:5173"], allow_credentials=True,
                        allow_methods=["*"], allow_headers=["*"])
    errors.install(mini)

    @mini.get("/boom")
    def boom():
        raise ValueError("boom")
    r = TestClient(mini, raise_server_exceptions=False).get("/boom", headers={"Origin": "http://localhost:5173"})
    assert r.status_code == 500
    body = r.json()
    assert body["code"] == "server_error" and body["message_he"] == errors.DEFAULT_MESSAGES[500]
    assert "boom" not in r.text
    assert r.headers.get("access-control-allow-origin") == "http://localhost:5173"


def test_unhandled_error_is_still_raised_for_logging():
    """השגיאה לא נבלעת: היא ממשיכה למעלה (לוג ו-Sentry), אחרי שהתשובה האחידה נשלחה."""
    mini = FastAPI()
    mini.add_middleware(errors.ServerErrorMiddleware)

    @mini.get("/boom")
    def boom():
        raise ValueError("boom")
    with pytest.raises(ValueError):
        TestClient(mini).get("/boom")


def test_server_error_middleware_is_inside_cors():
    """ב-app הראשי השכבה שמחזירה 500 אחיד נמצאת בתוך CORS, כדי שגם לשגיאה יהיו כותרות CORS."""
    order = [m.cls for m in app.user_middleware]  # הראשונה ברשימה היא החיצונית
    assert order.index(CORSMiddleware) < order.index(errors.ServerErrorMiddleware)
