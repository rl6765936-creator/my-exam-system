"""בדיקות להגדרות המערכת (משימה 106; אפיון טכנולוגי §14 ו-§4.7)."""
import importlib.util
import os
from datetime import timedelta

import pytest

from app.clock import now, today
from app.models import CallPref, History, Setting, User
from app.services import app_settings

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# הטבלה בפרק 14 של האפיון הטכנולוגי, כלשונה: מפתח ← ברירת מחדל
SPEC_14 = {
    "approval.response_hours.normal": 48,
    "approval.response_hours.urgent": 12,
    "approval.urgent_if_days_before": 2,  # E4 (#154): הצעת האפיון 18.12 §3 (היה 3)
    "alternatives.count": 3,
    "alternatives.window_school_days": 20,
    "chain.max_swaps": 3,
    "attendance.list_reminder_school_days": 3,
    "makeups.max_per_day": 2,
    "makeups.eligibility_reminder_days": 5,
    "makeups.old_duty_months": 3,
    "makeups.max_attempts": None,  # "ללא"
    "voice.enabled_by_default": True,
    "voice.default_timing": "1_day",
    "results.store_score": False,
    "postponement.secretary_review": False,
    "digest.send_time": "22:00",  # U2 (#185): הצעת האפיון 18.12 §5 (היה 07:00)
    "graduates.reminder_dates": [[1, 9], [1, 3]],  # 1.9 ו-1.3 (יום.חודש)
    "payments.enabled": False,
}


@pytest.fixture()
def restore(db):
    """אחרי בדיקה שמשנה הגדרות – מחזירים את כל הערכים לברירת המחדל."""
    yield
    db.rollback()
    for k, d in app_settings.REGISTRY.items():
        row = db.get(Setting, k)
        row.value, row.updated_by_id, row.updated_at = d.default, None, None
    db.commit()
    app_settings.invalidate()


# ---------- כל המפתחות מפרק 14 קיימים עם ברירת המחדל ----------

def test_every_key_from_chapter_14_is_registered_with_spec_default():
    for key, default in SPEC_14.items():
        assert key in app_settings.REGISTRY, key
        assert app_settings.REGISTRY[key].default == default, key


def test_every_key_exists_in_the_table(db):
    rows = {r.key: r.value for r in db.query(Setting).all()}
    assert set(app_settings.REGISTRY) <= set(rows)
    for key, default in SPEC_14.items():
        assert rows[key] == default, key


# מיגרציות שמכניסות הגדרות: קובץ ← שם המילון בתוכו
SETTINGS_MIGRATIONS = {
    "5b8e2f41a106_settings_table.py": "DEFAULTS",
    "9d4c7a20b006_audit_log.py": "NEW_SETTINGS",
    "b7e1c0d5a012_student_idle_logout_setting.py": "NEW_SETTINGS",
    "c3a7f1e2d107_auth_security.py": "NEW_SETTINGS",
    "d5f9a059e3c1_event_form_rules.py": "NEW_SETTINGS",
    "e3a7c150d4b2_load_map_settings.py": "NEW_SETTINGS",
    "b2c6d185a7e1_coordinator_preferences.py": "NEW_SETTINGS",  # U2: jobs.daily_time חדשה, digest.send_time ← 22:00
    "d7a3f5c91b24_voice_calls.py": "NEW_SETTINGS",  # M6: מפתחות voice.* חדשים
    "f1a9d2c7b3e5_postponements_p1.py": "NEW_SETTINGS",  # P1: postponement.urgent_days
    "e4a1b2c3d154_approvals.py": "NEW_SETTINGS",
    "a600b5ab7e01_rest_days_settings.py": "NEW_SETTINGS",  # שבת וחג (החלטה 900)
    "c1a6e163b001_published_changes_settings.py": "NEW_SETTINGS",  # C1
    "c2b7d4e19a30_chain_ceiling_and_kodesh_makeups.py": "NEW_SETTINGS",  # C2: chain.max_swaps ← 3
    "f36c0a1d2e60_exam_exceptional_weekdays.py": "NEW_SETTINGS",  # FIX36: מבחן בשישי – מקרה חריג (ח3)
    "a3f8c54e1240_coordinator_answers_2.py": "NEW_SETTINGS",  # FIX54: תשובות המרכזות לטופס השני
    "e1107a5c0d42_voice_after_rest_delay.py": "NEW_SETTINGS",  # FIX37: צינתוק שעה אחרי צאת שבת (1107)
    "c4d9e1f2a540_find_day_times.py": "NEW_SETTINGS",  # U4: שעות "בוקר" ו"אחר הצהריים" בחיפוש יום (1543)
    "d8b4c1a97e52_makeup_payment_pending.py": "NEW_SETTINGS",  # PAY: תשלום על השלמה במזכירות (1690)
    "a5d9e2c7b140_postpone_details_note.py": "NEW_SETTINGS",  # V5: "שמחה משפחתית" ו"שני מבחנים באותו יום" ברשימת העילות (1592)
    "c7d2e4a1b449_class_messages.py": "NEW_SETTINGS",  # U10: אורך מרבי לטקסט צינתוק של הודעה לכיתה (1690)
    "d4c16a7e5b57_institution_settings.py": "NEW_SETTINGS",  # U16: שם הסמינר וטלפון המזכירות (1670)
}
# מיגרציות שמוחקות מפתחות (שם הקובץ ← שם המשתנה עם המפתחות שנמחקו)
REMOVED_SETTINGS = {
    "a7c3d9e1f201_drop_absences_settings.py": "KEYS",  # 20.12: אין חוסרים וזימונים (ט5)
}


def test_migration_defaults_match_registry():
    """המיגרציות והרישום בקוד חייבים להתחיל מאותם ערכים."""
    from_migrations = {}
    for name, var in SETTINGS_MIGRATIONS.items():
        spec = importlib.util.spec_from_file_location(name[:-3], os.path.join(ROOT, "alembic", "versions", name))
        mig = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mig)
        from_migrations.update(getattr(mig, var))
    for name, var in REMOVED_SETTINGS.items():
        spec = importlib.util.spec_from_file_location(name[:-3], os.path.join(ROOT, "alembic", "versions", name))
        mig = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mig)
        for k in getattr(mig, var):
            from_migrations.pop(k)
    assert from_migrations == {k: d.default for k, d in app_settings.REGISTRY.items()}


# ---------- שירות קריאה אחד ----------

def test_get_returns_value_and_rejects_unknown_key():
    assert app_settings.get("makeups.max_per_day") == 2
    assert app_settings.get("makeups.max_attempts") is None
    with pytest.raises(KeyError):
        app_settings.get("no.such.key")


def test_missing_row_falls_back_to_default(db, restore):
    db.delete(db.get(Setting, "chain.max_swaps"))
    db.commit()
    app_settings.invalidate()
    assert app_settings.get("chain.max_swaps") == 3
    app_settings.ensure_defaults(db)
    db.commit()
    assert db.get(Setting, "chain.max_swaps").value == 3


def test_cache_is_refreshed_after_change(db, as_, client, restore):
    assert app_settings.get("chain.max_swaps") == 3
    # שינוי ישיר בטבלה (לא דרך השירות) נראה רק אחרי ניקוי המטמון או פקיעתו
    db.get(Setting, "chain.max_swaps").value = 4
    db.commit()
    assert app_settings.get("chain.max_swaps") == 3
    app_settings.invalidate()
    assert app_settings.get("chain.max_swaps") == 4
    # שינוי דרך השירות נראה מיד
    r = client.put("/api/settings/chain.max_swaps", json={"value": 1}, headers=as_("rivka"))
    assert r.status_code == 200
    assert app_settings.get("chain.max_swaps") == 1


# ---------- מסך ניהול ל-admin בלבד, והשינוי נרשם בהיסטוריה ----------

@pytest.mark.parametrize("username,code", [
    ("talmida", 403),  # תלמידה
    ("miriam", 403),  # מרכזת
    ("bracha", 403),  # אחראית קודש
    ("sara", 403),  # מזכירה: רק הגדרות צינתוק סוף השנה (FIX36) – tests/test_permissions.py
    ("leah", 200),  # תפקיד-על
    ("rivka", 200),  # מזכירת-על = admin
])
def test_permissions_per_role(client, as_, username, code, restore):
    h = as_(username)
    get_code = 200 if username == "sara" else code  # מזכירה רואה רשימה מסוננת (החלטה 1060)
    assert client.get("/api/settings", headers=h).status_code == get_code
    r = client.put("/api/settings/chain.max_swaps", json={"value": 4}, headers=h)
    assert r.status_code == code
    if code == 403:
        assert app_settings.get("chain.max_swaps") == 3


def test_listing_has_everything_the_screen_needs(client, as_):
    r = client.get("/api/settings", headers=as_("rivka"))
    items = {x["key"]: x for x in r.json()}
    assert set(items) == set(app_settings.REGISTRY)
    x = items["voice.default_timing"]
    assert x["value"] == "1_day" and x["kind"] == "choice" and x["label"] and x["group"] and x["source"]
    assert {c["value"] for c in x["choices"]} == {"2_days", "1_day", "morning"}


def test_update_is_saved_and_recorded_in_history(client, as_, db, restore):
    before = db.query(History).filter_by(entity_type="setting").count()
    r = client.put("/api/settings/makeups.eligibility_reminder_days", json={"value": 7}, headers=as_("rivka"))
    assert r.status_code == 200
    body = r.json()
    assert body["value"] == 7 and body["updated_by"] and body["updated_at"]
    db.expire_all()
    assert db.get(Setting, "makeups.eligibility_reminder_days").value == 7
    h = db.query(History).filter_by(entity_type="setting").order_by(History.id.desc()).first()
    assert db.query(History).filter_by(entity_type="setting").count() == before + 1
    assert h.old_value == {"key": "makeups.eligibility_reminder_days", "value": 5}
    assert h.new_value == {"key": "makeups.eligibility_reminder_days", "value": 7}
    assert h.actor.username == "rivka"
    # שמירה של אותו ערך לא יוצרת שורת היסטוריה נוספת
    client.put("/api/settings/makeups.eligibility_reminder_days", json={"value": 7}, headers=as_("rivka"))
    assert db.query(History).filter_by(entity_type="setting").count() == before + 1


def test_unknown_key_is_404(client, as_):
    assert client.put("/api/settings/no.such.key", json={"value": 1}, headers=as_("rivka")).status_code == 404


@pytest.mark.parametrize("key,value", [
    ("chain.max_swaps", "שתיים"),
    ("chain.max_swaps", 0),  # מתחת למינימום
    ("chain.max_swaps", 99),  # מעל למקסימום
    ("chain.max_swaps", None),  # חובה
    ("chain.max_swaps", True),
    ("results.store_score", "כן"),
    ("digest.send_time", "7"),
    ("digest.send_time", "25:00"),
    ("voice.default_timing", "none"),  # "בלי תזכורת" נקבע ב-voice.enabled_by_default
    ("postponement.reasons", []),
    ("postponement.reasons", ["מחלה", "מחלה"]),
    ("graduates.reminder_dates", [[31, 2]]),
    ("graduates.reminder_dates", [[1, 13]]),
    # FIX55 (#323): מחרוזות שנראות כמו מספר אבל int() לא ממיר – היו מפילות את השרת (500)
    ("chain.max_swaps", "--5"),
    ("chain.max_swaps", "²"),
    ("chain.max_swaps", "9" * 5000),
    ("jobs.daily_time", "07:00\n"),
    ("jobs.daily_time", "0\u0667:00"),  # ספרה שאינה ASCII
])
def test_invalid_values_are_rejected_in_hebrew(client, as_, key, value, restore):
    r = client.put(f"/api/settings/{key}", json={"value": value}, headers=as_("rivka"))
    assert r.status_code == 422
    assert any("֐" <= ch <= "׿" for ch in r.json()["detail"])  # הודעה בעברית
    assert app_settings.get(key) == app_settings.REGISTRY[key].default


def test_nullable_number_accepts_empty(client, as_, restore):
    h = as_("rivka")
    assert client.put("/api/settings/makeups.max_attempts", json={"value": 4}, headers=h).json()["value"] == 4
    assert client.put("/api/settings/makeups.max_attempts", json={"value": None}, headers=h).json()["value"] is None


# ---------- ההגדרות משפיעות על המערכת ----------

def test_approval_due_follows_settings(db, as_, client, restore):
    from app.services.approvals import deadline_after, response_due
    from app.clock import frozen

    with frozen(now()):
        far = today() + timedelta(days=30)
        urgent, due = response_due(db, far, False)
        assert not urgent and due == deadline_after(db, now(), 48)  # בשעות של ימי לימודים (F4, החלטה 503)
        urgent, due = response_due(db, today() + timedelta(days=1), False)  # יומיים או פחות ← דחופה
        assert urgent and due == deadline_after(db, now(), 12)
        client.put("/api/settings/approval.response_hours.normal", json={"value": 24}, headers=as_("rivka"))
        db.expire_all()
        _, due = response_due(db, far, False)
        assert due == deadline_after(db, now(), 24)
        client.put("/api/settings/approval.school_hours_only", json={"value": False}, headers=as_("rivka"))
        _, due = response_due(db, far, False)
        assert abs((due - now()) - timedelta(hours=24)) < timedelta(minutes=1)


def test_default_call_pref_follows_voice_settings(client, as_, restore):
    from app.services.makeup import default_call_pref

    h = as_("rivka")
    assert default_call_pref() == CallPref.one_day
    client.put("/api/settings/voice.default_timing", json={"value": "morning"}, headers=h)
    assert default_call_pref() == CallPref.morning
    client.put("/api/settings/voice.enabled_by_default", json={"value": False}, headers=h)
    assert default_call_pref() == CallPref.none


def test_postpone_reasons_reach_the_client(client, as_, restore):
    h = as_("rivka")
    client.put("/api/settings/postponement.reasons", json={"value": ["מחלה", "אבל"]}, headers=h)
    assert client.get("/api/me", headers=as_("talmida")).json()["postpone_reasons"] == ["מחלה", "אבל"]


def test_graduate_reminder_dates_are_day_month():
    from datetime import date

    from app.services.lifecycle import next_reminder_date

    # ברירת המחדל: 1.9 ו-1.3
    assert next_reminder_date(date(2027, 1, 10)) == date(2027, 3, 1)
    assert next_reminder_date(date(2027, 3, 2)) == date(2027, 9, 1)
    assert next_reminder_date(date(2027, 9, 1)) == date(2027, 9, 1)


def test_on_change_listener_runs(client, as_, restore):
    seen = []
    app_settings.on_change("digest.send_time", seen.append)
    try:
        client.put("/api/settings/digest.send_time", json={"value": "06:30"}, headers=as_("rivka"))
    finally:
        app_settings._listeners["digest.send_time"].remove(seen.append)
    assert seen == ["06:30"]


def test_number_as_text_is_still_accepted(client, as_, restore):
    h = as_("rivka")
    assert client.put("/api/settings/chain.max_swaps", json={"value": " 4 "}, headers=h).json()["value"] == 4


# ---------- FIX55 (#323): המטמון והמאזינים רק אחרי commit ----------

def test_listener_runs_after_commit_and_sees_new_value(client, as_, restore):
    seen = []

    def fn(_v):  # כמו tasks.daily_jobs_time: קריאה בלי db, בחיבור חדש
        seen.append(app_settings.get("jobs.daily_time"))

    app_settings.on_change("jobs.daily_time", fn)
    try:
        r = client.put("/api/settings/jobs.daily_time", json={"value": "05:15"}, headers=as_("rivka"))
        assert r.status_code == 200 and r.json()["value"] == "05:15"
    finally:
        app_settings._listeners["jobs.daily_time"].remove(fn)
    assert seen == ["05:15"]
    assert app_settings.get("jobs.daily_time") == "05:15"


def test_read_between_flush_and_commit_does_not_poison_cache(db, restore):
    root = db.query(User).filter_by(username="rivka").one()
    app_settings.set_value(db, "jobs.daily_time", "05:15", root)
    assert app_settings.get("jobs.daily_time") == "07:00"  # חיבור אחר עוד לא רואה – והערך הישן נכנס למטמון
    db.commit()
    assert app_settings.get("jobs.daily_time") == "05:15"


def test_savepoint_commit_does_not_run_listeners(db, restore):
    seen = []

    def fn(_v):
        seen.append(app_settings.get("jobs.daily_time"))

    app_settings.on_change("jobs.daily_time", fn)
    try:
        root = db.query(User).filter_by(username="rivka").one()
        with db.begin_nested():
            app_settings.set_value(db, "jobs.daily_time", "05:15", root)
        assert seen == []
        db.commit()
    finally:
        app_settings._listeners["jobs.daily_time"].remove(fn)
    assert seen == ["05:15"]


def test_rollback_does_not_run_listeners(db, restore):
    seen = []
    app_settings.on_change("jobs.daily_time", seen.append)
    try:
        root = db.query(User).filter_by(username="rivka").one()
        app_settings.set_value(db, "jobs.daily_time", "05:15", root)
        assert app_settings.get("jobs.daily_time", db) == "05:15"  # באותה טרנזקציה
        db.rollback()
    finally:
        app_settings._listeners["jobs.daily_time"].remove(seen.append)
    assert seen == []
    assert app_settings.get("jobs.daily_time") == "07:00"


def test_failing_listener_does_not_fail_the_save(client, as_, restore):
    def boom(_v):
        raise RuntimeError("מאזין שנכשל")

    app_settings.on_change("digest.send_time", boom)
    try:
        r = client.put("/api/settings/digest.send_time", json={"value": "06:30"}, headers=as_("rivka"))
    finally:
        app_settings._listeners["digest.send_time"].remove(boom)
    assert r.status_code == 200
    assert app_settings.get("digest.send_time") == "06:30"


# ---------- FIX55 (#323): זוגות הגדרות שתלויות זו בזו ----------

@pytest.mark.parametrize("first,second", [
    (("voice.window_end", "06:00"), None),  # סוף לפני ההתחלה (07:00)
    (("voice.window_start", "22:00"), None),  # התחלה אחרי הסוף (21:00)
    (("voice.window_start", "21:00"), None),  # חלון ריק
    (("voice.window_end", "10:00"), ("voice.window_start", "10:30")),
    (("load.medium_from_percent", 300), None),  # בינוני מעל כבד (200)
    (("load.heavy_from_percent", 40), None),  # כבד מתחת לבינוני (50)
    (("load.medium_from_percent", 200), None),  # שווים: "בינוני" לא מופיע
    (("load.heavy_from_percent", 100), ("load.medium_from_percent", 150)),
])
def test_inverted_pairs_are_rejected(client, as_, first, second, restore):
    h = as_("rivka")
    if second is not None:
        assert client.put(f"/api/settings/{first[0]}", json={"value": first[1]}, headers=h).status_code == 200
        first = second
    key, value = first
    before = app_settings.get(key)
    r = client.put(f"/api/settings/{key}", json={"value": value}, headers=h)
    assert r.status_code == 422
    assert any("֐" <= ch <= "׿" for ch in r.json()["detail"])
    assert app_settings.get(key) == before


def test_valid_pairs_are_accepted(client, as_, restore):
    from app.services.clash import load_level
    h = as_("rivka")
    assert client.put("/api/settings/voice.window_start", json={"value": "08:00"}, headers=h).status_code == 200
    assert client.put("/api/settings/voice.window_end", json={"value": "08:30"}, headers=h).status_code == 200
    assert client.put("/api/settings/load.heavy_from_percent", json={"value": 400}, headers=h).status_code == 200
    assert client.put("/api/settings/load.medium_from_percent", json={"value": 300}, headers=h).status_code == 200
    assert {load_level(s, 100) for s in range(1, 1000)} == {1, 2, 3}


# ---------- מיגרציה קדימה ואחורה ----------

def test_migration_downgrade_and_upgrade(restore):
    from alembic import command
    from alembic.config import Config
    from sqlalchemy import inspect, text

    from app.db import engine

    cfg = Config(os.path.join(ROOT, "alembic.ini"))
    cfg.set_main_option("script_location", os.path.join(ROOT, "alembic"))
    command.downgrade(cfg, "3d127fe69016")  # המיגרציה שלפני settings בשרשרת
    assert "settings" not in inspect(engine).get_table_names()
    command.upgrade(cfg, "head")
    assert "settings" in inspect(engine).get_table_names()
    with engine.connect() as c:
        keys = {k for (k,) in c.execute(text("SELECT key FROM settings"))}
    assert keys == set(app_settings.REGISTRY)
    app_settings.invalidate()


def test_coordinator_answers_migration_keeps_changed_values(restore):
    """FIX54 (#318): המיגרציה משנה את סף הדחיפות רק אם הוא עדיין 3, ומוסיפה "צרכי הסמינר" גם לרשימה שהשתנתה."""
    import json

    from alembic import command
    from alembic.config import Config
    from sqlalchemy import text

    from app.db import engine

    cfg = Config(os.path.join(ROOT, "alembic.ini"))
    cfg.set_main_option("script_location", os.path.join(ROOT, "alembic"))

    def migrate(days, reasons):
        command.downgrade(cfg, "f36c0a1d2e60")
        with engine.begin() as c:
            for k, v in (("postponement.urgent_days", days), ("postponement.reasons", reasons)):
                c.execute(text("UPDATE settings SET value = CAST(:v AS json) WHERE key = :k"), {"k": k, "v": json.dumps(v)})
        command.upgrade(cfg, "head")
        with engine.connect() as c:
            return [c.execute(text("SELECT value FROM settings WHERE key = :k"), {"k": k}).scalar_one()
                    for k in ("postponement.urgent_days", "postponement.reasons")]

    try:
        assert migrate(5, ["מחלה", "חתונה"]) == [5, ["מחלה", "חתונה", "שני מבחנים באותו יום", "צרכי הסמינר"]]
    finally:
        default = ["מחלה", "אירוע משפחתי", "התנגשות עם מבחן אחר", "אחר"]  # הרשימה הישנה: המיגרציה מחליפה את התווית
        assert migrate(3, default) == [2, app_settings.REGISTRY["postponement.reasons"].default]
        app_settings.invalidate()
