"""ערוץ המייל (משימה 008, SH-02): ממשק EmailProvider, מימוש קונסול ו-SMTP, תבנית RTL בעברית."""
import smtplib
from uuid import uuid4

import pytest

from app.config import Settings, settings
from app.models import EmailOutbox, Student, StudentStatus, User
from app.services import notify as notify_mod
from app.services.notify import (
    PROVIDERS, ConsoleEmail, EmailProvider, SmtpEmail, email_provider, notify, render_email,
    render_email_text, send_email,
)


class Recorder(EmailProvider):
    name = "recorder"

    def __init__(self):
        self.sent = []

    def send(self, to, subject, html, text):
        self.sent.append({"to": to, "subject": subject, "html": html, "text": text})


@pytest.fixture
def recorder(monkeypatch):
    rec = Recorder()
    monkeypatch.setattr(notify_mod, "email_provider", lambda: rec)
    return rec


@pytest.fixture
def no_real_smtp(monkeypatch):
    """כל ניסיון לפתוח חיבור SMTP אמיתי מפיל את הבדיקה."""
    def boom(*a, **kw):
        raise AssertionError("ניסיון לפתוח חיבור SMTP אמיתי")
    monkeypatch.setattr(smtplib, "SMTP", boom)
    monkeypatch.setattr(smtplib, "SMTP_SSL", boom)


def _user(db, username) -> User:
    return db.query(User).filter_by(username=username).one()


# ---- notify עם ערוץ מייל שולח דרך הממשק ----

def test_notify_email_channel_sends_through_provider(db, recorder):
    u = _user(db, "miriam")
    title = "בקשת אישור " + uuid4().hex[:6]
    notify(db, u, kind="test", title=title, body="שורה א\nשורה ב", link="/approvals", channels=("email",))
    db.commit()
    assert len(recorder.sent) == 1
    m = recorder.sent[0]
    assert m["to"] == u.email and m["subject"] == title
    assert m["html"] == render_email(title, "שורה א\nשורה ב", "/approvals")
    assert m["text"] == render_email_text(title, "שורה א\nשורה ב", "/approvals")
    row = db.query(EmailOutbox).filter_by(subject=title).one()
    assert row.status == "sent" and row.to == u.email


def test_in_app_only_does_not_send_email(db, recorder):
    notify(db, _user(db, "miriam"), kind="test", title="רק בפעמון", channels=("in_app",))
    db.commit()
    assert recorder.sent == []


def test_graduate_gets_email_even_without_email_channel(db, recorder, monkeypatch):
    monkeypatch.setattr(notify_mod, "place_call", lambda *a, **kw: "dummy")
    grad = db.query(Student).filter(Student.status == StudentStatus.graduate, Student.email.isnot(None)).first()
    assert grad is not None
    notify(db, grad, kind="test", title="לבוגרת", channels=("in_app",))
    db.rollback()
    assert [m["to"] for m in recorder.sent] == [grad.email]


def test_provider_failure_is_logged_not_raised(db, monkeypatch):
    class Broken(EmailProvider):
        def send(self, to, subject, html, text):
            raise OSError("down")
    monkeypatch.setattr(notify_mod, "email_provider", lambda: Broken())
    subject = "נכשל " + uuid4().hex[:6]
    send_email(db, "x@example.org", subject, render_email(subject, None, None))
    db.flush()
    assert db.query(EmailOutbox).filter_by(subject=subject).one().status == "failed"
    db.rollback()


def test_send_email_without_address_is_skipped(db, recorder):
    send_email(db, None, "בלי כתובת", "<p>x</p>")
    assert recorder.sent == []


def test_html_only_callers_get_text_part(db, recorder):
    send_email(db, "a@example.org", "סיכום", render_email("סיכום", "א\nב", "/"))
    db.rollback()
    text = recorder.sent[0]["text"]
    assert "<" not in text and "סיכום" in text and "א\nב" in text


# ---- בפיתוח ובבדיקות לא נשלח מייל אמיתי ----

def test_default_provider_is_console_and_does_not_touch_smtp(db, no_real_smtp, monkeypatch):
    logged = []
    monkeypatch.setattr(notify_mod.log, "info", lambda msg, *args: logged.append(msg % args))
    assert Settings().email_backend == "console" and settings.email_backend == "console"
    assert isinstance(email_provider(), ConsoleEmail)
    subject = "קונסול " + uuid4().hex[:6]
    send_email(db, "a@example.org", subject, render_email(subject, "גוף", None))
    db.flush()
    assert db.query(EmailOutbox).filter_by(subject=subject).one().status == "sent"
    assert any(subject in m and "גוף" in m for m in logged)
    db.rollback()


def test_unknown_backend_falls_back_to_console(monkeypatch):
    monkeypatch.setattr(settings, "email_backend", "nope")
    assert isinstance(email_provider(), ConsoleEmail)


def test_smtp_selected_only_by_configuration(monkeypatch):
    monkeypatch.setattr(settings, "email_backend", "smtp")
    assert isinstance(email_provider(), SmtpEmail)
    assert set(PROVIDERS) == {"console", "smtp"}


def test_deployment_requires_smtp_settings():
    base = dict(app_env="staging", jwt_secret="x" * 40, frontend_url="https://a", cors_origins="https://a")
    errs = Settings(**base, email_backend="smtp", smtp_host=None, smtp_password=None).deployment_errors()
    assert any("SMTP_HOST" in e for e in errs) and any("SMTP_PASSWORD" in e for e in errs)
    assert any("EMAIL_BACKEND" in e for e in Settings(**base, email_backend="sendgrid").deployment_errors())
    ok = dict(email_backend="smtp", smtp_host="smtp.x", smtp_password="p", smtp_from="מוסד <exams@school.org.il>")
    assert Settings(**base, **ok).deployment_errors() == []


def test_deployment_requires_real_smtp_from():
    # FIX20 (#252, החלטה 942): בלי SMTP_FROM המיילים היו יוצאים מכתובת הדוגמה
    base = dict(app_env="production", jwt_secret="x" * 40, frontend_url="https://a", cors_origins="https://a",
                email_backend="smtp", smtp_host="smtp.x", smtp_password="p")
    for bad in ("", "exams@example.org", "מערכת <exams@example.org>"):
        assert any("SMTP_FROM" in e for e in Settings(**base, smtp_from=bad).deployment_errors()), bad
    # עם console, או מקומית, אין חובה
    assert Settings(**{**base, "email_backend": "console"}, smtp_from="").deployment_errors() == []
    assert Settings(**{**base, "app_env": "local"}, smtp_from="").deployment_errors() == []


# ---- מימוש SMTP (מול שרת מדומה) ----

class FakeSMTP:
    instances: list = []

    def __init__(self, host, port, timeout=None, local_hostname=None):
        self.host, self.port, self.timeout, self.local_hostname = host, port, timeout, local_hostname
        self.calls, self.messages = [], []
        FakeSMTP.instances.append(self)

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def starttls(self):
        self.calls.append("starttls")

    def login(self, user, password):
        self.calls.append(("login", user, password))

    def send_message(self, msg):
        self.messages.append(msg)


@pytest.fixture
def fake_smtp(monkeypatch):
    FakeSMTP.instances = []
    monkeypatch.setattr(smtplib, "SMTP", FakeSMTP)
    monkeypatch.setattr(smtplib, "SMTP_SSL", FakeSMTP)
    for k, v in dict(email_backend="smtp", smtp_host="smtp.test", smtp_port=587, smtp_user="u",
                     smtp_password="p", smtp_from="exams@example.org", smtp_ssl=False, smtp_starttls=True).items():
        monkeypatch.setattr(settings, k, v)
    return FakeSMTP


def test_smtp_sends_multipart_with_hebrew_subject(fake_smtp):
    title = "שינוי מועד במתמטיקה"
    SmtpEmail().send("a@example.org", title, render_email(title, "גוף", "/x"), render_email_text(title, "גוף", "/x"))
    [conn] = fake_smtp.instances
    assert (conn.host, conn.port) == ("smtp.test", 587)
    assert conn.calls == ["starttls", ("login", "u", "p")]
    [msg] = conn.messages
    assert msg["To"] == "a@example.org" and msg["Subject"] == title
    assert "exams@example.org" in msg["From"]
    assert msg.get_content_type() == "multipart/alternative"
    plain = msg.get_body(("plain",)).get_content()
    html = msg.get_body(("html",)).get_content()
    assert "גוף" in plain and 'dir="rtl"' in html


def test_smtp_ssl_and_no_starttls(fake_smtp, monkeypatch):
    monkeypatch.setattr(settings, "smtp_ssl", True)
    monkeypatch.setattr(settings, "smtp_port", 465)
    monkeypatch.setattr(settings, "smtp_user", None)
    SmtpEmail().send("a@example.org", "נ", "<p>x</p>", "x")
    [conn] = fake_smtp.instances
    assert conn.port == 465 and conn.calls == []


# ---- התבנית ----

def test_template_rtl_hebrew_link_and_escaping(monkeypatch):
    monkeypatch.setattr(settings, "frontend_url", "https://exams.example.org/")
    out = render_email("כותרת <b>", "שורה 1\nשורה <2>", "/events/5")
    assert out.startswith('<div dir="rtl" lang="he"') and "text-align:right" in out
    assert "<h2" in out and "כותרת &lt;b&gt;" in out
    assert "שורה 1<br>שורה &lt;2&gt;" in out
    assert '<a href="https://exams.example.org/events/5">כניסה למערכת</a>' in out
    assert "<b>" not in out


@pytest.mark.parametrize("raw", ["exam-web.onrender.com", "exam-web.onrender.com/", " exam-web.onrender.com "])
def test_email_link_gets_https_when_frontend_url_is_a_bare_host(monkeypatch, raw):
    # FIX20 (#252, החלטה 940): Render מעביר ב-FRONTEND_URL שם מארח בלי סכמה
    monkeypatch.setattr(settings, "frontend_url", raw)
    assert '<a href="https://exam-web.onrender.com/events/5">' in render_email("כותרת", None, "/events/5")
    assert 'href="https://exam-web.onrender.com/"' in render_email("כותרת", None, None)
    assert "כניסה למערכת: https://exam-web.onrender.com/events/5" in render_email_text("כותרת", None, "events/5")


def test_email_link_keeps_explicit_http_localhost(monkeypatch):
    monkeypatch.setattr(settings, "frontend_url", "http://localhost:5173/")
    assert 'href="http://localhost:5173/events/5"' in render_email("כותרת", None, "/events/5")


def test_template_without_link_points_to_system_root(monkeypatch):
    monkeypatch.setattr(settings, "frontend_url", "https://exams.example.org")
    assert 'href="https://exams.example.org/"' in render_email("כותרת", None, None)
    text = render_email_text("כותרת", None, "events/5")
    assert text.splitlines()[0] == "כותרת"
    assert "כניסה למערכת: https://exams.example.org/events/5" in text


# ---- Brevo (smtp-relay.brevo.com:587, STARTTLS) מול SMTP מדומה ----

def _brevo(monkeypatch):
    for k, v in dict(email_backend="smtp", smtp_host="smtp-relay.brevo.com", smtp_port=587,
                     smtp_user="login@brevo.test", smtp_password="xsmtpsib-secret-key-123",
                     smtp_from="מוסד הלימוד <exams@school.org.il>", smtp_ssl=False, smtp_starttls=True,
                     smtp_timeout=20).items():
        monkeypatch.setattr(settings, k, v)


def _addr(value):
    from email.utils import parseaddr
    return parseaddr(str(value))[1]


def test_brevo_flow_starttls_login_and_hebrew_utf8(fake_smtp, monkeypatch):
    _brevo(monkeypatch)
    title = "תזכורת: מבחן בהלכה"
    SmtpEmail().send("a@example.org", title, render_email(title, "שלום\nגוף", "/x"),
                     render_email_text(title, "שלום\nגוף", "/x"))
    [conn] = fake_smtp.instances
    assert (conn.host, conn.port, conn.timeout) == ("smtp-relay.brevo.com", 587, 20)
    assert conn.calls == ["starttls", ("login", "login@brevo.test", "xsmtpsib-secret-key-123")]
    [msg] = conn.messages
    head = msg.as_bytes().split(b"\n\n")[0].lower()
    assert b"=?utf-8?" in head  # נושא ושם שולחת מקודדים
    assert msg["Subject"] == title
    assert _addr(msg["From"]) == "exams@school.org.il" and "מוסד הלימוד" in msg["From"]
    assert msg["Date"] and msg["Message-ID"].endswith("@school.org.il>")
    assert msg.get_body(("plain",)).get_content().startswith(title)
    html_part = msg.get_body(("html",))
    assert html_part.get_content_charset() == "utf-8" and 'dir="rtl"' in html_part.get_content()


@pytest.mark.parametrize("exc", [
    smtplib.SMTPAuthenticationError(535, b"5.7.8 Authentication failed"),
    smtplib.SMTPSenderRefused(553, b"sender not verified", "exams@school.org.il"),
    smtplib.SMTPServerDisconnected("gone"),
    TimeoutError("timed out"),
    OSError("network down"),
])
def test_brevo_failures_do_not_raise_and_are_recorded_failed(db, monkeypatch, exc):
    _brevo(monkeypatch)

    class Boom(FakeSMTP):
        def login(self, user, password):
            raise exc
    monkeypatch.setattr(smtplib, "SMTP", Boom)
    subject = "כשל " + uuid4().hex[:6]
    assert send_email(db, "a@example.org", subject, render_email(subject, None, None)) == "failed"
    db.flush()
    assert db.query(EmailOutbox).filter_by(subject=subject).one().status == "failed"
    db.rollback()


def test_connection_failure_does_not_raise(db, monkeypatch):
    _brevo(monkeypatch)

    def refuse(*a, **kw):
        raise ConnectionRefusedError("refused")
    monkeypatch.setattr(smtplib, "SMTP", refuse)
    assert send_email(db, "a@example.org", "x", "<p>x</p>") == "failed"
    db.rollback()


def test_failure_log_never_contains_secret(db, monkeypatch):
    _brevo(monkeypatch)
    logged = []
    monkeypatch.setattr(notify_mod.log, "warning", lambda msg, *args: logged.append(msg % args))

    class Leaky(FakeSMTP):
        def login(self, user, password):
            raise smtplib.SMTPAuthenticationError(535, f"bad key {password} for {user}".encode())
    monkeypatch.setattr(smtplib, "SMTP", Leaky)
    assert send_email(db, "a@example.org", "x", "<p>x</p>") == "failed"
    assert logged and "SMTPAuthenticationError" in logged[0]
    assert "xsmtpsib-secret-key-123" not in logged[0] and "login@brevo.test" not in logged[0]
    db.rollback()


def test_smtp_env_vars_are_read(monkeypatch):
    for k, v in dict(EMAIL_BACKEND="smtp", SMTP_HOST="smtp-relay.brevo.com", SMTP_PORT="587", SMTP_USER="u",
                     SMTP_PASSWORD="k", SMTP_FROM="a@b.org", SMTP_STARTTLS="1", SMTP_SSL="0").items():
        monkeypatch.setenv(k, v)
    s = Settings()
    assert (s.email_backend, s.smtp_host, s.smtp_port, s.smtp_user, s.smtp_password, s.smtp_from) == \
        ("smtp", "smtp-relay.brevo.com", 587, "u", "k", "a@b.org")
    assert s.smtp_starttls and not s.smtp_ssl


def test_helo_name_comes_from_sender_domain_not_machine_name(fake_smtp, monkeypatch):
    """שם מחשב בעברית שבר את smtplib (idna) ב-Windows: שם ה-EHLO נקבע מדומיין השולח."""
    _brevo(monkeypatch)
    SmtpEmail().send("a@example.org", "x", "<p>x</p>", "x")
    assert fake_smtp.instances[-1].local_hostname == "school.org.il"
