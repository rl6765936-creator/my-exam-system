"""FIX71 (#359, סעיף 1): השלמת קודש כשהמבחן שהוזז בוטל או זז שוב – התלמידות חוזרות אוטומטית למבחן הקודש.

תשובת המרכזות לשאלה 3 בטופס בדיקת האפיון (20.12), החלטה 1430. תלמידה שהועברה להשלמה של מבחן קודש בגלל מבחן אחר
שהוזז לאותו יום (החלטה 834). המבחן שהוזז בוטל, או זז שוב ליום אחר, ואין לה עוד מבחן אחר ביום של מבחן הקודש: היא
חוזרת לרשימת הנבחנות של מבחן הקודש ("טרם הוזן"), וחובת ההשלמה מתבטלת. אם כבר הוזנה תוצאה בהשלמה – לא משנים כלום.
"""
import pytest

from app.models import (
    AttendanceResult, AttStatus, Debt, DebtStatus, Event, History, MakeupRequest, MRResult, Notification,
)
from app.services import events as ev_svc
from app.services.groups import participant_ids

from .test_chain import _event, _kodesh_chain, _user, no_availability  # noqa: F401

pytestmark = pytest.mark.usefixtures("no_availability")


def _executed(client, as_, db):
    """שרשרת שבוצעה: המבחן של מרים זז ליום של מבחן הקודש, והתלמידות המשותפות עברו להשלמת קודש."""
    d, a, b, k, rid = _kodesh_chain(client, as_, db)
    client.post(f"/api/approvals/{rid}/vote", headers=as_("chana"), json={"decision": "approved"})
    r = client.post(f"/api/approvals/{rid}/vote", headers=as_("pessi"), json={"decision": "approved"})
    assert r.json()["status"] == "approved", r.text
    db.expire_all()
    shared = participant_ids(db.get(Event, a.id)) & participant_ids(db.get(Event, k.id))
    debts = db.query(Debt).filter(Debt.event_id == k.id).all()
    assert shared and {x.student_id for x in debts} == shared
    return d, db.get(Event, a.id), k, debts


def _att(db, k, sid):
    row = db.query(AttendanceResult).filter_by(event_id=k.id, student_id=sid).first()
    return row.outcome if row else None


def _assert_back(db, k, debts):
    db.expire_all()
    for x in debts:
        assert db.get(Debt, x.id).status == DebtStatus.cancelled
        assert _att(db, k, x.student_id) in (None, AttStatus.not_entered)
    assert db.query(History).filter_by(entity_type="event", entity_id=k.id,
                                       action="תלמידות חזרו למבחן הקודש").count() == 1
    owner = _user(db, "pessi")
    assert db.query(Notification).filter(Notification.user_id == owner.id, Notification.kind == "kodesh_back",
                                         Notification.title.contains(k.title)).count() == 1
    for x in debts:
        kinds = [n.kind for n in db.query(Notification).filter(Notification.student_id == x.student_id,
                                                                Notification.title.contains(k.title))]
        # הודעה אחת על החזרה, בלי "חובת ההשלמה בוטלה" נוספת
        assert kinds.count("kodesh_back") == 1 and "debt_cancelled" not in kinds, kinds


def test_moved_exam_cancelled_students_return_to_kodesh(client, as_, db):
    d, a, k, debts = _executed(client, as_, db)
    ev_svc.cancel_event(db, a, "המורה חולה", _user(db, "miriam"))
    db.commit()
    _assert_back(db, k, debts)


def test_moved_exam_moved_again_students_return_to_kodesh(client, as_, db):
    d, a, k, debts = _executed(client, as_, db)
    ev_svc.apply_date_change(db, a, d[6], "שוב", _user(db, "miriam"))
    db.commit()
    _assert_back(db, k, debts)


def test_still_another_exam_that_day_nothing_changes(client, as_, db):
    d, a, k, debts = _executed(client, as_, db)
    # עוד מבחן של אותה קבוצה באותו יום: ההתנגשות עם מבחן הקודש נשארת
    _event(db, "miriam", d[3])
    ev_svc.cancel_event(db, a, "בוטל", _user(db, "miriam"))
    db.commit()
    db.expire_all()
    assert all(db.get(Debt, x.id).status != DebtStatus.cancelled for x in debts)
    assert all(_att(db, k, x.student_id) == AttStatus.postponed for x in debts)


def test_result_already_entered_in_makeup_nothing_changes(client, as_, db):
    d, a, k, debts = _executed(client, as_, db)
    done = debts[0]
    # "לא הגיעה" להשלמה: כבר הוזנה תוצאה, והבקשה חזרה לבחירת מועד
    mr = db.query(MakeupRequest).filter_by(debt_id=done.id).first()
    assert mr is not None
    mr.result = MRResult.no_show
    db.commit()
    ev_svc.cancel_event(db, a, "בוטל", _user(db, "miriam"))
    db.commit()
    db.expire_all()
    assert db.get(Debt, done.id).status != DebtStatus.cancelled
    assert _att(db, k, done.student_id) == AttStatus.postponed
    others = [x for x in debts if x.id != done.id]
    assert others and all(db.get(Debt, x.id).status == DebtStatus.cancelled for x in others)
