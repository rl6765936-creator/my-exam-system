"""FIX66 (#349), ממצאים 2–3: נתוני הדמו לא נטענים בייצור, וב-staging לא עם סיסמת ברירת המחדל (החלטות 1361–1362)."""
import pytest

from app import seed
from app.config import settings


class _NoDb:
    """מנוע מסד שנכשל בכל שימוש: הבדיקה צריכה לעצור לפני שה-seed נוגע במסד."""

    def begin(self):
        raise AssertionError("seed נגע במסד")

    def connect(self):
        raise AssertionError("seed נגע במסד")


@pytest.fixture()
def no_db(monkeypatch):
    touched: list[str] = []

    def _no_session():
        raise AssertionError("seed פתח חיבור למסד")
    monkeypatch.setattr(seed, "engine", _NoDb())
    monkeypatch.setattr(seed, "SessionLocal", _no_session)
    monkeypatch.setattr(seed.Base.metadata, "drop_all", lambda *a, **k: touched.append("drop_all"))
    monkeypatch.setattr(seed.Base.metadata, "create_all", lambda *a, **k: touched.append("create_all"))
    return touched


@pytest.mark.parametrize("fn", ["reset", "run"])
def test_seed_refuses_in_production(monkeypatch, no_db, fn):
    monkeypatch.setattr(settings, "app_env", "production")
    monkeypatch.setattr(seed, "PASSWORD", "a-very-strong-password-123")
    with pytest.raises(SystemExit) as e:
        getattr(seed, fn)()
    assert "ייצור" in str(e.value.code)
    assert no_db == []


@pytest.mark.parametrize("fn", ["reset", "run"])
@pytest.mark.parametrize("password", ["demo1234", "short"])
def test_seed_in_staging_refuses_weak_password(monkeypatch, no_db, fn, password):
    """staging פתוחה באינטרנט: בלי SEED_PASSWORD (או עם סיסמה קצרה) ה-seed לא בונה משתמשות, וגם reset לא מוחק."""
    monkeypatch.setattr(settings, "app_env", "staging")
    monkeypatch.setattr(seed, "PASSWORD", password)
    with pytest.raises(SystemExit) as e:
        getattr(seed, fn)()
    assert "SEED_PASSWORD" in str(e.value.code)
    assert no_db == []


def test_seed_in_staging_with_strong_password_passes_guard(monkeypatch):
    monkeypatch.setattr(settings, "app_env", "staging")
    monkeypatch.setattr(seed, "PASSWORD", "a-very-strong-password-123")
    seed.check_environment()  # לא זורק


def test_seed_locally_keeps_default_password(monkeypatch):
    """בסביבה המקומית (סביבת הדמו) ברירת המחדל נשארת, לפי החלטה 16."""
    monkeypatch.setattr(settings, "app_env", "local")
    monkeypatch.setattr(seed, "PASSWORD", "demo1234")
    seed.check_environment()
