"""FIX70 (#358): התאמה לאפיון – הודעה לבעלת האירוע כשאחרת פועלת בשמה, "כבר טופל על ידי", חזרה מהיעדרות,
שם השנה העברית, בקשה דחופה לבטל שיבוץ, ושמות בסיכום היומי (החלטות 1421–1426)."""
from datetime import timedelta

import pytest
from fastapi import HTTPException

from app import seed
from app.clock import today
from app.models import (
    ApprovalRequest, Event, History, HomeClass, Notification, Subject, User,
)
from app.services import approvals, digest, home
from app.services import makeup_placement as pl
from app.services import super_role as super_svc
from app.services.school_calendar import SchoolDays
from app.services.util import hebrew_year_name
from tests.test_approvals import _body, _publish, _request, no_availability  # noqa: F401
from tests.test_fix53_approvals import _day as _far_day
from tests.test_makeup_placement import _pending as _mk_pending, _slot
from tests.test_postponements import _exam, _pending as _pp_pending


def _user(db, name) -> User:
    return db.query(User).filter_by(username=name).one()


def _last_id(db) -> int:
    return db.query(Notification.id).order_by(Notification.id.desc()).limit(1).scalar() or 0


def _notes(db, user: User, after: int, kind: str | None = None) -> list[Notification]:
    db.expire_all()
    q = db.query(Notification).filter(Notification.user_id == user.id, Notification.id > after)
    if kind:
        q = q.filter(Notification.kind == kind)
    return q.all()


def _for_chana_by_sara(client, as_, db, d, **kw):
    r = client.post("/api/events", headers=as_("sara"),
                    json=_body(db, "chana", d, confirm_load=True, on_behalf_of=_user(db, "chana").id, **kw))
    assert r.status_code == 200, r.text
    return r.json()


def _kodesh_event(client, as_, db, d):
    hc = db.query(HomeClass).first()
    sid = db.query(Subject).filter_by(name="השקפה").one().id
    b = {"type": "internal_exam", "title": f"FIX70 קודש {d.isoformat()}", "subject_id": sid,
         "group_type": "home_class", "group_id": hc.id, "date": d.isoformat(), "time": "09:00",
         "blocked_before": 0, "fixed": False, "confirm_load": True}
    r = client.post("/api/events", headers=as_("pessi"), json=b)
    assert r.status_code == 200 and r.json()["status"] == "published", r.text
    return r.json()["event"]["id"]


# ---------------- 1. ברכה ופסי: שינוי רשימה באירוע של השנייה ----------------

def test_partner_list_change_notifies_owner_as_partner(client, as_, db, no_availability):  # noqa: F811
    pessi = _user(db, "pessi")
    eid = _kodesh_event(client, as_, db, _far_day(db))
    sid = db.get(Event, eid).participants[0].student_id
    mark = _last_id(db)
    r = client.post(f"/api/events/{eid}/participants", headers=as_("bracha"),
                    json={"add": [], "remove": [sid], "reason": "בדיקה"})
    assert r.status_code == 200, r.text
    got = _notes(db, pessi, mark)
    assert [n.kind for n in got if n.kind in ("kodesh_partner", "on_behalf")] == ["kodesh_partner"]
    assert "ברכה" in got[0].title or any("ברכה" in n.title for n in got if n.kind == "kodesh_partner")


# ---------------- 2. מזכירה שפועלת בשם מרכזת ----------------

def test_secretary_list_change_notifies_coordinator(client, as_, db, no_availability):  # noqa: F811
    chana = _user(db, "chana")
    eid = _for_chana_by_sara(client, as_, db, _far_day(db))["event"]["id"]
    sid = db.get(Event, eid).participants[0].student_id
    mark = _last_id(db)
    r = client.post(f"/api/events/{eid}/participants", headers=as_("sara"),
                    json={"add": [], "remove": [sid], "reason": "בדיקה"})
    assert r.status_code == 200, r.text
    titles = [n.title for n in _notes(db, chana, mark, "on_behalf")]
    assert len(titles) == 1 and titles[0].startswith("שרה גבאי שינתה את רשימת הנבחנות בשמך"), titles


def test_secretary_delete_before_publish_notifies_coordinator(client, as_, db, no_availability):  # noqa: F811
    chana = _user(db, "chana")
    eid = _for_chana_by_sara(client, as_, db, _far_day(db), draft=True)["event"]["id"]
    mark = _last_id(db)
    r = client.delete(f"/api/events/{eid}", headers=as_("sara"))
    assert r.status_code == 200, r.text
    got = _notes(db, chana, mark, "on_behalf")
    assert len(got) == 1 and got[0].title.startswith("שרה גבאי מחקה בשמך"), [n.title for n in got]
    assert got[0].link is None  # האירוע כבר לא קיים


def test_coordinator_deleting_her_own_draft_gets_no_notice(client, as_, db, no_availability):  # noqa: F811
    chana = _user(db, "chana")
    r = client.post("/api/events", headers=as_("chana"), json=_body(db, "chana", _far_day(db), draft=True))
    eid = r.json()["event"]["id"]
    mark = _last_id(db)
    assert client.delete(f"/api/events/{eid}", headers=as_("chana")).status_code == 200
    assert _notes(db, chana, mark, "on_behalf") == []


def test_secretary_date_request_notifies_coordinator_and_execution_keeps_typed_by(client, as_, db,
                                                                                 no_availability):  # noqa: F811
    chana, sara = _user(db, "chana"), _user(db, "sara")
    d2, d = _far_day(db), _far_day(db)
    _publish(client, as_, db, "miriam", d)
    eid = _for_chana_by_sara(client, as_, db, d2)["event"]["id"]
    mark = _last_id(db)
    r = client.post(f"/api/events/{eid}/change-date", headers=as_("sara"),
                    json={"date": d.isoformat(), "reason": "בקשה", "send_request": True})
    assert r.status_code == 200 and r.json()["status"] == "pending", r.text
    titles = [n.title for n in _notes(db, chana, mark, "on_behalf")]
    assert len(titles) == 1 and titles[0].startswith("שרה גבאי שלחה בקשת שינוי תאריך בשמך"), titles
    req = db.get(ApprovalRequest, r.json()["request_id"])
    assert req.typed_by_id == sara.id
    # המאשרת מאשרת: התאריך משתנה, ובהיסטוריה של האירוע נשמר שהמזכירה הקלידה
    approvals.vote(db, req, _user(db, "miriam"), "approved", None)
    db.commit()
    db.expire_all()
    assert db.get(Event, eid).date == d
    h = (db.query(History).filter(History.entity_type == "event", History.entity_id == eid,
                                  History.action.like("%תאריך%"))
         .order_by(History.id.desc()).first())
    assert h is not None and (h.actor_id, h.typed_by_id) == (chana.id, sara.id), h and h.action


def test_secretary_chain_request_notifies_coordinator(client, as_, db, monkeypatch, no_availability):  # noqa: F811
    """שרשרת שמזכירה שולחת בשם מרכזת: המרכזת מקבלת הודעה "בשמך"."""
    from app.services import chain
    chana = _user(db, "chana")
    d2, d = _far_day(db), _far_day(db)
    other = _publish(client, as_, db, "miriam", d)
    eid = _for_chana_by_sara(client, as_, db, d2)["event"]["id"]
    step = [{"event_id": eid, "from": d2.isoformat(), "to": d.isoformat(), "coordinator_id": None},
            {"event_id": other, "from": d.isoformat(), "to": d2.isoformat(), "coordinator_id": _user(db, "miriam").id}]
    option = {"steps": step, "kodesh_makeups": [], "exams": []}
    monkeypatch.setattr(chain, "search", lambda *a, **k: [option])
    mark = _last_id(db)
    r = client.post(f"/api/events/{eid}/chain", headers=as_("sara"),
                    json={"steps": step, "reason": "שרשרת", "urgent": False})
    assert r.status_code == 200, r.text
    titles = [n.title for n in _notes(db, chana, mark, "on_behalf")]
    assert len(titles) == 1 and titles[0].startswith("שרה גבאי שלחה בקשת שרשרת החלפות בשמך"), titles


# ---------------- 3. "כבר טופל על ידי X" ----------------

def test_closed_approval_says_who_handled_it(client, as_, db, no_availability):  # noqa: F811
    req, _ = _request(client, as_, db, _far_day(db), urgent=True)
    approvals.vote(db, req, _user(db, "miriam"), "approved", None)
    db.commit()
    with pytest.raises(HTTPException) as ei:
        approvals.vote(db, req, _user(db, "miriam"), "approved", None)
    db.rollback()
    msg = ei.value.detail["message_he"]
    assert _user(db, "miriam").full_name in msg and "כבר טופל" in msg, msg
    r = client.post("/api/super/requests/decide", headers=as_("leah"),
                    json={"type": "approval", "id": req.id, "approve": True, "reason": "דחוף"})
    assert r.status_code == 409 and _user(db, "miriam").full_name in r.json()["message_he"], r.text


def test_handled_postpone_says_who_handled_it(client, as_, db):
    r = _pp_pending(db, _exam(db))
    assert client.post(f"/api/postpone/{r.id}/decide", headers=as_("miriam"),
                       json={"approve": False, "note": "לא"}).status_code == 200
    again = client.post(f"/api/postpone/{r.id}/decide", headers=as_("miriam"), json={"approve": True})
    assert again.status_code in (400, 409) and _user(db, "miriam").full_name in again.json()["message_he"], again.text


def test_handled_makeup_request_says_who_handled_it(db):
    mr = _mk_pending(db)
    pl.decide(db, [mr], _user(db, "miriam"), False, "לא")
    with pytest.raises(HTTPException) as ei:
        pl.decide(db, [mr], _user(db, "miriam"), True, None)
    assert _user(db, "miriam").full_name in str(ei.value.detail), ei.value.detail
    with pytest.raises(HTTPException) as ei:
        super_svc.decide(db, "eligibility", mr.id, _user(db, "leah"), True, "דחוף")
    assert _user(db, "miriam").full_name in str(ei.value.detail), ei.value.detail
    db.rollback()


# ---------------- 4. חזרה מהיעדרות ----------------

def test_back_from_absence_counts_postpone_and_eligibility_decisions(client, as_, db, no_availability):  # noqa: F811
    miriam, dvora = _user(db, "miriam"), _user(db, "dvora")
    approvals.set_availability(db, miriam, today() + timedelta(days=5), dvora.id)
    db.commit()
    pp = _pp_pending(db, _exam(db))
    assert client.post(f"/api/postpone/{pp.id}/decide", headers=as_("dvora"),
                       json={"approve": False, "note": "לא"}).status_code == 200
    mr = _mk_pending(db)
    db.commit()
    r = client.post("/api/makeup-requests/eligibility", headers=as_("dvora"), json={"ids": [mr.id], "approve": True})
    assert r.status_code == 200, r.text
    db.expire_all()
    miriam = _user(db, "miriam")
    mark = _last_id(db)
    approvals.set_availability(db, miriam, None, None)
    db.commit()
    got = _notes(db, miriam, mark, "back")
    assert [n.title for n in got] == ["בזמן שלא היית המחליפה החליטה ב-2 עניינים"]
    assert "בקשת דחייה" in got[0].body and "בקשת השלמה" in got[0].body, got[0].body


# ---------------- 5. שם השנה העברית ----------------

@pytest.mark.parametrize("year,name", [(2026, 'תשפ"ז'), (2027, 'תשפ"ח'), (2029, 'תש"צ'), (2039, 'ת"ת'),
                                       (2014, 'תשע"ה'), (2015, 'תשע"ו'), (2016, 'תשע"ז')])
def test_hebrew_year_name_of_school_year(year, name):
    """שנת הלימודים שמתחילה בסתיו של year היא השנה העברית year + 3761. ט"ו וט"ז – לא י"ה וי"ו."""
    assert hebrew_year_name(year) == name


def test_login_returns_school_year_name(client, db):
    from app.services.school_calendar import school_year_bounds
    r = client.post("/api/auth/login", json={"username": "miriam", "password": seed.PASSWORD})
    assert r.status_code == 200, r.text
    assert r.json()["school_year_name"] == hebrew_year_name(school_year_bounds(today())[0].year)


# ---------------- 6. בקשה דחופה לבטל שיבוץ: גם במייל ----------------

def test_urgent_withdraw_request_is_mailed(db, monkeypatch):
    mr = _mk_pending(db, slot=_slot(db, days=40))
    pl.decide(db, [mr], _user(db, "miriam"), True, None)
    mr.slot.date = SchoolDays(db).add(today(), 1)  # אושרה מזמן, ועכשיו יום ההשלמה קרוב
    sent = []
    monkeypatch.setattr(pl, "notify", lambda db_, to, kind, title, **kw: sent.append((kind, kw)))
    assert pl.withdraw(db, mr, _user(db, "sara"), "לא אוכל")["result"] == "change_requested"
    db.rollback()
    mine = [kw for kind, kw in sent if kind == "makeup_change_new"]
    assert mine and all("email" in kw["channels"] and kw["urgent"] for kw in mine), sent


def test_regular_withdraw_request_is_not_mailed(db, monkeypatch):
    mr = _mk_pending(db, slot=_slot(db, days=40))
    pl.decide(db, [mr], _user(db, "miriam"), True, None)
    sent = []
    monkeypatch.setattr(pl, "notify", lambda db_, to, kind, title, **kw: sent.append((kind, kw)))
    pl.withdraw(db, mr, _user(db, "sara"), "לא אוכל")
    db.rollback()
    mine = [kw for kind, kw in sent if kind == "makeup_change_new"]
    assert mine and all(kw["channels"] == ("in_app",) and not kw.get("urgent") for kw in mine), sent


# ---------------- 7. הסיכום היומי: שמות, מבחן וסיבה ----------------

def test_digest_lists_makeup_requests_with_name_exam_and_reason(db, monkeypatch):
    mr = _mk_pending(db, reason="אחר", text="חתונה של אחותי")
    db.flush()
    miriam = _user(db, "miriam")
    monkeypatch.setattr(home, "PROVIDERS", [p for p in home.PROVIDERS if p.type == "eligibility"])
    name, exam = mr.debt.student.full_name, mr.debt.event.title
    items = digest.collect(db, miriam)
    db.rollback()
    it = next(i for i in items if "בקשות השלמה" in i.title or "בקשת השלמה" in i.title)
    assert it.detail and f"{name} – {exam}" in it.detail, it.detail
    assert "חתונה של אחותי" in it.detail, it.detail


def test_one_makeup_request_title_is_singular(db, monkeypatch):
    from app.services import makeup_requests as mr_svc
    mr = _mk_pending(db)
    db.flush()
    monkeypatch.setattr(mr_svc, "eligibility_queue", lambda *a, **k: [mr])
    items = home.p_eligibility(db, _user(db, "miriam"), {_user(db, "miriam").id})
    db.rollback()
    assert items[0]["title"] == "בקשת השלמה אחת", items[0]["title"]
