"""בדיקת הקלט בייבוא (FIX40, #299): הקשר הייבוא, שורות בלי ת"ז, ושיוך שורת לוח מהתור למרכזת."""
import io
import uuid

from fastapi.testclient import TestClient
from openpyxl import Workbook

from app.main import app
from app.models import Event, HomeClass, Specialization, Student, User
from app.services import importer

C = TestClient(app, raise_server_exceptions=False)
QUIZ_HEAD = ["ת\"ז", "פריט", "תאריך", "מקצוע", "נכחה"]


def _xlsx(rows):
    wb = Workbook()
    ws = wb.active
    for r in rows:
        ws.append(r)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _post(h, kind, context, content):
    return C.post("/api/imports/preview", headers=h, data={"kind": kind, "context": context},
                  files={"file": ("f.xlsx", content)})


def _quiz_file(db):
    st = db.query(Student).first()
    return _xlsx([QUIZ_HEAD, [st.national_id, "x", "2026-12-01", "תכנות", "כן"]])


# ---------------- הקשר הייבוא (context) ----------------

def test_context_broken_json_is_400(as_, db):
    r = _post(as_("chana"), "quiz", "{not json", _quiz_file(db))
    assert r.status_code == 400, (r.status_code, r.text)
    assert "הקשר הייבוא" in r.json()["message_he"]


def test_context_not_object_is_400(as_, db):
    r = _post(as_("chana"), "quiz", "[]", _quiz_file(db))
    assert r.status_code == 400, (r.status_code, r.text)


def test_attendance_without_event_id_is_400(as_):
    r = _post(as_("sara"), "attendance", "{}", _xlsx([["ת\"ז", "שם", "נוכחות", "תוצאה"], ["1", "a", "נכחה", ""]]))
    assert r.status_code == 400, (r.status_code, r.text)


def test_attendance_non_numeric_event_id_is_400(as_):
    r = _post(as_("sara"), "attendance", '{"event_id": "abc"}',
              _xlsx([["ת\"ז", "שם", "נוכחות", "תוצאה"], ["1", "a", "נכחה", ""]]))
    assert r.status_code == 400, (r.status_code, r.text)


def test_makeup_results_without_slot_id_is_400(as_, db):
    st = db.query(Student).first()
    r = _post(as_("sara"), "makeup_results", "{}", _xlsx([["ת\"ז", "תוצאה"], [st.national_id, "עברה"]]))
    assert r.status_code == 400, (r.status_code, r.text)


# ---------------- שורות בלי ת"ז אינן "שורה כפולה" ----------------

def test_quiz_rows_missing_nid_not_marked_duplicate(as_):
    content = _xlsx([QUIZ_HEAD,
                     ["", "בוחן", "2026-12-01", "תכנות", "לא"],
                     ["", "בוחן", "2026-12-01", "תכנות", "לא"]])
    p = _post(as_("chana"), "quiz", "{}", content).json()
    assert len(p["duplicates"]) == 0, p["duplicates"]
    assert len(p["unknown"]) == 2, (p["ok"], p["errors"])


def test_quiz_same_nid_still_duplicate(as_, db):
    st = db.query(Student).first()
    content = _xlsx([QUIZ_HEAD,
                     [st.national_id, "בוחן", "2026-12-01", "תכנות", "כן"],
                     [st.national_id, "בוחן", "2026-12-01", "תכנות", "כן"]])
    p = _post(as_("chana"), "quiz", "{}", content).json()
    assert len(p["duplicates"]) == 1, p


def test_key_is_none_without_nid():
    row = {"ת\"ז": " ", "פריט": "בוחן", "תאריך": "2026-12-01", "מקצוע": "תכנות", "מבחן": ""}
    for kind in ("quiz", "viewing", "makeup_results"):
        assert importer.TEMPLATES[kind].key(row) is None, kind


# ---------------- לוח: שיוך שורה מהתור למרכזת ----------------

def _board_queue_row(as_, db, coordinators):
    sp = Specialization(name=f"התמחות-{uuid.uuid4().hex[:6]}")
    db.add(sp)
    db.flush()
    for u in [db.query(User).filter_by(username=name).one() for name in coordinators]:
        u.specializations.append(sp)
        db.flush()
    db.commit()
    h = as_("sara")
    title = f"פעילות {uuid.uuid4().hex[:6]}"
    content = _xlsx([["סוג", "שם או מקצוע", "קבוצה", "תאריך", "שעה"], ["פעילות", title, sp.name, "2027-01-12", "10:00"]])
    p = _post(h, "board", "{}", content).json()
    assert len(p["unknown"]) == 1, p
    assert C.post(f"/api/imports/{p['import_id']}/commit", headers=h).status_code == 200
    return h, p["unknown"][0]["id"], title


def test_board_resolve_with_responsible_coordinator_succeeds(as_, db):
    """שתי מרכזות להתמחות: השורה בתור, והמזכירה משייכת לאחת מהן."""
    h, rid, title = _board_queue_row(as_, db, ["chana", "miriam"])
    chana = db.query(User).filter_by(username="chana").one()
    r = C.patch(f"/api/import-rows/{rid}", headers=h, json={"target_id": chana.id})
    assert r.status_code == 200, (r.status_code, r.text)
    db.expire_all()
    assert db.query(Event).filter_by(title=title, owner_id=chana.id).count() == 1


def test_board_resolve_without_target_is_400(as_, db):
    h, rid, _ = _board_queue_row(as_, db, ["chana", "miriam"])
    r = C.patch(f"/api/import-rows/{rid}", headers=h, json={"target_id": None})
    assert r.status_code == 400, (r.status_code, r.text)


def test_board_resolve_non_coordinator_is_400(as_, db):
    h, rid, title = _board_queue_row(as_, db, [])
    talmida = db.query(User).filter_by(username="talmida").one()
    r = C.patch(f"/api/import-rows/{rid}", headers=h, json={"target_id": talmida.id})
    assert r.status_code == 400, (r.status_code, r.text)
    db.expire_all()
    assert db.query(Event).filter_by(title=title).count() == 0


# ---------------- לוח: תאריך DD/MM/YYYY וימים חסומים (כבר תוקנו; בדיקות שמירה) ----------------

def _board_row(db, **extra):
    hc = db.query(HomeClass).first()
    row = {"סוג": "מבחן פנימי", "שם או מקצוע": "הלכה", "קבוצה": hc.name, "תאריך": "2027-01-12", "שעה": "10:00"}
    return importer.TEMPLATES["board"].classify(db, {**row, **extra}, {})


def test_board_accepts_dd_mm_yyyy(db):
    status, data = _board_row(db, **{"סוג": "פעילות", "שם או מקצוע": "x", "תאריך": "12/01/2027"})
    assert status == "ok", (status, data)


def test_board_blocked_before_negative_rejected(db):
    assert _board_row(db, **{"ימים חסומים לפני": "-3"})[0] == "error"


def test_board_blocked_before_garbage_rejected(db):
    assert _board_row(db, **{"ימים חסומים לפני": "שלושה"})[0] == "error"
