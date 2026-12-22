"""מחזור החיים של חובת השלמה (#152, M1): יצירה באישור רשימה (023), ביטול בתיקון סטטוס (024),
סגירה ידנית (025) ודוח חובות ותיקות (049). אפיון עסקי §7.1.2, טכנולוגי §5.6, §10.2, UML §10.4, §12."""
from datetime import datetime, time, timedelta
from io import BytesIO

import pytest
from openpyxl import load_workbook

from app.clock import now, today
from app.models import (
    AttStatus, CallPref, Debt, DebtReason, DebtStatus, Event, EventParticipant, EventStatus,
    History, MakeupRequest, MakeupSlot, MRStatus, Notification, Student, Subject, User, VoiceCall, VoiceCallItem, VoiceCallStatus,
)
from app.services import after_exam as ae
from app.services import app_settings, bus
from app.services import makeup as mk
from app.services import makeup_placement as placement
from app.services.util import heb_date

COORD, OTHER_COORD, KODESH, SEC, SUPER, MGMT, STUDENT = "miriam", "chana", "bracha", "sara", "rivka", "leah", "talmida"


def _user(db, username) -> User:
    return db.query(User).filter_by(username=username).one()


def _subject_of(db, username) -> Subject:
    return db.query(Subject).filter_by(coordinator_id=_user(db, username).id).order_by(Subject.id).first()


@pytest.fixture()
def tx(db):
    """בדיקה שכותבת רק בטרנזקציה שלה – מתבטלת בסוף."""
    yield db
    db.rollback()


def _new_exam(db, coordinator=COORD, n=5, days_ago=3) -> Event:
    """מבחן חדש שעבר, במקצוע של המרכזת, עם n משתתפות שאין להן עוד חובה בו."""
    subj = _subject_of(db, coordinator)
    owner = _user(db, coordinator)
    students = (db.query(Student).filter(Student.status == "active").order_by(Student.id).limit(n).all())
    assert len(students) == n
    e = Event(type="internal_exam", title=f"מבחן בדיקה {subj.name}", subject_id=subj.id, group_type="specialization",
              group_id=subj.specialization_id, date=today() - timedelta(days=days_ago), time=time(9, 0),
              teacher_name="המורה לבדיקה", owner_id=owner.id, status=EventStatus.published)
    db.add(e)
    db.flush()
    for s in students:
        db.add(EventParticipant(event_id=e.id, student_id=s.id))
    db.flush()
    db.refresh(e)
    return e


def _approved_exam(db, statuses: list[AttStatus], coordinator=COORD) -> tuple[Event, list[Student]]:
    """מבחן שהתוצאות שלו סופיות (U1): שלב 1 – נכחה / נעדרה, שלב 2 – רשימת מי שלא עברה.
    "נכחה" ו"עברה" שניהן נכחו ולא ברשימה (אחרי שלב 2 – "עברה"). "טרם הוזן" – משתתפת שנוספה אחרי ההזנה."""
    e = _new_exam(db, coordinator, n=len(statuses))
    coord = _user(db, coordinator)
    sids = sorted(p.student_id for p in e.participants)
    late = {sid for sid, st in zip(sids, statuses) if st == AttStatus.not_entered}
    for p in list(e.participants):
        if p.student_id in late:
            e.participants.remove(p)
    db.flush()
    for sid, st in zip(sids, statuses):
        if sid not in late:
            ae.set_attendance(db, e, sid, AttStatus.absent if st == AttStatus.absent else AttStatus.present,
                              coord, "manual")
    ae.mark_list_pending(db, e)
    ae.enter_failed(db, e, {sid for sid, st in zip(sids, statuses) if st == AttStatus.failed}, coord)
    for sid in late:
        db.add(EventParticipant(event_id=e.id, student_id=sid))
    db.flush()
    db.refresh(e)
    return e, [db.get(Student, sid) for sid in sids]


def _duties(db, e: Event, student: Student | None = None) -> list[Debt]:
    q = db.query(Debt).filter(Debt.event_id == e.id)
    if student is not None:
        q = q.filter(Debt.student_id == student.id)
    return q.order_by(Debt.id).all()


def _notes(db, kind: str, *, student: Student | None = None, user: User | None = None) -> list[Notification]:
    q = db.query(Notification).filter(Notification.kind == kind)
    q = q.filter(Notification.student_id == student.id) if student else q.filter(Notification.user_id == user.id)
    return q.all()


# ---------------- 023: יצירה באישור רשימה ----------------

def test_list_approval_creates_open_duty_for_each_absent_and_failed(tx):
    e, (absent, failed, present, passed, not_entered) = _approved_exam(
        tx, [AttStatus.absent, AttStatus.failed, AttStatus.present, AttStatus.passed, AttStatus.not_entered])
    by_student = {d.student_id: d for d in _duties(tx, e)}
    assert set(by_student) == {absent.id, failed.id}
    assert by_student[absent.id].reason == DebtReason.absent
    assert by_student[failed.id].reason == DebtReason.failed
    # "לא עברה" משובצת אוטומטית (M4, החלטה 318), ולכן כבר "בתהליך"
    assert by_student[absent.id].status == DebtStatus.open
    assert by_student[failed.id].status == DebtStatus.in_progress
    for d in by_student.values():
        # מקושרת לתלמידה ולמבחן, עם מקצוע, תאריך (של המבחן), מורה והתמחות (עסקי §7.1.2)
        assert (d.subject_id, d.teacher_name, d.event.date) == (e.subject_id, "המורה לבדיקה", e.date)
        assert d.specialization_id == e.subject.specialization_id


def test_list_approval_notifies_each_student_that_got_a_duty(tx):
    e, (absent, failed, present) = _approved_exam(tx, [AttStatus.absent, AttStatus.failed, AttStatus.present])
    for st in (absent, failed):
        # "לא עברה": ההודעה יוצאת מהשיבוץ האוטומטי – "שובצת" או "עוד אין יום" (M4, החלטה 318)
        notes = [n for kind in ("debt_new", "assigned") for n in _notes(tx, kind, student=st) if e.title in n.title]
        assert len(notes) == 1 and notes[0].link == "/me/makeups"
    assert not [n for n in _notes(tx, "debt_new", student=present) if e.title in n.title]


def test_list_approval_again_does_not_duplicate_duties(tx):
    e, _ = _approved_exam(tx, [AttStatus.absent, AttStatus.failed])
    before = [d.id for d in _duties(tx, e)]
    # אותו אירוע שוב (למשל שליחה חוזרת): המאזין אידמפוטנטי (§5.6)
    bus.publish(tx, bus.AttendanceListApproved(event=e, results=ae.results_for(tx, e), actor=None))
    tx.flush()
    assert [d.id for d in _duties(tx, e)] == before
    with pytest.raises(Exception):
        ae.enter_failed(tx, e, set(), _user(tx, COORD))  # רשימת מי שלא עברה פעם שנייה נחסמת


def test_absent_opens_a_duty_immediately_without_approval(tx):
    """U1 (הצעת אפיון 18.12 §4): "לא עשתה מבחן" לא מחכה לאישור – החובה נפתחת כשהמזכירה מזינה נוכחות,
    ותיקון ל"נכחה" מבטל אותה. הזנה ראשונה היא לא תיקון: המרכזת לא מקבלת עליה הודעה."""
    e = _new_exam(tx, n=2)
    coord = _user(tx, COORD)
    sid = sorted(p.student_id for p in e.participants)[0]
    ae.set_attendance(tx, e, sid, AttStatus.absent, coord, "manual")
    tx.flush()
    (d,) = _duties(tx, e)
    assert (d.status, d.reason) == (DebtStatus.open, DebtReason.absent)
    assert not [n for n in _notes(tx, "debt_new", user=coord) if e.title in n.title]
    ae.set_attendance(tx, e, sid, AttStatus.present, coord, "manual")
    tx.flush()
    tx.refresh(d)
    assert d.status == DebtStatus.cancelled


# ---------------- 024: ביטול בתיקון סטטוס ----------------

def test_att_status_is_the_single_reader_of_attendance_status(tx):
    """החלטה 300: המודול קורא את הסטטוס של תוצאה רק דרך _att_status, שקוראת את outcome של A1."""
    e, _ = _approved_exam(tx, [AttStatus.failed])
    r = ae.results_for(tx, e)[0]
    assert mk._att_status(r) == AttStatus.failed


def test_correction_cancels_duty_with_reason_and_notifies_student_and_coordinator(tx):
    e, (st,) = _approved_exam(tx, [AttStatus.absent])
    (d,) = _duties(tx, e)
    coord = _user(tx, COORD)
    ae.set_attendance(tx, e, st.id, AttStatus.passed, coord, "manual")
    tx.flush()
    assert d.status == DebtStatus.cancelled
    assert d.close_reason == "תיקון סטטוס במבחן המקורי: נעדרה ← עברה"
    assert d.closed_by_id == coord.id
    assert [n.body for n in _notes(tx, "debt_cancelled", student=st) if e.title in n.title] == [d.close_reason]
    assert [n for n in _notes(tx, "debt_cancelled", user=coord) if e.title in n.title]
    h = tx.query(History).filter_by(entity_type="debt", entity_id=d.id).order_by(History.id.desc()).first()
    assert h.reason == d.close_reason


def test_correction_cancels_placement_and_call(tx):
    """BR-15: ביטול מדורג – בקשה פעילה, שיבוץ וצינתוק."""
    e, (st,) = _approved_exam(tx, [AttStatus.absent])
    (d,) = _duties(tx, e)
    # צינתוק אחד לתלמידה (החלטה 1101): צינתוק שבדיקות אחרות השאירו לה היה מצרף אליו את המבחן
    tx.query(VoiceCall).filter_by(student_id=st.id, status=VoiceCallStatus.planned).update(
        {"status": VoiceCallStatus.cancelled})
    coord, sara = _user(tx, COORD), _user(tx, SEC)
    slot = MakeupSlot(date=today() + timedelta(days=10), time=time(10, 0), created_by_id=sara.id)
    slot.subjects = [e.subject]
    tx.add(slot)
    tx.flush()
    mr = placement.request_makeup(tx, d, slot, "מחלה", None, sara)
    mr.call_pref = CallPref.one_day
    placement.decide(tx, [mr], coord, True, None)
    tx.flush()  # SessionLocal בלי autoflush
    assert mr.status == MRStatus.placed
    assert tx.query(VoiceCallItem).filter_by(request_id=mr.id, cancelled=False).count() == 1
    call_id = tx.query(VoiceCallItem).filter_by(request_id=mr.id).one().call_id
    ae.set_attendance(tx, e, st.id, AttStatus.passed, coord, "manual")
    tx.flush()
    assert (d.status, mr.status) == (DebtStatus.cancelled, MRStatus.cancelled)
    assert tx.query(VoiceCallItem).filter_by(request_id=mr.id, cancelled=False).count() == 0
    assert mr not in mk.slot_examinees(tx, slot)
    tx.flush()
    assert tx.get(VoiceCall, call_id).status == VoiceCallStatus.cancelled  # נשאר בלי מבחנים פעילים – בוטל


def test_correction_cancels_pending_request_and_slot_change(tx):
    """בקשה שממתינה לאישור המרכזת (M4), ובקשת החלפת יום שממתינה – מתבטלות עם החובה."""
    sara, coord = _user(tx, SEC), _user(tx, COORD)
    e1, (st1,) = _approved_exam(tx, [AttStatus.absent])
    (d1,) = _duties(tx, e1)
    slot = MakeupSlot(date=today() + timedelta(days=12), time=time(10, 0), created_by_id=sara.id)
    slot.subjects = [e1.subject]
    tx.add(slot)
    tx.flush()
    mr1 = placement.request_makeup(tx, d1, slot, "מחלה", None, sara)
    ae.set_attendance(tx, e1, st1.id, AttStatus.passed, coord, "manual")
    tx.flush()
    assert mr1.status == MRStatus.cancelled

    e2, (st2,) = _approved_exam(tx, [AttStatus.absent])
    (d2,) = _duties(tx, e2)
    slot.subjects = [e1.subject, e2.subject]
    other = MakeupSlot(date=today() + timedelta(days=13), time=time(10, 0), created_by_id=sara.id)
    other.subjects = [e2.subject]
    tx.add(other)
    tx.flush()
    mr2 = placement.request_makeup(tx, d2, slot, "מחלה", None, sara)
    placement.decide(tx, [mr2], coord, True, None)
    placement.pick(tx, mr2, other, sara)
    sc = placement.pending_change(tx, mr2)
    ae.set_attendance(tx, e2, st2.id, AttStatus.passed, coord, "manual")
    tx.flush()
    assert (mr2.status, sc.status) == (MRStatus.cancelled, "cancelled")


def test_reverse_correction_creates_a_new_duty_and_notifies(tx):
    e, (st,) = _approved_exam(tx, [AttStatus.passed])
    assert _duties(tx, e) == []
    coord = _user(tx, COORD)
    ae.set_attendance(tx, e, st.id, AttStatus.failed, coord, "manual")
    tx.flush()
    (d,) = _duties(tx, e)
    assert (d.status, d.reason) == (DebtStatus.in_progress, DebtReason.failed)  # שיבוץ אוטומטי (M4)
    assert [n for kind in ("debt_new", "assigned") for n in _notes(tx, kind, student=st) if e.title in n.title]
    assert [n for n in _notes(tx, "debt_new", user=coord) if e.title in n.title]


def test_cancel_then_reverse_correction_gives_a_fresh_duty(tx):
    e, (st,) = _approved_exam(tx, [AttStatus.absent])
    coord = _user(tx, COORD)
    ae.set_attendance(tx, e, st.id, AttStatus.passed, coord, "manual")
    ae.set_attendance(tx, e, st.id, AttStatus.failed, coord, "manual")
    tx.flush()
    first, second = _duties(tx, e)
    assert (first.status, second.status, second.reason) == (DebtStatus.cancelled, DebtStatus.in_progress, DebtReason.failed)


def test_absent_to_failed_keeps_the_duty_and_updates_reason(tx):
    """החלטה 301: עדיין חייבת – אותה חובה (והבקשה שכבר נפתחה), רק העילה מתעדכנת."""
    e, (st,) = _approved_exam(tx, [AttStatus.absent])
    (d,) = _duties(tx, e)
    mr = mk.open_requests(tx, [d], _user(tx, SEC))[0]
    ae.set_attendance(tx, e, st.id, AttStatus.failed, _user(tx, COORD), "manual")
    tx.flush()
    assert _duties(tx, e) == [d]
    assert (d.status, d.reason, mr.status) == (DebtStatus.in_progress, DebtReason.failed, MRStatus.awaiting_eligibility)
    assert tx.query(History).filter_by(entity_type="debt", entity_id=d.id).filter(
        History.action.like("עילת החובה עודכנה%")).count() == 1


def test_correction_does_not_reopen_or_cancel_a_closed_duty(tx):
    e, (st,) = _approved_exam(tx, [AttStatus.absent])
    (d,) = _duties(tx, e)
    coord = _user(tx, COORD)
    mk.close_manually(tx, d, coord, None, "exemption")
    ae.set_attendance(tx, e, st.id, AttStatus.passed, coord, "manual")
    ae.set_attendance(tx, e, st.id, AttStatus.absent, coord, "manual")
    tx.flush()
    assert _duties(tx, e) == [d] and d.status == DebtStatus.closed_manual


def test_cancellation_publishes_duty_closed_extension_point(tx):
    """נקודת ההרחבה (החלטה 303): ביטול שולח DutyClosed עם status=cancelled."""
    seen = []

    def listener(db, ev):
        seen.append((ev.debt.id, ev.debt.status))
    bus.subscribe(bus.DutyClosed)(listener)
    try:
        e, (st,) = _approved_exam(tx, [AttStatus.absent])
        (d,) = _duties(tx, e)
        ae.set_attendance(tx, e, st.id, AttStatus.passed, _user(tx, COORD), "manual")
    finally:
        bus._subs[bus.DutyClosed].remove(listener)
    assert seen == [(d.id, DebtStatus.cancelled)]


# ---------------- 025: סגירה ידנית ----------------

def _committed_duty(db, coordinator=COORD) -> Debt:
    e, (st,) = _approved_exam(db, [AttStatus.absent], coordinator)
    (d,) = _duties(db, e)
    db.commit()
    return d


def test_coordinator_closes_duty_with_preset_reason(client, as_, db):
    d = _committed_duty(db)
    r = client.post(f"/api/duties/{d.id}/close", headers=as_(COORD), json={"kind": "alternative_work",
                                                                          "reason": "הגישה עבודה על ספר שמואל"})
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "closed_manual"
    db.expire_all()
    d = db.get(Debt, d.id)
    assert d.status == DebtStatus.closed_manual
    assert d.close_reason == "עבודה חלופית: הגישה עבודה על ספר שמואל"
    assert d.closed_by_id == _user(db, COORD).id
    h = db.query(History).filter_by(entity_type="debt", entity_id=d.id).order_by(History.id.desc()).first()
    assert h.action == "סטטוס חובה: נסגרה ידנית" and h.reason == d.close_reason
    assert h.actor_id == _user(db, COORD).id and h.new_value["close_kind"] == "alternative_work"


def test_exemption_without_details_is_enough(client, as_, db):
    d = _committed_duty(db)
    r = client.post(f"/api/duties/{d.id}/close", headers=as_(COORD), json={"kind": "exemption"})
    assert r.status_code == 200, r.text
    db.expire_all()
    assert db.get(Debt, d.id).close_reason == "פטור"


@pytest.mark.parametrize("body", [{"kind": "other", "reason": "  "}, {"kind": "other"}, {"reason": ""}, {}])
def test_free_text_reason_is_required(client, as_, db, body):
    d = _committed_duty(db)
    r = client.post(f"/api/duties/{d.id}/close", headers=as_(COORD), json=body)
    assert r.status_code == 400
    db.expire_all()
    assert db.get(Debt, d.id).status == DebtStatus.open


def test_unknown_close_kind_is_rejected(client, as_, db):
    d = _committed_duty(db)
    assert client.post(f"/api/duties/{d.id}/close", headers=as_(COORD), json={"kind": "x", "reason": "a"}).status_code == 422
    with pytest.raises(Exception):
        mk.close_manually(db, d, _user(db, COORD), "a", "x")
    db.rollback()


def test_closing_a_closed_duty_is_409(client, as_, db):
    d = _committed_duty(db)
    assert client.post(f"/api/duties/{d.id}/close", headers=as_(COORD), json={"kind": "exemption"}).status_code == 200
    assert client.post(f"/api/duties/{d.id}/close", headers=as_(COORD), json={"kind": "exemption"}).status_code == 409


def test_manual_close_cancels_active_request(client, as_, db):
    d = _committed_duty(db)
    mr = mk.open_requests(db, [d], _user(db, SEC))[0]
    db.commit()
    r = client.post(f"/api/duties/{d.id}/close", headers=as_(COORD), json={"kind": "other", "reason": "עזבה את המגמה"})
    assert r.status_code == 200, r.text
    db.expire_all()
    assert db.get(MakeupRequest, mr.id).status == MRStatus.cancelled
    assert db.get(Debt, d.id).close_reason == "עזבה את המגמה"


def test_legacy_close_path_still_works(client, as_, db):
    d = _committed_duty(db)
    r = client.post(f"/api/debts/{d.id}/close", headers=as_(COORD), json={"reason": "פטור מהמנהלת"})
    assert r.status_code == 200, r.text


def test_close_missing_duty_is_404(client, as_):
    assert client.post("/api/duties/99999999/close", headers=as_(COORD), json={"kind": "exemption"}).status_code == 404


@pytest.mark.parametrize("who", [STUDENT, COORD, OTHER_COORD, KODESH, SEC, SUPER, MGMT, "esther"])
def test_only_the_subject_coordinator_can_close(client, as_, db, who):
    """רק מרכזת המקצוע. מרכזת אחרת, מזכירה (גם מרכזת-ומזכירה), הנהלה ותלמידה – 403."""
    d = _committed_duty(db)
    r = client.post(f"/api/duties/{d.id}/close", headers=as_(who), json={"kind": "exemption"})
    assert r.status_code == (200 if who == COORD else 403), r.text
    db.expire_all()
    assert db.get(Debt, d.id).status == (DebtStatus.closed_manual if who == COORD else DebtStatus.open)


# ---------------- 049: דוח חובות ותיקות ----------------

def test_months_before_uses_calendar_months():
    assert mk.months_before(datetime(2026, 5, 31, 8, 0), 3) == datetime(2026, 2, 28, 8, 0)
    assert mk.months_before(datetime(2028, 5, 31), 3) == datetime(2028, 2, 29)
    assert mk.months_before(datetime(2026, 1, 15), 2) == datetime(2025, 11, 15)
    assert mk.months_before(datetime(2026, 1, 15), 0) == datetime(2026, 1, 15)


def _aged_duties(db) -> dict[str, Debt]:
    """שלוש חובות חדשות במקצוע של מרים: ותיקה, חדשה, וותיקה שנסגרה. ואחת ותיקה במקצוע של חנה."""
    out = {}
    e, students = _approved_exam(db, [AttStatus.absent, AttStatus.failed, AttStatus.absent])
    old, recent, closed = _duties(db, e)
    e2, _ = _approved_exam(db, [AttStatus.absent], OTHER_COORD)
    (foreign,) = _duties(db, e2)
    old.created_at = mk.months_before(now(), 3) - timedelta(days=1)
    recent.created_at = mk.months_before(now(), 2) - timedelta(days=1)
    closed.created_at = foreign.created_at = mk.months_before(now(), 4)
    mk.close_manually(db, closed, _user(db, COORD), None, "exemption")
    db.commit()
    out.update(old=old, recent=recent, closed=closed, foreign=foreign)
    return out


def test_old_duties_report_lists_only_open_duties_older_than_setting(client, as_, db):
    d = _aged_duties(db)
    res = client.get("/api/reports/old-debts", headers=as_(SEC)).json()
    ids = {r["id"] for r in res["rows"]}
    assert res["months"] == 3
    assert {d["old"].id, d["foreign"].id} <= ids
    assert d["recent"].id not in ids and d["closed"].id not in ids
    row = next(r for r in res["rows"] if r["id"] == d["old"].id)
    assert {"student", "subject", "reason", "date", "status", "home_class"} <= set(row)
    assert (row["reason"], row["status"]) == ("נעדרה", "פתוחה")


def test_old_duties_threshold_comes_from_settings(client, as_, db):
    d = _aged_duties(db)
    sup = _user(db, SUPER)
    try:
        app_settings.set_value(db, "makeups.old_duty_months", 1, sup)
        db.commit()
        res = client.get("/api/reports/old-debts", headers=as_(SEC)).json()
        assert res["months"] == 1 and d["recent"].id in {r["id"] for r in res["rows"]}
    finally:
        app_settings.set_value(db, "makeups.old_duty_months", 3, sup)
        db.commit()


def test_coordinator_sees_only_her_subjects_in_old_duties(client, as_, db):
    d = _aged_duties(db)
    rows = client.get("/api/reports/old-debts", headers=as_(COORD)).json()["rows"]
    mine = {s.name for s in db.query(Subject).filter_by(coordinator_id=_user(db, COORD).id)}
    assert d["old"].id in {r["id"] for r in rows} and d["foreign"].id not in {r["id"] for r in rows}
    assert all(r["subject"] in mine for r in rows)
    # גם כשמבקשת במפורש מקצוע אחר – ריק
    other = d["foreign"].subject_id
    assert client.get(f"/api/reports/old-debts?subject_id={other}", headers=as_(COORD)).json()["rows"] == []
    assert client.get(f"/api/reports/old-debts?subject_id={other}", headers=as_(SEC)).json()["rows"]


@pytest.mark.parametrize("who,code,sees_all", [(SEC, 200, True), (MGMT, 200, True), (STUDENT, 403, False)])
def test_old_duties_report_permissions_per_role(client, as_, db, who, code, sees_all):
    """הרשאות בשרת לכל תפקיד (§15.3): מזכירות והנהלה – כל המוסד; תלמידה – אסור."""
    d = _aged_duties(db)
    r = client.get("/api/reports/old-debts", headers=as_(who))
    assert r.status_code == code
    if sees_all:
        assert {d["old"].id, d["foreign"].id} <= {row["id"] for row in r.json()["rows"]}


def test_old_duties_filter_by_subject_and_home_class(client, as_, db):
    d = _aged_duties(db)
    subj = d["old"].subject_id
    rows = client.get(f"/api/reports/old-debts?subject_id={subj}", headers=as_(SEC)).json()["rows"]
    assert rows and all(db.get(Debt, r["id"]).subject_id == subj for r in rows)
    hc = d["old"].student.home_class_id
    rows = client.get(f"/api/reports/old-debts?home_class_id={hc}", headers=as_(SEC)).json()["rows"]
    assert d["old"].id in {r["id"] for r in rows}
    assert all(db.get(Debt, r["id"]).student.home_class_id == hc for r in rows)


def test_old_duties_excel_export_is_scoped(client, as_, db):
    d = _aged_duties(db)
    r = client.get("/api/reports/old-debts?export=true", headers=as_(COORD))
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("application/vnd.openxmlformats")
    ws = load_workbook(BytesIO(r.content)).active
    rows = list(ws.iter_rows(values_only=True))
    assert rows[0][:3] == ("תלמידה", "כיתה", "מקצוע")
    expected = client.get("/api/reports/old-debts", headers=as_(COORD)).json()["rows"]
    assert len(rows) - 1 == len(expected)
    assert d["foreign"].event.title not in {row[3] for row in rows[1:]}
    # תאריך המבחן ותאריך היצירה: עמודה עברית ועמודה לועזית (תאריך אמיתי) לכל אחד (FIX80)
    assert rows[0][4:8] == ("תאריך המבחן (עברי)", "תאריך המבחן (לועזי)", "סיבה", "נוצרה (עברי)")
    assert len(rows) > 1
    for row in rows[1:]:
        assert row[4] == heb_date(row[5].date()) and row[7] == heb_date(row[8].date())


def test_report_list_ids_are_unique(client, as_, db):
    rows = client.get("/api/reports/old-debts", headers=as_(SEC)).json()["rows"]
    assert len({r["id"] for r in rows}) == len(rows)
