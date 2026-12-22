"""נתוני דמו עשירים, חלק 2: אירועי הלוח (מבחנים, הגשות, פרויקטים, טיולים, פעילויות). ראו seed_rich.py."""
from __future__ import annotations

from collections import defaultdict
from datetime import date, datetime, time, timedelta

from sqlalchemy import insert

from . import demo_people as dp
from .clock import now
from .models import (
    Event, EventParticipant, EventStatus, EventType, GroupType, ParticipantOrigin, Subject, User,
)
from .seed_rich import Rich
from .services.history import record

EXAM_KINDS = ["מבחן אמצע", "מבחן מסכם", "בוחן", "מבחן סוף נושא", "מבחן מחצית", "בוחן בכתב", "מבחן עיוני"]
SUB_KINDS = ["הגשת עבודה", "הגשת תיק עבודות", "הגשת סיכום", "הגשת עבודה מסכמת", "הגשת תרגיל"]
PROJ_KINDS = ["פרויקט גמר", "פרויקט קבוצתי", "פרויקט מעשי", "מיני-פרויקט"]
ACT_INST = ["הרצאת אורחת", "יום גיבוש", "סדנת מיומנויות", "כנס מחזור", "ערב נשים", "פעילות חסד", "יום עיון",
            "הכנה לשנת ההוראה", "שיעור חיזוק", "ערב הוקרה למורות"]
ACT_SPEC = ["סדנה מעשית", "הדרכה בשטח", "מפגש עם מורה מוסמכת", "סיור הכרות", "יום התנסות", "הרצאת אורחת"]
TRIPS = ["סיור לימודי בירושלים", "טיול מחזור", "סיור בבית ספר לדוגמה", "יום כיף בצפון", "סיור במוזיאון",
         "טיול לים המלח"]
TIMES = ["08:30", "09:00", "09:30", "10:00", "11:00", "12:00", "13:00"]
KODESH_COORDS = ["bracha", "pessi", "ruchama", "aviva", "geula", "tamar"]


def teacher(r: Rich) -> str:
    return f"{r.rng.choice(dp.TEACHER_TITLES)} {r.rng.choice(dp.LAST_NAMES)}"


def school_days_between(r: Rich, a: date, b: date, *, no_friday: bool = True) -> list[date]:
    out, cur = [], a
    while cur <= b:
        if r.sd.is_school_day(cur) and not (no_friday and cur.weekday() == 4):
            out.append(cur)
        cur += timedelta(days=1)
    return out


def make_event(r: Rich, owner: User, type_: EventType, title: str, subject: Subject | None, gt: GroupType,
               gid: int | None, d: date, tm: str = "09:00", status: EventStatus = EventStatus.published,
               created_days_before: int | None = None, typed_by: User | None = None, source=None,
               seen: bool = True, extra_ids: list[int] = (), **kw) -> Event:
    """אירוע עם משתתפות (הכנסה מרוכזת). created_at מוקדם בימים, כדי שההיסטוריה תיראה אמיתית."""
    from .services import events as ev
    db = r.db
    fixed = kw.pop("fixed", type_ == EventType.external_exam)
    e = Event(type=type_, title=title, subject_id=subject.id if subject else None, group_type=gt, group_id=gid,
              date=d, time=time.fromisoformat(tm), owner_id=owner.id, typed_by_id=(typed_by or owner).id,
              status=status, fixed=fixed,
              postponable=kw.pop("postponable", type_ in (EventType.internal_exam, EventType.submission, EventType.project)),
              blocked_before=kw.pop("blocked_before", 1 if type_ in ev.EXAM_TYPES else 0),
              max_postpone_days=kw.pop("max_postpone_days", 10 if type_ == EventType.internal_exam else None),
              allow_advance=kw.pop("allow_advance", False), **kw)
    if source is not None:
        e.source = source
    if created_days_before is None:
        created_days_before = r.rng.randint(10, 35)
    created = datetime.combine(max(d - timedelta(days=created_days_before), date(2026, 9, 1)), time(8, 10)) + \
        timedelta(minutes=r.rng.randint(0, 600))
    if created > now():
        created = now() - timedelta(hours=r.rng.randint(2, 40))
    e.created_at = created
    db.add(e)
    db.flush()
    ids = list(r.group_ids(gt, gid)) + list(extra_ids)
    seen_at = created + timedelta(days=1) if seen else None
    if ids:
        db.execute(insert(EventParticipant), [
            {"event_id": e.id, "student_id": s, "origin": ParticipantOrigin.group, "manually_excluded": False,
             "pending_add": False, "seen_at": seen_at} for s in ids])
    db.expire(e, ["participants"])
    h = record(db, "event", e.id, "יצירה", actor=owner, typed_by=typed_by)
    h.created_at = created
    return e


def free_for(r: Rich, ids: list[int], d: date, before: int) -> bool:
    o = r.sd.ordinal(d)
    if o is None:
        return False
    want = set(range(o - before, o + 1))
    return not any(r.occ[s] & want for s in ids)


def reserve(r: Rich, ids: list[int], d: date, before: int) -> None:
    o = r.sd.ordinal(d)
    if o is None:
        return
    want = set(range(o - before, o + 1))
    for s in ids:
        r.occ[s] |= want


def place_exam(r: Rich, ids: list[int], days: list[date], before: int) -> date | None:
    """יום אקראי מהטווח שבו אף תלמידה לא נחסמת (בימי החסימה של מבחנים אחרים). None אם אין."""
    order = days[:]
    r.rng.shuffle(order)
    for d in order:
        if free_for(r, ids, d, before):
            reserve(r, ids, d, before)
            return d
    return None


def place_first(r: Rich, ids: list[int], days: list[date], target: date, before: int) -> date | None:
    """היום הפנוי הקרוב ביותר ל-target."""
    for d in sorted(days, key=lambda x: (abs((x - target).days), x)):
        if free_for(r, ids, d, before):
            reserve(r, ids, d, before)
            return d
    return None


# מבחני "מוקד" של המרכזות הראשיות בדמו: מבחן עתידי לכל בקשת אישור שמגיעה אליהן (יום יחסי להיום)
FOCUS = [
    ("miriam", "חינוך מיוחד", [1, 4, 8, 12]), ("chana", "מחשבים", [2, 9]), ("chana", "גרפיקה", [6]),
    ("esther", "הוראת אנגלית", [1, 7]), ("dvora", "גננות", [3, 10]), ("shoshana", "חינוך מיוחד", [14]),
    ("tehila", "חינוך מיוחד", [16]), ("ayelet", "הוראת אנגלית", [11]), ("malka", "ייעוץ חינוכי", [5]),
    ("batya", "הוראה יסודית", [13]), ("sima", "הוראת מתמטיקה", [15]), ("adina", "אמנות ויצירה", [9]),
    ("leora", "מדעים וטכנולוגיה", [17]), ("tzipora", "גננות", [0]), ("naomi", "גרפיקה", [0]),
]


def focus_events(r: Rich) -> None:
    """נוצרים ראשונים, לפני שהלוח מתמלא, כדי שיהיה להם מקום: מבחנים של המרכזות הראשיות לבקשות האישור,
    וזוג מבחנים מהלוח המיובא שמתנגשים באמת (אותו יום, שעות חופפות, תלמידות משותפות)."""
    rng, T = r.rng, r.T
    days = school_days_between(r, T, T + timedelta(days=30))
    r.focus = defaultdict(list)
    # שני מבחנים מהלוח המיובא שמתנגשים: זוג ההתמחויות עם הכי הרבה תלמידות משותפות
    sets = {n: set(r.by_spec[sp.id]) for n, sp in r.specs.items()}
    names = list(sets)
    best = sorted(((len(sets[a] & sets[b]), a, b) for i, a in enumerate(names) for b in names[i + 1:]), reverse=True)
    r.import_conflict = None
    for _shared, a, b in best[:5]:
        sa, sb = rng.choice(r.spec_subjects[a]), rng.choice(r.spec_subjects[b])
        union = list(sets[a] | sets[b])
        d = place_first(r, union, days, T + timedelta(days=11), 1)
        if d is None:
            continue
        from .models import EventSource
        sec = r.user("sara")
        ea = make_event(r, r.db.get(User, sa.coordinator_id), EventType.internal_exam, f"{sa.name} – מבחן מחצית", sa,
                        GroupType.specialization, r.specs[a].id, d, "09:00", duration_minutes=120, teacher_name=teacher(r),
                        source=EventSource.import_, typed_by=sec, created_days_before=9, blocked_before=1)
        eb = make_event(r, r.db.get(User, sb.coordinator_id), EventType.internal_exam, f"{sb.name} – מבחן מחצית", sb,
                        GroupType.specialization, r.specs[b].id, d, "10:00", duration_minutes=120, teacher_name=teacher(r),
                        source=EventSource.import_, typed_by=sec, created_days_before=9, blocked_before=1)
        r.exams_future += [ea, eb]
        r.events += [ea, eb]
        r.import_conflict = (ea, eb)
        break

    for username, spec, offsets in FOCUS:
        subs = [s for s in r.subjects.values() if s.coordinator_id == r.user(username).id
                and s.specialization_id == r.specs[spec].id]
        if not subs:
            continue
        ids = r.group_ids(GroupType.specialization, r.specs[spec].id)
        for off in offsets:
            d = place_first(r, ids, days, T + timedelta(days=off), 1)
            if d is None:
                continue
            sub = rng.choice(subs)
            e = make_event(r, r.user(username), EventType.internal_exam, f"{sub.name} – {rng.choice(EXAM_KINDS)}", sub,
                           GroupType.specialization, r.specs[spec].id, d, rng.choice(["09:00", "10:00"]),
                           blocked_before=1, duration_minutes=90, teacher_name=teacher(r), seen=False,
                           created_days_before=rng.randint(12, 30))
            r.focus[(username, spec)].append(e)
            r.exams_future.append(e)
            r.events.append(e)


def build_events(r: Rich) -> None:
    db, rng, T = r.db, r.rng, r.T
    r.occ = defaultdict(set)
    r.events = []
    # אירועי הדמו הרגיל תפוסים כבר: גם הם חוסמים ימים, כדי שלא ייווצרו התנגשויות מקריות
    from .models import EventParticipant as EP
    base_exams = db.query(Event).filter(Event.type.in_([EventType.internal_exam, EventType.external_exam]),
                                        Event.status == EventStatus.published).all()
    for be in base_exams:
        ids = [x for (x,) in db.query(EP.student_id).filter(EP.event_id == be.id)]
        reserve(r, ids, be.date, be.blocked_before or 0)
    r.exams_past = []
    r.exams_future = []
    spec_subjects: dict[str, list[Subject]] = defaultdict(list)
    kodesh_subjects: list[Subject] = []
    name_of_spec = {sp.id: n for n, sp in r.specs.items()}
    for s in r.subjects.values():
        if s.is_kodesh:
            kodesh_subjects.append(s)
        elif s.specialization_id:
            spec_subjects[name_of_spec[s.specialization_id]].append(s)
    r.spec_subjects, r.kodesh_subjects = spec_subjects, kodesh_subjects
    coord_by_id = {u.id: u for u in r.users.values()}
    past_days = school_days_between(r, date(2026, 10, 12), T - timedelta(days=3))
    soon = school_days_between(r, T + timedelta(days=1), T + timedelta(days=21))
    later = school_days_between(r, T + timedelta(days=22), T + timedelta(days=75))
    r.future_days = soon + later
    r.past_days = past_days
    focus_events(r)

    def owner_of(sub: Subject) -> User:
        return coord_by_id[sub.coordinator_id]

    def one_exam(sub: Subject, gt: GroupType, gid: int, days: list[date], past: bool, ext: bool = False) -> Event | None:
        ids = r.group_ids(gt, gid)
        before = 2 if ext else (2 if rng.random() < 0.12 else 1)
        d = place_exam(r, ids, days, before)
        if d is None:
            return None
        if ext:
            e = make_event(r, owner_of(sub), EventType.external_exam, f"בחינה חיצונית – {sub.name}", sub, gt, gid, d,
                           "09:00", blocked_before=2, duration_minutes=180)
        else:
            e = make_event(r, owner_of(sub), EventType.internal_exam, f"{sub.name} – {rng.choice(EXAM_KINDS)}", sub,
                           gt, gid, d, rng.choice(TIMES[:5]), blocked_before=before,
                           duration_minutes=rng.choice([60, 90, 90, 120]), teacher_name=teacher(r),
                           seen=past)
        (r.exams_past if past else r.exams_future).append(e)
        r.events.append(e)
        return e

    spec_names = list(r.specs)
    spec_w = [len(r.by_spec[r.specs[n].id]) for n in spec_names]

    def spec_exam(days, past):
        for _ in range(30):
            n = rng.choices(spec_names, spec_w)[0]
            if one_exam(rng.choice(spec_subjects[n]), GroupType.specialization, r.specs[n].id, days, past):
                return

    def class_exam(days, past):
        for _ in range(30):
            c = rng.choice(r.classes)
            if one_exam(rng.choice(kodesh_subjects), GroupType.home_class, c.id, days, past):
                return

    for _ in range(22):
        spec_exam(past_days, True)
    for _ in range(9):
        class_exam(past_days, True)
    for n in ("הוראת אנגלית", "גננות"):  # חיצוניות בעבר
        one_exam(rng.choice(spec_subjects[n]), GroupType.specialization, r.specs[n].id, past_days, True, ext=True)
    for i in range(36):
        spec_exam(soon if i % 5 < 3 else later, False)
    for i in range(12):
        class_exam(soon if i % 5 < 3 else later, False)
    for n in ("הוראת אנגלית", "גננות", "חינוך מיוחד", "הוראה יסודית"):  # חיצוניות בחורף ובאביב
        one_exam(rng.choice(spec_subjects[n]), GroupType.specialization, r.specs[n].id, later[-30:], False, ext=True)

    # --- הגשות, פרויקטים, טיולים ופעילויות ---
    def submission(d: date, status=EventStatus.published):
        n = rng.choice(spec_names)
        sub = rng.choice(spec_subjects[n])
        return make_event(r, owner_of(sub), EventType.submission, f"{sub.name} – {rng.choice(SUB_KINDS)}", sub,
                          GroupType.specialization, r.specs[n].id, d, rng.choice(["12:00", "13:00", "14:00"]),
                          status=status, seen=d < T)

    def project(d: date, status=EventStatus.published):
        n = rng.choice(spec_names)
        sub = rng.choice(spec_subjects[n])
        return make_event(r, owner_of(sub), EventType.project, f"{sub.name} – {rng.choice(PROJ_KINDS)}", sub,
                          GroupType.specialization, r.specs[n].id, d, "10:00", status=status,
                          prep_start=d - timedelta(days=rng.randint(10, 20)), seen=d < T,
                          description="הגשה מודפסת וקובץ דיגיטלי")

    def trip(d: date, status=EventStatus.published):
        if rng.random() < 0.4:
            gt, gid, who = GroupType.institution, None, "כל המוסד"
        else:
            c = rng.choice(r.classes)
            gt, gid, who = GroupType.home_class, c.id, c.name
        return make_event(r, r.user(rng.choice(KODESH_COORDS)), EventType.trip, f"{rng.choice(TRIPS)} – {who}", None,
                          gt, gid, d, "07:30", status=status, seen=d < T, blocked_before=0)

    def activity(d: date, status=EventStatus.published):
        if rng.random() < 0.45:
            gt, gid = GroupType.institution, None
            owner = r.user(rng.choice(["leah"] + KODESH_COORDS))
            title = rng.choice(ACT_INST)
        elif rng.random() < 0.5:
            c = rng.choice(r.classes)
            gt, gid = GroupType.home_class, c.id
            owner = r.user(rng.choice(KODESH_COORDS))
            title = f"{rng.choice(ACT_INST)} – {c.name}"
        else:
            n = rng.choice(spec_names)
            gt, gid = GroupType.specialization, r.specs[n].id
            owner = owner_of(rng.choice(spec_subjects[n]))
            title = f"{rng.choice(ACT_SPEC)} – {n}"
        return make_event(r, owner, EventType.activity, title, None, gt, gid, d,
                          rng.choice(["08:30", "11:00", "13:00"]), status=status, seen=d < T)

    r.make = {"submission": submission, "project": project, "trip": trip, "activity": activity}
    for key, cp, cf in (("submission", 8, 36), ("project", 3, 14), ("trip", 3, 8), ("activity", 10, 32)):
        fn = r.make[key]
        for _ in range(cp):
            r.events.append(fn(rng.choice(past_days)))
        for _ in range(cf):  # רוב האירועים בשלושת השבועות הקרובים: לוח עמוס
            r.events.append(fn(rng.choice(soon if rng.random() < 0.68 else later)))

    # אירועי חג ומחצית לכל המוסד (לפי הלוח העברי)
    def inst(owner: str, title: str, d: date, tm: str = "10:00"):
        if r.sd.is_school_day(d):
            r.events.append(make_event(r, r.user(owner), EventType.activity, title, None, GroupType.institution, None,
                                       d, tm, seen=d < T, blocked_before=0))
    inst("leah", "הרצאת אורחת לכל המוסד", T, "11:00")
    inst("leah", "אירוע חנוכה לכל המוסד", date(2026, 12, 3), "10:30")
    inst("leah", "עצרת ט״ו בשבט", date(2027, 1, 21), "11:00")
    inst("leah", "מסיבת סיום מחצית", date(2027, 1, 28), "11:00")
    inst("bracha", "ערב פורים: הכנות ושמחה", date(2027, 3, 22), "10:00")
    inst("pessi", "יום עיון לקראת פסח", date(2027, 4, 11), "10:00")

    # ימים עמוסים: מבחן + הגשה + פעילות באותו יום לאותה קבוצה (אזהרות עומס, בלי התנגשות)
    heavy = [e for e in r.exams_future if e.type == EventType.internal_exam and e.date <= T + timedelta(days=21)]
    for k in (1, 3, 6, 9):
        if k >= len(heavy):
            break
        e = heavy[k]
        sub = e.subject
        r.events.append(make_event(r, owner_of(sub), EventType.submission, f"{sub.name} – הגשת תרגיל", sub,
                                   e.group_type, e.group_id, e.date, "13:00", seen=False))
        r.events.append(make_event(r, owner_of(sub), EventType.activity, "הרצאת אורחת", None,
                                   e.group_type, e.group_id, e.date, "12:00", seen=False))
    db.flush()
    r.counts["events"] = len(r.events)
