"""FIX68 (#352): יצירה במקביל לאותו יום, ולוח העומס עם מזהה ענק (סריקה 8, ממצאים 1 ו-3)."""
import threading
import time as _time
from itertools import count

from fastapi.testclient import TestClient

from app.clock import today
from app.main import app
from app.models import ApprovalRequest, Event, EventStatus, RequestStatus, Specialization, Subject
from app.services import events as svc
from app.services.school_calendar import SchoolDays
from tests.conftest import login

_c = count()

SPEC_OF = {"miriam": ("דידקטיקה בחינוך המיוחד", "חינוך מיוחד"), "chana": ("מבני נתונים", "מחשבים"),
           "esther": ("דקדוק אנגלי", "הוראת אנגלית")}


def _day(db):
    return SchoolDays(db).add(today(), 940 + 3 * next(_c))


def _body(db, who, d, **kw):
    subject_name, spec_name = SPEC_OF[who]
    subj = db.query(Subject).filter_by(name=subject_name).one()
    spec = db.query(Specialization).filter_by(name=spec_name).one()
    b = {"type": "internal_exam", "title": f"F68 {who} {d.isoformat()} {next(_c)}", "subject_id": subj.id,
         "group_type": "specialization", "group_id": spec.id, "date": d.isoformat(), "time": "09:00",
         "blocked_before": 0, "fixed": False, "postponable": True}
    b.update(kw)
    return b


def _parallel(*calls):
    out = [None] * len(calls)

    def run(i, f):
        out[i] = f()
    ts = [threading.Thread(target=run, args=(i, f)) for i, f in enumerate(calls)]
    for t in ts:
        t.start()
    for t in ts:
        t.join(60)
    return out


def _slow_check(monkeypatch):
    """השהיה של שנייה אחרי הבדיקה: חלון המרוץ בין הבדיקה לשמירה פתוח בכל הרצה."""
    orig = svc.check_event

    def slow(*a, **kw):
        res = orig(*a, **kw)
        _time.sleep(1.0)
        return res
    monkeypatch.setattr(svc, "check_event", slow)


# ---------- ממצא 1: שתי יצירות במקביל לאותו יום ----------

def test_concurrent_creates_same_day_one_published(db, monkeypatch):
    d = _day(db)
    _slow_check(monkeypatch)
    c1, c2 = TestClient(app), TestClient(app)
    h1, h2 = login(c1, "chana"), login(c2, "miriam")
    b1, b2 = _body(db, "chana", d, confirm_load=True), _body(db, "miriam", d, confirm_load=True)
    r1, r2 = _parallel(lambda: c1.post("/api/events", headers=h1, json=b1),
                       lambda: c2.post("/api/events", headers=h2, json=b2))
    assert r1.status_code == 200 and r2.status_code == 200, (r1.text, r2.text)
    statuses = sorted([r1.json()["status"], r2.json()["status"]])
    db.expire_all()
    published = db.query(Event).filter(Event.date == d, Event.status == EventStatus.published).count()
    # אחת מתפרסמת, והשנייה רואה אותה: התנגשות (לא נשמרה)
    assert published == 1, statuses
    loser = r1.json() if r1.json()["status"] != "published" else r2.json()
    assert loser["saved"] is False and loser["has_clash"], loser


def test_concurrent_creates_with_send_request_one_waits_for_approval(db, monkeypatch):
    d = _day(db)
    _slow_check(monkeypatch)
    c1, c2 = TestClient(app), TestClient(app)
    h1, h2 = login(c1, "chana"), login(c2, "miriam")
    b1 = _body(db, "chana", d, confirm_load=True, send_request=True)
    b2 = _body(db, "miriam", d, confirm_load=True, send_request=True)
    r1, r2 = _parallel(lambda: c1.post("/api/events", headers=h1, json=b1),
                       lambda: c2.post("/api/events", headers=h2, json=b2))
    assert r1.status_code == 200 and r2.status_code == 200, (r1.text, r2.text)
    assert sorted([r1.json()["status"], r2.json()["status"]]) == ["pending_approval", "published"]
    waiting = r1.json() if r1.json()["status"] == "pending_approval" else r2.json()
    db.expire_all()
    req = db.get(ApprovalRequest, waiting["request_id"])
    assert req.status == RequestStatus.pending and len(req.decisions) == 1


def test_concurrent_publish_drafts_same_day(db, monkeypatch):
    """"לאשר ולפרסם" של שתי טיוטות לאותו יום, באותו רגע: גם כאן רק אחת מתפרסמת."""
    d = _day(db)
    c = TestClient(app)
    ids = []
    for who in ("chana", "miriam"):
        r = c.post("/api/events", headers=login(c, who), json=_body(db, who, d, draft=True))
        assert r.json()["status"] == "draft", r.text
        ids.append(r.json()["event"]["id"])
    _slow_check(monkeypatch)
    c1, c2 = TestClient(app), TestClient(app)
    h1, h2 = login(c1, "chana"), login(c2, "miriam")
    body = {"confirm_load": True}
    r1, r2 = _parallel(lambda: c1.post(f"/api/events/{ids[0]}/publish", headers=h1, json=body),
                       lambda: c2.post(f"/api/events/{ids[1]}/publish", headers=h2, json=body))
    assert r1.status_code == 200 and r2.status_code == 200, (r1.text, r2.text)
    db.expire_all()
    published = db.query(Event).filter(Event.id.in_(ids), Event.status == EventStatus.published).count()
    assert published == 1, (r1.json()["status"], r2.json()["status"])


# ---------- ממצא 3: לוח העומס עם מזהה גדול ----------

def test_load_map_huge_participant_id_is_400(db):
    c = TestClient(app, raise_server_exceptions=False)
    r = c.get("/api/conflicts/load-map", headers=login(c, "chana"),
              params={"month": "2027-03", "participants": "1,99999999999"})
    assert r.status_code == 400, r.text
    assert "רשימת משתתפות לא תקינה" in r.text


def test_load_map_huge_add_and_exclude_ids_are_400(db):
    c = TestClient(app, raise_server_exceptions=False)
    h = login(c, "chana")
    spec = db.query(Specialization).filter_by(name="מחשבים").one()
    base = {"month": "2027-03", "group_type": "specialization", "group_id": spec.id}
    for key in ("add_ids", "exclude_ids"):
        r = c.get("/api/conflicts/load-map", headers=h, params={**base, key: [99999999999]})
        assert r.status_code == 400, (key, r.text)
    r = c.get("/api/conflicts/load-map", headers=h, params={"month": "2027-03", "participants": "0,-5"})
    assert r.status_code == 400, r.text


def test_engine_ignores_out_of_range_ids(db):
    """רשת ביטחון במנוע: מזהה שלא נכנס ל-integer לא קיים ממילא, ולא מפיל את השאילתה."""
    from app.services import clash as engine
    p = engine.ProposedEvent(date=_day(db), student_ids={1, 99999999999}, type="internal_exam",
                             blocked_before=0, blocked_after=0)
    assert isinstance(engine.check(db, p), list)


def test_double_click_on_publish_draft_publishes_once(db, monkeypatch):
    """לחיצה כפולה על "לאשר ולפרסם": השנייה קוראת את הסטטוס אחרי שהראשונה נשמרה, ולא מפרסמת שוב."""
    d = _day(db)
    c = TestClient(app)
    h = login(c, "chana")
    r = c.post("/api/events", headers=h, json=_body(db, "chana", d, draft=True))
    eid = r.json()["event"]["id"]
    _slow_check(monkeypatch)
    c1, c2 = TestClient(app), TestClient(app)
    r1, r2 = _parallel(lambda: c1.post(f"/api/events/{eid}/publish", headers=h, json={"confirm_load": True}),
                       lambda: c2.post(f"/api/events/{eid}/publish", headers=h, json={"confirm_load": True}))
    assert sorted([r1.status_code, r2.status_code]) == [200, 400], (r1.text, r2.text)


def test_concurrent_date_changes_to_same_day(db, monkeypatch):
    """שני מבחנים שפורסמו זזים באותו רגע לאותו יום: רק אחד זז, והשני מקבל התנגשות."""
    days = [_day(db) for _ in range(3)]
    c = TestClient(app)
    ids = []
    for who, d in zip(("chana", "miriam"), days):
        r = c.post("/api/events", headers=login(c, who),
                   json=_body(db, who, d, confirm_load=True, max_postpone_days=60))
        assert r.json()["status"] == "published", r.text
        ids.append(r.json()["event"]["id"])
    _slow_check(monkeypatch)
    c1, c2 = TestClient(app), TestClient(app)
    h1, h2 = login(c1, "chana"), login(c2, "miriam")
    body = {"date": days[2].isoformat(), "reason": "בדיקה", "confirm_friday": True}
    r1, r2 = _parallel(lambda: c1.post(f"/api/events/{ids[0]}/change-date", headers=h1, json=body),
                       lambda: c2.post(f"/api/events/{ids[1]}/change-date", headers=h2, json=body))
    assert r1.status_code == 200 and r2.status_code == 200, (r1.text, r2.text)
    assert sorted([r1.json()["saved"], r2.json()["saved"]]) == [False, True], (r1.text, r2.text)
