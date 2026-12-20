| 1153 || 1152 || 1151 || 1150 |"""סנכרון אוטומטי של האירועים (E7 #156, משימות 078–079; מודול events/listeners).
| 1153 || 1152 || 1151 || 1150 |
| 1153 || 1152 || 1151 || 1150 |- 078: מאזין ל-`GroupMembershipChanged` (טכנולוגי §2.3). תלמידה שהצטרפה לקבוצה נכנסת לאירועים העתידיים
| 1153 || 1152 || 1151 || 1150 |  שלה, חוץ ממה שהוצאה ממנו ידנית (עסקי §5.1.4). עזיבה מוציאה מהאירועים העתידיים ומשאירה את ההיסטוריה
| 1153 || 1152 || 1151 || 1150 |  (UML F8). ההתנגשויות של התלמידה נבדקות מחדש במנוע, והמרכזות מקבלות הודעה בסיכום היומי (עסקי §8.1, §11).
| 1153 || 1152 || 1151 || 1150 |- 079: מאזין ל-`InstitutionCalendarChanged`. מבחן פנימי שפורסם ונפל על חג או חופשה חדשים **זז אוטומטית**
| 1153 || 1152 || 1151 || 1150 |  ליום הלימודים הקרוב אחריו שאין בו התנגשות, והמרכזת מקבלת מייל (עדכון 19.12, הצעת אפיון 18.12 §6.1,
| 1153 || 1152 || 1151 || 1150 |  החלטות 550–554). שאר האירועים מסומנים לטיפול (והסימון יורד כשהיום חוזר להיות יום לימודים). הבדיקה מחדש של ההתנגשויות רצה במשימת הרקע `calendar.recompute`
| 1153 || 1152 || 1151 || 1150 |  (טכנולוגי §6) – רק על האירועים שהשינוי יכול להשפיע עליהם – והמרכזות שנוצרה אצלן התנגשות מקבלות הודעה
| 1153 || 1152 || 1151 || 1150 |  במערכת ובסיכום (עסקי §8.3, §11). החלטות 540–549.
| 1153 || 1152 || 1151 || 1150 |"""
| 1153 || 1152 || 1151 || 1150 |from __future__ import annotations
| 1153 || 1152 || 1151 || 1150 |
| 1153 || 1152 || 1151 || 1150 |from collections.abc import Iterable
| 1153 || 1152 || 1151 || 1150 |from datetime import date, timedelta
| 1153 || 1152 || 1151 || 1150 |
| 1153 || 1152 || 1151 || 1150 |from sqlalchemy.orm import Session, selectinload
| 1153 || 1152 || 1151 || 1150 |
| 1153 || 1152 || 1151 || 1150 |from ..clock import today
| 1153 || 1152 || 1151 || 1150 |from ..models import (
| 1153 || 1152 || 1151 || 1150 |    EXAM_TYPES, Clash, Event, EventParticipant, EventStatus, EventType, GroupType, ParticipantOrigin,
| 1153 || 1152 || 1151 || 1150 |    Specialization, Student, StudentStatus, User,
| 1153 || 1152 || 1151 || 1150 |)
| 1153 || 1152 || 1151 || 1150 |from . import bus
| 1153 || 1152 || 1151 || 1150 |from . import app_settings
| 1153 || 1152 || 1151 || 1150 |from . import clash as engine
| 1153 || 1152 || 1151 || 1150 |from .groups import participant_ids
| 1153 || 1152 || 1151 || 1150 |from .history import record
| 1153 || 1152 || 1151 || 1150 |from .notify import notify
| 1153 || 1152 || 1151 || 1150 |from .school_calendar import SATURDAY, SchoolDays
| 1153 || 1152 || 1151 || 1150 |from .util import fmt_date
| 1153 || 1152 || 1151 || 1150 |
| 1153 || 1152 || 1151 || 1150 |# אירועים שהרשימה שלהם מתעדכנת לבד: כל מה שעוד יכול להתקיים (טיוטה כוללת – היא של המרכזת עצמה)
| 1153 || 1152 || 1151 || 1150 |SYNCED = (EventStatus.published, EventStatus.pending_approval, EventStatus.draft)
| 1153 || 1152 || 1151 || 1150 |# הסימון שהמאזין מציב, כדי לדעת להוריד רק אותו
| 1153 || 1152 || 1151 || 1150 |HOLIDAY_MARK = "האירוע נופל על "
| 1153 || 1152 || 1151 || 1150 |# מה זז לבד כשנוסף חג: רק מבחן פנימי שפורסם (החלטה 550). מבחן חיצוני – התאריך של הגוף החיצוני
| 1153 || 1152 || 1151 || 1150 |AUTO_MOVE_TYPES = {EventType.internal_exam}
| 1153 || 1152 || 1151 || 1150 |
| 1153 || 1152 || 1151 || 1150 |
| 1153 || 1152 || 1151 || 1150 |# ====================== 078: שינוי שיוך ======================
| 1153 || 1152 || 1151 || 1150 |
| 1153 || 1152 || 1151 || 1150 |def future_events(db: Session, gt: GroupType | str, gid: int | None):
| 1153 || 1152 || 1151 || 1150 |    """האירועים העתידיים (מהיום והלאה) של קבוצה, שהרשימה שלהם מתעדכנת לבד."""
| 1153 || 1152 || 1151 || 1150 |    return db.query(Event).filter(Event.group_type == GroupType(gt), Event.group_id == gid, Event.date >= today(),
| 1153 || 1152 || 1151 || 1150 |                                  Event.status.in_(SYNCED))
| 1153 || 1152 || 1151 || 1150 |
| 1153 || 1152 || 1151 || 1150 |
| 1153 || 1152 || 1151 || 1150 |def _groups(home_class: int | None, specs: Iterable[int]) -> set[tuple[str, int]]:
| 1153 || 1152 || 1151 || 1150 |    out = {(GroupType.home_class.value, home_class)} if home_class else set()
| 1153 || 1152 || 1151 || 1150 |    return out | {(GroupType.specialization.value, s) for s in specs}
| 1153 || 1152 || 1151 || 1150 |
| 1153 || 1152 || 1151 || 1150 |
| 1153 || 1152 || 1151 || 1150 |def plan_membership(db: Session, student: Student, joined: Iterable[tuple[str, int]],
| 1153 || 1152 || 1151 || 1150 |                    left: Iterable[tuple[str, int]]) -> tuple[list[Event], list[EventParticipant]]:
| 1153 || 1152 || 1151 || 1150 |    """מה ישתנה: (אירועים שהתלמידה תיכנס אליהם, שורות משתתפות שיימחקו). לא כותבת כלום.
| 1153 || 1152 || 1151 || 1150 |
| 1153 || 1152 || 1151 || 1150 |    הצטרפות: כל אירוע עתידי של הקבוצה שאין בו שורה שלה (שורה קיימת – כולל הוצאה ידנית – נשארת כמו שהיא),
| 1153 || 1152 || 1151 || 1150 |    ובנוסף אירועים עתידיים של "כל המוסד" (החלטה 541). עזיבה: רק שורות שנכנסו מהקבוצה, בלי הוצאה ידנית
| 1153 || 1152 || 1151 || 1150 |    (סימון שלא תחזור) ובלי מי שנוספה ידנית (החלטה 542).
| 1153 || 1152 || 1151 || 1150 |    """
| 1153 || 1152 || 1151 || 1150 |    joined, left = list(joined), list(left)
| 1153 || 1152 || 1151 || 1150 |    add: list[Event] = []
| 1153 || 1152 || 1151 || 1150 |    if joined and student.status == StudentStatus.active:
| 1153 || 1152 || 1151 || 1150 |        groups = joined + [(GroupType.institution.value, None)]  # type: ignore[list-item]
| 1153 || 1152 || 1151 || 1150 |        seen: set[int] = set()
| 1153 || 1152 || 1151 || 1150 |        for gt, gid in groups:
| 1153 || 1152 || 1151 || 1150 |            for e in future_events(db, gt, gid).options(selectinload(Event.participants)).order_by(Event.date, Event.id):
| 1153 || 1152 || 1151 || 1150 |                if e.id in seen or any(p.student_id == student.id for p in e.participants):
| 1153 || 1152 || 1151 || 1150 |                    continue
| 1153 || 1152 || 1151 || 1150 |                seen.add(e.id)
| 1153 || 1152 || 1151 || 1150 |                add.append(e)
| 1153 || 1152 || 1151 || 1150 |    remove: list[EventParticipant] = []
| 1153 || 1152 || 1151 || 1150 |    for gt, gid in left:
| 1153 || 1152 || 1151 || 1150 |        for e in future_events(db, gt, gid).options(selectinload(Event.participants)):
| 1153 || 1152 || 1151 || 1150 |            remove += [p for p in e.participants if p.student_id == student.id
| 1153 || 1152 || 1151 || 1150 |                       and p.origin == ParticipantOrigin.group and not p.manually_excluded]
| 1153 || 1152 || 1151 || 1150 |    return add, remove
| 1153 || 1152 || 1151 || 1150 |
| 1153 || 1152 || 1151 || 1150 |
| 1153 || 1152 || 1151 || 1150 |def membership_impact(db: Session, student: Student, new_home_class: int | None, new_specs: set[int]) -> dict:
| 1153 || 1152 || 1151 || 1150 |    """הצגת השפעה לפני שמירת שיוך (אפיון הרשאות 4.4) – אותו חישוב כמו המאזין."""
| 1153 || 1152 || 1151 || 1150 |    old = _groups(student.home_class_id, (s.id for s in student.specializations))
| 1153 || 1152 || 1151 || 1150 |    new = _groups(new_home_class, new_specs)
| 1153 || 1152 || 1151 || 1150 |    add, remove = plan_membership(db, student, new - old, old - new)
| 1153 || 1152 || 1151 || 1150 |    return {"events_added": len(add), "events_removed": len({p.event_id for p in remove})}
| 1153 || 1152 || 1151 || 1150 |
| 1153 || 1152 || 1151 || 1150 |
| 1153 || 1152 || 1151 || 1150 |@bus.subscribe(bus.GroupMembershipChanged)
| 1153 || 1152 || 1151 || 1150 |def on_membership_changed(db: Session, ev: bus.GroupMembershipChanged) -> None:
| 1153 || 1152 || 1151 || 1150 |    student = ev.student
| 1153 || 1152 || 1151 || 1150 |    added, removed = plan_membership(db, student, ev.joined, ev.left)
| 1153 || 1152 || 1151 || 1150 |    for e in added:
| 1153 || 1152 || 1151 || 1150 |        e.participants.append(EventParticipant(student_id=student.id, origin=ParticipantOrigin.group))
| 1153 || 1152 || 1151 || 1150 |        record(db, "event", e.id, "תלמידה נוספה לרשימה (הצטרפה לקבוצה)", actor=ev.actor,
| 1153 || 1152 || 1151 || 1150 |               new={"student_id": student.id, "student": student.full_name})
| 1153 || 1152 || 1151 || 1150 |    for p in removed:
| 1153 || 1152 || 1151 || 1150 |        record(db, "event", p.event_id, "תלמידה יצאה מהרשימה (עזבה את הקבוצה)", actor=ev.actor,
| 1153 || 1152 || 1151 || 1150 |               old={"student_id": student.id, "student": student.full_name})
| 1153 || 1152 || 1151 || 1150 |        db.delete(p)
| 1153 || 1152 || 1151 || 1150 |    db.flush()
| 1153 || 1152 || 1151 || 1150 |    if not added:
| 1153 || 1152 || 1151 || 1150 |        return
| 1153 || 1152 || 1151 || 1150 |    _join_clashes(db, student, added)
| 1153 || 1152 || 1151 || 1150 |    by_owner: dict[int, list[Event]] = {}
| 1153 || 1152 || 1151 || 1150 |    for e in added:
| 1153 || 1152 || 1151 || 1150 |        by_owner.setdefault(e.owner_id, []).append(e)
| 1153 || 1152 || 1151 || 1150 |    for owner_id, evs in by_owner.items():
| 1153 || 1152 || 1151 || 1150 |        notify(db, db.get(User, owner_id), "student_joined", f"{student.full_name} נוספה ל-{len(evs)} אירועים שלך",
| 1153 || 1152 || 1151 || 1150 |               body=", ".join(e.title for e in evs[:5]) + (" ועוד" if len(evs) > 5 else ""),
| 1153 || 1152 || 1151 || 1150 |               link=f"/events/{evs[0].id}", channels=("digest",))
| 1153 || 1152 || 1151 || 1150 |    # עסקי §11: "תלמידה צורפה להתמחות באמצע השנה" – לתלמידה, התראה אחת (החלטה 543)
| 1153 || 1152 || 1151 || 1150 |    names = [sp.name for gt, gid in ev.joined if gt == GroupType.specialization.value
| 1153 || 1152 || 1151 || 1150 |             and (sp := db.get(Specialization, gid)) is not None]
| 1153 || 1152 || 1151 || 1150 |    pub = [e for e in added if e.status == EventStatus.published]
| 1153 || 1152 || 1151 || 1150 |    if names and pub:
| 1153 || 1152 || 1151 || 1150 |        notify(db, student, "joined_group", f"צורפת להתמחות {', '.join(names)}",
| 1153 || 1152 || 1151 || 1150 |               body=f"{len(pub)} אירועים נוספו ללוח שלך", link="/me")
| 1153 || 1152 || 1151 || 1150 |
| 1153 || 1152 || 1151 || 1150 |
| 1153 || 1152 || 1151 || 1150 |def _join_clashes(db: Session, student: Student, added: list[Event]) -> None:
| 1153 || 1152 || 1151 || 1150 |    """בדיקת התנגשויות לתלמידה שנכנסה (עסקי §8.1 "רצה... בשינוי שיוך"), והודעה לבעלות ולמאשרות בסיכום.
| 1153 || 1152 || 1151 || 1150 |
| 1153 || 1152 || 1151 || 1150 |    זוג שני האירועים בו נכנסו עכשיו מאותה קבוצה כבר התנגש לכל הקבוצה (ואושר כשנקבע) – לא חדש (החלטה 544).
| 1153 || 1152 || 1151 || 1150 |    """
| 1153 || 1152 || 1151 || 1150 |    by_id = {e.id: e for e in added}
| 1153 || 1152 || 1151 || 1150 |    seen: set[frozenset[int]] = set()
| 1153 || 1152 || 1151 || 1150 |    for e in added:
| 1153 || 1152 || 1151 || 1150 |        if e.type not in EXAM_TYPES or e.status not in engine.ACTIVE:
| 1153 || 1152 || 1151 || 1150 |            continue
| 1153 || 1152 || 1151 || 1150 |        for f in engine.check(db, engine.ProposedEvent.from_event(e, student_ids={student.id})):
| 1153 || 1152 || 1151 || 1150 |            if f.kind != engine.CLASH or f.event_id is None:
| 1153 || 1152 || 1151 || 1150 |                continue
| 1153 || 1152 || 1151 || 1150 |            pair = frozenset((e.id, f.event_id))
| 1153 || 1152 || 1151 || 1150 |            other = by_id.get(f.event_id)
| 1153 || 1152 || 1151 || 1150 |            if pair in seen or (other is not None and (other.group_type, other.group_id) == (e.group_type, e.group_id)):
| 1153 || 1152 || 1151 || 1150 |                continue
| 1153 || 1152 || 1151 || 1150 |            seen.add(pair)
| 1153 || 1152 || 1151 || 1150 |            db.add(Clash(event_id=e.id, existing_event_id=f.event_id, kind=engine.CLASH, subkind=f.subkind,
| 1153 || 1152 || 1151 || 1150 |                         student_ids=[student.id], source="join"))
| 1153 || 1152 || 1151 || 1150 |            lo, hi = sorted(pair)
| 1153 || 1152 || 1151 || 1150 |            for uid in {e.owner_id, f.approver_id}:
| 1153 || 1152 || 1151 || 1150 |                notify(db, db.get(User, uid), "join_clash", f"התנגשות אחרי צירוף תלמידה: {student.full_name}",
| 1153 || 1152 || 1151 || 1150 |                       body=f"{e.title} ({fmt_date(e.date)}) מול {f.title} ({fmt_date(f.date)}) · "
| 1153 || 1152 || 1151 || 1150 |                            f"{engine.SUBKIND_LABEL[f.subkind]}",
| 1153 || 1152 || 1151 || 1150 |                       link=f"/events/{e.id}", channels=("digest",), group_key=f"join-clash-{student.id}-{lo}-{hi}")
| 1153 || 1152 || 1151 || 1150 |
| 1153 || 1152 || 1151 || 1150 |
| 1153 || 1152 || 1151 || 1150 |# ====================== 079: שינוי בלוח המוסד ======================
| 1153 || 1152 || 1151 || 1150 |
| 1153 || 1152 || 1151 || 1150 |@bus.subscribe(bus.InstitutionCalendarChanged)
| 1153 || 1152 || 1151 || 1150 |def on_calendar_changed(db: Session, ev: bus.InstitutionCalendarChanged) -> None:
| 1153 || 1152 || 1151 || 1150 |    """מיד, באותה טרנזקציה: סימון אירועים שנפלו על חג (והסרת סימון). הבדיקה מחדש – במשימת רקע."""
| 1153 || 1152 || 1151 || 1150 |    from .events import NON_SCHOOL_DAY_TYPES_KEY
| 1153 || 1152 || 1151 || 1150 |    from .jobs import enqueue
| 1153 || 1152 || 1151 || 1150 |
| 1153 || 1152 || 1151 || 1150 |    off_now = {d: name for d, name in ev.added_off}
| 1153 || 1152 || 1151 || 1150 |    freed = [d for d in ev.dates if d not in off_now]
| 1153 || 1152 || 1151 || 1150 |    # לפי סדר התאריכים: כל הזזה נכתבת למסד לפני שבודקות את הבאה, כדי ששני מבחנים לא יזוזו לאותו יום (החלטה 552)
| 1153 || 1152 || 1151 || 1150 |    # סוג שמותר ביום שאינו יום לימודים (החלטה 182) לא מסומן ולא זז (החלטה 1151)
| 1153 || 1152 || 1151 || 1150 |    exempt = set(app_settings.get(NON_SCHOOL_DAY_TYPES_KEY, db))
| 1153 || 1152 || 1151 || 1150 |    todo = sorted((e for e in _marked_candidates(db, list(off_now)) if e.type.value not in exempt),
| 1153 || 1152 || 1151 || 1150 |                  key=lambda x: (x.date, x.id))
| 1153 || 1152 || 1151 || 1150 |    # מבחנים שעוד יזוזו בהמשך הלולאה יושבים על יום שכבר אינו יום לימודים, ולכן לא חוסמים את ההזזה (החלטה 1150)
| 1153 || 1152 || 1151 || 1150 |    pending = {e.id for e in todo if _auto_movable(e)} if ev.actor is not None else set()
| 1153 || 1152 || 1151 || 1150 |    for e in todo:
| 1153 || 1152 || 1151 || 1150 |        name = off_now[e.date]
| 1153 || 1152 || 1151 || 1150 |        pending.discard(e.id)
| 1153 || 1152 || 1151 || 1150 |        if _auto_movable(e) and ev.actor is not None:
| 1153 || 1152 || 1151 || 1150 |            new_date = next_free_day(db, e, also_exclude=pending)
| 1153 || 1152 || 1151 || 1150 |            if new_date is not None:
| 1153 || 1152 || 1151 || 1150 |                _auto_move(db, e, new_date, name, ev.actor)
| 1153 || 1152 || 1151 || 1150 |                continue
| 1153 || 1152 || 1151 || 1150 |        _mark(db, e, name, ev.actor, no_free_day=_auto_movable(e))
| 1153 || 1152 || 1151 || 1150 |    for e in _marked_candidates(db, freed):
| 1153 || 1152 || 1151 || 1150 |        if e.needs_attention and e.needs_attention.startswith(HOLIDAY_MARK):
| 1153 || 1152 || 1151 || 1150 |            e.needs_attention = None
| 1153 || 1152 || 1151 || 1150 |    if ev.dates:
| 1153 || 1152 || 1151 || 1150 |        enqueue(db, "calendar.recompute", dates=[d.isoformat() for d in ev.dates],
| 1153 || 1152 || 1151 || 1150 |                was_off=[d.isoformat() for d in ev.was_off])
| 1153 || 1152 || 1151 || 1150 |
| 1153 || 1152 || 1151 || 1150 |
| 1153 || 1152 || 1151 || 1150 |def _auto_movable(e: Event) -> bool:
| 1153 || 1152 || 1151 || 1150 |    """מבחן פנימי שפורסם. טיוטה ובקשה ממתינה עוד לא נקבעו סופית, ולכן רק מסומנות (החלטה 550)."""
| 1153 || 1152 || 1151 || 1150 |    return e.type in AUTO_MOVE_TYPES and e.status == EventStatus.published
| 1153 || 1152 || 1151 || 1150 |
| 1153 || 1152 || 1151 || 1150 |
| 1153 || 1152 || 1151 || 1150 |def next_free_day(db: Session, e: Event, also_exclude: Iterable[int] = ()) -> date | None:
| 1153 || 1152 || 1151 || 1150 |    """יום הלימודים הקרוב **אחרי** התאריך המקורי שאין בו התנגשות לתלמידות (כולל ימים חסומים), בחלון
| 1153 || 1152 || 1151 || 1150 |    `alternatives.window_school_days`. חג הוא כוח עליון, ולכן "לא ניתן לדחייה" ומקסימום ימי הדחייה
| 1153 || 1152 || 1151 || 1150 |    לא חוסמים את ההזזה (החלטה 551). None = אין יום פנוי בחלון.
| 1153 || 1152 || 1151 || 1150 |
| 1153 || 1152 || 1151 || 1150 |    also_exclude – אירועים שלא נספרים בבדיקה: מבחנים שגם הם על החופשה החדשה ועוד יזוזו (החלטה 1150)."""
| 1153 || 1152 || 1151 || 1150 |    window = app_settings.get("alternatives.window_school_days", db)
| 1153 || 1152 || 1151 || 1150 |    found = engine.alternatives(db, target=e.date, student_ids=participant_ids(e), event_type=e.type,
| 1153 || 1152 || 1151 || 1150 |                                blocked_before=e.blocked_before, blocked_after=e.blocked_after,
| 1153 || 1152 || 1151 || 1150 |                                exclude_event_ids={e.id, *also_exclude}, allowed=lambda d: d > e.date,
| 1153 || 1152 || 1151 || 1150 |                                count=2 * window + 1, window=window, time=e.time,
| 1153 || 1152 || 1151 || 1150 |                                duration_minutes=e.duration_minutes)
| 1153 || 1152 || 1151 || 1150 |    return min((date.fromisoformat(a["date"]) for a in found), default=None)
| 1153 || 1152 || 1151 || 1150 |
| 1153 || 1152 || 1151 || 1150 |
| 1153 || 1152 || 1151 || 1150 |def _auto_move(db: Session, e: Event, new_date: date, name: str, actor: User) -> None:
| 1153 || 1152 || 1151 || 1150 |    """הזזה דרך השירות הרגיל של שינוי תאריך: היסטוריה, הודעה לתלמידות ולמרכזות הסמוכות,
| 1153 || 1152 || 1151 || 1150 |    ו-`EventDateChanged` לשאר המודולים (החלטה 552). ובנוסף מייל למרכזת."""
| 1153 || 1152 || 1151 || 1150 |    from .events import apply_date_change
| 1153 || 1152 || 1151 || 1150 |
| 1153 || 1152 || 1151 || 1150 |    old = e.date
| 1153 || 1152 || 1151 || 1150 |    apply_date_change(db, e, new_date, f"{name} – {fmt_date(old)} אינו יום לימודים (הזזה אוטומטית)", actor)
| 1153 || 1152 || 1151 || 1150 |    if e.needs_attention and e.needs_attention.startswith(HOLIDAY_MARK):
| 1153 || 1152 || 1151 || 1150 |        e.needs_attention = None
| 1153 || 1152 || 1151 || 1150 |    notify(db, e.owner, "calendar_auto_moved", f"{e.title} הוזז אוטומטית בגלל {name}",
| 1153 || 1152 || 1151 || 1150 |           body=f"מ-{fmt_date(old)} ל-{fmt_date(new_date)} – יום הלימודים הפנוי הקרוב. "
| 1153 || 1152 || 1151 || 1150 |                "התלמידות קיבלו עדכון. אפשר לשנות את התאריך מדף האירוע",
| 1153 || 1152 || 1151 || 1150 |           link=f"/events/{e.id}", channels=("in_app", "email"), group_key=f"calendar-moved-{e.id}")
| 1153 || 1152 || 1151 || 1150 |
| 1153 || 1152 || 1151 || 1150 |
| 1153 || 1152 || 1151 || 1150 |def _mark(db: Session, e: Event, name: str, actor: User | None, *, no_free_day: bool) -> None:
| 1153 || 1152 || 1151 || 1150 |    """סימון לטיפול והודעה לבעלת האירוע. מבחן שהיה אמור לזוז ולא נמצא לו יום – הודעה דחופה (החלטה 553)."""
| 1153 || 1152 || 1151 || 1150 |    mark = f"{HOLIDAY_MARK}{name}"
| 1153 || 1152 || 1151 || 1150 |    if e.needs_attention == mark:
| 1153 || 1152 || 1151 || 1150 |        return
| 1153 || 1152 || 1151 || 1150 |    e.needs_attention = mark
| 1153 || 1152 || 1151 || 1150 |    record(db, "event", e.id, "סומן לטיפול: נופל על יום שאינו יום לימודים", actor=actor, new={"name": name})
| 1153 || 1152 || 1151 || 1150 |    body = f"{fmt_date(e.date)} כבר אינו יום לימודים. יש לקבוע מועד אחר"
| 1153 || 1152 || 1151 || 1150 |    if no_free_day:
| 1153 || 1152 || 1151 || 1150 |        body = f"{fmt_date(e.date)} כבר אינו יום לימודים, ולא נמצא יום פנוי בלי התנגשות. יש לקבוע מועד אחר"
| 1153 || 1152 || 1151 || 1150 |    elif e.type == EventType.external_exam:
| 1153 || 1152 || 1151 || 1150 |        body += " בתיאום עם הגוף החיצוני"
| 1153 || 1152 || 1151 || 1150 |    notify(db, e.owner, "calendar_holiday", f"{e.title} נופל על {name}", body=body, link=f"/events/{e.id}",
| 1153 || 1152 || 1151 || 1150 |           channels=("in_app", "email") if no_free_day else ("in_app", "digest"), urgent=no_free_day,
| 1153 || 1152 || 1151 || 1150 |           group_key=f"calendar-holiday-{e.id}")
| 1153 || 1152 || 1151 || 1150 |
| 1153 || 1152 || 1151 || 1150 |
| 1153 || 1152 || 1151 || 1150 |def _marked_candidates(db: Session, days: list[date]) -> list[Event]:
| 1153 || 1152 || 1151 || 1150 |    """אירועים עתידיים בימים האלה, שעוד יכולים להתקיים (כל הסוגים: אירוע לא חל ביום שאינו יום לימודים, §5.1)."""
| 1153 || 1152 || 1151 || 1150 |    if not days:
| 1153 || 1152 || 1151 || 1150 |        return []
| 1153 || 1152 || 1151 || 1150 |    return db.query(Event).filter(Event.date.in_(days), Event.date >= today(), Event.status.in_(SYNCED)).all()
| 1153 || 1152 || 1151 || 1150 |
| 1153 || 1152 || 1151 || 1150 |
| 1153 || 1152 || 1151 || 1150 |class _CalendarAsBefore(SchoolDays):
| 1153 || 1152 || 1151 || 1150 |    """מחשבון ימי לימודים לפי קבוצת ימי חופש נתונה – הלוח כפי שהיה לפני השינוי. סופר יום-יום."""
| 1153 || 1152 || 1151 || 1150 |
| 1153 || 1152 || 1151 || 1150 |    def __init__(self, off: set[date]):  # noqa: D107 – בלי db: לא נטען מהמסד
| 1153 || 1152 || 1151 || 1150 |        self.off = {}
| 1153 || 1152 || 1151 || 1150 |        self._off_dates = off
| 1153 || 1152 || 1151 || 1150 |        self._dates = []
| 1153 || 1152 || 1151 || 1150 |        self._ordinal = {}
| 1153 || 1152 || 1151 || 1150 |
| 1153 || 1152 || 1151 || 1150 |    def is_school_day(self, d: date) -> bool:
| 1153 || 1152 || 1151 || 1150 |        return d.weekday() != SATURDAY and d not in self._off_dates
| 1153 || 1152 || 1151 || 1150 |
| 1153 || 1152 || 1151 || 1150 |
| 1153 || 1152 || 1151 || 1150 |def _affected(e: Event, changed: set[date], calendars: Iterable[SchoolDays]) -> bool:
| 1153 || 1152 || 1151 || 1150 |    """שינוי ביום c משנה את מצב החסימה בין שני מבחנים רק אם c בין שניהם ובתוך החסימה של אחד מהם,
| 1153 || 1152 || 1151 || 1150 |    לפי הלוח הישן או החדש. לכן נבדקים רק אירועים ש-c בתוך החסימה שלהם, או שחלים ביום c עצמו (החלטה 546)."""
| 1153 || 1152 || 1151 || 1150 |    if e.date in changed:
| 1153 || 1152 || 1151 || 1150 |        return True
| 1153 || 1152 || 1151 || 1150 |    for sd in calendars:
| 1153 || 1152 || 1151 || 1150 |        if e.blocked_before:
| 1153 || 1152 || 1151 || 1150 |            lo = sd.add(e.date, -e.blocked_before)
| 1153 || 1152 || 1151 || 1150 |            if any(lo <= c < e.date for c in changed):
| 1153 || 1152 || 1151 || 1150 |                return True
| 1153 || 1152 || 1151 || 1150 |        if e.blocked_after:
| 1153 || 1152 || 1151 || 1150 |            hi = sd.add(e.date, e.blocked_after)
| 1153 || 1152 || 1151 || 1150 |            if any(e.date < c <= hi for c in changed):
| 1153 || 1152 || 1151 || 1150 |                return True
| 1153 || 1152 || 1151 || 1150 |    return False
| 1153 || 1152 || 1151 || 1150 |
| 1153 || 1152 || 1151 || 1150 |
| 1153 || 1152 || 1151 || 1150 |def recompute(db: Session, dates: list[str], was_off: list[str]) -> dict:
| 1153 || 1152 || 1151 || 1150 |    """גוף המשימה `calendar.recompute` אחרי שינוי בלוח: ההתנגשויות של האירועים המושפעים לפני ואחרי,
| 1153 || 1152 || 1151 || 1150 |    וכל זוג שהתחיל להתנגש נרשם (`clashes`, source="calendar") ומודיע לבעלות שני האירועים. אידמפוטנטית."""
| 1153 || 1152 || 1151 || 1150 |    changed = {date.fromisoformat(x) for x in dates}
| 1153 || 1152 || 1151 || 1150 |    if not changed:
| 1153 || 1152 || 1151 || 1150 |        return {"checked": 0, "new_clashes": 0, "notified": 0}
| 1153 || 1152 || 1151 || 1150 |    after_sd = SchoolDays(db)
| 1153 || 1152 || 1151 || 1150 |    before_sd = _CalendarAsBefore((set(after_sd.off) - changed) | {date.fromisoformat(x) for x in was_off})
| 1153 || 1152 || 1151 || 1150 |    span = timedelta(days=2 * engine.WINDOW)
| 1153 || 1152 || 1151 || 1150 |    cache = (db.query(Event).options(selectinload(Event.participants), selectinload(Event.owner))
| 1153 || 1152 || 1151 || 1150 |             .filter(Event.status.in_(engine.ACTIVE), Event.date.between(min(changed) - span, max(changed) + span))
| 1153 || 1152 || 1151 || 1150 |             .all())
| 1153 || 1152 || 1151 || 1150 |    # גם מבחן שכבר עבר: הימים החסומים שאחריו יכולים להגיע למבחן עתידי שלא חוסם ימים בעצמו.
| 1153 || 1152 || 1151 || 1150 |    # זוג ששני המבחנים בו כבר עברו לא נרשם (החלטה 1152)
| 1153 || 1152 || 1151 || 1150 |    subjects = [e for e in cache if e.type in EXAM_TYPES and _affected(e, changed, (before_sd, after_sd))]
| 1153 || 1152 || 1151 || 1150 |    by_id = {e.id: e for e in cache}
| 1153 || 1152 || 1151 || 1150 |    now = today()
| 1153 || 1152 || 1151 || 1150 |
| 1153 || 1152 || 1151 || 1150 |    def pairs(sd: SchoolDays) -> dict[frozenset[int], tuple[Event, engine.Finding]]:
| 1153 || 1152 || 1151 || 1150 |        out: dict[frozenset[int], tuple[Event, engine.Finding]] = {}
| 1153 || 1152 || 1151 || 1150 |        for e in subjects:
| 1153 || 1152 || 1151 || 1150 |            for f in engine.check(db, engine.ProposedEvent.from_event(e), sd=sd, events_cache=cache):
| 1153 || 1152 || 1151 || 1150 |                if f.kind == engine.CLASH and f.event_id is not None:
| 1153 || 1152 || 1151 || 1150 |                    other = by_id.get(f.event_id)
| 1153 || 1152 || 1151 || 1150 |                    if e.date < now and (other is None or other.date < now):
| 1153 || 1152 || 1151 || 1150 |                        continue
| 1153 || 1152 || 1151 || 1150 |                    out.setdefault(frozenset((e.id, f.event_id)), (e, f))
| 1153 || 1152 || 1151 || 1150 |        return out
| 1153 || 1152 || 1151 || 1150 |
| 1153 || 1152 || 1151 || 1150 |    before, after = pairs(before_sd), pairs(after_sd)
| 1153 || 1152 || 1151 || 1150 |    new_clashes = notified = 0
| 1153 || 1152 || 1151 || 1150 |    for pair in sorted(after.keys() - before.keys(), key=sorted):
| 1153 || 1152 || 1151 || 1150 |        e, f = after[pair]
| 1153 || 1152 || 1151 || 1150 |        if _recorded(db, pair):
| 1153 || 1152 || 1151 || 1150 |            continue
| 1153 || 1152 || 1151 || 1150 |        db.add(Clash(event_id=e.id, existing_event_id=f.event_id, kind=engine.CLASH, subkind=f.subkind,
| 1153 || 1152 || 1151 || 1150 |                     student_ids=f.student_ids, source="calendar"))
| 1153 || 1152 || 1151 || 1150 |        new_clashes += 1
| 1153 || 1152 || 1151 || 1150 |        other = by_id[f.event_id]  # type: ignore[index]
| 1153 || 1152 || 1151 || 1150 |        lo, hi = sorted(pair)
| 1153 || 1152 || 1151 || 1150 |        for mine, theirs in ((e, other), (other, e)) if e.owner_id != other.owner_id else ((e, other),):
| 1153 || 1152 || 1151 || 1150 |            notify(db, mine.owner, "calendar_clash", f"שינוי בלוח המוסד יצר התנגשות: {mine.title}",
| 1153 || 1152 || 1151 || 1150 |                   body=f"{mine.title} ({fmt_date(mine.date)}) מול {theirs.title} ({fmt_date(theirs.date)}) · "
| 1153 || 1152 || 1151 || 1150 |                        f"{len(f.student_ids)} תלמידות",
| 1153 || 1152 || 1151 || 1150 |                   link=f"/events/{mine.id}", channels=("in_app", "digest"), group_key=f"calendar-clash-{lo}-{hi}")
| 1153 || 1152 || 1151 || 1150 |            notified += 1
| 1153 || 1152 || 1151 || 1150 |    return {"checked": len(subjects), "new_clashes": new_clashes, "notified": notified}
| 1153 || 1152 || 1151 || 1150 |
| 1153 || 1152 || 1151 || 1150 |
| 1153 || 1152 || 1151 || 1150 |def _recorded(db: Session, pair: frozenset[int]) -> bool:
| 1153 || 1152 || 1151 || 1150 |    a, b = sorted(pair)
| 1153 || 1152 || 1151 || 1150 |    return db.query(Clash).filter(
| 1153 || 1152 || 1151 || 1150 |        Clash.source == "calendar", Clash.resolved.is_(False),
| 1153 || 1152 || 1151 || 1150 |        ((Clash.event_id == a) & (Clash.existing_event_id == b)) |
| 1153 || 1152 || 1151 || 1150 |        ((Clash.event_id == b) & (Clash.existing_event_id == a))).first() is not None
