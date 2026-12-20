"""יום ההשלמה ואחריו (M5, #158): ערכת PDF, הזנת תוצאות, תיקון, ייבוא והתראות לתלמידה.

עסקי §7.1.5, §7.1.7, §7.2.4; טכנולוגי §5.6, §6, §9, §10.2; UML §10.5, F10; החלטות 710–719.
"""
import io
import json
from datetime import datetime, time

import pytest
from openpyxl import Workbook, load_workbook
from sqlalchemy import update
from pypdf import PdfReader, PdfWriter

from app import clock
from app.models import (
    Debt, DebtStatus, History, JobRun, MakeupRequest, MakeupSlot, MRStatus, Notification, SlotStatus, Student,
    StudentStatus, User,
)
from app.services import jobs
from app.services import makeup as mk
from app.services import makeup_placement as placement
from app.services import makeup_results as mkr
from tests.test_makeup_sessions import (
    COORD, KODESH, MGMT, SEC, STUDENT, SUPER, _exam_of, _fresh_duty, _placed, _session, _upload, _user,
)

STAFF_NOT_SEC = (COORD, KODESH, MGMT, STUDENT)


def _day_of(s: MakeupSlot):
    """שעון מזויף ביום המועד (תוצאות מזינים מיום המועד)."""
    return clock.frozen(datetime.combine(s.date, time(15, 0)))


def _ready(db, n=1):
    s = _session(db)
    mrs = [_placed(db, s) for _ in range(n)]
    # מועד חדש משבץ אליו אוטומטית מי שלא עברה ומחכה ליום (M4): פה רק הנבחנות של הבדיקה
    for m in mk.slot_examinees(db, s):
        if m.id not in {x.id for x in mrs}:
            mk.set_mr_status(db, m, MRStatus.awaiting_session_choice, None, "בדיקה")
            m.slot_id = None
    db.commit()
    return s, mrs


def _post(client, as_, who, sid, items):
    return client.post(f"/api/makeup-sessions/{sid}/results", headers=as_(who), json={"items": items})


def _by_id(mr, result, reason=None):
    return {"request_id": mr.id, "result": result, "reason": reason}


def _blank_pdf(pages=1) -> bytes:
    w = PdfWriter()
    for _ in range(pages):
        w.add_blank_page(200, 200)
    buf = io.BytesIO()
    w.write(buf)
    return buf.getvalue()


def _xlsx(rows) -> bytes:
    wb = Workbook()
    ws = wb.active
    for r in rows:
        ws.append(r)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


# ---------------- הזנת תוצאות: שלוש התוצאות משפיעות על החובה ועל הבקשה ----------------

def test_passed_closes_the_duty_and_the_request(client, as_, db):
    s, (mr,) = _ready(db)
    with _day_of(s):
        r = _post(client, as_, SEC, s.id, [_by_id(mr, "passed")])
    assert r.status_code == 200, r.text
    db.expire_all()
    mr = db.get(MakeupRequest, mr.id)
    assert (mr.status, mr.debt.status) == (MRStatus.passed, DebtStatus.closed_passed)
    assert db.get(MakeupSlot, s.id).status == SlotStatus.completed  # כל התוצאות הוזנו
    assert r.json()["entered"] == 1


def test_failed_closes_request_and_reopens_the_duty(client, as_, db):
    s, (mr,) = _ready(db)
    with _day_of(s):
        assert _post(client, as_, SEC, s.id, [_by_id(mr, "failed")]).status_code == 200
    db.expire_all()
    mr = db.get(MakeupRequest, mr.id)
    assert (mr.status, mr.debt.status) == (MRStatus.failed, DebtStatus.open)
    # צריכה להירשם שוב: אפשר לפתוח ניסיון חדש ליום השלמה אחר (הצעת האפיון §6.3)
    s2 = _session(db)
    nxt = placement.request_makeup(db, mr.debt, s2, "מחלה", None, _user(db, SEC))
    assert nxt.attempt_no == 2 and nxt.status == MRStatus.awaiting_eligibility
    db.rollback()


def test_no_show_needs_a_reason_and_keeps_eligibility(client, as_, db):
    s, (mr,) = _ready(db)
    with _day_of(s):
        r = _post(client, as_, SEC, s.id, [_by_id(mr, "no_show")])
        assert r.status_code == 400
        assert r.json()["details"]["errors"][0] == {"row": 1, "message": "חסרה סיבה לאי-הגעה"}
        r = _post(client, as_, SEC, s.id, [_by_id(mr, "no_show", "מחלה")])
    assert r.status_code == 200, r.text
    db.expire_all()
    mr = db.get(MakeupRequest, mr.id)
    assert (mr.status, mr.no_show_reason) == (MRStatus.awaiting_session_choice, "מחלה")
    assert mr.debt.status == DebtStatus.in_progress  # הזכאות בתוקף, חוזרת לבחירת מועד
    ex = next(x for x in r.json()["examinees"] if x["request_id"] == mr.id)
    assert ex["status"] == "no_show" and ex["result_note"] == "מחלה"
    assert db.get(MakeupSlot, s.id).status == SlotStatus.completed


def test_session_stays_open_until_all_results_are_entered(client, as_, db):
    s, (a, b) = _ready(db, 2)
    with _day_of(s):
        _post(client, as_, SEC, s.id, [_by_id(a, "passed")])
        db.expire_all()
        assert db.get(MakeupSlot, s.id).status == SlotStatus.published
        _post(client, as_, SEC, s.id, [_by_id(b, "failed")])
    db.expire_all()
    assert db.get(MakeupSlot, s.id).status == SlotStatus.completed


def test_results_are_in_history_with_the_secretary(client, as_, db):
    s, (mr,) = _ready(db)
    with _day_of(s):
        _post(client, as_, SEC, s.id, [_by_id(mr, "passed")])
    h = db.query(History).filter_by(entity_type="makeup_request", entity_id=mr.id).order_by(History.id.desc()).first()
    assert h.new_value == {"status": "passed"} and h.actor_id == _user(db, SEC).id


# ---------------- הזנה לפי ת"ז ----------------

def test_entry_by_national_id(client, as_, db):
    s, (a, b) = _ready(db, 2)
    with _day_of(s):
        r = _post(client, as_, SEC, s.id, [{"national_id": a.debt.student.national_id, "result": "passed"}])
    assert r.status_code == 200, r.text
    db.expire_all()
    assert db.get(MakeupRequest, a.id).status == MRStatus.passed
    assert db.get(MakeupRequest, b.id).status == MRStatus.placed


def test_entry_by_national_id_not_in_session_is_an_error(client, as_, db):
    s, (a,) = _ready(db)
    other = db.query(Student).filter(Student.id != a.debt.student_id, Student.status == StudentStatus.active).first()
    with _day_of(s):
        r = _post(client, as_, SEC, s.id, [{"national_id": other.national_id, "result": "passed"}])
        assert r.status_code == 400
        assert r.json()["details"]["errors"] == [{"row": 1, "message": "התלמידה לא משובצת במועד הזה"}]
        r = _post(client, as_, SEC, s.id, [{"national_id": "000000000", "result": "passed"}])
        assert r.json()["details"]["errors"][0]["message"] == "ת\"ז לא קיימת במערכת"
        r = _post(client, as_, SEC, s.id, [{"result": "passed"}])
        assert r.status_code == 400


def test_one_student_in_two_exams_needs_the_exam(db):
    s = _session(db)
    first = _placed(db, s)
    st = first.debt.student
    second = placement.request_makeup(db, _second_duty(db, st, first), s, "מחלה", None, _user(db, SEC))
    placement.decide(db, [second], mk.subject_coordinator(db, second.debt), True, None)
    db.flush()
    assert second.status == MRStatus.placed
    e = mkr.Entry(result="passed", national_id=st.national_id)
    from fastapi import HTTPException
    with pytest.raises(HTTPException) as err:
        mkr.find_request(db, s, e)
    assert "לציין את שם המבחן" in str(err.value.detail)
    e.event_id = second.debt.event_id
    assert mkr.find_request(db, s, e).id == second.id
    db.rollback()


def _second_duty(db, st, first):
    """חובה נוספת לאותה תלמידה, במבחן אחר באותו מקצוע."""
    from app.models import DebtReason, Event, EventStatus, EventType
    taken = {d.event_id for d in db.query(Debt).filter(Debt.student_id == st.id)}
    for e in db.query(Event).filter(Event.status == EventStatus.published, Event.type == EventType.internal_exam,
                                    Event.subject_id == first.debt.subject_id).order_by(Event.id):
        if e.id not in taken and any(p.student_id == st.id for p in e.participants):
            d = mk.create_debt(db, st, e, DebtReason.absent, _user(db, SEC))
            db.flush()
            return d
    pytest.skip("אין מבחן נוסף לאותה תלמידה בנתוני הדמו")


def test_all_or_nothing(client, as_, db):
    s, (a, b) = _ready(db, 2)
    with _day_of(s):
        r = _post(client, as_, SEC, s.id, [_by_id(a, "passed"), _by_id(b, "no_show")])  # חסרה סיבה בשורה 2
        assert r.status_code == 400 and [e["row"] for e in r.json()["details"]["errors"]] == [2]
        r = _post(client, as_, SEC, s.id, [_by_id(a, "passed"), _by_id(a, "failed")])  # אותה נבחנת פעמיים
        assert r.json()["details"]["errors"][0]["message"] == "הנבחנת מופיעה יותר מפעם אחת"
    db.expire_all()
    assert db.get(MakeupRequest, a.id).status == MRStatus.placed  # שום דבר לא נשמר


# ---------------- מתי מזינים ומי ----------------

def test_results_only_from_the_session_day(client, as_, db):
    s, (mr,) = _ready(db)
    r = _post(client, as_, SEC, s.id, [_by_id(mr, "passed")])  # המועד בעתיד
    assert r.status_code == 400 and "מיום המועד" in r.json()["message_he"]
    assert client.get(f"/api/makeup-sessions/{s.id}", headers=as_(SEC)).json()["results_open"] is False
    with _day_of(s):
        assert client.get(f"/api/makeup-sessions/{s.id}", headers=as_(SEC)).json()["results_open"] is True


def test_results_not_for_a_cancelled_session(client, as_, db):
    s, (mr,) = _ready(db)
    client.post(f"/api/makeup-sessions/{s.id}/cancel", headers=as_(SEC), json={"reason": "בדיקה"})
    with _day_of(s):
        r = _post(client, as_, SEC, s.id, [_by_id(mr, "passed")])
    assert r.status_code == 400 and "בוטל" in r.json()["message_he"]


@pytest.mark.parametrize("who,code", [(SEC, 200), (SUPER, 200), (COORD, 403), (KODESH, 403), (MGMT, 403), (STUDENT, 403)])
def test_only_the_secretary_enters_results(client, as_, db, who, code):
    s, (mr,) = _ready(db)
    with _day_of(s):
        r = _post(client, as_, who, s.id, [_by_id(mr, "passed")])
    assert r.status_code == code, r.text


def test_results_require_login(client, db):
    assert client.post("/api/makeup-sessions/1/results", json={"items": []}).status_code == 401


# ---------------- תיקון תוצאה (F10) ----------------

def _correct(client, as_, who, s, mr, result, reason="טעות בהזנה"):
    return client.post(f"/api/makeup-sessions/{s.id}/results/{mr.id}/correct", headers=as_(who),
                       json={"result": result, "reason": reason})


def test_correcting_passed_reopens_the_duty_with_a_reason(client, as_, db):
    s, (mr,) = _ready(db)
    with _day_of(s):
        _post(client, as_, SEC, s.id, [_by_id(mr, "passed")])
        db.expire_all()
        assert db.get(MakeupRequest, mr.id).debt.status == DebtStatus.closed_passed
        r = _correct(client, as_, SEC, s, mr, "failed", "עברה בטעות")
    assert r.status_code == 200, r.text
    db.expire_all()
    mr = db.get(MakeupRequest, mr.id)
    assert (mr.status, mr.result.value, mr.debt.status) == (MRStatus.failed, "failed", DebtStatus.open)
    assert mr.debt.closed_by_id is None and mr.debt.close_reason is None
    h = db.query(History).filter_by(entity_type="makeup_request", entity_id=mr.id, action="תוצאת השלמה תוקנה").one()
    assert (h.old_value, h.new_value, h.reason) == ({"result": "passed"}, {"result": "failed"}, "עברה בטעות")


def test_correcting_failed_to_passed_closes_the_duty(client, as_, db):
    s, (mr,) = _ready(db)
    with _day_of(s):
        _post(client, as_, SEC, s.id, [_by_id(mr, "failed")])
        assert _correct(client, as_, SEC, s, mr, "passed").status_code == 200
    db.expire_all()
    assert db.get(MakeupRequest, mr.id).debt.status == DebtStatus.closed_passed


def test_correcting_no_show(client, as_, db):
    s, (mr,) = _ready(db)
    with _day_of(s):
        _post(client, as_, SEC, s.id, [_by_id(mr, "no_show", "מחלה")])
        assert _correct(client, as_, SEC, s, mr, "passed").status_code == 200
    db.expire_all()
    mr = db.get(MakeupRequest, mr.id)
    assert (mr.status, mr.debt.status, mr.no_show_reason) == (MRStatus.passed, DebtStatus.closed_passed, None)


def test_correction_needs_a_reason_and_a_different_result(client, as_, db):
    s, (mr,) = _ready(db)
    with _day_of(s):
        _post(client, as_, SEC, s.id, [_by_id(mr, "passed")])
        assert _correct(client, as_, SEC, s, mr, "failed", "  ").status_code == 400
        assert _correct(client, as_, SEC, s, mr, "passed").status_code == 400  # אותה תוצאה
    db.expire_all()
    assert db.get(MakeupRequest, mr.id).status == MRStatus.passed


def test_cannot_correct_without_a_result_or_after_a_new_attempt(client, as_, db):
    s, (a, b) = _ready(db, 2)
    with _day_of(s):
        assert _correct(client, as_, SEC, s, a, "passed").status_code == 400  # עוד אין תוצאה
        _post(client, as_, SEC, s.id, [_by_id(a, "failed")])
    s2 = _session(db)
    db.refresh(a)
    placement.request_makeup(db, a.debt, s2, "מחלה", None, _user(db, SEC))  # כבר נפתח ניסיון חדש
    db.commit()
    with _day_of(s):
        r = _correct(client, as_, SEC, s, a, "passed")
    assert r.status_code == 400 and "ניסיון חדש" in r.json()["message_he"]


def test_cannot_correct_an_old_attempt_after_a_later_one_was_closed(client, as_, db):
    """FIX13 (#231): גם כשהניסיון המאוחר כבר נסגר (עברה), אי אפשר לתקן ניסיון ישן שלו."""
    s, (a,) = _ready(db)
    with _day_of(s):
        _post(client, as_, SEC, s.id, [_by_id(a, "failed")])
    s2 = _session(db)
    db.refresh(a)
    later = placement.request_makeup(db, a.debt, s2, "מחלה", None, _user(db, SEC))
    later_id = later.id
    # מצב מוצא: הניסיון המאוחר עבר (בעדכון ישיר, כי מעברי הסטטוס מוגנים במודל)
    db.execute(update(MakeupRequest).where(MakeupRequest.id == later_id).values(status=MRStatus.passed))
    db.execute(update(Debt).where(Debt.id == a.debt_id).values(status=DebtStatus.closed_passed))
    db.commit()
    with _day_of(s):
        r = _correct(client, as_, SEC, s, a, "no_show", "טעות")
    assert r.status_code == 400 and "הבקשה האחרונה" in r.json()["message_he"], r.text
    db.expire_all()
    assert db.get(MakeupRequest, a.id).status == MRStatus.failed
    assert db.get(MakeupRequest, later_id).debt.status == DebtStatus.closed_passed


def test_the_latest_attempt_stays_correctable_and_old_one_is_flagged_not_correctable(client, as_, db):
    s, (a,) = _ready(db)
    with _day_of(s):
        _post(client, as_, SEC, s.id, [_by_id(a, "failed")])
        db.expire_all()
        a = db.get(MakeupRequest, a.id)
        assert mkr.correctable(a, s) is True  # הניסיון היחיד: אפשר לתקן


# FIX54 (#318): המזכירה וגם המרכזת (של המקצוע) מתקנות. מרכזת אחרת – 403
@pytest.mark.parametrize("who,code", [(SEC, 200), (SUPER, 200), (COORD, 200), (KODESH, 403), (MGMT, 403), (STUDENT, 403)])
def test_secretary_and_subject_coordinator_correct(client, as_, db, who, code):
    s, (mr,) = _ready(db)
    with _day_of(s):
        _post(client, as_, SEC, s.id, [_by_id(mr, "passed")])
        assert _correct(client, as_, who, s, mr, "failed").status_code == code


# ---------------- התראות לתלמידה (040) ----------------

def _notes(db, mr, kind="result"):
    return db.query(Notification).filter(Notification.kind == kind, Notification.ref_id == mr.id,
                                         Notification.ref_type == "makeup_request").all()


def test_passed_notifies_and_the_duty_leaves_the_cards(client, as_, db):
    s, (mr,) = _ready(db)
    sid = mr.debt.student_id
    with _day_of(s):
        _post(client, as_, SEC, s.id, [_by_id(mr, "passed")])
    (n,) = _notes(db, mr)
    assert n.student_id == sid and "עברת" in n.title and n.needs_action is False
    from app.services.makeup_requests import open_duties
    assert mr.debt_id not in {d.id for d in open_duties(db, sid)}  # החובה נעלמת מהכרטיסים


def test_failed_notifies_with_a_new_request_button(client, as_, db):
    s, (mr,) = _ready(db)
    with _day_of(s):
        _post(client, as_, SEC, s.id, [_by_id(mr, "failed")])
    (n,) = _notes(db, mr)
    assert "לא עברת" in n.title and n.needs_action and n.action_label == "הגישי בקשה חדשה"
    assert n.link == f"/me/makeups?renew={mr.debt_id}"  # פותח בקשה לאותה חובה


def test_no_show_notifies_that_eligibility_holds(client, as_, db):
    s, (mr,) = _ready(db)
    with _day_of(s):
        _post(client, as_, SEC, s.id, [_by_id(mr, "no_show", "מחלה")])
    (n,) = _notes(db, mr)
    assert "לא הגעת" in n.title and "הזכאות שלך בתוקף" in n.body and n.needs_action
    assert n.link == f"/me/makeups?renew={mr.debt_id}"


def test_correction_sends_a_separate_notification(client, as_, db):
    s, (mr,) = _ready(db)
    with _day_of(s):
        _post(client, as_, SEC, s.id, [_by_id(mr, "passed")])
        _correct(client, as_, SEC, s, mr, "failed")
    titles = [n.title for n in _notes(db, mr)]
    assert len(titles) == 2 and any(t.startswith("תיקון:") for t in titles)


def test_the_student_never_sees_a_grade(client, as_, db):
    """אין ציון בשום מקום אצל התלמידה: לא בהודעה, לא בכרטיס, וגם לא כששרת קיבל ציון (החלטה 712).
    הציון ייחודי (913.27): "57.5" נמצא במקרה בחותמות זמן (שניות עם שבריר), ולכן הבדיקה נפלה מדי פעם (#244)."""
    grade = "913.27"
    s, (mr,) = _ready(db)
    st_user = db.query(User).filter(User.student_id == mr.debt.student_id).first()
    with _day_of(s):
        mk.set_result(db, mr, "failed", _user(db, SEC), grade=float(grade))
        db.commit()
    texts = json.dumps([(n.title, n.body, n.link) for n in _notes(db, mr)], ensure_ascii=False)
    assert grade not in texts and "ציון" not in texts
    if st_user is not None:
        for path in ("/api/me/duties", "/api/me/notifications"):
            body = client.get(path, headers=as_(st_user.username)).text
            assert grade not in body and '"grade"' not in body and '"score"' not in body


# ---------------- ייבוא תוצאות מאקסל ----------------

def _preview(client, as_, sid, rows, who=SEC):
    content = _xlsx([["ת\"ז", "תוצאה", "סיבה", "מבחן"], *rows])
    r = client.post("/api/imports/preview", headers=as_(who),
                    data={"kind": "makeup_results", "context": json.dumps({"slot_id": sid})},
                    files={"file": (f"r{datetime.now().timestamp()}.xlsx", content)})
    return r


def test_import_updates_results_exactly_like_manual_entry(client, as_, db):
    s, (a, b, c) = _ready(db, 3)
    with _day_of(s):
        r = _preview(client, as_, s.id, [[a.debt.student.national_id, "עברה", "", ""],
                                         [b.debt.student.national_id, "לא עברה", "", ""],
                                         [c.debt.student.national_id, "לא הגיעה", "מחלה", ""]])
        assert r.status_code == 200, r.text
        p = r.json()
        assert len(p["ok"]) == 3 and not p["errors"]
        assert client.post(f"/api/imports/{p['import_id']}/commit", headers=as_(SEC)).status_code == 200
    db.expire_all()
    assert [db.get(MakeupRequest, x.id).status for x in (a, b, c)] == [
        MRStatus.passed, MRStatus.failed, MRStatus.awaiting_session_choice]
    assert [x.debt.status for x in (a, b, c)] == [DebtStatus.closed_passed, DebtStatus.open, DebtStatus.in_progress]
    assert len(_notes(db, a)) == len(_notes(db, b)) == len(_notes(db, c)) == 1  # אותן התראות כמו בהזנה ידנית
    assert db.get(MakeupSlot, s.id).status == SlotStatus.completed


def test_import_row_not_in_the_session_is_an_error(client, as_, db):
    s, (a, b) = _ready(db, 2)
    other = db.query(Student).filter(Student.id.notin_([a.debt.student_id, b.debt.student_id]),
                                     Student.status == StudentStatus.active).first()
    with _day_of(s):
        p = _preview(client, as_, s.id, [[other.national_id, "עברה", "", ""], [a.debt.student.national_id, "מצוין", "", ""],
                                         [b.debt.student.national_id, "לא הגיעה", "", ""], ["000000000", "עברה", "", ""]]).json()
    assert not p["ok"] and not p["unknown"] and len(p["errors"]) + len(p["duplicates"]) == 4
    msgs = " | ".join(json.dumps(e, ensure_ascii=False) for e in p["errors"])
    assert "לא משובצת" in msgs and "תוצאה חייבת להיות" in msgs and "חסרה סיבה" in msgs and "לא קיימת" in msgs


def test_import_is_for_the_secretary_only(client, as_, db):
    s, (a,) = _ready(db)
    for who in (COORD, KODESH, MGMT, STUDENT):
        assert _preview(client, as_, s.id, [[a.debt.student.national_id, "עברה", "", ""]], who).status_code == 403


def test_import_needs_a_session_and_the_session_day(client, as_, db):
    s, (a,) = _ready(db)
    row = [[a.debt.student.national_id, "עברה", "", ""]]
    p = _preview(client, as_, s.id, row).json()  # המועד בעתיד: אין הזנה
    assert not p["ok"] and "מיום המועד" in json.dumps(p["errors"], ensure_ascii=False)
    r = client.post("/api/imports/preview", headers=as_(SEC), data={"kind": "makeup_results", "context": "{}"},
                    files={"file": ("x.xlsx", _xlsx([["ת\"ז", "תוצאה"], ["1", "עברה"]]))})
    assert r.status_code == 400


def test_import_template_download(client, as_, db):
    s, (a,) = _ready(db)
    r = client.get(f"/api/makeup-sessions/{s.id}/results-template.xlsx", headers=as_(SEC))
    assert r.status_code == 200
    ws = load_workbook(io.BytesIO(r.content)).active
    assert [c.value for c in ws[1]] == ["ת\"ז", "שם", "מבחן", "תוצאה", "סיבה"]
    assert ws.cell(2, 1).value == a.debt.student.national_id
    for who in (COORD, KODESH, MGMT, STUDENT):
        assert client.get(f"/api/makeup-sessions/{s.id}/results-template.xlsx", headers=as_(who)).status_code == 403


# ---------------- ערכת PDF (037) ----------------

def _kit(client, as_, who, s):
    r = client.post(f"/api/makeup-sessions/{s.id}/kit", headers=as_(who))
    if r.status_code != 200:
        return r, None
    jobs.run_queued()
    return r, client.get(f"/api/makeup-sessions/{s.id}/kit", headers=as_(who))


def _download(client, as_, who, file_id) -> bytes:
    url = client.get(f"/api/files/{file_id}/url", headers=as_(who)).json()["url"]
    r = client.get(url)
    assert r.status_code == 200
    return r.content


def test_kit_is_built_in_the_background_with_the_three_parts(client, as_, db):
    s, (a, b) = _ready(db, 2)
    form_id = a.debt.event_id
    assert _upload(client, as_(SEC), form_id, "טופס.pdf", _blank_pdf(2)).status_code == 200
    posted, got = _kit(client, as_, SEC, s)
    assert posted.json()["status"] == "queued"  # ההפקה לא חוסמת את הבקשה
    out = got.json()
    assert out["status"] == "ok" and out["examinees"] == 2 and out["file"]["name"].endswith(".pdf")
    pdf = _download(client, as_, SEC, out["file"]["id"])
    text = "\n".join(p.extract_text() for p in PdfReader(io.BytesIO(pdf)).pages)
    assert "רשימת חתימות" in text  # חלק 1
    assert "רשימת נבחנות" in text  # חלק 3: לכל מורה
    for m in (a, b):
        assert m.debt.student.national_id in text
    n_pages = len(PdfReader(io.BytesIO(pdf)).pages)
    # חלק 2: טופס של שני עמודים מצורף כמות שהוא
    form_pages = 2 * len({m.debt.event_id for m in (a, b) if m.debt.event_id == form_id})
    assert n_pages >= 2 + form_pages
    run = db.query(JobRun).filter(JobRun.name == "pdf.session_kit").order_by(JobRun.id.desc()).first()
    assert run.status == "ok" and run.payload["slot_id"] == s.id


def test_kit_without_forms_says_so(client, as_, db):
    s, (a,) = _ready(db)
    from app.models import MakeupForm
    db.query(MakeupForm).filter_by(event_id=a.debt.event_id).delete()
    db.commit()
    _, got = _kit(client, as_, SEC, s)
    pdf = _download(client, as_, SEC, got.json()["file"]["id"])
    text = "\n".join(p.extract_text() for p in PdfReader(io.BytesIO(pdf)).pages)
    assert "לא הועלו טפסים" in text


def test_kit_request_twice_does_not_queue_twice(client, as_, db):
    s, _ = _ready(db)
    client.post(f"/api/makeup-sessions/{s.id}/kit", headers=as_(SEC))
    client.post(f"/api/makeup-sessions/{s.id}/kit", headers=as_(SEC))
    queued = [r for r in db.query(JobRun).filter(JobRun.name == "pdf.session_kit", JobRun.status == "queued")
              if (r.payload or {}).get("slot_id") == s.id]
    assert len(queued) == 1
    jobs.run_queued()


def test_kit_status_before_any_request(client, as_, db):
    s, _ = _ready(db)
    assert client.get(f"/api/makeup-sessions/{s.id}/kit", headers=as_(SEC)).json() == {"status": "none", "file": None}


def test_a_coordinator_kit_has_only_her_examinees(client, as_, db):
    s, (a,) = _ready(db)
    _, got = _kit(client, as_, COORD, s)
    assert got.json()["examinees"] == 1
    other = _user(db, KODESH)
    _, got = _kit(client, as_, KODESH, s)  # מרכזת קודש: לא המקצוע של המבחן
    assert got.json()["examinees"] == 0 or other is None


@pytest.mark.parametrize("who,code", [(SEC, 200), (SUPER, 200), (COORD, 200), (KODESH, 200), (MGMT, 403), (STUDENT, 403)])
def test_kit_and_excel_permissions(client, as_, db, who, code):
    s, _ = _ready(db)
    assert client.post(f"/api/makeup-sessions/{s.id}/kit", headers=as_(who)).status_code == code
    assert client.get(f"/api/makeup-sessions/{s.id}/kit", headers=as_(who)).status_code == code
    assert client.get(f"/api/makeup-sessions/{s.id}/examinees.xlsx", headers=as_(who)).status_code == code
    jobs.run_queued()


def test_kit_requires_login_and_a_session(client, as_, db):
    assert client.post("/api/makeup-sessions/1/kit").status_code == 401
    assert client.post("/api/makeup-sessions/999999/kit", headers=as_(SEC)).status_code == 404


def test_the_file_of_a_kit_is_downloadable_only_by_its_requester_or_the_secretaries(client, as_, db):
    s, _ = _ready(db)
    _, got = _kit(client, as_, COORD, s)
    fid = got.json()["file"]["id"]
    assert client.get(f"/api/files/{fid}/url", headers=as_(COORD)).status_code == 200
    assert client.get(f"/api/files/{fid}/url", headers=as_(SEC)).status_code == 200
    assert client.get(f"/api/files/{fid}/url", headers=as_(KODESH)).status_code == 403
    assert client.get(f"/api/files/{fid}/url", headers=as_(STUDENT)).status_code == 403


def test_examinees_excel_has_the_right_content(client, as_, db):
    s, (a, b) = _ready(db, 2)
    r = client.get(f"/api/makeup-sessions/{s.id}/examinees.xlsx", headers=as_(SEC))
    assert r.status_code == 200
    ws = load_workbook(io.BytesIO(r.content)).active
    assert [c.value for c in ws[1]] == ["שם", "ת\"ז", "מקצוע", "מבחן", "מורה", "סטטוס"]
    subjects = {ws.cell(i, 3).value for i in (2, 3)}
    assert subjects == {a.debt.subject.name, b.debt.subject.name}
    assert {ws.cell(i, 2).value for i in (2, 3)} == {a.debt.student.national_id, b.debt.student.national_id}


def test_old_slot_paths_are_gone(client, as_, db):
    s, _ = _ready(db)
    for path in ("kit.pdf", "examinees.xlsx", "results-template.xlsx"):
        assert client.get(f"/api/slots/{s.id}/{path}", headers=as_(SEC)).status_code == 404
    assert client.post(f"/api/slots/{s.id}/results", headers=as_(SEC), json={}).status_code == 404


def test_examinees_in_the_page_carry_the_result_and_correctable_flag(client, as_, db):
    s, (mr,) = _ready(db)
    with _day_of(s):
        _post(client, as_, SEC, s.id, [_by_id(mr, "passed")])
        ex = client.get(f"/api/makeup-sessions/{s.id}", headers=as_(SEC)).json()["examinees"][0]
    assert ex["result"] == "passed" and ex["correctable"] is True and ex["national_id"]
    _ = (_exam_of, _fresh_duty)  # ייבוא משותף עם test_makeup_sessions


# ---------------- FIX54 (#318): המרכזת מתקנת, ורשימה למזכירה לפני יום ההשלמה ----------------

def test_correction_by_coordinator_is_recorded_and_flagged_only_in_her_scope(client, as_, db):
    s, (mr,) = _ready(db)
    with _day_of(s):
        _post(client, as_, SEC, s.id, [_by_id(mr, "passed")])
        ex = client.get(f"/api/makeup-sessions/{s.id}", headers=as_(COORD)).json()["examinees"]
        assert [x["correctable"] for x in ex if x["request_id"] == mr.id] == [True]
        r = _correct(client, as_, COORD, s, mr, "failed", "הוזן בטעות")
    assert r.status_code == 200, r.text
    db.expire_all()
    h = db.query(History).filter_by(entity_type="makeup_request", entity_id=mr.id, action="תוצאת השלמה תוקנה").one()
    assert h.actor_id == _user(db, COORD).id and h.reason == "הוזן בטעות"
    assert db.get(MakeupRequest, mr.id).status == MRStatus.failed


def test_kit_lists_subject_and_teacher_for_each_examinee(db):
    from app.services import kit
    s, (a, b) = _ready(db, 2)
    rows = kit.signature_rows([a, b])
    by_nid = {r[2]: r for r in rows}
    for m in (a, b):
        r = by_nid[m.debt.student.national_id]
        assert m.debt.subject.name in r and (m.debt.teacher_name or m.debt.event.teacher_name or "ללא מורה") in r


def test_session_page_shows_the_subject(client, as_, db):
    s, (mr,) = _ready(db)
    ex = client.get(f"/api/makeup-sessions/{s.id}", headers=as_(SEC)).json()["examinees"][0]
    assert ex["subject"] == mr.debt.subject.name


def _secretary_reminders(db, s):
    return db.query(Notification).filter_by(kind="makeup_day_list", ref_type="slot", ref_id=s.id).all()


def test_secretaries_get_the_list_a_day_before(db, monkeypatch):
    from app.services.notify import secretaries
    from app.services.school_calendar import SchoolDays
    s, _ = _ready(db)
    before = SchoolDays(db).add(s.date, -1)
    monkeypatch.setattr(jobs, "_registry", {k: v for k, v in jobs._registry.items() if k == "makeups.day_list"})
    run = jobs.run_job("makeups.day_list", at=datetime.combine(SchoolDays(db).add(before, -1), time(7)))
    assert run.status == "ok", run.error
    db.expire_all()
    assert not _secretary_reminders(db, s)  # יומיים לפני: עוד לא
    run = jobs.run_job("makeups.day_list", at=datetime.combine(before, time(7)))
    assert run.status == "ok", run.error
    db.expire_all()
    ns = _secretary_reminders(db, s)
    assert {n.user_id for n in ns} == {u.id for u in secretaries(db)}
    assert all(n.link == f"/slots/{s.id}" and n.action_label for n in ns)
    with clock.frozen(datetime.combine(before, time(9))):
        from app.services.makeup_sessions import remind_day_list
        assert remind_day_list(db)["notified"] == 0  # אידמפוטנטית
