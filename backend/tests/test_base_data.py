"""נתוני בסיס (משימה 002): ת"ז, שיוך בפועל, רשימות קבוצה, הרשאות ומיגרציה."""
import os
import subprocess
import sys
import uuid
from pathlib import Path

import pytest
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.exc import IntegrityError

from app.models import GroupType, HomeClass, Specialization, Student, StudentStatus
from app.services.groups import effective_groups, group_students
from app.services.util import normalize_national_id, valid_national_id, with_check_digit

BACKEND = Path(__file__).resolve().parents[1]


# ---------- ת"ז: ספרת ביקורת ----------

@pytest.mark.parametrize("nid", ["000000018", "123456782", "12345678" + "2", "18", "039337423"])
def test_valid_national_ids(nid):
    assert valid_national_id(nid)


@pytest.mark.parametrize("nid", ["123456789", "000000000", "", "12345678a", "1234567890", "039337424"])
def test_invalid_national_ids(nid):
    assert not valid_national_id(nid)


def test_normalize_and_check_digit_helpers():
    assert normalize_national_id(" 18 ") == "000000018"
    nid = with_check_digit("3000000")
    assert len(nid) == 9 and valid_national_id(nid)


def test_seed_students_have_valid_unique_ids(db):
    students = db.query(Student).all()
    assert len(students) >= 30
    ids = [s.national_id for s in students]
    assert len(set(ids)) == len(ids)
    assert all(valid_national_id(x) for x in ids)


def test_national_id_unique_in_db(db):
    existing = db.query(Student).first()
    db.add(Student(first_name="כפולה", last_name="בדיקה", national_id=existing.national_id))
    with pytest.raises(IntegrityError):
        db.flush()
    db.rollback()


# ---------- API: הוספת תלמידה ----------

def _body(nid, **kw):
    return {"first_name": "בדיקה", "last_name": "ת\"ז", "national_id": nid, **kw}


def test_create_student_rejects_bad_check_digit(client, as_):
    r = client.post("/api/students", headers=as_("sara"), json=_body("123456789"))
    assert r.status_code == 400
    assert "תעודת הזהות" in r.json()["detail"]


def test_create_student_rejects_duplicate_and_normalizes(client, as_, db):
    nid8 = with_check_digit("1" + str(uuid.uuid4().int)[:7]).lstrip("0")
    h = as_("sara")
    r = client.post("/api/students", headers=h, json=_body(nid8))
    assert r.status_code == 200, r.text
    sid = r.json()["id"]
    try:
        assert r.json()["national_id"] == normalize_national_id(nid8)
        dup = client.post("/api/students", headers=h, json=_body(normalize_national_id(nid8)))
        assert dup.status_code == 400
        # עריכה לת"ז לא תקינה נחסמת
        bad = client.put(f"/api/students/{sid}", headers=h, json=_body("123456789"))
        assert bad.status_code == 400
    finally:
        db.query(Student).filter_by(id=sid).delete()
        db.commit()


# ---------- השיוך בפועל ושאילתות קבוצה ----------

def test_effective_groups_home_class_and_all_specializations(db):
    st = next(s for s in db.query(Student).filter_by(status=StudentStatus.active)
              if s.home_class_id and len(s.specializations) >= 2)
    groups = effective_groups(st)
    assert ("home_class", st.home_class_id) in groups
    assert {g for g in groups if g[0] == "specialization"} == {("specialization", x.id) for x in st.specializations}
    assert len(groups) == 1 + len(st.specializations)


def test_effective_groups_without_home_class():
    st = Student(first_name="א", last_name="ב", national_id="000000018")
    st.specializations = []
    assert effective_groups(st) == []


def test_group_students_home_class_only_active_members(db):
    hc = db.query(HomeClass).first()
    members = group_students(db, GroupType.home_class, hc.id)
    expected = db.query(Student).filter_by(home_class_id=hc.id, status=StudentStatus.active).count()
    assert members and len(members) == expected
    assert all(s.home_class_id == hc.id and s.status == StudentStatus.active for s in members)


def test_group_students_specialization_excludes_graduates(db):
    grad = db.query(Student).filter_by(status=StudentStatus.graduate).first()
    spec = grad.specializations[0]
    members = group_students(db, GroupType.specialization, spec.id)
    assert members
    assert grad.id not in {s.id for s in members}
    assert all(spec.id in {x.id for x in s.specializations} for s in members)


# ---------- API לקריאה והרשאות ----------

def test_students_list_per_role(client, as_):
    r = client.get("/api/students", headers=as_("sara"))
    assert r.status_code == 200 and len(r.json()) >= 30
    assert "phone" in r.json()[0]  # מזכירה רואה פרטי קשר
    r = client.get("/api/students", headers=as_("miriam"))
    assert r.status_code == 200 and "phone" not in r.json()[0]
    assert client.get("/api/students", headers=as_("hanhala")).status_code == 200
    assert client.get("/api/students", headers=as_("talmida")).status_code == 403
    assert client.get("/api/students").status_code == 401


def test_group_with_students_api_per_role(client, as_, db):
    spec = db.query(Specialization).first()
    url = f"/api/groups/specialization/{spec.id}/students"
    r = client.get(url, headers=as_("miriam"))
    assert r.status_code == 200
    assert {s["id"] for s in r.json()} == {s.id for s in group_students(db, GroupType.specialization, spec.id)}
    hc = db.query(HomeClass).first()
    r = client.get(f"/api/groups/home_class/{hc.id}/students", headers=as_("sara"))
    assert r.status_code == 200 and all(s["home_class_id"] == hc.id for s in r.json())
    assert client.get(url, headers=as_("talmida")).status_code == 403


def test_only_secretary_creates_students(client, as_):
    body = _body(with_check_digit("7654321"))
    assert client.post("/api/students", headers=as_("miriam"), json=body).status_code == 403
    assert client.post("/api/students", headers=as_("hanhala"), json=body).status_code == 403
    assert client.post("/api/students", headers=as_("talmida"), json=body).status_code == 403


# ---------- מיגרציה קדימה ואחורה ----------

def test_migration_upgrade_and_downgrade():
    """מריצה את המיגרציות בסכמה זמנית באותו מסד בדיקות, כדי לא לפגוע בנתוני הדמו."""
    base_url = os.environ["DATABASE_URL"]
    schema = f"mig_{uuid.uuid4().hex[:8]}"
    eng = create_engine(base_url)
    with eng.begin() as c:
        c.execute(text(f'CREATE SCHEMA "{schema}"'))
    sep = "&" if "?" in base_url else "?"
    url = f"{base_url}{sep}options=-csearch_path%3D{schema}"
    env = {**os.environ, "DATABASE_URL": url}

    def alembic(*args):
        res = subprocess.run([sys.executable, "-m", "alembic", *args], cwd=BACKEND, env=env,
                             capture_output=True, text=True, check=False)
        assert res.returncode == 0, res.stderr

    try:
        alembic("upgrade", "head")
        insp = inspect(eng)
        tables = set(insp.get_table_names(schema=schema))
        assert {"students", "home_classes", "specializations", "student_specializations", "subjects"} <= tables
        uniq = [i for i in insp.get_indexes("students", schema=schema) if i["column_names"] == ["national_id"]]
        assert uniq and uniq[0]["unique"]
        alembic("downgrade", "base")
        assert set(inspect(eng).get_table_names(schema=schema)) <= {"alembic_version"}
    finally:
        with eng.begin() as c:
            c.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))
        eng.dispose()
