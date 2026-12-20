"""FIX61 (#340): קבצים, טופס השלמה וערכת PDF (ממצאי סריקה 7; ממצא 2 טופל ב-FIX59)."""
import io
import os
from datetime import date, time as dtime
from types import SimpleNamespace

import pytest
from pypdf import PdfReader

from app.config import settings
from app.models import EXAM_TYPES, Event, EventStatus, History, User

STUDENT, COORD, KODESH, SEC, SUPER, MGMT = "talmida", "miriam", "bracha", "sara", "rivka", "leah"

PDF = b"%PDF-1.4\n%test\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF\n"


@pytest.fixture(autouse=True)
def _tmp_uploads(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "upload_dir", str(tmp_path))


def _user(db, username) -> User:
    return db.query(User).filter_by(username=username).one()


def _upload(client, headers, eid, name, data, path="files"):
    return client.post(f"/api/events/{eid}/{path}", headers=headers,
                       files={"file": (name, data, "application/octet-stream")})


def _link(client, headers, fid):
    return client.get(f"/api/files/{fid}/url", headers=headers)


def _own_draft(client, as_, db, days):
    """טיוטה פרטית (מועד לא סופי) שמרים יצרה בעצמה."""
    from tests.test_events_basic import MIRIAM_EXAM, _exam, _future_day
    body = _exam(db, *MIRIAM_EXAM, _future_day(db, days), draft=True)
    r = client.post("/api/events", headers=as_(COORD), json=body)
    assert r.status_code == 200, r.text
    eid = r.json()["event"]["id"]
    db.expire_all()
    assert db.get(Event, eid).status == EventStatus.draft
    return eid


# ---------------- 1. טופס השלמה של טיוטה פרטית דולף בקישור ההורדה ----------------

def test_makeup_form_of_private_draft_is_hidden_from_others(client, as_, db):
    """החלטה 985: קישור ההורדה של קובץ שמצורף רק לטיוטה פרטית של אחרת מחזיר 404. הטופס עצמו (GET makeup-form)
    כבר מחזיר 404, אבל can_download_file מחזירה True לכל טופס השלמה עוד לפני בדיקת הטיוטה."""
    eid = _own_draft(client, as_, db, 201)
    r = _upload(client, as_(COORD), eid, "טופס טיוטה.pdf", PDF, path="makeup-form")
    assert r.status_code == 200, r.text
    fid = r.json()["file"]["id"]
    assert client.get(f"/api/events/{eid}/makeup-form", headers=as_(KODESH)).status_code == 404
    for who in (KODESH, SUPER, MGMT):
        assert _link(client, as_(who), fid).status_code == 404, who


# ---------------- 2. קובץ יתום בדיסק כשהעלאת טופס נדחית אחרי השמירה ----------------

def test_rejected_makeup_form_leaves_no_file_on_disk(client, as_, db, tmp_path):
    """save_upload כותב לדיסק לפני ש-save_form בודק שהאירוע הוא מבחן. ה-400 מבטל את השורה במסד,
    והקובץ נשאר בתיקיית ההעלאות בלי שום רשומה."""
    e = db.query(Event).filter(Event.type.notin_(EXAM_TYPES), Event.status != EventStatus.draft).order_by(Event.id).first()
    if e is None:
        pytest.skip("אין בנתוני הדמו אירוע שאינו מבחן")
    before = set(os.listdir(tmp_path))
    r = _upload(client, as_(SEC), e.id, "טופס.pdf", PDF, path="makeup-form")
    assert r.status_code == 400, r.text
    assert set(os.listdir(tmp_path)) == before, "נשאר קובץ יתום בתיקיית ההעלאות"


# ---------------- 3. צירוף והסרה של קובץ באירוע שבוטל ----------------

def _cancelled_event(client, as_, db, days):
    from tests.test_events_basic import MIRIAM_EXAM, _exam, _future_day
    r = client.post("/api/events", headers=as_(COORD), json=_exam(db, *MIRIAM_EXAM, _future_day(db, days)))
    assert r.status_code == 200 and r.json()["status"] == "published", r.text
    eid = r.json()["event"]["id"]
    assert client.post(f"/api/events/{eid}/cancel", headers=as_(COORD), json={"reason": "בדיקה"}).status_code == 200
    return eid


def test_cannot_attach_file_to_cancelled_event(client, as_, db):
    """קבצים הם חלק מתיקון הפרטים (החלטה 529), ותיקון פרטים מותר רק באירוע שפורסם (fix_details: 400).
    באירוע שבוטל הצירוף עובר (200) ונרשם בהיסטוריה כ"צירוף קובץ" על אירוע סגור."""
    eid = _cancelled_event(client, as_, db, 207)
    assert client.patch(f"/api/events/{eid}/details", headers=as_(COORD), json={"description": "x"}).status_code == 400
    r = _upload(client, as_(COORD), eid, "אחרי ביטול.pdf", PDF)
    assert r.status_code in (400, 409), r.text


def test_cannot_remove_file_from_cancelled_event(client, as_, db, tmp_path):
    """גם הסרת קובץ מאירוע שבוטל נחסמת, ולא נרשמת בהיסטוריה. לפני הביטול הצירוף עובד כרגיל."""
    from tests.test_events_basic import MIRIAM_EXAM, _exam, _future_day
    r = client.post("/api/events", headers=as_(COORD), json=_exam(db, *MIRIAM_EXAM, _future_day(db, 209)))
    eid = r.json()["event"]["id"]
    up = _upload(client, as_(COORD), eid, "לפני ביטול.pdf", PDF)
    assert up.status_code == 200, up.text
    assert client.post(f"/api/events/{eid}/cancel", headers=as_(COORD), json={"reason": "בדיקה"}).status_code == 200
    n = db.query(History).filter_by(entity_type="event", entity_id=eid).count()
    r = client.delete(f"/api/events/{eid}/files/{up.json()['id']}", headers=as_(COORD))
    assert r.status_code == 400, r.text
    db.expire_all()
    assert db.query(History).filter_by(entity_type="event", entity_id=eid).count() == n


def test_makeup_form_of_published_exam_is_still_open_to_staff(client, as_, db):
    """בלי שינוי: טופס ההשלמה של מבחן שפורסם פתוח להורדה לכל הצוות (גם למי שלא מנהלת את המבחן)."""
    from tests.test_events_basic import MIRIAM_EXAM, _exam, _future_day
    r = client.post("/api/events", headers=as_(COORD), json=_exam(db, *MIRIAM_EXAM, _future_day(db, 211)))
    eid = r.json()["event"]["id"]
    up = _upload(client, as_(COORD), eid, "טופס.pdf", PDF, path="makeup-form")
    assert up.status_code == 200, up.text
    for who in (KODESH, SUPER, MGMT):
        assert _link(client, as_(who), up.json()["file"]["id"]).status_code == 200, who


def test_uncommitted_file_is_removed_from_storage(db, tmp_path):
    """מנגנון כללי: קובץ שנשמר באחסון בטרנזקציה שהתבטלה (rollback, או close בלי commit) נמחק מהאחסון.
    קובץ שהגיע ל-commit נשאר."""
    from app.db import SessionLocal
    from app.services.files import store_bytes
    me = _user(db, COORD)
    store_bytes(db, PDF, ".pdf", "בוטל.pdf", me)
    assert len(os.listdir(tmp_path)) == 1
    db.rollback()
    assert os.listdir(tmp_path) == []
    with SessionLocal() as s:
        store_bytes(s, PDF, ".pdf", "נסגר.pdf", _user(s, COORD))
    assert os.listdir(tmp_path) == []
    with SessionLocal() as s:
        kept = store_bytes(s, PDF, ".pdf", "נשמר.pdf", _user(s, COORD))
        s.commit()
        assert os.listdir(tmp_path) == [kept.path]
        s.delete(kept)
        s.commit()
    assert os.listdir(tmp_path) == [kept.path]  # אחרי commit הקובץ לא נמחק מהאחסון (כמו בהחלטה 529)
    os.remove(os.path.join(tmp_path, kept.path))


# ---------------- 4. ערכת PDF: טופס DOCX (או טופס שחסר באחסון) נעלם בלי שום סימן ----------------

def _kit_inputs():
    st = SimpleNamespace(full_name="רחל כהן", national_id="000000018", last_name="כהן")
    ev = SimpleNamespace(id=1, title="מבחן בדיקה", teacher_name="המורה")
    mr = SimpleNamespace(debt=SimpleNamespace(student=st, event=ev, subject=None, teacher_name=None, event_id=1))
    slot = SimpleNamespace(date=date(2026, 12, 21), time=dtime(9, 0))
    return slot, [mr]


def _pages(data: bytes) -> int:
    return len(PdfReader(io.BytesIO(data)).pages)


def test_kit_with_docx_form_says_the_form_is_missing():
    """build_kit מצרף רק טפסי PDF. טופס Word (מותר בהעלאה, FORM_EXTENSIONS) מדולג בשקט, וגם הודעת
    "לא הועלו טפסים" לא מופיעה – הערכה נראית שלמה אבל חסר בה הטופס. צפוי: לפחות עמוד שמציין שהטופס לא צורף."""
    from app.services.kit import build_kit
    from app.services.files import MIME
    slot, exs = _kit_inputs()
    no_forms = build_kit(slot, exs, {})
    docx = SimpleNamespace(file=SimpleNamespace(mime=MIME[".docx"], name="טופס.docx", path="x.docx"))
    with_docx = build_kit(slot, exs, {1: docx})
    assert _pages(with_docx) >= _pages(no_forms), "הטופס לא צורף, ואין בערכה שום ציון לכך"


def test_kit_with_form_missing_from_storage_says_so():
    """אותו דבר כשקובץ ה-PDF של הטופס לא נמצא באחסון (OSError, למשל אחרי אתחול ב-Render, החלטה 19)."""
    from app.services.kit import build_kit
    slot, exs = _kit_inputs()
    no_forms = build_kit(slot, exs, {})
    gone = SimpleNamespace(file=SimpleNamespace(mime="application/pdf", name="טופס.pdf",
                                                path="0" * 32 + ".pdf"))
    assert _pages(build_kit(slot, exs, {1: gone})) >= _pages(no_forms)


def test_kit_lists_the_forms_that_were_not_attached(tmp_path):
    """העמוד "טפסים שלא צורפו לערכה" מופיע רק כשיש טופס כזה. טופס PDF תקין מצורף כרגיל, בלי העמוד."""
    from pypdf import PdfWriter
    from app.services.kit import build_kit
    slot, exs = _kit_inputs()
    buf = io.BytesIO()
    w = PdfWriter()
    w.add_blank_page(width=200, height=200)
    w.write(buf)
    (tmp_path / ("1" * 32 + ".pdf")).write_bytes(buf.getvalue())
    good = SimpleNamespace(file=SimpleNamespace(mime="application/pdf", name="טופס.pdf", path="1" * 32 + ".pdf"))
    base = _pages(build_kit(slot, exs, {}))
    assert _pages(build_kit(slot, exs, {1: good})) == base  # עמוד "לא הועלו טפסים" מוחלף בטופס עצמו
    (tmp_path / ("2" * 32 + ".pdf")).write_bytes(PDF)  # PDF פגום, בלי עמודים
    bad = SimpleNamespace(file=SimpleNamespace(mime="application/pdf", name="פגום.pdf", path="2" * 32 + ".pdf"))
    assert _pages(build_kit(slot, exs, {1: bad})) == base
