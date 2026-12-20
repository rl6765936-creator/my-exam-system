"""מנגנון ההתראות (משימה 007): notify אחת, פעמון ומונה, סימון כנקראה, איחוד, והרשאות בשרת."""
from datetime import timedelta
from uuid import uuid4

import pytest

from app.clock import now, set_fake_now
from app.models import Notification, User
from app.services.notify import notify

ROLES = ["talmida", "miriam", "sara", "rivka", "leah"]  # תלמידה, מרכזת, מזכירה, מזכירה עם תפקיד-על, תפקיד-על


def _user(db, username) -> User:
    return db.query(User).filter_by(username=username).one()


def _send(db, username, **kw) -> Notification:
    kw.setdefault("kind", "test")
    kw.setdefault("title", "התראת בדיקה " + uuid4().hex[:6])
    n = notify(db, _user(db, username), **kw)
    db.commit()
    assert n is not None
    return n


def _bell(client, headers, path="/api/notifications", **params):
    r = client.get(path, headers=headers, params=params)
    assert r.status_code == 200, r.text
    return r.json()


@pytest.mark.parametrize("username", ROLES)
def test_bell_counter_list_with_link_and_mark_read(client, as_, db, username):
    h = as_(username)
    client.post("/api/notifications/read-all", headers=h)
    assert _bell(client, h)["unread"] == 0
    a = _send(db, username, link="/events/1")
    b = _send(db, username)
    out = _bell(client, h)
    assert out["unread"] == 2
    by_id = {i["id"]: i for i in out["items"]}
    assert by_id[a.id]["link"] == "/events/1" and by_id[a.id]["read"] is False
    # סימון אחת כנקראה מוריד את המונה באחת
    assert client.post(f"/api/notifications/{a.id}/read", headers=h).status_code == 200
    out = _bell(client, h)
    assert out["unread"] == 1
    assert {i["id"]: i for i in out["items"]}[a.id]["read"] is True
    # "סימון הכול כנקרא" מאפס
    assert client.post("/api/notifications/read-all", headers=h).status_code == 200
    assert _bell(client, h)["unread"] == 0
    db.expire_all()
    assert db.get(Notification, b.id).read is True


def test_me_paths_and_unread_filter(client, as_, db):
    h = as_("talmida")
    client.post("/api/me/notifications/read-all", headers=h)
    old = _send(db, "talmida")
    client.post(f"/api/me/notifications/{old.id}/read", headers=h)
    new = _send(db, "talmida")
    out = _bell(client, h, "/api/me/notifications", unread="true")
    assert [i["id"] for i in out["items"]] == [new.id]
    assert out["unread"] == 1
    assert old.id in [i["id"] for i in _bell(client, h, "/api/me/notifications")["items"]]


@pytest.mark.parametrize("username", ROLES)
def test_only_own_notifications(client, as_, db, username):
    other = "miriam" if username != "miriam" else "talmida"
    foreign = _send(db, other)
    h = as_(username)
    assert foreign.id not in [i["id"] for i in _bell(client, h)["items"]]
    # אי אפשר לסמן כנקראה התראה של מישהי אחרת
    assert client.post(f"/api/notifications/{foreign.id}/read", headers=h).status_code == 404
    client.post("/api/notifications/read-all", headers=h)
    db.expire_all()
    assert db.get(Notification, foreign.id).read is False


@pytest.mark.parametrize("method,path", [
    ("get", "/api/notifications"), ("get", "/api/me/notifications"),
    ("post", "/api/notifications/1/read"), ("post", "/api/notifications/read-all"),
    ("post", "/api/me/notifications/read-all"),
])
def test_requires_login(client, method, path):
    assert getattr(client, method)(path).status_code == 401


def test_notify_to_student_reaches_her_bell(client, as_, db):
    student = _user(db, "talmida").student
    assert student is not None
    n = notify(db, student, "test", "התראה לתלמידה", link="/me")
    db.commit()
    assert n is not None and n.user_id == _user(db, "talmida").id
    assert n.id in [i["id"] for i in _bell(client, as_("talmida"))["items"]]


def test_merge_same_recipient_same_event_into_one(client, as_, db):
    h = as_("talmida")
    client.post("/api/notifications/read-all", headers=h)
    key = f"event-change-test-{uuid4().hex[:6]}"
    a = _send(db, "talmida", title="מבחן הוזז", body="המועד החדש: 1.1", group_key=key)
    b = _send(db, "talmida", title="מבחן הוזז שוב", body="המועד החדש: 3.1", group_key=key)
    c = _send(db, "talmida", title="מבחן הוזז שוב", body="המועד החדש: 3.1", group_key=key)  # כפילות
    assert a.id == b.id == c.id
    out = _bell(client, h)
    assert out["unread"] == 1
    item = next(i for i in out["items"] if i["id"] == a.id)
    assert item["title"] == "מבחן הוזז שוב"
    assert item["body"].splitlines() == ["המועד החדש: 1.1", "המועד החדש: 3.1"]
    assert db.query(Notification).filter_by(group_key=key).count() == 1


def test_no_merge_across_recipients_or_events(db):
    key = f"event-change-test-{uuid4().hex[:6]}"
    a = _send(db, "talmida", group_key=key)
    b = _send(db, "student2", group_key=key)
    c = _send(db, "talmida", group_key=key + "-other")
    assert len({a.id, b.id, c.id}) == 3


def test_no_merge_after_read(client, as_, db):
    key = f"event-change-test-{uuid4().hex[:6]}"
    a = _send(db, "talmida", group_key=key)
    client.post(f"/api/notifications/{a.id}/read", headers=as_("talmida"))
    db.expire_all()
    b = _send(db, "talmida", group_key=key)
    assert b.id != a.id and b.read is False


def test_no_merge_on_another_day(db):
    key = f"event-change-test-{uuid4().hex[:6]}"
    base = now()
    try:
        set_fake_now(base - timedelta(days=1))
        a = _send(db, "talmida", group_key=key)
        set_fake_now(base)
        b = _send(db, "talmida", group_key=key)
    finally:
        set_fake_now(None)
    assert a.id != b.id
