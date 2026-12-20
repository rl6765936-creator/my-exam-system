"""בוגרות (G1, #164): מעבר מרוכז, פרטי קשר, תזכורת חצי-שנתית ותעודה.

אפיון עסקי §7.1.9, §7.2.5; טכנולוגי §4.6, §6; UML §10.6.

כל בדיקה רצה בטרנזקציה אחת שמתבטלת בסוף (גם דרך ה-API: ה-commit של נקודת הקצה הוא savepoint בלבד),
כך שנתוני הדמו המשותפים לא משתנים.
"""
import uuid
from datetime import datetime, time, timedelta

import pytest
from sqlalchemy.orm import Session

from app import clock
from app.db import engine, get_db
from app.main import app
from app.models import (
    Debt, DebtReason, DebtStatus, Event, EventStatus, GradReminder, GradReminderRecipient, GradStatus, History,
    InvalidMakeupTransition,
    MakeupRequest, MRStatus, Notification, Student, StudentStatus, Subject, User,
)
from app.services import graduates as gr
from app.services import makeup as mk
from app.services import notify as notify_mod
from app.services.school_calendar import school_year_bounds
from app.services.util import with_check_digit

STUDENT, COORD, KODESH, SEC, SUPER, MGMT = "talmida", "miriam", "bracha", "sara", "rivka", "hanhala"
ALL = (STUDENT, COORD, KODESH, SEC, SUPER, MGMT)
WRITERS = {SEC, SUPER}  # מזכירת-על נחשבת מזכירה


@pytest.fixture()
def iso():
    """סשן על חיבור עם טרנזקציה חיצונית: commit בקוד הוא savepoint, והכול מתבטל בסוף. ה-API משתמש בו."""
    conn = engine.connect()
    outer = conn.begin()
    s = Session(bind=conn, join_transaction_mode="create_savepoint")
    app.dependency_overrides[get_db] = lambda: s
    try:
        yield s
    finally:
        app.dependency_overrides.pop(get_db, None)
        s.close()
        outer.rollback()
        conn.close()


@pytest.fixture()
def sent(monkeypatch):
    """מה יצא במייל ובשיחה (בלי לשלוח באמת)."""
    out: list[tuple[str, str | None, str]] = []
    monkeypatch.setattr(notify_mod, "send_email", lambda db, to, subject, *a, **kw: out.append(("email", to, subject)))
    monkeypatch.setattr(notify_mod, "place_call", lambda db, phone, text, **kw: out.append(("call", phone, text)))
    return out


def _user(db, username) -> User:
    return db.query(User).filter_by(username=username).one()


def _finishing_student(db, n_debts=1, graduation_year=None) -> tuple[Student, list[Debt]]:
    """תלמידה פעילה שמסיימת השנה, עם n חובות פתוחים (כל חובה על מבחן חדש משלה)."""
    _, end = school_year_bounds(clock.today())
    tag = str(uuid.uuid4().int)[:7]
    st = Student(first_name="בוגרת", last_name=f"בדיקה {tag}", national_id=with_check_digit("3" + tag),
                 phone=f"050{tag}", email=f"grad{tag}@example.org", graduation_year=graduation_year or end.year)
    db.add(st)
    db.flush()
    owner = _user(db, COORD)
    subj = db.query(Subject).filter_by(coordinator_id=owner.id).order_by(Subject.id).first()
    debts = []
    for i in range(n_debts):
        e = Event(type="internal_exam", title=f"מבחן בוגרות {i}", subject_id=subj.id, group_type="specialization",
                  group_id=subj.specialization_id, date=clock.today() - timedelta(days=30 + i), time=time(9, 0),
                  teacher_name="מורה", owner_id=owner.id, status=EventStatus.published)
        db.add(e)
        db.flush()
        d = Debt(student_id=st.id, event_id=e.id, reason=DebtReason.absent, subject_id=subj.id,
                 status=DebtStatus.open)
        db.add(d)
        debts.append(d)
    db.flush()
    return st, debts


def _graduate(db, n_debts=1) -> tuple[Student, list[Debt]]:
    st, debts = _finishing_student(db, n_debts)
    gr.make_graduates(db, [st.id], _user(db, SEC))
    return st, debts


def _close(db, d: Debt):
    mk.set_debt_status(db, d, DebtStatus.closed_manual, _user(db, COORD), "פטור")


def _fresh_reminder(db) -> GradReminder:
    """תזכורת מוכנה בתאריך פנוי (date ייחודי בטבלה)."""
    d = clock.today() + timedelta(days=3)
    while db.query(GradReminder).filter_by(date=d).first():
        d += timedelta(days=1)
    rem = GradReminder(date=d)
    db.add(rem)
    db.flush()
    return rem


# ---------------- הרשאות: כל נקודות הקצה למזכירות בלבד ----------------

@pytest.mark.parametrize("who", ALL)
def test_permissions_all_endpoints(client, as_, iso, who):
    st, _ = _graduate(iso)
    rem = _fresh_reminder(iso)
    calls = [
        ("get", "/api/graduates", None),
        ("get", "/api/graduates/suggested", None),
        ("get", "/api/graduates/reminders", None),
        ("post", "/api/graduates/transition", {"ids": [st.id]}),  # מזכירה: 400 (כבר בוגרת)
        ("patch", f"/api/graduates/{st.id}", {"phone": "0509999999", "email": None}),
        ("post", f"/api/graduates/{st.id}/certificate", None),  # מזכירה: 400 (לא ממתינה לתעודה)
        ("post", f"/api/graduates/{st.id}/assign", {"request_id": 0, "slot_id": 0}),  # מזכירה: 400
        ("post", f"/api/graduates/reminders/{rem.id}/send-now", None),
    ]
    for method, url, body in calls:
        r = getattr(client, method)(url, headers=as_(who), **({"json": body} if body is not None else {}))
        if who in WRITERS:
            assert r.status_code in (200, 400), f"{who} {method} {url}: {r.status_code} {r.text[:200]}"
        else:
            assert r.status_code == 403, f"{who} {method} {url}: {r.status_code}"
    assert client.get("/api/graduates/suggested").status_code == 401


def test_missing_ids_are_404(client, as_, iso):
    h = as_(SEC)
    assert client.patch("/api/graduates/999999", json={"phone": "1"}, headers=h).status_code == 404
    assert client.post("/api/graduates/999999/certificate", headers=h).status_code == 404
    assert client.post("/api/graduates/reminders/recipients/999999/toggle", headers=h).status_code == 404
    assert client.post("/api/graduates/reminders/999999/send-now", headers=h).status_code == 404


# ---------------- 044: רשימה מוצעת ומעבר מרוכז ----------------

def test_suggested_lists_only_finishing_students_with_open_debts(client, as_, iso):
    with_debts, _ = _finishing_student(iso)
    no_debts, (d,) = _finishing_student(iso)
    _close(iso, d)
    next_year, _ = _finishing_student(iso, graduation_year=school_year_bounds(clock.today())[1].year + 1)
    rows = client.get("/api/graduates/suggested", headers=as_(SEC)).json()
    ids = {r["id"] for r in rows}
    assert with_debts.id in ids
    assert no_debts.id not in ids and next_year.id not in ids
    assert next(r for r in rows if r["id"] == with_debts.id)["remaining"] == 1


def test_bulk_transition(client, as_, iso):
    a, _ = _finishing_student(iso, n_debts=2)
    b, _ = _finishing_student(iso)
    r = client.post("/api/graduates/transition", json={"ids": [a.id, b.id]}, headers=as_(SEC))
    assert r.status_code == 200, r.text
    assert r.json() == {"count": 2}
    iso.expire_all()
    for s in (a, b):
        assert s.status == StudentStatus.graduate and s.grad_status == GradStatus.no_cert
        assert s.grad_since == clock.today()
        h = iso.query(History).filter_by(entity_type="student", entity_id=s.id).order_by(History.id.desc()).first()
        assert h.new_value == {"grad_status": "no_cert"} and h.reason == "מעבר מרוכז בסוף שנה"
    listed = {g["id"]: g for g in client.get("/api/graduates", headers=as_(SEC)).json()}
    assert listed[a.id]["remaining"] == 2 and listed[a.id]["grad_status"] == "no_cert"


@pytest.mark.parametrize("case", ["no_debts", "already_graduate", "missing", "empty"])
def test_bulk_transition_is_all_or_nothing(client, as_, iso, case):
    ok, _ = _finishing_student(iso)
    if case == "no_debts":
        other, (d,) = _finishing_student(iso)
        _close(iso, d)
        ids = [ok.id, other.id]
    elif case == "already_graduate":
        other, _ = _graduate(iso)
        ids = [ok.id, other.id]
    elif case == "missing":
        ids = [ok.id, 999999]
    else:
        ids = []
    r = client.post("/api/graduates/transition", json={"ids": ids}, headers=as_(SEC))
    assert r.status_code == 400, r.text
    iso.expire_all()
    assert ok.status == StudentStatus.active and ok.grad_status is None


# נעילת החשבון במעבר לבוגרת (ההתחברות נחסמת לפי הסטטוס) נבדקת ב-test_auth.py:
# test_token_rejected_after_student_becomes_graduate ו-test_graduate_cannot_login_with_national_id.


def test_active_placement_kept_and_updates_go_to_all_channels(iso, sent):
    """עסקי §7.2.5 #3: תלמידה עם שיבוץ פעיל שעוברת לבוגרת – השיבוץ נשאר, והעדכונים עוברים לכל הערוצים."""
    mr = (iso.query(MakeupRequest).join(MakeupRequest.debt).join(Student, Student.id == Debt.student_id)
          .filter(MakeupRequest.status == MRStatus.placed, Student.status == StudentStatus.active).first())
    assert mr is not None, "בנתוני הדמו יש בקשה משובצת"
    st = mr.debt.student
    st.phone, st.email = "0507654321", "placed@example.org"
    slot_id, before_active = mr.slot_id, gr.active_placements(iso, st.id)
    gr.make_graduates(iso, [st.id], _user(iso, SEC))
    iso.expire_all()
    assert mr.status == MRStatus.placed and mr.slot_id == slot_id
    assert gr.active_placements(iso, st.id) == before_active
    notify_mod.notify(iso, st, "test_update", "עדכון על השיבוץ")  # in_app בלבד – ובכל זאת כל הערוצים
    assert ("email", "placed@example.org", "עדכון על השיבוץ") in sent
    assert any(c[0] == "call" and c[1] == "0507654321" for c in sent)


# ---------------- 044: טלפון ומייל ----------------

def test_edit_contact(client, as_, iso):
    st, _ = _graduate(iso)
    old = {"phone": st.phone, "email": st.email}
    r = client.patch(f"/api/graduates/{st.id}", json={"phone": " 0521112222 ", "email": "new@example.org"},
                     headers=as_(SEC))
    assert r.status_code == 200, r.text
    assert r.json()["phone"] == "0521112222" and r.json()["email"] == "new@example.org"
    h = (iso.query(History).filter_by(entity_type="student", entity_id=st.id, action="עריכת פרטי קשר של בוגרת")
         .one())
    assert h.old_value == old


def test_edit_contact_rejects_bad_email_and_active_student(client, as_, iso):
    st, _ = _graduate(iso)
    assert client.patch(f"/api/graduates/{st.id}", json={"phone": "1", "email": "לא מייל"},
                        headers=as_(SEC)).status_code == 400
    active, _ = _finishing_student(iso)
    assert client.patch(f"/api/graduates/{active.id}", json={"phone": "1"}, headers=as_(SEC)).status_code == 400


# ---------------- 047: ממתינה לתעודה וקיבלה תעודה ----------------

def test_last_duty_closed_moves_to_waiting_and_notifies_secretaries(iso):
    st, (d1, d2) = _graduate(iso, n_debts=2)
    _close(iso, d1)
    assert st.grad_status == GradStatus.no_cert  # עוד חובה פתוחה
    _close(iso, d2)
    assert st.grad_status == GradStatus.waiting_cert
    secs = {u.id for u in notify_mod.secretaries(iso)}
    got = {n.user_id for n in iso.query(Notification).filter_by(kind="grad_done", ref_type="student", ref_id=st.id)}
    assert got == secs


def test_cancelled_duty_also_counts_as_closed(iso):
    st, (d,) = _graduate(iso)
    mk.set_debt_status(iso, d, DebtStatus.cancelled, _user(iso, COORD), "תיקון נוכחות")
    assert st.grad_status == GradStatus.waiting_cert


def test_active_student_closing_debts_is_not_affected(iso):
    st, (d,) = _finishing_student(iso)
    _close(iso, d)
    assert st.status == StudentStatus.active and st.grad_status is None


def test_mark_certificate(client, as_, iso):
    st, (d,) = _graduate(iso)
    h = as_(SEC)
    assert client.post(f"/api/graduates/{st.id}/certificate", headers=h).status_code == 400  # עוד ללא תעודה
    _close(iso, d)
    iso.flush()
    r = client.post(f"/api/graduates/{st.id}/certificate", headers=h)
    assert r.status_code == 200, r.text
    assert r.json()["grad_status"] == "got_cert" and r.json()["grad_cert_date"] == clock.today().isoformat()
    assert client.post(f"/api/graduates/{st.id}/certificate", headers=h).status_code == 400  # פעם אחת בלבד


def test_state_machine_rejects_skipping(iso):
    """UML §10.6: אין קפיצה מ"ללא תעודה" ישר ל"קיבלה תעודה", ואין חזרה אחורה."""
    st, _ = _graduate(iso)
    with pytest.raises(InvalidMakeupTransition):
        gr.set_grad_status(iso, st, GradStatus.got_cert, None)
    with pytest.raises(InvalidMakeupTransition):
        gr.set_grad_status(iso, st, GradStatus.no_cert, None)
    assert st.grad_status == GradStatus.no_cert


# ---------------- 046: תזכורת חצי-שנתית ----------------

def _at(d) -> datetime:
    return datetime(d.year, d.month, d.day, 7, 0)


def _clean_reminders(db, target) -> None:
    """הבדיקה לא תלויה בתזכורות שבדיקות אחרות השאירו במסד המשותף (הכול מתבטל בסוף)."""
    db.query(GradReminder).filter(GradReminder.date == target).delete()
    db.query(GradReminder).filter(GradReminder.status == "prepared").update({"status": "sent"})
    db.flush()


def test_reminder_prepared_a_week_before_then_sent_in_all_channels(iso, sent):
    keep, _ = _graduate(iso, n_debts=2)
    drop, _ = _graduate(iso)
    stopped, _ = _graduate(iso)
    stopped.stop_reminders = True
    target = gr.next_reminder_date(clock.today() + timedelta(days=30))
    _clean_reminders(iso, target)

    with clock.frozen(_at(target - timedelta(days=8))):
        assert gr.run_semiannual(iso)["prepared"] is None  # יותר משבוע לפני – עוד לא
    with clock.frozen(_at(target - timedelta(days=7))):
        res = gr.run_semiannual(iso)
    rem = iso.get(GradReminder, res["prepared"])
    assert rem.date == target and rem.status == "prepared" and res["sent"] == 0
    who = {r.student_id for r in rem.recipients}
    assert {keep.id, drop.id} <= who and stopped.id not in who
    secs = {u.id for u in notify_mod.secretaries(iso)}
    ready = iso.query(Notification).filter_by(kind="grad_reminder_ready", group_key=f"grad-reminder-{rem.id}").all()
    assert {n.user_id for n in ready} == secs

    # המזכירה מורידה בוגרת אחת מהרשימה
    gr.toggle_recipient(iso, next(r for r in rem.recipients if r.student_id == drop.id), _user(iso, SEC))
    with clock.frozen(_at(target - timedelta(days=3))):
        again = gr.run_semiannual(iso)  # אידמפוטנטית: אותה רשימה, בלי התראה נוספת ובלי שליחה
    assert again == {"prepared": rem.id, "sent": 0}
    assert iso.query(Notification).filter_by(kind="grad_reminder_ready",
                                             group_key=f"grad-reminder-{rem.id}").count() == len(secs)

    sent.clear()
    with clock.frozen(_at(target)):
        res = gr.run_semiannual(iso)
    assert rem.status == "sent" and res["sent"] >= 1
    mails = [c for c in sent if c[0] == "email" and c[1] == keep.email]
    calls = [c for c in sent if c[0] == "call" and c[1] == keep.phone and "נותרו לך 2 השלמות" in c[2]]
    assert mails and calls  # כל הערוצים, עם מספר ההשלמות שנותרו
    assert not any(c[1] in (drop.phone, drop.email, stopped.phone, stopped.email) for c in sent)
    note = iso.query(Notification).filter_by(kind="grad_reminder", student_id=keep.id).one()
    assert note.title == "טרם קיבלת תעודה" and "נותרו לך 2 השלמות" in note.body
    assert iso.query(Notification).filter_by(kind="grad_reminder", student_id=drop.id).count() == 0

    with clock.frozen(_at(target)):
        assert gr.run_semiannual(iso)["sent"] == 0  # לא נשלחת פעמיים


def test_reminder_skips_graduate_who_closed_all_debts_meanwhile(iso, sent):
    st, (d,) = _graduate(iso)
    target = gr.next_reminder_date(clock.today() + timedelta(days=30))
    _clean_reminders(iso, target)
    with clock.frozen(_at(target - timedelta(days=7))):
        rem = gr.prepare_grad_reminders(iso)
    assert st.id in {r.student_id for r in rem.recipients}
    _close(iso, d)  # בשבוע שעבר סגרה את החובה האחרונה – ממתינה לתעודה
    with clock.frozen(_at(target)):
        gr.run_semiannual(iso)
    assert iso.query(Notification).filter_by(kind="grad_reminder", student_id=st.id).count() == 0


def test_reminder_list_api_toggle_and_locked_after_send(client, as_, iso, sent):
    st, _ = _graduate(iso)
    rem = _fresh_reminder(iso)
    rem.recipients.append(GradReminderRecipient(student_id=st.id))
    iso.flush()
    h = as_(SEC)
    listed = next(r for r in client.get("/api/graduates/reminders", headers=h).json() if r["id"] == rem.id)
    rid = listed["recipients"][0]["id"]
    assert listed["recipients"][0]["remaining"] == 1
    assert client.post(f"/api/graduates/reminders/recipients/{rid}/toggle", headers=h).json() == {"removed": True}
    iso.expire_all()
    assert rem.recipients[0].removed_by_id == _user(iso, SEC).id
    assert client.post(f"/api/graduates/reminders/recipients/{rid}/toggle", headers=h).json() == {"removed": False}
    assert client.post(f"/api/graduates/reminders/{rem.id}/send-now", headers=h).json() == {"sent": 1}
    assert client.post(f"/api/graduates/reminders/recipients/{rid}/toggle", headers=h).status_code == 400
    assert client.post(f"/api/graduates/reminders/{rem.id}/send-now", headers=h).status_code == 400


def test_semiannual_job_registered():
    from app import tasks  # noqa: F401
    from app.services import jobs
    r = jobs.registry()
    assert "graduates.semiannual" in r and r["graduates.semiannual"].daily_time is not None
