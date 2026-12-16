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


def test_failed_makeup_reminder_marks_call_failed(tx, flaky):
    """צינתוק לפני מבחן השלמה שנכשל פעמיים מסומן failed ולא sent."""
    from datetime import timedelta

    from app.clock import today
    from app.models import Call
    from app.services import makeup

    flaky.fail_times = 5
    call = tx.query(Call).filter(Call.items.any()).first()
    if call is None:
        pytest.skip("אין צינתוק בנתוני הדמו")
    for it in call.items:
        it.cancelled = False
    call.status = "scheduled"
    call.send_date = today() - timedelta(days=1)
    tx.flush()
    commit = tx.commit
    tx.commit = tx.flush  # run_calls עושה commit; כאן רוצות להשאיר הכול בטרנזקציה של הבדיקה
    try:
        res = makeup.run_calls(tx)
    finally:
        tx.commit = commit
    assert res["failed"] >= 1
    assert call.status == "failed"
    assert tx.query(CallLog).filter_by(ref=f"call-{call.id}", status=voice.FAILED).count() == 1


def test_scheduled_call_status_is_refreshed_from_provider(tx, flaky, monkeypatch):
    """שיחה שתוזמנה לעתיד נשארת scheduled, ומתעדכנת לפי מה שהספק מדווח. failed מדווח למזכירות."""
    from datetime import timedelta

    from app.clock import now

    st = _student(tx)
    voice.place_call(tx, st.phone, "טקסט", ref="call-later", student_id=st.id, at=now() + timedelta(hours=3))
    row = tx.query(CallLog).filter_by(ref="call-later").one()
    assert row.status == voice.SCHEDULED and row.provider == "flaky"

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
