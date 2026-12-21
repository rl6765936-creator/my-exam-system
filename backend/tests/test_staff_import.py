"""U14 (#455): ייבוא צוות מאקסל – עמודות, שיוך מזכירות, ייבוא חוזר והרשאות (החלטות 1650–1655)."""
from __future__ import annotations

import io
import itertools

import pytest
from openpyxl import Workbook, load_workbook

from app.db import SessionLocal
from app.models import History, ImportRow, SecretaryCoordinator, Specialization, Subject, User
from app.services import secretary_assignment
from app.services.staff_import import COLUMNS, OPTIONAL_COLUMNS, parse_roles, split_list

STUDENT, COORD, KODESH, SEC, SUPER, MGMT = "talmida", "miriam", "bracha", "sara", "rivka", "leah"
ALL = (STUDENT, COORD, KODESH, SEC, SUPER, MGMT)
HEADER = COLUMNS + OPTIONAL_COLUMNS
BASE = "/api/admin/staff-import"
PREFIX = "u14x"
_n = itertools.count(1)


def _xlsx(rows, header=HEADER) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.append(header)
    for r in rows:
        ws.append(list(r) + [None] * (len(header) - len(r)))
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _name() -> str:
    return f"{PREFIX}{next(_n)}"


def _preview(client, h, rows, header=HEADER):
    r = client.post(f"{BASE}/preview", headers=h, files={"file": ("staff.xlsx", _xlsx(rows, header))})
    assert r.status_code == 200, r.text
    return r.json()


def _commit(client, h, p):
    r = client.post(f"{BASE}/{p['import_id']}/commit", headers=h)
    assert r.status_code == 200, r.text
    return r.json()


def _by_line(p):
    out = {}
    for group in ("ok", "errors", "duplicates", "unknown"):
        for x in p[group]:
            out[x["line"]] = (group, x)
    return out


@pytest.fixture(autouse=True)
def _cleanup():
    """המשתמשות שנוצרו כאן מושבתות בסוף, כדי שלא ישפיעו על בדיקות אחרות (רשימות מזכירות ומרכזות)."""
    yield
    with SessionLocal() as s:
        ids = [u.id for u in s.query(User).filter(User.username.like(f"{PREFIX}%")).all()]
        if ids:
            s.query(SecretaryCoordinator).filter(
                (SecretaryCoordinator.secretary_id.in_(ids)) | (SecretaryCoordinator.coordinator_id.in_(ids))
            ).delete(synchronize_session=False)
            for sub in s.query(Subject).filter(Subject.coordinator_id.in_(ids)).all():
                sub.coordinator_id = None
                sub.active = False
            s.query(User).filter(User.id.in_(ids)).update({"active": False, "email": None},
                                                         synchronize_session=False)
        s.commit()


def _new_subject(db) -> Subject:
    s = Subject(name=f"{PREFIX} מקצוע {next(_n)}", coordinator_id=None)
    db.add(s)
    db.commit()
    return s


# ---------------- עזרי פענוח ----------------

def test_parse_roles_variants():
    assert parse_roles("מרכזת") == ["coordinator"]
    assert parse_roles("מזכירה") == ["secretary"]
    assert parse_roles("מרכזת, מזכירה") == ["coordinator", "secretary"]
    assert parse_roles("מרכזת ומזכירה") == ["coordinator", "secretary"]
    assert parse_roles("מזכירה / מרכזת") == ["coordinator", "secretary"]
    for bad_value in ("", "מנהלת", "תפקיד-על"):
        with pytest.raises(ValueError):
            parse_roles(bad_value)


def test_split_list():
    assert split_list("א, ב;ג\nא") == ["א", "ב", "ג"]
    assert split_list(None) == []


# ---------------- הרשאות ----------------

@pytest.mark.parametrize("who", ALL)
def test_template_and_preview_only_super_role(client, as_, who):
    allowed = who in (SUPER, MGMT)
    h = as_(who)
    r = client.get(f"{BASE}/template.xlsx", headers=h)
    assert r.status_code == (200 if allowed else 403)
    r = client.post(f"{BASE}/preview", headers=h, files={"file": ("s.xlsx", _xlsx([["א", _name(), "מרכזת"]]))})
    assert r.status_code == (200 if allowed else 403), r.text
    # גם דרך נקודות הייבוא הכלליות אי אפשר לעקוף
    r = client.post("/api/imports/preview", headers=h, data={"kind": "staff", "context": "{}"},
                    files={"file": ("s.xlsx", _xlsx([["א", _name(), "מרכזת"]]))})
    if who not in (SUPER,):
        assert r.status_code == 403


def test_template_has_all_columns(client, as_):
    r = client.get(f"{BASE}/template.xlsx", headers=as_(MGMT))
    wb = load_workbook(io.BytesIO(r.content))
    assert [c.value for c in wb.worksheets[0][1]] == HEADER
    assert wb.worksheets[0].max_row == 1  # בגיליון שנקרא בייבוא – רק כותרות, בלי שורות דוגמה
    assert len(wb.worksheets) == 2


def test_secretary_cannot_see_staff_import(client, as_):
    p = _preview(client, as_(SUPER), [["רחל", _name(), "מרכזת"]])
    r = client.get(f"/api/imports/{p['import_id']}", headers=as_(SEC))
    assert r.status_code == 403
    r = client.get("/api/imports", headers=as_(SEC))
    assert all(j["kind"] != "staff" for j in r.json())
    # ושמירה רק בידי מי שהעלתה
    r = client.post(f"{BASE}/{p['import_id']}/commit", headers=as_(MGMT))
    assert r.status_code == 403
    r = client.get(f"{BASE}/{p['import_id']}", headers=as_(MGMT))
    assert r.status_code == 200


def test_missing_required_column_is_400(client, as_):
    r = client.post(f"{BASE}/preview", headers=as_(MGMT),
                    files={"file": ("s.xlsx", _xlsx([["א", "ב"]], header=["שם מלא", "שם משתמש"]))})
    assert r.status_code == 400
    assert "תפקיד" in r.json()["message_he"]


# ---------------- כל עמודה ----------------

def test_preview_errors_per_column(client, as_, db):
    student_username = db.query(User).filter(User.student_id.isnot(None)).first().username
    taken_email = db.query(User).filter_by(username="miriam").one().email
    u = _name()
    rows = [
        ["", _name(), "מרכזת"],                                   # 2 חסר שם
        ["רחל", "", "מרכזת"],                                     # 3 חסר שם משתמש
        ["רחל", _name(), "מנהלת"],                                # 4 תפקיד לא מוכר
        ["רחל", _name(), "מרכזת", "לא-מייל"],                     # 5 מייל לא תקין
        ["רחל", _name(), "מרכזת", "", "12"],                      # 6 טלפון לא תקין
        ["רחל", _name(), "מרכזת", "", "", "אין מקצוע כזה"],       # 7 מקצוע לא קיים
        ["רחל", _name(), "מרכזת", "", "", "", "אין התמחות כזו"],  # 8 התמחות לא קיימת
        ["רחל", _name(), "מזכירה", "", "", "תכנות"],               # 9 מקצוע למזכירה
        ["רחל", _name(), "מרכזת", "", "", "", "", "miriam"],      # 10 מרכזות למרכזת
        ["רחל", _name(), "מזכירה", "", "", "", "", "nobody-x"],   # 11 מרכזת לא קיימת
        ["רחל", _name(), "מזכירה", "", "", "", "", "sara"],       # 12 משויכת למי שאינה מרכזת
        ["רחל", _name(), "מרכזת", taken_email],                   # 13 מייל תפוס
        ["רחל", student_username, "מרכזת"],                       # 14 חשבון של תלמידה
        ["רחל", u, "מרכזת"],                                      # 15 תקינה
        ["רחל 2", u.upper(), "מזכירה"],                           # 16 אותו שם משתמש (בלי הבדל אותיות)
        ["רחל", "שם עם רווח", "מרכזת"],                           # 17 רווח בשם משתמש
        ["רחל", _name(), "מרכזת", "", "", "תכנות"],               # 18 מקצוע של מרכזת אחרת
    ]
    p = _preview(client, as_(MGMT), rows)
    lines = _by_line(p)
    expect = {2: "שם מלא", 3: "שם משתמש", 4: "תפקיד", 5: "מייל", 6: "טלפון", 7: "מקצוע", 8: "התמחות",
              9: "רק למרכזת", 10: "רק למזכירה", 11: "nobody-x", 12: "sara", 13: "המייל", 14: "תלמידה",
              17: "רווחים", 18: "חנה"}
    for line, word in expect.items():
        group, x = lines[line]
        assert group == "errors", (line, x)
        assert word in x["reason"], (line, x["reason"])
    assert lines[15][0] == "ok" and lines[15][1]["data"]["action"] == "create"
    assert lines[16][0] == "duplicates"
    # תצוגה מקדימה לא יוצרת כלום
    assert db.query(User).filter(User.username == u).count() == 0


def test_same_email_twice_in_file(client, as_):
    p = _preview(client, as_(MGMT), [["א", _name(), "מרכזת", "same-u14@example.org"],
                                      ["ב", _name(), "מרכזת", "same-u14@example.org"]])
    lines = _by_line(p)
    assert lines[2][0] == "ok"
    assert lines[3][0] == "errors" and "בקובץ" in lines[3][1]["reason"]


# ---------------- שמירה ----------------

def test_commit_creates_users_with_temp_passwords(client, as_, db):
    sub = _new_subject(db)
    spec = db.query(Specialization).filter_by(name="מחשבים").one()
    c, s = _name(), _name()
    p = _preview(client, as_(MGMT), [
        ["רחל כהן", c, "מרכזת", f"{c}@example.org", "050-1234567", sub.name, spec.name],
        ["שושנה לוי", s, "מזכירה", "", "", "", "", c],
    ])
    assert [x["data"]["action"] for x in p["ok"]] == ["create", "create"]
    out = _commit(client, as_(MGMT), p)
    rep = out["report"]
    assert out["saved"] == 2 and rep["created"] == 2 and rep["updated"] == 0
    pw = {x["username"]: x["password"] for x in rep["passwords"]}
    assert set(pw) == {c, s}

    db.expire_all()
    cu = db.query(User).filter_by(username=c).one()
    su = db.query(User).filter_by(username=s).one()
    assert cu.roles == ["coordinator"] and su.roles == ["secretary"]
    assert cu.must_change_password and su.must_change_password
    assert cu.email == f"{c}@example.org" and cu.phone == "050-1234567"
    assert [x.id for x in cu.specializations] == [spec.id]
    assert db.get(Subject, sub.id).coordinator_id == cu.id
    # שיוך המזכירה למרכזת שנוספה באותו קובץ (U5)
    assert secretary_assignment.secretary_ids_of(db, cu.id) == [su.id]
    # היסטוריה: הייבוא, יצירת החשבונות, שיוך המקצוע והמזכירות
    assert db.query(History).filter_by(entity_type="import", entity_id=p["import_id"]).count() == 1
    assert db.query(History).filter_by(entity_type="user", entity_id=cu.id, action="יצירת חשבון מייבוא").count() == 1
    assert db.query(History).filter_by(entity_type="user", entity_id=cu.id, action="שיוך מזכירות").count() == 1
    assert db.query(History).filter_by(entity_type="subject", entity_id=sub.id).count() == 1
    # הסיסמה הזמנית עובדת, ולא נשמרה בשום מקום
    r = client.post("/api/auth/login", json={"username": c, "password": pw[c]})
    assert r.status_code == 200, r.text
    for row in db.query(ImportRow).filter_by(import_id=p["import_id"]).all():
        assert pw[c] not in str(row.parsed) and pw[s] not in str(row.parsed)
    again = client.get(f"{BASE}/{p['import_id']}", headers=as_(MGMT)).json()
    assert pw[c] not in str(again)
    # מוצגת פעם אחת: שמירה חוזרת של אותו ייבוא נדחית
    assert client.post(f"{BASE}/{p['import_id']}/commit", headers=as_(MGMT)).status_code == 400


def test_secretary_assigned_to_existing_coordinators(client, as_, db):
    s = _name()
    out = _commit(client, as_(MGMT), _preview(client, as_(MGMT), [["שושנה", s, "מזכירה", "", "", "", "", "miriam, pessi"]]))
    assert out["report"]["created"] == 1
    db.expire_all()
    su = db.query(User).filter_by(username=s).one()
    assert secretary_assignment.coordinator_ids_of(db, su) == sorted(
        u.id for u in db.query(User).filter(User.username.in_(["miriam", "pessi"])))
    # ייבוא חוזר עם מרכזת אחת: השיוך מוחלף (pessi מוסרת), ומי שלא בקובץ לא נפגעת
    sara_before = secretary_assignment.coordinator_ids_of(db, db.query(User).filter_by(username="sara").one())
    out = _commit(client, as_(MGMT), _preview(client, as_(MGMT), [["שושנה", s, "מזכירה", "", "", "", "", "miriam"]]))
    assert out["report"]["updated"] == 1
    db.expire_all()
    assert secretary_assignment.coordinator_ids_of(db, su) == [db.query(User).filter_by(username="miriam").one().id]
    assert secretary_assignment.coordinator_ids_of(db, db.query(User).filter_by(username="sara").one()) == sara_before


def test_reimport_updates_by_username_without_duplicates(client, as_, db):
    u = _name()
    rows = [["רחל", u, "מרכזת", f"{u}@example.org"]]
    first = _commit(client, as_(MGMT), _preview(client, as_(MGMT), rows))
    db.expire_all()
    user = db.query(User).filter_by(username=u).one()
    pw_hash = user.password_hash
    # אותו קובץ שוב: מותר (לא 409), אין שינוי ואין כפילות
    p = _preview(client, as_(MGMT), rows)
    assert p["can_commit"] and [x["data"]["action"] for x in p["ok"]] == ["same"]
    out = _commit(client, as_(MGMT), p)
    assert out["saved"] == 0 and out["report"]["unchanged"] == 1 and out["report"]["passwords"] == []
    # עדכון: שם, טלפון ותפקיד. תא מייל ריק = המייל נשאר. תפקיד-על שניתן ידנית נשמר. הסיסמה לא משתנה
    user.roles = ["coordinator", "super_role"]
    db.commit()
    p = _preview(client, as_(MGMT), [["רחל כהן", u.upper(), "מרכזת ומזכירה", "", "02-6543210"]])
    x = p["ok"][0]["data"]
    assert x["action"] == "update" and set(x["changes"]) == {"שם", "טלפון", "תפקיד"}
    out = _commit(client, as_(MGMT), p)
    assert out["report"]["updated"] == 1 and out["report"]["passwords"] == []
    db.expire_all()
    assert db.query(User).filter(User.username.ilike(u)).count() == 1
    user = db.query(User).filter_by(username=u).one()
    assert user.full_name == "רחל כהן" and user.phone == "02-6543210" and user.email == f"{u}@example.org"
    assert sorted(user.roles) == ["coordinator", "secretary", "super_role"]
    assert user.password_hash == pw_hash
    assert db.query(History).filter_by(entity_type="user", entity_id=user.id, action="שינוי הרשאות מייבוא").count() == 1
    assert first["report"]["created"] == 1


def test_cannot_remove_coordinator_role_with_subjects(client, as_):
    p = _preview(client, as_(MGMT), [["מרים דהן", "miriam", "מזכירה"]])
    assert p["errors"] and "מקצועות" in p["errors"][0]["reason"]


def test_assignment_to_coordinator_row_that_failed_is_skipped(client, as_, db):
    """מזכירה משויכת למרכזת חדשה מהקובץ, אבל השורה של המרכזת לא תקינה: המזכירה נשמרת בלי השיוך, ובדוח."""
    c, s = _name(), _name()
    p = _preview(client, as_(MGMT), [["רחל", c, "מרכזת", "לא-מייל"], ["שושנה", s, "מזכירה", "", "", "", "", c]])
    assert len(p["errors"]) == 1 and len(p["ok"]) == 1
    out = _commit(client, as_(MGMT), p)
    assert out["report"]["skipped_assignments"] == [f"שושנה ← {c}"]
    db.expire_all()
    assert secretary_assignment.coordinator_ids_of(db, db.query(User).filter_by(username=s).one()) == []


def test_cancel(client, as_):
    p = _preview(client, as_(MGMT), [["רחל", _name(), "מרכזת"]])
    assert client.post(f"{BASE}/{p['import_id']}/cancel", headers=as_(SUPER)).status_code == 403
    assert client.post(f"{BASE}/{p['import_id']}/cancel", headers=as_(MGMT)).status_code == 200
    assert client.post(f"{BASE}/{p['import_id']}/commit", headers=as_(MGMT)).status_code == 400


def test_phone_saved_as_number_in_excel_keeps_leading_zero(client, as_, db):
    """כמו בייבוא התלמידות: טלפון שנשמר באקסל כמספר מקבל בחזרה את ה-0 שבהתחלה."""
    u = _name()
    _commit(client, as_(MGMT), _preview(client, as_(MGMT), [["רחל", u, "מרכזת", "", 501234567]]))
    db.expire_all()
    assert db.query(User).filter_by(username=u).one().phone == "0501234567"
