"""מסך הבית של המרכזת (FIX56, #324, החלטה 1260): המונים של אזור 5 סופרים בדיוק את מה שהרשימה שהם מקשרים
אליה מציגה, "חסר טופס השלמה" הוא פריט אחד לכל מבחן ולפי מרכזת המבחן, בלוח השבועיים מופיעים גם מועדים
של מבחנים בלי מקצוע, ומספר השאילתות לא גדל עם מספר הנבחנות."""
from datetime import time, timedelta

import pytest
from sqlalchemy import event as sa_event

from app.clock import today
from app.db import engine
from app.models import (Debt, DebtReason, Event, EventStatus, HomeClass, MakeupRequest, MakeupSlot, MRStatus,
                        SlotStatus, SlotSubject, Student, Subject, User)
from app.services.school_calendar import SchoolDays


def _u(db, name) -> User:
    return db.query(User).filter_by(username=name).one()


def _subj_of(db, name) -> Subject:
    return db.query(Subject).filter_by(coordinator_id=_u(db, name).id).order_by(Subject.id).first()


def _exam(db, owner, subject, *, gt="specialization", gid=None, days=-3, title="מבחן FIX56") -> Event:
    e = Event(type="internal_exam", title=title, subject_id=subject.id if subject else None,
              group_type=gt, group_id=gid if gid is not None else (subject.specialization_id if subject else None),
              date=today() + timedelta(days=days), time=time(9, 0), teacher_name="מורה", owner_id=owner.id,
              typed_by_id=owner.id, status=EventStatus.published)
    db.add(e)
    db.flush()
    return e


def _slot(db, d, subject=None) -> MakeupSlot:
    s = MakeupSlot(date=d, time=time(14, 0))
    db.add(s)
    db.flush()
    if subject is not None:
        db.add(SlotSubject(slot_id=s.id, subject_id=subject.id))
        db.flush()
    return s


def _placed(db, e, slot) -> Debt:
    taken = {d.student_id for d in db.query(Debt).filter(Debt.event_id == e.id)}
    st = (db.query(Student).filter(Student.status == "active", Student.id.notin_(taken or {0}))
          .order_by(Student.id).first())
    d = Debt(student_id=st.id, event_id=e.id, reason=DebtReason.absent, subject_id=e.subject_id)
    db.add(d)
    db.flush()
    db.add(MakeupRequest(debt_id=d.id, attempt_no=1, status=MRStatus.placed, slot_id=slot.id))
    db.flush()
    return d


@pytest.fixture()
def cleanup(db):
    """בסוף הבדיקה: המבחנים והמועדים שנוצרו בה מבוטלים, והחובות והשיבוצים נמחקים, כדי שלא ייספרו בבדיקות הבאות."""
    made: dict[str, list] = {"events": [], "slots": []}
    yield made
    db.rollback()
    if made["events"]:
        debts = [i for (i,) in db.query(Debt.id).filter(Debt.event_id.in_(made["events"]))]
        # נמחקות (ולא רק מבוטלות): רשימת החובות עם status=all מציגה גם חובות מבוטלות
        db.query(MakeupRequest).filter(MakeupRequest.debt_id.in_(debts)).delete(synchronize_session=False)
        db.query(Debt).filter(Debt.id.in_(debts)).delete(synchronize_session=False)
        db.query(Event).filter(Event.id.in_(made["events"])).update({Event.status: EventStatus.cancelled})
    if made["slots"]:
        db.query(MakeupSlot).filter(MakeupSlot.id.in_(made["slots"])).update({MakeupSlot.status: SlotStatus.cancelled})
    db.commit()


def _home(client, h) -> dict:
    r = client.get("/api/home/coordinator", headers=h)
    assert r.status_code == 200, r.text
    return r.json()


def _counters(body) -> dict[str, int]:
    return {c["key"]: c["value"] for c in body["counters"]}


def test_missing_form_is_one_item_per_exam(client, as_, db, cleanup):
    """מבחן אחד בשני מועדים קרובים: פריט אחד באזור 1 (אין שני פריטים עם אותו type ו-id), עם המועד הקרוב."""
    h = as_("miriam")
    miriam, subj = _u(db, "miriam"), _subj_of(db, "miriam")
    sd = SchoolDays(db)
    e = _exam(db, miriam, subj, title="מבחן בשני מועדים")
    s1, s2 = _slot(db, sd.add(today(), 1), subj), _slot(db, sd.add(today(), 2), subj)
    cleanup["events"].append(e.id)
    cleanup["slots"] += [s1.id, s2.id]
    _placed(db, e, s1)
    _placed(db, e, s2)
    db.commit()
    body = _home(client, h)
    mine = [a for a in body["actions"] if a["type"] == "missing_form" and a["id"] == e.id]
    assert len(mine) == 1
    assert mine[0]["due_at"].startswith(s1.date.isoformat())
    assert mine[0]["data"]["examinees"] == 2
    keys = [(a["type"], a["id"]) for a in body["actions"]]
    assert len(keys) == len(set(keys))
    group = next(g for g in body["groups"] if g["type"] == "missing_form")
    assert group["count"] == len({a["id"] for a in body["actions"] if a["type"] == "missing_form"})
    assert client.get("/api/home/count", headers=h).json()["count"] == len(body["actions"])


@pytest.mark.parametrize("name", ["bracha", "pessi", "miriam", "chana"])
def test_no_attendance_counter_matches_list(client, as_, db, cleanup, name):
    """מבחן קודש של פסי לכיתת אם שעבר בלי נוכחות: מופיע ברשימה של ברכה, ולכן גם במונה שלה."""
    pessi = _u(db, "pessi")
    hc = db.query(HomeClass).order_by(HomeClass.id).first()
    e = _exam(db, pessi, db.query(Subject).filter_by(name="השקפה").one(), gt="home_class", gid=hc.id,
              title="מבחן קודש בלי נוכחות")
    cleanup["events"].append(e.id)
    db.commit()
    h = as_(name)
    lst = client.get("/api/events?scope=mine&filter=no_attendance", headers=h).json()
    if name in ("bracha", "pessi"):
        assert e.id in {x["id"] for x in lst}
    assert _counters(_home(client, h))["no_attendance"] == len(lst)


def test_missing_form_counter_matches_actions_and_list(client, as_, db, cleanup):
    """כלל אחד (מרכזת המבחן, החלטה 256) למונה, לאזור 1 ולרשימה: מבחן של מרים במקצוע של חנה – אצל חנה;
    מבחן קודש של פסי במקצוע שלה – אצל פסי ולא אצל ברכה."""
    miriam, pessi = _u(db, "miriam"), _u(db, "pessi")
    sd = SchoolDays(db)
    csubj = _subj_of(db, "chana")
    e = _exam(db, miriam, csubj, title="מבחן של מרים במקצוע של חנה")
    hc = db.query(HomeClass).order_by(HomeClass.id).first()
    k = _exam(db, pessi, db.query(Subject).filter_by(name="השקפה").one(), gt="home_class", gid=hc.id,
              title="מבחן קודש בלי טופס")
    s = _slot(db, sd.add(today(), 1), csubj)
    cleanup["events"] += [e.id, k.id]
    cleanup["slots"].append(s.id)
    _placed(db, e, s)
    _placed(db, k, s)
    db.commit()
    expected = {"miriam": set(), "chana": {e.id}, "bracha": set(), "pessi": {k.id}}
    for name, want in expected.items():
        h = as_(name)
        body = _home(client, h)
        acts = {a["id"] for a in body["actions"] if a["type"] == "missing_form"}
        lst = {x["id"] for x in client.get("/api/events?scope=mine&filter=missing_form", headers=h).json()}
        assert acts & {e.id, k.id} == want, name
        assert lst & {e.id, k.id} == want, name
        assert _counters(body)["missing_forms"] == len(acts) == len(lst), name


def test_secretary_missing_form_list_unchanged(client, as_, db, cleanup):
    """המזכירה: הסינון לפי מרכזת המבחן הוא רק למרכזת. מבחן שהוקלד בשם מרכזת נשאר ברשימה שלה."""
    sec = _u(db, "sara")
    miriam, subj = _u(db, "miriam"), _subj_of(db, "miriam")
    e = _exam(db, miriam, subj, title="מבחן שהוקלד בשם מרים")
    e.typed_by_id = sec.id
    s = _slot(db, SchoolDays(db).add(today(), 1), subj)
    cleanup["events"].append(e.id)
    cleanup["slots"].append(s.id)
    _placed(db, e, s)
    db.commit()
    lst = {x["id"] for x in client.get("/api/events?scope=mine&filter=missing_form", headers=as_(sec.username)).json()}
    assert e.id in lst


def test_missing_form_rule_only_in_mine_scope(client, as_, db, cleanup):
    """scope=all: הסינון לפי מרכזת המבחן לא חל, והמבחן מופיע גם אצל מרכזת אחרת (כמו קודם)."""
    miriam, subj = _u(db, "miriam"), _subj_of(db, "miriam")
    e = _exam(db, miriam, subj, title="מבחן של מרים ברשימה הכללית")
    s = _slot(db, SchoolDays(db).add(today(), 1), subj)
    cleanup["events"].append(e.id)
    cleanup["slots"].append(s.id)
    _placed(db, e, s)
    db.commit()
    h = as_("chana")
    ids = {sc: {x["id"] for x in client.get(f"/api/events?scope={sc}&filter=missing_form", headers=h).json()}
           for sc in ("mine", "all")}
    assert e.id in ids["all"] and e.id not in ids["mine"]


def test_board_shows_slot_of_exam_without_subject(client, as_, db, cleanup):
    """מבחן בלי מקצוע של מרים: החובה בתחום שלה (החלטה 307), ולכן המועד מופיע בלוח השבועיים."""
    h = as_("miriam")
    miriam, subj = _u(db, "miriam"), _subj_of(db, "miriam")
    sd = SchoolDays(db)
    e = _exam(db, miriam, None, gid=subj.specialization_id, title="מבחן בלי מקצוע")
    s = _slot(db, sd.add(today(), 3))
    cleanup["events"].append(e.id)
    cleanup["slots"].append(s.id)
    _placed(db, e, s)
    db.commit()
    body = _home(client, h)
    chips = [x for d in body["board"]["days"] for x in d["makeup_slots"] if x["id"] == s.id]
    assert chips and chips[0]["count"] == 1
    # ולא אצל מרכזת אחרת
    other = _home(client, as_("chana"))
    assert not [x for d in other["board"]["days"] for x in d["makeup_slots"] if x["id"] == s.id]


def test_home_queries_do_not_grow_with_examinees(client, as_, db, cleanup, settings_cache_pinned):
    """N+1: אחרי שיש מבחן אחד עם נבחנת משובצת, עוד 15 כאלה לא מוסיפים אף שאילתה.
    settings_cache_pinned: בלעדיו הבדיקה נכשלה לפעמים תחת עומס, כשמטמון ההגדרות פג בין החימום למדידה (FIX75)."""
    h = as_("miriam")
    miriam, subj = _u(db, "miriam"), _subj_of(db, "miriam")
    sd = SchoolDays(db)
    n = {"q": 0}

    def cnt(*_a, **_k):
        n["q"] += 1

    def measure(path):
        n["q"] = 0
        assert client.get(path, headers=h).status_code == 200
        return n["q"]

    sa_event.listen(engine, "before_cursor_execute", cnt)
    try:
        s = _slot(db, sd.add(today(), 1), subj)
        cleanup["slots"].append(s.id)

        def add(count):
            for i in range(count):
                ev = _exam(db, miriam, subj, title=f"מבחן עומס {i}")
                cleanup["events"].append(ev.id)
                _placed(db, ev, s)
            db.commit()
            measure("/api/home/coordinator")
            return measure("/api/home/coordinator"), measure("/api/home/count")

        before, before_count = add(1)
        after, after_count = add(15)
    finally:
        sa_event.remove(engine, "before_cursor_execute", cnt)
    assert after <= before, (before, after)
    assert after_count <= before_count, (before_count, after_count)
