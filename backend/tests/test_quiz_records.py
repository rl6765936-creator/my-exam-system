"""משימה 052: ייבוא בחנים ונוכחות בצפייה (אפיון עסקי §6.1.6, אפיון טכנולוגי §4.5).

שתי תבניות ברכיב הייבוא המשותף (quiz, viewing), זיהוי קובץ שכבר נקלט (גם כשהבייטים שונים),
תחום אחריות של מרכזת, ומסך צפייה ברשומות (GET /api/quiz-records).
"""
import io
import uuid
from datetime import timedelta

import pytest
from openpyxl import Workbook

from app.clock import today
from app.models import ImportJob, QuizRecord, Student

HEAD = ["ת\"ז", "פריט", "תאריך", "מקצוע", "נכחה"]  # צפייה, וגם קובץ בחנים בתבנית הישנה
QUIZ_HEAD = ["ת\"ז", "פריט", "תאריך", "מקצוע"]  # בחנים (ט6, #201): רק מי שלא עברה, בלי ציון
PAST = (today() - timedelta(days=3)).isoformat()


def _xlsx(rows):
    wb = Workbook()
    ws = wb.active
    for r in rows:
        ws.append(r)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _students(db, n=3):
    return db.query(Student).filter(Student.status == "active").order_by(Student.id).limit(n).all()


def _item():
    return f"פריט {uuid.uuid4().hex[:8]}"


def _upload(client, h, rows, kind="viewing", name="quiz.xlsx"):  # ברירת המחדל: צפייה (עם נכחה)
    r = client.post("/api/imports/preview", headers=h, data={"kind": kind, "context": "{}"},
                    files={"file": (name, _xlsx(rows))})
    assert r.status_code == 200, r.text
    return r.json()


def _commit(client, h, p):
    r = client.post(f"/api/imports/{p['import_id']}/commit", headers=h)
    assert r.status_code == 200, r.text
    return r.json()


def _reasons(p):
    return [e["reason"] for e in p["errors"]]


# ---------------- שתי התבניות ----------------

@pytest.mark.parametrize("kind", ["quiz", "viewing"])
def test_template_saves_records_of_its_kind_linked_to_the_import(client, as_, db, kind):
    a, b, _ = _students(db)
    item = _item()
    h = as_("chana")
    if kind == "quiz":  # בחנים: רק מי שלא עברה (ט6)
        rows = [QUIZ_HEAD, [a.national_id, item, PAST, "תכנות"], [b.national_id, item, PAST, "תכנות"]]
    else:
        rows = [HEAD, [a.national_id, item, PAST, "תכנות", "כן"], [b.national_id, item, PAST, "תכנות", "חסרה"]]
    p = _upload(client, h, rows, kind=kind)
    assert len(p["ok"]) == 2 and not p["errors"]
    assert _commit(client, h, p)["saved"] == 2
    db.expire_all()
    recs = {r.student_id: r for r in db.query(QuizRecord).filter(QuizRecord.item_name == item)}
    assert {r.kind for r in recs.values()} == {kind}
    if kind == "quiz":
        assert recs[a.id].passed is False and recs[b.id].passed is False
    else:
        assert recs[a.id].present is True and recs[b.id].present is False
    assert {r.import_id for r in recs.values()} == {p["import_id"]}
    assert recs[a.id].date.isoformat() == PAST


@pytest.mark.parametrize("kind", ["quiz", "viewing"])
def test_template_xlsx_has_the_import_columns(client, as_, kind):
    from openpyxl import load_workbook
    r = client.get(f"/api/imports/templates/{kind}.xlsx", headers=as_("chana"))
    assert r.status_code == 200
    ws = load_workbook(io.BytesIO(r.content)).active
    assert [c.value for c in ws[1]] == (QUIZ_HEAD if kind == "quiz" else HEAD)


def test_presence_values(client, as_, db):
    a, b, c = _students(db)
    item = _item()
    p = _upload(client, as_("chana"), [HEAD, [a.national_id, item, PAST, "תכנות", "נכחה"],
                                       [b.national_id, item, PAST, "תכנות", "לא"],
                                       [c.national_id, item, PAST, "תכנות", "אולי"]], kind="viewing")
    assert {(o["data"]["student_id"], o["data"]["present"]) for o in p["ok"]} == {(a.id, True), (b.id, False)}
    assert _reasons(p) == ["ערך לא מוכר בעמודה נכחה (כן / לא)"]


def test_empty_presence_is_an_error_not_an_absence(client, as_, db):
    a, *_ = _students(db)
    p = _upload(client, as_("chana"), [HEAD, [a.national_id, _item(), PAST, "תכנות", ""]], kind="viewing")
    assert not p["ok"] and _reasons(p) == ["חסר ערך בעמודה נכחה (כן / לא)"]


# ---------- בחנים בלי ציונים (ט6, #201) ----------

def test_quiz_import_without_grade_column_records_only_failures(client, as_, db):
    """הקובץ: רק התלמידות שלא עברו, בלי עמודת ציון ובלי נוכחות. כל שורה נרשמת כ"לא עברה", בלי ציון."""
    a, b, _ = _students(db)
    item = _item()
    h = as_("chana")
    p = _upload(client, h, [QUIZ_HEAD, [a.national_id, item, PAST, "תכנות"], [b.national_id, item, PAST, "תכנות"]],
                kind="quiz")
    assert len(p["ok"]) == 2 and not p["errors"], p
    assert _commit(client, h, p)["saved"] == 2
    db.expire_all()
    recs = db.query(QuizRecord).filter(QuizRecord.item_name == item).all()
    assert {(r.student_id, r.passed, r.present, r.grade) for r in recs} == {(a.id, False, None, None),
                                                                             (b.id, False, None, None)}
    out = _records(client, h, kind="quiz", q=item)
    assert out["total"] == 2 and {r["passed"] for r in out["items"]} == {False}


def test_quiz_file_in_the_old_template_is_still_accepted(client, as_, db):
    """קובץ בחנים ישן עם "נכחה" (ועם ציון): "לא" נרשמת כמי שלא עברה, "כן" לא נרשמת, והציון לא נשמר."""
    a, b, c = _students(db)
    item = _item()
    h = as_("chana")
    p = _upload(client, h, [HEAD + ["ציון"], [a.national_id, item, PAST, "תכנות", "כן", 90],
                            [b.national_id, item, PAST, "תכנות", "לא", 40],
                            [c.national_id, item, PAST, "תכנות", "אולי", 70]], kind="quiz")
    assert _reasons(p) == ["ערך לא מוכר בעמודה נכחה (כן / לא)"]
    assert _commit(client, h, p)["saved"] == 1
    db.expire_all()
    recs = db.query(QuizRecord).filter(QuizRecord.item_name == item).all()
    assert [(r.student_id, r.passed, r.grade) for r in recs] == [(b.id, False, None)]


def test_missing_item_is_an_error(client, as_, db):
    a, *_ = _students(db)
    p = _upload(client, as_("chana"), [HEAD, [a.national_id, "", PAST, "תכנות", "כן"]])
    assert _reasons(p) == ["חסר שם הפריט"]


def test_date_formats_and_future_date(client, as_, db):
    a, b, c = _students(db)
    item = _item()
    d = today() - timedelta(days=5)
    future = (today() + timedelta(days=2)).isoformat()
    p = _upload(client, as_("chana"), [HEAD, [a.national_id, item, d.strftime("%d/%m/%Y"), "תכנות", "כן"],
                                       [b.national_id, item, future, "תכנות", "כן"],
                                       [c.national_id, item, "מחר", "תכנות", "כן"]])
    assert [o["data"]["date"] for o in p["ok"]] == [d.isoformat()]
    assert _reasons(p) == ["התאריך עוד לא הגיע", "תאריך לא תקין (YYYY-MM-DD או DD/MM/YYYY)"]


def test_unknown_student_goes_to_the_queue(client, as_, db):
    item = _item()
    h = as_("chana")
    p = _upload(client, h, [HEAD, ["000000018", item, PAST, "תכנות", "כן"]])
    assert len(p["unknown"]) == 1
    assert _commit(client, h, p)["queued"] == 1


def test_manual_assignment_from_queue_links_the_import(client, as_, db):
    item = _item()
    h = as_("chana")
    p = _upload(client, h, [HEAD, ["000000018", item, PAST, "תכנות", "לא"]], kind="viewing")
    _commit(client, h, p)
    row = next(q for q in client.get("/api/imports/queue", headers=as_("sara")).json()
               if q["import_id"] == p["import_id"])
    target = _students(db)[0]
    r = client.patch(f"/api/import-rows/{row['id']}", headers=as_("sara"), json={"target_id": target.id})
    assert r.status_code == 200, r.text
    db.expire_all()
    rec = db.query(QuizRecord).filter(QuizRecord.item_name == item).one()
    assert rec.student_id == target.id and rec.kind == "viewing" and rec.import_id == p["import_id"]
    assert rec.present is False


# ---------------- קובץ שנקלט פעמיים ----------------

def test_same_records_in_a_different_file_are_detected(client, as_, db):
    """אותו תוכן בקובץ אחר (שם או בייטים שונים): כל שורה שכבר נקלטה מסומנת כפולה ולא נשמרת שוב."""
    a, b, c = _students(db)
    item = _item()
    h = as_("chana")
    first = _upload(client, h, [HEAD, [a.national_id, item, PAST, "תכנות", "כן"],
                                [b.national_id, item, PAST, "תכנות", "לא"]])
    _commit(client, h, first)
    again = _upload(client, as_("sara"), [HEAD, [b.national_id, item, PAST, "תכנות", "לא"],
                                          [a.national_id, item, PAST, "תכנות", "כן"],
                                          [c.national_id, item, PAST, "תכנות", "כן"]], name="copy.xlsx")
    assert again["already_imported"] is False  # לא אותו קובץ בדיוק
    assert [d["reason"] for d in again["duplicates"]] == ["השורה כבר נקלטה בייבוא קודם"] * 2
    assert [o["data"]["student_id"] for o in again["ok"]] == [c.id]
    assert _commit(client, as_("sara"), again)["saved"] == 1
    db.expire_all()
    assert db.query(QuizRecord).filter(QuizRecord.item_name == item).count() == 3


def test_two_open_previews_of_the_same_records_save_once(client, as_, db):
    """שתי תצוגות מקדימות פתוחות במקביל עם אותן שורות: השנייה שנשמרת לא מכפילה רשומות."""
    a, b, _ = _students(db)
    item = _item()
    h = as_("chana")
    first = _upload(client, h, [HEAD, [a.national_id, item, PAST, "תכנות", "כן"]], name="1.xlsx")
    second = _upload(client, h, [HEAD, [a.national_id, item, PAST, "תכנות", "כן"],
                                 [b.national_id, item, PAST, "תכנות", "כן"]], name="2.xlsx")
    assert len(second["ok"]) == 2
    assert _commit(client, h, first)["saved"] == 1
    assert _commit(client, h, second)["saved"] == 1
    db.expire_all()
    assert db.query(QuizRecord).filter(QuizRecord.item_name == item).count() == 2


def test_same_item_as_quiz_and_as_viewing_are_different_records(client, as_, db):
    a, *_ = _students(db)
    item = _item()
    h = as_("chana")
    _commit(client, h, _upload(client, h, [HEAD, [a.national_id, item, PAST, "תכנות", "כן"]], kind="quiz"))
    p = _upload(client, h, [HEAD, [a.national_id, item, PAST, "תכנות", "כן"]], kind="viewing")
    assert len(p["ok"]) == 1 and not p["duplicates"]


def test_identical_file_twice_is_blocked(client, as_, db):
    a, *_ = _students(db)
    rows = [HEAD, [a.national_id, _item(), PAST, "תכנות", "כן"]]
    content = _xlsx(rows)
    h = as_("chana")

    def up():
        r = client.post("/api/imports/preview", headers=h, data={"kind": "viewing", "context": "{}"},
                        files={"file": ("v.xlsx", content)})
        return r.json()
    _commit(client, h, up())
    again = up()
    assert again["already_imported"] is True and again["can_commit"] is False
    r = client.post(f"/api/imports/{again['import_id']}/commit", headers=h)
    assert r.status_code == 409 and r.json()["code"] == "import_already_committed"


def test_duplicate_line_in_the_same_file(client, as_, db):
    a, *_ = _students(db)
    item = _item()
    p = _upload(client, as_("chana"), [HEAD, [a.national_id, item, PAST, "תכנות", "כן"],
                                       ["0" + a.national_id.lstrip("0"), item, PAST, "תכנות", "כן"]])
    assert len(p["ok"]) == 1 and [d["reason"] for d in p["duplicates"]] == ["שורה כפולה"]


# ---------------- תחום אחריות והרשאות ----------------

def test_coordinator_imports_only_her_subjects(client, as_, db):
    a, *_ = _students(db)
    item = _item()
    p = _upload(client, as_("miriam"), [HEAD, [a.national_id, item, PAST, "תכנות", "כן"],
                                        [a.national_id, item, PAST, "לקויות למידה", "כן"]])
    assert [o["data"]["subject"] for o in p["ok"]] == ["לקויות למידה"]
    assert _reasons(p) == ["המקצוע אינו באחריותך"]


def test_secretary_imports_any_subject(client, as_, db):
    a, *_ = _students(db)
    item = _item()
    p = _upload(client, as_("sara"), [HEAD, [a.national_id, item, PAST, "תכנות", "כן"],
                                      [a.national_id, item, PAST, "הלכה", "כן"]])
    assert len(p["ok"]) == 2


def test_client_cannot_spoof_the_uploader_in_context(client, as_, db):
    a, *_ = _students(db)
    sara = as_("sara")  # noqa: F841 – רק כדי שתהיה מחוברת
    from app.models import User
    sid = db.query(User).filter_by(username="sara").one().id
    r = client.post("/api/imports/preview", headers=as_("miriam"),
                    data={"kind": "quiz", "context": f'{{"uploader_id": {sid}}}'},
                    files={"file": ("q.xlsx", _xlsx([HEAD, [a.national_id, _item(), PAST, "תכנות", "כן"]]))})
    assert _reasons(r.json()) == ["המקצוע אינו באחריותך"]
    assert db.get(ImportJob, r.json()["import_id"]).context.get("uploader_id") is None


@pytest.mark.parametrize("who,status", [("talmida", 403), ("hanhala", 403), ("miriam", 200), ("bracha", 200),
                                        ("sara", 200), ("rivka", 200)])
@pytest.mark.parametrize("kind", ["quiz", "viewing"])
def test_import_permissions(client, as_, db, who, status, kind):
    a, *_ = _students(db)
    r = client.post("/api/imports/preview", headers=as_(who), data={"kind": kind, "context": "{}"},
                    files={"file": ("q.xlsx", _xlsx([HEAD, [a.national_id, _item(), PAST, "השקפה", "כן"]]))})
    assert r.status_code == status, r.text


# ---------------- מסך הצפייה ----------------

def _records(client, h, **params):
    r = client.get("/api/quiz-records", headers=h, params=params)
    assert r.status_code == 200, r.text
    return r.json()


def test_records_list_shows_what_was_imported(client, as_, db):
    a, b, _ = _students(db)
    item = _item()
    h = as_("chana")
    p = _upload(client, h, [HEAD, [a.national_id, item, PAST, "תכנות", "כן"],
                            [b.national_id, item, PAST, "תכנות", "לא"]], name="בחנים-דצמבר.xlsx", kind="viewing")
    _commit(client, h, p)
    out = _records(client, h, kind="viewing", q=item)
    rows = sorted(out["items"], key=lambda r: r["student_id"])
    assert out["total"] == 2
    assert [(r["student_id"], r["present"]) for r in rows] == [(a.id, True), (b.id, False)]
    r = rows[0]
    assert r["item"] == item and r["subject"] == "תכנות" and r["date"] == PAST and r["kind"] == "viewing"
    assert r["student"] == a.full_name and r["national_id"] == a.national_id
    assert r["import_id"] == p["import_id"] and r["filename"] == "בחנים-דצמבר.xlsx"


def test_records_filters(client, as_, db):
    a, b, _ = _students(db)
    item = _item()
    h = as_("chana")
    _commit(client, h, _upload(client, h, [HEAD, [a.national_id, item, PAST, "תכנות", "כן"],
                                           [b.national_id, item, PAST, "מבני נתונים", "לא"]], kind="viewing"))
    assert _records(client, h, kind="quiz", q=item)["total"] == 0
    assert _records(client, h, kind="viewing", q=item)["total"] == 2
    absent = _records(client, h, q=item, present="false")["items"]
    assert [r["student_id"] for r in absent] == [b.id]
    from app.models import Subject
    sid = db.query(Subject).filter_by(name="מבני נתונים").one().id
    assert [r["student_id"] for r in _records(client, h, q=item, subject_id=sid)["items"]] == [b.id]
    assert _records(client, h, q=item, start=(today() - timedelta(days=1)).isoformat())["total"] == 0
    assert _records(client, h, q=item, end=PAST)["total"] == 2
    assert _records(client, h, student_id=a.id, q=item)["total"] == 1


def test_records_are_scoped_to_the_coordinator(client, as_, db):
    a, *_ = _students(db)
    item = _item()
    h = as_("sara")
    _commit(client, h, _upload(client, h, [HEAD, [a.national_id, item, PAST, "תכנות", "כן"],
                                           [a.national_id, item, PAST, "לקויות למידה", "כן"]]))
    assert [r["subject"] for r in _records(client, as_("miriam"), q=item)["items"]] == ["לקויות למידה"]
    assert [r["subject"] for r in _records(client, as_("chana"), q=item)["items"]] == ["תכנות"]
    assert _records(client, as_("hanhala"), q=item)["total"] == 2
    assert _records(client, as_("sara"), q=item)["total"] == 2


def test_records_search_by_student_name(client, as_, db):
    a, *_ = _students(db)
    item = _item()
    h = as_("chana")
    _commit(client, h, _upload(client, h, [HEAD, [a.national_id, item, PAST, "תכנות", "כן"]]))
    assert any(r["item"] == item for r in _records(client, h, q=a.last_name)["items"])


def test_records_bad_kind_is_400(client, as_):
    assert client.get("/api/quiz-records", headers=as_("sara"), params={"kind": "exam"}).status_code == 400
