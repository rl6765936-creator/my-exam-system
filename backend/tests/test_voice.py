"""בדיקות לספק השיחות (משימה 016, SH-06; אפיון טכנולוגי §8.2 ו-§5.7)."""
import os

import pytest

from app.config import settings
from app.models import CallLog, Notification, Student, StudentStatus
from app.services import voice
from app.services.notify import notify, secretaries


class _FlakyProvider(voice.VoiceProvider):
    """ספק לבדיקות: נכשל במספר הניסיונות הראשונים שהוגדר, ואחר כך מצליח."""

    name = "flaky"
    fail_times = 0
    calls = 0

    def schedule_call(self, phone, message, at=None):
        type(self).calls += 1
        if type(self).calls <= type(self).fail_times:
            raise voice.VoiceError("הספק לא זמין")
        return f"flaky-{type(self).calls}"

    def get_status(self, provider_ref):
        return voice.SENT


@pytest.fixture()
def flaky(monkeypatch):
    """מחליף את הספק הפעיל בספק הבדיקות, ומחזיר אותו בסוף הבדיקה."""
    _FlakyProvider.calls = 0
    _FlakyProvider.fail_times = 0
    monkeypatch.setitem(voice.PROVIDERS, "flaky", _FlakyProvider)
    monkeypatch.setattr(settings, "caller_backend", "flaky")
    return _FlakyProvider


@pytest.fixture()
def tx(db):
    """כל בדיקה עובדת בתוך טרנזקציה שמתבטלת בסוף, כדי לא ללכלך את נתוני הדמו."""
    yield db
    db.rollback()


def _student(db) -> Student:
    return db.query(Student).filter(Student.phone.isnot(None)).first()


# ---------- ממשק מופשט אחד ומימוש דמה ----------

def test_dummy_is_default_provider_and_implements_interface():
    p = voice.provider()
    assert settings.caller_backend == "dummy"
    assert isinstance(p, voice.VoiceProvider)
    assert isinstance(p, voice.DummyVoiceProvider)
    ref = p.schedule_call("050-0000000", "בדיקה", None)
    assert ref.startswith("dummy-")
    assert p.get_status(ref) == voice.SENT


def test_abstract_interface_cannot_be_used_directly():
    with pytest.raises(TypeError):
        voice.VoiceProvider()  # type: ignore[abstract]


def test_unknown_provider_is_an_error(monkeypatch):
    monkeypatch.setattr(settings, "caller_backend", "no-such-provider")
    with pytest.raises(RuntimeError):
        voice.provider()


# ---------- כל שיחה נרשמת: למי, מתי, מה, סטטוס ----------

def test_call_is_logged_with_recipient_time_text_and_status(tx):
    st = _student(tx)
    status = voice.place_call(tx, st.phone, "תזכורת למבחן השלמה", ref="call-test", student_id=st.id)
    assert status == voice.SENT
    row = tx.query(CallLog).filter_by(ref="call-test").one()
    assert row.phone == st.phone and row.student_id == st.id  # למי
    assert row.scheduled_at is not None and row.created_at is not None  # מתי
    assert row.text == "תזכורת למבחן השלמה"  # מה
    assert row.status == voice.SENT  # סטטוס
    assert row.provider == "dummy" and row.provider_ref.startswith("dummy-")
    assert row.attempts == 1 and row.error is None


def test_no_phone_means_no_call(tx):
    before = tx.query(CallLog).count()
    assert voice.place_call(tx, None, "טקסט") == voice.NO_PHONE
    assert voice.place_call(tx, "", "טקסט") == voice.NO_PHONE
    assert tx.query(CallLog).count() == before


def test_notify_call_channel_logs_the_student(tx):
    """בוגרת מקבלת כל הערוצים, כולל שיחה – והשיחה נרשמת עם התלמידה."""
    grad = tx.query(Student).filter(Student.status == StudentStatus.graduate, Student.phone.isnot(None)).first()
    notify(tx, grad, "test_grad_call", "שובצת למבחן השלמה", body="אנגלית, 1.1 בשעה 9:00")
    row = tx.query(CallLog).filter_by(ref="test_grad_call").one()
    assert row.student_id == grad.id and row.phone == grad.phone
    assert "שובצת למבחן השלמה" in row.text


# ---------- כישלון: ניסיון חוזר אחד, ואז failed ודיווח למזכירות ----------

def test_one_failure_then_retry_succeeds(tx, flaky):
    flaky.fail_times = 1
    st = _student(tx)
    assert voice.place_call(tx, st.phone, "טקסט", ref="call-retry", student_id=st.id) == voice.SENT
    row = tx.query(CallLog).filter_by(ref="call-retry").one()
    assert row.attempts == 2 and row.status == voice.SENT and row.error is None
    assert flaky.calls == 2


def test_two_failures_mark_failed_and_report_to_secretaries(tx, flaky):
    flaky.fail_times = 5
    st = _student(tx)
    assert voice.place_call(tx, st.phone, "טקסט", ref="call-fail", student_id=st.id) == voice.FAILED
    row = tx.query(CallLog).filter_by(ref="call-fail").one()
    assert row.status == voice.FAILED
    assert row.attempts == voice.MAX_ATTEMPTS == 2  # ניסיון חוזר אחד בלבד
    assert flaky.calls == 2
    assert "לא זמין" in row.error
    secs = secretaries(tx)
    assert secs
    for sec in secs:
        n = tx.query(Notification).filter_by(user_id=sec.id, kind="call_failed", ref_id=row.id).one()
        assert st.full_name in n.title


def test_scheduled_call_status_is_refreshed_from_provider(tx, flaky, monkeypatch):
    """שיחה שתוזמנה לעתיד נשארת scheduled, ומתעדכנת לפי מה שהספק מדווח. failed מדווח למזכירות."""
    from datetime import timedelta

    from app.clock import now

    st = _student(tx)
    voice.place_call(tx, st.phone, "טקסט", ref="call-later", student_id=st.id, at=now() + timedelta(hours=3))
    row = tx.query(CallLog).filter_by(ref="call-later").one()
    assert row.status == voice.SCHEDULED and row.provider == "flaky"
    monkeypatch.setattr(voice, "now", lambda: now() + timedelta(hours=4))
    monkeypatch.setattr(_FlakyProvider, "get_status", lambda self, ref: voice.SCHEDULED)
    assert voice.deliver_due(tx) == {"sent": 1, "failed": 0}
    row = tx.query(CallLog).filter_by(ref="call-later").one()
    assert row.provider_ref

    monkeypatch.setattr(_FlakyProvider, "get_status", lambda self, ref: voice.FAILED)
    assert voice.refresh_status(tx, row) == voice.FAILED
    tx.flush()
    assert tx.query(Notification).filter_by(kind="call_failed", ref_id=row.id).count() == len(secretaries(tx))
    # סטטוס סופי לא משתנה יותר
    assert voice.refresh_status(tx, row) == voice.FAILED


# ---------- הרשאות ----------

@pytest.mark.parametrize("username,code", [
    ("talmida", 403),  # תלמידה
    ("miriam", 200),  # מרכזת
    ("sara", 200),  # מזכירה
    ("rivka", 200),  # מזכירת-על
])
def test_call_log_permissions(client, as_, username, code):
    r = client.get("/api/demo/outbox", headers=as_(username))
    assert r.status_code == code
    if code == 200:
        for c in r.json()["calls"]:
            assert {"phone", "text", "at", "status", "attempts", "student"} <= c.keys()


# ---------- מיגרציה קדימה ואחורה ----------

def test_migration_downgrade_and_upgrade():
    from alembic import command
    from alembic.config import Config
    from sqlalchemy import inspect

    from app.db import engine

    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    cfg = Config(os.path.join(root, "alembic.ini"))
    cfg.set_main_option("script_location", os.path.join(root, "alembic"))
    command.downgrade(cfg, "e4d0e309436b")
    cols = {c["name"] for c in inspect(engine).get_columns("call_log")}
    assert "student_id" not in cols and "attempts" not in cols
    command.upgrade(cfg, "head")
    cols = {c["name"] for c in inspect(engine).get_columns("call_log")}
    assert {"student_id", "scheduled_at", "provider", "provider_ref", "attempts", "error", "updated_at"} <= cols


# ---- Twilio (HTTP ממוקם בלבד) ----
import httpx  # noqa: E402


@pytest.fixture()
def twilio(monkeypatch):
    monkeypatch.setattr(settings, "twilio_account_sid", "ACtest")
    monkeypatch.setattr(settings, "twilio_auth_token", "tok")
    monkeypatch.setattr(settings, "twilio_from_number", "+15550001111")
    return voice.TwilioVoiceProvider()


def test_twilio_registered_and_requires_env(monkeypatch):
    assert voice.PROVIDERS["twilio"] is voice.TwilioVoiceProvider
    monkeypatch.setattr(settings, "twilio_account_sid", None)
    with pytest.raises(voice.VoiceError):
        voice.TwilioVoiceProvider()


def test_twilio_schedule_call_posts_twiml(twilio, monkeypatch):
    seen = {}

    def fake_post(url, **kw):
        seen.update(url=url, **kw)
        return httpx.Response(201, json={"sid": "CA123"})

    monkeypatch.setattr(httpx, "post", fake_post)
    assert twilio.schedule_call("+972501234567", "שלום <b>") == "CA123"
    assert seen["url"].endswith("/Accounts/ACtest/Calls.json")
    assert seen["data"]["To"] == "+972501234567" and seen["data"]["From"] == "+15550001111"
    assert 'language="he-IL"' in seen["data"]["Twiml"] and "&lt;b&gt;" in seen["data"]["Twiml"]


def test_twilio_trial_error_is_clear(twilio, monkeypatch):
    monkeypatch.setattr(httpx, "post", lambda *a, **k: httpx.Response(
        400, json={"code": 21219, "message": "The number is unverified. Trial accounts may only call verified numbers"}))
    with pytest.raises(voice.VoiceError, match="21219"):
        twilio.schedule_call("+972501234567", "x")


def test_twilio_network_error_becomes_voice_error(twilio, monkeypatch):
    def boom(*a, **k):
        raise httpx.ConnectTimeout("t")

    monkeypatch.setattr(httpx, "post", boom)
    with pytest.raises(voice.VoiceError):
        twilio.schedule_call("+972501234567", "x")


@pytest.mark.parametrize("tw,expected", [("queued", "scheduled"), ("ringing", "scheduled"), ("in-progress", "sent"),
                                          ("completed", "sent"), ("busy", "failed"), ("no-answer", "failed"),
                                          ("failed", "failed"), ("canceled", "failed")])
def test_twilio_status_mapping(twilio, monkeypatch, tw, expected):
    monkeypatch.setattr(httpx, "get", lambda *a, **k: httpx.Response(200, json={"status": tw}))
    assert twilio.get_status("CA1") == expected


def test_twilio_place_call_failure_marks_failed(db, twilio, monkeypatch):
    monkeypatch.setattr(settings, "caller_backend", "twilio")
    monkeypatch.setattr(httpx, "post", lambda *a, **k: httpx.Response(400, json={"code": 21219, "message": "unverified"}))
    assert voice.place_call(db, "+972501234567", "x") == voice.FAILED



# ---- Micropay (HTTP ממוקם בלבד) ----
@pytest.fixture()
def micropay(monkeypatch):
    monkeypatch.setattr(settings, "micropay_token", "SECRET-TOKEN-123")
    monkeypatch.setattr(settings, "micropay_from", "035555555")
    monkeypatch.setattr(settings, "micropay_voice", "female")
    monkeypatch.setattr(settings, "micropay_base_url", "https://mp.test")
    return voice.MicropayVoiceProvider()


def _mp_ok(task="34556"):
    return httpx.Response(200, json={"status": 1, "action": "sendvms", "message": "OK", "data": {"taskId": task}})


def test_micropay_registered_and_requires_env(monkeypatch):
    assert voice.PROVIDERS["micropay"] is voice.MicropayVoiceProvider
    monkeypatch.setattr(settings, "micropay_token", None)
    monkeypatch.setattr(settings, "micropay_from", "035555555")
    with pytest.raises(voice.VoiceError, match="MICROPAY_TOKEN"):
        voice.MicropayVoiceProvider()


def test_micropay_schedule_call_sends_hebrew_tts_as_json(micropay, monkeypatch):
    seen = {}

    def fake_post(url, **kw):
        seen.update(url=url, **kw)
        return _mp_ok()

    monkeypatch.setattr(httpx, "post", fake_post)
    assert micropay.schedule_call("+972-50-123-4567", "שלום & <b> 100%") == "34556"
    assert seen["url"] == "https://mp.test/extApi/scheduleVms.php"
    body = seen["json"]
    assert body["list"] == "0501234567" and body["from"] == "035555555"
    assert body["tts"] == "שלום & <b> 100%" and body["lang"] == "he" and body["gender"] == "female"
    assert "token" in body and "dh" not in body  # בלי פרמטרי תזמון של הספק
    assert seen["timeout"] and "SECRET" not in seen["url"]
    # הגוף ב-JSON תקין (UTF-8) והטקסט שורד סיבוב
    import json
    assert json.loads(httpx.Request("POST", "https://x", json=body).content)["tts"] == body["tts"]


def test_micropay_long_text_truncated_to_1000(micropay, monkeypatch):
    seen = {}
    monkeypatch.setattr(httpx, "post", lambda url, **kw: seen.update(kw) or _mp_ok())
    micropay.schedule_call("0501234567", "א" * 1500)
    assert len(seen["json"]["tts"]) == 1000


def test_micropay_api_error_response(micropay, monkeypatch):
    monkeypatch.setattr(httpx, "post", lambda *a, **k: httpx.Response(200, json={
        "status": 0, "message": "ERROR", "data": {"description": "from parameter, invalid caller number"}}))
    with pytest.raises(voice.VoiceError, match="invalid caller number") as ei:
        micropay.schedule_call("0501234567", "x")
    assert "SECRET" not in str(ei.value)


def test_micropay_not_enough_credit_is_error_even_with_status_1(micropay, monkeypatch):
    monkeypatch.setattr(httpx, "post", lambda *a, **k: httpx.Response(200, json={
        "status": 1, "message": "NOT_ENOUGH_CREDIT", "data": {}}))
    with pytest.raises(voice.VoiceError, match="NOT_ENOUGH_CREDIT"):
        micropay.schedule_call("0501234567", "x")


def test_micropay_text_error_response_hides_token(micropay, monkeypatch):
    monkeypatch.setattr(httpx, "post", lambda *a, **k: httpx.Response(200, text="ERROR --> bad SECRET-TOKEN-123"))
    with pytest.raises(voice.VoiceError) as ei:
        micropay.schedule_call("0501234567", "x")
    assert "SECRET-TOKEN-123" not in str(ei.value)


def test_micropay_network_error_becomes_voice_error(micropay, monkeypatch):
    def boom(*a, **k):
        raise httpx.ConnectTimeout("t https://mp.test SECRET-TOKEN-123")

    monkeypatch.setattr(httpx, "post", boom)
    with pytest.raises(voice.VoiceError) as ei:
        micropay.schedule_call("0501234567", "x")
    assert "SECRET" not in str(ei.value)


def test_micropay_invalid_phone_or_empty_text(micropay):
    with pytest.raises(voice.VoiceError):
        micropay.schedule_call("12", "x")
    with pytest.raises(voice.VoiceError):
        micropay.schedule_call("0501234567", "  ")


@pytest.mark.parametrize("raw,expected", [
    ("+972501234567", "0501234567"), ("972-50-123-4567", "0501234567"), ("00972501234567", "0501234567"),
    ("050-123-4567", "0501234567"), ("(050) 123 4567", "0501234567"), ("501234567", "0501234567"),
    ("03-5555555", "035555555"), ("+97235555555", "035555555")])
def test_micropay_phone_normalization(raw, expected):
    assert voice.normalize_il_phone(raw) == expected


@pytest.mark.parametrize("raw", ["", "abc", "+1555000111", "05012", "0501234567890", "+972"])
def test_micropay_phone_normalization_rejects(raw):
    with pytest.raises(voice.VoiceError):
        voice.normalize_il_phone(raw)


def test_micropay_hidden_sender_allowed_only_for_from():
    assert voice.normalize_il_phone("0", allow_hidden=True) == "0"
    with pytest.raises(voice.VoiceError):
        voice.normalize_il_phone("0")


@pytest.mark.parametrize("mp,expected", [
    ("pending", "scheduled"), ("running", "scheduled"), ("stop", "scheduled"), ("done", "sent"),
    ("empty", "failed"), ("cancel", "failed"), ("error", "failed"), ("noMsgLeft", "failed"),
    ("abort", "failed"), ("na", "failed"), ("something-new", "scheduled")])
def test_micropay_status_mapping(micropay, monkeypatch, mp, expected):
    seen = {}

    def fake_post(url, **kw):
        seen.update(url=url, **kw)
        return httpx.Response(200, json={"status": 1, "message": "OK", "data": {"taskStatus": mp}})

    monkeypatch.setattr(httpx, "post", fake_post)
    assert micropay.get_status("34556") == expected
    assert seen["url"] == "https://mp.test/extApi/taskStatus.php" and seen["json"]["tid"] == "34556"


def test_micropay_status_errors_stay_scheduled(micropay, monkeypatch):
    def boom(*a, **k):
        raise httpx.ReadTimeout("t")

    monkeypatch.setattr(httpx, "post", boom)
    assert micropay.get_status("1") == "scheduled"
    monkeypatch.setattr(httpx, "post", lambda *a, **k: httpx.Response(500, text="oops"))
    assert micropay.get_status("1") == "scheduled"


def test_micropay_place_call_success_and_failure(db, micropay, monkeypatch):
    monkeypatch.setattr(settings, "caller_backend", "micropay")

    def fake_post(url, **kw):
        if url.endswith("scheduleVms.php"):
            return _mp_ok("77")
        return httpx.Response(200, json={"status": 1, "message": "OK", "data": {"taskStatus": "pending"}})

    monkeypatch.setattr(httpx, "post", fake_post)
    assert voice.place_call(db, "0501234567", "x") == voice.SCHEDULED
    monkeypatch.setattr(httpx, "post", lambda *a, **k: httpx.Response(200, json={
        "status": 0, "message": "ERROR", "data": {"description": "bad"}}))
    assert voice.place_call(db, "0501234567", "x") == voice.FAILED
    entry = db.query(CallLog).order_by(CallLog.id.desc()).first()
    assert entry.attempts == 2 and "SECRET" not in (entry.error or "")


def test_micropay_token_never_logged(micropay, monkeypatch, caplog):
    import logging
    caplog.set_level(logging.DEBUG)
    monkeypatch.setattr(httpx, "post", lambda *a, **k: httpx.Response(500, text="boom SECRET-TOKEN-123"))
    with pytest.raises(voice.VoiceError):
        micropay.schedule_call("0501234567", "x")
    micropay.get_status("1")
    assert "SECRET-TOKEN-123" not in caplog.text


def test_micropay_deployment_errors(monkeypatch):
    monkeypatch.setattr(settings, "app_env", "production")
    monkeypatch.setattr(settings, "caller_backend", "micropay")
    monkeypatch.setattr(settings, "micropay_token", None)
    monkeypatch.setattr(settings, "micropay_from", None)
    errs = " ".join(settings.deployment_errors())
    assert "MICROPAY_TOKEN" in errs and "MICROPAY_FROM" in errs
    monkeypatch.setattr(settings, "micropay_token", "t")
    monkeypatch.setattr(settings, "micropay_from", "035555555")
    assert "MICROPAY" not in " ".join(settings.deployment_errors())
    monkeypatch.setattr(settings, "micropay_voice", "robot")
    assert "MICROPAY_VOICE" in " ".join(settings.deployment_errors())


# ---- שיחות מתוזמנות (deliver_due) ----
def _later_clock(monkeypatch, hours):
    from datetime import timedelta

    from app.clock import now as real_now
    monkeypatch.setattr(voice, "now", lambda: real_now() + timedelta(hours=hours))


def test_future_call_is_stored_not_sent(tx, flaky):
    from datetime import timedelta

    from app.clock import now
    st = _student(tx)
    assert voice.place_call(tx, st.phone, "t", ref="c-fut", student_id=st.id, at=now() + timedelta(hours=2)) == voice.SCHEDULED
    row = tx.query(CallLog).filter_by(ref="c-fut").one()
    assert row.provider_ref is None and row.attempts == 0 and _FlakyProvider.calls == 0
    assert voice.deliver_due(tx) == {"sent": 0, "failed": 0}  # עוד לא הגיע הזמן
    assert _FlakyProvider.calls == 0


def test_past_or_none_at_goes_immediately(tx, flaky):
    from datetime import timedelta

    from app.clock import now
    st = _student(tx)
    assert voice.place_call(tx, st.phone, "t", ref="c-past", at=now() - timedelta(minutes=1)) == voice.SENT
    assert voice.place_call(tx, st.phone, "t", ref="c-none") == voice.SENT
    assert _FlakyProvider.calls == 2


def test_due_call_sent_once_even_if_job_runs_twice(tx, flaky, monkeypatch):
    from datetime import timedelta

    from app.clock import now
    st = _student(tx)
    voice.place_call(tx, st.phone, "t", ref="c-once", at=now() + timedelta(hours=1))
    _later_clock(monkeypatch, 2)
    assert voice.deliver_due(tx)["sent"] >= 1
    calls = _FlakyProvider.calls
    assert voice.deliver_due(tx) == {"sent": 0, "failed": 0}
    assert _FlakyProvider.calls == calls
    assert tx.query(CallLog).filter_by(ref="c-once").one().provider_ref


def test_due_call_retry_then_failed_notifies(tx, flaky, monkeypatch):
    from datetime import timedelta

    from app.clock import now
    _FlakyProvider.fail_times = 99
    st = _student(tx)
    voice.place_call(tx, st.phone, "t", ref="c-fail", student_id=st.id, at=now() + timedelta(hours=1))
    _later_clock(monkeypatch, 2)
    assert voice.deliver_due(tx)["failed"] >= 1
    row = tx.query(CallLog).filter_by(ref="c-fail").one()
    assert row.status == voice.FAILED and row.attempts == 2
    assert tx.query(Notification).filter_by(kind="call_failed", ref_id=row.id).count() == len(secretaries(tx))
