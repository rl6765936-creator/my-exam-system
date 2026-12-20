"""FIX41 (#300): תיקונים בסנכרון האוטומטי אחרי שינוי בלוח המוסד, ובפס העומס של דף הבית.

1. הזזה אוטומטית בחופשה לא נחסמת ממבחן אחר שיושב גם הוא על החופשה החדשה ועומד לזוז (החלטה 1150).
2. אירוע מסוג שמותר ביום שאינו יום לימודים (events.non_school_day_types) לא מסומן לטיפול (החלטה 1151).
4. הבדיקה מחדש אחרי שינוי בלוח בודקת גם מבחן שכבר עבר וחוסם ימים אחריו (החלטה 1152).
5. פס העומס של "השבועיים הקרובים" מחושב במנוע העומס (החלטה 1153).
"""
from __future__ import annotations

from datetime import datetime, time, timedelta

from app import clock
from app.models import Clash, Event, EventStatus, EventType, Setting
from app.services import app_settings, home

from tests import test_auto_sync
from tests.test_auto_sync import BASE, SEC, _recompute_runs

# הפיקסצ'רים של בדיקות הסנכרון (world, calendar_case)
world = test_auto_sync.world
calendar_case = test_auto_sync.calendar_case

MON, TUE, WED, THU = (BASE + timedelta(days=i) for i in (1, 2, 3, 4))


def _period(client, as_, world, a, b, name="חופשה"):
    world.days += [a + timedelta(days=i) for i in range((b - a).days + 1)]
    r = client.post("/api/calendar", headers=as_(SEC),
                    json={"start": a.isoformat(), "end": b.isoformat(), "type": "vacation",
                          "name": f"{name}-{world.tag}"})
    assert r.status_code == 200, r.text


def test_exam_on_the_new_vacation_does_not_block_another_exam_that_moves_too(client, as_, world):
    """שני מבחנים פנימיים לאותה תלמידה, בשני ובשלישי, כל אחד חוסם יום לימודים אחד לפניו. חופשה בשני–שלישי:
    הראשון זז לרביעי (היום הפנוי הראשון) והשני אחריו. הסדר נשמר."""
    x, y = world.spec("רפ-X"), world.spec("רפ-Y")
    s = world.student([x, y])
    a = world.event("A", MON, x, world.miriam, before=1, students=[s])
    b = world.event("B", TUE, y, world.chana, before=1, students=[s])
    world.db.commit()
    _period(client, as_, world, MON, TUE)
    world.db.expire_all()
    da, db_ = world.db.get(Event, a.id).date, world.db.get(Event, b.id).date
    assert da == WED, f"A moved to {da} instead of {WED}; B moved to {db_}"
    assert da < db_


def test_type_allowed_on_non_school_day_is_not_flagged_by_new_vacation(client, as_, world, db):
    """טיול מוגדר כסוג שמותר ביום שאינו יום לימודים. חופשה חדשה על יום הטיול לא מסמנת אותו לטיפול."""
    key = "events.non_school_day_types"
    assert client.put(f"/api/settings/{key}", json={"value": ["trip"]}, headers=as_("rivka")).status_code == 200
    try:
        x = world.spec("רפ-T")
        s = world.student([x])
        t = world.event("טיול", WED, x, world.miriam, kind=EventType.trip, students=[s])
        world.db.commit()
        _period(client, as_, world, WED, WED)
        world.db.expire_all()
        assert world.db.get(Event, t.id).needs_attention is None
        assert world.notes("calendar_holiday", world.miriam) == []
    finally:
        db.rollback()
        row = db.get(Setting, key)
        row.value, row.updated_by_id, row.updated_at = app_settings.REGISTRY[key].default, None, None
        db.commit()
        app_settings.invalidate()


def test_recheck_includes_past_exam_whose_blocked_days_reach_a_future_exam(client, as_, world, calendar_case):
    """A ביום ראשון חוסם 2 ימי לימודים אחריו, B ברביעי. היום הוא שני (A כבר עבר). חג בשלישי מקרב את B
    לתוך הימים החסומים של A – נרשמת התנגשות חדשה, אף ש-A בעבר ו-B עצמו לא חוסם ימים."""
    a, b = calendar_case["A"], calendar_case["B"]
    with clock.frozen(datetime.combine(MON, time(8, 0))):
        client.post("/api/calendar", headers=as_(SEC),
                    json={"start": TUE.isoformat(), "type": "holiday", "name": f"חג-{world.tag}"})
        world.days.append(TUE)
        _recompute_runs()
    world.db.expire_all()
    rows = world.db.query(Clash).filter(Clash.source == "calendar", Clash.event_id.in_(world.events)).all()
    assert [{c.event_id, c.existing_event_id} for c in rows] == [{a.id, b.id}]


def test_home_two_weeks_load_counts_pending_exams_like_the_engine(world, monkeypatch):
    """מבחן שממתין לאישור נספר בעומס (כמו engine.load_by_day) ומסמן ימים חסומים בפס של דף הבית."""
    x = world.spec("בית-X")
    s = world.student([x])
    world.event("P", MON, x, world.miriam, status=EventStatus.pending_approval, before=1, students=[s])
    world.db.commit()
    monkeypatch.setattr(home, "my_specialization_ids", lambda db, user: {x.id})
    with clock.frozen(datetime.combine(BASE, time(8, 0))):
        days = {d["date"]: d for d in home.two_weeks(world.db, world.miriam)["days"]}
    assert days[MON.isoformat()]["level"] == 3  # 2 נקודות לתלמידה אחת = 200% = עומס כבד
    assert days[BASE.isoformat()]["blocked"] is True
