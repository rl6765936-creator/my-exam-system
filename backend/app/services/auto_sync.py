"""סנכרון אוטומטי של האירועים (E7 #156, משימות 078–079; מודול events/listeners).

- 078: מאזין ל-`GroupMembershipChanged` (טכנולוגי §2.3). תלמידה שהצטרפה לקבוצה נכנסת לאירועים העתידיים
  שלה, חוץ ממה שהוצאה ממנו ידנית (עסקי §5.1.4). עזיבה מוציאה מהאירועים העתידיים ומשאירה את ההיסטוריה
  (UML F8). ההתנגשויות של התלמידה נבדקות מחדש במנוע, והמרכזות מקבלות הודעה בסיכום היומי (עסקי §8.1, §11).
- 079: מאזין ל-`InstitutionCalendarChanged`. מבחן פנימי שפורסם ונפל על חג או חופשה חדשים **זז אוטומטית**
  ליום הלימודים הקרוב אחריו שאין בו התנגשות, והמרכזת מקבלת מייל (עדכון 19.12, הצעת אפיון 18.12 §6.1,
  החלטות 550–554). שאר האירועים מסומנים לטיפול (והסימון יורד כשהיום חוזר להיות יום לימודים). הבדיקה מחדש של ההתנגשויות רצה במשימת הרקע `calendar.recompute`
  (טכנולוגי §6) – רק על האירועים שהשינוי יכול להשפיע עליהם – והמרכזות שנוצרה אצלן התנגשות מקבלות הודעה
  במערכת ובסיכום (עסקי §8.3, §11). החלטות 540–549.
"""
from __future__ import annotations

from collections.abc import Iterable
from datetime import date, timedelta

from sqlalchemy.orm import Session, selectinload

from ..clock import today
from ..models import (
    EXAM_TYPES, AttendanceResult, Clash, Event, EventParticipant, EventStatus, EventType, GroupType, ParticipantOrigin,
    Specialization, Student, StudentStatus, User,
)
from . import bus
from . import app_settings
from . import clash as engine
from .groups import participant_ids
from .history import record
from .notify import notify
from .school_calendar import SATURDAY, SchoolDays
from .util import fmt_date, plural_he

# אירועים שהרשימה שלהם מתעדכנת לבד: כל מה שעוד יכול להתקיים (טיוטה כוללת – היא של המרכזת עצמה)
SYNCED = (EventStatus.published, EventStatus.pending_approval, EventStatus.draft)
# הסימון שהמאזין מציב, כדי לדעת להוריד רק אותו
HOLIDAY_MARK = "האירוע נופל על "
# מה זז לבד כשנוסף חג: רק מבחן פנימי שפורסם (החלטה 550). מבחן חיצוני – התאריך של הגוף החיצוני
AUTO_MOVE_TYPES = {EventType.internal_exam}


# ====================== 078: שינוי שיוך ======================

def future_events(db: Session, gt: GroupType | str, gid: int | None):
    """האירועים העתידיים (מהיום והלאה) של קבוצה, שהרשימה שלהם מתעדכנת לבד."""
    return db.query(Event).filter(Event.group_type == GroupType(gt), Event.group_id == gid, Event.date >= today(),
                                  Event.status.in_(SYNCED))


def _groups(home_class: int | None, specs: Iterable[int]) -> set[tuple[str, int]]:
    out = {(GroupType.home_class.value, home_class)} if home_class else set()
    return out | {(GroupType.specialization.value, s) for s in specs}


def plan_membership(db: Session, student: Student, joined: Iterable[tuple[str, int]],
                    left: Iterable[tuple[str, int]]) -> tuple[list[Event], list[EventParticipant]]:
    """מה ישתנה: (אירועים שהתלמידה תיכנס אליהם, שורות משתתפות שיימחקו). לא כותבת כלום.

    הצטרפות: כל אירוע עתידי של הקבוצה שאין בו שורה שלה (שורה קיימת – כולל הוצאה ידנית – נשארת כמו שהיא),
    ובנוסף אירועים עתידיים של "כל המוסד" (החלטה 541). עזיבה: רק שורות שנכנסו מהקבוצה, בלי הוצאה ידנית
    (סימון שלא תחזור) ובלי מי שנוספה ידנית (החלטה 542). אירוע של היום שכבר הוזנה בו נוכחות לתלמידה כבר
    התקיים מבחינתה, ולכן השורה נשארת (FIX62, החלטה 1325).
    """
    joined, left = list(joined), list(left)
    add: list[Event] = []
    if joined and student.status == StudentStatus.active:
        groups = joined + [(GroupType.institution.value, None)]  # type: ignore[list-item]
        seen: set[int] = set()
        for gt, gid in groups:
            for e in future_events(db, gt, gid).options(selectinload(Event.participants)).order_by(Event.date, Event.id):
                if e.id in seen or any(p.student_id == student.id for p in e.participants):
                    continue
                seen.add(e.id)
                add.append(e)
    remove: list[EventParticipant] = []
    attended = {eid for (eid,) in db.query(AttendanceResult.event_id).join(Event, Event.id == AttendanceResult.event_id)
                .filter(AttendanceResult.student_id == student.id, Event.date == today())} if left else set()
    for gt, gid in left:
        for e in future_events(db, gt, gid).options(selectinload(Event.participants)):
            if e.id in attended:
                continue
            remove += [p for p in e.participants if p.student_id == student.id
                       and p.origin == ParticipantOrigin.group and not p.manually_excluded]
    return add, remove


def membership_impact(db: Session, student: Student, new_home_class: int | None, new_specs: set[int]) -> dict:
    """הצגת השפעה לפני שמירת שיוך (אפיון הרשאות 4.4) – אותו חישוב כמו המאזין."""
    old = _groups(student.home_class_id, (s.id for s in student.specializations))
    new = _groups(new_home_class, new_specs)
    add, remove = plan_membership(db, student, new - old, old - new)
    return {"events_added": len(add), "events_removed": len({p.event_id for p in remove}),
            "clashes": _preview_join_clashes(db, student, add, remove)}


def _preview_join_clashes(db: Session, student: Student, add: list[Event],
                          remove: list[EventParticipant]) -> list[dict]:
    """ההתנגשויות שהשמירה תיצור, בלי לכתוב כלום (FIX60, החלטה 1301).

    השינוי בשיוך מוחל בתוך savepoint שמבוטל בסוף, כדי שהמנוע יראה בדיוק את מה שהמאזין יראה אחרי השמירה:
    התלמידה כבר באירועים שנוספו ולא באלה שהיא עוזבת.
    """
    if not add:
        return []
    sp = db.begin_nested()
    try:
        for e in add:
            db.add(EventParticipant(event_id=e.id, student_id=student.id, origin=ParticipantOrigin.group))
        for p in remove:
            db.delete(p)
        db.flush()
        found = find_join_clashes(db, student, add)
        out = [{"event_id": e.id, "event": e.title, "existing_event_id": f.event_id, "existing_event": f.title,
                "date": e.date.isoformat(), "subkind": f.subkind} for e, f in found]
    finally:
        sp.rollback()
    return out


@bus.subscribe(bus.GroupMembershipChanged)
def on_membership_changed(db: Session, ev: bus.GroupMembershipChanged) -> None:
    student = ev.student
    added, removed = plan_membership(db, student, ev.joined, ev.left)
    for e in added:
        e.participants.append(EventParticipant(student_id=student.id, origin=ParticipantOrigin.group))
        record(db, "event", e.id, "תלמידה נוספה לרשימה (הצטרפה לקבוצה)", actor=ev.actor,
               new={"student_id": student.id, "student": student.full_name})
    why = "עברה לבוגרת" if ev.graduated else "עזבה את הקבוצה"
    for p in removed:
        record(db, "event", p.event_id, f"תלמידה יצאה מהרשימה ({why})", actor=ev.actor,
               old={"student_id": student.id, "student": student.full_name})
        db.delete(p)
    db.flush()
    if removed:
        _after_leaving(db, student, {p.event_id for p in removed}, ev.actor,
                       "עברת לסטטוס בוגרת" if ev.graduated else "עזבת את הקבוצה")
    if not added:
        return
    _join_clashes(db, student, added)
    by_owner: dict[int, list[Event]] = {}
    for e in added:
        by_owner.setdefault(e.owner_id, []).append(e)
    for owner_id, evs in by_owner.items():
        notify(db, db.get(User, owner_id), "student_joined", f"{student.full_name} נוספה "
               + ("לאירוע אחד שלך" if len(evs) == 1 else f"ל-{len(evs)} אירועים שלך"),
               body=", ".join(e.title for e in evs[:5]) + (" ועוד" if len(evs) > 5 else ""),
               link=f"/events/{evs[0].id}", channels=("digest",))
    # עסקי §11: "תלמידה צורפה להתמחות באמצע השנה" – לתלמידה, התראה אחת (החלטה 543)
    names = [sp.name for gt, gid in ev.joined if gt == GroupType.specialization.value
             and (sp := db.get(Specialization, gid)) is not None]
    # רק אירועים של ההתמחויות שצורפה אליהן עכשיו: אירוע של כיתת האם או של כל המוסד לא נספר, ובלי אירוע
    # כזה לא נשלחת הודעה (FIX62, החלטה 1326)
    joined_specs = {(gt, gid) for gt, gid in ev.joined if gt == GroupType.specialization.value}
    pub = [e for e in added if e.status == EventStatus.published
           and (e.group_type.value, e.group_id) in joined_specs]
    if names and pub:
        notify(db, student, "joined_group", f"צורפת להתמחות {', '.join(names)}",
               body=("אירוע אחד נוסף ללוח שלך" if len(pub) == 1 else f"{len(pub)} אירועים נוספו ללוח שלך"), link="/me")


def _after_leaving(db: Session, student: Student, event_ids: set[int], actor: User | None,
                   what: str = "עזבת את הקבוצה") -> None:
    """מה שנשאר פתוח על התלמידה באירועים שיצאה מהם (FIX62):
    - בקשת דחייה ממתינה מתבטלת (וחובה בעילה "דחייה מאושרת" לפי ההגדרה), כמו בהוצאה ידנית מהרשימה
      (`drop_student_requests`), כדי שהמרכזת לא תאשר בקשה של מי שכבר לא נבחנת (החלטה 1320).
    - התנגשות "אחרי צירוף תלמידה" שנוצרה רק בגללה מסומנת פתורה: התלמידה כבר לא באירוע (החלטה 1321)."""
    from .published_changes import drop_student_requests  # ייבוא מאוחר, כמו בשאר המאזינים

    for e in db.query(Event).filter(Event.id.in_(event_ids)).order_by(Event.id):
        drop_student_requests(db, e, actor, what, {student.id})
    clashes = db.query(Clash).filter(Clash.source == "join", Clash.resolved.is_(False),
                                     Clash.event_id.in_(event_ids) | Clash.existing_event_id.in_(event_ids)).all()
    for c in clashes:
        if c.student_ids == [student.id]:
            c.resolved = True
            record(db, "event", c.event_id, "התנגשות אחרי צירוף תלמידה – נסגרה (התלמידה עזבה את הקבוצה)",
                   actor=actor, old={"student_id": student.id, "student": student.full_name})


def _join_clashes(db: Session, student: Student, added: list[Event]) -> None:
    """בדיקת התנגשויות לתלמידה שנכנסה (עסקי §8.1 "רצה... בשינוי שיוך"), והודעה לבעלות ולמאשרות בסיכום."""
    for e, f in find_join_clashes(db, student, added):
        assert f.event_id is not None  # find_join_clashes מסננת ממצאים בלי אירוע
        db.add(Clash(event_id=e.id, existing_event_id=f.event_id, kind=engine.CLASH, subkind=f.subkind,
                     student_ids=[student.id], source="join"))
        lo, hi = sorted((e.id, f.event_id))
        for uid in {e.owner_id, f.approver_id}:
            notify(db, db.get(User, uid), "join_clash", f"התנגשות אחרי צירוף תלמידה: {student.full_name}",
                   body=f"{e.title} ({fmt_date(e.date)}) מול {f.title} ({fmt_date(f.date)}) · "
                        f"{engine.SUBKIND_LABEL[f.subkind]}",
                   link=f"/events/{e.id}", channels=("digest",), group_key=f"join-clash-{student.id}-{lo}-{hi}")


def find_join_clashes(db: Session, student: Student, added: list[Event]) -> list[tuple[Event, engine.Finding]]:
    """ההתנגשויות החדשות של תלמידה שנכנסה לאירועים: (האירוע שנוסף, הממצא). לא כותבת כלום.

    זוג שני האירועים בו נכנסו עכשיו מאותה קבוצה כבר התנגש לכל הקבוצה (ואושר כשנקבע) – לא חדש (החלטה 544).
    משותפת למאזין ולתצוגת ההשפעה (FIX60), כדי שהמזכירה תראה מראש בדיוק מה שייווצר.
    """
    out: list[tuple[Event, engine.Finding]] = []
    by_id = {e.id: e for e in added}
    seen: set[frozenset[int]] = set()
    for e in added:
        if e.type not in EXAM_TYPES or e.status not in engine.ACTIVE:
            continue
        for f in engine.check(db, engine.ProposedEvent.from_event(e, student_ids={student.id})):
            if f.kind != engine.CLASH or f.event_id is None:
                continue
            pair = frozenset((e.id, f.event_id))
            other = by_id.get(f.event_id)
            if pair in seen or (other is not None and (other.group_type, other.group_id) == (e.group_type, e.group_id)):
                continue
            seen.add(pair)
            out.append((e, f))
    return out


# ====================== 079: שינוי בלוח המוסד ======================

@bus.subscribe(bus.InstitutionCalendarChanged)
def on_calendar_changed(db: Session, ev: bus.InstitutionCalendarChanged) -> None:
    """מיד, באותה טרנזקציה: סימון אירועים שנפלו על חג (והסרת סימון). הבדיקה מחדש – במשימת רקע."""
    from .events import NON_SCHOOL_DAY_TYPES_KEY
    from .jobs import enqueue

    off_now = {d: name for d, name in ev.added_off}
    freed = [d for d in ev.dates if d not in off_now]
    # לפי סדר התאריכים: כל הזזה נכתבת למסד לפני שבודקות את הבאה, כדי ששני מבחנים לא יזוזו לאותו יום (החלטה 552)
    # סוג שמותר ביום שאינו יום לימודים (החלטה 182) לא מסומן ולא זז (החלטה 1151)
    exempt = set(app_settings.get(NON_SCHOOL_DAY_TYPES_KEY, db))
    todo = sorted((e for e in _marked_candidates(db, list(off_now)) if e.type.value not in exempt),
                  key=lambda x: (x.date, x.id))
    # מבחנים שעוד יזוזו בהמשך הלולאה יושבים על יום שכבר אינו יום לימודים, ולכן לא חוסמים את ההזזה (החלטה 1150)
    # ייבוא הלוח מאקסל (auto_move=False) לא מזיז: המבחנים רק מסומנים לטיפול (U15, החלטה 1661)
    can_move = ev.actor is not None and ev.auto_move
    pending = {e.id for e in todo if _auto_movable(e)} if can_move else set()
    for e in todo:
        name = off_now[e.date]
        pending.discard(e.id)
        if _auto_movable(e) and can_move:
            assert ev.actor is not None
            new_date = next_free_day(db, e, also_exclude=pending)
            if new_date is not None:
                _auto_move(db, e, new_date, name, ev.actor)
                continue
        _mark(db, e, name, ev.actor, no_free_day=_auto_movable(e) and can_move)
    for e in _marked_candidates(db, freed):
        if e.needs_attention and e.needs_attention.startswith(HOLIDAY_MARK):
            e.needs_attention = None
    if ev.dates:
        enqueue(db, "calendar.recompute", dates=[d.isoformat() for d in ev.dates],
                was_off=[d.isoformat() for d in ev.was_off])


def _auto_movable(e: Event) -> bool:
    """מבחן פנימי שפורסם. טיוטה ובקשה ממתינה עוד לא נקבעו סופית, ולכן רק מסומנות (החלטה 550)."""
    return e.type in AUTO_MOVE_TYPES and e.status == EventStatus.published


def next_free_day(db: Session, e: Event, also_exclude: Iterable[int] = ()) -> date | None:
    """יום הלימודים הקרוב **אחרי** התאריך המקורי שאין בו התנגשות לתלמידות (כולל ימים חסומים), בחלון
    `alternatives.window_school_days`. חג הוא כוח עליון, ולכן "לא ניתן לדחייה" ומקסימום ימי הדחייה
    לא חוסמים את ההזזה (החלטה 551). יום "מקרה חריג" (שישי) מדלגים עליו: מבחן לא זז אליו בלי אישור מפורש
    (`clash.alternatives`, FIX69, החלטה 1392). None = אין יום פנוי בחלון.

    also_exclude – אירועים שלא נספרים בבדיקה: מבחנים שגם הם על החופשה החדשה ועוד יזוזו (החלטה 1150)."""
    window = app_settings.get("alternatives.window_school_days", db)
    found = engine.alternatives(db, target=e.date, student_ids=participant_ids(e), event_type=e.type,
                                blocked_before=e.blocked_before, blocked_after=e.blocked_after,
                                exclude_event_ids={e.id, *also_exclude}, allowed=lambda d: d > e.date,
                                count=2 * window + 1, window=window, time=e.time,
                                duration_minutes=e.duration_minutes)
    return min((date.fromisoformat(a["date"]) for a in found), default=None)


def _auto_move(db: Session, e: Event, new_date: date, name: str, actor: User) -> None:
    """הזזה דרך השירות הרגיל של שינוי תאריך: היסטוריה, הודעה לתלמידות ולמרכזות הסמוכות,
    ו-`EventDateChanged` לשאר המודולים (החלטה 552). ובנוסף מייל למרכזת."""
    from .events import apply_date_change

    old = e.date
    apply_date_change(db, e, new_date, f"{name} – {fmt_date(old)} אינו יום לימודים (הזזה אוטומטית)", actor,
                      tell_owner=False)
    if e.needs_attention and e.needs_attention.startswith(HOLIDAY_MARK):
        e.needs_attention = None
    notify(db, e.owner, "calendar_auto_moved", f"{e.title} הוזז אוטומטית בגלל {name}",
           body=f"מ-{fmt_date(old)} ל-{fmt_date(new_date)} – יום הלימודים הפנוי הקרוב. "
                "התלמידות קיבלו עדכון. אפשר לשנות את התאריך מדף האירוע",
           link=f"/events/{e.id}", channels=("in_app", "email"), group_key=f"calendar-moved-{e.id}")


def _mark(db: Session, e: Event, name: str, actor: User | None, *, no_free_day: bool) -> None:
    """סימון לטיפול והודעה לבעלת האירוע. מבחן שהיה אמור לזוז ולא נמצא לו יום – הודעה דחופה (החלטה 553)."""
    mark = f"{HOLIDAY_MARK}{name}"
    if e.needs_attention == mark:
        return
    e.needs_attention = mark
    record(db, "event", e.id, "סומן לטיפול: נופל על יום שאינו יום לימודים", actor=actor, new={"name": name})
    body = f"{fmt_date(e.date)} כבר אינו יום לימודים. יש לקבוע מועד אחר"
    if no_free_day:
        body = f"{fmt_date(e.date)} כבר אינו יום לימודים, ולא נמצא יום פנוי בלי התנגשות. יש לקבוע מועד אחר"
    elif e.type == EventType.external_exam:
        body += " בתיאום עם הגוף החיצוני"
    notify(db, e.owner, "calendar_holiday", f"{e.title} נופל על {name}", body=body, link=f"/events/{e.id}",
           channels=("in_app", "email") if no_free_day else ("in_app", "digest"), urgent=no_free_day,
           group_key=f"calendar-holiday-{e.id}")


def _marked_candidates(db: Session, days: list[date]) -> list[Event]:
    """אירועים עתידיים בימים האלה, שעוד יכולים להתקיים (כל הסוגים: אירוע לא חל ביום שאינו יום לימודים, §5.1)."""
    if not days:
        return []
    return db.query(Event).filter(Event.date.in_(days), Event.date >= today(), Event.status.in_(SYNCED)).all()


class _CalendarAsBefore(SchoolDays):
    """מחשבון ימי לימודים לפי קבוצת ימי חופש נתונה – הלוח כפי שהיה לפני השינוי. סופר יום-יום."""

    def __init__(self, off: set[date]):  # noqa: D107 – בלי db: לא נטען מהמסד
        self.off = {}
        self._off_dates = off
        self._dates = []
        self._ordinal = {}

    def is_school_day(self, d: date) -> bool:
        return d.weekday() != SATURDAY and d not in self._off_dates


def _affected(e: Event, changed: set[date], calendars: Iterable[SchoolDays]) -> bool:
    """שינוי ביום c משנה את מצב החסימה בין שני מבחנים רק אם c בין שניהם ובתוך החסימה של אחד מהם,
    לפי הלוח הישן או החדש. לכן נבדקים רק אירועים ש-c בתוך החסימה שלהם, או שחלים ביום c עצמו (החלטה 546)."""
    if e.date in changed:
        return True
    # FIX57 (#325): c בתוך החסימה כשמספר ימי הלימודים שבינו לבין האירוע קטן ממספר הימים החסומים. סופרים רק עד c,
    # ולא את כל החסימה, כדי שמספר ימים עצום לא יגלוש מתחום התאריכים
    day = timedelta(days=1)
    for sd in calendars:
        if any(c < e.date and sd.between(c + day, e.date) < e.blocked_before for c in changed):
            return True
        if any(c > e.date and sd.between(e.date + day, c) < e.blocked_after for c in changed):
            return True
    return False


def recompute(db: Session, dates: list[str], was_off: list[str]) -> dict:
    """גוף המשימה `calendar.recompute` אחרי שינוי בלוח: ההתנגשויות של האירועים המושפעים לפני ואחרי,
    וכל זוג שהתחיל להתנגש נרשם (`clashes`, source="calendar") ומודיע לבעלות שני האירועים. זוג שהפסיק להתנגש
    (למשל חג שנמחק כי הוזן בטעות) נסגר, והפריט יורד ממסך הבית (החלטה 1500). אידמפוטנטית."""
    changed = {date.fromisoformat(x) for x in dates}
    if not changed:
        return {"checked": 0, "new_clashes": 0, "notified": 0}
    after_sd = SchoolDays(db)
    before_sd = _CalendarAsBefore((set(after_sd.off) - changed) | {date.fromisoformat(x) for x in was_off})
    span = timedelta(days=2 * engine.WINDOW)
    cache = (db.query(Event).options(selectinload(Event.participants), selectinload(Event.owner))
             .filter(Event.status.in_(engine.ACTIVE), Event.date.between(min(changed) - span, max(changed) + span))
             .all())
    # גם מבחן שכבר עבר: הימים החסומים שאחריו יכולים להגיע למבחן עתידי שלא חוסם ימים בעצמו.
    # זוג ששני המבחנים בו כבר עברו לא נרשם (החלטה 1152)
    subjects = [e for e in cache if e.type in EXAM_TYPES and _affected(e, changed, (before_sd, after_sd))]
    by_id = {e.id: e for e in cache}
    now = today()

    def pairs(sd: SchoolDays) -> dict[frozenset[int], tuple[Event, engine.Finding]]:
        out: dict[frozenset[int], tuple[Event, engine.Finding]] = {}
        for e in subjects:
            for f in engine.check(db, engine.ProposedEvent.from_event(e), sd=sd, events_cache=cache):
                if f.kind == engine.CLASH and f.event_id is not None:
                    other = by_id.get(f.event_id)
                    if e.date < now and (other is None or other.date < now):
                        continue
                    out.setdefault(frozenset((e.id, f.event_id)), (e, f))
        return out

    before, after = pairs(before_sd), pairs(after_sd)
    new_clashes = notified = 0
    for pair in sorted(after.keys() - before.keys(), key=sorted):
        e, f = after[pair]
        if _recorded(db, pair):
            continue
        db.add(Clash(event_id=e.id, existing_event_id=f.event_id, kind=engine.CLASH, subkind=f.subkind,
                     student_ids=f.student_ids, source="calendar"))
        new_clashes += 1
        other = by_id[f.event_id]  # type: ignore[index]
        lo, hi = sorted(pair)
        for mine, theirs in ((e, other), (other, e)) if e.owner_id != other.owner_id else ((e, other),):
            notify(db, mine.owner, "calendar_clash", f"שינוי בלוח המוסד יצר התנגשות: {mine.title}",
                   body=f"{mine.title} ({fmt_date(mine.date)}) מול {theirs.title} ({fmt_date(theirs.date)}) · "
                        f"{plural_he(len(f.student_ids), 'תלמידה אחת', 'תלמידות')}",
                   link=f"/events/{mine.id}", channels=("in_app", "digest"), group_key=f"calendar-clash-{lo}-{hi}")
            notified += 1
    resolved = 0
    for pair in sorted(before.keys() - after.keys(), key=sorted):
        resolved += _resolve(db, pair, by_id)
    return {"checked": len(subjects), "new_clashes": new_clashes, "notified": notified, "resolved": resolved}


def _open_clashes(db: Session, pair: frozenset[int]) -> list[Clash]:
    a, b = sorted(pair)
    return db.query(Clash).filter(
        Clash.source == "calendar", Clash.resolved.is_(False),
        ((Clash.event_id == a) & (Clash.existing_event_id == b)) |
        ((Clash.event_id == b) & (Clash.existing_event_id == a))).all()


def _recorded(db: Session, pair: frozenset[int]) -> bool:
    return bool(_open_clashes(db, pair))


def _resolve(db: Session, pair: frozenset[int], by_id: dict[int, Event]) -> int:
    """הזוג כבר לא מתנגש אחרי השינוי בלוח: ההתנגשות הפתוחה מסוג "calendar" נסגרת, נרשמת בהיסטוריה של שני
    האירועים, ובעלות שני האירועים מקבלות הודעה (באותו group_key של ההודעה על ההתנגשות). התנגשות שכבר סומנה
    "השאירי כך" לא פתוחה, ולא נוגעים בה."""
    rows = _open_clashes(db, pair)
    if not rows:
        return 0
    for c in rows:
        c.resolved = True
    lo, hi = sorted(pair)
    e, other = by_id.get(lo), by_id.get(hi)
    if e is None or other is None:
        return len(rows)
    for mine, theirs in ((e, other), (other, e)):
        record(db, "event", mine.id, "התנגשות אחרי שינוי בלוח המוסד – נסגרה, הלוח השתנה שוב", actor=None,
               new={"event_id": theirs.id})
    for mine, theirs in ((e, other), (other, e)) if e.owner_id != other.owner_id else ((e, other),):
        notify(db, mine.owner, "calendar_clash", f"ההתנגשות בוטלה אחרי שינוי בלוח המוסד: {mine.title}",
               body=f"{mine.title} ({fmt_date(mine.date)}) כבר לא מתנגש עם {theirs.title} ({fmt_date(theirs.date)})",
               link=f"/events/{mine.id}", channels=("in_app", "digest"), group_key=f"calendar-clash-{lo}-{hi}")
    return len(rows)
