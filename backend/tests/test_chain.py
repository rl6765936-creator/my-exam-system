"""שרשרת החלפות: חיפוש, הצעה, אישור וביצוע (Issue #166, C2; משימות 086, 087).

עסקי §6.1.2, §8.2 · טכנולוגי §4.4, §5.4, §15.3 · UML §7.2, BR-09, F5 · הצעת האפיון 18.12 §3, §6.2 · החלטות 830–840.

כל בדיקה יוצרת אירועים באזור משלה בלוח (`_base()`, מרווח של 130 ימי לימודים), כדי שלא יתנגשו בנתוני הדמו או זו בזו.
חנה (מחשבים) מתנגשת עם מרים (חינוך מיוחד, 6 משותפות), אסתר (הוראת אנגלית, 3) ודבורה (גננות, 3).
מרים ואסתר אין להן תלמידות משותפות: מבחן שלהן באותו יום לא מתנגש.
"""
from datetime import date, time, timedelta
from itertools import count

import pytest

from app.clock import today
from app.models import (
    ApprovalRequest, Availability, Chain, Debt, DebtReason, DebtStatus, Event, EventStatus, EventType,
    GroupType, History, HomeClass, Notification, RequestStatus, Specialization, Subject, User,
)
from app.services import app_settings, chain
from app.services import events as ev_svc
from app.services.groups import build_participants, participant_ids
from app.services.school_calendar import SchoolDays

_counter = count()


def _base(db) -> date:
    """נקודת התחלה משלה לכל בדיקה, רחוקה מנתוני הדמו ומשאר הבדיקות."""
    return SchoolDays(db).add(today(), 1000 + 130 * next(_counter))


def _days(db, n: int) -> list[date]:
    """n ימי לימודים רצופים (הראשון הוא נקודת ההתחלה של הבדיקה)."""
    sd = SchoolDays(db)
    b = _base(db)
    return [sd.add(b, i) for i in range(n)]


SPEC_OF = {"miriam": ("דידקטיקה בחינוך המיוחד", "חינוך מיוחד"), "chana": ("מבני נתונים", "מחשבים"),
           "esther": ("דקדוק אנגלי", "הוראת אנגלית"), "dvora": ("התפתחות הילד", "גננות")}


def _user(db, username) -> User:
    return db.query(User).filter_by(username=username).one()


def _event(db, who, d, *, type=EventType.internal_exam, status=EventStatus.published, **kw) -> Event:
    """אירוע ישירות במסד (בלי הטופס), עם כל הקבוצה כמשתתפות."""
    subject_name, spec_name = SPEC_OF[who]
    subj = db.query(Subject).filter_by(name=subject_name).one()
    spec = db.query(Specialization).filter_by(name=spec_name).one()
    fields = dict(type=type, title=f"C2 {subject_name} {d.isoformat()} #{next(_counter)}", subject_id=subj.id,
                  group_type=GroupType.specialization, group_id=spec.id, date=d, time=time(9, 0),
                  blocked_before=0, blocked_after=0, fixed=False, postponable=True, allow_advance=True,
                  owner_id=_user(db, who).id, status=status)
    fields.update(kw)
    e = Event(**fields)
    db.add(e)
    db.flush()
    build_participants(db, e)
    db.commit()
    return e


def _kodesh(db, d, **kw) -> Event:
    """מבחן קודש (כיתת אם) של פסי."""
    subj = db.query(Subject).filter_by(name="השקפה").one()
    hc = db.query(HomeClass).order_by(HomeClass.id).first()
    fields = dict(type=EventType.internal_exam, title=f"C2 קודש {d.isoformat()} #{next(_counter)}",
                  subject_id=subj.id, group_type=GroupType.home_class, group_id=hc.id, date=d, time=time(9, 0),
                  blocked_before=0, blocked_after=0, fixed=False, postponable=True, allow_advance=True,
                  owner_id=_user(db, "pessi").id, status=EventStatus.published)
    fields.update(kw)
    e = Event(**fields)
    db.add(e)
    db.flush()
    build_participants(db, e)
    db.commit()
    return e


def _steps(option) -> list[tuple[int, date]]:
    return [(s["event_id"], date.fromisoformat(s["to"])) for s in option["steps"]]


@pytest.fixture()
def no_availability(db):
    db.query(Availability).delete()
    db.commit()
    yield
    db.query(Availability).delete()
    db.commit()


@pytest.fixture()
def ceiling(db):
    """משנה את תקרת השרשרת בטבלת ההגדרות, ומחזיר אותה בסוף."""
    def _set(n):
        from app.models import Setting
        db.get(Setting, "chain.max_swaps").value = n
        db.commit()
        app_settings.invalidate()
    yield _set
    _set(3)


def _dates_of(db, ids):
    db.expire_all()
    return {i: db.get(Event, i).date for i in ids}


# ======================= [086] חיפוש =======================

def test_finds_chain_of_one_extra_exam_and_changes_nothing(db):
    """מבחן של מרים לא יכול ליום של מבחן של חנה: חנה זזה, והשרשרת מוצעת בלי לשנות כלום (BR-09)."""
    d = _days(db, 6)
    a = _event(db, "miriam", d[1])
    b = _event(db, "chana", d[3])
    before = _dates_of(db, [a.id, b.id])
    opts = chain.search(db, a, d[3])
    assert opts, "אמורה להימצא שרשרת"
    first = opts[0]
    assert first["exams"] == 2
    assert _steps(first)[0] == (a.id, d[3])
    assert first["steps"][1]["event_id"] == b.id and first["steps"][1]["to"] != d[3].isoformat()
    # תחזית: מרכזות, תלמידות, מבחנים
    assert first["coordinators"] == ["חנה", "מרים"] or len(first["coordinators"]) == 2
    assert first["approvers"] == [b.owner.full_name]
    assert first["students"] == len(participant_ids(a) | participant_ids(b))
    assert _dates_of(db, [a.id, b.id]) == before
    assert db.query(ApprovalRequest).filter_by(event_id=a.id).count() == 0


def test_swap_into_the_day_the_first_exam_vacated(db):
    """"מבחן 1 עובר למקום של מבחן 2": היום שמבחן 1 פינה פנוי למבחן 2. ביום שאחרי יש מבחן אחר, שגם הוא מתנגש."""
    d = _days(db, 6)
    a = _event(db, "miriam", d[1])
    b = _event(db, "chana", d[2], max_postpone_days=3)
    _event(db, "miriam", d[3])  # חוסם את ההזזה של חנה קדימה
    opts = chain.search(db, a, d[2], max_exams=2)
    assert opts
    assert all(o["exams"] == 2 for o in opts)
    assert any(_steps(o) == [(a.id, d[2]), (b.id, d[1])] for o in opts), [_steps(o) for o in opts]


def test_three_exam_chain_and_ceiling_is_a_setting(db, ceiling):
    """מבחן 1 למקום של 2, ומבחן 2 למקום של 3, ומבחן 3 ליום פנוי: שלושה מבחנים. התקרה מההגדרות (ברירת מחדל 3)."""
    d = _days(db, 8)
    a = _event(db, "miriam", d[1])
    b = _event(db, "chana", d[3], max_postpone_days=1, allow_advance=False)  # יכולה רק ליום אחד קדימה
    c = _event(db, "esther", d[4], max_postpone_days=1, allow_advance=False)
    assert app_settings.get("chain.max_swaps") == 3
    opts = chain.search(db, a, d[3])
    assert [_steps(o) for o in opts] == [[(a.id, d[3]), (b.id, d[4]), (c.id, d[5])]]
    assert opts[0]["exams"] == 3
    assert opts[0]["approvers"] == sorted([b.owner.full_name, c.owner.full_name])
    # התקרה נקראת מהטבלה: ב-2 אין שרשרת
    ceiling(2)
    assert chain.search(db, a, d[3]) == []
    ceiling(3)
    assert len(chain.search(db, a, d[3])) == 1
    assert chain.search(db, a, d[3], max_exams=2) == []


def test_ceiling_counts_exams_including_the_first(db):
    d = _days(db, 8)
    a = _event(db, "miriam", d[1])
    b = _event(db, "chana", d[3], max_postpone_days=1, allow_advance=False)
    assert chain.search(db, a, d[3], max_exams=1) == []
    two = chain.search(db, a, d[3], max_exams=2)
    assert two and all(o["exams"] == 2 for o in two) and b.id in [s["event_id"] for s in two[0]["steps"]]


def test_fixed_and_not_postponable_exams_do_not_move(db):
    d = _days(db, 6)
    a = _event(db, "miriam", d[1])
    _event(db, "chana", d[3], fixed=True)
    assert chain.search(db, a, d[3]) == []
    d2 = _days(db, 6)
    a2 = _event(db, "miriam", d2[1])
    _event(db, "chana", d2[3], postponable=False)
    assert chain.search(db, a2, d2[3]) == []


def test_respects_postpone_and_advance_ranges(db):
    d = _days(db, 12)
    a = _event(db, "miriam", d[1])
    b = _event(db, "chana", d[5], max_postpone_days=2, allow_advance=False)
    for o in chain.search(db, a, d[5]):
        for s in o["steps"][1:]:
            to = date.fromisoformat(s["to"])
            assert to > d[5], "בלי הקדמה"
            assert SchoolDays(db).between(d[5] + timedelta(days=1), to + timedelta(days=1)) <= 2
    # הקדמה מותרת בטווח של יום אחד בלבד
    d3 = _days(db, 12)
    a3 = _event(db, "miriam", d3[1])
    b3 = _event(db, "chana", d3[5], postponable=True, max_postpone_days=1, allow_advance=True, max_advance_days=1)
    ok = {date.fromisoformat(s["to"]) for o in chain.search(db, a3, d3[5], limit=20) for s in o["steps"][1:]}
    assert ok and ok <= {d3[4], d3[6]}, ok
    assert b3.id and b.id


def test_external_exam_never_moves(db):
    d = _days(db, 6)
    a = _event(db, "miriam", d[1])
    _event(db, "chana", d[3], type=EventType.external_exam, fixed=True, postponable=False, allow_advance=False)
    assert chain.search(db, a, d[3]) == []
    # וגם מבחן חיצוני לא מתחיל שרשרת
    ext = _event(db, "miriam", d[4], type=EventType.external_exam, fixed=True, postponable=False, allow_advance=False)
    _event(db, "chana", d[5])
    assert chain.search(db, ext, d[5]) == []


def test_blocked_days_of_the_moved_exam_are_checked_on_the_whole_chain(db):
    """UML §7.2: מבחן שזז מזיז איתו ימים חסומים, והם נבדקים על כל השרשרת. חנה עם יום חסום אחרי המבחן שלה:
    היום שלפני המבחן החדש של מרים (d3) וביום שלפני מבחן אחר של מרים (d6) יוצרים התנגשות בימים החסומים."""
    d = _days(db, 12)
    a = _event(db, "miriam", d[1])
    b = _event(db, "chana", d[3], blocked_after=1, max_postpone_days=3)
    _event(db, "miriam", d[6])
    opts = chain.search(db, a, d[3], max_exams=2, limit=20)
    targets = {date.fromisoformat(o["steps"][1]["to"]) for o in opts}
    assert d[4] in targets and d[1] in targets
    assert d[2] not in targets, "היום החסום של חנה (אחרי d2) הוא d3, שמרים תפסה"
    assert d[5] not in targets, "היום החסום של חנה (אחרי d5) הוא d6, ושם מבחן של מרים"
    # אחרי ההזזה אין התנגשות בכלל, גם בימים החסומים
    for o in opts:
        moves = {s["event_id"]: date.fromisoformat(s["to"]) for s in o["steps"]}
        ev = chain.World(db, a, d[3]).evaluate(moves)
        assert not ev.dead and not ev.blockers
    assert b.id


def test_shortest_chain_first_then_fewest_students(db):
    d = _days(db, 10)
    a = _event(db, "miriam", d[1])
    b = _event(db, "chana", d[3], max_postpone_days=3)
    opts = chain.search(db, a, d[3], limit=3)
    assert [o["exams"] for o in opts] == sorted(o["exams"] for o in opts)
    assert opts[0]["exams"] == 2
    assert b.id == opts[0]["steps"][1]["event_id"]


def test_kodesh_exam_cannot_start_or_join_a_chain(db):
    d = _days(db, 8)
    k = _kodesh(db, d[1])
    _event(db, "miriam", d[3])
    assert chain.search(db, k, d[3]) == []
    assert not chain.movable(k)


def test_kodesh_exam_does_not_move_students_go_to_its_makeup(db):
    """מבחן קודש לא זז. תלמידה שמבחן הקודש שלה ביום החדש של מבחן שהוזז עוברת להשלמה של מבחן הקודש (הצעה 18.12 §3)."""
    d = _days(db, 8)
    a = _event(db, "miriam", d[1])
    b = _event(db, "chana", d[3])
    k = _kodesh(db, d[3])
    shared = participant_ids(a) & participant_ids(k)
    assert shared, "בנתוני הדמו יש תלמידות משותפות לכיתת האם ולחינוך מיוחד"
    opts = chain.search(db, a, d[3])
    assert opts
    o = opts[0]
    assert k.id not in [s["event_id"] for s in o["steps"]], "מבחן קודש לא זז"
    mk = {m["event_id"]: m for m in o["kodesh_makeups"]}
    assert set(mk[k.id]["student_ids"]) == shared
    assert mk[k.id]["can_return"] is False  # שעה זהה, בלי משך: אי אפשר לעשות את שניהם
    assert o["kodesh_students"] == len(shared)
    assert k.owner.full_name in o["approvers"] and b.owner.full_name in o["approvers"]


def test_kodesh_student_may_return_when_hours_allow_both(db):
    d = _days(db, 8)
    a = _event(db, "miriam", d[1], time=time(10, 0), duration_minutes=60)
    _event(db, "chana", d[3], time=time(10, 0), duration_minutes=60)  # באותה שעה: מתנגשת, ולכן חנה זזה
    k = _kodesh(db, d[3], time=time(8, 0), duration_minutes=60)
    opts = chain.search(db, a, d[3])
    assert opts
    mk = {m["event_id"]: m for m in opts[0]["kodesh_makeups"]}
    assert mk[k.id]["can_return"] is True
    assert chain.stale_reason is not None


def test_search_with_rule_error_or_same_day_returns_nothing(db):
    d = _days(db, 6)
    a = _event(db, "miriam", d[1], postponable=True, max_postpone_days=1)
    _event(db, "chana", d[5])
    assert chain.search(db, a, d[5]) == []  # מעבר למקסימום ימי הדחייה של המבחן עצמו
    assert chain.search(db, a, a.date) == []


# ======================= [087] הצעה, אישור וביצוע =======================

def _send(client, as_, a, steps, who="miriam", reason="הזזה לצורך מבחן"):
    return client.post(f"/api/events/{a.id}/chain", headers=as_(who), json={"steps": steps, "reason": reason})


def _preview(client, as_, a, d, who="miriam"):
    r = client.post(f"/api/events/{a.id}/chain/preview", headers=as_(who), json={"date": d.isoformat()})
    assert r.status_code == 200, r.text
    return r.json()


def test_preview_returns_forecast_and_changes_nothing(client, as_, db):
    d = _days(db, 6)
    a = _event(db, "miriam", d[1])
    b = _event(db, "chana", d[3])
    out = _preview(client, as_, a, d[3])
    assert out["ceiling"] == 3 and out["explanation"] is None
    c = out["chains"][0]
    assert c["exams"] == 2 and c["approvers"] and c["students"] > 0 and c["coordinators"]
    assert {s["event_id"] for s in c["steps"]} == {a.id, b.id}
    assert _dates_of(db, [a.id, b.id]) == {a.id: d[1], b.id: d[3]}
    assert db.query(ApprovalRequest).filter_by(event_id=a.id).count() == 0


def test_preview_without_chain_explains_and_offers_free_dates(client, as_, db):
    d = _days(db, 8)
    a = _event(db, "miriam", d[1])
    _event(db, "chana", d[3], fixed=True)
    out = _preview(client, as_, a, d[3])
    assert out["chains"] == []
    assert out["explanation"] and "שרשרת" in out["explanation"]
    assert out["alternatives"], "מועדים פנויים"


def test_change_date_preview_carries_chains(client, as_, db):
    d = _days(db, 6)
    a = _event(db, "miriam", d[1])
    _event(db, "chana", d[3])
    r = client.post(f"/api/events/{a.id}/change-date/preview", headers=as_("miriam"), json={"date": d[3].isoformat()})
    assert r.status_code == 200
    assert r.json()["chains"] and r.json()["chain_ceiling"] == 3


def test_send_creates_one_request_for_all_coordinators_and_moves_nothing(client, as_, db, no_availability):
    d = _days(db, 8)
    a = _event(db, "miriam", d[1])
    b = _event(db, "chana", d[3], max_postpone_days=1, allow_advance=False)
    c = _event(db, "esther", d[4], max_postpone_days=1, allow_advance=False)
    steps = _preview(client, as_, a, d[3])["chains"][0]["steps"]
    r = _send(client, as_, a, steps)
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "pending"
    db.expire_all()
    reqs = db.query(ApprovalRequest).filter_by(event_id=a.id, kind="chain").all()
    assert len(reqs) == 1
    req = reqs[0]
    assert {v.approver_id for v in req.decisions} == {b.owner_id, c.owner_id}
    row = db.query(Chain).filter_by(request_id=req.id).one()
    assert [(s["event_id"], s["to"]) for s in row.steps] == [(a.id, d[3].isoformat()), (b.id, d[4].isoformat()),
                                                             (c.id, d[5].isoformat())]
    assert _dates_of(db, [a.id, b.id, c.id]) == {a.id: d[1], b.id: d[3], c.id: d[4]}
    # דף הבקשה מציג את הצעדים לפי הסדר
    page = client.get(f"/api/approvals/{req.id}", headers=as_("chana")).json()
    assert page["kind"] == "chain" and [s["event_id"] for s in page["chain"]["steps"]] == [a.id, b.id, c.id]


def test_chain_without_approvers_moves_every_exam_at_once(client, as_, db, no_availability):
    """FIX3 (#203): כל המבחנים של השולחת עצמה, אין מי שתאשר – השרשרת מבוצעת מיד ולא רק מסומנת כמאושרת."""
    d = _days(db, 8)
    a = _event(db, "miriam", d[1])
    b = _event(db, "miriam", d[3], max_postpone_days=1, allow_advance=False)
    steps = _preview(client, as_, a, d[3])["chains"][0]["steps"]
    r = _send(client, as_, a, steps)
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "approved"
    db.expire_all()
    assert _dates_of(db, [a.id, b.id]) == {a.id: d[3], b.id: d[4]}
    for e in (a, b):
        assert db.query(History).filter_by(entity_type="event", entity_id=e.id, action="שינוי תאריך (שרשרת)").count() == 1


def test_all_approve_then_everything_moves_in_one_transaction(client, as_, db, no_availability):
    d = _days(db, 8)
    a = _event(db, "miriam", d[1])
    b = _event(db, "chana", d[3], max_postpone_days=1, allow_advance=False)
    c = _event(db, "esther", d[4], max_postpone_days=1, allow_advance=False)
    steps = _preview(client, as_, a, d[3])["chains"][0]["steps"]
    rid = _send(client, as_, a, steps).json()["request_id"]
    # אחרי אישור של אחת בלבד – שום דבר לא זז
    r = client.post(f"/api/approvals/{rid}/vote", headers=as_("chana"), json={"decision": "approved"})
    assert r.status_code == 200 and r.json()["status"] == "pending"
    assert _dates_of(db, [a.id, b.id, c.id]) == {a.id: d[1], b.id: d[3], c.id: d[4]}
    r = client.post(f"/api/approvals/{rid}/vote", headers=as_("esther"), json={"decision": "approved"})
    assert r.status_code == 200 and r.json()["status"] == "approved"
    assert _dates_of(db, [a.id, b.id, c.id]) == {a.id: d[3], b.id: d[4], c.id: d[5]}
    # כל הזזה נרשמה בהיסטוריה כשרשרת, והתלמידות קיבלו הודעה
    for e in (a, b, c):
        assert db.query(History).filter_by(entity_type="event", entity_id=e.id, action="שינוי תאריך (שרשרת)").count() == 1
        assert db.query(Notification).filter_by(kind="event_moved", ref_id=e.id).count() >= 1
    # אחרי השרשרת אין התנגשויות בין המבחנים
    for e in (a, b, c):
        db.refresh(e)
        assert not [f for f in ev_svc.check_event(db, e) if f.kind == "clash"]
    assert db.get(ApprovalRequest, rid).status == RequestStatus.approved


def test_all_or_nothing_when_a_step_fails(client, as_, db, no_availability, monkeypatch):
    """כשל באמצע הביצוע מבטל את הכול: אף מבחן לא זז, והבקשה נשארת ממתינה (BR-09, טרנזקציה אחת)."""
    d = _days(db, 8)
    a = _event(db, "miriam", d[1])
    b = _event(db, "chana", d[3], max_postpone_days=1, allow_advance=False)
    c = _event(db, "esther", d[4], max_postpone_days=1, allow_advance=False)
    steps = _preview(client, as_, a, d[3])["chains"][0]["steps"]
    rid = _send(client, as_, a, steps).json()["request_id"]
    client.post(f"/api/approvals/{rid}/vote", headers=as_("chana"), json={"decision": "approved"})
    real = ev_svc.apply_date_change
    calls = []

    def boom(db_, event, *args, **kw):
        calls.append(event.id)
        if len(calls) == 2:
            raise RuntimeError("כשל באמצע")
        return real(db_, event, *args, **kw)
    monkeypatch.setattr(ev_svc, "apply_date_change", boom)
    from fastapi.testclient import TestClient

    from app.main import app
    safe = TestClient(app, raise_server_exceptions=False)
    h = as_("esther")
    r = safe.post(f"/api/approvals/{rid}/vote", headers=h, json={"decision": "approved"})
    assert r.status_code == 500 and len(calls) == 2
    monkeypatch.undo()
    assert _dates_of(db, [a.id, b.id, c.id]) == {a.id: d[1], b.id: d[3], c.id: d[4]}
    db.expire_all()
    req = db.get(ApprovalRequest, rid)
    assert req.status == RequestStatus.pending
    assert [v.decision for v in sorted(req.decisions, key=lambda v: v.id)].count("approved") == 1


def test_one_coordinator_rejects_nothing_moves_and_a_different_solution_is_found(client, as_, db, no_availability):
    """מרכזת אחת מסרבת: אף מבחן לא זז, והמערכת מחפשת פתרון אחר (לא מבטלים הכול) – ההזזה שנדחתה לא מוצעת שוב."""
    d = _days(db, 10)
    a = _event(db, "miriam", d[1])
    b = _event(db, "chana", d[3], max_postpone_days=3)
    before = _dates_of(db, [a.id, b.id])
    first = _preview(client, as_, a, d[3])["chains"]
    assert len(first) >= 2
    chosen = first[0]
    rid = _send(client, as_, a, chosen["steps"]).json()["request_id"]
    r = client.post(f"/api/approvals/{rid}/vote", headers=as_("chana"),
                    json={"decision": "rejected", "note": "יש לי אירוע ביום הזה"})
    assert r.status_code == 200 and r.json()["status"] == "rejected"
    assert _dates_of(db, [a.id, b.id]) == before
    # המבקשת קיבלה הצעה לפתרון אחר, עם קישור לפתיחת התחזית
    db.expire_all()
    n = db.query(Notification).filter_by(user_id=_user(db, "miriam").id, kind="chain_again", ref_id=rid).one()
    assert "נמצא פתרון אחר" in n.body and f"date={d[3].isoformat()}" in n.link
    # והתחזית הבאה לא כוללת את ההזזה שנדחתה
    again = _preview(client, as_, a, d[3])["chains"]
    assert again
    rejected_move = (chosen["steps"][1]["event_id"], chosen["steps"][1]["to"])
    assert all((s["event_id"], s["to"]) != rejected_move for o in again for s in o["steps"])
    # אפשר לשלוח את הפתרון האחר
    again_id = _send(client, as_, a, again[0]["steps"]).json()["request_id"]
    assert again_id != rid
    assert b.id


def test_chain_again_handled_after_a_new_chain_is_sent(client, as_, db, no_availability):
    """החלטה 1032: נשלחה שרשרת חדשה למבחן – "שרשרת ההחלפות לא יצאה לפועל" טופלה."""
    d = _days(db, 10)
    a = _event(db, "miriam", d[1])
    _event(db, "chana", d[3], max_postpone_days=3)
    rid = _send(client, as_, a, _preview(client, as_, a, d[3])["chains"][0]["steps"]).json()["request_id"]
    client.post(f"/api/approvals/{rid}/vote", headers=as_("chana"), json={"decision": "rejected", "note": "לא"})
    db.expire_all()
    n = db.query(Notification).filter_by(user_id=_user(db, "miriam").id, kind="chain_again", ref_id=rid).one()
    assert n.needs_action and n.handled_at is None
    _send(client, as_, a, _preview(client, as_, a, d[3])["chains"][0]["steps"])
    db.expire_all()
    assert db.get(Notification, n.id).handled_at is not None


def test_chain_again_handled_when_the_exam_is_cancelled(client, as_, db, no_availability):
    d = _days(db, 10)
    a = _event(db, "miriam", d[1])
    _event(db, "chana", d[3], max_postpone_days=3)
    rid = _send(client, as_, a, _preview(client, as_, a, d[3])["chains"][0]["steps"]).json()["request_id"]
    client.post(f"/api/approvals/{rid}/vote", headers=as_("chana"), json={"decision": "rejected", "note": "לא"})
    r = client.post(f"/api/events/{a.id}/cancel", headers=as_("miriam"), json={"reason": "בוטל"})
    assert r.status_code == 200, r.text
    db.expire_all()
    n = db.query(Notification).filter_by(user_id=_user(db, "miriam").id, kind="chain_again", ref_id=rid).one()
    assert n.handled_at is not None


def test_rejection_with_no_other_solution_says_so(client, as_, db, no_availability):
    d = _days(db, 8)
    a = _event(db, "miriam", d[1])
    b = _event(db, "chana", d[3], max_postpone_days=1, allow_advance=False)
    chosen = _preview(client, as_, a, d[3])["chains"][0]
    assert len(chosen["steps"]) == 2 and b.id
    rid = _send(client, as_, a, chosen["steps"]).json()["request_id"]
    client.post(f"/api/approvals/{rid}/vote", headers=as_("chana"), json={"decision": "rejected", "note": "לא מתאים"})
    db.expire_all()
    n = db.query(Notification).filter_by(user_id=_user(db, "miriam").id, kind="chain_again", ref_id=rid).one()
    assert "לא נמצא פתרון אחר" in n.body


def test_chain_cancelled_and_recomputed_when_an_exam_changed_while_waiting(client, as_, db, no_availability):
    """F5, טכנולוגי §5.4: מבחן בשרשרת השתנה בזמן ההמתנה – השרשרת נכשלת ומחושבת מחדש, ושום דבר לא זז."""
    d = _days(db, 10)
    a = _event(db, "miriam", d[1])
    b = _event(db, "chana", d[3], max_postpone_days=3)
    c = _event(db, "esther", d[4], max_postpone_days=1, allow_advance=False)
    chosen = _preview(client, as_, a, d[3])["chains"][0]
    steps = chosen["steps"]
    assert len(steps) == 2
    rid = _send(client, as_, a, steps).json()["request_id"]
    # בזמן ההמתנה מרכזת אחרת תופסת את היום שאליו חנה אמורה לזוז
    taken = date.fromisoformat(steps[1]["to"])
    _event(db, "dvora", taken)
    _event(db, "miriam", taken)
    r = client.post(f"/api/approvals/{rid}/vote", headers=as_("chana"), json={"decision": "approved"})
    assert r.status_code == 200
    db.expire_all()
    req = db.get(ApprovalRequest, rid)
    assert req.status == RequestStatus.cancelled and "התנגשות" in (req.close_reason or "")
    assert db.get(Event, a.id).date == d[1] and db.get(Event, b.id).date == d[3]
    assert db.query(Notification).filter_by(user_id=_user(db, "miriam").id, kind="chain_again", ref_id=rid).count() == 1
    assert c.id


def test_chain_cancelled_when_a_moved_exam_was_edited(db, no_availability, as_, client):
    d = _days(db, 8)
    a = _event(db, "miriam", d[1])
    b = _event(db, "chana", d[3], max_postpone_days=1, allow_advance=False)
    chosen = _preview(client, as_, a, d[3])["chains"][0]
    rid = _send(client, as_, a, chosen["steps"]).json()["request_id"]
    b2 = db.get(Event, b.id)
    b2.date = SchoolDays(db).add(d[3], 5)  # החזקה שינתה את התאריך מחוץ לשרשרת
    db.commit()
    req = db.get(ApprovalRequest, rid)
    assert "השתנה" in (chain.stale_reason(db, req) or "")
    client.post(f"/api/approvals/{rid}/vote", headers=as_("chana"), json={"decision": "approved"})
    db.expire_all()
    assert db.get(ApprovalRequest, rid).status == RequestStatus.cancelled
    assert db.get(Event, a.id).date == d[1]


def test_stale_proposal_is_rejected_on_send(client, as_, db, no_availability):
    d = _days(db, 8)
    a = _event(db, "miriam", d[1])
    _event(db, "chana", d[3], max_postpone_days=1, allow_advance=False)
    steps = _preview(client, as_, a, d[3])["chains"][0]["steps"]
    _event(db, "dvora", d[4])
    _event(db, "miriam", d[4])  # היום שחנה הייתה אמורה לזוז אליו נתפס
    r = _send(client, as_, a, steps)
    assert r.status_code == 400 and "כבר לא אפשרית" in r.text


def test_send_needs_a_reason_and_a_published_exam(client, as_, db, no_availability):
    d = _days(db, 8)
    a = _event(db, "miriam", d[1])
    _event(db, "chana", d[3])
    steps = _preview(client, as_, a, d[3])["chains"][0]["steps"]
    r = client.post(f"/api/events/{a.id}/chain", headers=as_("miriam"), json={"steps": steps, "reason": "  "})
    assert r.status_code == 400
    draft = _event(db, "miriam", d[5], status=EventStatus.draft)
    r = client.post(f"/api/events/{draft.id}/chain", headers=as_("miriam"), json={"steps": steps, "reason": "x"})
    assert r.status_code == 400


def test_chain_locks_the_other_exams_while_a_request_is_open(client, as_, db, no_availability):
    d = _days(db, 8)
    a = _event(db, "miriam", d[1])
    b = _event(db, "chana", d[3], max_postpone_days=1, allow_advance=False)
    steps = _preview(client, as_, a, d[3])["chains"][0]["steps"]
    # על המבחן של חנה כבר יש בקשת שינוי תאריך פתוחה
    r = client.post(f"/api/events/{b.id}/change-date", headers=as_("chana"),
                    json={"date": SchoolDays(db).add(d[3], 1).isoformat(), "reason": "x", "send_request": True})
    assert r.status_code == 200
    db.expire_all()
    if db.query(ApprovalRequest).filter_by(event_id=b.id, status="pending").count():
        r = _send(client, as_, a, steps)
        assert r.status_code == 409 and r.json()["detail"]["code"] == "event_locked"


def test_secretary_sends_on_behalf_and_it_is_recorded(client, as_, db, no_availability):
    d = _days(db, 8)
    a = _event(db, "miriam", d[1], typed_by_id=_user(db, "sara").id)
    _event(db, "chana", d[3])
    steps = _preview(client, as_, a, d[3], who="sara")["chains"][0]["steps"]
    r = _send(client, as_, a, steps, who="sara")
    assert r.status_code == 200, r.text
    db.expire_all()
    req = db.get(ApprovalRequest, r.json()["request_id"])
    assert req.requester_id == _user(db, "miriam").id
    assert db.query(History).filter_by(entity_type="approval", entity_id=req.id, action="נשלחה בשם המרכזת").count() == 1


# ======================= מבחני קודש בשרשרת =======================

def _kodesh_chain(client, as_, db, **kw):
    d = _days(db, 8)
    a = _event(db, "miriam", d[1], **kw.get("a", {}))
    b = _event(db, "chana", d[3], **kw.get("b", {}))
    k = _kodesh(db, d[3], **kw.get("k", {}))
    chosen = _preview(client, as_, a, d[3])["chains"][0]
    rid = _send(client, as_, a, chosen["steps"]).json()["request_id"]
    return d, a, b, k, rid


def test_kodesh_students_go_to_makeup_after_everyone_approved(client, as_, db, no_availability):
    d, a, b, k, rid = _kodesh_chain(client, as_, db)
    shared = participant_ids(a) & participant_ids(k)
    db.expire_all()
    req = db.get(ApprovalRequest, rid)
    # מרכזת הקודש (פסי) מאשרת כמו כל מרכזת שנפגעת
    assert {v.approver_id for v in req.decisions} == {b.owner_id, k.owner_id}
    assert db.query(Debt).filter(Debt.event_id == k.id).count() == 0, "לפני האישור שום דבר לא זז"
    client.post(f"/api/approvals/{rid}/vote", headers=as_("chana"), json={"decision": "approved"})
    r = client.post(f"/api/approvals/{rid}/vote", headers=as_("pessi"), json={"decision": "approved"})
    assert r.json()["status"] == "approved"
    db.expire_all()
    assert db.get(Event, k.id).date == d[3], "מבחן הקודש לא זז"
    assert db.get(Event, a.id).date == d[3]
    debts = db.query(Debt).filter(Debt.event_id == k.id).all()
    assert {x.student_id for x in debts} == shared
    assert all(x.reason == DebtReason.postponement_approved for x in debts)
    assert db.query(Notification).filter_by(kind="chain_kodesh_makeup").count() >= len(shared)
    row = db.query(Chain).filter_by(request_id=rid).one()
    assert sorted(i for m in row.kodesh_makeups for i in m["debt_ids"]) == sorted(x.id for x in debts)
    # הודעה אחת לתלמידה על המעבר להשלמה, בלי "נפתחה לך השלמה" נוספת (החלטה 1034)
    for x in debts:
        kinds = [n.kind for n in db.query(Notification).filter(Notification.student_id == x.student_id,
                                                                Notification.title.contains(k.title))]
        assert kinds.count("chain_kodesh_makeup") == 1 and "debt_new" not in kinds, kinds


def _set_excluded(db, event_id: int, student_id: int, excluded: bool) -> None:
    from app.models import EventParticipant
    db.query(EventParticipant).filter_by(event_id=event_id, student_id=student_id).one().manually_excluded = excluded
    db.commit()


def test_kodesh_students_are_recomputed_when_the_lists_changed_while_waiting(client, as_, db, no_availability):
    """FIX41 (#294, החלטה 1120): בזמן ההמתנה לאישור נוספה למבחן בשרשרת תלמידה שיש לה מבחן קודש ביום היעד, והוצאה
    ממנו תלמידה אחרת. בביצוע הראשונה עוברת להשלמת קודש (ומקבלת הודעה), והשנייה לא – ולא נשארים שני מבחנים ביום."""
    d = _days(db, 8)
    a = _event(db, "miriam", d[1])
    _event(db, "chana", d[3])  # המתנגש שזז: השרשרת היא a ← d[3], וחנה זזה
    k = _kodesh(db, d[3])
    shared = sorted(participant_ids(a) & participant_ids(k))
    assert len(shared) >= 3
    added, removed = shared[0], shared[1]
    _set_excluded(db, a.id, added, True)  # בזמן השליחה היא לא ברשימה של מבחן a
    chosen = _preview(client, as_, a, d[3])["chains"][0]
    mk = {m["event_id"]: m for m in chosen["kodesh_makeups"]}
    assert added not in mk[k.id]["student_ids"] and removed in mk[k.id]["student_ids"]
    rid = _send(client, as_, a, chosen["steps"]).json()["request_id"]
    # בזמן ההמתנה: מוסיפים את added לרשימה של a, ומוציאים את removed
    _set_excluded(db, a.id, added, False)
    _set_excluded(db, a.id, removed, True)
    client.post(f"/api/approvals/{rid}/vote", headers=as_("chana"), json={"decision": "approved"})
    r = client.post(f"/api/approvals/{rid}/vote", headers=as_("pessi"), json={"decision": "approved"})
    assert r.json()["status"] == "approved", "תלמידה שנוספה למבחן קודש שכבר ידוע לא מבטלת את השרשרת"
    db.expire_all()
    assert db.get(Event, a.id).date == d[3]
    debts = {x.student_id for x in db.query(Debt).filter(Debt.event_id == k.id)}
    assert added in debts, "התלמידה שנוספה בינתיים עוברת להשלמת קודש"
    assert removed not in debts, "התלמידה שהוצאה בינתיים לא עוברת להשלמה"
    assert debts == (set(shared) - {removed})
    sent = {n.student_id for n in db.query(Notification).filter_by(kind="chain_kodesh_makeup", ref_id=k.id)}
    assert added in sent and removed not in sent
    row = db.query(Chain).filter_by(request_id=rid).one()
    assert set(row.kodesh_makeups[0]["student_ids"]) == set(shared) - {removed}


def test_kodesh_student_can_return_when_hours_allow_and_not_otherwise(client, as_, db, no_availability):
    from app.models import Student
    # שעות שמאפשרות את שניהם: היא יכולה לחזור ליום המקורי
    d, a, b, k, rid = _kodesh_chain(
        client, as_, db, a={"time": time(10, 0), "duration_minutes": 60}, b={"time": time(10, 0), "duration_minutes": 60},
        k={"time": time(8, 0), "duration_minutes": 60})
    client.post(f"/api/approvals/{rid}/vote", headers=as_("chana"), json={"decision": "approved"})
    client.post(f"/api/approvals/{rid}/vote", headers=as_("pessi"), json={"decision": "approved"})
    db.expire_all()
    debt = db.query(Debt).filter(Debt.event_id == k.id).first()
    assert debt is not None
    st = db.get(Student, debt.student_id)
    assert chain.can_return(db, st.id, db.get(Event, k.id))
    chain.return_to_kodesh_day(db, st, db.get(Event, k.id), _user(db, "pessi"))
    db.commit()
    db.expire_all()
    assert db.get(Debt, debt.id).status == DebtStatus.cancelled
    assert not chain.can_return(db, st.id, db.get(Event, k.id))


def test_kodesh_student_cannot_return_when_hours_overlap(client, as_, db, no_availability):
    from fastapi import HTTPException

    from app.models import Student
    d, a, b, k, rid = _kodesh_chain(client, as_, db)
    client.post(f"/api/approvals/{rid}/vote", headers=as_("chana"), json={"decision": "approved"})
    client.post(f"/api/approvals/{rid}/vote", headers=as_("pessi"), json={"decision": "approved"})
    db.expire_all()
    debt = db.query(Debt).filter(Debt.event_id == k.id).first()
    st = db.get(Student, debt.student_id)
    assert not chain.can_return(db, st.id, db.get(Event, k.id))
    with pytest.raises(HTTPException):
        chain.return_to_kodesh_day(db, st, db.get(Event, k.id), _user(db, "pessi"))


# ======================= הרשאות =======================

@pytest.mark.parametrize("who,code", [
    ("miriam", 200),  # המרכזת של המבחן
    ("chana", 403),  # מרכזת אחרת
    ("bracha", 403),  # אחראית קודש: המבחן לא של כיתת אם
    ("sara", 403),  # מזכירה: רק על אירוע שהוקלד בשם מרכזת
    ("rivka", 403),  # מזכירת-על, כמו מזכירה
    ("leah", 403),  # הנהלה: צפייה בלבד
    ("talmida", 403),
])
def test_permissions_per_role(client, as_, db, who, code):
    d = _days(db, 6)
    a = _event(db, "miriam", d[1])
    _event(db, "chana", d[3])
    r = client.post(f"/api/events/{a.id}/chain/preview", headers=as_(who), json={"date": d[3].isoformat()})
    assert r.status_code == code, r.text
    r = client.post(f"/api/events/{a.id}/chain", headers=as_(who), json={"steps": [], "reason": "x"})
    assert r.status_code == (400 if code == 200 else code), r.text
    assert db.query(ApprovalRequest).filter_by(event_id=a.id).count() == 0


def test_secretary_on_behalf_may_preview_and_no_token_is_401(client, as_, db):
    d = _days(db, 6)
    a = _event(db, "miriam", d[1], typed_by_id=_user(db, "sara").id)
    _event(db, "chana", d[3])
    r = client.post(f"/api/events/{a.id}/chain/preview", headers=as_("sara"), json={"date": d[3].isoformat()})
    assert r.status_code == 200
    r = client.post(f"/api/events/{a.id}/chain/preview", json={"date": d[3].isoformat()})
    assert r.status_code == 401
    r = client.post(f"/api/events/{a.id}/chain", json={"steps": [], "reason": "x"})
    assert r.status_code == 401


def test_only_the_affected_coordinators_vote_and_view_the_chain_request(client, as_, db, no_availability):
    d = _days(db, 8)
    a = _event(db, "miriam", d[1])
    _event(db, "chana", d[3], max_postpone_days=1, allow_advance=False)
    steps = _preview(client, as_, a, d[3])["chains"][0]["steps"]
    rid = _send(client, as_, a, steps).json()["request_id"]
    assert client.post(f"/api/approvals/{rid}/vote", headers=as_("dvora"),
                       json={"decision": "approved"}).status_code == 403
    assert client.post(f"/api/approvals/{rid}/vote", headers=as_("talmida"),
                       json={"decision": "approved"}).status_code == 403
    assert client.get(f"/api/approvals/{rid}", headers=as_("dvora")).status_code == 403
    assert client.get(f"/api/approvals/{rid}", headers=as_("chana")).status_code == 200
    assert client.get(f"/api/approvals/{rid}", headers=as_("miriam")).status_code == 200
    assert client.get(f"/api/approvals/{rid}", headers=as_("sara")).status_code == 200
    # דחייה בלי נימוק נדחית
    assert client.post(f"/api/approvals/{rid}/vote", headers=as_("chana"),
                       json={"decision": "rejected"}).status_code == 400


# ======================= חזרה ליום המקורי: מסך התלמידה =======================

def test_student_returns_to_the_original_day_through_the_api(client, as_, db, no_availability):
    from app.models import ExamResult  # noqa: F401
    d, a, b, k, rid = _kodesh_chain(
        client, as_, db, a={"time": time(10, 0), "duration_minutes": 60}, b={"time": time(10, 0), "duration_minutes": 60},
        k={"time": time(8, 0), "duration_minutes": 60})
    client.post(f"/api/approvals/{rid}/vote", headers=as_("chana"), json={"decision": "approved"})
    client.post(f"/api/approvals/{rid}/vote", headers=as_("pessi"), json={"decision": "approved"})
    db.expire_all()
    debt = db.query(Debt).filter(Debt.event_id == k.id).first()
    assert debt is not None
    login = db.query(User).filter_by(student_id=debt.student_id).one().username
    cards = client.get("/api/me/duties", headers=as_(login)).json()["cards"]
    card = next(c for c in cards if c["id"] == debt.id)
    assert card["can_return_to_original"] is True
    # תלמידה אחרת לא יכולה לחזור במקומה, ומרכזת לא קוראת לנקודה הזו
    # תלמידה מהדמו (המזהה הנמוך ביותר), שהסיסמה שלה היא seed.PASSWORD. בלי order_by, first() החזירה בהרצה המלאה
    # לפעמים משתמשת שבדיקה קודמת יצרה עם סיסמה אחרת, וההתחברות נכשלה ב-401 (FIX81)
    other = (db.query(User).filter(User.student_id.isnot(None), User.student_id != debt.student_id)
             .order_by(User.id).first())
    assert client.post(f"/api/me/makeups/{debt.id}/return-to-original", headers=as_(other.username)).status_code == 403
    assert client.post(f"/api/me/makeups/{debt.id}/return-to-original", headers=as_("miriam")).status_code == 403
    assert client.post(f"/api/me/makeups/{debt.id}/return-to-original").status_code == 401
    r = client.post(f"/api/me/makeups/{debt.id}/return-to-original", headers=as_(login))
    assert r.status_code == 200, r.text
    db.expire_all()
    assert db.get(Debt, debt.id).status == DebtStatus.cancelled
    cards = client.get("/api/me/duties", headers=as_(login)).json()["cards"]
    assert debt.id not in [c["id"] for c in cards]
    # פעם שנייה: אין חובה פתוחה
    assert client.post(f"/api/me/makeups/{debt.id}/return-to-original", headers=as_(login)).status_code == 400


# ======================= כשל: הסבר ותאריכים פנויים =======================

def test_no_chain_explains_why_per_case(client, as_, db):
    d = _days(db, 8)
    ext = _event(db, "miriam", d[1], type=EventType.external_exam, fixed=True, postponable=False, allow_advance=False)
    assert "חיצוני" in _preview(client, as_, ext, d[3])["explanation"]
    k = _kodesh(db, d[2])
    r = client.post(f"/api/events/{k.id}/chain/preview", headers=as_("pessi"), json={"date": d[4].isoformat()})
    assert r.status_code == 200 and "קודש" in r.json()["explanation"]
    fixed = _event(db, "miriam", d[5], fixed=True)
    assert "קבוע" in _preview(client, as_, fixed, d[6])["explanation"]
    draft = _event(db, "miriam", d[5], status=EventStatus.draft)
    r = client.post(f"/api/events/{draft.id}/chain/preview", headers=as_("miriam"), json={"date": d[6].isoformat()})
    assert r.status_code == 400


def test_change_date_preview_explains_when_no_chain_exists(client, as_, db):
    d = _days(db, 8)
    a = _event(db, "miriam", d[1])
    _event(db, "chana", d[3], fixed=True)
    r = client.post(f"/api/events/{a.id}/change-date/preview", headers=as_("miriam"), json={"date": d[3].isoformat()})
    out = r.json()
    assert out["chains"] == [] and out["chain_explanation"] and "שרשרת" in out["chain_explanation"]
    assert out["alternatives"], "מועדים פנויים"


def test_delete_pending_kodesh_exam_with_duties_is_refused(client, as_, db, no_availability):
    """מבחן קודש שעוד ממתין לאישור, ותלמידות שלו כבר עברו להשלמה בשרשרת: המחיקה נדחית בהודעה ברורה,
    ולא נכשלת בשגיאת 500 על המפתח הזר של makeup_duties (FIX59, החלטה 1291)."""
    d, a, b, k, rid = _kodesh_chain(client, as_, db, k={"status": EventStatus.pending_approval})
    client.post(f"/api/approvals/{rid}/vote", headers=as_("chana"), json={"decision": "approved"})
    client.post(f"/api/approvals/{rid}/vote", headers=as_("pessi"), json={"decision": "approved"})
    db.expire_all()
    before = db.query(Debt).filter(Debt.event_id == k.id).count()
    assert before > 0
    r = client.delete(f"/api/events/{k.id}", headers=as_("pessi"))
    assert r.status_code == 409 and r.json()["code"] == "event_has_duties", r.text
    db.expire_all()
    assert db.get(Event, k.id) is not None
    assert db.query(Debt).filter(Debt.event_id == k.id).count() == before
