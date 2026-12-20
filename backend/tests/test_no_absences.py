"""אין במערכת דוח חוסרים, סף או זימון לשיחת בירור (החלטה 20.12.2026, open-questions ט5)."""
import pytest

from app.services import app_settings


@pytest.mark.parametrize("path,user", [
    ("/api/reports/missing", "sara"),
    ("/api/reports/missing", "miriam"),
    ("/api/me/missing", "talmida"),
])
def test_absences_endpoints_removed(client, as_, path, user):
    assert client.get(path, headers=as_(user)).status_code == 404


@pytest.mark.parametrize("key", ["absences.enabled", "summons.enabled"])
def test_absences_settings_removed(key):
    assert key not in app_settings.REGISTRY
