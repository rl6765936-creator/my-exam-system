"""עוזרת חכמה לצוות (אפיון §8.9, החלטה 1740): POST /api/assistant.

ספק AI מזויף מחזיר תשובה קבועה מראש, וכך נבדקים: ההתאמה בשרת לנתונים אמיתיים, ריק כשיש ספק, הרשאות,
מה נשלח ל-AI (רק המשפט, בלי ת"ז), ו"העוזרת לא זמינה כרגע". ספק הדמה – בלי פנייה החוצה.
"""
from datetime import time, timedelta
from typing import Any

import pytest

from app.clock import today
from app.config import Settings, settings
from app.models import Event, EventStatus, EventType, GroupType, Specialization, Student, Subject, User
from app.routers import assistant as assistant_router
from app.services import ai, assistant
from tests.test_route_roles import parse_route_roles

STUDENT, COORD, KODESH, SEC, SUPER, MGMT = "talmida", "miriam", "bracha", "sara", "rivka", "leah"
FUTURE = (today() + timedelta(days=30)).isoformat()


class Fake(ai.AIProvider):
    """מחזיר את Fake.answer, ושומר מה נשלח אליו."""
    name = "fake"
    answer: dict[str, Any] = {}
    sent: list[tuple[str, str, dict]] = []

    def complete(self, instructions, text, schema):
        Fake.sent.append((instructions, text, schema))
        return dict(Fake.answer)


class Down(ai.AIProvider):
    name = "down"

    def complete(self, instructions, text, schema):
        raise ai.AIError("timeout")


@pytest.fixture(autouse=True)
def _fresh_rate_limit():
    """מונה הבקשות בזיכרון: מתחילים כל בדיקה מאפס, ולא משאירים ספירה לבדיקות אחרות."""
    assistant_router.reset_rate_limit()
    yield
    assistant_router.reset_rate_limit()


@pytest.fixture()
def fake(monkeypatch):
    monkeypatch.setitem(ai.PROVIDERS, "fake", Fake)
    monkeypatch.setattr(settings, "ai_backend", "fake")
    Fake.sent = []

    def set_answer(**kw):
        Fake.answer = {"action": "none", **kw}
    return set_answer


def _ask(client, as_, who, text="משפט", status=200):
    r = client.post("/api/assistant", json={"text": text}, headers=as_(who))
    assert r.status_code == status, r.text
    return r.json()


def _ids(db):
    miriam = db.query(User).filter_by(username="miriam").one()
    subj = db.query(Subject).filter_by(name="לקויות למידה").one()
    spec = db.query(Specialization).filter_by(name="חינוך מיוחד").one()
    return miriam, subj, spec


# ---------- הרשאות ----------

@pytest.mark.parametrize("who", [STUDENT, COORD, KODESH, SEC, SUPER, MGMT])
def test_roles(client, as_, fake, who):
    """כל הצוות; תלמידה – 403."""
    fake()
    r = client.post("/api/assistant", json={"text": "שלום"}, headers=as_(who))
    assert r.status_code == (403 if who == STUDENT else 200), r.text


def test_actions_per_role(db):
    """כל משתמשת מקבלת רק פעולות שמותרות לה."""
    users = {u.username: u for u in db.query(User).filter(User.username.in_([COORD, SEC, MGMT])).all()}
    assert assistant.allowed_actions(users[COORD]) == ["create_event", "find_student", "check_debts", "navigate"]
    assert assistant.allowed_actions(users[SEC]) == ["create_event", "find_student", "navigate"]
    assert assistant.allowed_actions(users[MGMT]) == ["navigate"]


def test_pages_match_route_roles(db):
    """הדפים של העוזרת – אותם תפקידים כמו ROUTE_ROLES בלקוח, לכל משתמשת דמו."""
    client_roles = parse_route_roles()
    for path in assistant.PAGES:
        assert path in client_roles, f"{path} לא נמצא ב-ROUTE_ROLES"
    for username in (STUDENT, COORD, SEC, SUPER, MGMT):
        u = db.query(User).filter_by(username=username).one()
        mine = set(u.roles or [])
        if mine & {"secretary"} and mine & {"super_role"}:
            mine.add("secretary_super")
        for path in assistant.PAGES:
            assert (path in assistant.allowed_pages(u)) == bool(client_roles[path] & mine), (username, path)


def test_forbidden_action_from_ai_is_refused(client, as_, fake):
    """גם אם ה-AI החזיר פעולה שלא נשלחה לו – השרת בודק בעצמו."""
    fake(action="check_debts", national_id="[מספר1]")
    res = _ask(client, as_, SEC, "חובות של 123456789")
    assert res["action"] == "none" and res["link"] is None and res["prefill"] is None


CAN_COORD = ("על זה אני לא יכולה לעזור. אני יכולה לפתוח טופס אירוע ממולא, לחפש תלמידה, לבדוק חובות השלמה "
             "ולעבור לדפים במערכת.")
CAN_SEC = "על זה אני לא יכולה לעזור. אני יכולה לפתוח טופס אירוע ממולא, לחפש תלמידה ולעבור לדפים במערכת."


@pytest.mark.parametrize(("who", "expected"), [(COORD, CAN_COORD), (SEC, CAN_SEC)])
def test_none_lists_only_allowed_actions(client, as_, fake, who, expected):
    """בקשה שלא מתאימה לאף פעולה, וגם משפט ריק: מה כן אפשר – רק הפעולות שמותרות לה (מזכירה – בלי חובות)."""
    fake(action="none")
    res = _ask(client, as_, who, "מה מזג האוויר")
    assert res["action"] == "none" and res["link"] is None and res["message"] == expected
    sent = len(Fake.sent)
    assert _ask(client, as_, who, "   ")["message"] == expected
    assert len(Fake.sent) == sent  # משפט ריק לא נשלח ל-AI


def test_forbidden_action_message_unchanged(client, as_, fake):
    fake(action="check_debts", national_id="[מספר1]")
    assert _ask(client, as_, SEC, "חובות של 123456789")["message"] == "הפעולה הזו לא זמינה לך."


def test_page_not_allowed(client, as_, fake):
    fake(action="navigate", page="/admin/settings")
    res = _ask(client, as_, COORD, "הגדרות מערכת")
    assert res["action"] == "none" and res["link"] is None
    fake(action="navigate", page="/postpone")
    res = _ask(client, as_, COORD, "איפה מאשרים בקשות דחייה")
    assert res["action"] == "navigate" and res["link"] == "/postpone"


# ---------- מה נשלח ל-AI ----------

def test_only_sentence_sent_and_numbers_masked(client, as_, fake):
    fake(action="none")
    _ask(client, as_, COORD, "מה החובות של תלמידה עם ת\"ז 123456789 בשעה 10:30")
    instructions, text, schema = Fake.sent[-1]
    assert "123456789" not in text and "123456789" not in instructions
    assert "[מספר1]" in text and "10:30" in text
    assert today().isoformat() in instructions
    assert schema["properties"]["action"]["enum"] == ["create_event", "find_student", "check_debts", "navigate", "none"]
    # רק הדפים שמותרים לה
    assert "/admin/settings" not in instructions and "/admin/settings" not in schema["properties"]["page"]["enum"]


@pytest.mark.parametrize("nid", ["123-456-789", "123 456 789", "12 34 5678", "050-1234567"])
def test_numbers_with_dashes_or_spaces_masked(client, as_, fake, nid):
    """ספרות עם מקפים או רווחים ביניהן, 5 ומעלה בסך הכול – מוסתרות, ושום חלק מהמספר לא יוצא."""
    fake(action="none")
    _ask(client, as_, COORD, f"מה החובות של {nid} בשעה 10:30")
    text = Fake.sent[-1][1]
    assert text == "מה החובות של [מספר1] בשעה 10:30"


def test_mask_keeps_dates_times_and_short_numbers():
    masked, found = assistant.mask_numbers("כיתה 11 2 ב-21-12-2026 10 30, 2026-12-22, 21 12 26, חדר 1234, 10:30")
    assert found == {} and masked.startswith("כיתה 11 2 ב-21-12-2026")
    masked, found = assistant.mask_numbers("ת\"ז 123-456-789 ו-987654321")
    assert masked == "ת\"ז [מספר1] ו-[מספר2]" and found == {"[מספר1]": "123-456-789", "[מספר2]": "987654321"}


def test_check_debts_nid_with_dashes(client, as_, fake, db):
    """ת"ז שנכתבה עם מקפים: מוסתרת מה-AI, וחוזרת בשרת לחיפוש התלמידה."""
    st = db.query(Student).order_by(Student.id).first()
    nid = st.national_id.zfill(9)
    fake(action="check_debts", national_id="[מספר1]")
    res = _ask(client, as_, COORD, f"החובות של {nid[:3]}-{nid[3:6]}-{nid[6:]}")
    assert nid not in Fake.sent[-1][1] and nid[:3] + "-" not in Fake.sent[-1][1]
    assert res["prefill"]["search"] == st.national_id


# ---------- יצירת אירוע ----------

def test_create_event_matches_real_data(client, as_, fake, db):
    miriam, subj, spec = _ids(db)
    fake(action="create_event", event_type="internal_exam", subject="לקויות למידה", group="חינוך מיוחד",
         date=FUTURE, time="10:00", duration_hours=1.5, description="פרקים 1–3")
    res = _ask(client, as_, COORD, "לקבוע מבחן")
    assert res["action"] == "create_event" and res["link"] == "/events/new"
    p = res["prefill"]
    assert p["type"] == "internal_exam" and p["subject_id"] == subj.id and p["title"] == subj.name
    assert p["group"] == f"specialization:{spec.id}"
    assert p["date"] == FUTURE and p["time"] == "10:00" and p["duration_hours"] == 1.5
    assert p["description"] == "פרקים 1–3" and p["on_behalf_of"] is None
    assert res["missing"] == []
    assert {"סוג", "מקצוע", "קבוצה", "תאריך", "שעה", "משך", "תיאור"} <= set(res["filled"])


def test_create_event_unsure_stays_empty(client, as_, fake):
    """מקצוע של מרכזת אחרת, קבוצה שלא קיימת, תאריך שעבר, שעה לא תקינה, משך לא סביר – ריק.
    מקצוע וקבוצה שנכתבו עוברים לשיחה כמו שנכתבו (said), ולא ל-missing.
    המורה – שדה חופשי: נכתבת כמו שנאמרה, גם כשאין לה אירועים קודמים."""
    past = (today() - timedelta(days=1)).isoformat()
    fake(action="create_event", event_type="internal_exam", subject="תכנות", group="יא 2", date=past,
         time="25:00", teacher="מורה שלא קיימת בכלל", duration_hours=40)
    res = _ask(client, as_, COORD, "לקבוע מבחן")
    p = res["prefill"]
    for k in ("subject_id", "group", "date", "time", "duration_hours"):
        assert p.get(k) is None, k
    assert p["teacher_name"] == "מורה שלא קיימת בכלל" and "מורה" in res["filled"]
    assert set(res["missing"]) == {"תאריך", "שעה", "משך"}
    assert res["said"] == {"subject": "תכנות", "group": "יא 2"}


def test_create_event_restores_numbers_in_title_and_description(client, as_, fake):
    """מספר ארוך שהוסתר מה-AI חוזר למקומו בשם ובתיאור. סימן שלא היה במשפט – נשאר כמו שהוא."""
    fake(action="create_event", event_type="trip", title="טיול לחדר [מספר1]",
         description="הסעה בטלפון [מספר2], חדר [מספר9]")
    res = _ask(client, as_, COORD, "טיול לחדר 12345, הסעה בטלפון 050-1234567")
    assert "12345" not in Fake.sent[-1][1] and "1234567" not in Fake.sent[-1][1]
    p = res["prefill"]
    assert p["title"] == "טיול לחדר 12345"
    assert p["description"] == "הסעה בטלפון 050-1234567, חדר [מספר9]"


@pytest.fixture()
def teacher_event(db):
    miriam, subj, _ = _ids(db)
    e = Event(title="מבחן מורה עוזרת", subject_id=subj.id, owner_id=miriam.id, status=EventStatus.published,
              type=EventType.internal_exam, group_type=GroupType.institution, group_id=None,
              date=today() + timedelta(days=60), time=time(9, 0), teacher_name="גב׳ שולמית עוזרן")
    db.add(e)
    db.commit()
    yield e
    db.delete(e)
    db.commit()


def test_teacher_existing_spelling_only_for_same_name(client, as_, fake, teacher_event):
    """אותו שם בכתיב אחר (גרשיים, אות סופית, רווחים) – הכתיב הקיים. שם חלקי לא מושלם לשם קיים."""
    fake(action="create_event", teacher="גב' שולמית   עוזרנ")
    assert _ask(client, as_, COORD, "לקבוע מבחן")["prefill"]["teacher_name"] == "גב׳ שולמית עוזרן"
    fake(action="create_event", teacher="עוזרן")
    assert _ask(client, as_, COORD, "לקבוע מבחן")["prefill"]["teacher_name"] == "עוזרן"


def test_secretary_gets_coordinator_of_subject(client, as_, fake, db):
    """מזכירה: המרכזת של המקצוע נבחרת "בשם מרכזת", והקבוצה – מהקבוצות של אותה מרכזת."""
    miriam, subj, spec = _ids(db)
    fake(action="create_event", event_type="internal_exam", subject="לקויות", group="חינוך מיוחד")
    res = _ask(client, as_, SEC, "לקבוע מבחן")
    p = res["prefill"]
    assert p["subject_id"] == subj.id and p["on_behalf_of"] == miriam.id
    assert p["group"] == f"specialization:{spec.id}"
    assert "מרכזת" in res["filled"]


def test_secretary_without_subject_group_empty(client, as_, fake):
    """מזכירה בלי מקצוע: לא ידוע בשם איזו מרכזת – הקבוצה נשארת ריקה, ומה שנכתב עובר לשיחה."""
    fake(action="create_event", group="חינוך מיוחד")
    res = _ask(client, as_, SEC, "לקבוע אירוע")
    assert (res["prefill"] or {}).get("group") is None and res["said"]["group"] == "חינוך מיוחד"


def test_ambiguous_subject_empty(client, as_, fake):
    """"ד" מתאים לשני מקצועות של מרים – לא מנחשים: ריק, ומה שנכתב עובר לשיחה."""
    fake(action="create_event", subject="ד")
    res = _ask(client, as_, COORD, "לקבוע מבחן")
    assert (res["prefill"] or {}).get("subject_id") is None and res["said"]["subject"] == "ד"
    assert res["missing"] == []


def test_partial_match_reported_as_near(client, as_, fake, db):
    """התאמה קרובה אחת (לא שם זהה) ממולאת, ומדווחת ב-near כדי שהחלונית תכתוב מה מולא. שם זהה – לא."""
    _, subj, _ = _ids(db)
    fake(action="create_event", event_type="internal_exam", subject="לקויות", group="חינוך מיוחד")
    res = _ask(client, as_, COORD, "לקבוע מבחן")
    assert res["prefill"]["subject_id"] == subj.id
    assert res["near"] == [{"field": "subject", "said": "לקויות", "label": subj.name}]


def test_instructions_ask_for_written_text():
    """ה-AI מתבקש להחזיר מקצוע וקבוצה כמו שנכתבו, גם כשלא ברור איך הם נקראים במערכת."""
    from app.services import assistant as svc
    text = svc.instructions(today(), ["create_event"], {})
    assert "גם כשלא ברור איך הם נקראים במערכת" in text
    props = svc.schema(["create_event"], [])["properties"]
    assert "כפי שנכתב" in props["subject"]["description"] and "כפי שנכתבה" in props["group"]["description"]


# ---------- תלמידה וחובות ----------

def test_find_student_secretary(client, as_, fake, db):
    st = db.query(Student).order_by(Student.id).first()
    fake(action="find_student", student_name=f"{st.first_name} {st.last_name}")
    res = _ask(client, as_, SEC, "איפה הפרטים")
    assert res["link"] == "/secretary/students" and res["prefill"]["search"] == f"{st.first_name} {st.last_name}"
    fake(action="find_student", student_name="שם שלא קיים כלל")
    res = _ask(client, as_, SEC, "איפה הפרטים")
    assert res["link"] == "/secretary/students" and res["prefill"] is None and res["missing"] == ["תלמידה"]


def test_check_debts_by_nid(client, as_, fake, db):
    st = db.query(Student).order_by(Student.id).first()
    fake(action="check_debts", national_id="[מספר1]")
    res = _ask(client, as_, COORD, f"מה החובות של תלמידה עם ת\"ז {st.national_id}")
    assert res["link"] == "/coordinator/makeup-lookup" and res["prefill"]["search"] == st.national_id
    # מספר שלא הופיע במשפט לא מתקבל; ת"ז שלא קיימת – ריק
    fake(action="check_debts", national_id="999999999")
    res = _ask(client, as_, COORD, "מה החובות של תלמידה עם ת\"ז 000000018")
    assert res["prefill"] is None and res["missing"] == ["תלמידה"]


# ---------- ספק לא זמין, ספק הדמה, הגדרות פריסה ----------

def test_unavailable(client, as_, monkeypatch):
    monkeypatch.setitem(ai.PROVIDERS, "down", Down)
    monkeypatch.setattr(settings, "ai_backend", "down")
    r = client.post("/api/assistant", json={"text": "לקבוע מבחן"}, headers=as_(COORD))
    assert r.status_code == 503
    assert r.json()["code"] == "assistant_unavailable" and r.json()["message_he"] == "העוזרת לא זמינה כרגע"


def test_openai_without_key_unavailable(client, as_, monkeypatch):
    monkeypatch.setattr(settings, "ai_backend", "openai")
    monkeypatch.setattr(settings, "openai_api_key", None)
    r = client.post("/api/assistant", json={"text": "לקבוע מבחן"}, headers=as_(COORD))
    assert r.status_code == 503


def test_dummy_provider_is_predictable(client, as_, monkeypatch):
    monkeypatch.setattr(settings, "ai_backend", "dummy")
    a = _ask(client, as_, COORD, "לקבוע מבחן")
    b = _ask(client, as_, COORD, "לקבוע מבחן")
    assert a == b and a["action"] == "create_event" and a["prefill"]["type"] == "internal_exam"
    assert _ask(client, as_, COORD, "איפה מאשרים בקשות דחייה")["link"] == "/postpone"


def test_text_too_long(client, as_, fake):
    fake()
    assert assistant.MAX_TEXT == 200
    r = client.post("/api/assistant", json={"text": "א" * 201}, headers=as_(COORD))
    assert r.status_code == 400, r.text
    assert r.json()["code"] == "text_too_long" and "200" in r.json()["message_he"]
    assert Fake.sent == []  # לא נשלח ל-AI
    assert client.post("/api/assistant", json={"text": "א" * 200}, headers=as_(COORD)).status_code == 200
    # בקשה ענקית – נחסמת כבר בקליטה (Field max_length), בלי להגיע ל-AI
    assert client.post("/api/assistant", json={"text": "א" * 1001}, headers=as_(COORD)).status_code == 422
    assert len(Fake.sent) == 1


def test_rate_limit_per_user(client, as_, fake, monkeypatch):
    """עד 20 בקשות בדקה לכל משתמשת. ה-21 – 429 בעברית, בלי פנייה ל-AI; משתמשת אחרת לא מושפעת; אחרי דקה – שוב מותר."""
    clock = [1000.0]
    monkeypatch.setattr(assistant_router, "_now", lambda: clock[0])
    fake()
    for _ in range(assistant_router.RATE_LIMIT):
        _ask(client, as_, COORD, "שלום")
    r = client.post("/api/assistant", json={"text": "שלום"}, headers=as_(COORD))
    assert r.status_code == 429, r.text
    assert r.json()["code"] == "too_many_requests"
    assert r.json()["message_he"] == "יותר מדי בקשות, אפשר לנסות שוב בעוד דקה"
    assert len(Fake.sent) == 20
    _ask(client, as_, SEC, "שלום")  # מונה נפרד לכל משתמשת
    clock[0] += 59
    _ask(client, as_, COORD, "שלום", status=429)
    clock[0] += 2
    _ask(client, as_, COORD, "שלום")


def test_enabled_flag_in_health(client, monkeypatch):
    """הכפתור מוצג לפי assistant_enabled ב-/health: ב-staging/production עם ספק הדמה – לא; בפיתוח מקומי – כן."""
    assert client.get("/health").json()["assistant_enabled"] is True  # local + dummy
    monkeypatch.setattr(settings, "app_env", "production")
    monkeypatch.setattr(settings, "ai_backend", "dummy")
    assert client.get("/health").json()["assistant_enabled"] is False
    monkeypatch.setattr(settings, "ai_backend", "openai")
    assert client.get("/health").json()["assistant_enabled"] is True
    monkeypatch.setattr(settings, "app_env", "staging")
    monkeypatch.setattr(settings, "ai_backend", "dummy")
    assert assistant.enabled() is False


def test_deployment_requires_openai_key():
    base = dict(app_env="staging", jwt_secret="x" * 40, frontend_url="https://a", cors_origins="https://a")
    assert any("OPENAI_API_KEY" in e for e in Settings(**base, ai_backend="openai", openai_api_key=None).deployment_errors())
    assert not any("OPENAI" in e for e in Settings(**base, ai_backend="openai", openai_api_key="sk-x").deployment_errors())
    assert any("AI_BACKEND" in e for e in Settings(**base, ai_backend="gpt").deployment_errors())
    assert not any("OPENAI" in e for e in Settings(**base, ai_backend="dummy").deployment_errors())
