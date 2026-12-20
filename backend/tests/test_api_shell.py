"""מעטפת ה-API ללקוח (#110): פורמט שגיאות אחיד, OpenAPI מסונכרן, והרשאות לפי אזור לכל תפקיד."""
from pathlib import Path

import pytest

from app.errors import error_body
from app.main import app
from app.openapi_export import openapi_text

FRONTEND_OPENAPI = Path(__file__).resolve().parents[2] / "frontend" / "openapi.json"


def _is_error(body: dict, code: str) -> None:
    assert body["code"] == code
    assert isinstance(body["message_he"], str) and body["message_he"]
    assert any("֐" <= ch <= "׿" for ch in body["message_he"]), body["message_he"]
    assert "details" in body


# ---------- פורמט שגיאות {code, message_he, details} ----------

def test_401_without_token(client):
    r = client.get("/api/me")
    assert r.status_code == 401
    _is_error(r.json(), "unauthorized")


def test_403_keeps_hebrew_message_from_code(client, as_):
    r = client.get("/api/admin/users", headers=as_("miriam"))
    assert r.status_code == 403
    _is_error(r.json(), "forbidden")
    assert r.json()["message_he"] == "אין הרשאה לפעולה הזו"


def test_404_from_code(client, as_):
    r = client.get("/api/events/999999", headers=as_("sara"))
    assert r.status_code == 404
    _is_error(r.json(), "not_found")


def test_unknown_route_gets_hebrew_instead_of_framework_english(client):
    r = client.get("/api/no-such-route")
    assert r.status_code == 404
    _is_error(r.json(), "not_found")
    assert r.json()["message_he"] == "לא נמצא"


def test_validation_error_lists_fields(client):
    r = client.post("/api/auth/login", json={"username": "miriam"})
    assert r.status_code == 422
    body = r.json()
    _is_error(body, "validation_error")
    assert any(d["field"] == "password" for d in body["details"])


def test_login_errors_in_uniform_format(client):
    r = client.post("/api/auth/login", json={"username": "miriam", "password": "nope"})
    assert r.status_code == 401
    _is_error(r.json(), "unauthorized")


def test_custom_code_and_details_pass_through():
    body = error_body(409, {"code": "clash", "message_he": "יש התנגשות", "details": {"event_id": 3}})
    assert body["code"] == "clash" and body["message_he"] == "יש התנגשות" and body["details"] == {"event_id": 3}


def test_english_detail_is_replaced_by_hebrew_default():
    body = error_body(400, "Bad thing")
    assert body["code"] == "bad_request" and body["message_he"] == "הבקשה לא תקינה"


# ---------- OpenAPI ----------

def test_openapi_documents_error_model():
    spec = app.openapi()
    assert "ErrorOut" in spec["components"]["schemas"]
    assert set(spec["components"]["schemas"]["ErrorOut"]["required"]) == {"code", "message_he"}
    me = spec["paths"]["/api/me"]["get"]["responses"]
    assert me["4XX"]["content"]["application/json"]["schema"]["$ref"].endswith("/ErrorOut")


def test_frontend_openapi_is_in_sync():
    """הטיפוסים של הלקוח נוצרים מ-frontend/openapi.json. אם הבדיקה נכשלה: cd frontend && npm run gen:api"""
    assert FRONTEND_OPENAPI.read_text(encoding="utf-8") == openapi_text()


# ---------- הרשאות לפי אזור לכל תפקיד (התאמה לשמירת הניתוב בלקוח) ----------

USERS = {
    "student": "talmida",
    "coordinator": "miriam",
    "secretary": "sara",
    "secretary_super": "rivka",
    "super_role": "leah",
}

# אזור ← נקודת קצה מייצגת ← התפקידים שמורשות
AREAS = [
    ("student", "/api/me/requests", {"student"}),
    ("coordinator", "/api/home/coordinator", {"coordinator"}),
    ("secretary", "/api/home/secretary", {"secretary", "secretary_super"}),
    ("admin", "/api/admin/users", {"secretary_super", "super_role"}),
    ("staff", "/api/calendar/central?start=2026-01-01&end=2026-01-31", {"coordinator", "secretary", "secretary_super", "super_role"}),
]


@pytest.mark.parametrize("area,path,allowed", AREAS, ids=[a[0] for a in AREAS])
@pytest.mark.parametrize("role", list(USERS))
def test_each_role_reaches_only_its_area(client, as_, area, path, allowed, role):
    r = client.get(path, headers=as_(USERS[role]))
    if role in allowed:
        assert r.status_code == 200, (role, area, r.text)
    else:
        assert r.status_code == 403, (role, area, r.status_code)
        _is_error(r.json(), "forbidden")
