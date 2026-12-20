| 1153 || 1152 || 1151 || 1150 |"""FIX41 (#300): תיקונים בסנכרון האוטומטי אחרי שינוי בלוח המוסד, ובפס העומס של דף הבית.
| 1153 || 1152 || 1151 || 1150 |
| 1153 || 1152 || 1151 || 1150 |1. הזזה אוטומטית בחופשה לא נחסמת ממבחן אחר שיושב גם הוא על החופשה החדשה ועומד לזוז (החלטה 1150).
| 1153 || 1152 || 1151 || 1150 |2. אירוע מסוג שמותר ביום שאינו יום לימודים (events.non_school_day_types) לא מסומן לטיפול (החלטה 1151).
| 1153 || 1152 || 1151 || 1150 |4. הבדיקה מחדש אחרי שינוי בלוח בודקת גם מבחן שכבר עבר וחוסם ימים אחריו (החלטה 1152).
| 1153 || 1152 || 1151 || 1150 |5. פס העומס של "השבועיים הקרובים" מחושב במנוע העומס (החלטה 1153).
| 1153 || 1152 || 1151 || 1150 |"""
| 1153 || 1152 || 1151 || 1150 |from __future__ import annotations
| 1153 || 1152 || 1151 || 1150 |
| 1153 || 1152 || 1151 || 1150 |from datetime import datetime, time, timedelta
| 1153 || 1152 || 1151 || 1150 |
| 1153 || 1152 || 1151 || 1150 |from app import clock
| 1153 || 1152 || 1151 || 1150 |from app.models import Clash, Event, EventStatus, EventType, Setting
| 1153 || 1152 || 1151 || 1150 |from app.services import app_settings, home
| 1153 || 1152 || 1151 || 1150 |
| 1153 || 1152 || 1151 || 1150 |from tests import test_auto_sync
| 1153 || 1152 || 1151 || 1150 |from tests.test_auto_sync import BASE, SEC, _recompute_runs
| 1153 || 1152 || 1151 || 1150 |
| 1153 || 1152 || 1151 || 1150 |# הפיקסצ'רים של בדיקות הסנכרון (world, calendar_case)
| 1153 || 1152 || 1151 || 1150 |world = test_auto_sync.world
| 1153 || 1152 || 1151 || 1150 |calendar_case = test_auto_sync.calendar_case
| 1153 || 1152 || 1151 || 1150 |
| 1153 || 1152 || 1151 || 1150 |MON, TUE, WED, THU = (BASE + timedelta(days=i) for i in (1, 2, 3, 4))
| 1153 || 1152 || 1151 || 1150 |
| 1153 || 1152 || 1151 || 1150 |
| 1153 || 1152 || 1151 || 1150 |def _period(client, as_, world, a, b, name="חופשה"):
| 1153 || 1152 || 1151 || 1150 |    world.days += [a + timedelta(days=i) for i in range((b - a).days + 1)]
| 1153 || 1152 || 1151 || 1150 |    r = client.post("/api/calendar", headers=as_(SEC),
| 1153 || 1152 || 1151 || 1150 |                    json={"start": a.isoformat(), "end": b.isoformat(), "type": "vacation",
| 1153 || 1152 || 1151 || 1150 |                          "name": f"{name}-{world.tag}"})
| 1153 || 1152 || 1151 || 1150 |    assert r.status_code == 200, r.text
| 1153 || 1152 || 1151 || 1150 |
| 1153 || 1152 || 1151 || 1150 |
| 1153 || 1152 || 1151 || 1150 |def test_exam_on_the_new_vacation_does_not_block_another_exam_that_moves_too(client, as_, world):
| 1153 || 1152 || 1151 || 1150 |    """שני מבחנים פנימיים לאותה תלמידה, בשני ובשלישי, כל אחד חוסם יום לימודים אחד לפניו. חופשה בשני–שלישי:
| 1153 || 1152 || 1151 || 1150 |    הראשון זז לרביעי (היום הפנוי הראשון) והשני אחריו. הסדר נשמר."""
| 1153 || 1152 || 1151 || 1150 |    x, y = world.spec("רפ-X"), world.spec("רפ-Y")
| 1153 || 1152 || 1151 || 1150 |    s = world.student([x, y])
| 1153 || 1152 || 1151 || 1150 |    a = world.event("A", MON, x, world.miriam, before=1, students=[s])
| 1153 || 1152 || 1151 || 1150 |    b = world.event("B", TUE, y, world.chana, before=1, students=[s])
| 1153 || 1152 || 1151 || 1150 |    world.db.commit()
| 1153 || 1152 || 1151 || 1150 |    _period(client, as_, world, MON, TUE)
| 1153 || 1152 || 1151 || 1150 |    world.db.expire_all()
| 1153 || 1152 || 1151 || 1150 |    da, db_ = world.db.get(Event, a.id).date, world.db.get(Event, b.id).date
| 1153 || 1152 || 1151 || 1150 |    assert da == WED, f"A moved to {da} instead of {WED}; B moved to {db_}"
| 1153 || 1152 || 1151 || 1150 |    assert da < db_
| 1153 || 1152 || 1151 || 1150 |
| 1153 || 1152 || 1151 || 1150 |
| 1153 || 1152 || 1151 || 1150 |def test_type_allowed_on_non_school_day_is_not_flagged_by_new_vacation(client, as_, world, db):
| 1153 || 1152 || 1151 || 1150 |    """טיול מוגדר כסוג שמותר ביום שאינו יום לימודים. חופשה חדשה על יום הטיול לא מסמנת אותו לטיפול."""
| 1153 || 1152 || 1151 || 1150 |    key = "events.non_school_day_types"
| 1153 || 1152 || 1151 || 1150 |    assert client.put(f"/api/settings/{key}", json={"value": ["trip"]}, headers=as_("rivka")).status_code == 200
| 1153 || 1152 || 1151 || 1150 |    try:
| 1153 || 1152 || 1151 || 1150 |        x = world.spec("רפ-T")
| 1153 || 1152 || 1151 || 1150 |        s = world.student([x])
| 1153 || 1152 || 1151 || 1150 |        t = world.event("טיול", WED, x, world.miriam, kind=EventType.trip, students=[s])
| 1153 || 1152 || 1151 || 1150 |        world.db.commit()
| 1153 || 1152 || 1151 || 1150 |        _period(client, as_, world, WED, WED)
| 1153 || 1152 || 1151 || 1150 |        world.db.expire_all()
| 1153 || 1152 || 1151 || 1150 |        assert world.db.get(Event, t.id).needs_attention is None
| 1153 || 1152 || 1151 || 1150 |        assert world.notes("calendar_holiday", world.miriam) == []
| 1153 || 1152 || 1151 || 1150 |    finally:
| 1153 || 1152 || 1151 || 1150 |        db.rollback()
| 1153 || 1152 || 1151 || 1150 |        row = db.get(Setting, key)
| 1153 || 1152 || 1151 || 1150 |        row.value, row.updated_by_id, row.updated_at = app_settings.REGISTRY[key].default, None, None
| 1153 || 1152 || 1151 || 1150 |        db.commit()
| 1153 || 1152 || 1151 || 1150 |        app_settings.invalidate()
| 1153 || 1152 || 1151 || 1150 |
| 1153 || 1152 || 1151 || 1150 |
| 1153 || 1152 || 1151 || 1150 |def test_recheck_includes_past_exam_whose_blocked_days_reach_a_future_exam(client, as_, world, calendar_case):
| 1153 || 1152 || 1151 || 1150 |    """A ביום ראשון חוסם 2 ימי לימודים אחריו, B ברביעי. היום הוא שני (A כבר עבר). חג בשלישי מקרב את B
| 1153 || 1152 || 1151 || 1150 |    לתוך הימים החסומים של A – נרשמת התנגשות חדשה, אף ש-A בעבר ו-B עצמו לא חוסם ימים."""
| 1153 || 1152 || 1151 || 1150 |    a, b = calendar_case["A"], calendar_case["B"]
| 1153 || 1152 || 1151 || 1150 |    with clock.frozen(datetime.combine(MON, time(8, 0))):
| 1153 || 1152 || 1151 || 1150 |        client.post("/api/calendar", headers=as_(SEC),
| 1153 || 1152 || 1151 || 1150 |                    json={"start": TUE.isoformat(), "type": "holiday", "name": f"חג-{world.tag}"})
| 1153 || 1152 || 1151 || 1150 |        world.days.append(TUE)
| 1153 || 1152 || 1151 || 1150 |        _recompute_runs()
| 1153 || 1152 || 1151 || 1150 |    world.db.expire_all()
| 1153 || 1152 || 1151 || 1150 |    rows = world.db.query(Clash).filter(Clash.source == "calendar", Clash.event_id.in_(world.events)).all()
| 1153 || 1152 || 1151 || 1150 |    assert [{c.event_id, c.existing_event_id} for c in rows] == [{a.id, b.id}]
| 1153 || 1152 || 1151 || 1150 |
| 1153 || 1152 || 1151 || 1150 |
| 1153 || 1152 || 1151 || 1150 |def test_home_two_weeks_load_counts_pending_exams_like_the_engine(world, monkeypatch):
| 1153 || 1152 || 1151 || 1150 |    """מבחן שממתין לאישור נספר בעומס (כמו engine.load_by_day) ומסמן ימים חסומים בפס של דף הבית."""
| 1153 || 1152 || 1151 || 1150 |    x = world.spec("בית-X")
| 1153 || 1152 || 1151 || 1150 |    s = world.student([x])
| 1153 || 1152 || 1151 || 1150 |    world.event("P", MON, x, world.miriam, status=EventStatus.pending_approval, before=1, students=[s])
| 1153 || 1152 || 1151 || 1150 |    world.db.commit()
| 1153 || 1152 || 1151 || 1150 |    monkeypatch.setattr(home, "my_specialization_ids", lambda db, user: {x.id})
| 1153 || 1152 || 1151 || 1150 |    with clock.frozen(datetime.combine(BASE, time(8, 0))):
| 1153 || 1152 || 1151 || 1150 |        days = {d["date"]: d for d in home.two_weeks(world.db, world.miriam)["days"]}
| 1153 || 1152 || 1151 || 1150 |    assert days[MON.isoformat()]["level"] == 3  # 2 נקודות לתלמידה אחת = 200% = עומס כבד
| 1153 || 1152 || 1151 || 1150 |    assert days[BASE.isoformat()]["blocked"] is True
