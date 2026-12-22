"""אירועי מערכת בין מודולים (אפיון טכנולוגי §2.3).

בתוך אותו תהליך ובאותה טרנזקציה: `publish` מריץ את כל המאזינים מיד, על אותו `db`, לפני ה-commit
של מי ששלח. הפונקציה לא תופסת שגיאות, ולכן מאזין שנכשל מפיל את כל הפעולה וה-session מתבטל (rollback).

שימוש:
    @bus.subscribe(bus.AttendanceListApproved)
    def _on_list_approved(db, ev: bus.AttendanceListApproved): ...

    bus.publish(db, bus.AttendanceListApproved(event=e, results=res, actor=user))

כל אירוע הוא מחלקה עם שדות קבועים ("חוזה" בין השולח למאזינים, UML §17 #1),
גם אם עוד אף אחד לא מאזין לו.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date
from typing import TYPE_CHECKING, Any, Callable, TypeVar

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

    from ..models import (
        AttendanceResult, AttStatus, Debt, Event, MakeupRequest, MakeupSlot, PostponeRequest, Student, User,
    )


@dataclass(frozen=True)
class SystemEvent:
    """בסיס לכל אירועי המערכת."""


@dataclass(frozen=True)
class EventPublished(SystemEvent):
    """events → notifications: התראה לתלמידות המשתתפות (חוץ מייבוא)."""
    event: Event
    actor: User | None = None
    notify_students: bool = True


@dataclass(frozen=True)
class AttendanceListApproved(SystemEvent):
    """attendance → makeups: חובה לכל "נעדרה" / "לא עברה"."""
    event: Event
    results: list[AttendanceResult]
    actor: User | None = None


@dataclass(frozen=True)
class AttendanceStatusCorrected(SystemEvent):
    """attendance → makeups: תיקון סטטוס אחרי אישור הרשימה (ביטול או יצירת חובה)."""
    event: Event
    result: AttendanceResult
    old_status: AttStatus
    actor: User | None = None


@dataclass(frozen=True)
class PostponementApproved(SystemEvent):
    """postponements → makeups, attendance: חובה בעילה "דחייה מאושרת"; "נדחה באישור"."""
    request: PostponeRequest
    actor: User | None = None


@dataclass(frozen=True)
class PostponementCancelled(SystemEvent):
    """changes → attendance: בקשת דחייה שאושרה בוטלה כי המבחן זז לתאריך אחר; "נדחה באישור" חוזר ל"טרם הוזן"."""
    request: PostponeRequest
    actor: User | None = None


@dataclass(frozen=True)
class EventDateChanged(SystemEvent):
    """changes → conflicts, notifications, makeups."""
    event: Event
    old_date: date
    new_date: date
    reason: str | None = None
    actor: User | None = None


@dataclass(frozen=True)
class EventCancelled(SystemEvent):
    """changes → conflicts, notifications, makeups."""
    event: Event
    reason: str
    actor: User | None = None


@dataclass(frozen=True)
class InstitutionCalendarChanged(SystemEvent):
    """calendar → conflicts: חישוב מחדש של ימים חסומים והתנגשויות.

    before: לא בשימוש מאז E7 (הבדיקה מחדש במשימת הרקע `calendar.recompute`); נשאר לתאימות.
    added_off: ימים שנוספו כחופשה או חג, כזוגות (תאריך, שם).
    was_off: הימים מתוך dates שהיו בלוח (חג או חופשה) לפני השינוי – כדי לשחזר את הלוח הקודם (E7).
    auto_move: False = מבחן פנימי שנפל על יום חדש בלוח רק מסומן לטיפול ולא זז (ייבוא הלוח מאקסל, U15, החלטה 1661).
    """
    dates: list[date]
    before: dict[int, set] = field(default_factory=dict)
    added_off: list[tuple[date, str]] = field(default_factory=list)
    actor: User | None = None
    was_off: list[date] = field(default_factory=list)
    auto_move: bool = True


@dataclass(frozen=True)
class GroupMembershipChanged(SystemEvent):
    """core → events: עדכון משתתפות באירועים עתידיים. joined/left: זוגות (סוג קבוצה, מזהה)."""
    student: Student
    joined: list[tuple[str, int]]
    left: list[tuple[str, int]]
    actor: User | None = None
    graduated: bool = False  # העזיבה היא מעבר לבוגרת (ט120): רק נוסח ההודעה וההיסטוריה משתנה


@dataclass(frozen=True)
class MakeupResultEntered(SystemEvent):
    """makeups → attendance: תוצאת ההשלמה. result: passed / failed / no_show."""
    request: MakeupRequest
    result: str
    actor: User | None = None


@dataclass(frozen=True)
class DutyClosed(SystemEvent):
    """makeups → graduates: בדיקה אם לבוגרת נסגרו כל החובות."""
    debt: Debt
    actor: User | None = None


@dataclass(frozen=True)
class DutyCreated(SystemEvent):
    """makeups (חובות) → makeups/placement: נוצרה חובת השלמה. בעילה "לא עברה" – שיבוץ אוטומטי ליום ההשלמה
    הבא בתור (M4, הצעה §4). נשלח מ-makeup.create_debt, בכל מקום שיוצר חובה (גם U1)."""
    debt: Debt
    actor: User | None = None


@dataclass(frozen=True)
class MakeupSessionPublished(SystemEvent):
    """מועדי השלמה → makeups/placement: פורסם יום השלמה חדש. מי שלא עברה ועוד לא שובצה (אין יום מתאים)
    משובצת אליו אוטומטית (M4)."""
    slot: MakeupSlot
    actor: User | None = None


ALL_EVENTS: tuple[type[SystemEvent], ...] = (
    EventPublished, AttendanceListApproved, AttendanceStatusCorrected, PostponementApproved, EventDateChanged,
    EventCancelled, InstitutionCalendarChanged, GroupMembershipChanged, MakeupResultEntered, DutyClosed,
    DutyCreated, MakeupSessionPublished, PostponementCancelled,
)

Handler = Callable[["Session", Any], None]
H = TypeVar("H", bound=Handler)

_subs: dict[type[SystemEvent], list[Handler]] = defaultdict(list)


def subscribe(event_type: type[SystemEvent]) -> Callable[[H], H]:
    """דקורטור לרישום מאזין. המאזין מקבל (db, ev)."""
    if not (isinstance(event_type, type) and issubclass(event_type, SystemEvent)):
        raise TypeError(f"not a system event: {event_type!r}")

    def deco(fn: H) -> H:
        _subs[event_type].append(fn)
        return fn
    return deco


def publish(db: Session, ev: SystemEvent) -> None:
    """שליחת אירוע: כל המאזינים רצים עכשיו, באותה טרנזקציה. שגיאה במאזין עוברת הלאה לשולח."""
    if not isinstance(ev, SystemEvent):
        raise TypeError(f"not a system event: {ev!r}")
    for fn in list(_subs[type(ev)]):
        fn(db, ev)


def listeners(event_type: type[SystemEvent]) -> list[Handler]:
    return list(_subs[event_type])
