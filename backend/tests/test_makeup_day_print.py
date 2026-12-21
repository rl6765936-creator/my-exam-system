"""הדפסה ליום ההשלמה (U8, #447): רשימת נוכחות לכל כיתה, שלט לדלת ומדבקות שמות 3×8, בקובץ PDF אחד.

ההפקה ברקע (`pdf.day_print`), כמו ערכת ההשלמה. מזכירה, תפקיד-על ומרכזת (רק הנבחנות במבחנים שלה). החלטה 1647.
שם הקובץ מתחיל ב-test_makeup_day כמו בדיקות הערכה: `_ready` משנה את מצב בקשות הדמו, ולכן הקובץ רץ אחרי
test_e2e_scan9, שמניחה את המצב המקורי שלהן.
"""
import io
from datetime import date, time
from types import SimpleNamespace

import pytest
from pypdf import PdfReader

from app.models import JobRun, Setting
from app.services import app_settings, jobs
from app.services.kit import NO_CLASS, PRESENCE_BOX, by_class, build_day_print, exam_label
from app.services.pdf import LABEL_COLS, LABEL_ROWS, labels_pdf
from tests.test_makeup_day import _download, _ready
from tests.test_makeup_sessions import COORD, KODESH, MGMT, SEC, STUDENT, SUPER, _user


def _print(client, as_, who, s, parts=None):
    body = {} if parts is None else {"parts": parts}
    r = client.post(f"/api/makeup-sessions/{s.id}/day-print", headers=as_(who), json=body)
    if r.status_code != 200:
        return r, None
    jobs.run_queued()
    return r, client.get(f"/api/makeup-sessions/{s.id}/day-print", headers=as_(who))


def _text(pdf: bytes) -> str:
    return "\n".join(p.extract_text() for p in PdfReader(io.BytesIO(pdf)).pages)


def _pages(pdf: bytes) -> int:
    return len(PdfReader(io.BytesIO(pdf)).pages)


@pytest.fixture
def institution(db):
    """שם מוסד בהגדרות לזמן הבדיקה, ובסוף חזרה לערך הקודם."""
    row = db.get(Setting, "institution.name")
    old = row.value if row is not None else ""
    app_settings.set_value(db, "institution.name", "סמינר לדוגמה", _user(db, SUPER))
    db.commit()
    yield "סמינר לדוגמה"
    app_settings.set_value(db, "institution.name", old, _user(db, SUPER))
    db.commit()


# ---------------- ההפקה דרך ה-API ----------------

def test_day_print_has_the_three_parts_by_default(client, as_, db, institution):
    s, (a, b) = _ready(db, 2)
    posted, got = _print(client, as_, SEC, s)
    assert posted.json()["status"] == "queued"  # ההפקה לא חוסמת את הבקשה
    out = got.json()
    assert out["status"] == "ok" and out["examinees"] == 2 and out["parts"] == ["attendance", "signs", "labels"]
    assert out["file"]["name"].endswith(".pdf")
    pdf = _download(client, as_, SEC, out["file"]["id"])
    text = _text(pdf)
    assert "רשימת נוכחות" in text and "חתימה" in text and "נכחה" in text  # חלק 1
    assert "מבחני השלמה" in text  # חלק 2: שלט לדלת
    assert institution in text  # שם המוסד מההגדרות בכותרת
    assert "14:30" in text  # השעה בשלט
    for m in (a, b):
        assert m.debt.student.national_id in text  # ברשימה ובמדבקה
    classes = {m.debt.student.home_class_id for m in (a, b)}
    # עמוד נוכחות ועמוד שלט לכל כיתה, ועוד דף מדבקות אחד
    assert _pages(pdf) == 2 * len(classes) + 1
    run = db.query(JobRun).filter(JobRun.name == "pdf.day_print").order_by(JobRun.id.desc()).first()
    assert run.status == "ok" and run.payload["slot_id"] == s.id


def test_day_print_only_what_was_chosen(client, as_, db):
    s, (a,) = _ready(db)
    _, got = _print(client, as_, SEC, s, ["labels"])
    assert got.json()["parts"] == ["labels"]
    pdf = _download(client, as_, SEC, got.json()["file"]["id"])
    text = _text(pdf)
    assert "רשימת נוכחות" not in text and "מבחני השלמה" not in text
    assert a.debt.student.national_id in text and _pages(pdf) == 1


def test_day_print_parts_keep_a_fixed_order(client, as_, db):
    s, _ = _ready(db)
    _, got = _print(client, as_, SEC, s, ["labels", "attendance"])
    assert got.json()["parts"] == ["attendance", "labels"]


def test_day_print_needs_at_least_one_part(client, as_, db):
    s, _ = _ready(db)
    r = client.post(f"/api/makeup-sessions/{s.id}/day-print", headers=as_(SEC), json={"parts": []})
    assert r.status_code == 400
    r = client.post(f"/api/makeup-sessions/{s.id}/day-print", headers=as_(SEC), json={"parts": ["poster"]})
    assert r.status_code == 422


def test_day_print_twice_does_not_queue_twice(client, as_, db):
    s, _ = _ready(db)
    client.post(f"/api/makeup-sessions/{s.id}/day-print", headers=as_(SEC), json={})
    client.post(f"/api/makeup-sessions/{s.id}/day-print", headers=as_(SEC), json={})
    queued = [r for r in db.query(JobRun).filter(JobRun.name == "pdf.day_print", JobRun.status == "queued")
              if (r.payload or {}).get("slot_id") == s.id]
    assert len(queued) == 1
    jobs.run_queued()


def test_day_print_status_before_any_request(client, as_, db):
    s, _ = _ready(db)
    got = client.get(f"/api/makeup-sessions/{s.id}/day-print", headers=as_(SEC)).json()
    assert got == {"status": "none", "file": None, "parts": None}


def test_a_coordinator_prints_only_her_examinees(client, as_, db):
    s, _ = _ready(db)
    _, got = _print(client, as_, COORD, s)
    assert got.json()["examinees"] == 1
    _, got = _print(client, as_, KODESH, s)  # מרכזת קודש: לא המקצוע של המבחן
    assert got.json()["examinees"] == 0
    pdf = _download(client, as_, KODESH, got.json()["file"]["id"])
    assert "אין נבחנות משובצות" in _text(pdf)


@pytest.mark.parametrize("who,code", [(SEC, 200), (SUPER, 200), (MGMT, 200), (COORD, 200), (KODESH, 200),
                                      (STUDENT, 403)])
def test_day_print_permissions(client, as_, db, who, code):
    """מזכירה, תפקיד-על (גם לבדו) ומרכזות. תלמידה – 403."""
    s, _ = _ready(db)
    assert client.post(f"/api/makeup-sessions/{s.id}/day-print", headers=as_(who), json={}).status_code == code
    assert client.get(f"/api/makeup-sessions/{s.id}/day-print", headers=as_(who)).status_code == code
    jobs.run_queued()


def test_day_print_requires_login_and_a_session(client, as_, db):
    assert client.post("/api/makeup-sessions/1/day-print", json={}).status_code == 401
    assert client.get("/api/makeup-sessions/1/day-print").status_code == 401
    assert client.post("/api/makeup-sessions/999999/day-print", headers=as_(SEC), json={}).status_code == 404


def test_the_printed_file_is_downloadable_only_by_its_requester_or_the_secretaries(client, as_, db):
    s, _ = _ready(db)
    _, got = _print(client, as_, COORD, s)
    fid = got.json()["file"]["id"]
    assert client.get(f"/api/files/{fid}/url", headers=as_(COORD)).status_code == 200
    assert client.get(f"/api/files/{fid}/url", headers=as_(SEC)).status_code == 200
    assert client.get(f"/api/files/{fid}/url", headers=as_(KODESH)).status_code == 403
    assert client.get(f"/api/files/{fid}/url", headers=as_(STUDENT)).status_code == 403


# ---------------- הבנייה עצמה ----------------

def _mr(first, last, nid, klass, title="מבחן בדיקה", subject="חשבון"):
    student = SimpleNamespace(first_name=first, last_name=last, full_name=f"{first} {last}", national_id=nid,
                              home_class=SimpleNamespace(name=klass) if klass else None)
    return SimpleNamespace(debt=SimpleNamespace(student=student, event=SimpleNamespace(title=title),
                                                subject=SimpleNamespace(name=subject)))


SLOT = SimpleNamespace(date=date(2026, 12, 22), time=time(9, 0))


def test_groups_by_class_with_no_class_last_and_names_sorted():
    rows = [_mr("שרה", "לוי", "1", "ב"), _mr("רחל", "כהן", "2", None), _mr("לאה", "אברהם", "3", "ב"),
            _mr("מרים", "זילבר", "4", "א")]
    groups = by_class(rows)
    assert [g for g, _ in groups] == ["א", "ב", NO_CLASS]
    assert [m.debt.student.last_name for m in groups[1][1]] == ["אברהם", "לוי"]


def test_exam_label_adds_the_subject_only_when_missing():
    assert exam_label(_mr("א", "ב", "1", "א", title="מבחן אמצע", subject="חשבון")) == "חשבון – מבחן אמצע"
    assert exam_label(_mr("א", "ב", "1", "א", title="חשבון – מבחן אמצע", subject="חשבון")) == "חשבון – מבחן אמצע"


def test_attendance_rows_have_a_presence_box_and_a_signature_cell():
    pdf = build_day_print(SLOT, [_mr("שרה", "לוי", "123456789", "א")], ["attendance"], "סמינר")
    text = _text(pdf)
    assert "123456789" in text and "נכחה" in text and "סמינר" in text
    assert "☐" in PRESENCE_BOX


def test_hebrew_and_gregorian_dates_in_the_heading():
    text = _text(build_day_print(SLOT, [_mr("שרה", "לוי", "1", "א")], ["attendance"]))
    assert "22.12.26" in text  # הלועזי
    assert "טבת" in text or "כסלו" in text  # העברי


def test_one_sign_per_class():
    rows = [_mr("שרה", "לוי", "1", "א"), _mr("לאה", "כהן", "2", "ב"), _mr("רחל", "אבן", "3", "ב")]
    assert _pages(build_day_print(SLOT, rows, ["signs"])) == 2


def test_label_sheet_is_three_by_eight():
    assert (LABEL_COLS, LABEL_ROWS) == (3, 8)
    assert _pages(labels_pdf([["שם"]] * 24)) == 1
    assert _pages(labels_pdf([["שם"]] * 25)) == 2


def test_no_examinees_still_gives_a_page_that_says_so():
    text = _text(build_day_print(SLOT, [], ["signs", "labels"]))
    assert "אין נבחנות משובצות" in text


# ---------------- ההגדרה: שם המוסד ----------------

def test_institution_name_is_a_single_line_text_with_a_max_length():
    assert app_settings.validate("institution.name", "  סמינר   לדוגמה ") == "סמינר לדוגמה"
    assert app_settings.validate("institution.name", "") == ""
    with pytest.raises(app_settings.SettingError):
        app_settings.validate("institution.name", "א" * 121)
    with pytest.raises(app_settings.SettingError):
        app_settings.validate("institution.name", 5)
