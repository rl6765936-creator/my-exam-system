"""משימה 013: מעטפת לצוות ומסך "בקשות ממתינות" – ספקים, קיבוץ לפי סוג, דחופות ראשונות, הרשאות."""
from datetime import timedelta

import pytest

from app.clock import now
from app.models import User
from app.services import home as hm

COORD, SEC = "miriam", "sara"  # הרשאות מסכי הבית: במטריצה ב-test_permissions.py


def _it(type_, id_, *, urgent=False, due=None, created=None):
    return hm._item(type_, id_, f"{type_} {id_}", urgent=urgent, due=due, created=created or now() - timedelta(days=id_))


@pytest.fixture()
def sample_provider():
    """ספק דוגמה: שני פריטים לכל מרכזת – אחד רגיל ואחד דחוף."""
    def p_sample(db, user, ids):
        return [_it("sample", 1, due=now() + timedelta(days=5)),
                _it("sample", 2, urgent=True, due=now() + timedelta(days=2))]
    hm.register_provider("sample", "בקשת דוגמה")(p_sample)
    yield p_sample
    hm.unregister_provider("sample")


# ---------- רישום ספק ----------

def test_register_provider_adds_and_replaces(sample_provider):
    types = [p.type for p in hm.PROVIDERS]
    assert types.count("sample") == 1 and types[-1] == "sample"
    hm.register_provider("sample", "שם אחר")(sample_provider)
    assert [p.type for p in hm.PROVIDERS] == types  # אותו מקום, בלי כפילות
    assert next(p for p in hm.PROVIDERS if p.type == "sample").label == "שם אחר"


def test_all_existing_request_types_are_providers():
    # M4: "exception" הוסר (אין חריגה), ונוספו בקשות "להגיע אלייך" והחלפת יום (החלטות 313, 314, 317)
    types = {p.type for p in hm.PROVIDERS}
    assert {"approval", "postpone", "eligibility", "eligibility_in_person", "makeup_change", "draft",
            "missing_form", "import_clash"} <= types
    assert "list" not in types  # U1: אין יותר אישור רשימת נוכחות של המרכזת


def test_sample_provider_reaches_coordinator_screen(client, as_, sample_provider):
    h = client.get("/api/home/coordinator", headers=as_(COORD)).json()
    assert {"actions", "groups"} <= set(h)
    g = next(g for g in h["groups"] if g["type"] == "sample")
    assert g["label"] == "בקשת דוגמה"
    assert g["count"] == 2 and g["urgent_count"] == 1
    assert [it["id"] for it in g["items"]] == [2, 1]  # הדחוף ראשון בקבוצה
    assert sum(g["count"] for g in h["groups"]) == len(h["actions"])
    # המונה בתפריט סופר גם את הספק החדש
    assert client.get("/api/home/count", headers=as_(COORD)).json()["count"] == len(h["actions"])


def test_provider_not_called_for_non_coordinator(db, sample_provider):
    sec = db.query(User).filter_by(username=SEC).one()
    assert hm.action_items(db, sec) == []


# ---------- קיבוץ לפי סוג, דחופות ראשונות ----------

def test_groups_by_type_with_counts():
    items = [_it("a", 1), _it("b", 2), _it("a", 3)]
    groups = hm.group_items(items)
    assert {g["type"]: g["count"] for g in groups} == {"a": 2, "b": 1}
    assert all(g["urgent_count"] == 0 for g in groups)


def test_group_with_urgent_item_comes_first():
    items = [_it("calm", 1, due=now() + timedelta(days=3)),
             _it("calm", 2),
             _it("hot", 3, urgent=True)]
    groups = hm.group_items(items)
    assert [g["type"] for g in groups] == ["hot", "calm"]
    assert groups[0]["urgent_count"] == 1


def test_due_within_24_hours_counts_as_urgent():
    items = [_it("later", 1, due=now() + timedelta(days=2)),
             _it("soon", 2, due=now() + timedelta(hours=5))]
    groups = hm.group_items(items)
    assert [g["type"] for g in groups] == ["soon", "later"]
    assert groups[0]["urgent_count"] == 1 and groups[1]["urgent_count"] == 0


def test_items_inside_group_urgent_first_then_due_then_oldest():
    items = [_it("x", 1, created=now() - timedelta(days=9)),  # בלי מועד, הוותיק ביותר
             _it("x", 2, due=now() + timedelta(days=4)),
             _it("x", 3, urgent=True, due=now() + timedelta(days=6)),
             _it("x", 4, created=now() - timedelta(days=1))]
    [g] = hm.group_items(items)
    assert [it["id"] for it in g["items"]] == [3, 2, 1, 4]


def test_group_order_follows_registration_for_type_view():
    order = {p.type: i for i, p in enumerate(hm.PROVIDERS)}
    groups = hm.group_items([_it("draft", 1), _it("approval", 2)])
    assert {g["type"]: g["order"] for g in groups} == {"draft": order["draft"], "approval": order["approval"]}
    assert {g["type"]: g["label"] for g in groups} == {"draft": "מועד לא סופי", "approval": "אישור התנגשות"}


def test_empty_list_has_no_groups():
    assert hm.group_items([]) == []
