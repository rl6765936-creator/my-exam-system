"""התנגשויות בטופס האירוע (Issue #150, E3; טכנולוגי §10.2 "conflicts").

- POST /conflicts/check – בדיקה בלי לשמור (תצוגת השפעה, טכנולוגי §10.1): אותו קלט כמו POST /events, ואותה
  "תצוגת התנגשות" (services/create_flow.report). משמש את הבדיקה החוזרת אחרי בחירת מועד חלופי.
- GET /conflicts/load-map – הלוח הצבוע לחודש, למשתתפות שבטופס או לאירוע קיים (גם שינוי תאריך).
- POST /conflicts/find-day – "מצאי לי יום" בטופס יצירת המבחן (U4, #409): עד שלושה ימים פנויים בטווח, בלי
  בינה מלאכותית. אותן הרשאות כמו /conflicts/check (בעלת האירוע, תחום האחריות, מזכירה בשם מרכזת).

הרשאות: מרכזות ומזכירות (WORKERS). הבדיקה – כמו יצירה: בעלת האירוע ותחום האחריות שלה. הלוח הצבוע מחזיר
רק ניקוד ומספרים, בלי שמות; עם event_id – רק מי שמנהלת את האירוע.
"""
import re
from datetime import date, timedelta
from datetime import time as Time
from typing import Literal

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import EventType, GroupType, User
from ..security import WORKERS, bad, require_roles
from ..clock import today
from ..services import app_settings
from ..services import clash as engine
from ..services import create_flow
from ..services import events as svc
from ..services.groups import participant_ids
from .events import EventIn, _get_event, _manage, _owner_for, _resolve_owner, _validate_scope

router = APIRouter()


class CheckIn(EventIn):
    event_id: int | None = None  # עריכה של אירוע קיים: לא מתנגש בעצמו, והבעלות שלו


@router.post("/conflicts/check")
def conflicts_check(body: CheckIn, user: User = Depends(require_roles(*WORKERS)), db: Session = Depends(get_db)):
    """בדיקת התנגשויות ועומס לאירוע מוצע, בלי לשמור דבר."""
    if body.event_id:
        e = _get_event(db, body.event_id)
        _manage(db, user, e)  # כולל נראות טיוטה (_visible)
        owner = e.owner
    else:
        owner, _ = _resolve_owner(db, user, body)
    data = svc.normalize_fields(body.model_dump())
    _validate_scope(db, owner, body)
    svc.check_school_day(db, body.type, body.date)
    ids = create_flow.form_participants(db, body.group_type, body.group_id, body.exclude_ids, body.add_ids)
    p = engine.ProposedEvent(date=body.date, student_ids=ids, type=body.type, blocked_before=data["blocked_before"],
                             blocked_after=data["blocked_after"], event_id=body.event_id, time=body.time,
                             duration_minutes=data.get("duration_minutes"))
    return create_flow.report(db, owner, p, engine.check(db, p))


MONTH = re.compile(r"^(\d{4})-(0[1-9]|1[0-2])$")


@router.get("/conflicts/load-map")
def load_map(month: str, group_type: GroupType | None = None, group_id: int | None = None,
             exclude_ids: list[int] = Query(default=[]), add_ids: list[int] = Query(default=[]),
             participants: str | None = None, event_id: int | None = None, type: EventType | None = None,
             blocked_before: int = 0, blocked_after: int = 0, time: Time | None = None,
             duration_minutes: int | None = None, exclude_event_id: int | None = None,
             user: User = Depends(require_roles(*WORKERS)), db: Session = Depends(get_db)):
    """לוח עומס צבוע לחודש (YYYY-MM). המשתתפות: participants (מזהים מופרדים בפסיק), או אירוע קיים
    (event_id – בלי האירוע עצמו), או קבוצה עם exclude_ids / add_ids כמו בטופס. type וימים חסומים – כדי לסמן
    בכל יום מה יקרה אם האירוע ייקבע בו (expected).
    exclude_event_id: עריכה של אירוע קיים לפי המשתתפות שבטופס – האירוע עצמו לא נספר בעומס, כמו ב-/conflicts/check
    (FIX67, החלטה 1376). רק מי שמנהלת אותו."""
    m = MONTH.match(month)
    if not m:
        bad("חודש לא תקין (YYYY-MM)")
    start = date(int(m.group(1)), int(m.group(2)), 1)
    end = (start + timedelta(days=32)).replace(day=1) - timedelta(days=1)
    exclude_events: set[int] = set()
    # FIX68 (#352): מזהה שלא נכנס ל-integer של המסד – 400, ולא 500 מהשאילתה
    if any(not 0 < x <= engine.MAX_ID for x in [*exclude_ids, *add_ids]):
        bad("רשימת משתתפות לא תקינה")
    if exclude_event_id:
        edited = _get_event(db, exclude_event_id)
        _manage(db, user, edited)  # כולל נראות טיוטה (_visible)
        exclude_events.add(edited.id)
    if participants:
        try:
            ids = {int(x) for x in participants.split(",") if x.strip()}
        except ValueError:
            bad("רשימת משתתפות לא תקינה")
        if any(not 0 < x <= engine.MAX_ID for x in ids):
            bad("רשימת משתתפות לא תקינה")
    elif event_id:
        e = _get_event(db, event_id)
        _manage(db, user, e)  # כולל נראות טיוטה (_visible)
        ids = participant_ids(e)
        exclude_events.add(e.id)
        if type is None:
            type, blocked_before, blocked_after = e.type, e.blocked_before, e.blocked_after
            time, duration_minutes = e.time, e.duration_minutes
    elif group_type:
        ids = create_flow.form_participants(db, group_type, group_id, exclude_ids, add_ids)
    else:
        ids = set()
    days = create_flow.load_map(db, start, end, ids, event_type=type, blocked_before=max(blocked_before, 0),
                                blocked_after=max(blocked_after, 0), exclude_event_ids=exclude_events, time=time,
                                duration_minutes=duration_minutes if duration_minutes and duration_minutes > 0 else None)
    return {"month": month, "students": len(ids), "days": days}


# ---------------- "מצאי לי יום" (U4, Issue #409) ----------------

Weekday = Literal["sun", "mon", "tue", "wed", "thu", "fri"]
WEEKDAY_NUM = {v: k for k, v in app_settings.PY_WEEKDAY.items()}  # "sun" → 6 (date.weekday())
PART_TIME_KEY = {"morning": "find_day.morning_time", "afternoon": "find_day.afternoon_time"}


class FindDayIn(BaseModel):
    """השדות מהטופס (קבוצה, מקצוע, סוג, ימים חסומים, משך, בשם מי) ומה שנבחר בחלונית."""
    type: EventType
    subject_id: int | None = None
    group_type: GroupType
    group_id: int | None = None
    exclude_ids: list[int] = []
    add_ids: list[int] = []
    on_behalf_of: int | None = None
    blocked_before: int | None = None
    blocked_after: int | None = None
    duration_minutes: int | None = None
    exclude_event_id: int | None = None  # עריכה של אירוע קיים: הוא עצמו לא נספר (כמו FIX67)
    period: Literal["this_week", "next_week", "two_weeks", "month", "custom"] = "two_weeks"
    start: date | None = None  # period=custom
    end: date | None = None
    skip_weekdays: list[Weekday] = []  # ימים שלא מתאימים
    part_of_day: Literal["any", "morning", "afternoon"] = "any"


def _part_time(part: str) -> Time | None:
    """שעת ההתחלה של חלק היום מההגדרות (החלטה 1543). "לא משנה" – בלי שעה."""
    key = PART_TIME_KEY.get(part)
    if key is None:
        return None
    h, m = (int(x) for x in str(app_settings.get(key)).split(":"))
    return Time(h, m)


@router.post("/conflicts/find-day")
def find_day(body: FindDayIn, user: User = Depends(require_roles(*WORKERS)), db: Session = Depends(get_db)):
    """עד שלושה ימים פנויים בטווח, עם עומס והסבר מהנתונים (החלטות 1542–1546). לא שומר כלום.

    הרשאות כמו /conflicts/check: מרכזת – לקבוצה ולמקצוע שבתחום שלה; מזכירה – בשם מרכזת (on_behalf_of);
    אירוע שנערך (exclude_event_id) – רק מי שמנהלת אותו, והיא בעלת האירוע. קבוצה מחוץ לתחום: 403."""
    exclude: set[int] = set()
    if body.exclude_event_id:
        if not 0 < body.exclude_event_id <= engine.MAX_ID:
            bad("אירוע לא תקין")
        e = _get_event(db, body.exclude_event_id)
        _manage(db, user, e)  # כולל נראות טיוטה (_visible)
        owner = e.owner
        exclude.add(e.id)
    else:
        owner, _ = _owner_for(db, user, body.on_behalf_of)
    if any(not 0 < x <= engine.MAX_ID for x in [*body.exclude_ids, *body.add_ids]):
        bad("רשימת משתתפות לא תקינה")
    _validate_scope(db, owner, body)
    try:
        start, end = create_flow.find_day_range(body.period, today(), body.start, body.end)
    except ValueError as err:
        bad(str(err))
    ids = create_flow.form_participants(db, body.group_type, body.group_id, body.exclude_ids, body.add_ids)
    time = _part_time(body.part_of_day)
    out = create_flow.find_day(
        db, start, end, ids, event_type=body.type, blocked_before=max(body.blocked_before or 0, 0),
        blocked_after=max(body.blocked_after or 0, 0), exclude_event_ids=exclude,
        skip_weekdays={WEEKDAY_NUM[w] for w in body.skip_weekdays}, time=time,
        duration_minutes=body.duration_minutes if body.duration_minutes and body.duration_minutes > 0 else None)
    out["time"] = time.strftime("%H:%M") if time else None
    return out
