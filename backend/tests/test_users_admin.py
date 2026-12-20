"""ניהול משתמשות (FIX48, #311, החלטות 1170–1173): מייל כפול, העברת מקצוע עם הצבעות ממתינות, העברה למושבתת,
הסרת תפקיד מרכזת ממי שיש לה מקצועות, והשבתת מזהה שלא קיים."""
from datetime import timedelta

import pytest

from app import seed
from app.clock import now, today
from app.models import (ApprovalDecision, ApprovalRequest, Availability, Chain, Event, EventStatus, Notification,
                        RequestKind, RequestStatus, Subject, User)


def _login(client, ident, pw=seed.PASSWORD):
    return client.post("/api/auth/login", json={"username": ident, "password": pw})


def _uid(db, username):
    return db.query(User).filter_by(username=username).one().id


def _body(username, roles, email=None, **extra):
    return {"username": username, "full_name": f"בדיקה {username}", "roles": roles, "email": email, **extra}


@pytest.fixture()
def new_user(client, as_, db):
    """יוצרת משתמשות לבדיקה ומוחקת אותן בסוף, כדי שלא ישפיעו על בדיקות אחרות."""
    ids = []

    def make(username, roles, email=None, status=200):
        r = client.post("/api/admin/users", headers=as_("rivka"),
                        json=_body(username, roles, email, password="Temp-12345"))
        assert r.status_code == status, r.text
        if status == 200:
            ids.append(r.json()["id"])
        return r.json()
    yield make
    db.rollback()
    db.query(Notification).filter(Notification.user_id.in_(ids)).delete()
    db.query(Availability).filter(Availability.substitute_id.in_(ids)).delete()
    db.query(User).filter(User.id.in_(ids)).delete()
    db.commit()


# ---------------- 1. מייל כפול ----------------

def test_create_with_taken_email_is_rejected(client, new_user):
    err = new_user("dup1", ["secretary"], " Sara@Example.org ", status=400)
    assert "המייל כבר רשום" in str(err)
    assert _login(client, "sara@example.org").status_code == 200


def test_update_to_taken_email_is_rejected(client, as_, new_user):
    u = new_user("dup2", ["secretary"], "dup2@example.org")
    url = f"/api/admin/users/{u['id']}"
    assert client.put(url, headers=as_("rivka"), json=_body("dup2", ["secretary"], "SARA@example.org")).status_code == 400
    # המייל של עצמה, וגם בלי מייל: מותר
    assert client.put(url, headers=as_("rivka"), json=_body("dup2", ["secretary"], "Dup2@example.org")).status_code == 200
    assert client.put(url, headers=as_("rivka"), json=_body("dup2", ["secretary"], "")).status_code == 200
    new_user("dup3", ["secretary"], "")  # שתי משתמשות בלי מייל אינן כפילות


def test_new_account_with_email_of_deactivated_one_can_login(client, as_, new_user):
    old = new_user("oldacc", ["secretary"], "again@example.org")
    assert client.post(f"/api/admin/users/{old['id']}/deactivate", headers=as_("rivka")).status_code == 200
    assert _login(client, "again@example.org", "Temp-12345").status_code == 403  # עדיין "החשבון מושבת"
    new = new_user("newacc", ["secretary"], "again@example.org")
    r = _login(client, "again@example.org", "Temp-12345")
    assert r.status_code == 200, r.text
    assert r.json()["user"]["id"] == new["id"]


# ---------------- 2. העברת מקצוע: הצבעות ממתינות ----------------

@pytest.fixture()
def transfer_case(client, as_, db):
    """מבחן של מרים ב"לקויות למידה", ובסוף הבדיקה המקצוע, האירועים והבקשות חוזרים למצב הקודם."""
    subj = db.query(Subject).filter_by(name="לקויות למידה").one()
    miriam = _uid(db, "miriam")
    owners = {e.id: e.owner_id for e in db.query(Event).all()}
    clashes = {r.id: r.clashes for r in db.query(ApprovalRequest).all()}
    votes = {v.id: (v.approver_id, v.acting_id) for v in db.query(ApprovalDecision).all()}

    class Case:
        sid, frm = subj.id, miriam
        exam = db.query(Event).filter(Event.subject_id == subj.id, Event.owner_id == miriam,
                                      Event.status != EventStatus.draft).first().id
        # אירוע של מרים שלא במקצוע הזה, ולכן לא עובר
        other_exam = db.query(Event).filter(Event.subject_id != subj.id, Event.owner_id == miriam,
                                            Event.status != EventStatus.draft).first().id

        def request(self, event_ids, approvers, requester="chana", kind=RequestKind.create, steps=None):
            who = _uid(db, requester)
            ev = db.query(Event).filter(Event.owner_id == who, Event.status != EventStatus.draft).first()
            req = ApprovalRequest(event_id=ev.id, kind=kind, requester_id=who, due_at=now() + timedelta(days=2),
                                  status=RequestStatus.pending, created_at=now(),
                                  clashes=[{"kind": "clash", "event_id": i, "title": "מבחן", "approver_id": self.frm,
                                            "owner_name": "מרים"} for i in event_ids])
            db.add(req)
            db.flush()
            for uid, decision in approvers:
                db.add(ApprovalDecision(request_id=req.id, approver_id=uid, decision=decision))
            if steps:
                db.add(Chain(request_id=req.id, steps=[{"event_id": i, "from": "", "to": ""} for i in steps]))
            db.commit()
            return req.id

        def transfer(self, to_id):
            r = client.post(f"/api/admin/subjects/{self.sid}/transfer", headers=as_("rivka"), json={"to_user_id": to_id})
            db.expire_all()
            return r

        def votes(self, rid):
            return sorted((v.approver_id, v.decision) for v in db.query(ApprovalDecision).filter_by(request_id=rid))

    yield Case()
    db.rollback()
    db.expire_all()
    db.query(Availability).filter_by(user_id=_uid(db, "dvora")).delete()
    for r in db.query(ApprovalRequest).all():
        if r.id not in clashes:
            db.query(Chain).filter_by(request_id=r.id).delete()
            db.delete(r)
        else:
            r.clashes = clashes[r.id]
    db.flush()
    for v in db.query(ApprovalDecision).all():
        if v.id in votes:
            v.approver_id, v.acting_id = votes[v.id]
    for e in db.query(Event).all():
        e.owner_id = owners[e.id]
    db.get(Subject, subj.id).coordinator_id = miriam
    db.commit()


def test_transfer_moves_pending_votes_on_clashing_event(client, as_, db, transfer_case):
    c, dvora = transfer_case, _uid(db, "dvora")
    rid = c.request([c.exam], [(c.frm, None)])
    r = c.transfer(dvora)
    assert r.status_code == 200, r.text
    assert r.json()["approvals"] >= 1
    assert db.get(Event, c.exam).owner_id == dvora
    assert c.votes(rid) == [(dvora, None)]
    clash = db.get(ApprovalRequest, rid).clashes[0]
    assert clash["approver_id"] == dvora and clash["owner_name"] == db.get(User, dvora).full_name
    n = db.query(Notification).filter_by(user_id=dvora, kind="approval_request", ref_id=rid).all()
    assert len(n) == 1
    # הבקשה עברה מהמסך של מרים למסך של דבורה, ודבורה יכולה להצביע בה
    assert client.get(f"/api/approvals/{rid}", headers=as_("dvora")).json()["can_vote"] is True
    assert client.get(f"/api/approvals/{rid}", headers=as_("miriam")).status_code == 403


def test_transfer_leaves_votes_on_events_that_did_not_move(db, transfer_case):
    c, dvora = transfer_case, _uid(db, "dvora")
    rid = c.request([c.other_exam], [(c.frm, None)])
    c.transfer(dvora)
    assert c.votes(rid) == [(c.frm, None)]


def test_transfer_splits_vote_when_request_touches_both(db, transfer_case):
    c, dvora = transfer_case, _uid(db, "dvora")
    rid = c.request([c.exam, c.other_exam], [(c.frm, None)])
    c.transfer(dvora)
    assert c.votes(rid) == sorted([(c.frm, None), (dvora, None)])


def test_transfer_does_not_duplicate_open_vote_and_keeps_decided_one(db, transfer_case):
    c, dvora = transfer_case, _uid(db, "dvora")
    merged = c.request([c.exam], [(c.frm, None), (dvora, None)])
    decided = c.request([c.exam], [(c.frm, "approved"), (_uid(db, "esther"), None)])
    c.transfer(dvora)
    assert c.votes(merged) == [(dvora, None)]
    assert (c.frm, "approved") in c.votes(decided) and len(c.votes(decided)) == 2


def test_transfer_moves_votes_of_chain_request(db, transfer_case):
    c, dvora = transfer_case, _uid(db, "dvora")
    rid = c.request([], [(c.frm, None)], kind=RequestKind.chain, steps=[c.exam])
    c.transfer(dvora)
    assert c.votes(rid) == [(dvora, None)]


def test_transfer_routes_vote_to_substitute_of_new_coordinator(db, transfer_case):
    c, dvora, esther = transfer_case, _uid(db, "dvora"), _uid(db, "esther")
    db.add(Availability(user_id=dvora, unavailable_until=today() + timedelta(days=5), substitute_id=esther))
    rid = c.request([c.exam], [(c.frm, None)])
    c.transfer(dvora)
    v = db.query(ApprovalDecision).filter_by(request_id=rid).one()
    assert (v.approver_id, v.acting_id) == (dvora, esther)
    assert db.query(Notification).filter_by(user_id=esther, kind="approval_request", ref_id=rid).count() == 1


def test_transfer_to_the_requester_waits_for_her_own_vote(client, as_, db, transfer_case):
    """המבקשת קיבלה את המקצוע של האירוע המתנגש: אין אישור אוטומטי (עסקי §8.2 #7), היא מאשרת בעצמה."""
    c, chana = transfer_case, _uid(db, "chana")
    rid = c.request([c.exam], [(c.frm, None)])
    c.transfer(chana)
    assert c.votes(rid) == [(chana, None)]
    assert db.get(ApprovalRequest, rid).status == RequestStatus.pending
    assert client.get(f"/api/approvals/{rid}", headers=as_("chana")).json()["can_vote"] is True


def test_transfer_to_same_coordinator_keeps_votes(db, transfer_case):
    c = transfer_case
    rid = c.request([c.exam], [(c.frm, None)])
    assert c.transfer(c.frm).status_code == 200
    assert c.votes(rid) == [(c.frm, None)]


# ---------------- 3. העברה למרכזת מושבתת ----------------

def test_transfer_to_inactive_coordinator_is_rejected(client, as_, db, new_user, transfer_case):
    u = new_user("inactivecoord", ["coordinator"], "inactivecoord@example.org")
    assert client.post(f"/api/admin/users/{u['id']}/deactivate", headers=as_("rivka")).status_code == 200
    assert transfer_case.transfer(u["id"]).status_code == 400
    assert db.get(Subject, transfer_case.sid).coordinator_id == transfer_case.frm


# ---------------- 4. הסרת תפקיד מרכזת ----------------

def test_cannot_remove_coordinator_role_with_subjects(client, as_, db):
    pessi = db.query(User).filter_by(username="pessi").one()
    body = {"username": "pessi", "full_name": pessi.full_name, "roles": ["secretary"], "perms": pessi.perms,
            "phone": pessi.phone, "email": pessi.email}
    r = client.put(f"/api/admin/users/{pessi.id}", headers=as_("rivka"), json=body)
    assert r.status_code == 400 and "מקצועות" in r.text
    db.expire_all()
    assert "coordinator" in db.get(User, pessi.id).roles


@pytest.mark.parametrize("days,expected", [(5, 1), (-1, 0)])
def test_removing_role_notifies_who_chose_her_as_substitute(client, as_, db, new_user, days, expected):
    u = new_user(f"sub{expected}", ["coordinator"])
    miriam = _uid(db, "miriam")
    db.add(Availability(user_id=miriam, unavailable_until=today() + timedelta(days=days), substitute_id=u["id"]))
    db.commit()
    r = client.put(f"/api/admin/users/{u['id']}", headers=as_("rivka"), json=_body(f"sub{expected}", ["secretary"]))
    assert r.status_code == 200, r.text
    rows = db.query(Notification).filter(Notification.user_id == miriam, Notification.kind == "substitute_gone",
                                         Notification.title.contains(f"בדיקה sub{expected}")).count()
    assert rows == expected


# ---------------- 5. השבתת מזהה שלא קיים ----------------

def test_deactivate_missing_user_is_404(client, as_):
    assert client.post("/api/admin/users/999999/deactivate", headers=as_("rivka")).status_code == 404
