"""009: העלאה והורדה של קבצים – סוגים, גודל, קישור חתום לזמן קצר, והרשאות לכל תפקיד."""
import io
import time
import zipfile
from urllib.parse import parse_qs, urlparse

import pytest
from openpyxl import Workbook

from app.config import settings
from app.models import EXAM_TYPES, Event, EventStatus, History, MakeupForm, StoredFile, User
from app.security import can_manage_event, full_event_view
from app.services import files

STUDENT, COORD, KODESH, SEC, SUPER, MGMT = "talmida", "miriam", "bracha", "sara", "rivka", "leah"
ALL = (STUDENT, COORD, KODESH, SEC, SUPER, MGMT)

PDF = b"%PDF-1.4\n%test\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF\n"
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32
JPG = b"\xff\xd8\xff\xe0" + b"\x00" * 32


def _docx() -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("[Content_Types].xml", "<Types/>")
        z.writestr("word/document.xml", "<w:document/>")
    return buf.getvalue()


def _xlsx() -> bytes:
    buf = io.BytesIO()
    Workbook().save(buf)
    return buf.getvalue()


@pytest.fixture(autouse=True)
def _tmp_uploads(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "upload_dir", str(tmp_path))


def _user(db, username) -> User:
    return db.query(User).filter_by(username=username).one()


@pytest.fixture()
def coord_event(db) -> Event:
    """אירוע ש-COORD מנהלת ו-KODESH לא רואה במלואו."""
    coord, kodesh = _user(db, COORD), _user(db, KODESH)
    for e in db.query(Event).filter(Event.status != EventStatus.cancelled).order_by(Event.id):
        if can_manage_event(db, coord, e) and not full_event_view(db, kodesh, e):
            return e
    pytest.skip("אין בנתוני הדמו אירוע מתאים")


def _upload(client, headers, eid, name, data, path="files"):
    return client.post(f"/api/events/{eid}/{path}", headers=headers, files={"file": (name, data, "application/octet-stream")})


# ---------------- העלאה ----------------

def test_defaults_from_tech_spec():
    assert settings.max_upload_mb == 20
    assert set(settings.upload_extensions) >= {".pdf", ".docx", ".xlsx", ".png", ".jpg"}
    assert ".doc" not in settings.upload_extensions and ".exe" not in settings.upload_extensions
    assert 0 < settings.signed_url_seconds <= 900


@pytest.mark.parametrize("name,data,mime", [
    ("תכנית.pdf", PDF, "application/pdf"),
    ("מטלה.docx", _docx(), files.MIME[".docx"]),
    ("ציונים.xlsx", _xlsx(), files.MIME[".xlsx"]),
    ("צילום.PNG", PNG, "image/png"),
    ("צילום.jpeg", JPG, "image/jpeg"),
])
def test_allowed_types_are_saved_with_metadata(client, as_, db, coord_event, name, data, mime):
    r = _upload(client, as_(COORD), coord_event.id, name, data)
    assert r.status_code == 200, r.text
    f = db.get(StoredFile, r.json()["id"])
    assert (f.name, f.mime, f.size, f.uploaded_by_id) == (name, mime, len(data), _user(db, COORD).id)
    assert f.created_at is not None
    assert files.read_file(f) == data
    assert db.query(History).filter_by(entity_type="event", entity_id=coord_event.id, action="צירוף קובץ").count() >= 1


@pytest.mark.parametrize("name,data", [
    ("virus.exe", b"MZ\x90\x00"),
    ("ישן.doc", b"\xd0\xcf\x11\xe0" + b"\x00" * 16),
    ("בלי-סיומת", PDF),
    ("מזויף.pdf", b"MZ not a pdf"),
    ("מזויף.docx", PDF),
    ("מזויף.xlsx", _docx()),
    ("מזויף.png", JPG),
])
def test_rejected_types(client, as_, coord_event, name, data):
    r = _upload(client, as_(COORD), coord_event.id, name, data)
    assert r.status_code == 415, r.text
    assert r.json()["code"] == "unsupported_file_type"
    assert "PDF" in r.json()["message_he"]


def test_size_limit(client, as_, coord_event, monkeypatch):
    monkeypatch.setattr(settings, "max_upload_mb", 1)
    big = PDF + b"0" * (1024 * 1024)
    r = _upload(client, as_(COORD), coord_event.id, "גדול.pdf", big)
    assert r.status_code == 413 and r.json()["code"] == "file_too_large"
    exact = PDF + b"0" * (1024 * 1024 - len(PDF))
    assert _upload(client, as_(COORD), coord_event.id, "בדיוק.pdf", exact).status_code == 200


def test_empty_file_is_rejected(client, as_, coord_event):
    r = _upload(client, as_(COORD), coord_event.id, "ריק.pdf", b"")
    assert r.status_code == 400 and r.json()["code"] == "empty_file"


# מזכירות: 403, כי הן מנהלות רק אירוע שנוצר בשם מרכזת (can_manage_event), וזה אירוע שהמרכזת יצרה בעצמה
@pytest.mark.parametrize("who,expected", [(STUDENT, 403), (MGMT, 403), (KODESH, 403), (COORD, 200), (SEC, 403), (SUPER, 403)])
def test_upload_permissions(client, as_, coord_event, who, expected):
    assert _upload(client, as_(who), coord_event.id, "a.pdf", PDF).status_code == expected


def test_makeup_form_accepts_only_pdf_and_docx(client, as_, db):
    """טופס השלמה: PDF או Word בלבד, גם בשרת ולא רק ברכיב ההעלאה."""
    exam = db.query(Event).filter(Event.type.in_(EXAM_TYPES)).order_by(Event.id).first()
    r = _upload(client, as_(SEC), exam.id, "טופס.png", PNG, path="makeup-form")
    assert r.status_code == 415 and r.json()["code"] == "unsupported_file_type"
    assert _upload(client, as_(SEC), exam.id, "טופס.pdf", PDF, path="makeup-form").status_code == 200


def test_upload_without_token_is_401(client, coord_event):
    assert _upload(client, {}, coord_event.id, "a.pdf", PDF).status_code == 401


# ---------------- הורדה בקישור חתום ----------------

def _link(client, headers, fid):
    return client.get(f"/api/files/{fid}/url", headers=headers)


def test_download_through_signed_link(client, as_, coord_event):
    fid = _upload(client, as_(COORD), coord_event.id, "דף עבודה.pdf", PDF).json()["id"]
    r = _link(client, as_(COORD), fid)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["name"] == "דף עבודה.pdf" and body["expires_in"] == settings.signed_url_seconds
    d = client.get(body["url"])  # בלי טוקן: החתימה היא ההרשאה
    assert d.status_code == 200 and d.content == PDF
    assert d.headers["content-type"] == "application/pdf"
    assert "attachment" in d.headers["content-disposition"]
    assert d.headers["x-content-type-options"] == "nosniff"


def test_tampered_or_expired_link_is_403(client, as_, coord_event, monkeypatch):
    fid = _upload(client, as_(COORD), coord_event.id, "a.pdf", PDF).json()["id"]
    url = _link(client, as_(COORD), fid).json()["url"]
    u = urlparse(url)
    q = {k: v[0] for k, v in parse_qs(u.query).items()}
    bad_sig = client.get(u.path, params={**q, "sig": "0" * 64})
    assert bad_sig.status_code == 403 and bad_sig.json()["code"] == "link_expired"
    longer = client.get(u.path, params={**q, "exp": int(q["exp"]) + 3600})
    assert longer.status_code == 403
    # אחרי שעבר הזמן הקישור לא עובד
    monkeypatch.setattr(time, "time", lambda: int(q["exp"]) + 1)
    assert client.get(url).status_code == 403


def test_signed_path_rejects_traversal(client):
    assert client.get("/api/files/signed/..%2F..%2Fetc%2Fpasswd", params={"exp": 9999999999, "sig": "x"}).status_code in (403, 404)


def test_link_for_missing_file_is_404(client, as_):
    assert _link(client, as_(SEC), 99999999).status_code == 404


def test_link_without_token_is_401(client):
    assert client.get("/api/files/1/url").status_code == 401


# מי מקבלת קישור לקובץ שמצורף לאירוע של המרכזת (כל השאר 403)
EVENT_FILE_ALLOWED = {COORD, SEC, SUPER, MGMT}


@pytest.mark.parametrize("who", ALL)
def test_event_file_link_matrix(client, as_, coord_event, who):
    fid = _upload(client, as_(COORD), coord_event.id, "a.pdf", PDF).json()["id"]
    r = _link(client, as_(who), fid)
    assert r.status_code == (200 if who in EVENT_FILE_ALLOWED else 403), f"{who}: {r.text[:200]}"


@pytest.mark.parametrize("who", ALL)
def test_makeup_form_link_matrix(client, as_, db, who):
    """טופס מבחן להשלמה: כל הצוות (כמו הצפייה בטופס), לא תלמידה."""
    sec = _user(db, SEC)
    exam = db.query(Event).filter(Event.type.in_(EXAM_TYPES)).order_by(Event.id).first()
    r = _upload(client, as_(SEC), exam.id, "טופס.pdf", PDF, path="makeup-form")
    assert r.status_code == 200, r.text
    fid = r.json()["file"]["id"]
    assert db.query(MakeupForm).filter_by(event_id=exam.id).one().uploaded_by_id == sec.id
    expected = 403 if who == STUDENT else 200
    assert _link(client, as_(who), fid).status_code == expected


# ---------------- המתאם ----------------

def test_local_storage_adapter(tmp_path):
    s = files.LocalStorage(str(tmp_path))
    key = s.put(b"abc", ".pdf")
    assert files.KEY_RE.match(key) and s.get(key) == b"abc"
    u = urlparse(s.get_signed_url(key, 60))
    q = {k: v[0] for k, v in parse_qs(u.query).items()}
    assert u.path == files.SIGNED_PATH + key
    assert files.verify_signature(key, int(q["exp"]), q["sig"])
    assert not files.verify_signature("0" * 32 + ".pdf", int(q["exp"]), q["sig"])
    assert not files.verify_signature(key, int(time.time()) - 1, files._sign(key, int(time.time()) - 1))


# ---------------- FIX24 (#265): קובץ של טיוטה פרטית של אחרת – 404 (החלטה 985) ----------------

def test_file_of_another_users_private_draft_is_404_even_for_secretary_and_super(client, as_, db):
    from tests.test_events_basic import MIRIAM_EXAM, _exam, _future_day
    body = _exam(db, *MIRIAM_EXAM, _future_day(db, 196), draft=True, on_behalf_of=_user(db, COORD).id)
    eid = client.post("/api/events", headers=as_(SEC), json=body).json()["event"]["id"]  # sara מקלידה בשם מרים
    fid = _upload(client, as_(COORD), eid, "טיוטה.pdf", PDF).json()["id"]
    # בעלת האירוע ומי שהקלידה אותו: כרגיל
    assert _link(client, as_(COORD), fid).status_code == 200
    assert _link(client, as_(SEC), fid).status_code == 200
    # מזכירה ותפקיד-על (rivka), תפקיד-על (leah) ומרכזת אחרת: כאילו הקובץ לא קיים
    for who in (SUPER, MGMT, KODESH):
        assert _link(client, as_(who), fid).status_code == 404, who
    assert _link(client, as_(STUDENT), fid).status_code == 403  # תלמידה: התפקיד לא מתאים, כמו קודם
    # אחרי הפרסום הטיוטה כבר לא פרטית, והקובץ חוזר לכללים הרגילים
    assert client.post(f"/api/events/{eid}/publish", headers=as_(COORD), json={}).status_code == 200
    db.expire_all()
    assert db.get(Event, eid).status != EventStatus.draft
    assert _link(client, as_(SUPER), fid).status_code == 200
    assert _link(client, as_(MGMT), fid).status_code == 200
