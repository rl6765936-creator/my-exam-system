"""בדיקות רצות מול מסד נפרד (TEST_DATABASE_URL), שנבנה מחדש עם נתוני הדמו בתחילת הריצה."""
import os

os.environ["DATABASE_URL"] = os.environ.get(
    "TEST_DATABASE_URL", "postgresql+psycopg://exam:exam@localhost:5432/exam_test")
os.environ["ENABLE_SCHEDULER"] = "0"
# בבדיקות אף פעם לא נשלח מייל אמיתי, גם אם בסביבה מוגדר EMAIL_BACKEND=smtp
os.environ["EMAIL_BACKEND"] = "console"
# שבת וחג כבויים בבדיקות, כדי שריצה בשבת או משימה בשעון מזויף לא ייחסמו. test_rest_days מדליקה (החלטה 900)
os.environ["REST_GUARD"] = "0"
os.environ.setdefault("JWT_SECRET", "test-secret-key-that-is-long-enough-1234")

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app import seed  # noqa: E402
from app.db import SessionLocal  # noqa: E402
from app.main import app  # noqa: E402


@pytest.fixture(scope="session", autouse=True)
def seeded():
    seed.reset()
    seed.run()
    yield


def pytest_configure(config):
    config.addinivalue_line("markers", "payment: בדיקה של תשלום על השלמה במזכירות (החלטה 1690): התשלום נדרש בה")
    config.addinivalue_line("markers", "exceptional_day: בדיקה של אישור \"מקרה חריג\" למבחן ביום שישי (FIX36)")


@pytest.fixture(autouse=True)
def _no_exceptional_day(request, monkeypatch):
    """FIX36 (החלטה 1060): מבחן ביום שישי דורש אישור "מקרה חריג". רוב הבדיקות בוחרות תאריך לפי היום הנוכחי, ולכן
    התאריך יכול ליפול בשישי בכל יום אחר. כדי שהן לא יהיו תלויות בתאריך ההרצה, האישור כבוי בהן. הבדיקות של הכלל
    עצמו מסומנות ב-`pytest.mark.exceptional_day` (tests/test_exceptional_day.py)."""
    if request.node.get_closest_marker("exceptional_day") is None:
        from app.services import events
        monkeypatch.setattr(events, "exceptional_day", lambda db, event_type, d: None)
    yield


@pytest.fixture(autouse=True)
def _no_makeup_payment(request):
    """החלטה 1690: ברירת המחדל של `makeups.payment_required` דלוקה, והשלמה שאושרה ממתינה לתשלום ולא נרשמת.
    רוב הבדיקות בודקות את שאר התהליך (שיבוץ, רשימות, תוצאות), ולכן התשלום כבוי בהן. הבדיקות של התשלום עצמו
    מסומנות ב-`pytest.mark.payment` (tests/test_makeup_payment.py)."""
    from app.services import makeup_payment
    if request.node.get_closest_marker("payment") is not None:
        yield
        return
    # לא monkeypatch: בדיקות שקוראות ל-monkeypatch.undo() (למשל test_voice_calls) היו מחזירות את התשלום
    with makeup_payment.suspended():
        yield


@pytest.fixture(autouse=True)
def _auth_limits():
    """הגבלת הקצב והנעילות בזיכרון (משימה 107) מתחילות מאפס בכל בדיקה."""
    from app.services import auth_security
    auth_security.reset_state()
    yield


@pytest.fixture(autouse=True)
def _demo_roles(seeded):
    """בדיקות ההמרה מריצות downgrade ו-upgrade על מסד הדמו, ושם תפקיד-על חוזר עם תפקיד מזכירה (החלטה 800).
    מחזירים את תפקידי הדמו, כדי שבדיקות ההרשאות הבאות לא יהיו תלויות בסדר ההרצה."""
    from app.models import User
    yield
    with SessionLocal() as s:
        leah = s.query(User).filter_by(username="leah").one()
        if leah.roles != ["super_role"]:
            leah.roles = ["super_role"]
            s.commit()


@pytest.fixture(autouse=True)
def _secretary_on_behalf_reset(seeded):
    """הרשאת המזכירות לאשר בשם מרכזת (R2, #241) חוזרת לברירת המחדל (אף סוג) אחרי כל בדיקה."""
    yield
    from app.models import CoordinatorPreference
    with SessionLocal() as s:
        s.query(CoordinatorPreference).filter(CoordinatorPreference.key.in_(
            ["secretary.approve_on_behalf", "onboarding.done"])).delete()
        s.commit()


@pytest.fixture()
def settings_cache_pinned(monkeypatch):
    """לבדיקות שסופרות שאילתות: מטמון ההגדרות (app_settings) לא פג באמצע המדידה. בלי זה, כשהריצה איטית
    (עומס) ועוברות 60 שניות (CACHE_SECONDS) בין החימום למדידה, נוספת שאילתה אחת של טעינת ההגדרות, והבדיקה
    נכשלת בלי קשר לקוד (FIX75, החלטה 1470). invalidate() עדיין טוען מחדש מיד."""
    from app.services import app_settings
    monkeypatch.setattr(app_settings, "CACHE_SECONDS", float("inf"))
    yield


@pytest.fixture()
def db():
    s = SessionLocal()
    yield s
    s.close()


@pytest.fixture(scope="session")
def client():
    return TestClient(app)


_tokens: dict[str, str] = {}


def login(client, username):
    if username not in _tokens:
        r = client.post("/api/auth/login", json={"username": username, "password": seed.PASSWORD})
        assert r.status_code == 200, r.text
        _tokens[username] = r.json()["token"]
    return {"Authorization": f"Bearer {_tokens[username]}"}


@pytest.fixture()
def as_():
    from fastapi.testclient import TestClient as _TC  # noqa
    c = TestClient(app)

    def _h(username):
        return login(c, username)
    return _h


def free_school_day(db, days: int):
    """יום הלימודים הראשון מ-today()+days שאין בו עדיין אף אירוע.

    לא מספיק next_school_day לבד: כשהיסט נופל בשבת, הוא והיסט של היום שאחריו מגיעים לאותו יום ראשון,
    ושתי בדיקות שהיו אמורות להיות בימים נפרדים מתנגשות (כך קרה ב-22.12.2026, למשל 144 ו-145 נפלו שניהם
    על 16.5.2027). כאן מדלגים על כל יום תפוס, ולכן הבדיקות עוברות בכל תאריך.
    """
    from datetime import timedelta

    from app.clock import today
    from app.models import Event
    from app.services.school_calendar import SchoolDays

    sd = SchoolDays(db)
    d = sd.next_school_day(today() + timedelta(days=days))
    while db.query(Event.id).filter(Event.date == d).first() is not None:
        d = sd.next_school_day(d + timedelta(days=1))
    return d
