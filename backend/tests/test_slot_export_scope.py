"""FIX38 (#297): האקסל וערכת ה-PDF של מועד השלמה משותף כוללים רק את הנבחנות שבתחום של המרכזת (BR-20),
בדיוק כמו מסך המועד. מזכירות מקבלות את כולן."""
import io

from openpyxl import load_workbook
from pypdf import PdfReader

from tests.test_makeup_day import _download, _kit
from tests.test_makeup_sessions import COORD, KODESH, SEC, _placed, _session, _subject_of


def _shared(db):
    """מועד משותף לשני מקצועות: נבחנת אחת בכל אחד."""
    mine, other = _subject_of(db, COORD), _subject_of(db, KODESH)
    s = _session(db, [mine, other])
    a, b = _placed(db, s, mine), _placed(db, s, other)
    db.commit()
    return s, a, b


def _xlsx_nids(client, as_, who, s) -> set[str]:
    r = client.get(f"/api/makeup-sessions/{s.id}/examinees.xlsx", headers=as_(who))
    assert r.status_code == 200
    ws = load_workbook(io.BytesIO(r.content)).active
    return {str(row[1].value) for row in ws.iter_rows(min_row=2)}


def test_examinees_xlsx_has_only_coordinator_scope(client, as_, db):
    s, a, b = _shared(db)
    seen = {x["request_id"] for x in client.get(f"/api/makeup-sessions/{s.id}", headers=as_(COORD)).json()["examinees"]}
    assert a.id in seen and b.id not in seen
    nids = _xlsx_nids(client, as_, COORD, s)
    assert a.debt.student.national_id in nids
    assert b.debt.student.national_id not in nids


def test_examinees_xlsx_secretary_gets_all(client, as_, db):
    s, a, b = _shared(db)
    nids = _xlsx_nids(client, as_, SEC, s)
    assert {a.debt.student.national_id, b.debt.student.national_id} <= nids


def test_kit_pdf_has_only_coordinator_scope(client, as_, db):
    s, a, b = _shared(db)
    _, got = _kit(client, as_, COORD, s)
    body = got.json()
    text = "".join(p.extract_text() for p in PdfReader(io.BytesIO(_download(client, as_, COORD, body["file"]["id"]))).pages)
    assert b.debt.student.national_id not in text
    assert a.debt.student.national_id in text


def test_slot_exports_unknown_session_is_404(client, as_, db):
    assert client.get("/api/makeup-sessions/999999/examinees.xlsx", headers=as_(COORD)).status_code == 404
    assert client.post("/api/makeup-sessions/999999/kit", headers=as_(COORD)).status_code == 404
    assert client.get("/api/makeup-sessions/999999/kit", headers=as_(COORD)).status_code == 404
