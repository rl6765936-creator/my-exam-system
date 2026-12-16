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
