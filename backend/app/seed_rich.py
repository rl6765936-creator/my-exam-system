"""נתוני דמו עשירים: מוסד גדול ועסוק, כולו בדוי (`python -m app.seed --reset --demo-rich`).

רץ אחרי נתוני הדמו הרגילים (seed._run), ומוסיף עליהם: כ-500 תלמידות ב-12 כיתות, 10 התמחויות, כ-45 מקצועות,
כ-28 מרכזות, 6 מזכירות, לוח מחצית עם 150–250 אירועים (עבר, ועשרות בשבועות הקרובים), וכל התהליכים מלאים:
בקשות אישור, דחיות, השלמות בכל סטטוס, מועדי השלמה עם נבחנות, חובות וחובות ותיקות, בוגרות, ייבוא עם דוח התנגשויות,
צינתוקים ומיילים, התראות לכל תפקיד והיסטוריית פעילות.

עקרונות:
- מה שאפשר נבנה דרך שכבת השירותים (נוכחות, חובות, בקשות השלמה, דחייה, בקשות אישור), כדי שהמצבים אמיתיים.
- אירועי הלוח נוצרים ישירות, עם תאריכים שבוחרת בדיקה שלנו בלי התנגשויות (חוץ ממקרים מכוונים).
- אקראיות קבועה (זרע 5787), כך שכל הרצה נותנת אותו מוסד.
- לא נשלח שום מייל או שיחה אמיתיים: בזמן הבנייה ספק המייל והשיחות מוחלפים ב-console/dummy.
- אין כאן שם, מייל או טלפון אמיתיים. התאמה מקומית: backend/demo_people.local.json (ראו docs/demo-data.md).
"""
from __future__ import annotations

import random
from collections import defaultdict
from datetime import date, datetime, time, timedelta

from sqlalchemy.orm import Session

from . import demo_people as dp
from .clock import today
from .config import settings
from .models import (
    GradStatus, GroupType, HomeClass, InstitutionDay, Role, SecretaryCoordinator, Specialization, Student, StudentStatus, Subject, User,
    DayType, Perm,
)
from .services import app_settings
from .services.school_calendar import SchoolDays, rebuild_school_days
from .services.util import with_check_digit

SEED = 5787


class Rich:
    """הקשר הבנייה: מסד, אקראיות, ומה שנבנה עד כה."""

    def __init__(self, db: Session, pw_hash: str):
        self.db = db
        self.pw_hash = pw_hash
        self.rng = random.Random(SEED)
        self.T = today()
        self.users: dict[str, User] = {}
        self.specs: dict[str, Specialization] = {}
        self.subjects: dict[str, Subject] = {}
        self.classes: list[HomeClass] = []
        self.students: list[Student] = []  # פעילות בלבד
        self.graduates: list[Student] = []
        self.by_class: dict[int, list[int]] = defaultdict(list)
        self.by_spec: dict[int, list[int]] = defaultdict(list)
        self.sd: SchoolDays | None = None
        self.counts: dict[str, int] = {}

    # ---- עזרים ----
    def user(self, username: str) -> User:
        return self.users[username]

    def group_ids(self, gt: GroupType, gid: int | None) -> list[int]:
        if gt == GroupType.institution:
            return [s.id for s in self.students]
        if gt == GroupType.home_class:
            return self.by_class[gid or 0]
        return self.by_spec[gid or 0]


# ======================= 1. אנשים, כיתות, מקצועות =======================

def _apply_staff_contacts(r: Rich) -> None:
    """מייל וטלפון לכל הצוות (plus-addressing לפי DEMO_EMAIL_BASE), ודריסות מהקובץ המקומי."""
    for i, (key, u) in enumerate(sorted(r.users.items())):
        username = u.username
        ov = dp.staff_override(username)
        u.email = dp.staff_email(username)
        if ov.get("full_name"):
            u.full_name = str(ov["full_name"])
        if ov.get("roles"):
            u.roles = [str(x) for x in ov["roles"]]
        if ov.get("phone"):
            u.phone = str(ov["phone"])
        elif username not in dp.FIXED_STAFF or not u.phone or u.phone.startswith("052-7"):
            u.phone = dp.staff_phone(i)


def apply_people(r: Rich) -> None:
    """אנשי צוות מההתאמה המקומית (demo_people.local.json או DEMO_PEOPLE_JSON) תופסים את מקומם של בדויים:
    מקבלים את שם המשתמשת, השם, המייל והטלפון, ואת המקצועות וההתמחות של הבדויה. כך הסכום נשאר כמו שהיה,
    והמרכזות והמזכירות האמיתיות הן הצוות הראשי. מזכירה עם `secretary_of` משויכת למרכזת הזו."""
    people = dp.extra_people()
    if not people:
        return
    claimed: set[int] = set()
    by_new: dict[str, User] = {}
    for p in people:
        is_sec = p.get("kind") == "sec"
        want = {str(x) for x in (p.get("specs") or [])}
        donors = [u for k, u in sorted(r.users.items())
                  if k not in dp.FIXED_STAFF and u.id not in claimed and u.has(Role.secretary if is_sec else Role.coordinator)
                  and (is_sec or bool(p.get("kodesh")) == (Perm.kodesh.value in (u.perms or [])))]
        match = [u for u in donors if want & {sp.name for sp in u.specializations}] or donors
        if not match:
            continue
        u = match[0]
        claimed.add(u.id)
        u.username, u.full_name = str(p["username"]), str(p["full_name"])
        if p.get("roles"):
            u.roles = [str(x) for x in p["roles"]]
        by_new[u.username] = u
    for p in people:
        u = by_new.get(str(p["username"]))
        boss_name = str(p.get("secretary_of") or "")
        boss = by_new.get(boss_name) or r.users.get(boss_name) or next(
            (x for x in r.users.values() if x.username == boss_name), None)
        if u is not None and boss is not None and not r.db.get(SecretaryCoordinator, (u.id, boss.id)):
            r.db.add(SecretaryCoordinator(secretary_id=u.id, coordinator_id=boss.id))
    r.db.flush()


def build_people(r: Rich) -> None:
    db = r.db
    for u in db.query(User).all():
        if not u.has(Role.student):
            r.users[u.username] = u
    r.specs = {s.name: s for s in db.query(Specialization).all()}
    for name, color in dp.NEW_SPECIALIZATIONS:
        s = Specialization(name=name, color=color)
        db.add(s)
        r.specs[name] = s
    db.flush()

    for username, name, kind, specs, kodesh in dp.NEW_STAFF:
        roles = [Role.coordinator.value] if kind == "coord" else [Role.secretary.value]
        u = User(username=username, full_name=name, password_hash=r.pw_hash, roles=roles,
                 perms=[Perm.kodesh.value] if kodesh else [], email=f"{username}@example.org")
        u.specializations = [r.specs[s] for s in specs]
        db.add(u)
        r.users[username] = u
    db.flush()
    # הרחבת ההתמחויות של מרכזות קיימות (מרכזת אחת יכולה להיות אחראית על כמה התמחויות)
    r.user("miriam").specializations = [r.specs["חינוך מיוחד"], r.specs["ייעוץ חינוכי"]]
    r.user("esther").specializations = [r.specs["הוראת אנגלית"], r.specs["הוראת מתמטיקה"]]

    # מקצועות
    r.subjects = {s.name: s for s in db.query(Subject).all()}
    for name, spec, coord, kod in dp.NEW_SUBJECTS:
        s = Subject(name=name, specialization_id=r.specs[spec].id if spec else None,
                    coordinator_id=r.user(coord).id, is_kodesh=kod)
        db.add(s)
        r.subjects[name] = s
    db.flush()

    # שיוך מזכירות: כל מזכירה חדשה אחראית על קבוצת מרכזות. שרה נשארת עם השיוך מהדמו הרגיל
    groups = {
        "hodaya": ("shoshana", "tehila", "malka", "shifra", "batya", "hadassa", "ruth"),
        "aliza": ("yocheved", "naomi", "adina", "yehudit", "leora", "nechama", "sima", "orna"),
        "yael": ("ayelet", "tzipora", "rachel", "ruchama", "aviva", "geula", "tamar", "pessi"),
    }
    for sec, coords in groups.items():
        for c in coords:
            db.add(SecretaryCoordinator(secretary_id=r.user(sec).id, coordinator_id=r.user(c).id))
    db.flush()

    apply_people(r)
    _apply_staff_contacts(r)

    # מנהלת הסמינר ומנהלת אדמיניסטרטיבית: הגדרות מוסד
    app_settings.set_value(db, app_settings.INSTITUTION_NAME_KEY, "סמינר נווה שושנים", r.user("leah"))
    app_settings.set_value(db, app_settings.SECRETARY_PHONE_KEY, "02-555-0100", r.user("leah"))

    # כניסות אחרונות, כדי שלא יראו כמו חשבונות חדשים
    for i, (un, u) in enumerate(sorted(r.users.items())):
        u.first_login_year = 2026
        u.last_login_at = datetime.combine(r.T - timedelta(days=i % 4), time(8 + i % 5, 5 + i * 7 % 50))


# ======================= 2. תלמידות =======================

def build_students(r: Rich) -> None:
    db, rng = r.db, r.rng
    T = r.T
    year_end = (T.year + 1) if T.month >= 9 else T.year
    existing = {c.name: c for c in db.query(HomeClass).filter(HomeClass.graduation_year.isnot(None)).all()}
    r.classes = []
    for name, off, _size in dp.CLASS_PLAN:
        c = existing.get(name)
        if c is None:
            c = HomeClass(name=name, graduation_year=year_end + off)
            db.add(c)
        r.classes.append(c)
    old_classes = []
    for k in range(1, 5):  # כיתות של מחזורים שסיימו (לבוגרות)
        c = HomeClass(name=f"שנה ב' – כיתה {k}", graduation_year=year_end - 1)
        db.add(c)
        old_classes.append(c)
    db.flush()

    used_names = {(s.first_name, s.last_name) for s in db.query(Student).all()}
    used_ids = {s.national_id for s in db.query(Student).all()}
    n_user = db.query(User).filter(User.student_id.isnot(None)).count()  # student2..student40 קיימות
    spec_names = list(r.specs)
    # משקל להתמחויות: הגדולות יותר מקבלות יותר תלמידות
    weights = {"חינוך מיוחד": 14, "מחשבים": 8, "גרפיקה": 7, "הוראת אנגלית": 9, "גננות": 13, "ייעוץ חינוכי": 9,
               "הוראה יסודית": 15, "אמנות ויצירה": 6, "מדעים וטכנולוגיה": 6, "הוראת מתמטיקה": 8}
    wl = [weights[n] for n in spec_names]

    def new_student(cls: HomeClass | None, grad_year: int, status=StudentStatus.active) -> Student:
        for _ in range(500):
            fn, ln = rng.choice(dp.FIRST_NAMES), rng.choice(dp.LAST_NAMES)
            if (fn, ln) not in used_names:
                break
        used_names.add((fn, ln))
        k = len(used_ids) + 1
        nid = with_check_digit(str(41000000 + k * 613))
        while nid in used_ids:
            k += 1
            nid = with_check_digit(str(41000000 + k * 613))
        used_ids.add(nid)
        st = Student(first_name=fn, last_name=ln, national_id=nid, phone=dp.student_phone(k), status=status,
                     email=None, home_class_id=cls.id if cls else None, graduation_year=grad_year)
        n = rng.choices(spec_names, wl)[0]
        chosen = [r.specs[n]]
        if rng.random() < 0.27:
            other = rng.choices(spec_names, wl)[0]
            if other != n:
                chosen.append(r.specs[other])
        st.specializations = chosen
        db.add(st)
        return st

    # תלמידות פעילות: ממלאים כל כיתה עד הגודל המתוכנן
    cur = {c.id: db.query(Student).filter(Student.home_class_id == c.id).count() for c in r.classes}
    new_active = []
    for c, (_n, off, size) in zip(r.classes, dp.CLASS_PLAN):
        for _ in range(max(0, size - cur[c.id])):
            new_active.append(new_student(c, year_end + off))
    db.flush()
    for st in new_active:
        n_user += 1
        st.email = f"student{n_user + 1}@example.org"
        db.add(User(username=f"student{n_user + 1}", full_name=st.full_name, password_hash=r.pw_hash,
                    roles=[Role.student.value], student_id=st.id, email=st.email,
                    first_login_year=2026 if rng.random() < 0.8 else None))
    # בוגרות של מחזורים קודמים (לא מתחברות)
    grads = []
    statuses = [GradStatus.got_cert] * 14 + [GradStatus.waiting_cert] * 6 + [GradStatus.no_cert] * 8
    for i, gs in enumerate(statuses):
        c = old_classes[i % 4]
        st = new_student(c, c.graduation_year, StudentStatus.graduate)
        st.grad_status = gs
        st.grad_since = date(c.graduation_year, 6, 28) - timedelta(days=rng.randint(0, 14))
        if gs == GradStatus.got_cert:
            st.grad_cert_date = st.grad_since + timedelta(days=rng.randint(30, 120))
        st.email = f"grad{i + 1}@example.org"
        grads.append(st)
    db.flush()

    r.graduates = [s for s in db.query(Student).filter(Student.status == StudentStatus.graduate).all()]
    r.students = db.query(Student).filter(Student.status == StudentStatus.active).order_by(Student.id).all()
    for st in r.students:
        if st.home_class_id:
            r.by_class[st.home_class_id].append(st.id)
        for sp in st.specializations:
            r.by_spec[sp.id].append(st.id)
    # לא להשאיר תלמידות בלי מייל (הבסיסיות)
    for st in r.students:
        st.email = st.email or f"student{st.id}@example.org"


# ======================= 3. לוח המוסד (לפי הלוח העברי) =======================

# תשפ"ז: ר"ה 12.9.2026 (שבת); כיפור 21.9; סוכות 26.9; חנוכה 5.12 (כ"ה כסלו); פורים 23.3.2027 (י"ד אדר ב'); פסח 22.4.2027 (ט"ו ניסן)
CALENDAR = [
    (date(2026, 9, 13), date(2026, 9, 13), DayType.holiday, "ראש השנה – יום ב'"),
    (date(2026, 9, 21), date(2026, 9, 21), DayType.holiday, "יום הכיפורים"),
    (date(2026, 9, 22), date(2026, 10, 4), DayType.vacation, "חופשת סוכות"),
    (date(2027, 1, 31), date(2027, 2, 4), DayType.vacation, "חופשת בין המחצית"),
    (date(2027, 3, 24), date(2027, 3, 24), DayType.holiday, "שושן פורים"),
]


def build_calendar(r: Rich) -> None:
    db = r.db
    have = {d.date for d in db.query(InstitutionDay).all()}
    for a, b, t, name in CALENDAR:
        cur = a
        while cur <= b:
            if cur not in have:
                db.add(InstitutionDay(date=cur, type=t, name=name))
                have.add(cur)
            cur += timedelta(days=1)
    db.flush()
    rebuild_school_days(db)
    db.flush()
    r.sd = SchoolDays(db)


def summary(db: Session, extra: dict[str, int]) -> dict[str, int]:
    """הכמויות שנוצרו, להדפסה בסוף ההרצה."""
    from .models import Debt, Event, MakeupRequest
    staff = db.query(User).filter(User.student_id.is_(None)).all()
    out = {
        "students": db.query(Student).filter(Student.status == StudentStatus.active).count(),
        "graduates": db.query(Student).filter(Student.status == StudentStatus.graduate).count(),
        "classes": db.query(HomeClass).filter(HomeClass.graduation_year >= date.today().year).count(),
        "specializations": db.query(Specialization).count(), "subjects": db.query(Subject).count(),
        "coordinators": sum(1 for u in staff if u.has(Role.coordinator)),
        "secretaries": sum(1 for u in staff if u.has(Role.secretary)),
        "super_role": sum(1 for u in staff if u.has(Role.super_role)),
        "events_total": db.query(Event).count(), "debts": db.query(Debt).count(),
        "makeup_requests": db.query(MakeupRequest).count(),
    }
    return {**out, **{k: v for k, v in extra.items() if k not in out}}


NEW_BADGE_EXAMS = 2


def limit_new_badges(db: Session, keep: int = NEW_BADGE_EXAMS) -> None:
    """בכניסה ראשונה אין רשימה ארוכה של "חדש": רק `keep` המבחנים המפורסמים הקרובים נשארים לא נקראו, וכל השאר נקראו."""
    from sqlalchemy import update
    from .models import Event, EventParticipant, EventStatus, EventType
    keep_ids = [i for (i,) in db.query(Event.id).join(EventParticipant, EventParticipant.event_id == Event.id)
                .filter(Event.status == EventStatus.published, Event.type == EventType.internal_exam,
                        Event.date >= today(), EventParticipant.seen_at.is_(None))
                .group_by(Event.id, Event.date).order_by(Event.date, Event.id).limit(keep)]
    q = update(EventParticipant).where(EventParticipant.seen_at.is_(None))
    if keep_ids:
        q = q.where(EventParticipant.event_id.notin_(keep_ids))
    db.execute(q.values(seen_at=datetime.now()))


def populate(db: Session, pw_hash: str) -> dict[str, int]:
    """נקראת אחרי נתוני הדמו הרגילים. מחזירה ספירות."""
    # בזמן הבנייה אין מייל או שיחה אמיתיים, גם אם בסביבה מוגדר SMTP או Twilio
    settings.email_backend = "console"
    settings.caller_backend = "dummy"
    r = Rich(db, pw_hash)
    build_people(r)
    build_students(r)
    build_calendar(r)
    from . import seed_events
    seed_events.build_events(r)
    from . import seed_flows
    seed_flows.run(r)
    from . import seed_requests
    seed_requests.run(r)
    from . import seed_misc
    seed_misc.run(r)
    limit_new_badges(db)
    db.commit()
    return summary(db, r.counts)
