"""ספק שיחות (צינתוק): ממשק, מימוש דמה, רישום, ניסיון חוזר ודיווח למזכירות (issue #17, SH-06)."""
from datetime import timedelta

import pytest

from app.clock import now, today
from app.config import settings
from app.integrations import voice as vp
from app.models import Call, CallItem, CallLog, History, Notification, Student, StudentStatus
from app.services import makeup as mk
from app.services.notify import notify, secretaries
from app.services.voice import place_call, refresh_calls


class ScriptedProvider(vp.VoiceProvider):
    """מתאם לבדיקות: כל schedule_call מחזיר את הסטטוס הבא ברשימה (או זורק שגיאה)."""
    name = "scripted"

    def __init__(self, *outcomes):
        self.outcomes = list(outcomes)
        self.status: dict[str, str] = {}
        self.sent: list[tuple] = []

    def schedule_call(self, phone, message, at):
        out = self.outcomes.pop(0) if self.outcomes else vp.SENT
        if out == "error":
            raise vp.VoiceProviderError("provider down")
        ref = f"s-{len(self.sent)}"
        self.sent.append((phone, message, at))
        self.status[ref] = out
        return ref

    def get_status(self, provider_ref):
        return self.status[provider_ref]


@pytest.fixture()
def provider():
    holder = {}

    def use(*outcomes):
        holder["p"] = ScriptedProvider(*outcomes)
        vp.set_provider(holder["p"])
        return holder["p"]
    yield use
    vp.set_provider(None)


@pytest.fixture()
def student(db):
    return db.query(Student).filter(Student.phone.isnot(None), Student.status != StudentStatus.graduate).first()


def _failed_alerts(db, row):
    return db.query(Notification).filter_by(kind="call_failed", ref_type="call_log", ref_id=row.id).all()


# ---------- ממשק ומימוש דמה ----------

def test_interface_is_abstract_and_dummy_is_default():
    with pytest.raises(TypeError):
        vp.VoiceProvider()  # type: ignore[abstract]
    assert settings.caller_backend == "dummy"
    p = vp.get_provider()
    assert isinstance(p, vp.DummyVoiceProvider) and isinstance(p, vp.VoiceProvider)


def test_dummy_schedules_and_reports_status():
    p = vp.DummyVoiceProvider()
    ref = p.schedule_call("050-1111111", "בדיקה", now())
    assert ref and p.get_status(ref) == vp.SENT
    p.fail_phones.add("050-2222222")
    assert p.get_status(p.schedule_call("050-2222222", "בדיקה", now())) == vp.FAILED


def test_unknown_backend_is_an_error(monkeypatch):
    monkeypatch.setattr(settings, "caller_backend", "nope")
    with pytest.raises(vp.VoiceProviderError):
        vp.get_provider()


# ---------- כל שיחה נרשמת ----------

def test_call_is_logged_with_who_when_what_status(db, student):
    at = now() + timedelta(hours=3)
    row = place_call(db, student.phone, "תזכורת למבחן השלמה", ref="test-1", student=student, at=at)
    assert row is not None and row.id
    assert (row.student_id, row.phone, row.text, row.scheduled_at) == (student.id, student.phone, "תזכורת למבחן השלמה", at)
    assert row.status == vp.SENT and row.attempts == 1
    assert row.provider == "dummy" and row.provider_ref.startswith("dummy-")
    db.rollback()


def test_no_phone_no_call(db):
    before = db.query(CallLog).count()
    assert place_call(db, None, "x") is None
    assert db.query(CallLog).count() == before


def test_notify_call_channel_logs_recipient(db):
    grad = db.query(Student).filter(Student.status == StudentStatus.graduate, Student.phone.isnot(None)).first()
    notify(db, grad, "test_grad", "הודעה לבוגרת", body="נוסח")
    row = db.query(CallLog).filter_by(student_id=grad.id, ref="test_grad").one()
    assert row.status == vp.SENT and "הודעה לבוגרת" in row.text
    db.rollback()


# ---------- כישלון: ניסיון חוזר אחד, ואז failed ודיווח למזכירות ----------

def test_one_retry_then_sent_without_alert(db, student, provider):
    p = provider(vp.FAILED, vp.SENT)
    row = place_call(db, student.phone, "נוסח", student=student)
    assert row.status == vp.SENT and row.attempts == 2 and len(p.sent) == 2
    assert _failed_alerts(db, row) == []
    db.rollback()


def test_second_failure_marks_failed_and_reports_to_secretaries(db, student, provider):
    p = provider(vp.FAILED, vp.FAILED, vp.SENT)
    row = place_call(db, student.phone, "נוסח", student=student)
    assert row.status == vp.FAILED and row.attempts == 2 and len(p.sent) == 2  # לא ניסיון שלישי
    alerted = {n.user_id for n in _failed_alerts(db, row)}
    assert alerted == {s.id for s in secretaries(db)} and alerted
    assert student.full_name in _failed_alerts(db, row)[0].title
    assert db.query(History).filter_by(entity_type="call_log", entity_id=row.id).count() == 1
    db.rollback()


def test_provider_error_counts_as_failed_attempt(db, student, provider):
    provider("error", "error")
    row = place_call(db, student.phone, "נוסח", student=student)
    assert row.status == vp.FAILED and row.attempts == 2 and row.error == "provider down"
    assert _failed_alerts(db, row)
    db.rollback()


def test_queued_call_is_refreshed_later(db, student, provider):
    p = provider(vp.QUEUED, vp.QUEUED)
    row = place_call(db, student.phone, "נוסח", student=student)
    assert row.status == vp.QUEUED
    db.commit()
    p.status[row.provider_ref] = vp.SENT
    refresh_calls(db)
    db.refresh(row)
    assert row.status == vp.SENT and row.attempts == 1
    # שיחה שנכשלה אצל הספק אחרי שהמתינה: ניסיון חוזר אחד
    row2 = place_call(db, student.phone, "נוסח", student=student)
    db.commit()
    p.status[row2.provider_ref] = vp.FAILED
    refresh_calls(db)
    db.refresh(row2)
    assert row2.attempts == 2 and row2.status == vp.SENT  # הניסיון החוזר הצליח


def test_makeup_call_marked_failed_when_provider_fails(db, provider):
    item = db.query(CallItem).join(Call).filter(CallItem.cancelled.is_(False)).first()
    if item is None:
        pytest.skip("אין צינתוק בנתוני הדמו")
    st = item.call.student
    call = Call(student_id=st.id, send_date=today(), coordinator_notified=True)
    call.items.append(CallItem(request_id=item.request_id))
    db.add(call)
    db.commit()
    provider(vp.FAILED, vp.FAILED)
    mk.run_calls(db)
    db.refresh(call)
    assert call.status == "failed"
    row = db.query(CallLog).filter_by(ref=f"call-{call.id}").one()
    assert row.student_id == st.id and row.status == vp.FAILED


# ---------- הרשאות: יומן השיחות ----------

@pytest.mark.parametrize("username,code", [("talmida", 403), ("sara", 200), ("rivka", 200), ("miriam", 200),
                                           ("hanhala", 200)])
def test_call_log_permissions(client, as_, username, code):
    r = client.get("/api/demo/outbox", headers=as_(username))
    assert r.status_code == code
    if code == 200:
        calls = r.json()["calls"]
        assert calls and {"to", "phone", "at", "text", "status", "attempts"} <= set(calls[0])


def test_call_log_requires_login(client):
    assert client.get("/api/demo/outbox").status_code == 401

