"""משימה 015: סיכום יומי במייל למרכזות (עסקי §2.10, §8.5; טכנולוגי §6, §7.1, §4.7).

הבדיקות רצות עם שעון מזויף (clock.frozen / jobs.run_job(at=...)) ועם ספק מייל מזויף (Recorder),
ועל מרכזות בדיקה חדשות, כדי לא להיות תלויות בנתוני הדמו.
"""
from datetime import datetime, timedelta
from itertools import count
from uuid import uuid4

import pytest

from app import seed
from app.clock import frozen
from app.models import Availability, DayType, DigestRun, Notification, User
from app.security import hash_password
from app.services import digest, jobs, school_calendar
from app.services import home as hm
from app.services import notify as notify_mod
from app.services.notify import EmailProvider, notify

_BASE = datetime(2031, 3, 2, 22, 5)  # אחרי שעת הסיכום (ברירת המחדל 22:00, U2)
_seq = count()
# כל בדיקה מקבלת ימים משלה, כי המשימה המתוזמנת רצה פעם אחת ביום (מפתח הריצה היומי ב-job_runs)
DAY1 = _BASE
DAY2 = DAY1 + timedelta(days=1)


@pytest.fixture(autouse=True)
def fresh_days():
    global DAY1, DAY2
    DAY1 = _BASE + timedelta(days=7 * next(_seq))
    DAY2 = DAY1 + timedelta(days=1)
    yield


class Recorder(EmailProvider):
    """ספק מייל מזויף: שומר כל מייל במקום לשלוח."""
    name = "recorder"

    def __init__(self):
        self.sent: list[dict] = []

    def send(self, to, subject, html, text):
        self.sent.append({"to": to, "subject": subject, "html": html, "text": text})

    def to(self, addr: str) -> list[dict]:
        return [m for m in self.sent if m["to"] == addr]


@pytest.fixture
def rec(monkeypatch):
    r = Recorder()
    monkeypatch.setattr(notify_mod, "email_provider", lambda: r)
    return r


@pytest.fixture
def make_user(db):
    """משתמשת בדיקה חדשה. בסוף הבדיקה היא מושבתת, כדי שלא תיכנס לסיכומים של בדיקות אחרות."""
    made: list[int] = []

    def _make(role: str = "coordinator") -> User:
        tag = uuid4().hex[:8]
        u = User(username=f"d015-{tag}", password_hash=hash_password(seed.PASSWORD), full_name=f"מרכזת בדיקה {tag}",
                 roles=[role], perms=[], email=f"d015-{tag}@example.org")
        db.add(u)
        db.commit()
        made.append(u.id)
        return u

    yield _make
    db.rollback()
    for uid in made:
        u = db.get(User, uid)
        if u is not None:
            u.active = False
    db.commit()


@pytest.fixture
def pending(db):
    """ספק "בקשות ממתינות" לבדיקה: הפריטים לכל מרכזת נקבעים בבדיקה. הסרה מהרשימה = טופל."""
    items: dict[int, list[dict]] = {}

    def p_t015(db_, user, ids):
        return [dict(it) for it in items.get(user.id, [])]

    hm.register_provider("t015", "בקשת בדיקה")(p_t015)
    yield items
    hm.unregister_provider("t015")


def _action(id_: int, title: str, *, urgent: bool = False) -> dict:
    return hm._item("t015", id_, title, urgent=urgent, created=DAY1 - timedelta(days=1))


def _digest_note(db, user: User, title: str, **kw) -> Notification:
    with frozen(kw.pop("at", DAY1 - timedelta(hours=10))):
        n = notify(db, user, kind="t015", title=title, channels=kw.pop("channels", ("digest",)), **kw)
    db.commit()
    assert n is not None
    return n


def _run(at: datetime):
    """הרצת המשימה המתוזמנת עצמה, דרך תשתית משימות הרקע ובשעון מזויף."""
    r = jobs.run_job("digest.daily", trigger="schedule", at=at)
    assert r.status == "ok", r.error
    return r


# ---------- notify עם ערוץ "סיכום יומי" ----------

def test_notify_digest_channel_stores_item_instead_of_sending(db, rec, make_user):
    u = make_user()
    n = _digest_note(db, u, "תלמידה נוספה לרשימה")
    assert rec.sent == []  # לא נשלח מייל מיד
    assert n.delivery == "digest" and n.digest_sent_at is None
    assert n.user_id == u.id


def test_notify_in_app_plus_digest_is_one_item(db, rec, make_user):
    u = make_user()
    title = "שינוי בלוח " + uuid4().hex[:6]
    _digest_note(db, u, title, channels=("in_app", "digest"))
    rows = db.query(Notification).filter_by(user_id=u.id, title=title).all()
    assert len(rows) == 1 and rows[0].delivery == "digest"
    assert rec.sent == []


def test_notify_in_app_only_is_immediate_and_not_in_digest(db, rec, make_user):
    u = make_user()
    _digest_note(db, u, "מועד לא סופי נשמר", channels=("in_app",))
    with frozen(DAY1):
        assert digest.collect(db, u) == []


# ---------- מייל אחד לכל מרכזת, דחוף ראשון ----------

def test_job_sends_one_email_per_coordinator_urgent_first(db, rec, make_user, pending):
    a, b = make_user(), make_user()
    _digest_note(db, a, "עדכון רגיל א", at=DAY1 - timedelta(hours=12))
    _digest_note(db, a, "עדכון דחוף א", urgent=True, at=DAY1 - timedelta(hours=11))
    pending[a.id] = [_action(1, "בקשה רגילה א"), _action(2, "בקשה דחופה א", urgent=True)]
    _digest_note(db, b, "עדכון רגיל ב")
    pending[b.id] = [_action(3, "בקשה דחופה ב", urgent=True)]

    r = _run(DAY1)

    assert r.result["sent"] >= 2
    mails_a, mails_b = rec.to(a.email), rec.to(b.email)
    assert len(mails_a) == 1 and len(mails_b) == 1
    text = mails_a[0]["text"]
    urgent_pos = [text.index("בקשה דחופה א"), text.index("עדכון דחוף א")]
    normal_pos = [text.index("בקשה רגילה א"), text.index("עדכון רגיל א")]
    assert max(urgent_pos) < min(normal_pos)
    assert "בקשה דחופה ב" in mails_b[0]["text"] and "עדכון רגיל ב" in mails_b[0]["text"]
    # כל מרכזת מקבלת רק את שלה
    assert "בקשה רגילה א" not in mails_b[0]["text"] and "עדכון רגיל א" not in mails_b[0]["text"]


def test_digest_email_is_rtl_hebrew_with_link(db, rec, make_user, pending):
    u = make_user()
    pending[u.id] = [_action(1, "בקשה לבדיקה")]
    with frozen(DAY1):
        run = digest.send_digest(db, u)
    db.commit()
    assert run is not None
    m = rec.to(u.email)[0]
    assert 'dir="rtl"' in m["html"] and "סיכום יומי" in m["subject"]
    assert "כניסה למערכת" in m["text"]


# ---------- מה שלא טופל עובר למחר, מה שטופל לא ----------

def test_unhandled_action_reappears_next_day_handled_does_not(db, rec, make_user, pending):
    u = make_user()
    pending[u.id] = [_action(1, "בקשה שלא טופלה"), _action(2, "בקשה שתטופל")]
    _run(DAY1)
    first = rec.to(u.email)[0]["text"]
    assert "בקשה שלא טופלה" in first and "בקשה שתטופל" in first

    pending[u.id] = [_action(1, "בקשה שלא טופלה")]  # המרכזת טיפלה בבקשה 2
    _run(DAY2)
    mails = rec.to(u.email)
    assert len(mails) == 2
    assert "בקשה שלא טופלה" in mails[1]["text"]
    assert "בקשה שתטופל" not in mails[1]["text"]


def test_notification_that_needs_action_carries_over_until_handled(db, rec, make_user):
    u = make_user()
    n = _digest_note(db, u, "רשימה ממתינה לאישורך", needs_action=True)
    info = _digest_note(db, u, "לידיעתך בלבד")
    with frozen(DAY1):
        digest.send_digest(db, u)
    db.commit()
    with frozen(DAY2):
        titles = [it.title for it in digest.collect(db, u)]
    assert "רשימה ממתינה לאישורך" in titles  # לא טופל ← שוב מחר
    assert "לידיעתך בלבד" not in titles      # לידיעה נשלח פעם אחת
    db.refresh(info)
    assert info.digest_sent_at == DAY1

    n.read = True  # קריאה לבד לא מספיקה (החלטת בעלת המאגר, PR #139)
    db.commit()
    with frozen(DAY2):
        assert [it.title for it in digest.collect(db, u)] == ["רשימה ממתינה לאישורך"]

    n.handled_at, n.handled_by_id = DAY2, u.id  # טופל
    db.commit()
    with frozen(DAY2):
        assert digest.collect(db, u) == []


# ---------- סימון "טופל" (POST /api/me/notifications/{id}/handled) ----------

def test_owner_marks_notification_handled(client, as_, db, rec, make_user):
    u = make_user()
    n = _digest_note(db, u, "רשימה לאישור", needs_action=True)
    with frozen(DAY1):
        r = client.post(f"/api/me/notifications/{n.id}/handled", headers=as_(u.username))
    assert r.status_code == 200, r.text
    db.refresh(n)
    assert n.handled_at == DAY1 and n.handled_by_id == u.id and n.read is True
    items = client.get("/api/me/notifications", headers=as_(u.username)).json()["items"]
    out = next(i for i in items if i["id"] == n.id)
    assert out["needs_action"] is True and out["handled_at"] == DAY1.isoformat()
    # סימון חוזר לא משנה את מי שסימנה ומתי
    assert client.post(f"/api/me/notifications/{n.id}/handled", headers=as_(u.username)).status_code == 200
    db.refresh(n)
    assert n.handled_at == DAY1
    with frozen(DAY2):
        assert digest.collect(db, u) == []


@pytest.mark.parametrize("who", ["talmida", "miriam", "bracha", "sara", "rivka", "leah"])
def test_only_owner_can_mark_handled(client, as_, db, make_user, who):
    u = make_user()
    n = _digest_note(db, u, "לא שלך", needs_action=True)
    r = client.post(f"/api/me/notifications/{n.id}/handled", headers=as_(who))
    assert r.status_code == 403
    db.refresh(n)
    assert n.handled_at is None


def test_mark_handled_needs_login_and_existing_action_item(client, as_, db, make_user):
    u = make_user()
    info = _digest_note(db, u, "לידיעה בלבד")
    assert client.post(f"/api/me/notifications/{info.id}/handled").status_code == 401
    assert client.post(f"/api/me/notifications/{info.id}/handled", headers=as_(u.username)).status_code == 400
    assert client.post("/api/me/notifications/999999999/handled", headers=as_(u.username)).status_code == 404


def test_home_info_keeps_read_but_unhandled_action_item(client, as_, db, make_user):
    u = make_user()
    n = _digest_note(db, u, "דורש טיפול", needs_action=True)
    n.read = True
    db.commit()
    info = client.get("/api/home/coordinator", headers=as_(u.username)).json()["info"]
    assert any(i["id"] == n.id and i["needs_action"] and i["handled_at"] is None for i in info)


def test_unread_info_item_is_not_sent_twice(db, rec, make_user):
    u = make_user()
    _digest_note(db, u, "עדכון חד-פעמי")
    _run(DAY1)
    _run(DAY2)
    first, second = rec.to(u.email)
    assert "עדכון חד-פעמי" in first["text"]
    assert "עדכון חד-פעמי" not in second["text"] and "אין משימות היום" in second["text"]


def test_read_info_item_is_not_sent(db, rec, make_user):
    u = make_user()
    n = _digest_note(db, u, "כבר ראתה במערכת")
    n.read = True
    db.commit()
    with frozen(DAY1):
        assert digest.collect(db, u) == []


def test_merged_update_after_digest_goes_to_next_digest(db, rec, make_user):
    """איחוד (group_key) להתראה שכבר נשלחה בסיכום: השורה החדשה תגיע בסיכום של מחר."""
    u = make_user()
    key = "t015-" + uuid4().hex[:6]
    _digest_note(db, u, "שינוי באירוע", body="שורה ראשונה", group_key=key, at=DAY1 - timedelta(hours=1))
    with frozen(DAY1):
        digest.send_digest(db, u)
    db.commit()
    _digest_note(db, u, "שינוי באירוע", body="שורה שנייה", group_key=key, at=DAY1 + timedelta(minutes=30))
    with frozen(DAY2):
        items = digest.collect(db, u)
    assert len(items) == 1 and "שורה שנייה" in (items[0].detail or "")


# ---------- יום ריק ----------

def test_empty_day_sends_short_email_once(db, rec, make_user):
    """החלטת בעלת המאגר (PR #139): גם ביום בלי פריטים נשלח מייל "אין משימות היום", פעם אחת ביום."""
    u = make_user()
    _run(DAY1)
    mails = rec.to(u.email)
    assert len(mails) == 1
    assert "אין משימות היום" in mails[0]["subject"] and "אין משימות היום" in mails[0]["text"]
    with frozen(DAY1):
        assert digest.send_digest(db, u) is None  # הרצה חוזרת באותו יום
    assert len(rec.to(u.email)) == 1
    rows = db.query(DigestRun).filter_by(user_id=u.id).all()
    assert len(rows) == 1 and rows[0].item_count == 0


# ---------- digest_runs ואידמפוטנטיות ----------

def test_digest_run_recorded_once_per_day(db, rec, make_user, pending):
    u = make_user()
    pending[u.id] = [_action(1, "בקשה")]
    _digest_note(db, u, "עדכון")
    with frozen(DAY1):
        run = digest.send_digest(db, u)
        again = digest.send_digest(db, u)  # הרצה חוזרת באותו יום
    db.commit()
    assert run is not None and again is None
    assert len(rec.to(u.email)) == 1
    rows = db.query(DigestRun).filter_by(user_id=u.id).all()
    assert len(rows) == 1
    assert rows[0].run_date == DAY1.date() and rows[0].sent_at == DAY1 and rows[0].item_count == 2


def test_failed_email_is_not_recorded_and_items_wait(db, monkeypatch, make_user):
    class Broken(EmailProvider):
        def send(self, to, subject, html, text):
            raise OSError("smtp down")

    monkeypatch.setattr(notify_mod, "email_provider", lambda: Broken())
    u = make_user()
    n = _digest_note(db, u, "עדכון שלא נשלח")
    with frozen(DAY1):
        assert digest.send_digest(db, u) is None
    db.commit()
    db.refresh(n)
    assert n.digest_sent_at is None
    assert db.query(DigestRun).filter_by(user_id=u.id).count() == 0


# ---------- רק מרכזות (הרשאות בשרת) ----------

@pytest.mark.parametrize("role", ["secretary", "secretary_super", "super_role", "student"])
def test_only_coordinators_get_digest(db, rec, make_user, role):
    u = make_user(role)
    _digest_note(db, u, "התראה לסיכום")
    _run(DAY1)
    assert rec.to(u.email) == []
    with frozen(DAY1):
        assert digest.send_digest(db, u) is None
    assert rec.to(u.email) == []


def test_inactive_coordinator_gets_no_digest(db, rec, make_user, pending):
    u = make_user()
    pending[u.id] = [_action(1, "בקשה")]
    u.active = False
    db.commit()
    _run(DAY1)
    assert rec.to(u.email) == []


# ---------- רק בימי לימודים (החלטת בעלת המאגר, PR #139) ----------

@pytest.fixture
def off_day(db):
    """יום בלוח המוסד (חג או חופשה) דרך שירות הלוח המשותף, ומחיקה בסוף."""
    made = []

    def _off(d, type_):
        school_calendar.set_period(db, d, d, type_, "יום בדיקה 015", None)
        db.commit()
        made.append(d)
    yield _off
    for d in made:
        school_calendar.remove_period(db, d, d, None)
    db.commit()


def test_no_digest_on_saturday_items_wait_for_next_school_day(db, rec, make_user, pending):
    u = make_user()
    pending[u.id] = [_action(1, "בקשה ממתינה")]
    _digest_note(db, u, "עדכון לשבת", at=DAY1 - timedelta(days=2))
    sat = DAY1 - timedelta(days=1)  # DAY1 הוא תמיד יום ראשון
    assert sat.weekday() == 5
    r = _run(sat)
    assert r.result["sent"] == 0 and r.result.get("skipped") == "not_school_day"
    assert rec.to(u.email) == []
    _run(DAY1)
    text = rec.to(u.email)[0]["text"]
    assert "בקשה ממתינה" in text and "עדכון לשבת" in text


@pytest.mark.parametrize("kind", [DayType.holiday, DayType.vacation])
def test_no_digest_on_institution_day_off(db, rec, make_user, off_day, kind):
    u = make_user()
    _digest_note(db, u, "עדכון ביום חופש")
    off_day(DAY1.date(), kind)
    r = _run(DAY1)
    assert r.result["sent"] == 0 and rec.to(u.email) == []
    assert db.query(DigestRun).filter_by(user_id=u.id).count() == 0
    _run(DAY2)
    assert "עדכון ביום חופש" in rec.to(u.email)[0]["text"]


def test_coordinator_personal_unavailability_does_not_stop_digest(db, rec, make_user):
    """"לא זמינה" אישית לא עוצרת את הסיכום שלה (החלטת בעלת המאגר)."""
    u, sub = make_user(), make_user()
    db.add(Availability(user_id=u.id, unavailable_until=DAY2.date(), substitute_id=sub.id))
    db.commit()
    _digest_note(db, u, "עדכון בזמן היעדרות")
    _run(DAY1)
    assert "עדכון בזמן היעדרות" in rec.to(u.email)[0]["text"]


# ---------- תזמון: שעה מההגדרה ----------

def test_digest_job_checks_every_few_minutes():
    """U2 (החלטה 565): הסיכום לא רץ בשעה אחת לכולן – המשימה בודקת כל כמה דקות למי הגיעה השעה."""
    from app import tasks  # noqa: F401
    from app.config import settings
    spec = jobs.get("digest.daily")
    assert spec.every_minutes == settings.digest_tick_minutes and spec.daily_at is None


def test_render_subject_hebrew_singular_and_plural():
    """#400: פריט אחד ולא "1 פריטים"; דחוף אחד ולא "1 דחופים"; רבים מ-2."""
    one = digest.DigestItem("א", None, False, True)
    urgent = digest.DigestItem("ב", None, True, True)
    assert digest.render([one])[0] == "סיכום יומי – פריט אחד"
    assert digest.render([one, one])[0] == "סיכום יומי – 2 פריטים"
    assert digest.render([urgent])[0] == "סיכום יומי – פריט אחד, מהם דחוף אחד"
    assert digest.render([urgent, urgent, one])[0] == "סיכום יומי – 3 פריטים, מהם 2 דחופים"


def test_plural_he():
    from app.services.util import plural_he
    assert plural_he(1, "בקשת השלמה אחת", "בקשות השלמה") == "בקשת השלמה אחת"
    assert plural_he(2, "בקשת השלמה אחת", "בקשות השלמה") == "2 בקשות השלמה"
    assert plural_he(0, "נבחנת אחת", "נבחנות") == "0 נבחנות"
