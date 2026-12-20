"""R3 (#387, ט120): תלמידה שעוברת לבוגרת יוצאת מרשימות הנבחנות של מבחנים עתידיים, כמו עזיבת קבוצה (החלטה 1408)."""
from __future__ import annotations

from datetime import timedelta

import pytest

from app.clock import today
from app.models import (
    AttendanceResult, AttStatus, EventStatus, History, PostponeRequest,
    PostponeStatus, StudentStatus,
)
from app.services import graduates as grads
from tests.test_fix62_groups_membership import BASE, W
from tests.test_makeup_entities import _user


@pytest.fixture()
def w(db):
    yield W(db)
    db.rollback()


def _graduate(w, s):
    grads.make_graduates(w.db, [s], _user(w.db, "sara"))
    w.db.flush()


def test_graduate_leaves_future_lists_of_all_her_groups_and_keeps_others(w):
    y, h = w.spec("התמחות"), w.home("כיתה")
    s, other = w.student([y], h), w.student([y], h)
    e_spec = w.event("מבחן-התמחות", BASE, w.chana, spec=y, students=[s, other])
    e_home = w.event("מבחן-כיתה", BASE + timedelta(days=1), w.chana, home=h, students=[s, other])
    e_inst = w.event("מבחן-מוסד", BASE + timedelta(days=2), w.chana, students=[s, other])
    _graduate(w, s)
    for e in (e_spec, e_home, e_inst):
        assert set(w.participants(e)) == {other.id}
    assert w.db.query(History).filter_by(entity_type="event", entity_id=e_spec.id).filter(
        History.action.like("תלמידה יצאה מהרשימה%")).count() == 1


def test_graduate_cancels_her_pending_postponement_request(w):
    y = w.spec("דחייה")
    s = w.student([y])
    e = w.event("מבחן", BASE, w.chana, spec=y, students=[s], postponable=True)
    r = PostponeRequest(student_id=s.id, event_id=e.id, reason="מחלה", status=PostponeStatus.pending)
    w.db.add(r)
    w.db.flush()
    _graduate(w, s)
    assert s.id not in w.participants(e)
    assert w.db.get(PostponeRequest, r.id).status == PostponeStatus.cancelled


def test_graduate_keeps_past_events(w):
    y = w.spec("עבר")
    s = w.student([y])
    past = w.event("מבחן-עבר", today() - timedelta(days=30), w.chana, spec=y, students=[s])
    past.status = EventStatus.published
    w.db.flush()
    _graduate(w, s)
    assert s.id in w.participants(past)


def test_graduate_with_attendance_recorded_today_stays_in_todays_exam(w):
    y = w.spec("היום")
    s = w.student([y])
    e = w.event("מבחן-היום", today(), w.chana, spec=y, students=[s])
    w.db.add(AttendanceResult(event_id=e.id, student_id=s.id, outcome=AttStatus.absent))
    w.db.flush()
    _graduate(w, s)
    assert s.id in w.participants(e)


def test_graduate_stays_out_of_lists_of_new_events(w):
    y = w.spec("חדש")
    s = w.student([y])
    _graduate(w, s)
    assert s.status == StudentStatus.graduate
    e = w.event("מבחן-חדש", BASE, w.chana, spec=y)
    from app.services.groups import build_participants
    build_participants(w.db, e)
    assert s.id not in w.participants(e)
