"""הגדרות מוסד: שם הסמינר וטלפון המזכירות (U16, #457, החלטה 1670).

שמירה (והיסטוריה), הרשאה, גיבוי לערך מהגדרות השרת כשההגדרה ריקה, ושימוש בערכים בכניסה, ב-/me, בהודעות ובהדפסה.
"""
import io
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from pypdf import PdfReader

from app import seed
from app.clock import today
from app.config import settings
from app.main import app
from app.models import GradReminder, GradReminderRecipient, GradStatus, History, Setting, Student, StudentStatus, User
from app.services import app_settings, institution, notify
from app.services import graduates as grads
from app.services.pdf import TableSection, table_pdf

NAME, PHONE = app_settings.INSTITUTION_NAME_KEY, app_settings.SECRETARY_PHONE_KEY
KEYS = (NAME, PHONE)


@pytest.fixture()
def restore(db):
    """אחרי כל בדיקה – שתי ההגדרות חוזרות לריק."""
    yield
    db.rollback()
    for k in KEYS:
        row = db.get(Setting, k)
        row.value, row.updated_by_id, row.updated_at = "", None, None
    db.commit()
    app_settings.invalidate()


def _put(client, h, key, value):
    return client.put(f"/api/settings/{key}", json={"value": value}, headers=h)


# ---------- ברירת מחדל וגיבוי ----------

def test_defaults_are_empty_and_phone_falls_back_to_server_config(db, restore):
    assert app_settings.REGISTRY[NAME].default == "" and app_settings.REGISTRY[PHONE].default == ""
    assert {r.key: r.value for r in db.query(Setting).filter(Setting.key.in_(KEYS))} == {NAME: "", PHONE: ""}
    assert institution.name(db) == ""
    assert institution.secretary_phone(db) == settings.secretary_phone
    assert institution.signature(db) == settings.email_from_name


def test_cleared_phone_falls_back_again(client, as_, db, restore):
    h = as_("rivka")
    assert _put(client, h, PHONE, "02-5555555").status_code == 200
    assert institution.secretary_phone() == "02-5555555"
    r = _put(client, h, PHONE, "  ")
    assert r.status_code == 200 and r.json()["value"] == ""
    assert institution.secretary_phone() == settings.secretary_phone


# ---------- שמירה והיסטוריה ----------

def test_super_role_saves_both_and_history_is_recorded(client, as_, db, restore):
    before = db.query(History).filter_by(entity_type="setting").count()
    h = as_("leah")  # תפקיד-על לבדו
    r = _put(client, h, NAME, "  סמינר   בית יעקב ")
    assert r.status_code == 200
    assert r.json()["value"] == "סמינר בית יעקב"  # רווחים מיותרים יורדים
    assert r.json()["kind"] == "text" and r.json()["max"] == 80
    assert _put(client, h, PHONE, "03-6123456").status_code == 200
    db.expire_all()
    assert db.query(History).filter_by(entity_type="setting").count() == before + 2
    last = db.query(History).filter_by(entity_type="setting").order_by(History.id.desc()).first()
    assert last.old_value == {"key": PHONE, "value": ""}
    assert last.new_value == {"key": PHONE, "value": "03-6123456"}
    assert last.actor.username == "leah"
    assert institution.name() == "סמינר בית יעקב" and institution.secretary_phone() == "03-6123456"


@pytest.mark.parametrize("key,value", [
    (PHONE, "טלפון"),
    (PHONE, "03-123456a"),
    (PHONE, "0" * 31),
    (NAME, "א" * 81),
    (NAME, 5),
    (NAME, ["סמינר"]),
])
def test_invalid_values_are_rejected_in_hebrew(client, as_, key, value, restore):
    r = _put(client, as_("rivka"), key, value)
    assert r.status_code == 422
    assert any("֐" <= ch <= "׿" for ch in r.json()["detail"])
    assert app_settings.get(key) == ""


def test_null_is_saved_as_empty(client, as_, restore):
    h = as_("rivka")
    _put(client, h, NAME, "סמינר")
    r = _put(client, h, NAME, None)
    assert r.status_code == 200 and r.json()["value"] == ""


# ---------- הרשאות ----------

@pytest.mark.parametrize("username,code", [
    ("talmida", 403), ("miriam", 403), ("bracha", 403),
    ("sara", 403),  # מזכירה אינה תפקיד-על: היא לא משנה את פרטי המוסד
    ("leah", 200), ("rivka", 200),
])
def test_only_super_role_edits(client, as_, username, code, restore):
    h = as_(username)
    for key, value in ((NAME, "סמינר"), (PHONE, "03-1111111")):
        assert _put(client, h, key, value).status_code == code
    if code == 403:
        assert app_settings.get(NAME) == "" and app_settings.get(PHONE) == ""


def test_secretary_does_not_see_them_in_the_list(client, as_):
    keys = {x["key"] for x in client.get("/api/settings", headers=as_("sara")).json()}
    assert not keys & set(KEYS)


def test_unauthenticated_put_is_401(restore):
    assert TestClient(app).put(f"/api/settings/{NAME}", json={"value": "x"}).status_code == 401


# ---------- הצגה ----------

def test_public_endpoint_has_only_the_name(client, as_, restore):
    anon = TestClient(app)
    assert anon.get("/api/institution").json() == {"name": ""}
    h = as_("rivka")
    _put(client, h, NAME, "סמינר בית יעקב")
    _put(client, h, PHONE, "03-6123456")
    r = anon.get("/api/institution")
    assert r.status_code == 200 and r.json() == {"name": "סמינר בית יעקב"}  # הטלפון רק למחוברות


def test_me_has_name_and_phone(client, as_, restore):
    h = as_("talmida")
    me = client.get("/api/me", headers=h).json()
    assert me["institution_name"] == "" and me["secretary_phone"] == settings.secretary_phone
    _put(client, as_("rivka"), NAME, "סמינר בית יעקב")
    _put(client, as_("rivka"), PHONE, "03-6123456")
    me = client.get("/api/me", headers=h).json()
    assert me["institution_name"] == "סמינר בית יעקב" and me["secretary_phone"] == "03-6123456"


def test_graduate_login_message_uses_phone_from_settings(client, as_, db, restore):
    grad_user = (db.query(User).join(Student, User.student_id == Student.id)
                 .filter(Student.status == StudentStatus.graduate).order_by(User.id).first())
    assert grad_user is not None
    body = {"username": grad_user.username, "password": seed.PASSWORD}
    r = TestClient(app).post("/api/auth/login", json=body)
    assert r.status_code == 403 and settings.secretary_phone in r.json()["detail"]
    _put(client, as_("rivka"), PHONE, "08-9998888")
    r = TestClient(app).post("/api/auth/login", json=body)
    assert r.status_code == 403 and "08-9998888" in r.json()["detail"]


def test_graduate_reminder_uses_phone_from_settings(db, monkeypatch, restore):
    leah = db.query(User).filter_by(username="leah").one()
    app_settings.set_value(db, PHONE, "08-1234567", actor=leah)
    g = db.query(Student).filter(Student.status == StudentStatus.graduate).order_by(Student.id).first()
    g.grad_status, g.stop_reminders = GradStatus.no_cert, False
    rem = GradReminder(date=today() + timedelta(days=409))
    db.add(rem)
    db.flush()
    rem.recipients.append(GradReminderRecipient(student_id=g.id))
    db.flush()
    sent = []
    monkeypatch.setattr(grads, "notify", lambda db, to, kind, title, body=None, **k: sent.append(body))
    assert grads.send_grad_reminder(db, rem) == 1
    assert "08-1234567" in sent[0]


def test_email_signature_has_the_institution_name(client, as_, restore):
    assert notify.render_email_text("כותרת", "גוף", "/").endswith(settings.email_from_name)
    _put(client, as_("rivka"), NAME, "סמינר <בית יעקב>")
    sig = f"{settings.email_from_name} · סמינר <בית יעקב>"
    assert notify.render_email_text("כותרת", "גוף", "/").endswith(sig)
    html = notify.render_email("כותרת", "גוף", "/")
    assert "סמינר &lt;בית יעקב&gt;" in html and "<בית" not in html  # מוצג כטקסט, לא כ-HTML


def test_pdf_page_has_the_institution_name():
    data = table_pdf(TableSection("רשימת חתימות", ["שם"], [["אסתי"]], org="סמינר הדוגמה"))
    text = PdfReader(io.BytesIO(data)).pages[0].extract_text()
    assert "סמינר" in text and "הדוגמה" in text
    plain = PdfReader(io.BytesIO(table_pdf(TableSection("רשימת חתימות", ["שם"], [["אסתי"]])))).pages[0].extract_text()
    assert "סמינר" not in plain


def test_session_kit_pages_carry_the_institution_name(client, as_, monkeypatch, restore):
    from datetime import time
    from types import SimpleNamespace

    from app.services import kit
    _put(client, as_("rivka"), NAME, "סמינר הדוגמה")
    seen: list = []
    monkeypatch.setattr(kit, "table_pdf", lambda sections: seen.extend(sections) or b"%PDF")
    monkeypatch.setattr(kit, "merge_pdfs", lambda parts: parts[0])
    kit.build_kit(SimpleNamespace(date=today(), time=time(9, 0)), [], {})
    assert seen and all(s.org == "סמינר הדוגמה" for s in seen)
