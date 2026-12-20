| 1141 || 1140 |"""בדיקת הקלט בייבוא (FIX40, #299): הקשר הייבוא, שורות בלי ת"ז, ושיוך שורת לוח מהתור למרכזת."""
| 1141 || 1140 |import io
| 1141 || 1140 |import uuid
| 1141 || 1140 |
| 1141 || 1140 |from fastapi.testclient import TestClient
| 1141 || 1140 |from openpyxl import Workbook
| 1141 || 1140 |
| 1141 || 1140 |from app.main import app
| 1141 || 1140 |from app.models import Event, HomeClass, Specialization, Student, User
| 1141 || 1140 |from app.services import importer
| 1141 || 1140 |
| 1141 || 1140 |C = TestClient(app, raise_server_exceptions=False)
| 1141 || 1140 |QUIZ_HEAD = ["ת\"ז", "פריט", "תאריך", "מקצוע", "נכחה"]
| 1141 || 1140 |
| 1141 || 1140 |
| 1141 || 1140 |def _xlsx(rows):
| 1141 || 1140 |    wb = Workbook()
| 1141 || 1140 |    ws = wb.active
| 1141 || 1140 |    for r in rows:
| 1141 || 1140 |        ws.append(r)
| 1141 || 1140 |    buf = io.BytesIO()
| 1141 || 1140 |    wb.save(buf)
| 1141 || 1140 |    return buf.getvalue()
| 1141 || 1140 |
| 1141 || 1140 |
| 1141 || 1140 |def _post(h, kind, context, content):
| 1141 || 1140 |    return C.post("/api/imports/preview", headers=h, data={"kind": kind, "context": context},
| 1141 || 1140 |                  files={"file": ("f.xlsx", content)})
| 1141 || 1140 |
| 1141 || 1140 |
| 1141 || 1140 |def _quiz_file(db):
| 1141 || 1140 |    st = db.query(Student).first()
| 1141 || 1140 |    return _xlsx([QUIZ_HEAD, [st.national_id, "x", "2026-12-01", "תכנות", "כן"]])
| 1141 || 1140 |
| 1141 || 1140 |
| 1141 || 1140 |# ---------------- הקשר הייבוא (context) ----------------
| 1141 || 1140 |
| 1141 || 1140 |def test_context_broken_json_is_400(as_, db):
| 1141 || 1140 |    r = _post(as_("chana"), "quiz", "{not json", _quiz_file(db))
| 1141 || 1140 |    assert r.status_code == 400, (r.status_code, r.text)
| 1141 || 1140 |    assert "הקשר הייבוא" in r.json()["message_he"]
| 1141 || 1140 |
| 1141 || 1140 |
| 1141 || 1140 |def test_context_not_object_is_400(as_, db):
| 1141 || 1140 |    r = _post(as_("chana"), "quiz", "[]", _quiz_file(db))
| 1141 || 1140 |    assert r.status_code == 400, (r.status_code, r.text)
| 1141 || 1140 |
| 1141 || 1140 |
| 1141 || 1140 |def test_attendance_without_event_id_is_400(as_):
| 1141 || 1140 |    r = _post(as_("sara"), "attendance", "{}", _xlsx([["ת\"ז", "שם", "נוכחות", "תוצאה"], ["1", "a", "נכחה", ""]]))
| 1141 || 1140 |    assert r.status_code == 400, (r.status_code, r.text)
| 1141 || 1140 |
| 1141 || 1140 |
| 1141 || 1140 |def test_attendance_non_numeric_event_id_is_400(as_):
| 1141 || 1140 |    r = _post(as_("sara"), "attendance", '{"event_id": "abc"}',
| 1141 || 1140 |              _xlsx([["ת\"ז", "שם", "נוכחות", "תוצאה"], ["1", "a", "נכחה", ""]]))
| 1141 || 1140 |    assert r.status_code == 400, (r.status_code, r.text)
| 1141 || 1140 |
| 1141 || 1140 |
| 1141 || 1140 |def test_makeup_results_without_slot_id_is_400(as_, db):
| 1141 || 1140 |    st = db.query(Student).first()
| 1141 || 1140 |    r = _post(as_("sara"), "makeup_results", "{}", _xlsx([["ת\"ז", "תוצאה"], [st.national_id, "עברה"]]))
| 1141 || 1140 |    assert r.status_code == 400, (r.status_code, r.text)
| 1141 || 1140 |
| 1141 || 1140 |
| 1141 || 1140 |# ---------------- שורות בלי ת"ז אינן "שורה כפולה" ----------------
| 1141 || 1140 |
| 1141 || 1140 |def test_quiz_rows_missing_nid_not_marked_duplicate(as_):
| 1141 || 1140 |    content = _xlsx([QUIZ_HEAD,
| 1141 || 1140 |                     ["", "בוחן", "2026-12-01", "תכנות", "לא"],
| 1141 || 1140 |                     ["", "בוחן", "2026-12-01", "תכנות", "לא"]])
| 1141 || 1140 |    p = _post(as_("chana"), "quiz", "{}", content).json()
| 1141 || 1140 |    assert len(p["duplicates"]) == 0, p["duplicates"]
| 1141 || 1140 |    assert len(p["unknown"]) == 2, (p["ok"], p["errors"])
| 1141 || 1140 |
| 1141 || 1140 |
| 1141 || 1140 |def test_quiz_same_nid_still_duplicate(as_, db):
| 1141 || 1140 |    st = db.query(Student).first()
| 1141 || 1140 |    content = _xlsx([QUIZ_HEAD,
| 1141 || 1140 |                     [st.national_id, "בוחן", "2026-12-01", "תכנות", "כן"],
| 1141 || 1140 |                     [st.national_id, "בוחן", "2026-12-01", "תכנות", "כן"]])
| 1141 || 1140 |    p = _post(as_("chana"), "quiz", "{}", content).json()
| 1141 || 1140 |    assert len(p["duplicates"]) == 1, p
| 1141 || 1140 |
| 1141 || 1140 |
| 1141 || 1140 |def test_key_is_none_without_nid():
| 1141 || 1140 |    row = {"ת\"ז": " ", "פריט": "בוחן", "תאריך": "2026-12-01", "מקצוע": "תכנות", "מבחן": ""}
| 1141 || 1140 |    for kind in ("quiz", "viewing", "makeup_results"):
| 1141 || 1140 |        assert importer.TEMPLATES[kind].key(row) is None, kind
| 1141 || 1140 |
| 1141 || 1140 |
| 1141 || 1140 |# ---------------- לוח: שיוך שורה מהתור למרכזת ----------------
| 1141 || 1140 |
| 1141 || 1140 |def _board_queue_row(as_, db, coordinators):
| 1141 || 1140 |    sp = Specialization(name=f"התמחות-{uuid.uuid4().hex[:6]}")
| 1141 || 1140 |    db.add(sp)
| 1141 || 1140 |    db.flush()
| 1141 || 1140 |    for u in [db.query(User).filter_by(username=name).one() for name in coordinators]:
| 1141 || 1140 |        u.specializations.append(sp)
| 1141 || 1140 |        db.flush()
| 1141 || 1140 |    db.commit()
| 1141 || 1140 |    h = as_("sara")
| 1141 || 1140 |    title = f"פעילות {uuid.uuid4().hex[:6]}"
| 1141 || 1140 |    content = _xlsx([["סוג", "שם או מקצוע", "קבוצה", "תאריך", "שעה"], ["פעילות", title, sp.name, "2027-01-12", "10:00"]])
| 1141 || 1140 |    p = _post(h, "board", "{}", content).json()
| 1141 || 1140 |    assert len(p["unknown"]) == 1, p
| 1141 || 1140 |    assert C.post(f"/api/imports/{p['import_id']}/commit", headers=h).status_code == 200
| 1141 || 1140 |    return h, p["unknown"][0]["id"], title
| 1141 || 1140 |
| 1141 || 1140 |
| 1141 || 1140 |def test_board_resolve_with_responsible_coordinator_succeeds(as_, db):
| 1141 || 1140 |    """שתי מרכזות להתמחות: השורה בתור, והמזכירה משייכת לאחת מהן."""
| 1141 || 1140 |    h, rid, title = _board_queue_row(as_, db, ["chana", "miriam"])
| 1141 || 1140 |    chana = db.query(User).filter_by(username="chana").one()
| 1141 || 1140 |    r = C.patch(f"/api/import-rows/{rid}", headers=h, json={"target_id": chana.id})
| 1141 || 1140 |    assert r.status_code == 200, (r.status_code, r.text)
| 1141 || 1140 |    db.expire_all()
| 1141 || 1140 |    assert db.query(Event).filter_by(title=title, owner_id=chana.id).count() == 1
| 1141 || 1140 |
| 1141 || 1140 |
| 1141 || 1140 |def test_board_resolve_without_target_is_400(as_, db):
| 1141 || 1140 |    h, rid, _ = _board_queue_row(as_, db, ["chana", "miriam"])
| 1141 || 1140 |    r = C.patch(f"/api/import-rows/{rid}", headers=h, json={"target_id": None})
| 1141 || 1140 |    assert r.status_code == 400, (r.status_code, r.text)
| 1141 || 1140 |
| 1141 || 1140 |
| 1141 || 1140 |def test_board_resolve_non_coordinator_is_400(as_, db):
| 1141 || 1140 |    h, rid, title = _board_queue_row(as_, db, [])
| 1141 || 1140 |    talmida = db.query(User).filter_by(username="talmida").one()
| 1141 || 1140 |    r = C.patch(f"/api/import-rows/{rid}", headers=h, json={"target_id": talmida.id})
| 1141 || 1140 |    assert r.status_code == 400, (r.status_code, r.text)
| 1141 || 1140 |    db.expire_all()
| 1141 || 1140 |    assert db.query(Event).filter_by(title=title).count() == 0
| 1141 || 1140 |
| 1141 || 1140 |
| 1141 || 1140 |# ---------------- לוח: תאריך DD/MM/YYYY וימים חסומים (כבר תוקנו; בדיקות שמירה) ----------------
| 1141 || 1140 |
| 1141 || 1140 |def _board_row(db, **extra):
| 1141 || 1140 |    hc = db.query(HomeClass).first()
| 1141 || 1140 |    row = {"סוג": "מבחן פנימי", "שם או מקצוע": "הלכה", "קבוצה": hc.name, "תאריך": "2027-01-12", "שעה": "10:00"}
| 1141 || 1140 |    return importer.TEMPLATES["board"].classify(db, {**row, **extra}, {})
| 1141 || 1140 |
| 1141 || 1140 |
| 1141 || 1140 |def test_board_accepts_dd_mm_yyyy(db):
| 1141 || 1140 |    status, data = _board_row(db, **{"סוג": "פעילות", "שם או מקצוע": "x", "תאריך": "12/01/2027"})
| 1141 || 1140 |    assert status == "ok", (status, data)
| 1141 || 1140 |
| 1141 || 1140 |
| 1141 || 1140 |def test_board_blocked_before_negative_rejected(db):
| 1141 || 1140 |    assert _board_row(db, **{"ימים חסומים לפני": "-3"})[0] == "error"
| 1141 || 1140 |
| 1141 || 1140 |
| 1141 || 1140 |def test_board_blocked_before_garbage_rejected(db):
| 1141 || 1140 |    assert _board_row(db, **{"ימים חסומים לפני": "שלושה"})[0] == "error"
