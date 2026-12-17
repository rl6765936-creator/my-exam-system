"""אזור אישי בסיסי לתלמידה (#13, SH-07).

- כל נקודות הקצה של אזור התלמידה פתוחות לתלמידה וחסומות (403) לכל תפקיד אחר.
- ניתוק אחרי חוסר פעילות (החלטה 92): /api/me מחזיר את משך הזמן רק לתלמידה.
"""
import pytest

from app.models import Setting
from app.services import app_settings

STUDENT_AREA = ["/api/me/events", "/api/me/makeups", "/api/me/missing", "/api/me/requests", "/api/me/results"]
OTHERS = {"coordinator": "miriam", "secretary": "sara", "super_secretary": "rivka", "management": "hanhala"}


@pytest.mark.parametrize("path", STUDENT_AREA)
def test_student_reaches_her_area(client, as_, path):
    assert client.get(path, headers=as_("talmida")).status_code == 200


@pytest.mark.parametrize("path", STUDENT_AREA)
@pytest.mark.parametrize("role", list(OTHERS))
def test_other_roles_blocked_from_student_area(client, as_, path, role):
    r = client.get(path, headers=as_(OTHERS[role]))
    assert r.status_code == 403, (role, path)
    assert r.json()["code"] == "forbidden"


def test_student_gets_idle_logout_default(client, as_):
    me = client.get("/api/me", headers=as_("talmida")).json()
    assert "student" in me["roles"]
    assert me["idle_logout_minutes"] == app_settings.get("auth.student_idle_logout_minutes") == 30


@pytest.mark.parametrize("role", list(OTHERS))
def test_staff_has_no_idle_logout(client, as_, role):
    assert client.get("/api/me", headers=as_(OTHERS[role])).json()["idle_logout_minutes"] is None


@pytest.fixture()
def idle_setting(db):
    """משנים את ההגדרה בטבלה, ומחזירים לברירת המחדל בסוף."""
    def set_(value):
        db.get(Setting, "auth.student_idle_logout_minutes").value = value
        db.commit()
        app_settings.invalidate()
    yield set_
    set_(30)


def test_idle_logout_follows_settings_table(client, as_, idle_setting):
    idle_setting(15)
    assert client.get("/api/me", headers=as_("talmida")).json()["idle_logout_minutes"] == 15


def test_idle_logout_can_be_disabled(client, as_, idle_setting):
    idle_setting(0)
    assert client.get("/api/me", headers=as_("talmida")).json()["idle_logout_minutes"] is None
