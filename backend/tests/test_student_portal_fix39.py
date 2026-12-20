"""פורטל התלמידה (FIX39, #298): בדיקות שמירה לממצאי הסריקה שכבר תוקנו ב-main.

- בחירת יום השלמה שעבר נדחית (400), גם כשהוא עוד בסטטוס "פורסם".
- בחירת יום שלא קיים מחזירה 404 עם הודעה, ולא 500.
- הסימון "יום מלא" ברשימת הימים נקבע לפי makeups.max_per_day, ולא לפי מספר קבוע.
- אין נקודת קצה שמקבלת kind חופשי לבקשת שינוי או ביטול (הסוג נקבע בשרת בלבד).
"""
from datetime import time, timedelta

from app.clock import today
from app.models import Debt, Event, MakeupSlot, User
from app.services import app_settings
from app.services import makeup as mk
from app.services import makeup_placement as placement


def _u(db, name):
    return db.query(User).filter_by(username=name).one()


def _new_debt(db):
    """חובה חדשה של talmida (דחייה מאושרת), במצב "אפשר לבחור יום"."""
    st = _u(db, "talmida").student
    used = {d.event_id for d in db.query(Debt).filter(Debt.student_id == st.id).all()}
    ev = db.query(Event).filter(Event.subject_id.isnot(None), ~Event.id.in_(used or {0})).order_by(Event.id).first()
    d = mk.create_debt(db, st, ev, mk.DebtReason.postponement_approved, _u(db, "sara"))
    db.commit()
    db.expire_all()
    d = db.get(Debt, d.id)
    return d, mk.active_request(d)


def _slot(db, debt, d):
    s = MakeupSlot(date=d, time=time(14, 0))
    s.events.append(debt.event)
    db.add(s)
    db.commit()
    return s


def test_pick_unknown_slot_is_404(client, as_, db):
    debt, _ = _new_debt(db)
    r = client.post(f"/api/me/makeups/{debt.id}/pick", headers=as_("talmida"), json={"slot_id": 99999999})
    assert r.status_code == 404, r.text


def test_pick_past_slot_is_rejected(client, as_, db):
    debt, _ = _new_debt(db)
    past = _slot(db, debt, today() - timedelta(days=3))
    listed = {s["id"] for s in client.get(f"/api/me/makeups/{debt.id}/slots", headers=as_("talmida")).json()}
    assert past.id not in listed
    r = client.post(f"/api/me/makeups/{debt.id}/pick", headers=as_("talmida"), json={"slot_id": past.id})
    assert r.status_code == 400, r.text


def test_full_day_flag_follows_setting(client, as_, db):
    debt, _ = _new_debt(db)
    day = today() + timedelta(days=40)
    target = _slot(db, debt, day)
    sup = _u(db, "rivka")
    old = app_settings.get("makeups.max_per_day", db)
    try:
        app_settings.set_value(db, "makeups.max_per_day", 3, sup)
        db.commit()
        # שני מבחני השלמה אחרים של התלמידה באותו יום
        for _ in range(2):
            od, omr = _new_debt(db)
            assert placement.pick(db, omr, _slot(db, od, day), _u(db, "talmida"))["result"] == "placed"
            db.commit()

        def full():
            rows = client.get(f"/api/me/makeups/{debt.id}/slots", headers=as_("talmida")).json()
            return next(s for s in rows if s["id"] == target.id)["full"]

        assert full() is False  # מקסימום 3: יש מקום למבחן שלישי
        app_settings.set_value(db, "makeups.max_per_day", 2, sup)
        db.commit()
        assert full() is True
    finally:
        app_settings.set_value(db, "makeups.max_per_day", old, sup)
        db.commit()


def test_no_free_kind_endpoint_for_slot_change(client, as_, db):
    debt, _ = _new_debt(db)
    r = client.post(f"/api/me/makeups/{debt.id}/change", headers=as_("talmida"), json={"kind": "move", "reason": "סיבה"})
    assert r.status_code in (404, 405), r.text
