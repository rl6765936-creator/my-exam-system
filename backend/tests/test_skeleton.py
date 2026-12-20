"""שלד הפרויקט (משימה 001): נקודת הבריאות, הרשאות בסיס לכל תפקיד ומיגרציות קדימה ואחורה."""
import os

import pytest
from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import inspect, text

from app import seed
from app.db import Base, engine

BACKEND_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _alembic_cfg() -> Config:
    cfg = Config(os.path.join(BACKEND_DIR, "alembic.ini"))
    cfg.set_main_option("script_location", os.path.join(BACKEND_DIR, "alembic"))
    return cfg


def test_health_ok_without_login(client):
    r = client.get("/health")
    assert r.status_code == 200
    assert r.json()["status"] == "ok"  # שאר השדות (env, commit) נבדקים ב-test_environments.py


# משתמשת דמו אחת לכל תפקיד (ובנוסף בעלת הרשאת קודש)
ROLE_USERS = {
    "coordinator": "miriam",
    "kodesh": "bracha",
    "secretary": "sara",
    "secretary_super": "rivka",
    "super_role": "leah",
    "student": "talmida",
}


def test_api_requires_login(client):
    assert client.get("/api/me").status_code == 401


@pytest.mark.parametrize("role,username", ROLE_USERS.items())
def test_every_role_can_log_in_and_get_own_profile(client, as_, role, username):
    r = client.get("/api/me", headers=as_(username))
    assert r.status_code == 200, r.text
    if role not in ("kodesh", "secretary_super"):
        assert role in r.json()["roles"]


@pytest.mark.parametrize("role,username", ROLE_USERS.items())
def test_user_admin_only_for_super_role(client, as_, role, username):
    """ניהול משתמשות שמור למזכירת-על בלבד, והבדיקה נעשית בשרת."""
    status = client.get("/api/admin/users", headers=as_(username)).status_code
    assert status == (200 if role in ("secretary_super", "super_role") else 403)


def test_single_migration_head():
    heads = ScriptDirectory.from_config(_alembic_cfg()).get_heads()
    assert len(heads) == 1, f"יותר מראש מיגרציות אחד: {heads}"


def test_migrations_upgrade_check_downgrade():
    """המיגרציות עולות על מסד ריק, תואמות למודלים, ויורדות חזרה עד הסוף."""
    cfg = _alembic_cfg()
    Base.metadata.drop_all(engine)
    with engine.begin() as c:
        c.execute(text("DROP TABLE IF EXISTS alembic_version"))
    try:
        command.upgrade(cfg, "head")
        tables = set(inspect(engine).get_table_names())
        assert set(Base.metadata.tables) <= tables
        command.check(cfg)  # נכשל אם יש שינוי במודלים שאין לו מיגרציה

        command.downgrade(cfg, "base")
        left = set(inspect(engine).get_table_names()) - {"alembic_version"}
        assert left == set()

        command.upgrade(cfg, "head")
    finally:
        # מחזירים את מסד הבדיקות לנתוני הדמו, בשביל בדיקות שרצות אחרי זו
        seed.reset()
        seed.run()
