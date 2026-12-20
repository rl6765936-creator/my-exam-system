"""התאמה בין מסד שנבנה במיגרציות למסד שנבנה ב-create_all, ומחיקה של אירוע עם רשומות תלויות (FIX59, #328)."""
import os
import subprocess
import sys
import uuid
from datetime import timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, inspect, text

from app import seed
from app.clock import today
from app.db import Base
from app.main import app
from app.models import Event, MakeupForm, Specialization, Subject
from app.services.school_calendar import SchoolDays

BACKEND = Path(__file__).resolve().parent.parent
PDF = b"%PDF-1.4\n%test\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF\n"


class _TempSchema:
    """סכמה זמנית באותו מסד בדיקות, עם alembic שרץ עליה (כמו ב-test_migration_upgrade_and_downgrade)."""

    def __init__(self):
        self.base_url = os.environ["DATABASE_URL"]
        self.name = f"mig_{uuid.uuid4().hex[:8]}"
        sep = "&" if "?" in self.base_url else "?"
        self.url = f"{self.base_url}{sep}options=-csearch_path%3D{self.name}"
        self.admin = create_engine(self.base_url)
        with self.admin.begin() as c:
            c.execute(text(f'CREATE SCHEMA "{self.name}"'))
        self.engine = create_engine(self.url)

    def alembic(self, *args):
        res = subprocess.run([sys.executable, "-m", "alembic", *args], cwd=BACKEND,
                             env={**os.environ, "DATABASE_URL": self.url},
                             capture_output=True, text=True, encoding="utf-8", errors="replace", check=False)
        assert res.returncode == 0, res.stderr

    def close(self):
        self.engine.dispose()
        with self.admin.begin() as c:
            c.execute(text(f'DROP SCHEMA "{self.name}" CASCADE'))
        self.admin.dispose()


@pytest.fixture()
def temp_schema():
    s = _TempSchema()
    yield s
    s.close()


def _catalog(eng, schema):
    """שמות האילוצים (ובמפתחות זרים ובדיקות גם ההגדרה), האינדקסים והרצפים בסכמה."""
    with eng.connect() as c:
        cons = c.execute(text(
            "SELECT t.relname, k.conname, k.contype::text, "
            "CASE WHEN k.contype IN ('f', 'c') THEN pg_get_constraintdef(k.oid) ELSE '' END "
            "FROM pg_constraint k JOIN pg_class t ON t.oid = k.conrelid "
            "JOIN pg_namespace n ON n.oid = t.relnamespace WHERE n.nspname = :s"), {"s": schema}).all()
        idx = c.execute(text("SELECT tablename, indexname FROM pg_indexes WHERE schemaname = :s"),
                        {"s": schema}).all()
        seqs = c.execute(text("SELECT sequencename FROM pg_sequences WHERE schemaname = :s"),
                         {"s": schema}).all()
    out = {("constraint", r[0], r[1], r[2], r[3].replace(f"{schema}.", "")) for r in cons}
    out |= {("index", r[0], r[1]) for r in idx}
    out |= {("sequence", r[0]) for r in seqs}
    return out


def test_migrations_names_match_create_all(temp_schema):
    """ממצא 3: מיגרציה שנכתבת מול מסד הבדיקות (create_all) צריכה למצוא ב-production את אותם שמות
    של אילוצים, אינדקסים ורצפים, וגם את אותו ON DELETE."""
    temp_schema.alembic("upgrade", "head")
    mig = _catalog(temp_schema.admin, temp_schema.name)
    models = _catalog(temp_schema.admin, "public")
    assert sorted(mig - models) == [] and sorted(models - mig) == []
    # downgrade של מיגרציית השמות (f5c9a2e1d290) מחזיר את השמות הישנים, שה-downgrade של המיגרציות הקודמות מכיר
    temp_schema.alembic("downgrade", "f5c9a2e1d290-1")
    names = {r[2] for r in _catalog(temp_schema.admin, temp_schema.name) if r[0] == "constraint"}
    assert {"debts_pkey", "makeup_forms_event_id_fkey", "approval_decisions_pkey"} <= names
    temp_schema.alembic("upgrade", "head")
    assert _catalog(temp_schema.admin, temp_schema.name) == mig


# 5b8e2f41a106: לפני שינוי השם של history (9d4c7a20b006), כל הטבלאות הישנות קיימות. f1a201c0de01: רק calls ו-call_items
@pytest.mark.parametrize("rev", ["5b8e2f41a106", "f1a201c0de01"])
def test_reset_on_old_database(temp_schema, rev):
    """ממצא 2: בניית הטבלאות מחדש ב-seed.reset עוברת גם על מסד שנבנה בגרסה ישנה, עם שמות טבלאות ישנים."""
    temp_schema.alembic("upgrade", rev)
    seed.rebuild_tables(temp_schema.engine)
    tables = set(inspect(temp_schema.engine).get_table_names(schema=temp_schema.name))
    assert tables == set(Base.metadata.tables)


def _draft(client, h, db):
    subject_id = db.query(Subject).filter_by(name="לקויות למידה").one().id
    spec_id = db.query(Specialization).filter_by(name="חינוך מיוחד").one().id
    d = SchoolDays(db).next_school_day(today() + timedelta(days=150))
    body = {"type": "internal_exam", "title": "טיוטה עם טופס השלמה", "subject_id": subject_id,
            "group_type": "specialization", "group_id": spec_id, "date": d.isoformat(), "time": "09:00",
            "blocked_before": 0, "fixed": False, "confirm_load": True, "draft": True}
    r = client.post("/api/events", headers=h, json=body)
    assert r.json()["status"] == "draft", r.text
    return r.json()["event"]["id"]


def test_delete_draft_with_makeup_form(client, as_, db):
    """ממצא 1: טיוטה שהועלה לה טופס השלמה נמחקת, וגם הטופס נמחק (ולא שגיאת 500)."""
    h = as_("miriam")
    eid = _draft(client, h, db)
    up = client.post(f"/api/events/{eid}/makeup-form", headers=h,
                     files={"file": ("טופס.pdf", PDF, "application/pdf")})
    assert up.status_code == 200, up.text
    r = TestClient(app, raise_server_exceptions=False).delete(f"/api/events/{eid}", headers=h)
    assert r.status_code == 200, r.text
    db.expire_all()
    assert db.get(Event, eid) is None
    assert db.get(MakeupForm, eid) is None
