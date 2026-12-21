"""Issue #146 (E2): מנוע ההתנגשויות כמודול טהור – אותו יום, ימים חסומים ועומס.

עסקי §8.1 · טכנולוגי §5.2 · UML §12 (BR-02, BR-03, BR-07).

כל בדיקה עובדת בטרנזקציה שמתבטלת בסוף, עם תלמידות, קבוצות ואירועים משלה, כך שנתוני הדמו לא משפיעים.
"""
import os
import time as _time
from datetime import date, time, timedelta
from itertools import count

import pytest
from sqlalchemy import insert, text

from app.models import (
    Debt, DebtReason, Event, EventParticipant, EventStatus, EventType, GroupType, HomeClass, MakeupRequest,
    MakeupSlot, MRStatus, ParticipantOrigin, SlotStatus, Specialization, Student, StudentSpecialization, User,
)
from app.services import clash
from app.services.clash import Existing, Finding, ProposedEvent
from app.services.groups import build_participants
from app.services.school_calendar import SchoolDays

_seq = count(1)


# ---------------- כלים ----------------

@pytest.fixture()
def tx(db):
    """סשן שכל מה שנכתב בו מתבטל בסוף הבדיקה."""
    yield db
    db.rollback()


def _user(db, username: str) -> User:
    return db.query(User).filter_by(username=username).one()


def _home_class(db) -> HomeClass:
    h = HomeClass(name=f"E2 כיתה {next(_seq)}")
    db.add(h)
    db.flush()
    return h


def _spec(db) -> Specialization:
    s = Specialization(name=f"E2 התמחות {next(_seq)}")
    db.add(s)
    db.flush()
    return s


def _students(db, n: int, home: HomeClass | None = None, specs: tuple[Specialization, ...] = ()) -> list[Student]:
    out = []
    for _ in range(n):
        i = next(_seq)
        st = Student(first_name="תלמידה", last_name=f"E2-{i}", national_id=f"E2{i:07d}",
                     home_class_id=home.id if home else None)
        db.add(st)
        out.append(st)
    db.flush()
    for st in out:
        for sp in specs:
            db.add(StudentSpecialization(student_id=st.id, specialization_id=sp.id))
    db.flush()
    return out


def _event(db, d: date, *, typ=EventType.internal_exam, status=EventStatus.published, owner="miriam",
           group: HomeClass | Specialization | None = None, students: list[Student] | None = None,
           before: int = 0, after: int = 0, title: str | None = None) -> Event:
    """אירוע עם רשימת משתתפות: מהקבוצה (השיוך בפועל), או רשימה מפורשת."""
    if isinstance(group, HomeClass):
        gt, gid = GroupType.home_class, group.id
    elif isinstance(group, Specialization):
        gt, gid = GroupType.specialization, group.id
    else:
        gt, gid = GroupType.institution, None
    initial = status if status in (EventStatus.published, EventStatus.pending_approval, EventStatus.draft) else (
        EventStatus.published if status == EventStatus.cancelled else EventStatus.pending_approval)
    e = Event(type=typ, title=title or f"E2 {typ.value} {next(_seq)}", group_type=gt, group_id=gid, date=d,
              time=time(9, 0), blocked_before=before, blocked_after=after, status=initial,
              owner_id=_user(db, owner).id)
    db.add(e)
    db.flush()
    if students is not None:
        for st in students:
            e.participants.append(EventParticipant(student_id=st.id, origin=ParticipantOrigin.group))
    else:
        build_participants(db, e)
    if status != initial:
        e.status = status
    db.flush()
    return e


def _ids(students) -> set[int]:
    return {s.id for s in students}


def _quiet_sunday(sd: SchoolDays) -> date:
    """יום ראשון ששבועיים סביבו (חוץ משבתות) הם ימי לימודים – כדי שהספירה תהיה צפויה."""
    d = date(2027, 2, 7)
    while True:
        if d.weekday() == 6 and all(sd.is_school_day(d + timedelta(days=k)) for k in range(-14, 15)
                                    if (d + timedelta(days=k)).weekday() != 5):
            return d
        d += timedelta(days=7)


@pytest.fixture()
def sun(tx):
    return _quiet_sunday(SchoolDays(tx))


def _subkinds(findings: list[Finding]) -> list[tuple[str, str]]:
    return sorted((f.kind, f.subkind) for f in findings)


# ---------------- הממשק ----------------

def test_check_is_one_documented_function_taking_a_proposed_event():
    assert clash.check.__doc__ and "מוצע" in clash.check.__doc__
    assert clash.__doc__ and "§5.2" in clash.__doc__
    p = ProposedEvent(date=date(2027, 1, 3), student_ids=[1, 2, 2], type="internal_exam", blocked_before=-1)
    assert p.student_ids == frozenset({1, 2}) and p.type == EventType.internal_exam
    assert p.blocked_before == 0 and p.is_exam


def test_no_participants_no_findings(tx, sun):
    assert clash.check(tx, ProposedEvent(date=sun, student_ids=(), type=EventType.internal_exam)) == []


def test_finding_fields_and_approver_is_owner_of_existing(tx, sun):
    home = _home_class(tx)
    sts = _students(tx, 3, home)
    e = _event(tx, sun, group=home, owner="bracha", title="E2 מבחן תנ\"ך")
    [f] = clash.check(tx, ProposedEvent(date=sun, student_ids=_ids(sts[:2]), type=EventType.internal_exam))
    assert (f.kind, f.subkind) == ("clash", "same_day") and f.requires_approval
    assert f.event_id == e.id and f.title == "E2 מבחן תנ\"ך" and f.date == sun and f.type == "internal_exam"
    assert f.group == home.name
    assert f.student_ids == sorted(_ids(sts[:2])), "רק התלמידות המשותפות"
    bracha = _user(tx, "bracha")
    assert f.approver_id == bracha.id and f.owner_name == bracha.full_name
    d = f.as_dict()
    assert d["date"] == sun.isoformat() and d["student_ids"] == f.student_ids


def test_legacy_keyword_call_still_supported(tx, sun):
    sts = _students(tx, 2)
    _event(tx, sun, students=sts)
    f = clash.check(tx, date=sun, student_ids=_ids(sts), event_type=EventType.internal_exam)
    assert _subkinds(f) == [("clash", "same_day")]
    with pytest.raises(TypeError):
        clash.check(tx, ProposedEvent(date=sun, student_ids=_ids(sts), type=EventType.internal_exam), bogus=1)


def test_check_does_not_write(tx, sun):
    sts = _students(tx, 2)
    _event(tx, sun, students=sts)
    tx.flush()
    before = len(tx.new) + len(tx.dirty) + len(tx.deleted)
    clash.check(tx, ProposedEvent(date=sun, student_ids=_ids(sts), type=EventType.internal_exam))
    assert len(tx.new) + len(tx.dirty) + len(tx.deleted) == before


# ---------------- שלב 1: אותו יום ----------------

def test_same_day_by_actual_assignment_through_specialization(tx, sun):
    """תלמידה בכיתת אם ובהתמחות: מבחן של ההתמחות מתנגש במבחן חדש של כיתת האם."""
    home, sp = _home_class(tx), _spec(tx)
    in_both = _students(tx, 2, home, (sp,))
    only_home = _students(tx, 2, home)
    only_spec = _students(tx, 1, None, (sp,))
    spec_exam = _event(tx, sun, group=sp)
    proposed = ProposedEvent(date=sun, student_ids=_ids(in_both + only_home), type=EventType.internal_exam)
    [f] = clash.check(tx, proposed)
    assert f.subkind == "same_day" and f.event_id == spec_exam.id
    assert set(f.student_ids) == _ids(in_both), "רק מי שבאמת משויכת להתמחות"
    assert not set(f.student_ids) & _ids(only_spec)


def test_same_day_uses_participants_not_group(tx, sun):
    """הוצאה ידנית או הוספה שממתינה לאישור – לא נספרות (המשתתפות בפועל)."""
    home = _home_class(tx)
    a, b, c = _students(tx, 3, home)
    e = _event(tx, sun, group=home)
    for p in e.participants:
        if p.student_id == a.id:
            p.manually_excluded = True
        if p.student_id == b.id:
            p.pending_add = True
    tx.flush()
    f = clash.check(tx, ProposedEvent(date=sun, student_ids={a.id, b.id}, type=EventType.internal_exam))
    assert f == []
    f = clash.check(tx, ProposedEvent(date=sun, student_ids={a.id, b.id, c.id}, type=EventType.external_exam))
    assert [x.student_ids for x in f] == [[c.id]]


def test_no_shared_student_no_clash(tx, sun):
    _event(tx, sun, students=_students(tx, 2))
    assert clash.check(tx, ProposedEvent(date=sun, student_ids=_ids(_students(tx, 2)),
                                         type=EventType.internal_exam)) == []


@pytest.mark.parametrize("status", [EventStatus.draft, EventStatus.cancelled, EventStatus.rejected,
                                    EventStatus.expired])
def test_ignores_drafts_and_cancelled(tx, sun, status):
    sts = _students(tx, 2)
    e = _event(tx, sun, students=sts, status=status, before=3, after=3)
    assert e.status == status
    for d in (sun, sun + timedelta(days=1), sun - timedelta(days=2)):
        assert clash.check(tx, ProposedEvent(date=d, student_ids=_ids(sts), type=EventType.internal_exam,
                                             blocked_before=3, blocked_after=3)) == []
    assert clash.load_by_day(tx, sun, sun, _ids(sts)) == {}


def test_pending_approval_is_counted(tx, sun):
    sts = _students(tx, 2)
    _event(tx, sun, students=sts, status=EventStatus.pending_approval)
    f = clash.check(tx, ProposedEvent(date=sun, student_ids=_ids(sts), type=EventType.internal_exam))
    assert _subkinds(f) == [("clash", "same_day")]


def test_existing_event_does_not_clash_with_itself(tx, sun):
    sts = _students(tx, 2)
    e = _event(tx, sun, students=sts, before=2)
    assert clash.check(tx, ProposedEvent.from_event(e)) == []
    assert clash.check(tx, ProposedEvent.from_event(e, on_date=sun - timedelta(days=2))) == []
    other = _event(tx, sun, students=sts)
    assert [f.event_id for f in clash.check(tx, ProposedEvent.from_event(e))] == [other.id]
    assert clash.check(tx, ProposedEvent.from_event(e), exclude_event_ids={other.id}) == []


# ---------------- שלב 2: ימים חסומים ----------------

def test_blocked_before_counts_school_days(tx, sun):
    """מבחן ביום ראשון עם 1 יום חסום לפני: שישי (יום הלימודים הקודם, כי שבת לא נספרת) חסום, חמישי לא."""
    sts = _students(tx, 2)
    e = _event(tx, sun, students=sts, before=1)
    fri, thu = sun - timedelta(days=2), sun - timedelta(days=3)
    [f] = clash.check(tx, ProposedEvent(date=fri, student_ids=_ids(sts), type=EventType.internal_exam))
    assert (f.kind, f.subkind, f.event_id) == ("clash", "blocked_existing", e.id)
    assert clash.check(tx, ProposedEvent(date=thu, student_ids=_ids(sts), type=EventType.internal_exam)) == []


def test_blocked_after_counts_school_days(tx, sun):
    """מבחן ביום חמישי עם 2 ימים חסומים אחרי: שישי וראשון חסומים, שני לא."""
    sts = _students(tx, 2)
    thu = sun - timedelta(days=3)
    e = _event(tx, thu, students=sts, after=2)
    for d in (sun - timedelta(days=2), sun):
        [f] = clash.check(tx, ProposedEvent(date=d, student_ids=_ids(sts), type=EventType.internal_exam))
        assert (f.subkind, f.event_id) == ("blocked_existing", e.id)
    assert clash.check(tx, ProposedEvent(date=sun + timedelta(days=1), student_ids=_ids(sts),
                                         type=EventType.internal_exam)) == []


def test_blocked_days_skip_institution_holiday(tx, sun):
    """חג בלוח המוסד לא נספר: יום חסום אחד לפני מבחן ביום שלישי, כששני חג – חוסם את ראשון."""
    from app.models import DayType
    from app.services.school_calendar import set_period
    sts = _students(tx, 2)
    mon, tue = sun + timedelta(days=1), sun + timedelta(days=2)
    set_period(tx, mon, mon, DayType.holiday, "E2 חג בדיקה", None)
    e = _event(tx, tue, students=sts, before=1)
    [f] = clash.check(tx, ProposedEvent(date=sun, student_ids=_ids(sts), type=EventType.internal_exam))
    assert (f.subkind, f.event_id) == ("blocked_existing", e.id)


def test_blocked_reverse_new_exam_covers_existing(tx, sun):
    """הימים החסומים של המבחן החדש מכסים מבחן קיים – גם התנגשות, והמאשרת היא בעלת הקיים (החלטה 7)."""
    sts = _students(tx, 2)
    e_before = _event(tx, sun - timedelta(days=2), students=sts, owner="bracha")  # שישי
    e_after = _event(tx, sun + timedelta(days=2), students=sts, owner="miriam")  # שלישי
    p = ProposedEvent(date=sun, student_ids=_ids(sts), type=EventType.internal_exam, blocked_before=1,
                      blocked_after=2)
    f = sorted(clash.check(tx, p), key=lambda x: x.date)
    assert [(x.subkind, x.event_id) for x in f] == [("blocked_new", e_before.id), ("blocked_new", e_after.id)]
    assert [x.approver_id for x in f] == [_user(tx, "bracha").id, _user(tx, "miriam").id]
    # בלי חסימה במבחן החדש – אין התנגשות
    assert clash.check(tx, ProposedEvent(date=sun, student_ids=_ids(sts), type=EventType.internal_exam)) == []
    # חסימה קצרה מדי
    p = ProposedEvent(date=sun, student_ids=_ids(sts), type=EventType.internal_exam, blocked_after=1)
    assert clash.check(tx, p) == []


def test_blocked_days_only_for_participants(tx, sun):
    """החסימה חלה רק על המשתתפות: תלמידה אחרת באותה כיתה שלא משתתפת – פנויה."""
    home = _home_class(tx)
    a, b = _students(tx, 2, home)
    _event(tx, sun, students=[a], group=home, before=2, after=2)
    near = sun + timedelta(days=1)
    assert clash.check(tx, ProposedEvent(date=near, student_ids={b.id}, type=EventType.internal_exam)) == []
    [f] = clash.check(tx, ProposedEvent(date=near, student_ids={a.id, b.id}, type=EventType.internal_exam))
    assert f.student_ids == [a.id]
    # וגם בכיוון ההפוך
    p = ProposedEvent(date=near, student_ids={b.id}, type=EventType.internal_exam, blocked_before=3)
    assert clash.check(tx, p) == []


def test_blocked_days_apply_only_between_exams(tx, sun):
    """ימים חסומים הם של מבחנים מול מבחנים: הגשה ביום חסום אינה התנגשות (ולא עומס, כי זה יום אחר)."""
    sts = _students(tx, 2)
    _event(tx, sun, students=sts, before=2)
    p = ProposedEvent(date=sun - timedelta(days=2), student_ids=_ids(sts), type=EventType.submission)
    assert clash.check(tx, p) == []


def test_classify_is_pure_and_matches_ordinal_rule(tx, sun):
    sd = SchoolDays(tx)
    e = Existing(id=1, title="x", type=EventType.internal_exam, date=sun, blocked_before=2, blocked_after=1,
                 group_type=GroupType.institution, group_id=None, owner_id=None, owner_name=None,
                 student_ids=frozenset({1}))
    def sub(d, **kw):
        return clash.classify(ProposedEvent(date=d, student_ids={1}, type=EventType.internal_exam, **kw), e, sd)
    o = sd.ordinal
    for k in range(-6, 7):
        d = sd.add(sun, k)
        expected = "same_day" if k == 0 else ("blocked_existing" if o(sun) - 2 <= o(d) <= o(sun) + 1 else None)
        assert sub(d) == expected, (k, d)
    assert sub(sd.add(sun, -3), blocked_after=3) == "blocked_new"
    assert sub(sd.add(sun, 3), blocked_before=2) is None
    assert sub(sd.add(sun, 3), blocked_before=3) == "blocked_new"


def test_query_and_dry_run_agree(tx, sun):
    """השאילתה (SQL על school_days) והמסלול ה"יבש" (events_cache) מחזירים אותם ממצאים."""
    sts = _students(tx, 3)
    evs = [_event(tx, sun + timedelta(days=k), students=sts[: 1 + k % 3], before=k % 3, after=(k + 1) % 3,
                  typ=EventType.internal_exam if k % 4 else EventType.trip) for k in range(-9, 10, 2)]
    for k in range(-8, 9):
        d = sun + timedelta(days=k)
        p = ProposedEvent(date=d, student_ids=_ids(sts), type=EventType.internal_exam, blocked_before=1,
                          blocked_after=1)
        a = clash.check(tx, p)
        b = clash.check(tx, p, events_cache=evs)
        assert sorted(x.as_dict().items() for x in a) == sorted(x.as_dict().items() for x in b), d


def test_overrides_check_moved_event_on_new_date(tx, sun):
    """שרשרת החלפות: אירוע קיים נבדק כאילו כבר הוזז."""
    sts = _students(tx, 2)
    e = _event(tx, sun + timedelta(days=3), students=sts)
    p = ProposedEvent(date=sun, student_ids=_ids(sts), type=EventType.internal_exam)
    assert clash.check(tx, p) == []
    [f] = clash.check(tx, p, overrides={e.id: sun})
    assert (f.subkind, f.event_id, f.date) == ("same_day", e.id, sun)
    assert clash.check(tx, ProposedEvent(date=sun + timedelta(days=3), student_ids=_ids(sts),
                                         type=EventType.internal_exam), overrides={e.id: sun}) == []


# ---------------- שלב 3: עומס ----------------

@pytest.mark.parametrize("other", [EventType.submission, EventType.project, EventType.trip, EventType.activity])
def test_exam_vs_other_event_same_day_is_load_warning(tx, sun, other):
    sts = _students(tx, 2)
    e = _event(tx, sun, students=sts, typ=other)
    [f] = clash.check(tx, ProposedEvent(date=sun, student_ids=_ids(sts), type=EventType.internal_exam))
    assert (f.kind, f.subkind, f.event_id) == ("load", "load_event", e.id)
    assert not f.requires_approval and f.approver_id is None, "עומס – בלי צורך באישור"
    assert not clash.has_clash([f])
    # ובכיוון ההפוך: אירוע מהסוג הזה ביום של מבחן קיים
    ex =_event(tx, sun + timedelta(days=1), students=sts)
    [g] = clash.check(tx, ProposedEvent(date=sun + timedelta(days=1), student_ids=_ids(sts), type=other))
    assert (g.kind, g.subkind, g.event_id) == ("load", "load_event", ex.id)


def test_two_non_exam_events_are_nothing(tx, sun):
    sts = _students(tx, 2)
    _event(tx, sun, students=sts, typ=EventType.trip)
    assert clash.check(tx, ProposedEvent(date=sun, student_ids=_ids(sts), type=EventType.activity)) == []


def _placed_makeup(db, student: Student, d: date, status=MRStatus.placed, slot_status=SlotStatus.published):
    """שיבוץ ישירות במסד (בלי מסך השיבוץ): חובה, מועד ובקשה בסטטוס placed."""
    orig = _event(db, d - timedelta(days=30), students=[student], status=EventStatus.published)
    debt = Debt(student_id=student.id, event_id=orig.id, reason=DebtReason.absent)
    slot = MakeupSlot(date=d, time=time(14, 0))
    db.add_all([debt, slot])
    db.flush()
    first = MRStatus.awaiting_eligibility if status == MRStatus.awaiting_eligibility else MRStatus.awaiting_session_choice
    mr = MakeupRequest(debt_id=debt.id, attempt_no=1, status=first, slot_id=slot.id)
    db.add(mr)
    db.flush()
    # M4: אין שלב אישור מזכירה; awaiting_eligibility = ממתינה לאישור המרכזת עם יום (לא נספרת)
    path = {MRStatus.awaiting_eligibility: [],
            MRStatus.placed: [MRStatus.placed],
            MRStatus.cancelled: [MRStatus.cancelled]}[status]
    for s in path:
        mr.status = s
    if slot_status != SlotStatus.published:
        slot.status = slot_status
    db.flush()
    return slot


def test_exam_vs_placed_makeup_session_is_load(tx, sun):
    a, b = _students(tx, 2)
    slot = _placed_makeup(tx, a, sun)
    f = clash.check(tx, ProposedEvent(date=sun, student_ids={a.id, b.id}, type=EventType.internal_exam))
    [m] = [x for x in f if x.subkind == "load_makeup"]
    assert (m.kind, m.slot_id, m.student_ids, m.event_id, m.approver_id) == ("load", slot.id, [a.id], None, None)
    assert not clash.has_clash(f)
    # לא מבחן – לא נבדק מול מועד השלמה
    assert clash.check(tx, ProposedEvent(date=sun, student_ids={a.id}, type=EventType.trip)) == []


@pytest.mark.parametrize("status,slot_status", [(MRStatus.awaiting_eligibility, SlotStatus.published),
                                                (MRStatus.cancelled, SlotStatus.published),
                                                (MRStatus.placed, SlotStatus.cancelled)])
def test_makeup_counts_only_when_placed(tx, sun, status, slot_status):
    (a,) = _students(tx, 1)
    _placed_makeup(tx, a, sun, status=status, slot_status=slot_status)
    f = clash.check(tx, ProposedEvent(date=sun, student_ids={a.id}, type=EventType.internal_exam))
    assert [x for x in f if x.subkind == "load_makeup"] == []
    assert clash.load_score(tx, sun, {a.id}) == 0


def test_load_score_per_day_and_group(tx, sun):
    """ציון עומס (החלטה 5): מבחן = 2 לכל תלמידה, אירוע אחר = 1, השלמה ששובצה = 1."""
    a, b, c = _students(tx, 3)
    _event(tx, sun, students=[a, b])                       # 2 × 2 = 4
    _event(tx, sun, students=[b, c], typ=EventType.trip)   # 2 × 1 = 2 (c מחוץ לקבוצה)
    _event(tx, sun, students=[a], status=EventStatus.draft)  # טיוטה לא נספרת
    _placed_makeup(tx, a, sun)                             # 1
    group = {a.id, b.id}
    assert clash.load_score(tx, sun, group) == 4 + 1 + 1
    assert clash.load_score(tx, sun, {c.id}) == 1
    assert clash.load_score(tx, sun + timedelta(days=1), group) == 0
    assert clash.load_score(tx, sun, set()) == 0
    by_day = clash.load_by_day(tx, sun - timedelta(days=40), sun + timedelta(days=1), group)
    assert by_day[sun] == 6
    assert clash.load_level(by_day[sun], len(group)) == 3


def test_load_score_excludes_event(tx, sun):
    (a,) = _students(tx, 1)
    e = _event(tx, sun, students=[a])
    assert clash.load_score(tx, sun, {a.id}) == 2
    assert clash.load_score(tx, sun, {a.id}, exclude_event_ids={e.id}) == 0


def test_load_level_thresholds():
    assert clash.load_level(0, 10) == 0
    assert clash.load_level(4, 10) == 1
    assert clash.load_level(10, 10) == 2
    assert clash.load_level(20, 10) == 3
    assert clash.load_level(5, 0) == 0


# ---------------- ביצועים (טכנולוגי §5.2: פחות מ-200 מ"ש) ----------------

# זמן פעולת הבסיס (_calibration) במחשב פיתוח פנוי. מאפשר לשנות דרך משתנה סביבה במכונה איטית יותר
CALIBRATION_REF_MS = float(os.getenv("CLASH_PERF_CALIBRATION_MS", "40"))


def _calibration(tx) -> float:
    """פעולת בסיס קבועה שמורכבת כמו בדיקת ההתנגשויות: חישוב בפייתון ושאילתה במסד. לפי הזמן שלה יודעים כמה
    המכונה עמוסה עכשיו (בהרצה המלאה רצות במקביל עוד בדיקות ועוד תהליכים)."""
    t0 = _time.perf_counter()
    sum(i * i for i in range(100_000))
    tx.execute(text("SELECT count(*) FROM generate_series(1, 100000)")).scalar()
    return _time.perf_counter() - t0


def test_performance_under_200ms(tx, sun):
    """~1,000 תלמידות, 600 אירועים ו-60,000 שורות משתתפות. בדיקה לכל התלמידות מתחת ל-200 מ"ש."""
    sts = _students(tx, 1000)
    ids = [s.id for s in sts]
    owner = _user(tx, "miriam").id
    rows = [{"type": EventType.internal_exam if k % 3 else EventType.submission, "title": f"E2 perf {k}",
             "group_type": GroupType.institution, "group_id": None, "date": sun + timedelta(days=k % 300 - 150),
             "time": time(9, 0), "blocked_before": k % 3, "blocked_after": k % 2,
             "status": EventStatus.published, "owner_id": owner} for k in range(600)]
    ev_ids = list(tx.execute(insert(Event).returning(Event.id), rows).scalars())
    parts = [{"event_id": eid, "student_id": ids[(i * 37 + j) % 1000], "origin": ParticipantOrigin.group}
             for i, eid in enumerate(ev_ids) for j in range(100)]
    tx.execute(insert(EventParticipant), parts)
    tx.flush()
    # הסטטיסטיקה של המתכנן מעודכנת, כמו במסד אמיתי עם 60,000 שורות. בלי זה, בהרצה המלאה (אחרי שכבר רץ ANALYZE
    # אוטומטי על הטבלאות הקטנות של הבדיקות הקודמות) המתכנן העריך שורה אחת במקום 60,000 ובחר לולאה מקוננת:
    # כ-1,000 מ"ש במקום כ-30 (FIX81, החלטה 1530). ANALYZE בתוך הטרנזקציה רואה את השורות שלה
    tx.execute(text("ANALYZE events, event_participants"))
    sd = SchoolDays(tx)
    p = ProposedEvent(date=sun, student_ids=ids, type=EventType.internal_exam, blocked_before=2, blocked_after=2)
    best = calib = float("inf")
    for _ in range(3):
        calib = min(calib, _calibration(tx))  # מיד לפני כל מדידה, כדי שהעומס יהיה אותו עומס
        t0 = _time.perf_counter()
        found = clash.check(tx, p, sd=sd)
        best = min(best, _time.perf_counter() - t0)
    assert found and clash.has_clash(found)
    base_ms = float(os.getenv("CLASH_PERF_MS", "200"))  # היעד 200 מ"ש; במכונת CI עמוסה אפשר להגדיל (החלטה 237)
    # במכונה פנויה (הכיול לא איטי מהייחוס) הסף נשאר בדיוק base_ms. תחת עומס הוא גדל באותו יחס שבו
    # האטה פעולת הבסיס, ולא יותר (FIX81, החלטה 1530)
    limit_ms = base_ms * max(1.0, calib * 1000 / CALIBRATION_REF_MS)
    assert best * 1000 < limit_ms, f"{best * 1000:.0f}ms (סף {limit_ms:.0f}, כיול {calib * 1000:.0f}ms)"


# ---------------- מיגרציה קדימה ואחורה (טכנולוגי §15.3) ----------------

def test_migration_events_date_status_index_both_ways(db):
    import os

    from alembic import command
    from alembic.config import Config
    from sqlalchemy import inspect

    from app.db import engine

    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    cfg = Config(os.path.join(root, "alembic.ini"))
    cfg.set_main_option("script_location", os.path.join(root, "alembic"))
    db.close()

    def indexes():
        with engine.connect() as c:
            return {i["name"]: i["column_names"] for i in inspect(c).get_indexes("events")}

    assert indexes().get("ix_events_date_status") == ["date", "status"]
    try:
        command.downgrade(cfg, "a52e0c9b4d11")  # המיגרציה שלפני E2
        assert "ix_events_date_status" not in indexes()
    finally:
        command.upgrade(cfg, "head")
    assert indexes().get("ix_events_date_status") == ["date", "status"]
