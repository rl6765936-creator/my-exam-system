import io
import json

from openpyxl import Workbook

from app.models import Event, EventType, Student


def _xlsx(rows):
    wb = Workbook()
    ws = wb.active
    for r in rows:
        ws.append(r)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def test_quiz_import_preview_commit_and_duplicate_warning(client, as_, db):
    st = db.query(Student).first()
    content = _xlsx([["ת\"ז", "פריט", "תאריך", "מקצוע", "נכחה"],
                     [st.national_id, "בוחן 9", "2026-12-01", "תכנות", "כן"],
                     [st.national_id, "בוחן 9", "2026-12-01", "תכנות", "כן"],
                     ["000000018", "בוחן 9", "2026-12-01", "תכנות", "לא"]])
    h = as_("chana")
    r = client.post("/api/imports/preview", headers=h, data={"kind": "quiz", "context": "{}"},
                    files={"file": ("q.xlsx", content)})
    assert r.status_code == 200, r.text
    p = r.json()
    assert len(p["ok"]) == 1 and len(p["duplicates"]) == 1 and len(p["unknown"]) + len(p["errors"]) == 1
    assert client.post(f"/api/imports/{p['import_id']}/commit", headers=h).status_code == 200
    r = client.post("/api/imports/preview", headers=h, data={"kind": "quiz", "context": json.dumps({})},
                    files={"file": ("q.xlsx", content)})
    assert r.json()["already_imported"] is True


def test_attendance_template_downloads(client, as_, db):
    e = db.query(Event).filter(Event.type == EventType.internal_exam, Event.owner.has(username="miriam")).first()
    r = client.get(f"/api/events/{e.id}/attendance/template.xlsx", headers=as_("miriam"))
    assert r.status_code == 200
    assert r.content[:2] == b"PK"


# ---------------- משימה 010: רכיב הייבוא, שלב 1 (העלאה ותצוגה מקדימה) ----------------

import os  # noqa: E402

import pytest  # noqa: E402

from app.models import ImportJob, ImportRow  # noqa: E402
from app.services import importer  # noqa: E402

FIX = os.path.join(os.path.dirname(__file__), "fixtures")


def _fixture(name):
    with open(os.path.join(FIX, name), "rb") as f:
        return f.read()


def _preview(client, h, name, content=None, kind="students"):
    return client.post("/api/imports/preview", headers=h, data={"kind": kind, "context": "{}"},
                       files={"file": (name, content if content is not None else _fixture(name))})


def test_students_preview_three_groups(client, as_, db):
    r = _preview(client, as_("sara"), "students_mixed.xlsx")
    assert r.status_code == 200, r.text
    p = r.json()
    assert p["can_commit"] is False
    assert [x["line"] for x in p["ok"]] == [2, 3]
    assert {x["data"]["student_id"] for x in p["ok"]} == {
        db.query(Student).filter(Student.national_id == n).one().id for n in ("300000007", "300079191")}


def test_unknown_national_id_goes_to_unmatched(client, as_):
    p = _preview(client, as_("sara"), "students_mixed.xlsx").json()
    assert [(x["line"], x["row"]["ת\"ז"], x["reason"]) for x in p["unknown"]] == [(4, "999999998", "ת\"ז לא קיימת במערכת")]
    # שורה בלי ת"ז היא שגיאה, לא "לא זוהתה" ולא כפולה
    assert [x["line"] for x in p["errors"]] == [8]


def test_duplicate_rows_including_leading_zero(client, as_):
    p = _preview(client, as_("sara"), "students_mixed.xlsx").json()
    # 300000007 מופיעה פעמיים; 0300079191 היא אותה ת"ז כמו 300079191
    assert [x["line"] for x in p["duplicates"]] == [5, 6]
    assert all(x["reason"] == "שורה כפולה" for x in p["duplicates"])


def test_identification_by_national_id_not_name(db):
    st = db.query(Student).filter(Student.national_id == "300000007").one()
    t = importer.TEMPLATES["students"]
    assert t.classify(db, {"ת\"ז": "300000007", "שם": "שם אחר לגמרי"}, {})[0] == "ok"
    assert t.classify(db, {"ת\"ז": "999999998", "שם": st.full_name}, {})[0] == "unknown"
    assert importer.normalize_nid(" 012345678 ") == importer.normalize_nid("12345678")


def test_preview_writes_nothing(client, as_, db):
    students, rows = db.query(Student).count(), db.query(ImportRow).count()
    p = _preview(client, as_("sara"), "students_mixed.xlsx").json()
    db.expire_all()
    assert db.query(Student).count() == students and db.query(ImportRow).count() == rows
    job = db.get(ImportJob, p["import_id"])
    assert job.status.value == "preview" and job.kind == "students"


def test_sample_template_cannot_be_committed(client, as_):
    h = as_("sara")
    p = _preview(client, h, "students_ok.xlsx").json()
    assert len(p["ok"]) == 2 and not p["unknown"] and not p["duplicates"] and not p["errors"]
    r = client.post(f"/api/imports/{p['import_id']}/commit", headers=h)
    assert r.status_code == 400


def test_missing_column_rejected(client, as_):
    r = _preview(client, as_("sara"), "students_missing_column.xlsx")
    assert r.status_code == 400 and r.json()["message_he"] == "חסרות עמודות בקובץ: ת\"ז"


@pytest.mark.parametrize("name,content,status", [
    ("list.csv", b"a,b\n1,2\n", 415),          # רק xlsx
    ("list.xlsx", b"not really excel", 415),   # התוכן לא תואם לסיומת
    ("list.xlsx", b"", 400),                   # קובץ ריק
])
def test_upload_checks(client, as_, name, content, status):
    r = _preview(client, as_("sara"), name, content)
    assert r.status_code == status, r.text


def test_upload_size_limit(client, as_, monkeypatch):
    from app.config import settings
    monkeypatch.setattr(settings, "max_upload_mb", 0)
    r = _preview(client, as_("sara"), "students_ok.xlsx")
    assert r.status_code == 413


# תפקיד -> מורשית לתצוגה מקדימה של רשימת תלמידות (מזכירות ומזכירת-על בלבד)
@pytest.mark.parametrize("who,status", [("talmida", 403), ("miriam", 403), ("bracha", 403), ("hanhala", 403),
                                        ("sara", 200), ("rivka", 200)])
def test_students_preview_permissions(client, as_, who, status):
    assert _preview(client, as_(who), "students_ok.xlsx").status_code == status


def test_preview_requires_login(client):
    r = client.post("/api/imports/preview", data={"kind": "students", "context": "{}"},
                    files={"file": ("students_ok.xlsx", _fixture("students_ok.xlsx"))})
    assert r.status_code == 401


def test_commit_only_by_uploader(client, as_):
    p = _preview(client, as_("chana"), "q.xlsx", _xlsx([["ת\"ז", "פריט", "תאריך", "מקצוע", "נכחה"]]), kind="quiz").json()
    assert client.post(f"/api/imports/{p['import_id']}/commit", headers=as_("miriam")).status_code == 403
