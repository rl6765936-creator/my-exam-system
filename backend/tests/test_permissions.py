"""משימה 004: שכבת ההרשאות – תפקיד (403) ותחום אחריות (רשימה מסוננת או 403)."""
from datetime import timedelta

import pytest

from app.clock import today
from app.models import Availability, Debt, DebtStatus, Event, MakeupRequest, Note, Student, Subject, User
from app.security import in_coordinator_scope, in_scope, scope_filter

BOARD = "/api/calendar/central?start=2026-01-01&end=2026-01-31"

# תפקיד -> משתמשת דמו
STUDENT, COORD, KODESH, SEC, SUPER, MGMT = "talmida", "miriam", "bracha", "sara", "rivka", "leah"
ALL = (STUDENT, COORD, KODESH, SEC, SUPER, MGMT)

# נקודת קצה -> מי מורשית (כל השאר מקבלות 403)
MATRIX = [
    ("/api/me/events", {STUDENT}),
    ("/api/institution", set(ALL)),  # U16 (#457): שם הסמינר, גם בלי התחברות (tests/test_institution_settings.py)
    ("/api/me/events?start=2026-09-01&end=2026-09-07", {STUDENT}),  # הלוח שלי בטווח (S1)
    # GET /api/me/events/{id} (S1, חלונית פרטים) צריכה אירוע של התלמידה; נבדקת לכל תפקיד ב-test_student_calendar.py
    ("/api/me/makeups", {STUDENT}),  # השם הישן של /me/duties (החלטה 261)
    ("/api/me/duties", {STUDENT}),  # M3: כרטיסי החובות
    ("/api/makeup-requests/eligibility", {COORD, KODESH}),  # M3: תור הזכאות. POST נבדק ב-test_makeup_requests.py
    # R2 (#241): מה שהמזכירה רשאית לאשר בשם מרכזת. תפקיד-על לבדו (leah) אינו מזכירה
    ("/api/makeup-requests/on-behalf", {SEC, SUPER}),
    # U9 (#448): POST /api/postpone/bulk-decide, POST /api/duties/bulk-assign ו-partial ב-POST /api/makeup-requests/eligibility
    # נבדקות לכל תפקיד ב-test_bulk_actions.py
    # R2 (#241): POST /api/postpone/{id}/decide, POST /api/makeup-requests/eligibility, POST .../changes/{id}/decide
    # ו-POST /api/me/coordinator-settings/onboarding נבדקות לכל תפקיד ב-test_secretary_on_behalf.py
    ("/api/debts", {COORD, KODESH, SEC, SUPER, MGMT}),
    (BOARD, {COORD, KODESH, SEC, SUPER, MGMT}),
    ("/api/events?scope=mine", {COORD, KODESH, SEC, SUPER, MGMT}),
    ("/api/students", {COORD, KODESH, SEC, SUPER, MGMT}),
    ("/api/postpone", {COORD, KODESH, SEC, SUPER}),
    ("/api/voice-calls", {COORD, KODESH, SEC, SUPER}),
    # POST /api/voice-calls/{id}/cancel (M6, 042): רק מרכזת המבחן (FIX19: גם בעלת מבחן בלי מקצוע); צריכה צינתוק
    # מתוכנן, ולכן נבדקת לכל תפקיד ב-test_voice_calls.py (test_cancel_permissions, test_owner_of_exam_without_subject_*)
    ("/api/me/requests", {STUDENT}),  # P1: הבקשות שלי. הגשה, ביטול והחלטה – tests/test_postponements.py
    # M4: אין אישור שיבוץ של המזכירות – /api/assignments הוסר (החלטה 311)
    ("/api/makeup-requests/by-student?national_id=000000000", {COORD, KODESH}),  # M4: לפי ת"ז
    # FIX7: GET /api/makeup-requests/duties/{id}/slots ו-POST .../request (מזכירות בשם תלמידה) צריכות חובה קיימת;
    # נבדקות לכל תפקיד ב-test_makeup_requests.py (test_on_behalf_request_roles)
    # החלטה 1690: תשלום על השלמה. רשימת המזכירה (מזכירה, ותפקיד-על שהוא גם מזכירה); מצב התשלום לקריאה בלבד – מרכזות
    # ותפקיד-על. POST .../paid ו-.../undo צריכות בקשה שממתינה לתשלום; נבדקות לכל תפקיד ב-test_makeup_payment.py
    ("/api/makeup-payments/unpaid", {SEC, SUPER}),
    ("/api/makeup-payments/status", {COORD, KODESH, SUPER, MGMT}),
    ("/api/graduates", {SEC, SUPER}),
    # U11 (#452): ניהול כיתות אם – מזכירות ותפקיד-על. POST/PUT/DELETE לכל תפקיד ב-test_home_classes.py
    ("/api/home-classes", {SEC, SUPER, MGMT}),
    ("/api/graduates/suggested", {SEC, SUPER}),  # G1: שאר נקודות הבוגרות לכל תפקיד – test_graduates.py
    ("/api/graduates/reminders", {SEC, SUPER}),
    ("/api/imports/queue", {SEC, SUPER}),  # תור שורות לטיפול (011)
    ("/api/imports/templates/students.xlsx", {SEC, SUPER}),  # כמו IMPORT_ROLES: רק מי שמורשית לייבא
    ("/api/imports/templates/student_roster.xlsx", {SEC, SUPER}),  # קליטת תלמידות (U12): כמו הוספת תלמידה ידנית
    ("/api/imports/templates/attendance.xlsx", {COORD, KODESH, SEC, SUPER}),
    ("/api/imports/templates/quiz.xlsx", {COORD, KODESH, SEC, SUPER}),  # בחנים וצפייה (052)
    ("/api/imports/templates/viewing.xlsx", {COORD, KODESH, SEC, SUPER}),
    ("/api/quiz-records", {COORD, KODESH, SEC, SUPER, MGMT}),
    ("/api/assistant/hello", {COORD, KODESH, SEC, SUPER, MGMT}),  # משפט הפתיחה של העוזרת (החלטה 1740)  # צפייה ברשומות; מרכזת – המקצועות שלה
    # רשימת משתתפות (018): /api/participant-candidates, /api/events/{id}/candidates ו-/api/events/{id}/participants
    # נבדקות לכל תפקיד ב-test_event_participants.py (מזכירה צריכה "בשם מרכזת", והאירוע צריך להיות קיים)
    # נוכחות ותוצאות (#144): /api/events/{id}/results[/template.xlsx|/import|/approve], PATCH /api/results/{id}
    # ו-/api/me/results נבדקות לכל תפקיד ב-test_attendance.py (צריכות מבחן חדש ושורות)
    # שרשרת החלפות (C2 #166): POST /api/events/{id}/chain[/preview] ו-POST /api/me/makeups/{id}/return-to-original
    # נבדקות לכל תפקיד ב-test_chain.py (צריכות אירוע בעלות מרכזת, ושרשרת שבוצעה)
    # נקודות הקצה של קבצים (009) נבדקות לכל תפקיד ב-test_files.py, כי הן צריכות אירוע וקובץ קיימים
    # E6 (#155): PATCH /api/events/{id}/details, DELETE /api/events/{id}/files/{fid} ו-GET /api/audit?entity=&entity_id=
    # נבדקות לכל תפקיד ב-test_event_edit.py (צריכות אירוע שפורסם)
    # איפוס סיסמה לתלמידה והחלפת סיסמה (107) נבדקים לכל תפקיד ב-test_auth_security.py (POST)
    ("/api/student-passwords/classes", {SEC, SUPER}),  # U13 (#454). שתי נקודות ה-POST – test_student_passwords.py
    # POST /api/me/notifications/{id}/handled (015): רק בעלת ההתראה; נבדק לכל תפקיד ב-test_digest.py
    ("/api/admin/users", {SUPER, MGMT}),  # תפקיד-על (R1 #201)
    ("/api/super/requests", {SUPER, MGMT}),
    # ההגדרות האישיות של המרכזת (U2): רק המרכזת עצמה; PUT לכל תפקיד – tests/test_coordinator_settings.py
    ("/api/me/coordinator-settings", {COORD, KODESH}),
    # המזכירות שלי (U5, #412): רק המרכזת עצמה. PUT /api/me/secretaries ו-PUT /api/admin/users/{id}/secretaries
    # (תפקיד-על) נבדקות לכל תפקיד ב-test_secretary_assignment.py
    ("/api/me/secretaries", {COORD, KODESH}),
    ("/api/me/subject-messages", {STUDENT}),
    # הודעה לכל הכיתה (U10, #449): כל הצוות. POST, /preview ו-/{id} נבדקים לכל תפקיד ב-test_class_messages.py
    ("/api/class-messages", {COORD, KODESH, SEC, SUPER, MGMT}),
    ("/api/class-messages/options", {COORD, KODESH, SEC, SUPER, MGMT}),  # המסרים הקבועים של מרכזות המקצועות שלי (U2)
    # מעטפת הצוות (013): בקשות ממתינות למרכזת, "מה מחכה לי היום" למזכירות, מונה התפריט לכל הצוות
    ("/api/home/coordinator", {COORD, KODESH}),
    ("/api/home/secretary", {SEC, SUPER}),
    ("/api/home/count", {COORD, KODESH, SEC, SUPER, MGMT}),
    ("/api/calendar", set(ALL)),  # 014: כולן קוראות; עריכה רק מזכירות – tests/test_calendar_api.py
    ("/api/school-days?from=2026-12-01&to=2026-12-31", set(ALL)),
    # מועדי השלמה (M2): צפייה לכל הצוות, הבורר רק למזכירות. הכתיבה לכל תפקיד – tests/test_makeup_sessions.py
    ("/api/makeup-sessions", {COORD, KODESH, SEC, SUPER, MGMT}),
    ("/api/makeup-sessions/exam-options", {SEC, SUPER}),
    # U8 (#447): POST/GET /api/makeup-sessions/{id}/day-print צריכות מועד; נבדקות לכל תפקיד ב-test_makeup_day_print.py
    # (test_day_print_permissions: מזכירה, תפקיד-על גם לבדו ומרכזות – 200; תלמידה – 403; בלי התחברות – 401)
    # לוח עומס צבוע (E3 #150). POST /api/conflicts/check נבדקת לכל תפקיד ב-test_clash_in_form.py (צריכה גוף טופס)
    # POST /api/conflicts/find-day ("מצאי לי יום", U4 #409) נבדקת לכל תפקיד ב-test_find_day.py (צריכה גוף טופס)
    ("/api/conflicts/load-map?month=2027-03&group_type=specialization&group_id=1", {COORD, KODESH, SEC, SUPER}),
    # E8 (#157): ייבוא לוח המבחנים. דוח ההתנגשויות של ייבוא (/api/imports/{id}/clash-report) – test_board_import.py
    ("/api/imports/templates/board.xlsx", {SEC, SUPER}),
    ("/api/imports/templates/calendar.xlsx", {SEC, SUPER}),  # U15 (#456): כמו עריכת לוח המוסד
    ("/api/import-clashes", {COORD, KODESH, SEC, SUPER}),  # המסך המרכז (F12); מרכזת – רק שלה
    # E5 (#151): הלוח המרכזי לצוות. התחום של כל תפקיד – tests/test_staff_calendar.py
    ("/api/calendar/central?start=2027-03-01&end=2027-04-11&with_load=true", {COORD, KODESH, SEC, SUPER, MGMT}),
    # בקשות אישור (E4): דף בקשה, הצבעה, ביטול וזמינות נבדקים לכל תפקיד ב-test_approvals.py
    ("/api/approvals/pending", {COORD, KODESH, SEC, SUPER}),  # מזכירה: מה שהמרכזת לא ענתה בזמן
    ("/api/approvals/mine", {COORD, KODESH, SEC, SUPER}),
    # FIX32 (#284): GET /api/students/{id}/notes צריכה תלמידה עם חובה; נבדקת לכל תפקיד ב-test_student_notes_matrix
    # הגדרות מערכת: תפקיד-על – הכול; מזכירה – רק ההגדרות שהיא רשאית לשנות (FIX36, החלטה 1060)
    ("/api/settings", {SEC, SUPER, MGMT}),
    ("/api/search?q=כהן", {COORD, KODESH, SEC, SUPER, MGMT}),  # U6 (#445): חיפוש מהיר. תחום לכל סוג – test_quick_search.py
]


@pytest.mark.parametrize("url,allowed", MATRIX, ids=[m[0] for m in MATRIX])
@pytest.mark.parametrize("who", ALL)
def test_role_matrix(client, as_, url, allowed, who):
    r = client.get(url, headers=as_(who))
    expected = 200 if who in allowed else 403
    assert r.status_code == expected, f"{who} {url}: {r.status_code} {r.text[:200]}"
    if expected == 403:
        assert r.json()["detail"] == "אין הרשאה לפעולה הזו"


# נקודות POST שלא צריכות נתונים מוכנים: (נתיב, גוף, מי מורשית)
POST_MATRIX = [
    # עוזרת חכמה לצוות (החלטה 1740): כל הצוות; הפעולות המותרות לכל תפקיד – tests/test_assistant.py.
    # ספק הדמה (AI_BACKEND=dummy), בלי פנייה החוצה
    ("/api/assistant", {"text": "שלום"}, {COORD, KODESH, SEC, SUPER, MGMT}),
    # השיחה ליצירת אירוע (בלי AI): מי שרשאית ליצור אירוע (WORKERS). בדיקת הערכים – tests/test_assistant_chat.py
    ("/api/assistant/event-step", {"values": {"type": "internal_exam"}}, {COORD, KODESH, SEC, SUPER}),
    # חובות לפי ת"ז שנכתבה בחלונית: מרכזות, כמו פעולת check_debts
    ("/api/assistant/student-debts", {"national_id": "000000000"}, {COORD, KODESH}),
]


@pytest.mark.parametrize("url,body,allowed", POST_MATRIX, ids=[m[0] for m in POST_MATRIX])
@pytest.mark.parametrize("who", ALL)
def test_post_role_matrix(client, as_, monkeypatch, url, body, allowed, who):
    from app.config import settings
    monkeypatch.setattr(settings, "ai_backend", "dummy")
    r = client.post(url, json=body, headers=as_(who))
    expected = 200 if who in allowed else 403
    assert r.status_code == expected, f"{who} {url}: {r.status_code} {r.text[:200]}"


# ---------- FIX36 (#289): מזכירה קובעת מתי יוצא צינתוק סוף השנה (ט62, החלטה 1060) ----------

YEAR_END = {"voice.year_end_enabled": False, "voice.year_end_school_days_before": 5}


@pytest.fixture()
def restore_settings(db):
    from app.models import Setting
    from app.services import app_settings

    yield
    db.rollback()
    for k in [*YEAR_END, "chain.max_swaps"]:
        row = db.get(Setting, k)
        row.value, row.updated_by_id, row.updated_at = app_settings.REGISTRY[k].default, None, None
    db.commit()
    app_settings.invalidate()


@pytest.mark.parametrize("who", ALL)
def test_year_end_call_settings_per_role(client, as_, who, restore_settings):
    """המזכירה (וגם תפקיד-על) משנה את מועד צינתוק סוף השנה; כל השאר – 403."""
    allowed = who in {SEC, SUPER, MGMT}
    for key, value in YEAR_END.items():
        r = client.put(f"/api/settings/{key}", json={"value": value}, headers=as_(who))
        assert r.status_code == (200 if allowed else 403), f"{who} {key}: {r.status_code} {r.text[:200]}"
        if allowed:
            assert r.json()["value"] == value


@pytest.mark.parametrize("who", ALL)
def test_other_settings_stay_super_role_only(client, as_, who, restore_settings):
    from app.services import app_settings

    r = client.put("/api/settings/chain.max_swaps", json={"value": 4}, headers=as_(who))
    assert r.status_code == (200 if who in {SUPER, MGMT} else 403), f"{who}: {r.status_code}"
    if r.status_code == 403:
        assert app_settings.get("chain.max_swaps") == 3


def test_secretary_sees_only_the_settings_she_may_edit(client, as_):
    from app.services import app_settings

    keys = {x["key"] for x in client.get("/api/settings", headers=as_(SEC)).json()}
    assert keys == set(app_settings.SECRETARY_EDITABLE) == set(YEAR_END)
    assert {x["key"] for x in client.get("/api/settings", headers=as_(SUPER)).json()} == set(app_settings.REGISTRY)


def test_secretary_change_is_recorded_in_history(client, as_, db, restore_settings):
    from app.models import History

    client.put("/api/settings/voice.year_end_school_days_before", json={"value": 5}, headers=as_(SEC))
    h = db.query(History).filter_by(entity_type="setting").order_by(History.id.desc()).first()
    assert h.actor.username == SEC and h.new_value == {"key": "voice.year_end_school_days_before", "value": 5}


def test_no_token_is_401(client):
    assert client.get("/api/debts").status_code == 401
    assert client.get("/api/debts", headers={"Authorization": "Bearer junk"}).status_code == 401


# ---------- תחום אחריות ----------

def _user(db, username) -> User:
    return db.query(User).filter_by(username=username).one()


def _subject_of(db, username) -> Subject:
    return db.query(Subject).filter_by(coordinator_id=_user(db, username).id).order_by(Subject.id).first()


def _open_debt_of(db, username) -> Debt:
    subj_ids = [s.id for s in db.query(Subject).filter_by(coordinator_id=_user(db, username).id)]
    d = db.query(Debt).filter(Debt.subject_id.in_(subj_ids),
                              Debt.status.in_([DebtStatus.open, DebtStatus.in_progress])).first()
    assert d is not None
    return d


def test_coordinator_debt_list_only_her_subjects(client, as_, db):
    mine = {s.name for s in db.query(Subject).filter_by(coordinator_id=_user(db, COORD).id)}
    rows = client.get("/api/debts?status=all", headers=as_(COORD)).json()
    assert rows and all(r["subject"] in mine for r in rows)
    everyone = client.get("/api/debts?status=all", headers=as_(SEC)).json()
    assert len(everyone) > len(rows)  # למזכירה יש גם חובות של מקצועות אחרים
    assert len(client.get("/api/debts?status=all", headers=as_(MGMT)).json()) == len(everyone)


def test_coordinator_asking_other_subject_gets_empty_list(client, as_, db):
    other = _subject_of(db, "chana")
    assert client.get(f"/api/debts?status=all&subject_id={other.id}", headers=as_(SEC)).json()
    assert client.get(f"/api/debts?status=all&subject_id={other.id}", headers=as_(COORD)).json() == []


def test_coordinator_action_on_other_subject_is_403(client, as_, db):
    d = _open_debt_of(db, "chana")
    r = client.post(f"/api/debts/{d.id}/close", headers=as_(COORD), json={"reason": "בדיקה"})
    assert r.status_code == 403
    db.expire_all()
    assert db.get(Debt, d.id).status in (DebtStatus.open, DebtStatus.in_progress)


def test_coordinator_and_secretary_still_limited_to_her_subjects_for_coordinator_actions(client, as_, db):
    # אסתר היא גם מרכזת וגם מזכירה. סגירה ידנית של חובה שייכת למרכזת המקצוע בלבד
    d = _open_debt_of(db, "chana")
    r = client.post(f"/api/debts/{d.id}/close", headers=as_("esther"), json={"reason": "בדיקה"})
    assert r.status_code == 403


def test_eligibility_other_subject_is_403(client, as_, db):
    subj_ids = [s.id for s in db.query(Subject).filter_by(coordinator_id=_user(db, "chana").id)]
    mr = db.query(MakeupRequest).join(MakeupRequest.debt).filter(Debt.subject_id.in_(subj_ids)).first()
    assert mr is not None
    r = client.post("/api/makeup-requests/eligibility", headers=as_(COORD), json={"ids": [mr.id], "approve": True})
    assert r.status_code == 403


def test_coordinator_attendance_of_foreign_event_is_403(client, as_, db):
    chana = _user(db, "chana")
    e = db.query(Event).filter(Event.owner_id == chana.id, Event.subject_id.isnot(None)).first()
    assert e is not None
    assert client.get(f"/api/events/{e.id}/results", headers=as_(COORD)).status_code == 403
    assert client.get(f"/api/events/{e.id}/results", headers=as_("chana")).status_code == 200
    assert client.get(f"/api/events/{e.id}/results", headers=as_(SEC)).status_code == 200


def test_substitute_sees_scope_of_the_coordinator_she_replaces(client, as_, db):
    chana, miriam = _user(db, "chana"), _user(db, COORD)
    other = _subject_of(db, "chana")
    before = client.get(f"/api/debts?status=all&subject_id={other.id}", headers=as_(COORD)).json()
    assert before == []
    a = Availability(user_id=chana.id, unavailable_until=today() + timedelta(days=3), substitute_id=miriam.id)
    db.add(a)
    db.commit()
    try:
        during = client.get(f"/api/debts?status=all&subject_id={other.id}", headers=as_(COORD)).json()
        assert during and all(r["subject"] == other.name for r in during)
    finally:
        db.delete(a)
        db.commit()


# ---------- הפונקציות עצמן ----------

def test_scope_filter_per_role(db):
    total = db.query(Debt).count()

    def count(username):
        return scope_filter(db, _user(db, username), db.query(Debt).join(Debt.event),
                            subject_col=Debt.subject_id, owner_col=Event.owner_id).count()

    assert count(SEC) == total and count(SUPER) == total and count(MGMT) == total
    assert count(STUDENT) == 0  # תלמידה לא מקבלת שום דבר דרך רשימות הצוות
    assert 0 < count(COORD) < total
    assert 0 < count(KODESH) < total


def test_scope_filter_without_columns_is_empty_for_coordinator(db):
    assert scope_filter(db, _user(db, COORD), db.query(Debt)).count() == 0
    assert scope_filter(db, _user(db, SEC), db.query(Debt)).count() == db.query(Debt).count()


def test_in_scope_rules(db):
    miriam, sara, talmida, esther = (_user(db, u) for u in (COORD, SEC, STUDENT, "esther"))
    mine, other = _subject_of(db, COORD), _subject_of(db, "chana")
    assert in_scope(db, miriam, mine.id) and not in_scope(db, miriam, other.id)
    assert in_scope(db, sara, other.id) and not in_scope(db, talmida, mine.id)
    # בלי מקצוע: לפי בעלת האירוע
    assert in_scope(db, miriam, None, miriam.id) and not in_scope(db, miriam, None, sara.id)
    # פעולת מרכזת: מזכירה לא נכללת, ומרכזת-מזכירה רק במקצועות שלה
    assert not in_coordinator_scope(db, sara, other.id)
    assert in_scope(db, esther, other.id) and not in_coordinator_scope(db, esther, other.id)


# ---------- FIX32 (#284): הערות תפקיד-על על תלמידה – לפי תחום ----------

def _student_only_in_scope_of(db, username) -> Student:
    """תלמידה שכל החובות שלה במקצועות של המרכזת הזו בלבד."""
    mine = {s.id for s in db.query(Subject).filter_by(coordinator_id=_user(db, username).id)}
    by_student: dict[int, set] = {}
    for d in db.query(Debt).all():
        by_student.setdefault(d.student_id, set()).add(d.subject_id)
    sid = next(sid for sid, subs in sorted(by_student.items()) if subs and subs <= mine)
    return db.get(Student, sid)


@pytest.fixture()
def noted_students(client, as_, db):
    """תלמידה עם חובה רק אצל המרכזת COORD, ותלמידה בלי חובות בכלל. לכל אחת הערה של תפקיד-על."""
    with_debt = _student_only_in_scope_of(db, COORD)
    no_debt = Student(first_name="בדיקה", last_name="הערות", national_id="000000018", phone="050-0000000")
    db.add(no_debt)
    db.commit()
    for st in (with_debt, no_debt):
        r = client.post(f"/api/students/{st.id}/notes", json={"text": "מידע אישי"}, headers=as_(MGMT))
        assert r.status_code == 200, r.text
    yield with_debt, no_debt
    db.query(Note).filter(Note.target_type == "student", Note.target_id.in_([with_debt.id, no_debt.id])).delete()
    db.delete(no_debt)
    db.commit()


@pytest.mark.parametrize("who", ALL)
def test_student_notes_matrix(client, as_, noted_students, who):
    """מזכירות ותפקיד-על: הכול. מרכזת: רק תלמידה שיש לה חובה בתחום שלה. אחרת 403."""
    with_debt, no_debt = noted_students
    expected = {with_debt.id: {COORD, SEC, SUPER, MGMT}, no_debt.id: {SEC, SUPER, MGMT}}
    for sid, allowed in expected.items():
        r = client.get(f"/api/students/{sid}/notes", headers=as_(who))
        assert r.status_code == (200 if who in allowed else 403), f"{who} {sid}: {r.status_code} {r.text[:200]}"
        if r.status_code == 200:
            assert [n["text"] for n in r.json()] == ["מידע אישי"]
        else:
            assert r.json()["detail"] == "אין הרשאה לפעולה הזו"
def test_substitute_chain_scope(client, as_, db):
    """FIX35 (החלטה 1045): מחליפה של מחליפה מקבלת את התחום של כל השרשרת; מעגל לא נתקע;
    מרכזת זמינה לא מקבלת תחום של מי שהיא לא מחליפה."""
    from app.security import acting_ids, my_subject_ids
    chana, dvora, miriam, bracha = (_user(db, u) for u in ("chana", "dvora", COORD, KODESH))
    other = _subject_of(db, "chana")
    until = today() + timedelta(days=3)
    db.query(Availability).delete()
    db.add(Availability(user_id=chana.id, unavailable_until=until, substitute_id=dvora.id))
    db.add(Availability(user_id=dvora.id, unavailable_until=until, substitute_id=miriam.id))
    db.commit()
    try:
        assert acting_ids(db, miriam) == {miriam.id, dvora.id, chana.id}
        assert acting_ids(db, dvora) == {dvora.id, chana.id}
        assert acting_ids(db, bracha) == {bracha.id}
        assert other.id in my_subject_ids(db, miriam) and other.id not in my_subject_ids(db, bracha)
        assert in_coordinator_scope(db, miriam, other.id, chana.id)
        during = client.get(f"/api/debts?status=all&subject_id={other.id}", headers=as_(COORD)).json()
        assert during and all(r["subject"] == other.name for r in during)
        assert client.get(f"/api/debts?status=all&subject_id={other.id}", headers=as_(KODESH)).json() == []
        # מעגל (נתונים ישנים): לא נתקע בלולאה
        db.add(Availability(user_id=miriam.id, unavailable_until=until, substitute_id=chana.id))
        db.commit()
        assert acting_ids(db, miriam) == {miriam.id, dvora.id, chana.id}
        assert acting_ids(db, bracha) == {bracha.id}
    finally:
        db.query(Availability).delete()
        db.commit()
