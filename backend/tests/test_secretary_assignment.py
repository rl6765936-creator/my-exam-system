"""שיוך מזכירות למרכזות (U5, #412; החלטות 1560–1566).

מה נבדק: נתוני הדמו (שרה משויכת לחלק מהמרכזות, ופסי בלי מזכירה), מסך "המזכירות שלי" של המרכזת ושיוך
בידי תפקיד-על (כולל היסטוריה, הודעות ו-403), מזכירה משויכת מצליחה ומזכירה לא משויכת נחסמת ב-403 עם ההודעה
"האירוע שייך למרכזת שאינה משויכת אלייך", מרכזת בלי מזכירה עובדת לבד, מזכירה עם תפקיד-על פועלת בשם כולן,
התור "מה מחכה לי היום" (קודם שלי, וסינון "רק שלי"), ועבודות כלל-מוסדיות שלא השתנו.
"""
from datetime import time, timedelta
from itertools import count

import pytest
from fastapi import HTTPException

from app import seed
from app.clock import today
from app.models import (
    Event, EventStatus, EventType, GroupType, History, ListStatus, Notification, SecretaryCoordinator, Subject, User,
)
from app.security import NOT_ASSIGNED, can_act_for, secretary_serves
from app.services import secretary_approval as sa
from app.services.groups import build_participants
from app.services.school_calendar import SchoolDays

_n = count(1)
SEEDED = set(seed.SARA_COORDINATORS)  # המרכזות של שרה בנתוני הדמו


def _user(db, username) -> User:
    return db.query(User).filter_by(username=username).one()


def _reset_assignments(db):
    db.rollback()
    sara = _user(db, "sara")
    db.query(SecretaryCoordinator).delete()
    db.add_all([SecretaryCoordinator(secretary_id=sara.id, coordinator_id=_user(db, u).id) for u in sorted(SEEDED)])
    db.commit()


@pytest.fixture(autouse=True)
def restore_assignments(db):
    """כל בדיקה מתחילה ומסתיימת עם השיוכים של נתוני הדמו. גם בהתחלה: בדיקות ההמרה מריצות את המיגרציה
    מחדש על מסד הדמו, והיא משייכת כל מזכירה לכל מרכזת (החלטה 1561)."""
    _reset_assignments(db)
    yield
    _reset_assignments(db)


def _exam(db, owner: str, *, past: bool = False, typed_by: str | None = None) -> Event:
    """מבחן חדש במקצוע של המרכזת. past – מבחן שעבר (לנוכחות ותוצאות). typed_by – מי הקלידה (בשם המרכזת)."""
    u = _user(db, owner)
    subj = (db.query(Subject).filter(Subject.coordinator_id == u.id).order_by(Subject.id).first())
    sd = SchoolDays(db)
    d = sd.add(today(), -5) if past else sd.next_school_day(today() + timedelta(days=30))
    gtype = GroupType.specialization if subj.specialization_id else GroupType.home_class
    gid = subj.specialization_id or 1
    if gtype == GroupType.home_class:
        from app.models import HomeClass
        gid = db.query(HomeClass).order_by(HomeClass.id).first().id
    e = Event(type=EventType.internal_exam, title=f"מבחן שיוך {next(_n)}", subject_id=subj.id, group_type=gtype,
              group_id=gid, date=d, time=time(9), owner_id=u.id,
              typed_by_id=_user(db, typed_by).id if typed_by else u.id, status=EventStatus.published,
              list_status=ListStatus.none)
    db.add(e)
    db.flush()
    build_participants(db, e)
    db.commit()
    return e


# ---------------- נתוני הדמו והכלל המרכזי ----------------

def test_seed_sara_serves_some_coordinators_and_pessi_has_none(db):
    assert "pessi" not in SEEDED and len(SEEDED) >= 1  # נתוני הדמו: שרה לחלק מהמרכזות, ופסי בלי מזכירה
    sara = _user(db, "sara")
    served = {u.username for u in db.query(User).join(
        SecretaryCoordinator, SecretaryCoordinator.coordinator_id == User.id).filter(
        SecretaryCoordinator.secretary_id == sara.id)}
    assert served == SEEDED
    pessi = _user(db, "pessi")
    assert db.query(SecretaryCoordinator).filter_by(coordinator_id=pessi.id).count() == 0


def test_can_act_for_rules(db):
    sara, rivka, esther = _user(db, "sara"), _user(db, "rivka"), _user(db, "esther")
    miriam, pessi = _user(db, "miriam"), _user(db, "pessi")
    assert can_act_for(db, sara, miriam.id) and not can_act_for(db, sara, pessi.id)
    assert can_act_for(db, rivka, pessi.id)  # מזכירה עם תפקיד-על: כמו לפני U5 (החלטה 1563)
    assert can_act_for(db, esther, esther.id)  # מרכזת + מזכירה פועלת על שלה כמרכזת
    assert not can_act_for(db, esther, miriam.id)  # ועל של אחרת – רק אם שויכה אליה
    assert can_act_for(db, pessi, pessi.id) and not can_act_for(db, pessi, miriam.id)
    assert not can_act_for(db, sara, None)
    assert not secretary_serves(db, miriam, pessi.id)  # מרכזת אינה מזכירה


# ---------------- המזכירות שלי (המרכזת) ושיוך בידי תפקיד-על ----------------

def test_coordinator_chooses_her_secretaries(client, as_, db):
    sara, esther = _user(db, "sara"), _user(db, "esther")
    r = client.get("/api/me/secretaries", headers=as_("pessi"))
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["secretary_ids"] == []
    opts = {o["id"] for o in body["options"]}
    assert {sara.id, esther.id, _user(db, "rivka").id} <= opts and _user(db, "pessi").id not in opts

    r = client.put("/api/me/secretaries", headers=as_("pessi"), json={"secretary_ids": [sara.id]})
    assert r.status_code == 200, r.text
    assert r.json()["secretary_ids"] == [sara.id]
    db.expire_all()
    assert can_act_for(db, sara, _user(db, "pessi").id)
    h = db.query(History).filter(History.entity_type == "user", History.entity_id == _user(db, "pessi").id,
                                 History.action == "שיוך מזכירות").order_by(History.id.desc()).first()
    assert h is not None and h.new_value == {"secretaries": [sara.full_name]}
    assert db.query(Notification).filter(Notification.user_id == sara.id,
                                         Notification.title == "שויכת כמזכירה של פסי קינסטלכר").count() >= 1

    # הסרה: חזרה ל"בלי מזכירה", והמזכירה מקבלת הודעה
    assert client.put("/api/me/secretaries", headers=as_("pessi"), json={"secretary_ids": []}).status_code == 200
    db.expire_all()
    assert not can_act_for(db, sara, _user(db, "pessi").id)
    assert db.query(Notification).filter(Notification.user_id == sara.id,
                                         Notification.title.like("השיוך שלך כמזכירה של פסי%")).count() >= 1


@pytest.mark.parametrize("who,code", [("sara", 403), ("leah", 403), ("talmida", 403), ("miriam", 200), ("esther", 200)])
def test_my_secretaries_roles(client, as_, who, code):
    assert client.get("/api/me/secretaries", headers=as_(who)).status_code == code
    assert client.get("/api/me/secretaries").status_code == 401


@pytest.mark.parametrize("who,code", [("talmida", 403), ("sara", 403), ("rivka", 403), ("leah", 403), ("pessi", 200)])
def test_put_my_secretaries_roles(client, as_, who, code):
    """PUT: רק מרכזת, ורק לעצמה (אין מזהה בכתובת). רבקה היא תפקיד-על ומזכירה, לא מרכזת."""
    assert client.put("/api/me/secretaries", headers=as_(who), json={"secretary_ids": []}).status_code == code


@pytest.mark.parametrize("who,code", [("talmida", 403), ("miriam", 403), ("sara", 403), ("rivka", 200), ("leah", 200)])
def test_admin_assign_roles(client, as_, db, who, code):
    pessi = _user(db, "pessi")
    r = client.put(f"/api/admin/users/{pessi.id}/secretaries", headers=as_(who), json={"secretary_ids": []})
    assert r.status_code == code, r.text
    assert client.put(f"/api/admin/users/{pessi.id}/secretaries", json={"secretary_ids": []}).status_code == 401


def test_bad_secretary_ids_are_400(client, as_, db):
    miriam, chana, talmida = _user(db, "miriam"), _user(db, "chana"), _user(db, "talmida")
    for ids in ([miriam.id], [chana.id], [talmida.id], [999999]):
        r = client.put("/api/me/secretaries", headers=as_("miriam"), json={"secretary_ids": ids})
        assert r.status_code == 400, (ids, r.text)


def test_super_role_assigns_secretaries(client, as_, db):
    sara, pessi = _user(db, "sara"), _user(db, "pessi")
    url = f"/api/admin/users/{pessi.id}/secretaries"
    assert client.put(url, headers=as_("sara"), json={"secretary_ids": [sara.id]}).status_code == 403
    assert client.put(url, headers=as_("miriam"), json={"secretary_ids": [sara.id]}).status_code == 403
    r = client.put(url, headers=as_("leah"), json={"secretary_ids": [sara.id]})
    assert r.status_code == 200, r.text
    users = {u["username"]: u for u in client.get("/api/admin/users", headers=as_("leah")).json()}
    assert users["pessi"]["secretary_ids"] == [sara.id]
    assert pessi.id in users["sara"]["coordinator_ids"]
    # רק למרכזת
    assert client.put(f"/api/admin/users/{sara.id}/secretaries", headers=as_("leah"),
                      json={"secretary_ids": []}).status_code == 400
    assert client.put("/api/admin/users/999999/secretaries", headers=as_("leah"),
                      json={"secretary_ids": []}).status_code == 404


# ---------------- פעולות בשם מרכזת ----------------

def test_create_on_behalf_only_of_assigned_coordinator(client, as_, db):
    pessi, miriam = _user(db, "pessi"), _user(db, "miriam")
    url = "/api/participant-candidates?event_type=internal_exam&on_behalf_of={}"
    r = client.get(url.format(pessi.id), headers=as_("sara"))
    assert r.status_code == 403 and NOT_ASSIGNED in r.text
    assert client.get(url.format(miriam.id), headers=as_("sara")).status_code == 200
    assert client.get(url.format(pessi.id), headers=as_("rivka")).status_code == 200  # תפקיד-על: ללא שינוי


def test_manage_event_typed_on_behalf(client, as_, db):
    mine = _exam(db, "miriam", typed_by="sara")
    other = _exam(db, "pessi", typed_by="sara")  # הוקלד כשעוד הייתה משויכת
    assert client.get(f"/api/events/{mine.id}/cancel/preview", headers=as_("sara")).status_code == 200
    r = client.get(f"/api/events/{other.id}/cancel/preview", headers=as_("sara"))
    assert r.status_code == 403 and NOT_ASSIGNED in r.text
    # רואה הכול: האירוע עצמו פתוח לצפייה מלאה
    ev = client.get(f"/api/events/{other.id}", headers=as_("sara")).json()
    assert ev["full"] is True and ev["can_manage"] is False
    # מרכזת בלי מזכירה עובדת לבד
    assert client.get(f"/api/events/{other.id}/cancel/preview", headers=as_("pessi")).status_code == 200
    # "האירועים שלי" של המזכירה: רק של מרכזות ששויכו אליה
    ids = {x["id"] for x in client.get("/api/events?scope=mine", headers=as_("sara")).json()}
    assert mine.id in ids and other.id not in ids


def test_results_entry_only_for_assigned_coordinator(client, as_, db):
    mine, other = _exam(db, "miriam", past=True), _exam(db, "pessi", past=True)
    r = client.get(f"/api/events/{other.id}/results", headers=as_("sara"))
    assert r.status_code == 200 and r.json()["can_enter"] is False  # רואה
    r = client.post(f"/api/events/{other.id}/results/failed", headers=as_("sara"), json={"national_ids": []})
    assert r.status_code == 403 and NOT_ASSIGNED in r.text
    row = r = client.get(f"/api/events/{other.id}/results", headers=as_("sara")).json()["rows"][0]
    r = client.patch(f"/api/results/{row['id']}", headers=as_("sara"), json={"status": "present"})
    assert r.status_code == 403 and NOT_ASSIGNED in r.text
    # המזכירה המשויכת מזינה
    r = client.get(f"/api/events/{mine.id}/results", headers=as_("sara"))
    assert r.json()["can_enter"] is True
    row = r.json()["rows"][0]
    assert client.patch(f"/api/results/{row['id']}", headers=as_("sara"), json={"status": "present"}).status_code == 200
    # פסי, בלי מזכירה, מזינה בעצמה
    assert client.get(f"/api/events/{other.id}/results", headers=as_("pessi")).json()["can_enter"] is True
    row = client.get(f"/api/events/{other.id}/results", headers=as_("pessi")).json()["rows"][0]
    assert client.patch(f"/api/results/{row['id']}", headers=as_("pessi"), json={"status": "present"}).status_code == 200


def test_approval_on_behalf_requires_assignment(db):
    sara, pessi, miriam = _user(db, "sara"), _user(db, "pessi"), _user(db, "miriam")
    with pytest.raises(HTTPException) as exc:
        sa.check(db, sara, pessi, "postpone", approve=True)
    assert exc.value.status_code == 403 and exc.value.detail == NOT_ASSIGNED
    with pytest.raises(HTTPException) as exc:  # משויכת, אבל המרכזת לא התירה: ההודעה הקיימת
        sa.check(db, sara, miriam, "postpone", approve=True)
    assert exc.value.detail != NOT_ASSIGNED


# ---------------- "מה מחכה לי היום" ----------------

def test_secretary_today_mine_first_and_only_mine(client, as_, db):
    mine, other = _exam(db, "miriam", past=True), _exam(db, "pessi", past=True)
    data = client.get("/api/home/secretary", headers=as_("sara")).json()
    lists = next(s for s in data["sections"] if s["key"] == "lists")["items"]
    flags = [i["mine"] for i in lists]
    assert flags == sorted(flags, reverse=True)  # קודם שלי
    by_id = {i["id"]: i for i in lists if i["type"] == "attendance"}
    assert by_id[mine.id]["mine"] is True and by_id[other.id]["mine"] is False
    assert data["mine_total"] >= 1 and data["only_mine"] is False
    only = client.get("/api/home/secretary?only_mine=true", headers=as_("sara")).json()
    ids = {i["id"] for s in only["sections"] for i in s["items"] if i["type"] == "attendance"}
    assert mine.id in ids and other.id not in ids
    assert only["total"] == sum(s["count"] for s in only["sections"])
    # רבקה (תפקיד-על + מזכירה): הכול שלה
    rivka = client.get("/api/home/secretary", headers=as_("rivka")).json()
    assert all(i["mine"] for s in rivka["sections"] for i in s["items"])


# ---------------- עבודות כלל-מוסדיות: ללא שינוי ----------------

@pytest.mark.parametrize("path", ["/api/students", "/api/imports/queue", "/api/makeup-sessions", "/api/graduates"])
def test_institution_wide_work_unchanged(client, as_, db, path):
    """שרה לא משויכת לפסי, ובכל זאת כל העבודות הכלל-מוסדיות פתוחות לה כמו קודם."""
    db.query(SecretaryCoordinator).delete()
    db.commit()
    r = client.get(path, headers=as_("sara"))
    assert r.status_code == 200, (path, r.text)
