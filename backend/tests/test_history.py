"""בדיקות להיסטוריית השינויים המשותפת (משימה 006; עסקי §8.6, אפיון טכנולוגי §4.7, UML §13)."""
import os
from datetime import datetime

import pytest

from app.models import Event, EventStatus, History, MakeupSlot, User
from app.services import app_settings
from app.services.history import ENTITY_TYPES, entries, record

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _user(db, username) -> User:
    return db.query(User).filter_by(username=username).one()


def _event_of(db, username) -> Event:
    owner = _user(db, username)
    return (db.query(Event).filter(Event.owner_id == owner.id, Event.status == EventStatus.published)
            .order_by(Event.id).first())


@pytest.fixture()
def tx(db):
    """בדיקה שכותבת רק בטרנזקציה שלה – מתבטלת בסוף."""
    yield db
    db.rollback()


# ---------- פונקציית רישום אחת ----------

def test_record_saves_every_field(tx):
    coord, sec, approver = _user(tx, "miriam"), _user(tx, "sara"), _user(tx, "chana")
    h = record(tx, "event", 999001, "שינוי תאריך", actor=coord, typed_by=sec,
               old={"date": datetime(2027, 1, 3).date()}, new={"date": datetime(2027, 1, 5).date()},
               reason="בקשת המורה", approver=approver)
    tx.flush()
    row = tx.get(History, h.id)
    assert (row.entity_type, row.entity_id, row.action) == ("event", 999001, "שינוי תאריך")
    assert row.actor_id == coord.id  # בשם מי
    assert row.typed_by_id == sec.id  # מי הקלידה
    assert row.approver_id == approver.id
    assert row.old_value == {"date": "2027-01-03"} and row.new_value == {"date": "2027-01-05"}
    assert row.reason == "בקשת המורה" and row.created_at is not None


def test_typed_by_defaults_to_actor_and_system_actions_have_no_actor(tx):
    coord = _user(tx, "miriam")
    a = record(tx, "event", 999002, "יצירה", actor=coord)
    b = record(tx, "approval", 999002, "בוטלה – עבר הזמן")
    tx.flush()
    assert a.typed_by_id == a.actor_id == coord.id
    assert b.actor_id is None and b.typed_by_id is None


def test_unknown_entity_type_is_rejected(tx):
    with pytest.raises(ValueError):
        record(tx, "evnet", 1, "טעות הקלדה")


def test_written_in_the_same_transaction_as_the_change(db):
    """אם השינוי בוטל (rollback), גם הרשומה בהיסטוריה לא נשארת."""
    before = db.query(History).count()
    record(db, "event", 999003, "שינוי שלא נשמר", actor=_user(db, "miriam"))
    db.flush()
    assert db.query(History).count() == before + 1
    db.rollback()
    assert db.query(History).count() == before


def test_entries_are_ordered_by_time_then_by_insert_order(tx):
    same = datetime(2027, 1, 1, 9, 0)
    late = record(tx, "slot", 999004, "שלישית")
    late.created_at = datetime(2027, 1, 2, 9, 0)
    first = record(tx, "slot", 999004, "ראשונה")
    first.created_at = same
    second = record(tx, "slot", 999004, "שנייה")
    second.created_at = same
    tx.flush()
    assert [h.action for h in entries(tx, "slot", 999004)] == ["ראשונה", "שנייה", "שלישית"]


# ---------- GET /history/{type}/{id} ----------

def test_api_returns_records_in_order_with_actor_and_typed_by(client, as_, db):
    e = _event_of(db, "miriam")
    coord, sec = _user(db, "miriam"), _user(db, "sara")
    record(db, "event", e.id, "בדיקה: תיקון פרטים", actor=coord, typed_by=sec, new={"title": "חדש"})
    db.commit()
    try:
        r = client.get(f"/api/history/event/{e.id}", headers=as_("miriam"))
        assert r.status_code == 200
        rows = r.json()
        times = [x["at"] for x in rows]
        assert times == sorted(times)
        last = rows[-1]
        assert last["action"] == "בדיקה: תיקון פרטים"
        assert last["actor"] == coord.full_name and last["typed_by"] == sec.full_name
        # גם נקודת הקצה של האירוע מחזירה אותו דבר
        assert client.get(f"/api/events/{e.id}/history", headers=as_("miriam")).json() == rows
    finally:
        db.query(History).filter_by(entity_type="event", entity_id=e.id, action="בדיקה: תיקון פרטים").delete()
        db.commit()


def test_unknown_type_is_404(client, as_):
    assert client.get("/api/history/evnet/1", headers=as_("sara")).status_code == 404


# ---------- הרשאות לכל תפקיד ----------

def test_permissions_per_role(client, as_, db):
    mine = _event_of(db, "miriam")
    other = _event_of(db, "chana")
    slot = db.query(MakeupSlot).first()
    cases = [
        # (משתמשת, סוג, מזהה, קוד צפוי)
        ("talmida", "event", mine.id, 403),  # תלמידה – אף פעם
        ("talmida", "slot", slot.id, 403),
        ("miriam", "event", mine.id, 200),  # מרכזת – האירוע שלה
        ("miriam", "event", other.id, 403),  # ...ולא של מרכזת אחרת (BR-20)
        ("miriam", "slot", slot.id, 200),  # מועדי השלמה משותפים לכולן
        ("miriam", "user", _user(db, "sara").id, 403),  # ניהול משתמשות – לא שלה
        ("miriam", "setting", 0, 403),
        ("sara", "event", other.id, 200),  # מזכירה – הכול (ברירת המחדל של שאלה 9)
        ("sara", "user", _user(db, "miriam").id, 200),
        ("rivka", "setting", 0, 200),  # מזכירה ותפקיד-על
        ("hanhala", "event", other.id, 200),  # תפקיד-על לבד – כל המוסד (#201)
        ("hanhala", "user", _user(db, "miriam").id, 200),
    ]
    for username, etype, eid, code in cases:
        r = client.get(f"/api/history/{etype}/{eid}", headers=as_(username))
        assert r.status_code == code, (username, etype, r.status_code)


def test_coordinator_sees_debt_history_only_for_her_subject(client, as_, db):
    from app.models import Debt
    from app.services.makeup import subject_coordinator

    debt = db.query(Debt).first()
    if debt is None:
        pytest.skip("אין חובות בנתוני הדמו")
    owner = subject_coordinator(db, debt)
    others = [u for u in ("miriam", "chana", "esther", "dvora") if _user(db, u).id != owner.id]
    assert client.get(f"/api/history/debt/{debt.id}", headers=as_(owner.username)).status_code == 200
    assert client.get(f"/api/history/debt/{debt.id}", headers=as_(others[0])).status_code == 403


def test_secretary_view_is_a_setting_with_default_all():
    """⏳ שאלה 9 – מה המזכירות רואות. ברירת המחדל בטבלת ההגדרות, לא בקוד."""
    assert app_settings.get("history.secretary_view") == "all"
    assert app_settings.REGISTRY["history.secretary_view"].source == "⏳ שאלה 9"


def test_every_entity_type_in_use_is_registered():
    """כל סוג ישות שהקוד רושם מופיע ב-ENTITY_TYPES (אחרת record תיכשל בזמן ריצה)."""
    import re

    used = set()
    for folder, _, files in os.walk(os.path.join(ROOT, "app")):
        for f in files:
            if f.endswith(".py"):
                text = open(os.path.join(folder, f), encoding="utf-8").read()
                used |= set(re.findall(r'record\(\s*db,\s*"([a-z_]+)"', text))
    assert used and used <= set(ENTITY_TYPES), used - set(ENTITY_TYPES)


# ---------- מיגרציה קדימה ואחורה, בלי לאבד רשומות ----------

def test_migration_keeps_all_records(db):
    from alembic import command
    from alembic.config import Config
    from sqlalchemy import inspect, text

    from app.db import engine

    count = db.query(History).count()
    db.close()
    cfg = Config(os.path.join(ROOT, "alembic.ini"))
    cfg.set_main_option("script_location", os.path.join(ROOT, "alembic"))
    command.downgrade(cfg, "5b8e2f41a106")
    names = inspect(engine).get_table_names()
    assert "history" in names and "audit_log" not in names
    with engine.connect() as c:
        assert c.execute(text("SELECT count(*) FROM history")).scalar() == count
    command.upgrade(cfg, "head")
    cols = {c["name"] for c in inspect(engine).get_columns("audit_log")}
    assert {"entity", "entity_id", "action", "actor_user_id", "typed_by_user_id", "approver_id",
            "old", "new", "reason", "at"} <= cols
    with engine.connect() as c:
        assert c.execute(text("SELECT count(*) FROM audit_log")).scalar() == count
        assert c.execute(text("SELECT value FROM settings WHERE key='history.secretary_view'")).scalar() == "all"
    app_settings.invalidate()


def test_invalid_date_or_time_text_does_not_break_history(db):
    """טקסט חופשי שנראה כמו תאריך או שעה אבל אינו תקין (2027-02-30, 99:99) מוצג כמו שהוא, ולא מפיל את ההיסטוריה."""
    from app.services.history_view import changes

    h = History(entity_type="event", entity_id=1, action="תיקון פרטים",
                old_value={"description": "2027-02-30", "title": "מבחן"},
                new_value={"description": "תקין", "title": "99:99"})
    out = {c["field"]: c for c in changes(db, h)}
    assert out["description"]["old"] == "2027-02-30"
    assert out["title"]["new"] == "99:99"
