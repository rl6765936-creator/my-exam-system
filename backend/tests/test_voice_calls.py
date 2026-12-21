"""צינתוק לפני מבחן השלמה (#159, M6): יצירה ושליחה (041), התראה וביטול על ידי המרכזת (042).
עסקי §7.1.6 ו-§7.2.3, טכנולוגי §4.6, §5.7, §6; הצעת האפיון 18.12 §6.4. בדיקות עם ספק מדומה ושעון מזויף."""
from datetime import datetime, time, timedelta

import pytest

from app import clock
from app.clock import today
from app.models import (
    AttStatus, CallLog, Debt, MakeupSlot, MRStatus, Notification, VoiceCall, VoiceCallItem,
    VoiceCallKind, VoiceCallStatus,
)
from app.services import app_settings, bus, jobs, voice, voice_calls
from app.services import makeup as mk
from app.services import makeup_placement as placement
from app.services.coordinator_prefs import set_values
from app.services.notify import secretaries
from app.services.school_calendar import SchoolDays
from tests.test_makeup_duties import COORD, OTHER_COORD, SEC, _approved_exam, _duties, _user

PHONE = "050-1234567"


class RecordingProvider(voice.VoiceProvider):
    """ספק מדומה: רושם כל שיחה שהתבקשה. fail = כמה פעמים להיכשל לפני שמצליח."""
    name = "recording"
    sent: list[tuple[str, str]] = []
    fail = 0

    def schedule_call(self, phone, message, at=None):
        if type(self).fail > 0:
            type(self).fail -= 1
            raise voice.VoiceError("הספק לא זמין")
        type(self).sent.append((phone, message))
        return f"rec-{len(type(self).sent)}"

    def get_status(self, provider_ref):
        return voice.SENT


@pytest.fixture()
def fake(monkeypatch):
    from app.config import settings
    RecordingProvider.sent, RecordingProvider.fail = [], 0
    monkeypatch.setitem(voice.PROVIDERS, "recording", RecordingProvider)
    monkeypatch.setattr(settings, "caller_backend", "recording")
    return RecordingProvider


@pytest.fixture()
def tx():
    """כל בדיקה בטרנזקציה חיצונית שמתבטלת בסוף (גם commit של הנקודות קצה הופך ל-savepoint)."""
    from sqlalchemy.orm import Session
    from app.db import engine
    conn = engine.connect()
    outer = conn.begin()
    s = Session(bind=conn, autoflush=False, expire_on_commit=False, join_transaction_mode="create_savepoint")
    # בדיקות אחרות (שמבצעות commit) משאירות צינתוקים מתוכננים לתלמידות הדמו: מתחילות מטבלה ריקה, בתוך הטרנזקציה
    s.query(VoiceCallItem).delete()
    s.query(VoiceCall).delete()
    s.flush()
    yield s
    s.close()
    outer.rollback()
    conn.close()


@pytest.fixture()
def api(tx):
    """נקודות הקצה עובדות על אותה טרנזקציה של הבדיקה."""
    from app.db import get_db
    from app.main import app

    def _db():
        yield tx
    app.dependency_overrides[get_db] = _db
    yield
    app.dependency_overrides.pop(get_db, None)


def _setting(monkeypatch, **over):
    real = app_settings.get

    def get(key, db=None):
        return over[key] if key in over else real(key, db)
    monkeypatch.setattr(voice_calls.app_settings, "get", get)


def _slot_date(db, days=10):
    """יום לימודים בעוד כ-days ימים, שבימים שלפניו אין חופשה (בחופשה הצינתוק זז לסוף החופשה, החלטה 1102)."""
    sd = SchoolDays(db)
    d = sd.next_school_day(today() + timedelta(days=days))
    for _ in range(60):
        prev = sd.add(d, -2)
        if all(g.weekday() in (4, 5) or sd.is_school_day(g)
               for g in (prev + timedelta(days=i) for i in range(1, (d - prev).days))):
            return d
        d = sd.next_school_day(d + timedelta(days=1))
    return d


def _slot(db, subjects, day=None) -> MakeupSlot:
    slot = MakeupSlot(date=day or _slot_date(db), time=time(10, 0), created_by_id=_user(db, SEC).id)
    slot.subjects = list(subjects)
    db.add(slot)
    db.flush()
    return slot


def _place_debt(db, d: Debt, slot: MakeupSlot):
    """משבצת חובה ליום: "לא עברה" כבר קיבלה בקשה (משובצת אוטומטית או ממתינה לבחירה, M4) – מעבירים אותה ליום."""
    sec = _user(db, SEC)
    mr = mk.active_request(d)
    if mr is None:
        return placement.request_makeup(db, d, slot, "מחלה", None, sec)
    if mr.status == MRStatus.placed:
        if mr.slot_id != slot.id:
            placement._move(db, mr, slot, sec, "בדיקה")
    else:
        placement.pick(db, mr, slot, sec)
    db.flush()
    return mr


def _placed(db, statuses=(AttStatus.failed,), coordinator=COORD, slot=None, students=None):
    """מבחן שעבר, חובה ("לא עברה" – בלי אישור) ובקשה משובצת ליום השלמה. מחזיר (בקשה, תלמידה, יום)."""
    e, studs = _approved_exam(db, list(statuses), coordinator)
    st = studs[0]
    st.phone = PHONE
    (d,) = _duties(db, e, st)
    slot = slot or _slot(db, [e.subject])
    if e.subject not in slot.subjects:
        slot.subjects.append(e.subject)
    mr = _place_debt(db, d, slot)
    db.flush()
    assert mr.status == MRStatus.placed
    return mr, st, slot


def _calls(db, student, status=None):
    q = db.query(VoiceCall).filter_by(student_id=student.id)
    return q.filter_by(status=status).all() if status else q.all()


def _call_of(db, mr):
    """הצינתוק האחרון של הבקשה (גם אם בוטל). שיבוץ שהוחלף משאיר מאחוריו צינתוק מבוטל."""
    db.flush()
    item = db.query(VoiceCallItem).filter_by(request_id=mr.id).order_by(VoiceCallItem.id.desc()).first()
    return item.call if item else None


def _live(call):
    return [i for i in call.items if not i.cancelled]


# ---------------- 041: יצירה ----------------

def test_call_is_created_with_placement_one_school_day_before(tx):
    mr, st, slot = _placed(tx)
    call = _call_of(tx, mr)
    assert call.status == VoiceCallStatus.planned and call.kind == VoiceCallKind.reminder
    assert call.send_date == SchoolDays(tx).add(slot.date, -1)  # יום לימודים לפני, ברירת המחדל
    assert call.request_ids == [mr.id]
    assert not call.send_morning and call.coordinator_notified_at is None


def test_call_before_a_sunday_exam_goes_out_on_a_school_day(tx):
    """"יום לפני" נספר בימי לימודים: למועד ביום ראשון הצינתוק לא יוצא בשבת אלא ביום הלימודים הקודם."""
    sd = SchoolDays(tx)
    sunday = next(d for d in (today() + timedelta(days=i) for i in range(10, 30)) if d.weekday() == 6
                  and sd.is_school_day(d))
    mr, st, slot = _placed(tx, slot=_slot(tx, [], sunday))
    call = _call_of(tx, mr)
    assert call.send_date.weekday() != 5 and sd.is_school_day(call.send_date)
    assert call.send_date == sd.add(sunday, -1)


# ---------------- FIX17 (#249): צינתוק "יום לפני" למועד אחרי שבת או חג ----------------

@pytest.fixture()
def rest_on(monkeypatch):
    from app.config import settings
    monkeypatch.setattr(settings, "rest_guard", True)


def _sunday_after_open_friday(db):
    """יום ראשון (יום לימודים) שיום הלימודים שלפניו הוא יום שישי, ויום חמישי לפניו גם יום לימודים."""
    sd = SchoolDays(db)
    return next(d for d in (today() + timedelta(days=i) for i in range(10, 120)) if d.weekday() == 6
                and sd.is_school_day(d) and sd.add(d, -1) == d - timedelta(days=2)
                and sd.is_school_day(d - timedelta(days=3)))


def test_call_before_a_sunday_exam_is_not_set_for_friday_evening(tx, rest_on):
    """בשחזור מ-#249: צינתוק לשישי ב-17:00 לא יוצא (המערכת סגורה מ-13:00). הוא נקבע ליום הפתוח הקודם (החלטה 930)."""
    from app.services import rest_days
    sunday = _sunday_after_open_friday(tx)
    mr, st, slot = _placed(tx, slot=_slot(tx, [], sunday))
    call = _call_of(tx, mr)
    assert call.send_date < sunday - timedelta(days=2) and not call.send_morning
    assert not rest_days.is_rest_time(tx, datetime.combine(call.send_date, time(17, 0)))


def _friday_call(tx):
    """צינתוק שנקבע ליום שישי ב-17:00 (נוצר לפני התיקון, או שובץ ביום שישי עצמו), והמרכזת כבר הותרעה."""
    sunday = _sunday_after_open_friday(tx)
    mr, st, slot = _placed(tx, slot=_slot(tx, [], sunday))
    call = _call_of(tx, mr)
    call.send_date = sunday - timedelta(days=2)
    _alerted(call, datetime.combine(call.send_date - timedelta(days=1), time(12, 0)))
    tx.flush()
    return mr, call, sunday


def test_call_missed_on_saturday_night_goes_out_at_seven_on_the_exam_morning(tx, fake, rest_on):
    """צינתוק של מוצאי שבת שלא יצא עד חצות (למשל ה-Worker היה למטה): לא בלילה, אלא ב-07:00 (voice.window_start),
    עוד לפני המבחן (החלטות 931, 1106)."""
    mr, call, sunday = _friday_call(tx)
    with clock.frozen(datetime.combine(sunday, time(6, 59))):
        out = voice_calls.dispatch(tx)
    assert out["expired"] == 0 and out["sent"] == 0 and call.status == VoiceCallStatus.planned
    with clock.frozen(datetime.combine(sunday, time(7, 0))):
        assert voice_calls.dispatch(tx)["sent"] == 1
    assert call.status == VoiceCallStatus.sent and mr.debt.event.title in fake.sent[0][1]


def test_call_missed_because_of_shabbat_expires_after_the_exam_time(tx, fake, rest_on):
    mr, call, sunday = _friday_call(tx)
    with clock.frozen(datetime.combine(sunday, time(10, 0))):  # המועד ב-10:00
        assert voice_calls.dispatch(tx)["expired"] == 1
    assert call.status == VoiceCallStatus.cancelled and fake.sent == []


def test_call_missed_on_an_open_day_goes_out_as_soon_as_possible_before_midnight(tx, fake, rest_on):
    """צינתוק שהוחמץ ביום רגיל (ה-Worker היה למטה ב-17:00) יוצא ברגע שאפשר – גם אחרי voice.window_end, עד חצות
    (ההחלטה של רות, 1106)."""
    mr, call, sunday = _friday_call(tx)
    call.send_date = sunday - timedelta(days=3)  # יום חמישי
    with clock.frozen(datetime.combine(call.send_date, time(23, 30))):
        assert voice_calls.dispatch(tx)["sent"] == 1
    assert len(fake.sent) == 1


def test_call_missed_until_after_midnight_waits_for_seven(tx, fake, rest_on):
    """צינתוק שהוחמץ ולא יצא עד חצות: לא בלילה – למחרת מ-07:00 (voice.window_start), כל עוד המבחן לא התחיל."""
    mr, call, sunday = _friday_call(tx)
    call.send_date = sunday - timedelta(days=3)  # יום חמישי
    friday = sunday - timedelta(days=2)
    for hh in (time(0, 30), time(6, 59)):
        with clock.frozen(datetime.combine(friday, hh)):
            assert voice_calls.dispatch(tx)["sent"] == 0
    with clock.frozen(datetime.combine(friday, time(7, 0))):
        assert voice_calls.dispatch(tx)["sent"] == 1


def test_call_missed_before_shabbat_goes_out_an_hour_after_shabbat(tx, fake, rest_on):
    """צינתוק של יום חמישי שהוחמץ עד השבת (Worker שהיה למטה עד מוצאי שבת): גם הוא לא יוצא מיד בפתיחה, אלא שעה
    אחרי צאת השבת, כמו כל צינתוק של מוצאי שבת (החלטות 1106, 1107)."""
    mr, call, sunday = _friday_call(tx)
    call.send_date = sunday - timedelta(days=3)  # יום חמישי
    saturday = sunday - timedelta(days=1)
    with clock.frozen(datetime.combine(saturday, time(21, 30))):
        out = voice_calls.dispatch(tx)
        assert out["sent"] == 0 and out["waiting"] == 1
    with clock.frozen(datetime.combine(saturday, time(22, 0))):
        assert voice_calls.dispatch(tx)["sent"] == 1


@pytest.mark.parametrize("pref,morning,offset", [("2_days", False, -2), ("morning", True, 0)])
def test_call_timing_follows_the_request_timing(tx, pref, morning, offset):
    from app.models import CallPref
    e, (st,) = _approved_exam(tx, [AttStatus.failed])
    st.phone = PHONE
    (d,) = _duties(tx, e)
    slot = _slot(tx, [e.subject])
    mr = _place_debt(tx, d, slot)
    mr.call_pref = CallPref(pref)
    voice_calls.cancel_calls_for(tx, mr)
    voice_calls.schedule_call(tx, mr)
    (call,) = _calls(tx, st, VoiceCallStatus.planned)
    assert call.send_morning is morning
    assert call.send_date == SchoolDays(tx).add(slot.date, offset)


def test_two_exams_on_the_same_day_make_one_call(tx):
    mr1, st, slot = _placed(tx)
    e2, _ = _approved_exam(tx, [AttStatus.failed], OTHER_COORD)
    st2 = e2.participants[0].student
    # אותה תלמידה: חובה שנייה באותו מבחן-תלמידה
    (d2,) = _duties(tx, e2, st)
    slot.subjects.append(e2.subject)
    mr2 = _place_debt(tx, d2, slot)
    assert st2 is not None
    (call,) = _calls(tx, st, VoiceCallStatus.planned)
    assert sorted(call.request_ids) == sorted([mr1.id, mr2.id])


def test_default_off_or_coordinator_off_creates_no_call(tx, monkeypatch):
    _setting(monkeypatch, **{"voice.enabled_by_default": False})
    assert voice_calls.default_call_pref().value == "none"
    monkeypatch.undo()
    # מרכזת שכיבתה את הצינתוק בהגדרות האישיות (#185)
    coord = _user(tx, COORD)
    set_values(tx, coord, {"makeups.voice_reminder": False}, coord)
    mr, st, _slot_ = _placed(tx)
    assert _calls(tx, st) == []


def test_no_call_for_a_day_that_is_today(tx):
    e, (st,) = _approved_exam(tx, [AttStatus.failed])
    (d,) = _duties(tx, e)
    slot = _slot(tx, [e.subject], today())
    mr = _place_debt(tx, d, slot)
    assert mr.status == MRStatus.placed and _calls(tx, st, VoiceCallStatus.planned) == []


# ---------------- ביטול שיבוץ, חובה או שינוי יום ----------------

def test_cancelling_the_placement_cancels_the_call(tx):
    mr, st, _slot_ = _placed(tx)
    placement._cancel_placed(tx, mr, _user(tx, SEC), "ביטלה")
    call = _call_of(tx, mr)
    assert call.status == VoiceCallStatus.cancelled and call.cancelled_by_id is None
    assert all(i.cancelled for i in call.items)


def test_duty_closed_event_cancels_the_call(tx):
    """הצינתוק מחובר ל-bus.DutyClosed (נקודת ההרחבה, החלטה 303)."""
    mr, st, _slot_ = _placed(tx)
    coord = _user(tx, COORD)
    bus.publish(tx, bus.DutyClosed(debt=mr.debt, actor=coord))
    call = _call_of(tx, mr)
    assert call.status == VoiceCallStatus.cancelled and call.cancelled_by_id == coord.id


def test_cancelling_the_duty_cancels_the_call(tx):
    mr, st, _slot_ = _placed(tx)
    mk.cancel_debt(tx, mr.debt, _user(tx, COORD), "תיקון סטטוס")
    assert _calls(tx, st, VoiceCallStatus.planned) == []
    assert _call_of(tx, mr).status == VoiceCallStatus.cancelled


def test_moving_the_placement_moves_the_call(tx):
    mr, st, slot = _placed(tx)
    other = _slot(tx, [mr.debt.event.subject], SchoolDays(tx).add(slot.date, 5))
    placement._move(tx, mr, other, _user(tx, SEC), "החלפה")
    tx.flush()
    planned = _calls(tx, st, VoiceCallStatus.planned)
    assert [c.send_date for c in planned] == [SchoolDays(tx).add(other.date, -1)]
    assert _call_of(tx, mr).send_date == planned[0].send_date and len(planned) == 1
    assert len(_calls(tx, st, VoiceCallStatus.cancelled)) >= 1


# ---------------- 042: התראה למרכזת וביטול ----------------

def _alerts(db, user):
    return db.query(Notification).filter_by(user_id=user.id, kind="call_tomorrow").all()


def test_coordinator_is_alerted_a_day_before_sending_once(tx):
    mr, st, _slot_ = _placed(tx)
    call = _call_of(tx, mr)
    coord = _user(tx, COORD)
    before = len(_alerts(tx, coord))
    day_before = SchoolDays(tx).add(call.send_date, -1)
    with clock.frozen(datetime.combine(day_before, time(12, 0))):
        assert voice_calls.plan_tomorrow(tx)["alerted"] >= 1
        voice_calls.plan_tomorrow(tx)  # הרצה חוזרת: אותה התראה
    notes = _alerts(tx, coord)
    assert len(notes) == before + 1
    n = notes[-1]
    assert n.needs_action and n.link == "/coordinator/calls" and st.full_name in n.title
    assert n.ref_type == "voice_call" and n.ref_id == call.id
    assert call.coordinator_notified_at is not None
    assert tx.query(Notification).filter_by(student_id=st.id, kind="call_tomorrow").count() == 0


def test_call_far_in_the_future_is_not_alerted_yet(tx):
    mr, st, _slot_ = _placed(tx)
    voice_calls.plan_tomorrow(tx)
    call = _call_of(tx, mr)
    assert call.coordinator_notified_at is None


def test_cancelled_call_is_not_alerted_or_sent(tx, fake):
    mr, st, _slot_ = _placed(tx)
    call = _call_of(tx, mr)
    voice_calls.cancel_by_coordinator(tx, call, _user(tx, COORD))
    with clock.frozen(datetime.combine(call.send_date, time(18, 0))):
        voice_calls.plan_tomorrow(tx)
        assert voice_calls.dispatch(tx)["sent"] == 0
    assert fake.sent == [] and call.coordinator_notified_at is None


def test_coordinator_cancel_marks_who_and_does_not_notify_the_student(client, as_, tx, api):
    mr, st, _slot_ = _placed(tx)
    call = _call_of(tx, mr)
    notes_before = tx.query(Notification).filter_by(student_id=st.id).count()
    r = client.post(f"/api/voice-calls/{call.id}/cancel", headers=as_(COORD))
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "cancelled"
    tx.expire_all()
    call = tx.get(VoiceCall, call.id)
    assert call.status == VoiceCallStatus.cancelled
    assert call.cancelled_by_id == _user(tx, COORD).id and call.cancelled_at is not None
    assert all(i.cancelled and i.cancelled_by_id == call.cancelled_by_id for i in call.items)
    assert tx.query(Notification).filter_by(student_id=st.id).count() == notes_before
    assert client.post(f"/api/voice-calls/{call.id}/cancel", headers=as_(COORD)).status_code == 409


def test_cancel_permissions(client, as_, tx, api):
    mr, st, _slot_ = _placed(tx)
    call = _call_of(tx, mr)
    url = f"/api/voice-calls/{call.id}/cancel"
    assert client.post(url).status_code == 401
    for user, code in [("talmida", 403), (SEC, 403), ("rivka", 403), ("leah", 403), (OTHER_COORD, 403)]:
        assert client.post(url, headers=as_(user)).status_code == code, user
    assert client.post("/api/voice-calls/99999999/cancel", headers=as_(COORD)).status_code == 404


def test_coordinator_cancels_only_her_exam_in_a_shared_call(tx, fake):
    """שתי מרכזות, שיחה אחת: הביטול של אחת מוציא את המבחן שלה, והשיחה יוצאת עם המבחן של השנייה."""
    mr1, st, slot = _placed(tx, coordinator=COORD)
    e2, _ = _approved_exam(tx, [AttStatus.failed], OTHER_COORD)
    (d2,) = _duties(tx, e2, st)
    slot.subjects.append(e2.subject)
    mr2 = _place_debt(tx, d2, slot)
    (call,) = _calls(tx, st, VoiceCallStatus.planned)
    cancelled = voice_calls.cancel_by_coordinator(tx, call, _user(tx, COORD))
    assert [i.request_id for i in cancelled] == [mr1.id]
    assert call.status == VoiceCallStatus.planned and call.request_ids == [mr2.id]
    with clock.frozen(datetime.combine(call.send_date, time(18, 0))):
        voice_calls.plan_tomorrow(tx)
        voice_calls.dispatch(tx)  # מתריעה (שיחה שנוצרה היום)
    call.coordinator_notified_at = datetime.combine(call.send_date, time(9, 0))
    with clock.frozen(datetime.combine(call.send_date, time(18, 0))):
        assert voice_calls.dispatch(tx)["sent"] == 1
    assert len(fake.sent) == 1 and e2.title in fake.sent[0][1] and mr1.debt.event.title not in fake.sent[0][1]
    # מרכזת שאין לה מבחן בשיחה לא מבטלת
    assert voice_calls.cancel_by_coordinator(tx, call, _user(tx, "bracha")) == []


def test_list_shows_each_coordinator_only_her_own_exams(client, as_, tx, api):
    mr, st, _slot_ = _placed(tx, coordinator=COORD)
    mine = client.get("/api/voice-calls", headers=as_(COORD)).json()
    assert any(c["student"] == st.full_name and c["can_cancel"] for c in mine)
    other = client.get("/api/voice-calls", headers=as_(OTHER_COORD)).json()
    assert all(c["student"] != st.full_name for c in other)
    sec = client.get("/api/voice-calls", headers=as_(SEC)).json()
    row = next(c for c in sec if c["student"] == st.full_name)
    assert row["can_cancel"] is False and row["items"][0]["event"] == mr.debt.event.title
    assert client.get("/api/voice-calls", headers=as_("talmida")).status_code == 403
    assert client.get("/api/voice-calls").status_code == 401


# ---------------- שליחה ----------------

def _alerted(call, at: datetime):
    call.coordinator_notified_at = at


def test_dispatch_sends_through_the_provider_at_send_time(tx, fake):
    mr, st, _slot_ = _placed(tx)
    call = _call_of(tx, mr)
    _alerted(call, datetime.combine(call.send_date - timedelta(days=1), time(12, 0)))
    with clock.frozen(datetime.combine(call.send_date, time(16, 59))):
        assert voice_calls.dispatch(tx)["sent"] == 0  # עוד לא הגיעה השעה (voice.send_time = 17:00)
    with clock.frozen(datetime.combine(call.send_date, time(17, 1))):
        assert voice_calls.dispatch(tx)["sent"] == 1
        assert voice_calls.dispatch(tx)["sent"] == 0  # אידמפוטנטית
    assert call.status == VoiceCallStatus.sent and call.sent_at is not None
    assert fake.sent == [(PHONE, voice_calls.call_text(call))]
    assert mr.debt.event.title in fake.sent[0][1]
    log = tx.query(CallLog).filter_by(ref=f"call-{call.id}").one()
    assert call.provider_ref == log.provider_ref == "rec-1"


def test_morning_call_waits_for_the_morning_time(tx, fake):
    from app.models import CallPref
    e, (st,) = _approved_exam(tx, [AttStatus.failed])
    st.phone = PHONE
    (d,) = _duties(tx, e)
    slot = _slot(tx, [e.subject])
    mr = _place_debt(tx, d, slot)
    mr.call_pref = CallPref.morning
    voice_calls.cancel_calls_for(tx, mr)
    voice_calls.schedule_call(tx, mr)
    (call,) = _calls(tx, st, VoiceCallStatus.planned)
    _alerted(call, datetime.combine(slot.date - timedelta(days=1), time(12, 0)))
    with clock.frozen(datetime.combine(slot.date, time(7, 0))):
        assert voice_calls.dispatch(tx)["sent"] == 0
    with clock.frozen(datetime.combine(slot.date, time(7, 31))):
        assert voice_calls.dispatch(tx)["sent"] == 1


def test_late_call_waits_for_the_coordinator_alert_lead_time(tx, fake):
    """צינתוק שנוצר אחרי התכנון היומי: קודם התראה למרכזת, ורק אחרי voice.alert_lead_minutes – שליחה."""
    mr, st, _slot_ = _placed(tx)
    call = _call_of(tx, mr)
    coord = _user(tx, COORD)
    before = len(_alerts(tx, coord))
    t0 = datetime.combine(call.send_date, time(17, 5))
    with clock.frozen(t0):
        out = voice_calls.dispatch(tx)
        assert out["sent"] == 0 and out["waiting"] == 1
    assert len(_alerts(tx, coord)) == before + 1 and call.coordinator_notified_at == t0
    with clock.frozen(t0 + timedelta(minutes=61)):
        assert voice_calls.dispatch(tx)["sent"] == 1


def test_provider_failure_marks_failed_and_reports_to_the_secretaries(tx, fake):
    mr, st, _slot_ = _placed(tx)
    call = _call_of(tx, mr)
    _alerted(call, datetime.combine(call.send_date - timedelta(days=1), time(12, 0)))
    fake.fail = 5
    with clock.frozen(datetime.combine(call.send_date, time(17, 5))):
        assert voice_calls.dispatch(tx)["failed"] == 1
    assert call.status == VoiceCallStatus.failed and call.error
    for sec in secretaries(tx):
        assert tx.query(Notification).filter_by(user_id=sec.id, kind="call_failed").count() >= 1


def test_student_without_a_phone_is_a_failure_not_a_send(tx, fake):
    mr, st, _slot_ = _placed(tx)
    st.phone = None
    call = _call_of(tx, mr)
    _alerted(call, datetime.combine(call.send_date - timedelta(days=1), time(12, 0)))
    with clock.frozen(datetime.combine(call.send_date, time(17, 5))):
        out = voice_calls.dispatch(tx)
    assert out["failed"] == 1 and out["sent"] == 0 and call.status == VoiceCallStatus.failed
    assert "טלפון" in call.error and fake.sent == []


def test_call_for_a_day_that_has_passed_expires(tx, fake):
    mr, st, slot = _placed(tx)
    call = _call_of(tx, mr)
    _alerted(call, datetime.combine(call.send_date - timedelta(days=1), time(12, 0)))
    with clock.frozen(datetime.combine(slot.date + timedelta(days=1), time(9, 0))):
        assert voice_calls.dispatch(tx)["expired"] == 1
    assert call.status == VoiceCallStatus.cancelled and fake.sent == []


def test_daily_limit_holds_back_the_rest(tx, fake, monkeypatch):
    """המכסה היומית (⏳ שאלה ט4, הגדרה voice.daily_limit): מה שמעבר לה ממתין."""
    _setting(monkeypatch, **{"voice.daily_limit": 1})
    e, (st1, st2) = _approved_exam(tx, [AttStatus.failed, AttStatus.failed])
    slot = _slot(tx, [e.subject])
    for st in (st1, st2):
        st.phone = PHONE
        _place_debt(tx, _duties(tx, e, st)[0], slot)
    calls = [c for s in (st1, st2) for c in _calls(tx, s, VoiceCallStatus.planned)]
    assert len(calls) == 2
    for c in calls:
        _alerted(c, datetime.combine(c.send_date - timedelta(days=1), time(12, 0)))
    with clock.frozen(datetime.combine(calls[0].send_date, time(18, 0))):
        out = voice_calls.dispatch(tx)
    assert out["sent"] == 1 and out["over_limit"] == 1
    assert sorted(c.status.value for c in calls) == ["planned", "sent"]


# ---------------- סוף שנה ----------------

def test_year_end_call_lists_all_open_duties_once_per_year(tx, fake, monkeypatch):
    e1, (st,) = _approved_exam(tx, [AttStatus.absent])
    e2, _ = _approved_exam(tx, [AttStatus.absent], OTHER_COORD)
    (d2,) = _duties(tx, e2, st)
    st.phone = PHONE
    monkeypatch.setattr(voice_calls, "_year_last_school_day", lambda db, d: SchoolDays(db).add(d, 2))
    assert voice_calls.plan_year_end(tx)["year_end"] >= 1
    (call,) = _calls(tx, st, VoiceCallStatus.planned)
    assert call.kind == VoiceCallKind.year_end
    assert {i.debt_id for i in call.items} >= {d.id for d in _duties(tx, e1, st)} | {d2.id}  # ועוד חובות הדמו שלה
    assert e1.title in voice_calls.call_text(call) and e2.title in voice_calls.call_text(call)
    voice_calls.plan_year_end(tx)  # פעם אחת בשנה
    assert len(_calls(tx, st)) == 1
    with clock.frozen(datetime.combine(today(), time(18, 0))):
        voice_calls.dispatch(tx)
    assert call.status == VoiceCallStatus.sent and (PHONE, voice_calls.call_text(call)) in fake.sent
    # חובה שנסגרה לפני שיחת סוף שנה יוצאת – יוצאת בלי המבחן שלה (ראו הבדיקה הבאה)


def test_year_end_call_drops_a_duty_that_closes_and_respects_the_setting(tx, monkeypatch):
    e1, (st,) = _approved_exam(tx, [AttStatus.absent])
    st.phone = PHONE
    monkeypatch.setattr(voice_calls, "_year_last_school_day", lambda db, d: SchoolDays(db).add(d, 2))
    _setting(monkeypatch, **{"voice.year_end_enabled": False})
    voice_calls.plan_year_end(tx)
    assert _calls(tx, st) == []
    monkeypatch.undo()
    monkeypatch.setattr(voice_calls, "_year_last_school_day", lambda db, d: SchoolDays(db).add(d, 2))
    voice_calls.plan_year_end(tx)
    (call,) = _calls(tx, st, VoiceCallStatus.planned)
    (d,) = _duties(tx, e1, st)
    mk.cancel_debt(tx, d, _user(tx, COORD), "תיקון")
    tx.flush()
    gone = next(i for i in call.items if i.debt_id == d.id)
    assert gone.cancelled and "text" not in gone.cancel_reason
    assert e1.title not in voice_calls.call_text(call)


def test_year_end_is_quiet_before_the_end_of_the_year(tx):
    e, (st,) = _approved_exam(tx, [AttStatus.absent])
    voice_calls.plan_year_end(tx)  # היום רחוק מסוף השנה
    assert _calls(tx, st) == []


# ---------------- משימות מתוזמנות ----------------

def test_jobs_are_registered_and_run(tx, fake):
    import app.tasks  # noqa: F401
    reg = jobs.registry()
    assert reg["voice.plan_tomorrow"].daily_at is not None and reg["voice.dispatch"].every_minutes
    assert reg["voice.plan_tomorrow"].daily_time == time(12, 0)
    run = jobs.run_job("voice.plan_tomorrow", at=datetime.combine(today(), time(12, 0)))
    assert run.status == "ok", run.error
    run = jobs.run_job("voice.dispatch", at=datetime.combine(today(), time(17, 0)))
    assert run.status == "ok", run.error
    assert {"sent", "failed", "expired", "waiting", "over_limit"} <= run.result.keys()


def test_settings_are_registered_with_the_decided_defaults():
    got = {k: app_settings.REGISTRY[k].default for k in app_settings.REGISTRY if k.startswith("voice.")}
    assert got["voice.enabled_by_default"] is True and got["voice.default_timing"] == "1_day"
    assert got["voice.plan_time"] == "12:00" and got["voice.send_time"] == "17:00"
    assert got["voice.daily_limit"] is None  # ⏳ שאלה ט4: בלי הגבלה עד שתתקבל תשובה


def test_voice_call_cancel_is_recorded_in_history(client, as_, tx, api):
    from app.models import History
    mr, st, _slot_ = _placed(tx)
    call = _call_of(tx, mr)
    client.post(f"/api/voice-calls/{call.id}/cancel", headers=as_(COORD))
    tx.expire_all()
    h = tx.query(History).filter_by(entity_type="call", entity_id=call.id).order_by(History.id).all()
    assert [x.action for x in h][-2:] == ["ביטול צינתוק", "צינתוק בוטל"]
    assert h[-1].actor_id == _user(tx, COORD).id


# ---------------- חוסן השליחה, חלון שעות והגדרת המרכזת ----------------

def _two_due_calls(tx):
    e, (st1, st2) = _approved_exam(tx, [AttStatus.failed, AttStatus.failed])
    slot = _slot(tx, [e.subject])
    calls = []
    for st in (st1, st2):
        st.phone = PHONE
        mr = _place_debt(tx, _duties(tx, e, st)[0], slot)
        c = _call_of(tx, mr)
        _alerted(c, datetime.combine(c.send_date - timedelta(days=1), time(12, 0)))
        calls.append(c)
    tx.commit()
    return calls


def test_failure_in_a_later_call_does_not_resend_the_earlier_ones(tx, fake, monkeypatch):
    """כל שיחה נשמרת מיד: חריגה בשיחה השנייה לא מחזירה את הראשונה ל"מתוכננת" (אחרת הייתה יוצאת שוב כל 5 דקות)."""
    c1, c2 = _two_due_calls(tx)
    real = voice_calls.call_text
    monkeypatch.setattr(voice_calls, "call_text", lambda c: (_ for _ in ()).throw(RuntimeError("boom")) if c.id == c2.id else real(c))
    with clock.frozen(datetime.combine(c1.send_date, time(18, 0))):
        out = voice_calls.dispatch(tx)
        assert out["sent"] == 1 and out["failed"] == 1
        again = voice_calls.dispatch(tx)
    assert again["sent"] == 0 and len(fake.sent) == 1
    tx.expire_all()
    assert tx.get(VoiceCall, c1.id).status == VoiceCallStatus.sent
    assert tx.get(VoiceCall, c2.id).status == VoiceCallStatus.failed


def test_dispatching_twice_calls_the_provider_once(tx, fake):
    (c1, _c2) = _two_due_calls(tx)
    with clock.frozen(datetime.combine(c1.send_date, time(18, 0))):
        voice_calls.dispatch(tx)
        voice_calls.dispatch(tx)
    assert len(fake.sent) == 2


def test_no_calls_after_midnight_or_before_seven(tx, fake):
    """צינתוק שלא יצא עד חצות לא יוצא בלילה, אלא כשנפתח החלון (voice.window_start, 07:00; החלטות 734, 1106)."""
    mr, st, _slot_ = _placed(tx)
    call = _call_of(tx, mr)
    _alerted(call, datetime.combine(call.send_date - timedelta(days=1), time(12, 0)))
    nxt = call.send_date + timedelta(days=1)
    for hh in (time(0, 30), time(6, 59)):
        with clock.frozen(datetime.combine(nxt, hh)):
            assert voice_calls.dispatch(tx)["sent"] == 0
    assert fake.sent == []
    with clock.frozen(datetime.combine(nxt, time(7, 0))):
        assert voice_calls.dispatch(tx)["sent"] == 1


def test_call_not_sent_by_the_window_end_goes_out_until_midnight(tx, fake):
    """צינתוק של 17:00 שלא יצא עד 21:00 (voice.window_end) הוחמץ: יוצא ברגע שאפשר, עד חצות (החלטה 1106)."""
    mr, st, _slot_ = _placed(tx)
    call = _call_of(tx, mr)
    _alerted(call, datetime.combine(call.send_date - timedelta(days=1), time(12, 0)))
    with clock.frozen(datetime.combine(call.send_date, time(23, 59))):
        assert voice_calls.dispatch(tx)["sent"] == 1


def test_send_time_after_the_window_end_still_waits_for_the_morning(tx, fake, monkeypatch):
    """voice.window_end עדיין חל על השעה המתוכננת: שעת שליחה שהוגדרה אחרי סוף החלון לא יוצאת באותו ערב (734)."""
    _setting(monkeypatch, **{"voice.send_time": "22:00"})
    mr, st, _slot_ = _placed(tx)
    call = _call_of(tx, mr)
    _alerted(call, datetime.combine(call.send_date - timedelta(days=1), time(12, 0)))
    with clock.frozen(datetime.combine(call.send_date, time(22, 5))):
        assert voice_calls.dispatch(tx)["sent"] == 0
    with clock.frozen(datetime.combine(call.send_date + timedelta(days=1), time(7, 0))):
        assert voice_calls.dispatch(tx)["sent"] == 1


def test_coordinator_turning_the_setting_off_later_drops_her_exam(tx, fake):
    mr, st, _slot_ = _placed(tx)
    call = _call_of(tx, mr)
    coord = _user(tx, COORD)
    set_values(tx, coord, {"makeups.voice_reminder": False}, coord)
    with clock.frozen(datetime.combine(SchoolDays(tx).add(call.send_date, -1), time(12, 0))):
        voice_calls.plan_tomorrow(tx)
    assert call.status == VoiceCallStatus.cancelled and call.coordinator_notified_at is None
    with clock.frozen(datetime.combine(call.send_date, time(18, 0))):
        assert voice_calls.dispatch(tx)["sent"] == 0
    assert fake.sent == []


# ---------------- FIX37–40 (#290–#293): צינתוק שלא הולך לאיבוד ----------------

def _reschedule(db, mrs, at: datetime, prefs=None):
    """שיבוץ אמיתי דרך schedule_call ברגע `at` (שעון מזויף): מבטלות את הצינתוקים ומתזמנות מחדש, לפי הסדר."""
    from app.models import CallPref
    with clock.frozen(at):
        for mr in mrs:
            voice_calls.cancel_calls_for(db, mr)
        for i, mr in enumerate(mrs):
            if prefs and prefs[i]:
                mr.call_pref = CallPref(prefs[i])
            voice_calls.schedule_call(db, mr)
    db.flush()
    calls = {_call_of(db, mr) for mr in mrs}
    return calls.pop() if len(calls) == 1 else calls


def _second_exam(db, st, slot, coordinator=OTHER_COORD):
    e2, _ = _approved_exam(db, [AttStatus.failed], coordinator)
    (d2,) = _duties(db, e2, st)
    if e2.subject not in slot.subjects:
        slot.subjects.append(e2.subject)
    return _place_debt(db, d2, slot)


def _friday_placement(db, exam_time=time(8, 0)):
    sunday = _sunday_after_open_friday(db)
    slot = _slot(db, [], sunday)
    slot.time = exam_time
    mr, st, slot = _placed(db, slot=slot)
    return mr, st, sunday - timedelta(days=2), sunday


def test_friday_morning_placement_calls_an_hour_after_shabbat(tx, fake, rest_on):
    """#290: שובצה ביום שישי בבוקר למבחן ביום ראשון ב-08:00 – הצינתוק יוצא במוצאי שבת, שעה אחרי צאת השבת (22:00,
    החלטה 1107), והתצוגה מראה את המועד הזה."""
    from app.routers.voice_calls import _call_out
    mr, st, friday, sunday = _friday_placement(tx)
    saturday = friday + timedelta(days=1)
    call = _reschedule(tx, [mr], datetime.combine(friday, time(9, 0)))
    assert call.send_date == saturday and not call.send_morning
    assert voice_calls.send_at(tx, call) == datetime.combine(saturday, time(22, 0))  # rest.end_time + שעה
    assert voice_calls.planned_call_date(tx, mr) == saturday.isoformat()
    out = _call_out(tx, call, None)
    assert out["send_date"] == saturday.isoformat() and out["send_time"] == "22:00"
    coord = _user(tx, COORD)
    with clock.frozen(datetime.combine(friday, time(12, 0))):
        voice_calls.plan_tomorrow(tx)
    note = _alerts(tx, coord)[-1]
    assert voice_calls.fmt_date(saturday) in note.title and "במוצאי" in note.body and "22:00" in note.body
    for hh in (time(21, 4), time(21, 59)):  # המערכת פתוחה, אבל עוד לא עברה שעה מצאת השבת
        with clock.frozen(datetime.combine(saturday, hh)):
            assert voice_calls.dispatch(tx)["sent"] == 0
    # אחרי voice.window_end (21:00): צינתוק של מוצאי שבת יוצא עד חצות
    with clock.frozen(datetime.combine(saturday, time(22, 1))):
        assert voice_calls.dispatch(tx)["sent"] == 1
    assert call.status == VoiceCallStatus.sent and mr.debt.event.title in fake.sent[0][1]


def test_friday_placement_just_before_closing_calls_on_saturday_night_not_sunday(tx, fake, rest_on):
    """#290: שיבוץ ביום שישי ב-12:58, בלי התראה למרכזת לפני הסגירה – ההתראה יוצאת בפתיחה (21:00), והשיחה במוצאי
    שבת שעה אחרי צאת השבת, ולא ביום ראשון ב-07:30 (ההחלטה של רות, 1107)."""
    mr, st, friday, sunday = _friday_placement(tx)
    saturday = friday + timedelta(days=1)
    call = _reschedule(tx, [mr], datetime.combine(friday, time(12, 58)))
    assert call.coordinator_notified_at is None
    with clock.frozen(datetime.combine(saturday, time(21, 0))):
        out = voice_calls.dispatch(tx)
        assert out["alerted"] == 1 and out["sent"] == 0
    with clock.frozen(datetime.combine(saturday, time(22, 0))):
        assert voice_calls.dispatch(tx)["sent"] == 1
    assert call.status == VoiceCallStatus.sent


def test_friday_placement_after_daily_planning_alerts_before_shabbat(tx, fake, rest_on):
    """#290: שיבוץ ביום שישי אחרי plan_tomorrow – ההתראה למרכזת יוצאת עוד לפני 13:00, והשיחה במוצאי שבת."""
    mr, st, friday, sunday = _friday_placement(tx)
    call = _reschedule(tx, [mr], datetime.combine(friday, time(12, 30)))
    t = datetime.combine(friday, time(12, 35))
    with clock.frozen(t):
        assert voice_calls.dispatch(tx)["alerted"] == 1
    assert call.coordinator_notified_at == t
    with clock.frozen(datetime.combine(friday + timedelta(days=1), time(22, 3))):
        assert voice_calls.dispatch(tx)["sent"] == 1


def test_friday_placement_before_a_sunday_holiday_calls_when_the_holiday_ends(tx, fake, rest_on):
    """#290: שבת ואחריה חג ביום ראשון – הצינתוק למבחן ביום שני יוצא במוצאי החג, שעה אחרי צאתו."""
    from app.models import DayType
    from app.services.school_calendar import set_period
    sunday = _sunday_after_open_friday(tx)
    friday, monday = sunday - timedelta(days=2), sunday + timedelta(days=1)
    set_period(tx, sunday, sunday, DayType.holiday, "חג בדיקה FIX37", None)
    assert SchoolDays(tx).is_school_day(monday)
    mr, st, slot = _placed(tx, slot=_slot(tx, [], monday))
    call = _reschedule(tx, [mr], datetime.combine(friday, time(9, 0)))
    assert voice_calls.send_at(tx, call) == datetime.combine(sunday, time(22, 0))
    with clock.frozen(datetime.combine(friday, time(12, 0))):
        voice_calls.plan_tomorrow(tx)
    with clock.frozen(datetime.combine(friday + timedelta(days=1), time(22, 4))):
        assert voice_calls.dispatch(tx)["sent"] == 0  # מוצאי שבת: עוד חג
    with clock.frozen(datetime.combine(sunday, time(22, 4))):
        assert voice_calls.dispatch(tx)["sent"] == 1


def test_saturday_night_call_in_winter_goes_out_an_hour_after_the_system_opens(tx, fake, rest_on, monkeypatch):
    """#290: rest.end_time מוקדם (חורף, 17:30) – יוצא ב-18:30, שעה אחרי הפתיחה, לא מחכה ל-voice.send_time."""
    _setting(monkeypatch, **{"rest.end_time": "17:30"})
    mr, st, friday, sunday = _friday_placement(tx)
    saturday = friday + timedelta(days=1)
    call = _reschedule(tx, [mr], datetime.combine(friday, time(9, 0)))
    assert voice_calls.send_at(tx, call) == datetime.combine(saturday, time(18, 30))
    with clock.frozen(datetime.combine(friday, time(12, 0))):
        voice_calls.plan_tomorrow(tx)
    with clock.frozen(datetime.combine(saturday, time(17, 32))):
        assert voice_calls.dispatch(tx)["sent"] == 0
    with clock.frozen(datetime.combine(saturday, time(18, 32))):
        assert voice_calls.dispatch(tx)["sent"] == 1


def test_after_shabbat_delay_is_a_setting(tx, fake, rest_on, monkeypatch):
    """השעה אחרי צאת השבת היא voice.after_rest_delay_minutes (ברירת מחדל 60, החלטה 1107)."""
    assert app_settings.REGISTRY["voice.after_rest_delay_minutes"].default == 60
    _setting(monkeypatch, **{"voice.after_rest_delay_minutes": 30})
    mr, st, friday, sunday = _friday_placement(tx)
    call = _reschedule(tx, [mr], datetime.combine(friday, time(9, 0)))
    assert voice_calls.send_at(tx, call) == datetime.combine(friday + timedelta(days=1), time(21, 30))


def test_shabbat_ending_late_calls_at_seven_when_the_hour_after_passes_midnight(tx, fake, rest_on, monkeypatch):
    """rest.end_time מאוחר (23:30): שעה אחריו כבר אחרי חצות, ולא מתקשרים אחרי חצות – הצינתוק יוצא ביום ראשון
    ב-07:00 (voice.window_start), לפני המבחן ב-08:00 (החלטה 1107)."""
    _setting(monkeypatch, **{"rest.end_time": "23:30"})
    mr, st, friday, sunday = _friday_placement(tx)
    call = _reschedule(tx, [mr], datetime.combine(friday, time(9, 0)))
    assert voice_calls.send_at(tx, call) == datetime.combine(sunday, time(7, 0))
    assert voice_calls.planned_call_date(tx, mr) == sunday.isoformat()
    coord = _user(tx, COORD)
    with clock.frozen(datetime.combine(friday, time(12, 0))):
        voice_calls.plan_tomorrow(tx)
    note = _alerts(tx, coord)[-1]
    assert voice_calls.fmt_date(sunday) in note.title and "במוצאי" not in note.body and "בבוקר" in note.body
    with clock.frozen(datetime.combine(friday + timedelta(days=1), time(23, 45))):
        assert voice_calls.dispatch(tx)["sent"] == 0
    with clock.frozen(datetime.combine(sunday, time(0, 31))):
        assert voice_calls.dispatch(tx)["sent"] == 0
    with clock.frozen(datetime.combine(sunday, time(7, 0))):
        assert voice_calls.dispatch(tx)["sent"] == 1


def test_friday_placement_with_rest_layer_off_calls_on_friday(tx, fake, rest_on, monkeypatch):
    """#290: שכבת שבת וחג כבויה (rest.enabled) – הצינתוק נשאר ביום שישי ב-voice.send_time."""
    _setting(monkeypatch, **{"rest.enabled": False})
    mr, st, friday, sunday = _friday_placement(tx)
    call = _reschedule(tx, [mr], datetime.combine(friday, time(9, 0)))
    assert voice_calls.send_at(tx, call) == datetime.combine(friday, time(17, 0))
    with clock.frozen(datetime.combine(friday, time(12, 0))):
        voice_calls.plan_tomorrow(tx)
    with clock.frozen(datetime.combine(friday, time(17, 1))):
        assert voice_calls.dispatch(tx)["sent"] == 1


def test_saturday_night_call_and_exam_morning_call_are_separate(tx, fake, rest_on):
    """#291: צינתוק שיוצא במוצאי שבת ו"בבוקר המבחן" למבחן אחר ביום ראשון – ימים שונים, ולכן שתי שיחות
    (ההחלטה של רות, 1105)."""
    mr1, st, friday, sunday = _friday_placement(tx, exam_time=time(10, 0))
    mr2 = _second_exam(tx, st, mr1.slot)
    calls = _reschedule(tx, [mr1, mr2], datetime.combine(friday, time(9, 0)), prefs=[None, "morning"])
    assert isinstance(calls, set) and len(calls) == 2
    sat_call, morning_call = _call_of(tx, mr1), _call_of(tx, mr2)
    assert sat_call.request_ids == [mr1.id] and morning_call.request_ids == [mr2.id]
    assert voice_calls.send_at(tx, sat_call) == datetime.combine(friday + timedelta(days=1), time(22, 0))
    assert voice_calls.send_at(tx, morning_call) == datetime.combine(sunday, time(7, 30))
    with clock.frozen(datetime.combine(friday, time(12, 0))):
        voice_calls.plan_tomorrow(tx)
    with clock.frozen(datetime.combine(friday + timedelta(days=1), time(22, 4))):
        assert voice_calls.dispatch(tx)["sent"] == 1
    with clock.frozen(datetime.combine(sunday, time(7, 31))):
        assert voice_calls.dispatch(tx)["sent"] == 1
    assert len(fake.sent) == 2
    assert mr1.debt.event.title in fake.sent[0][1] and mr2.debt.event.title not in fake.sent[0][1]
    assert mr2.debt.event.title in fake.sent[1][1] and mr1.debt.event.title not in fake.sent[1][1]


@pytest.mark.parametrize("gap,order", [(1, "earlier_first"), (1, "later_first"), (14, "earlier_first")])
def test_exams_with_calls_on_different_days_get_separate_calls(tx, fake, gap, order):
    """#291: מבחנים שהצינתוקים שלהם יוצאים בימים שונים (ימים סמוכים או שבועיים) – שיחה לכל מבחן, כל אחת במועד
    שלה (ההחלטה של רות, 1105). לא שתי שיחות באותו יום."""
    sd = SchoolDays(tx)
    mr1, st, slot1 = _placed(tx)
    slot2 = _slot(tx, [], _slot_date(tx, (slot1.date - today()).days + gap))
    mr2 = _second_exam(tx, st, slot2)
    mrs = [mr1, mr2] if order == "earlier_first" else [mr2, mr1]
    calls = _reschedule(tx, mrs, datetime.combine(today(), time(9, 0)))
    assert isinstance(calls, set) and len(calls) == 2
    c1, c2 = _call_of(tx, mr1), _call_of(tx, mr2)
    assert c1.request_ids == [mr1.id] and c1.send_date == sd.add(slot1.date, -1)
    assert c2.request_ids == [mr2.id] and c2.send_date == sd.add(slot2.date, -1)


def test_same_day_morning_exam_joining_a_call_moves_it_and_alerts_again(tx):
    """#291: מבחן שהצינתוק שלו באותו יום, בבוקר, מצטרף לשיחה של אחר הצהריים שכבר הותרעה – השיחה מוקדמת לבוקר,
    נרשם בהיסטוריה, וההתראה למרכזות נשלחת מחדש. כשהמבחן יוצא מהשיחה – היא חוזרת לאחר הצהריים (1101, 1105)."""
    from app.models import History
    sd = SchoolDays(tx)
    mr2, st, slot2 = _placed(tx)
    day = sd.add(slot2.date, -1)  # יום הצינתוק של המבחן השני, וגם יום המבחן הראשון
    mr1 = _second_exam(tx, st, _slot(tx, [], day))
    voice_calls.cancel_calls_for(tx, mr1)
    call = _reschedule(tx, [mr2], datetime.combine(today(), time(9, 0)))
    assert call.request_ids == [mr2.id] and call.send_date == day and not call.send_morning
    call.coordinator_notified_at = datetime.combine(today(), time(12, 0))
    _reschedule(tx, [mr1], datetime.combine(today(), time(9, 0)), prefs=["morning"])
    assert _call_of(tx, mr1) is call and call.send_date == day and call.send_morning
    assert voice_calls.send_at(tx, call) == datetime.combine(day, time(7, 30))
    assert call.coordinator_notified_at is None
    assert tx.query(History).filter_by(entity_type="call", entity_id=call.id,
                                       action="מועד הצינתוק הוקדם (מבחן נוסף)").count() == 1
    # המבחן של הבוקר בוטל: השיחה חוזרת לאחר הצהריים, לא יוצאת מוקדם מדי
    voice_calls.cancel_calls_for(tx, mr1)
    assert call.status == VoiceCallStatus.planned and call.send_date == day and not call.send_morning


def test_missed_call_and_a_new_call_due_the_same_day_are_one_call(tx, fake):
    """#291: צינתוק שהוחמץ אתמול יוצא היום ברגע שאפשר; מבחן חדש שהצינתוק שלו היום מצטרף אליו (אותו יום, 1105)."""
    mr1, st, slot = _placed(tx)
    call = _call_of(tx, mr1)
    day = call.send_date
    call.send_date = day - timedelta(days=1)  # הוחמץ
    mr2 = _second_exam(tx, st, slot)
    voice_calls.cancel_calls_for(tx, mr2)
    joined = _reschedule(tx, [mr2], datetime.combine(day, time(6, 0)))
    assert joined is call and sorted(call.request_ids) == sorted([mr1.id, mr2.id])
    assert len(_calls(tx, st, VoiceCallStatus.planned)) == 1


def test_exam_after_a_long_vacation_is_called_on_the_last_vacation_day(tx):
    """#292: מועד ביום הראשון אחרי חופשת פסח – הצינתוק ביום האחרון של החופשה, לא שבועיים לפני."""
    from datetime import date
    first = date(2027, 4, 30)  # חופשת פסח בלוח הדמו: 14.4–29.4
    sd = SchoolDays(tx)
    assert sd.is_school_day(first) and not sd.is_school_day(first - timedelta(days=1))
    mr, st, slot = _placed(tx, slot=_slot(tx, [], first))
    assert _call_of(tx, mr).send_date == date(2027, 4, 29)


def test_vacation_ending_on_shabbat_calls_on_thursday_or_saturday_night(tx, fake, rest_on):
    """#292: חופשה שמסתיימת בשבת – הצינתוק ביום חמישי בחופשה (החלטה 930); ששובצה ביום שישי – במוצאי שבת."""
    from app.models import DayType
    from app.services.school_calendar import set_period
    sunday = _sunday_after_open_friday(tx)
    set_period(tx, sunday - timedelta(days=7), sunday - timedelta(days=1), DayType.vacation, "חופשת בדיקה", None)
    mr, st, slot = _placed(tx, slot=_slot(tx, [], sunday))
    assert _call_of(tx, mr).send_date == sunday - timedelta(days=3)
    call = _reschedule(tx, [mr], datetime.combine(sunday - timedelta(days=2), time(9, 0)))
    assert voice_calls.send_at(tx, call) == datetime.combine(sunday - timedelta(days=1), time(22, 0))


def _weekday_exam_day(db):
    """יום מבחן (שני–חמישי) שהיום שלפניו יום לימודים רגיל."""
    sd = SchoolDays(db)
    d = _slot_date(db)
    while not (d.weekday() in (0, 1, 2, 3) and sd.is_school_day(d - timedelta(days=1))):
        d = sd.next_school_day(d + timedelta(days=1))
    return d


def test_late_approval_in_the_evening_calls_the_same_evening(tx, fake):
    """#293: אושר ב-20:30 בערב שלפני מבחן ב-10:00 – הצינתוק לא פג, ויוצא ברגע שאפשר: אחרי זמן ההתראה למרכזת
    (21:30), עוד לפני חצות (החלטות 1103, 1106)."""
    day = _weekday_exam_day(tx)
    mr, st, slot = _placed(tx, slot=_slot(tx, [], day))
    eve = day - timedelta(days=1)
    call = _reschedule(tx, [mr], datetime.combine(eve, time(20, 30)))
    with clock.frozen(datetime.combine(eve, time(20, 30))):
        out = voice_calls.dispatch(tx)
        assert out["sent"] == 0 and call.coordinator_notified_at is not None
    with clock.frozen(datetime.combine(eve, time(21, 5))):
        assert voice_calls.dispatch(tx)["sent"] == 0  # עוד לא עבר זמן ההתראה (722)
    with clock.frozen(datetime.combine(eve, time(21, 31))):
        assert voice_calls.dispatch(tx)["sent"] == 1
    assert call.status == VoiceCallStatus.sent


def test_approval_close_to_midnight_calls_at_seven_on_the_exam_morning(tx, fake):
    """#293: אושר ב-23:30 – זמן ההתראה עובר אחרי חצות, ולכן הצינתוק יוצא בבוקר המבחן ב-07:00 (החלטה 1106)."""
    day = _weekday_exam_day(tx)
    mr, st, slot = _placed(tx, slot=_slot(tx, [], day))
    eve = day - timedelta(days=1)
    call = _reschedule(tx, [mr], datetime.combine(eve, time(23, 30)))
    with clock.frozen(datetime.combine(eve, time(23, 30))):
        assert voice_calls.dispatch(tx)["sent"] == 0
    with clock.frozen(datetime.combine(day, time(0, 35))):
        assert voice_calls.dispatch(tx)["sent"] == 0
    with clock.frozen(datetime.combine(day, time(6, 59))):
        out = voice_calls.dispatch(tx)
        assert out["sent"] == 0 and out["expired"] == 0
    with clock.frozen(datetime.combine(day, time(7, 0))):
        assert voice_calls.dispatch(tx)["sent"] == 1
    assert call.status == VoiceCallStatus.sent


def test_approval_on_the_exam_day_makes_no_call_and_no_error(tx, fake):
    """#293: אושר ביום המבחן אחרי שעת הבוקר – אין צינתוק (אין טעם), ואין שגיאה."""
    day = _weekday_exam_day(tx)
    mr, st, slot = _placed(tx, slot=_slot(tx, [], day))
    with clock.frozen(datetime.combine(day, time(8, 0))):
        voice_calls.cancel_calls_for(tx, mr)
        assert voice_calls.schedule_call(tx, mr) is None
        out = voice_calls.dispatch(tx)
    assert out["sent"] == 0 and out["failed"] == 0
    assert _calls(tx, st, VoiceCallStatus.planned) == [] and fake.sent == []


def test_late_alert_reset_in_a_shared_call_still_sends(tx, fake):
    """#293: איפוס מאוחר של זמן ההתראה ביום השליחה (מרכזת שהמבחן שלה הצטרף ב-20:30, החלטה 923 ב-#254) –
    השיחה לא פגה אלא יוצאת אחרי זמן ההתראה, עוד באותו ערב, עם המבחנים של שתי המרכזות (1103, 1106)."""
    day = _weekday_exam_day(tx)
    mr1, st, slot = _placed(tx, slot=_slot(tx, [], day))
    mr2 = _second_exam(tx, st, slot)
    call = _call_of(tx, mr1)
    assert _call_of(tx, mr2) is call
    eve = call.send_date
    _alerted(call, datetime.combine(eve - timedelta(days=1), time(12, 0)))
    call.coordinator_notified_at = None  # האיפוס של 923: מבחן של מרכזת שעוד לא הותרעה הצטרף ב-20:30
    with clock.frozen(datetime.combine(eve, time(20, 30))):
        out = voice_calls.dispatch(tx)
        assert out["sent"] == 0 and out["waiting"] == 1
    with clock.frozen(datetime.combine(eve, time(21, 31))):
        out = voice_calls.dispatch(tx)
        assert out["sent"] == 1 and out["expired"] == 0
    assert mr1.debt.event.title in fake.sent[0][1] and mr2.debt.event.title in fake.sent[0][1]


# ---------------- FIX19 (#251): סגירת ההתראה, מרכזת שהצטרפה, בעלות אחת, בוקר גובר ----------------

def _open_alerts(db, user, call):
    db.flush()
    return db.query(Notification).filter_by(user_id=user.id, kind="call_tomorrow", ref_id=call.id,
                                            handled_at=None).all()


def _plan_day_before(db, call):
    with clock.frozen(datetime.combine(SchoolDays(db).add(call.send_date, -1), time(12, 0))):
        voice_calls.plan_tomorrow(db)


def _shared_call(tx):
    """תלמידה אחת, שני מבחנים של שתי מרכזות באותו יום השלמה: שיחה אחת."""
    mr1, st, slot = _placed(tx, coordinator=COORD)
    e2, _ = _approved_exam(tx, [AttStatus.failed], OTHER_COORD)
    (d2,) = _duties(tx, e2, st)
    slot.subjects.append(e2.subject)
    return mr1, d2, st, slot


@pytest.mark.parametrize("how", ["sent", "failed", "expired", "coordinator", "system"])
def test_alert_is_marked_handled_when_the_call_leaves_planned(tx, fake, how):
    """ההתראה "צינתוק יוצא" לא נשארת עם כפתור ביטול לשיחה שיצאה, נכשלה, פגה או בוטלה (החלטה 920)."""
    mr, st, slot = _placed(tx)
    call = _call_of(tx, mr)
    coord = _user(tx, COORD)
    _plan_day_before(tx, call)
    (note,) = _open_alerts(tx, coord, call)
    if how == "failed":
        st.phone = None
    if how in ("sent", "failed"):
        with clock.frozen(datetime.combine(call.send_date, time(18, 0))):
            voice_calls.dispatch(tx)
    elif how == "expired":
        with clock.frozen(datetime.combine(slot.date + timedelta(days=1), time(9, 0))):
            assert voice_calls.dispatch(tx)["expired"] == 1
    elif how == "coordinator":
        voice_calls.cancel_by_coordinator(tx, call, coord)
    else:
        placement._cancel_placed(tx, mr, _user(tx, SEC), "ביטלה")
    tx.flush()
    assert call.status != VoiceCallStatus.planned
    assert note.handled_at is not None and _open_alerts(tx, coord, call) == []
    assert note.handled_by_id == (coord.id if how == "coordinator" else None)


def test_partial_cancel_closes_only_the_cancelling_coordinators_alert(tx):
    mr1, d2, st, slot = _shared_call(tx)
    _place_debt(tx, d2, slot)
    (call,) = _calls(tx, st, VoiceCallStatus.planned)
    a, b = _user(tx, COORD), _user(tx, OTHER_COORD)
    _plan_day_before(tx, call)
    assert len(_open_alerts(tx, a, call)) == 1 and len(_open_alerts(tx, b, call)) == 1
    voice_calls.cancel_by_coordinator(tx, call, a)
    assert call.status == VoiceCallStatus.planned
    assert _open_alerts(tx, a, call) == [] and len(_open_alerts(tx, b, call)) == 1


def test_coordinator_whose_exam_joins_an_alerted_call_is_alerted_too(tx, fake):
    """השחזור מ-#251: מרכזת א' הותרעה ב-12:00; ב-15:00 מבחן של מרכזת ב' מצטרף לאותה שיחה – גם היא מקבלת
    התראה וזמן ביטול, ומרכזת א' לא מקבלת התראה כפולה (החלטה 923)."""
    mr1, d2, st, slot = _shared_call(tx)
    call = _call_of(tx, mr1)
    a, b = _user(tx, COORD), _user(tx, OTHER_COORD)
    _plan_day_before(tx, call)
    assert call.coordinator_notified_at is not None and len(_open_alerts(tx, a, call)) == 1
    _place_debt(tx, d2, slot)
    (same,) = _calls(tx, st, VoiceCallStatus.planned)
    assert same.id == call.id and call.coordinator_notified_at is None
    t0 = datetime.combine(SchoolDays(tx).add(call.send_date, -1), time(15, 0))
    with clock.frozen(t0):
        voice_calls.plan_tomorrow(tx)
    assert len(_open_alerts(tx, b, call)) == 1 and len(_alerts(tx, a)) == 1
    assert call.coordinator_notified_at == t0
    # הצינתוק יוצא רק אחרי זמן ההתראה של מרכזת ב' (החלטה 722) – כאן הוא כבר עבר עד 17:00 למחרת
    with clock.frozen(datetime.combine(call.send_date, time(17, 5))):
        assert voice_calls.dispatch(tx)["sent"] == 1


def test_exam_of_an_already_alerted_coordinator_does_not_reset_the_alert(tx):
    mr1, st, slot = _placed(tx, coordinator=COORD)
    call = _call_of(tx, mr1)
    _plan_day_before(tx, call)
    e2, _ = _approved_exam(tx, [AttStatus.failed], COORD)
    (d2,) = _duties(tx, e2, st)
    slot.subjects.append(e2.subject)
    _place_debt(tx, d2, slot)
    assert call.coordinator_notified_at is not None and len(call.request_ids) == 2


def _exam_without_subject(tx):
    """חובה בלי מקצוע: המרכזת היא בעלת המבחן (`subject_coordinator`). בעלת המבחן כאן היא OTHER_COORD,
    ומרכזת המקצוע המקורי (COORD) כבר לא קשורה לחובה."""
    mr, st, slot = _placed(tx, coordinator=COORD)
    mr.debt.event.owner_id = _user(tx, OTHER_COORD).id
    mr.debt.subject_id = None
    tx.flush()
    tx.expire(mr.debt, ["subject"])
    tx.expire(mr.debt.event, ["owner"])
    return mr, st, _call_of(tx, mr)


def test_owner_of_exam_without_subject_gets_the_alert_and_can_cancel(client, as_, tx, api):
    """אותה בדיקת בעלות בהתראה, ברשימה ובביטול: מי שמקבלת את כפתור הביטול יכולה לבטל (החלטה 922)."""
    mr, st, call = _exam_without_subject(tx)
    owner = _user(tx, OTHER_COORD)
    _plan_day_before(tx, call)
    assert len(_open_alerts(tx, owner, call)) == 1 and _open_alerts(tx, _user(tx, COORD), call) == []
    rows = client.get("/api/voice-calls", headers=as_(OTHER_COORD)).json()
    assert any(c["id"] == call.id and c["can_cancel"] for c in rows)
    assert all(c["id"] != call.id for c in client.get("/api/voice-calls", headers=as_(COORD)).json())
    assert client.post(f"/api/voice-calls/{call.id}/cancel", headers=as_(COORD)).status_code == 403
    r = client.post(f"/api/voice-calls/{call.id}/cancel", headers=as_(OTHER_COORD))
    assert r.status_code == 200, r.text
    tx.expire_all()
    assert tx.get(VoiceCall, call.id).status == VoiceCallStatus.cancelled
    assert _open_alerts(tx, owner, call) == []


def test_owner_of_exam_without_subject_turning_voice_off_drops_it(tx):
    mr, st, call = _exam_without_subject(tx)
    owner = _user(tx, OTHER_COORD)
    set_values(tx, owner, {"makeups.voice_reminder": False}, owner)
    _plan_day_before(tx, call)
    assert call.status == VoiceCallStatus.cancelled


@pytest.mark.parametrize("morning_first", [True, False])
def test_morning_wins_when_a_morning_exam_shares_the_call(tx, morning_first):
    """בוקר המבחן ומבחן "יום לפני" למחרת באותה שיחה: השיחה יוצאת בבוקר, לא אחרי המבחן (החלטה 924)."""
    from app.models import CallPref
    sd = SchoolDays(tx)
    day = _slot_date(tx)
    e1, (st,) = _approved_exam(tx, [AttStatus.failed])
    st.phone = PHONE
    (d1,) = _duties(tx, e1, st)
    e2, _ = _approved_exam(tx, [AttStatus.failed])
    (d2,) = _duties(tx, e2, st)
    morning_mr = _place_debt(tx, d1, _slot(tx, [e1.subject], day))
    next_mr = _place_debt(tx, d2, _slot(tx, [e2.subject], sd.next_school_day(day + timedelta(days=1))))
    morning_mr.call_pref, next_mr.call_pref = CallPref.morning, CallPref.one_day
    for mr in (morning_mr, next_mr):
        voice_calls.cancel_calls_for(tx, mr)
    for mr in ((morning_mr, next_mr) if morning_first else (next_mr, morning_mr)):
        voice_calls.schedule_call(tx, mr)
    (call,) = _calls(tx, st, VoiceCallStatus.planned)
    assert call.send_date == day and call.send_morning is True
    assert sorted(call.request_ids) == sorted([morning_mr.id, next_mr.id])


def test_coordinator_whose_exam_returns_to_the_call_gets_an_open_alert_again(tx):
    """סקירת #254, סעיף 1: מרכזת א' ביטלה את המבחן שלה, והוא חזר לאותה שיחה. ההתראה החדשה מתאחדת לישנה (אותו
    group_key, עוד לא נקראה) – והיא פתוחה שוב, עם כפתור ביטול, ולא "טופל" (החלטה 925)."""
    mr1, d2, st, slot = _shared_call(tx)
    _place_debt(tx, d2, slot)
    (call,) = _calls(tx, st, VoiceCallStatus.planned)
    a = _user(tx, COORD)
    _plan_day_before(tx, call)
    voice_calls.cancel_by_coordinator(tx, call, a)
    assert call.status == VoiceCallStatus.planned and _open_alerts(tx, a, call) == []
    voice_calls.schedule_call(tx, mr1)  # המבחן חוזר לשיחה (למשל שינוי שעה באותו יום)
    assert call.coordinator_notified_at is None
    with clock.frozen(datetime.combine(SchoolDays(tx).add(call.send_date, -1), time(15, 0))):
        voice_calls.plan_tomorrow(tx)
    (note,) = _open_alerts(tx, a, call)
    assert note.needs_action and note.handled_at is None and note.handled_by_id is None
    assert len(_alerts(tx, a)) == 1  # התאחדה לאותה שורה, לא נוספה שנייה


def test_switching_a_call_to_the_morning_after_the_alert_alerts_again(tx):
    """סקירת #254, סעיף 2: המרכזת קיבלה "השיחה תצא אחר הצהריים", ואז נוסף לשיחה מבחן של בוקר והשיחה עברה לבוקר.
    היא מקבלת התראה מעודכנת ("בבוקר") וזמן ביטול מחדש (החלטה 925)."""
    from app.models import CallPref
    sd = SchoolDays(tx)
    day = _slot_date(tx)
    e1, (st,) = _approved_exam(tx, [AttStatus.failed])
    st.phone = PHONE
    (d1,) = _duties(tx, e1, st)
    e2, _ = _approved_exam(tx, [AttStatus.failed])
    (d2,) = _duties(tx, e2, st)
    next_mr = _place_debt(tx, d2, _slot(tx, [e2.subject], sd.next_school_day(day + timedelta(days=1))))
    morning_mr = _place_debt(tx, d1, _slot(tx, [e1.subject], day))
    for mr in (morning_mr, next_mr):
        voice_calls.cancel_calls_for(tx, mr)
    morning_mr.call_pref, next_mr.call_pref = CallPref.morning, CallPref.one_day
    voice_calls.schedule_call(tx, next_mr)
    (call,) = _calls(tx, st, VoiceCallStatus.planned)
    assert call.send_date == day and call.send_morning is False
    coord = _user(tx, COORD)
    _plan_day_before(tx, call)
    (before,) = _open_alerts(tx, coord, call)
    assert "אחר הצהריים" in before.body
    voice_calls.schedule_call(tx, morning_mr)
    assert call.send_morning is True and call.coordinator_notified_at is None
    _plan_day_before(tx, call)
    (after,) = _open_alerts(tx, coord, call)
    assert "בבוקר" in after.body and "אחר הצהריים" not in after.body
    assert call.coordinator_notified_at is not None
