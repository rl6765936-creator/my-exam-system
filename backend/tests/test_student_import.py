"""U12 (#453): קליטת תלמידות מאקסל ששומרת – תצוגה מקדימה, שגיאות בכל עמודה, ייבוא חוזר בלי כפילויות, הרשאות."""
import io

import pytest
from openpyxl import Workbook, load_workbook

from app.models import History as AuditLog, HomeClass, ImportJob, Specialization, Student, StudentStatus
from app.services.lifecycle import membership_impact
from app.services.student_import import name_key
from app.services.util import with_check_digit

from tests.test_permissions import ALL, SEC, SUPER

KIND = "student_roster"
HEAD = ["ת\"ז", "שם פרטי", "שם משפחה", "כיתת אם", "התמחויות", "טלפון", "מייל"]
TEMPLATE_HEAD = ["ת\"ז", "שם פרטי", "שם משפחה", "כיתת אם", "שנת סיום", "התמחויות", "טלפון", "מייל"]
CLASS1 = "שנה א' – כיתה 1"
CLASS2 = "שנה ב' – כיתה 2"


def _xlsx(rows):
    wb = Workbook()
    for r in rows:
        wb.active.append(r)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _nid(n: int) -> str:
    return with_check_digit(str(77000000 + n))


def _preview(client, h, rows, name="talmidot.xlsx", content=None):
    return client.post("/api/imports/preview", headers=h, data={"kind": KIND, "context": "{}"},
                       files={"file": (name, content if content is not None else _xlsx(rows))})


def _commit(client, h, iid):
    return client.post(f"/api/imports/{iid}/commit", headers=h)


def _student(db, nid) -> Student | None:
    db.expire_all()
    return db.query(Student).filter(Student.national_id == nid).one_or_none()


def test_valid_file_preview_then_commit_creates_students(client, as_, db):
    h = as_(SEC)
    a, b = _nid(1), _nid(2)
    rows = [HEAD,
            [a, "אסתר", "לוי", CLASS1, "מחשבים, גרפיקה", "050-1234567", "e@example.org"],
            [b, "חיה", "כהן", "שנה ב - כיתה 2", "", "", ""]]  # בלי גרשיים ועם מקף רגיל – אותה כיתה
    r = _preview(client, h, rows)
    assert r.status_code == 200, r.text
    p = r.json()
    assert p["can_commit"] is True and not p["errors"], p["errors"]
    assert [x["data"]["action"] for x in p["ok"]] == ["new", "new"]
    # התצוגה המקדימה לא שומרת כלום
    assert _student(db, a) is None
    c = _commit(client, h, p["import_id"])
    assert c.status_code == 200, c.text
    assert c.json()["saved"] == 2 and c.json()["report"] == {"added": 2, "updated": 0, "unchanged": 0}
    st = _student(db, a)
    assert st.full_name == "אסתר לוי" and st.home_class.name == CLASS1 and st.phone == "050-1234567"
    assert sorted(s.name for s in st.specializations) == ["גרפיקה", "מחשבים"]
    assert _student(db, b).home_class.name == CLASS2 and _student(db, b).specializations == []
    # היסטוריה: הוספת התלמידה, והייבוא עם מונה הנוספות והמעודכנות
    assert db.query(AuditLog).filter_by(entity_type="student", entity_id=st.id, action="הוספת תלמידה").count() == 1
    log = db.query(AuditLog).filter_by(entity_type="import", entity_id=p["import_id"], action="שמירת ייבוא").one()
    assert log.new_value["added"] == 2 and log.new_value["updated"] == 0


def test_full_name_column_instead_of_first_and_last(client, as_, db):
    h = as_(SEC)
    nid = _nid(3)
    p = _preview(client, h, [["ת\"ז", "שם מלא", "כיתת אם"], [nid, "רחל לאה שטרן", CLASS1]]).json()
    assert not p["errors"], p["errors"]
    assert p["ok"][0]["data"]["first_name"] == "רחל" and p["ok"][0]["data"]["last_name"] == "לאה שטרן"


def test_missing_columns_rejects_file(client, as_):
    h = as_(SEC)
    r = _preview(client, h, [["ת\"ז", "שם פרטי", "כיתת אם"], [_nid(4), "שרה", CLASS1]])
    assert r.status_code == 400 and "שם משפחה" in r.json()["message_he"]
    r = _preview(client, h, [["ת\"ז", "שם מלא"], [_nid(4), "שרה כהן"]])
    assert r.status_code == 400 and "כיתת אם" in r.json()["message_he"]


def test_errors_in_every_column(client, as_, db):
    h = as_(SEC)
    old = Specialization(name="התמחות ישנה בדיקה", active=False)
    db.add(old)
    db.commit()
    try:
        rows = [HEAD,
                ["123456789", "שרה", "כהן", CLASS1, "", "", ""],             # ספרת ביקורת
                ["", "שרה", "כהן", CLASS1, "", "", ""],                      # חסרה ת"ז
                [_nid(5), "", "כהן", CLASS1, "", "", ""],                    # חסר שם פרטי
                [_nid(6), "שרה", "", CLASS1, "", "", ""],                    # חסר שם משפחה
                [_nid(7), "שרה", "כהן", "כיתה שאין", "", "", ""],            # כיתה לא קיימת
                [_nid(8), "שרה", "כהן", "", "", "", ""],                     # חסרה כיתה
                [_nid(9), "שרה", "כהן", CLASS1, "מחשבים, אסטרונומיה", "", ""],  # התמחות לא קיימת
                [_nid(10), "שרה", "כהן", CLASS1, "התמחות ישנה בדיקה", "", ""],  # הורדה מהבחירה
                [_nid(11), "שרה", "כהן", CLASS1, "", "abc", ""],              # טלפון
                [_nid(12), "שרה", "כהן", CLASS1, "", "", "לא-מייל"],          # מייל
                [_nid(13), "שרה", "כהן", CLASS1, "", "", ""]]                 # תקינה
        p = _preview(client, h, rows).json()
        reasons = {x["line"]: x["reason"] for x in p["errors"]}
        assert "ספרת הביקורת" in reasons[2]
        assert "חסרה ת\"ז" in reasons[3]
        assert "חסר שם פרטי" in reasons[4]
        assert "חסר שם משפחה" in reasons[5]
        assert reasons[6] == "כיתת האם \"כיתה שאין\" לא קיימת"
        assert "חסרה כיתת אם" in reasons[7]
        assert reasons[8] == "ההתמחות \"אסטרונומיה\" לא קיימת"
        assert reasons[9] == "ההתמחות \"התמחות ישנה בדיקה\" הורדה מהבחירה"
        assert "הטלפון" in reasons[10]
        assert "המייל" in reasons[11]
        assert [x["line"] for x in p["ok"]] == [12]
        # שורות עם שגיאה לא נשמרות, והשאר כן
        c = _commit(client, h, p["import_id"]).json()
        assert c["saved"] == 1 and c["errors"] == 10
        assert _student(db, _nid(13)) is not None and _student(db, _nid(9)) is None
    finally:
        db.delete(db.get(Specialization, old.id))
        db.commit()


def test_several_errors_in_one_row_are_all_listed(client, as_):
    p = _preview(client, as_(SEC), [HEAD, ["123", "", "כהן", "אין כזו", "", "", ""]]).json()
    reason = p["errors"][0]["reason"]
    assert "ת\"ז לא תקינה" in reason and "חסר שם פרטי" in reason and "לא קיימת" in reason


def test_reimport_updates_by_national_id_without_duplicates(client, as_, db):
    h = as_(SEC)
    nid = _nid(20)
    first = [HEAD, [nid, "מרים", "פרץ", CLASS1, "מחשבים", "050-1111111", ""]]
    p = _preview(client, h, first).json()
    assert _commit(client, h, p["import_id"]).status_code == 200
    # אותו קובץ שוב: מותר (לא 409), ולא נוצרת כפולה
    p = _preview(client, h, first).json()
    assert p["already_imported"] is False and p["can_commit"] is True
    assert p["ok"][0]["data"]["action"] == "same"
    assert _commit(client, h, p["import_id"]).json()["report"] == {"added": 0, "updated": 0, "unchanged": 1}
    assert db.query(Student).filter(Student.national_id == nid).count() == 1
    # שינוי: כיתה ושם מתעדכנים; התמחויות, טלפון ומייל ריקים לא משתנים; ת"ז בלי אפס מוביל = אותה תלמידה
    p = _preview(client, h, [HEAD, [nid.lstrip("0"), "מרים", "פרץ-לוי", CLASS2, "", "", ""]]).json()
    d = p["ok"][0]["data"]
    assert d["action"] == "update" and set(d["changes"]) == {"last_name", "home_class"}
    assert _commit(client, h, p["import_id"]).json()["report"]["updated"] == 1
    st = _student(db, nid)
    assert st.last_name == "פרץ-לוי" and st.home_class.name == CLASS2
    assert [s.name for s in st.specializations] == ["מחשבים"] and st.phone == "050-1111111"
    assert db.query(AuditLog).filter_by(entity_type="student", entity_id=st.id, action="שינוי שיוך").count() >= 1
    # עמודת התמחויות מלאה מחליפה אותן
    p = _preview(client, h, [HEAD, [nid, "מרים", "פרץ-לוי", CLASS2, "גרפיקה", "", ""]]).json()
    assert p["ok"][0]["data"]["changes"] == ["specializations"]
    _commit(client, h, p["import_id"])
    assert [s.name for s in _student(db, nid).specializations] == ["גרפיקה"]


def test_import_does_not_delete_students_missing_from_file(client, as_, db):
    h = as_(SEC)
    before = db.query(Student).count()
    p = _preview(client, h, [HEAD, [_nid(30), "דבורה", "אלון", CLASS1, "", "", ""]]).json()
    _commit(client, h, p["import_id"])
    db.expire_all()
    assert db.query(Student).count() == before + 1


def test_duplicate_national_id_in_file(client, as_):
    nid = _nid(31)
    p = _preview(client, as_(SEC), [HEAD, [nid, "א", "ב", CLASS1, "", "", ""], ["0" + nid.lstrip("0"), "א", "ב", CLASS1, "", "", ""]]).json()
    assert [x["line"] for x in p["duplicates"]] == [3]


def test_graduate_is_not_updated(client, as_, db):
    g = db.query(Student).filter(Student.status == StudentStatus.graduate).first()
    if g is None:
        pytest.skip("אין בוגרת בנתוני הדמו")
    p = _preview(client, as_(SEC), [HEAD, [g.national_id, g.first_name, g.last_name, CLASS1, "", "", ""]]).json()
    assert "בוגרת" in p["errors"][0]["reason"]


def test_preview_shows_impact_on_future_exams(client, as_, db):
    """שינוי שיוך של תלמידה קיימת: ההשפעה על מבחנים עתידיים כמו ב-POST /students/impact."""
    st = db.query(Student).filter(Student.status == StudentStatus.active, Student.home_class_id.isnot(None)).first()
    other = db.query(HomeClass).filter(HomeClass.id != st.home_class_id).first()
    specs = sorted(s.id for s in st.specializations)
    imp = membership_impact(db, st, other.id, set(specs))
    p = _preview(client, as_(SEC), [HEAD, [st.national_id, st.first_name, st.last_name, other.name, "", "", ""]]).json()
    d = p["ok"][0]["data"]
    assert "home_class" in d["changes"]
    if imp["events_added"] or imp["events_removed"] or imp["clashes"]:
        assert d["impact"] == {"events_added": imp["events_added"], "events_removed": imp["events_removed"],
                               "clashes": len(imp["clashes"])}
    else:
        assert d["impact"] is None
    # בלי שמירה – כלום לא השתנה
    assert _student(db, st.national_id).home_class_id == st.home_class_id


def test_csv_file(client, as_, db):
    nid = _nid(40)
    content = ("ת\"ז,שם פרטי,שם משפחה,כיתת אם,התמחויות\n" + f"{nid},נעמי,גולד,{CLASS1},\"מחשבים, גרפיקה\"\n").encode("utf-8")
    p = _preview(client, as_(SEC), None, name="t.csv", content=content).json()
    assert not p["errors"], p
    assert len(p["ok"][0]["data"]["specialization_ids"]) == 2


def test_name_key_ignores_quotes_finals_and_spaces():
    assert name_key("  שנה  א' – כיתה 1 ") == name_key("שנה א - כיתה 1") == name_key("שנה א-כיתה 1")
    assert name_key("חינוך מיוחד") == name_key("חינוכ מיוחד")
    assert name_key("גננות") != name_key("מחשבים")


def test_check_only_template_unchanged(client, as_):
    """תבנית הבדיקה "students" נשארת לבדיקה בלבד."""
    r = client.post("/api/imports/preview", headers=as_(SEC), data={"kind": "students", "context": "{}"},
                    files={"file": ("s.xlsx", _xlsx([["ת\"ז", "שם"], [_nid(50), "x"]]))})
    assert r.status_code == 200 and r.json()["can_commit"] is False


def test_template_download_has_all_columns(client, as_):
    r = client.get(f"/api/imports/templates/{KIND}.xlsx", headers=as_(SEC))
    assert r.status_code == 200
    ws = load_workbook(io.BytesIO(r.content)).active
    assert [c.value for c in ws[1]] == TEMPLATE_HEAD


@pytest.mark.parametrize("who", ALL)
def test_permissions_like_manual_student_add(client, as_, db, who):
    """הרשאה כמו הוספת תלמידה ידנית (POST /students): מזכירה בלבד."""
    r = _preview(client, as_(who), [HEAD, [_nid(60), "א", "ב", CLASS1, "", "", ""]])
    manual = client.post("/api/students", headers=as_(who), json={})  # בלי גוף תקין: 403 או 400
    allowed = who in (SEC, SUPER)
    assert (r.status_code == 200) == allowed, (who, r.status_code)
    assert (manual.status_code != 403) == allowed
    if allowed:
        db.query(ImportJob).filter(ImportJob.id == r.json()["import_id"]).one()
        # שמירה – רק מי שהעלתה
        assert _commit(client, as_(SEC if who != SEC else SUPER), r.json()["import_id"]).status_code == 403


def test_class_picked_by_graduation_year_when_names_repeat(client, as_, db):
    """שתי כיתות באותו שם בשנים שונות (#452): בלי "שנת סיום" – שגיאה ולא הראשונה; עם שנה – הכיתה של השנה."""
    name = "כיתת בדיקה כפולה U12"
    a, b = HomeClass(name=name, graduation_year=2027), HomeClass(name=name, graduation_year=2028)
    db.add_all([a, b])
    db.commit()
    try:
        head = ["ת\"ז", "שם פרטי", "שם משפחה", "כיתת אם", "שנת סיום"]
        p = _preview(client, as_(SEC), [head, [_nid(70), "א", "ב", name, ""], [_nid(71), "א", "ב", name, "2028"],
                                        [_nid(72), "א", "ב", name, "2030"], [_nid(73), "א", "ב", name, "abc"]]).json()
        reasons = {x["line"]: x["reason"] for x in p["errors"]}
        assert "ציינו גם שנת סיום" in reasons[2]
        assert [x["line"] for x in p["ok"]] == [3] and p["ok"][0]["data"]["home_class_id"] == b.id
        assert "עם שנת סיום 2030" in reasons[4]
        assert "אינה תקינה" in reasons[5]
    finally:
        db.delete(a)
        db.delete(b)
        db.commit()


def test_phone_saved_as_number_in_excel_keeps_leading_zero(client, as_, db):
    """טלפון שנשמר באקסל כמספר מאבד את ה-0 שבהתחלה (0501234567 ← 501234567). בייבוא ה-0 חוזר."""
    h = as_(SEC)
    a, b, c = _nid(500), _nid(501), _nid(502)
    rows = [HEAD,
            [a, "אסתר", "לוי", CLASS1, "", 501234567, ""],  # נייד: 9 ספרות
            [b, "חיה", "כהן", CLASS1, "", 21234567.0, ""],  # נייח: 8 ספרות, נקרא כ-float
            [c, "רחל", "גולד", CLASS1, "", "52-7654321", ""]]  # טקסט בלי 0
    r = _preview(client, h, rows)
    assert r.status_code == 200, r.text
    p = r.json()
    assert p["can_commit"] is True and not p["errors"], p["errors"]
    assert _commit(client, h, p["import_id"]).status_code == 200
    assert _student(db, a).phone == "0501234567"
    assert _student(db, b).phone == "021234567"
    assert _student(db, c).phone == "052-7654321"
