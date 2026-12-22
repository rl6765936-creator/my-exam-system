"""נתוני דמו: משתמשת לכל תפקיד, כיתות, התמחויות, 40 תלמידות, ואירועים סביב התאריך של היום.

הרצה:  python -m app.seed          (רק אם המסד ריק)
        python -m app.seed --reset  (מוחק הכול ובונה מחדש)
        python -m app.seed --reset --demo-rich  (מוסד גדול ועסוק, לתצוגה: docs/demo-data.md)
הסיסמה של כל משתמשות הדמו נלקחת מ-SEED_PASSWORD (ברירת מחדל: demo1234).
בייצור (APP_ENV=production) ה-seed לא רץ בכלל, וב-staging רק עם SEED_PASSWORD חזקה (החלטות 1361–1362).
"""
import os
import random
import sys
from datetime import date, datetime, time, timedelta

from sqlalchemy import text

from .clock import today
from .config import settings
from .db import Base, SessionLocal, engine
from .models import (
    AttStatus, DayType, Debt, Event, EventSource, EventStatus, EventType, GroupType, HomeClass, ImportJob, ImportRow, ImportStatus,
    InstitutionDay, MakeupSlot, MRStatus, Perm, Role, SecretaryCoordinator, Specialization, Student, StudentStatus,
    Subject, User, GradStatus, QuizRecord,
)
from .security import hash_password
from .services import after_exam as ae
from .services import app_settings
from .services import approvals
from .services import events as ev
from .services import makeup as mk
from .services import postponements
from .services import makeup_placement as placement
from .services import makeup_requests as mr_svc
from .services.groups import build_participants
from .services.history import record
from .services.school_calendar import SchoolDays, rebuild_school_days
from .services.util import with_check_digit

DEFAULT_PASSWORD = "demo1234"
PASSWORD = os.environ.get("SEED_PASSWORD", DEFAULT_PASSWORD)

FIRST = ["אסתי", "חיה", "רבקי", "מלכי", "שירה", "נחמה", "יעל", "טובי", "בתיה", "אילה", "הדסה", "מיכל", "רחלי",
         "שולמית", "פייגי", "צירי", "גיטי", "חני", "דבורי", "נעמי", "אביגיל", "תמר", "שפרה", "ברכי", "יהודית",
         "רות", "אסנת", "מרים", "לאה", "שרי", "פנינה", "הודיה", "אפרת", "יוכבד", "זהבה", "נאוה", "דינה", "עדינה",
         "חוה", "ציפי"]
LAST = ["כהן", "לוי", "פרידמן", "גולדברג", "רוזנברג", "שפירא", "וייס", "קליין", "הורוביץ", "ברגר", "פרלמן",
        "אדלר", "גרוס", "שטרן", "זילברמן", "ליכטנשטיין", "פישר", "מילר", "ויזל", "בלום"]


# שמות ישנים של טבלאות ששמן שונה במיגרציות. במסד שנבנה לפני השינוי הן נשארות עם מפתחות זרים
# לטבלאות הנוכחיות, ו-drop_all (שמכיר רק את השמות החדשים) נכשל עליהן. לכן מוחקים אותן קודם (החלטה 1290).
LEGACY_TABLES = (
    "approval_decisions", "availability",                   # e4a1b2c3d154 (החלטה 501)
    "history",                                              # 9d4c7a20b006 -> audit_log
    "attendance_results",                                   # a1e5c0d14144 -> exam_results
    "debts", "makeup_slots", "slot_events", "slot_subjects",  # d2a8f022c1e5 -> makeup_*
    "calls", "call_items",                                  # d7a3f5c91b24 -> voice_calls
)


# שיוך מזכירות בדמו (U5, #412): המרכזות של שרה. פסי בלי מזכירה
SARA_COORDINATORS = ("miriam", "chana", "esther", "dvora", "bracha")


def rebuild_tables(eng=engine):
    """מוחקת את כל הטבלאות (גם בשמות ישנים) ובונה אותן מחדש לפי המודלים. רק במסד דמו או בדיקות."""
    with eng.begin() as c:
        c.execute(text(f"DROP TABLE IF EXISTS {', '.join(LEGACY_TABLES)} CASCADE"))
    Base.metadata.drop_all(eng)
    with eng.begin() as c:
        c.execute(text("DROP TABLE IF EXISTS alembic_version"))
    Base.metadata.create_all(eng)


def check_environment() -> None:
    """נקרא לפני כל נגיעה במסד. ייצור: אין נתוני דמו ואין reset (כמו כלי הדמו, החלטה 1026).
    staging (פתוחה באינטרנט): הסיסמה של משתמשות הדמו, כולל תפקיד-על, לא יכולה להיות הסיסמה הידועה מהמאגר."""
    if settings.app_env == "production":
        raise SystemExit("נתוני דמו לא נטענים בסביבת ייצור (APP_ENV=production). המסד לא השתנה")
    if settings.is_deployed:
        min_len = int(app_settings.REGISTRY["auth.password_min_length"].default)
        if PASSWORD == DEFAULT_PASSWORD or len(PASSWORD) < min_len:
            raise SystemExit(f"ב-{settings.app_env} חובה להגדיר SEED_PASSWORD (לא {DEFAULT_PASSWORD}, "
                             f"לפחות {min_len} תווים). המסד לא השתנה")


def reset():
    check_environment()
    rebuild_tables(engine)
    cfg_path = os.path.join(os.path.dirname(os.path.dirname(__file__)), "alembic.ini")
    from alembic import command
    from alembic.config import Config

    cfg = Config(cfg_path)
    cfg.set_main_option("script_location", os.path.join(os.path.dirname(cfg_path), "alembic"))
    command.stamp(cfg, "head")


def run(rich: bool = False):
    from .services import makeup_payment
    with makeup_payment.suspended():  # החלטה 1690: בנתוני הדמו ההשלמות כבר רשומות
        _run(rich)


def _run(rich: bool = False):
    check_environment()
    random.seed(7)
    db = SessionLocal()
    if db.query(User).count():
        print("המסד כבר מכיל נתונים – מדלגת. להרצה מחדש: python -m app.seed --reset")
        return
    # הגדרות מערכת עם ברירות המחדל (משימה 106). reset בונה את הטבלאות בלי מיגרציות, ולכן ממלאים כאן
    app_settings.ensure_defaults(db)
    T = today()
    sd = SchoolDays(db)

    def sday(n: int) -> date:
        """n ימי לימודים מהיום (שלילי – אחורה)."""
        return sd.add(T, n) if n else sd.next_school_day(T)

    # ---------- לוח המוסד ----------
    hol = [(date(2026, 12, 5), date(2026, 12, 11), DayType.vacation, "חופשת חנוכה"),
           (date(2027, 3, 23), date(2027, 3, 23), DayType.holiday, "פורים"),
           (date(2027, 4, 14), date(2027, 4, 29), DayType.vacation, "חופשת פסח")]
    d_off = T + timedelta(days=9)
    while d_off.weekday() == 5:
        d_off += timedelta(days=1)
    hol.append((d_off, d_off, DayType.vacation, "יום עיון למורות – אין לימודים"))
    for a, b, t, name in hol:
        cur = a
        while cur <= b:
            if not db.query(InstitutionDay).filter_by(date=cur).first():
                db.add(InstitutionDay(date=cur, type=t, name=name))
            cur += timedelta(days=1)
    db.flush()
    rebuild_school_days(db)
    sd = SchoolDays(db)

    # ---------- כיתות, התמחויות, מקצועות ----------
    classes = [HomeClass(name=n) for n in ("שנה א' – כיתה 1", "שנה א' – כיתה 2", "שנה ב' – כיתה 1", "שנה ב' – כיתה 2")]
    specs = [Specialization(name=n, color=c) for n, c in (
        ("חינוך מיוחד", "#2f7d6d"), ("מחשבים", "#3a5ba0"), ("גרפיקה", "#b5527a"), ("הוראת אנגלית", "#c47f17"),
        ("גננות", "#6b8e23"))]
    db.add_all(classes + specs)
    db.flush()
    S = {s.name: s for s in specs}

    pw_hash = hash_password(PASSWORD)  # Argon2 איטי בכוונה: גיבוב אחד לכל משתמשות הדמו

    def user(username, name, roles, perms=(), phone=None, specs_=()):
        u = User(username=username, full_name=name, password_hash=pw_hash, roles=list(roles),
                 perms=list(perms), phone=phone, email=f"{username}@example.org")
        u.specializations = list(specs_)
        db.add(u)
        db.flush()
        return u

    rivka = user("rivka", "רבקה אלון", [Role.super_role.value, Role.secretary.value], phone="052-7000001")
    leah = user("leah", "לאה ברנד", [Role.super_role.value], phone="052-7000002")
    sara = user("sara", "שרה גבאי", [Role.secretary.value], phone="052-7000003")
    miriam = user("miriam", "מרים דהן", [Role.coordinator.value], phone="052-7100001", specs_=[S["חינוך מיוחד"]])
    chana = user("chana", "חנה וולף", [Role.coordinator.value], phone="052-7100002", specs_=[S["מחשבים"], S["גרפיקה"]])
    esther = user("esther", "אסתר זך", [Role.coordinator.value, Role.secretary.value], phone="052-7100003",
                  specs_=[S["הוראת אנגלית"]])
    dvora = user("dvora", "דבורה חזן", [Role.coordinator.value], phone="052-7100004", specs_=[S["גננות"]])
    bracha = user("bracha", "ברכה שרייבר", [Role.coordinator.value], [Perm.kodesh.value], phone="052-7200001")
    pessi = user("pessi", "פסי קינסטלכר", [Role.coordinator.value], [Perm.kodesh.value], phone="052-7200002")
    # שיוך מזכירות למרכזות (U5, #412): שרה פועלת בשם כל המרכזות חוץ מפסי, ופסי בלי מזכירה – עובדת לבד.
    # רבקה (תפקיד-על) פועלת בשם כולן גם בלי שיוך (החלטה 1563)
    by_name = {u.username: u for u in (miriam, chana, esther, dvora, bracha, pessi)}
    db.add_all([SecretaryCoordinator(secretary_id=sara.id, coordinator_id=by_name[c].id) for c in SARA_COORDINATORS])
    db.flush()

    subjects = {}
    for name, spec, coord, kod in [
        ("דידקטיקה בחינוך המיוחד", "חינוך מיוחד", miriam, False), ("לקויות למידה", "חינוך מיוחד", miriam, False),
        ("תכנות", "מחשבים", chana, False), ("מבני נתונים", "מחשבים", chana, False),
        ("עיצוב גרפי", "גרפיקה", chana, False), ("טיפוגרפיה", "גרפיקה", chana, False),
        ("דקדוק אנגלי", "הוראת אנגלית", esther, False), ("ספרות אנגלית", "הוראת אנגלית", esther, False),
        ("התפתחות הילד", "גננות", dvora, False), ("דרכי הוראה בגן", "גננות", dvora, False),
        ("תנ\"ך", None, bracha, True), ("הלכה", None, bracha, True), ("השקפה", None, pessi, True),
    ]:
        s = Subject(name=name, specialization_id=S[spec].id if spec else None, coordinator_id=coord.id, is_kodesh=kod)
        db.add(s)
        subjects[name] = s
    db.flush()

    # ---------- תלמידות ----------
    students = []
    spec_list = list(specs)
    year_end = (T.year + 1) if T.month >= 9 else T.year
    for c in classes:  # שנת הסיום של הכיתה, כמו של התלמידות בה (U11, #452)
        c.graduation_year = year_end if c.name.startswith("שנה ב") else year_end + 1
    for i in range(40):
        st = Student(first_name=FIRST[i], last_name=LAST[i % len(LAST)],
                     national_id=with_check_digit(str(30000000 + i * 7919)),
                     phone=f"054-8{i:06d}", email=f"student{i + 1}@example.org", home_class_id=classes[i % 4].id,
                     graduation_year=year_end if classes[i % 4].name.startswith("שנה ב") else year_end + 1)
        # כל תלמידה בהתמחות אחת או שתיים. חלק משותף לחינוך מיוחד ולמחשבים, כדי שיהיו התנגשויות.
        sp = [spec_list[i % 5]]
        if i % 3 == 0:
            sp.append(S["מחשבים"] if spec_list[i % 5].name != "מחשבים" else S["חינוך מיוחד"])
        st.specializations = sp
        db.add(st)
        students.append(st)
    db.flush()
    talmida = students[0]  # אסתי כהן: כיתה 1, חינוך מיוחד + מחשבים
    # משתמשת לכל תלמידה (talmida = הראשונה, ו-student2..student40)
    for i, st in enumerate(students):
        db.add(User(username="talmida" if i == 0 else f"student{i + 1}", full_name=st.full_name,
                    password_hash=pw_hash, roles=[Role.student.value], student_id=st.id))
    db.flush()

    def mkevent(owner, type_, title, subject, gt, gid, d, tm="09:00", status=EventStatus.published, typed_by=None,
                **kw):
        e = Event(type=type_, title=title, subject_id=subject.id if subject else None, group_type=gt, group_id=gid,
                  date=d, time=time.fromisoformat(tm), owner_id=owner.id, typed_by_id=(typed_by or owner).id,
                  status=status, fixed=kw.pop("fixed", type_ == EventType.external_exam),
                  postponable=kw.pop("postponable", type_ in (EventType.internal_exam, EventType.submission, EventType.project)),
                  blocked_before=kw.pop("blocked_before", 1 if type_ in ev.EXAM_TYPES else 0),
                  max_postpone_days=kw.pop("max_postpone_days", 10 if type_ == EventType.internal_exam else None),
                  allow_advance=kw.pop("allow_advance", False), **kw)
        db.add(e)
        db.flush()
        build_participants(db, e)
        db.flush()
        record(db, "event", e.id, "יצירה", actor=owner, typed_by=typed_by)
        return e

    SP, HC, INST = GroupType.specialization, GroupType.home_class, GroupType.institution
    sub = subjects
    # ---------- אירועים בעבר ----------
    past1 = mkevent(miriam, EventType.internal_exam, "דידקטיקה בחינוך המיוחד – מבחן אמצע", sub["דידקטיקה בחינוך המיוחד"],
                    SP, S["חינוך מיוחד"].id, sday(-25), teacher_name="הגב' פרץ", duration_minutes=90)
    past2 = mkevent(chana, EventType.internal_exam, "תכנות – בוחן מסכם", sub["תכנות"], SP, S["מחשבים"].id, sday(-18),
                    teacher_name="הגב' רוט")
    past3 = mkevent(miriam, EventType.internal_exam, "לקויות למידה", sub["לקויות למידה"], SP, S["חינוך מיוחד"].id,
                    sday(-4), teacher_name="הגב' שחר")
    past4 = mkevent(bracha, EventType.internal_exam, "תנ\"ך – ספר שמואל", sub["תנ\"ך"], HC, classes[0].id, sday(-12))
    past5 = mkevent(esther, EventType.internal_exam, "דקדוק אנגלי", sub["דקדוק אנגלי"], SP, S["הוראת אנגלית"].id, sday(-6))

    # נוכחות ותוצאות (U1, שני שלבים): past1, past2 ו-past4 – נוכחות ורשימת מי שלא עברה (נוצרות חובות);
    # past3 – רק נוכחות (ממתינה לרשימת מי שלא עברה); past5 – בלי נוכחות
    def fill(e, absent_every=5, fail_every=7, absent_also=()):
        failed = set()
        who = miriam if e.owner_id == miriam.id else e.owner
        for j, sid in enumerate(sorted(ev.participant_ids(e))):
            absent = j % absent_every == 1 or sid in absent_also
            ae.set_attendance(db, e, sid, AttStatus.absent if absent else AttStatus.present, who, "import")
            if not absent and j % fail_every == 3:
                failed.add(sid)
        ae.mark_list_pending(db, e)
        return failed

    for e in (past1, past2, past4):
        # התלמידה הראשית נעדרה ב-past1
        failed = fill(e, absent_also=(talmida.id,) if e.id == past1.id else ())
        ae.enter_failed(db, e, failed, e.owner)
    fill(past3, 4, 6)
    past3.list_pending_since = sday(-2)
    db.flush()

    # ---------- אירועים קרובים ----------
    up = {}
    up["exam_ms"] = mkevent(miriam, EventType.internal_exam, "לקויות למידה – מבחן סוף נושא", sub["לקויות למידה"], SP,
                            S["חינוך מיוחד"].id, sday(5), teacher_name="הגב' שחר", duration_minutes=120,
                            description="חומר: פרקים 4–7 בחוברת", blocked_before=2)
    up["exam_cs"] = mkevent(chana, EventType.internal_exam, "מבני נתונים", sub["מבני נתונים"], SP, S["מחשבים"].id, sday(9),
                            teacher_name="הגב' רוט", duration_minutes=90)
    up["ext"] = mkevent(esther, EventType.external_exam, "בחינת משרד החינוך – אנגלית", sub["ספרות אנגלית"], SP,
                        S["הוראת אנגלית"].id, sday(12))
    up["proj"] = mkevent(chana, EventType.project, "פרויקט עיצוב לוגו", sub["עיצוב גרפי"], SP, S["גרפיקה"].id, sday(8),
                         prep_start=sday(-10), description="הגשה מודפסת + קובץ")
    up["sub"] = mkevent(dvora, EventType.submission, "הגשת תיק עבודות – גננות", sub["דרכי הוראה בגן"], SP, S["גננות"].id, sday(3))
    up["trip"] = mkevent(bracha, EventType.trip, "טיול שנתי – כל המוסד", None, INST, None, sday(15), tm="07:30")
    up["kodesh"] = mkevent(pessi, EventType.internal_exam, "השקפה – מבחן מחצית", sub["השקפה"], HC, classes[0].id, sday(7))
    up["act"] = mkevent(miriam, EventType.activity, "סדנת הדרכה מעשית", None, SP, S["חינוך מיוחד"].id, sday(5), tm="13:00")
    up["ms2"] = mkevent(miriam, EventType.internal_exam, "דידקטיקה – מבחן מסכם", sub["דידקטיקה בחינוך המיוחד"], SP,
                        S["חינוך מיוחד"].id, sday(14), duration_minutes=90, blocked_before=1, allow_advance=True)
    up["cs_far"] = mkevent(chana, EventType.internal_exam, "תכנות – מבחן מחצית", sub["תכנות"], SP, S["מחשבים"].id, sday(18))
    up["imported"] = mkevent(dvora, EventType.internal_exam, "התפתחות הילד", sub["התפתחות הילד"], SP, S["גננות"].id, sday(11),
                             source=EventSource.import_, typed_by=sara)
    # אירוע שהמזכירה יצרה בשם מרכזת
    up["onbehalf"] = mkevent(esther, EventType.submission, "הגשת עבודה – ספרות", sub["ספרות אנגלית"], SP,
                             S["הוראת אנגלית"].id, sday(6), typed_by=sara)
    # טיוטה ("מועד לא סופי") של מרים
    up["draft"] = mkevent(miriam, EventType.internal_exam, "לקויות למידה – בוחן חוזר", sub["לקויות למידה"], SP,
                          S["חינוך מיוחד"].id, sday(9), status=EventStatus.draft)
    db.flush()
    # כל האירועים המפורסמים "נראו" חוץ מהחדשים, כדי שתגית "חדש" תופיע רק עליהם
    for e in db.query(Event).all():
        for p in e.participants:
            if e.id not in (up["exam_cs"].id, up["kodesh"].id):
                p.seen_at = datetime.now()

    # ---------- בקשת אישור: חנה רוצה מבחן ביום של המבחן של מרים ----------
    clash_ev = mkevent(chana, EventType.internal_exam, "עיצוב גרפי – מבחן עיוני", sub["עיצוב גרפי"], SP, S["מחשבים"].id,
                       up["exam_ms"].date, status=EventStatus.pending_approval, teacher_name="הגב' אורן")
    findings = ev.check_event(db, clash_ev)
    approvals.create_approval_request(db, event=clash_ev, kind=ev.RequestKind.create, findings=findings, requester=chana,
                                      urgent=False)

    # ---------- התראות לתלמידות על המבחנים החדשים ----------
    from .services.notify import notify
    for e in (up["exam_cs"], up["kodesh"]):
        for s in ev.students_of(db, ev.participant_ids(e)):
            notify(db, s, "event_new", f"{ev.EVENT_TYPE_LABEL[e.type.value]} חדש: {e.title}",
                   body=f"{ev.fmt_date(e.date)} בשעה {ev.fmt_time(e.time)}", link=ev.student_event_link(e))

    # ---------- בקשת דחייה ממתינה ----------
    pp_sid = sorted(sid for sid in ev.participant_ids(up["exam_ms"]) if sid != talmida.id)[0]
    pp_st = db.get(Student, pp_sid)
    postponements.submit(db, up["exam_ms"], pp_st, "מחלה", None, db.query(User).filter_by(student_id=pp_sid).one(),
                       details={"from": today().isoformat()}, note="לא הרגשתי טוב כמה ימים")

    # ---------- מועדי השלמה ----------
    slot_past = MakeupSlot(date=sday(-2), time=time(14, 0), created_by_id=sara.id)
    slot_past.subjects = [sub["תכנות"], sub["תנ\"ך"]]
    slot1 = MakeupSlot(date=sday(6), time=time(14, 30), created_by_id=sara.id)
    slot1.subjects = [sub["דידקטיקה בחינוך המיוחד"], sub["תכנות"], sub["תנ\"ך"]]
    slot2 = MakeupSlot(date=sday(13), time=time(15, 0), created_by_id=sara.id)
    slot2.subjects = [sub["דידקטיקה בחינוך המיוחד"], sub["תכנות"], sub["לקויות למידה"], sub["תנ\"ך"]]
    db.add_all([slot_past, slot1, slot2])
    db.flush()
    mk.set_session_status(db, slot_past, mk.SlotStatus.held, None)  # המועד עבר – ממתין לתוצאות

    # "לא עברה" כבר קיבלה בקשה אוטומטית (M4: שיבוץ ליום הבא בתור, וכאן עוד לא היה יום). כאן רק "נעדרה"
    debts = [d for d in db.query(Debt).order_by(Debt.id).all() if mk.active_request(d) is None]
    # חלק מהחובות: בקשות בשלבים שונים
    by_event = {}
    for d in debts:
        by_event.setdefault(d.event_id, []).append(d)
    cs_debts = by_event.get(past2.id, [])
    ms_debts = [d for d in by_event.get(past1.id, []) if d.student_id != talmida.id]
    kd_debts = by_event.get(past4.id, [])
    # בקשות השלמה (יום וסיבה) שממתינות לאישור של מרים – מוצגות לתלמידה באפור
    for d in ms_debts[:1]:
        slot = next((s for s in (slot1, slot2) if placement.slot_matches(s, d)), None)
        if slot is not None:
            placement.request_makeup(db, d, slot, "שמחה משפחתית", None,
                                     db.query(User).filter_by(student_id=d.student_id).one(),
                                     details={"simcha_type": "wedding", "date": sday(5).isoformat(), "kinship": 2},
                                     note="החתונה בעיר אחרת")
    # משובצות במועד שעבר (ממתין לתוצאות)
    for d in cs_debts[:2]:
        r = placement.request_makeup(db, d, slot1, "מחלה", None, sara)  # יום וסיבה (R4, החלטה 1410)
        if r.status == MRStatus.awaiting_eligibility:
            mr_svc.decide_eligibility(db, [r], chana, True, None)
        r.slot_id = slot_past.id
        if r.status != MRStatus.placed:
            mk.set_mr_status(db, r, MRStatus.placed, sara)
    # ממתינות לאישור המרכזת עם יום קרוב
    for d in cs_debts[2:3] + kd_debts[:1]:
        placement.request_makeup(db, d, slot1, "שמחה משפחתית", None, sara)
    # משובצת במועד קרוב + צינתוק
    for d in kd_debts[1:2]:
        r = placement.request_makeup(db, d, slot2, "מחלה", None, sara)
        mr_svc.decide_eligibility(db, [r], bracha, True, None)
    # חובות ותיקות (לדוח): מזיזים אחורה את תאריך היצירה של חלק
    for d in cs_debts[3:]:
        d.created_at = datetime.now() - timedelta(days=120)

    # ---------- טופס השלמה לאחד המבחנים ----------
    # (ללא קובץ אמיתי – המזכירה יכולה להעלות בדמו)

    # ---------- בוגרת ----------
    grad = students[38]
    grad.status = StudentStatus.graduate
    grad.grad_status = GradStatus.no_cert
    grad.grad_since = T - timedelta(days=200)
    gd = Debt(student_id=grad.id, event_id=past4.id, reason=mk.DebtReason.absent, subject_id=sub["תנ\"ך"].id,
              status=mk.DebtStatus.open, created_at=datetime.now() - timedelta(days=210))
    db.add(gd)

    # ---------- שורת ייבוא לטיפול ----------
    job = ImportJob(kind="quiz", filename="בחנים-תכנות.xlsx", file_hash="seed", user_id=chana.id,
                    status=ImportStatus.committed, committed_at=datetime.now() - timedelta(days=8),
                    counts={"total": 3, "valid": 2, "unmatched": 1, "duplicate": 0, "error": 0, "saved": 2, "queued": 1})
    db.add(job)
    db.flush()
    db.add(ImportRow(import_id=job.id, row_no=8, status="unmatched", error="ת\"ז לא קיימת במערכת",
                     raw={"ת\"ז": "999999999", "פריט": "בוחן 3", "תאריך": sday(-8).isoformat(),
                          "מקצוע": "תכנות"}))
    for j, st in enumerate([s for s in students if S["מחשבים"] in s.specializations][:6]):
        if j % 3 == 0:  # בבוחן נרשמת רק מי שלא עברה (R1)
            db.add(QuizRecord(kind="quiz", item_name="בוחן 3", date=sday(-8), subject_id=sub["תכנות"].id,
                              student_id=st.id, present=True, result="fail", import_id=job.id))
        db.add(QuizRecord(kind="viewing", item_name="צפייה בשיעור לדוגמה", date=sday(-7), subject_id=sub["לקויות למידה"].id,
                          student_id=st.id, present=j % 2 == 0))

    db.commit()
    if rich:  # --demo-rich: מוסד גדול ועסוק, ראו seed_rich.py ו-docs/demo-data.md
        from . import seed_rich
        counts = seed_rich.populate(db, pw_hash)
        print("נתוני הדמו העשירים נוצרו:", ", ".join(f"{k}={v}" for k, v in counts.items()))
    print("נוצרו נתוני דמו.", "הסיסמה: כפי שהוגדרה ב-SEED_PASSWORD" if "SEED_PASSWORD" in os.environ
          else f"סיסמה: {DEFAULT_PASSWORD}")


def _fake_today_from_env() -> None:
    """SEED_TODAY=2026-12-21: מקבעת את התאריך של ההרצה (בדיקות ושחזור של אותו מוסד). בלי המשתנה – התאריך האמיתי."""
    raw = os.environ.get("SEED_TODAY")
    if raw:
        from .clock import set_fake_now
        set_fake_now(datetime.combine(date.fromisoformat(raw), time(10, 0)))


if __name__ == "__main__":
    _fake_today_from_env()
    if "--reset" in sys.argv:
        reset()
    run(rich="--demo-rich" in sys.argv)
