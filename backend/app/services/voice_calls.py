"""צינתוק לפני מבחן השלמה (M6, Issue #159; עסקי §7.1.6 ו-§7.2.3, טכנולוגי §4.6, §5.7 ו-§6).

הישות: `VoiceCall` (תלמידה, תאריך שליחה, סטטוס, מי ביטלה) ופריטים (`VoiceCallItem`) – מבחן אחד לכל פריט.
שיחה אחת ביום לתלמידה: שני מבחנים באותו יום נכנסים לאותה שיחה (אינדקס ייחודי חלקי במסד).

הזרימה (הצעת האפיון 18.12 §6.4: הצינתוק דלוק כברירת מחדל, יום לפני, והמרכזת מבטלת; התלמידה לא בוחרת):
1. שיבוץ של בקשה (גם אוטומטי, גם של בוגרת) ← `schedule_call` יוצרת פריט בשיחה של יום השליחה.
2. `voice.plan_tomorrow` (12:00) ← `plan_tomorrow`: התראה למרכזת על צינתוק שיוצא ביום הלימודים הבא, ובו כפתור ביטול.
3. `voice.dispatch` (כל כמה דקות) ← `dispatch`: שליחה דרך הספק (`services/voice.py`) בשעה שבהגדרות.
4. ביטול חובה, בקשה או שיבוץ (`DutyClosed` ו-`cancel_calls_for`) או שינוי של יום ההשלמה ← הצינתוק מתבטל.
ביטול של מרכזת: `cancel_by_coordinator`. לא נשלחת הודעה לתלמידה.
סוף שנה: `plan_year_end` – שיחה לתלמידה עם כל המבחנים שעוד צריך להשלים.

הערכים העסקיים (שעות, מכסה, זמן התראה) בטבלת settings, מפתחות `voice.*`.
"""
from __future__ import annotations

import logging
from datetime import date, datetime, time, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..clock import now, today
from ..models import (
    OPEN_DEBT, CallLog, CallPref, Debt, MakeupRequest, MRStatus, Notification, SchoolDay, Student, StudentStatus,
    User, VoiceCall, VoiceCallItem, VoiceCallKind, VoiceCallStatus,
)
from ..security import acting_ids
from . import app_settings, bus, coordinator_prefs, voice
from .history import record
from .notify import mark_handled, notify, secretaries
from .rest_days import last_open_day_before
from .school_calendar import SchoolDays, school_year_bounds
from .rest_days import MAX_RUN, is_rest_time
from .util import fmt_date, fmt_time

log_ = logging.getLogger("voice_calls")
PLANNED, CANCELLED, SENT, FAILED = (VoiceCallStatus.planned, VoiceCallStatus.cancelled, VoiceCallStatus.sent,
                                    VoiceCallStatus.failed)
SYSTEM_CANCEL_REASON = "השיבוץ או החובה בוטלו או שונו"
ALERT_KIND = "call_tomorrow"


# ---------------- בעלות על מבחן בשיחה ----------------

def item_coordinator(db: Session, item: VoiceCallItem) -> User | None:
    """המרכזת של מבחן בשיחה: מרכזת המקצוע, ואם אין – בעלת המבחן (`makeup.subject_coordinator`).
    בדיקת הבעלות היחידה: ממנה נקבעות ההתראה, כיבוי הצינתוק, הרשימה והביטול (החלטה 922)."""
    from .makeup import subject_coordinator
    return subject_coordinator(db, item.debt_of)


def owns_item(db: Session, ids: set[int], item: VoiceCallItem) -> bool:
    """המבחן שייך לאחת מ-ids – המרכזת ומי שהיא מחליפה כרגע (`security.acting_ids`)."""
    coord = item_coordinator(db, item)
    return coord is not None and coord.id in ids


# ---------------- התראת "יוצא מחר": פתוחה רק כשיש מה לבטל ----------------

def _open_alert_user_ids(db: Session, call: VoiceCall) -> set[int]:
    """המרכזות שיש להן התראה פתוחה (לא "טופל") על השיחה."""
    db.flush()
    rows = db.query(Notification.user_id).filter(
        Notification.ref_type == "voice_call", Notification.ref_id == call.id, Notification.kind == ALERT_KIND,
        Notification.needs_action.is_(True), Notification.handled_at.is_(None)).all()
    return {uid for (uid,) in rows if uid is not None}


def _close_alerts(db: Session, call: VoiceCall, actor: User | None) -> None:
    """שיחה שיצאה מ"מתוכננת" (נשלחה, נכשלה, בוטלה, פגה): כל ההתראות עליה מסומנות "טופל". שיחה שעוד מתוכננת:
    רק ההתראה של מרכזת שלא נשאר לה בה מבחן פעיל (החלטה 921)."""
    if call.status != PLANNED:
        mark_handled(db, "voice_call", call.id, actor, kind=ALERT_KIND)
        return
    live = set()
    for it in call.items:
        coord = None if it.cancelled else item_coordinator(db, it)
        if coord is not None:
            live.add(coord.id)
    for uid in _open_alert_user_ids(db, call) - live:
        mark_handled(db, "voice_call", call.id, actor, kind=ALERT_KIND, user_id=uid)


# ---------------- תזמון ----------------

def default_call_pref() -> CallPref:
    """ברירת המחדל לבקשה חדשה: `voice.enabled_by_default` ו-`voice.default_timing` (אותם ערכים כמו voice_timing)."""
    if not app_settings.get("voice.enabled_by_default"):
        return CallPref.none
    timing = app_settings.get("voice.default_timing")
    return CallPref(timing) if timing in {p.value for p in CallPref} - {"none"} else CallPref.one_day


def _open_day_hook(db: Session, d: date) -> date:
    """צינתוק שנופל בשבת או בחג יוצא ביום הפתוח שלפניו (שכבת שבת וחג, החלטה 900). גם יום שהשעה `voice.send_time`
    בו כבר בזמן מנוחה (ערב שבת או חג אחרי `rest.start_time`) מוחלף ביום הפתוח שלפניו, אחרת הצינתוק לא יוצא
    (החלטה 930)."""
    d = last_open_day_before(db, d)
    send_at = _hhmm("voice.send_time")
    for _ in range(MAX_RUN):
        if not is_rest_time(db, datetime.combine(d, send_at)):
            break
        d = last_open_day_before(db, d - timedelta(days=1))
    return d


def call_send_date(db: Session, slot_date: date, pref: CallPref) -> tuple[date, bool]:
    """תאריך השליחה ואם היא בבוקר. "יום לפני" ו"יומיים לפני" נספרים בימי לימודים (N ימי לימודים לפני),
    ומשם ליום הפתוח שבו `voice.send_time` אינה בזמן מנוחה (`_open_day_hook`): למועד ביום ראשון הצינתוק יוצא
    ביום חמישי, לא בשבת ולא בערב שבת אחרי הסגירה (החלטה 930). לא לפני היום."""
    sd = SchoolDays(db)
    if pref == CallPref.morning:
        return slot_date, True
    days = 2 if pref == CallPref.two_days else 1
    return max(_open_day_hook(db, sd.add(slot_date, -days)), today()), False


def _coordinator_allows(db: Session, mr: MakeupRequest) -> bool:
    """הגדרה אישית של מרכזת המקצוע (#185): צינתוק לפני השלמה דלוק או כבוי. בלי מרכזת – לפי ברירת המחדל."""
    from .makeup import subject_coordinator
    coord = subject_coordinator(db, mr.debt)
    return True if coord is None else coordinator_prefs.voice_before_makeup(db, coord)


def schedule_call(db: Session, mr: MakeupRequest) -> VoiceCall | None:
    """יוצרת (או מצרפת לשיחה קיימת) את הצינתוק של בקשה משובצת. לא יוצרת כשהצינתוק כבוי: בקשה בלי העדפה
    ("בלי תזכורת" כברירת מחדל), מרכזת שכיבתה, יום שאין לו תאריך, או יום השלמה שהוא היום או שעבר."""
    if mr.status != MRStatus.placed or not mr.slot:
        return None
    if mr.slot.date <= today():
        return None
    student = mr.debt.student
    pref = mr.call_pref
    if student.status == StudentStatus.graduate and pref == CallPref.none:
        pref = CallPref.one_day  # בוגרת: צינתוק יום לפני (עסקי §7.2.5)
    if pref == CallPref.none or not _coordinator_allows(db, mr):
        return None
    send, morning = call_send_date(db, mr.slot.date, pref)
    db.flush()
    call = db.query(VoiceCall).filter_by(student_id=student.id, send_date=send, kind=VoiceCallKind.reminder,
                                         status=PLANNED).first()
    if call is None:
        call = VoiceCall(student_id=student.id, send_date=send, send_morning=morning)
        db.add(call)
        db.flush()
        record(db, "call", call.id, "צינתוק תוכנן", new={"send_date": send, "student_id": student.id})
    elif morning and not call.send_morning:
        call.send_morning = True  # שיחה אחת ביום: בוקר גובר, אחרת התזכורת יוצאת אחרי המבחן של הבוקר (החלטה 924)
        if call.coordinator_notified_at is not None:
            # המרכזות קיבלו "אחר הצהריים": התראה מעודכנת (מחליפה את הקודמת) וזמן ביטול מחדש (החלטה 925)
            mark_handled(db, "voice_call", call.id, None, kind=ALERT_KIND)
            call.coordinator_notified_at = None
    if not any(i.request_id == mr.id and not i.cancelled for i in call.items):
        item = VoiceCallItem(request_id=mr.id)
        call.items.append(item)
        db.flush()
        coord = item_coordinator(db, item)
        if (call.coordinator_notified_at is not None and coord is not None
                and coord.id not in _open_alert_user_ids(db, call)):
            # מבחן של מרכזת שלא קיבלה התראה על השיחה: התראה וזמן ביטול גם לה (החלטה 923)
            call.coordinator_notified_at = None
    db.flush()
    return call


def _close_if_empty(db: Session, call: VoiceCall, actor: User | None) -> None:
    if call.status == PLANNED and all(i.cancelled for i in call.items):
        call.status = CANCELLED
        call.cancelled_by_id = actor.id if actor else None
        call.cancelled_at = now()
        record(db, "call", call.id, "צינתוק בוטל" + ("" if actor else " (אוטומטית)"), actor=actor,
               new={"status": call.status})
    _close_alerts(db, call, actor)


def _cancel_item(item: VoiceCallItem, actor: User | None, reason: str | None) -> None:
    item.cancelled = True
    item.cancelled_by_id = actor.id if actor else None
    item.cancelled_at = now()
    item.cancel_reason = reason


def cancel_calls_for(db: Session, mr: MakeupRequest, actor: User | None = None,
                     reason: str | None = SYSTEM_CANCEL_REASON) -> None:
    """נקודת ההרחבה לביטול צינתוק כשחובה, בקשה או שיבוץ מתבטלים או משתנים (החלטה 303). הפריט מסומן "בוטל"
    (לא נמחק), ושיחה שלא נשאר בה מבחן פעיל מסומנת "בוטלה". שיחה שכבר יצאה לא משתנה."""
    db.flush()
    items = db.query(VoiceCallItem).join(VoiceCall).filter(
        VoiceCallItem.request_id == mr.id, VoiceCallItem.cancelled.is_(False), VoiceCall.status == PLANNED).all()
    for item in items:
        _cancel_item(item, actor, reason)
    db.flush()
    for call in {i.call for i in items}:
        db.refresh(call, ["items"])
        _close_if_empty(db, call, actor)
    db.flush()


@bus.subscribe(bus.DutyClosed)
def _on_duty_closed(db: Session, ev: bus.DutyClosed) -> None:
    """חובה שנסגרה (עברה, סגירה ידנית) או בוטלה: כל צינתוק מתוכנן של הבקשות והחובה עצמה מתבטל."""
    for mr in ev.debt.requests:
        cancel_calls_for(db, mr, ev.actor)
    db.flush()
    year_end = db.query(VoiceCallItem).join(VoiceCall).filter(
        VoiceCallItem.debt_id == ev.debt.id, VoiceCallItem.cancelled.is_(False), VoiceCall.status == PLANNED).all()
    for item in year_end:
        _cancel_item(item, ev.actor, SYSTEM_CANCEL_REASON)
    db.flush()
    for call in {i.call for i in year_end}:
        db.refresh(call, ["items"])
        _close_if_empty(db, call, ev.actor)


def planned_call_date(db: Session, mr: MakeupRequest) -> str | None:
    """תאריך הצינתוק המתוכנן של בקשה (לכרטיס התלמידה), או None כשאין."""
    db.flush()
    call = db.query(VoiceCall).join(VoiceCallItem).filter(
        VoiceCallItem.request_id == mr.id, VoiceCallItem.cancelled.is_(False), VoiceCall.status == PLANNED).first()
    return call.send_date.isoformat() if call else None


# ---------------- ביטול על ידי המרכזת ----------------

def cancel_by_coordinator(db: Session, call: VoiceCall, user: User) -> list[VoiceCallItem]:
    """המרכזת מבטלת את המבחנים שלה בשיחה (`owns_item`). אם נשארו בשיחה מבחנים של מרכזת אחרת – היא תצא רק
    איתם (עסקי §7.1.6, ביטול לפי מבחן). לא מודיעים לתלמידה. מחזירה את הפריטים שבוטלו (ריק = אין לה בשיחה)."""
    ids = acting_ids(db, user)
    mine = [i for i in call.items if not i.cancelled and owns_item(db, ids, i)]
    for item in mine:
        _cancel_item(item, user, "בוטל על ידי המרכזת")
    db.flush()
    if mine:
        record(db, "call", call.id, "ביטול צינתוק", actor=user,
               new={"request_ids": [i.request_id for i in mine if i.request_id],
                    "duty_ids": [i.debt_id for i in mine if i.debt_id]})
        _close_if_empty(db, call, user)
    return mine


# ---------------- תכנון והתראה למרכזת ----------------

def call_text(call: VoiceCall) -> str:
    """הטקסט שמוקרא. תזכורת: "מחר יש לך השלמת מבחן" עם המבחנים. סוף שנה: כל מה שעוד צריך להשלים."""
    live = [i for i in call.items if not i.cancelled]
    if call.kind == VoiceCallKind.year_end:
        titles = "; ".join(i.debt_of.event.title for i in live)
        return f"שלום, מזכירות הסמינר. עוד נשארו לך מבחנים להשלים לפני סוף השנה: {titles}."
    parts = [f"{i.request.debt.event.title} ב-{fmt_date(i.request.slot.date)} בשעה {fmt_time(i.request.slot.time)}"
             for i in live]
    return "שלום, מזכירות הסמינר. תזכורת למבחן השלמה: " + "; ".join(parts) + "."


def _alert_coordinators(db: Session, call: VoiceCall) -> bool:
    """התראה (פעמון) למרכזת של כל מבחן בשיחה: "יוצא מחר", עם כפתור ביטול. אחת לכל מרכזת ושיחה: מרכזת שכבר
    יש לה התראה פתוחה על השיחה לא מקבלת שוב (מרכזת שהצטרפה לשיחה אחרי ההתראה – כן, החלטה 923)."""
    done = _open_alert_user_ids(db, call)
    by_coord: dict[int, tuple[User, list[VoiceCallItem]]] = {}
    for it in call.items:
        if it.cancelled:
            continue
        coord = item_coordinator(db, it)
        if coord is not None and coord.id not in done:
            by_coord.setdefault(coord.id, (coord, []))[1].append(it)
    for coord, items in by_coord.values():
        when = "בבוקר" if call.send_morning else "אחר הצהריים"
        n = notify(db, coord, ALERT_KIND, f"צינתוק יוצא ל{call.student.full_name} ב{fmt_date(call.send_date)}",
               body="; ".join(f"{i.request.debt.event.title} (השלמה ב{fmt_date(i.request.slot.date)})"
                              for i in items) + f". השיחה תצא {when}. אפשר לבטל לפני כן.",
               link="/coordinator/calls", channels=("in_app",), group_key=f"voice-call-{call.id}-{coord.id}",
               ref_type="voice_call", ref_id=call.id, needs_action=True, action_label="ביטול הצינתוק",
               replace=True)
        if n is not None and n.handled_at is not None:
            # התאחדה להתראה שכבר סומנה "טופל" (המרכזת ביטלה והמבחן חזר לשיחה): פתוחה שוב, עם כפתור ביטול (החלטה 925)
            n.handled_at = None
            n.handled_by_id = None
    call.coordinator_notified_at = now()
    return bool(by_coord)


def plan_tomorrow(db: Session) -> dict:
    """voice.plan_tomorrow: לכל צינתוק מתוכנן שיוצא ביום הלימודים הבא (או היום, אם נוצר אחרי שהתכנון רץ) –
    התראה למרכזות. אידמפוטנטית: שיחה שכבר הותרעה לא מותרעת שוב. סוף שנה: מתכנן גם אותו."""
    sd = SchoolDays(db)
    horizon = sd.next_school_day(today() + timedelta(days=1))
    db.flush()
    calls = db.query(VoiceCall).filter(
        VoiceCall.status == PLANNED, VoiceCall.kind == VoiceCallKind.reminder,
        VoiceCall.coordinator_notified_at.is_(None), VoiceCall.send_date <= horizon).all()
    for call in calls:
        _drop_disabled(db, call)
        if call.status == PLANNED:
            _alert_coordinators(db, call)
    return {"alerted": sum(1 for c in calls if c.status == PLANNED)} | plan_year_end(db)


# ---------------- סוף שנה ----------------

def _year_last_school_day(db: Session, day: date) -> date | None:
    start, end = school_year_bounds(day)
    return db.scalar(select(func.max(SchoolDay.date)).where(SchoolDay.date >= start, SchoolDay.date <= end))


def plan_year_end(db: Session) -> dict:
    """סוף השנה: כשנותרו `voice.year_end_school_days_before` ימי לימודים (או פחות) עד היום האחרון בלוח,
    כל תלמידה עם חובות שעוד פתוחות מקבלת שיחה אחת עם כולן. פעם אחת בשנה לתלמידה. בלי התראה למרכזת."""
    if not app_settings.get("voice.year_end_enabled"):
        return {"year_end": 0}
    last = _year_last_school_day(db, today())
    if last is None or today() > last:
        return {"year_end": 0}
    sd = SchoolDays(db)
    if today() < sd.add(last, -int(app_settings.get("voice.year_end_school_days_before"))):
        return {"year_end": 0}
    start, _end = school_year_bounds(today())
    done = {c.student_id for c in db.query(VoiceCall).filter(VoiceCall.kind == VoiceCallKind.year_end,
                                                              VoiceCall.send_date >= start).all()}
    debts = db.query(Debt).join(Student).filter(Debt.status.in_(list(OPEN_DEBT)),
                                                Student.status.in_([StudentStatus.active, StudentStatus.graduate])).all()
    by_student: dict[int, list[Debt]] = {}
    for d in debts:
        if d.student_id not in done:
            by_student.setdefault(d.student_id, []).append(d)
    for sid, ds in by_student.items():
        call = VoiceCall(student_id=sid, send_date=today(), kind=VoiceCallKind.year_end, coordinator_notified_at=now())
        db.add(call)
        for d in ds:
            call.items.append(VoiceCallItem(debt_id=d.id))
    db.flush()
    for call in db.query(VoiceCall).filter(VoiceCall.kind == VoiceCallKind.year_end,
                                           VoiceCall.send_date == today(), VoiceCall.status == PLANNED).all():
        record(db, "call", call.id, "צינתוק סוף שנה תוכנן", new={"student_id": call.student_id})
    return {"year_end": len(by_student)}


# ---------------- שליחה ----------------

def _hhmm(key: str) -> time:
    h, m = (int(x) for x in str(app_settings.get(key)).split(":"))
    return time(h, m)


def _due_time(call: VoiceCall) -> time:
    return _hhmm("voice.morning_send_time" if call.send_morning else "voice.send_time")


def _missed_for_rest(db: Session, call: VoiceCall) -> bool:
    """צינתוק תזכורת שיום השליחה שלו עבר כי שעת השליחה נפלה בשבת או בחג (נוצר לפני החלטה 930, או שובץ בערב
    שבת כשהיום הפתוח הקודם כבר עבר). הוא לא פג בשקט אלא יוצא בבוקר (`voice.morning_send_time`, החלטה 931)."""
    return (call.kind == VoiceCallKind.reminder and call.send_date < today()
            and is_rest_time(db, datetime.combine(call.send_date, _due_time(call))))


def _expired(call: VoiceCall, missed_for_rest: bool = False) -> bool:
    """צינתוק תזכורת שכל מועדי ההשלמה שלו כבר עברו (השרת היה למטה, או שנוצר מאוחר מדי): אין טעם לשלוח.
    missed_for_rest: הוחמץ בגלל שבת או חג – מועד של היום עוד לא "עבר" עד שעת המבחן (החלטה 931)."""
    live = [i for i in call.items if not i.cancelled]
    if call.kind != VoiceCallKind.reminder or not live:
        return False
    def over(i: VoiceCallItem) -> bool:
        slot = i.request.slot if i.request is not None else None
        if slot is None or slot.date < today():
            return True
        if slot.date > today():
            return False
        if missed_for_rest:
            return now().time() >= slot.time
        # המועד היום והצינתוק אינו של הבוקר (אחרי המבחן אין טעם בתזכורת)
        return not call.send_morning
    return all(over(i) for i in live)


def _fail(db: Session, call: VoiceCall, why: str) -> None:
    call.status = FAILED
    call.error = why
    st = call.student
    try:
        text = call_text(call)
    except Exception:  # noqa: BLE001 – הטקסט אולי מקור התקלה; ההתראה חייבת לצאת בכל מקרה
        text = ""
    for sec in secretaries(db):
        notify(db, sec, "call_failed", f"צינתוק לא יצא: {st.full_name}", body=f"{why}. כדאי ליצור קשר ידנית.\n{text}",
               channels=("in_app",), urgent=True, ref_type="voice_call", ref_id=call.id)
    _close_alerts(db, call, None)


def _in_window(t: datetime) -> bool:
    """חלון שעות מותר לשליחה (`voice.window_start` עד `voice.window_end`): לא מתקשרים בלילה."""
    return _hhmm("voice.window_start") <= t.time() <= _hhmm("voice.window_end")


def _drop_disabled(db: Session, call: VoiceCall) -> None:
    """מרכזת שכיבתה את הצינתוק (#185) אחרי התכנון: המבחנים שלה יוצאים מהשיחה (החלטה 733)."""
    if call.kind != VoiceCallKind.reminder:
        return
    for it in call.items:
        if it.cancelled:
            continue
        coord = item_coordinator(db, it)
        if coord is not None and not coordinator_prefs.voice_before_makeup(db, coord):
            _cancel_item(it, None, "המרכזת כיבתה צינתוק")
    db.flush()
    _close_if_empty(db, call, None)


def _dispatch_one(db: Session, call: VoiceCall, t: datetime, lead: timedelta, limit: int | None,
                  sent_today: int, out: dict) -> bool:
    """מטפלת בשיחה אחת. מחזירה True אם נשלחה (לספירת המכסה)."""
    _drop_disabled(db, call)
    if call.status != PLANNED:
        return False
    missed_for_rest = _missed_for_rest(db, call)
    if _expired(call, missed_for_rest):
        call.status = CANCELLED
        call.cancelled_at = t
        record(db, "call", call.id, "צינתוק פג (מועד ההשלמה עבר)", new={"status": call.status})
        _close_alerts(db, call, None)
        out["expired"] += 1
        return False
    if t.time() < _due_time(call) and call.send_date == today():
        return False
    if missed_for_rest and t.time() < _hhmm("voice.morning_send_time"):
        return False  # הוחמץ בגלל שבת או חג: יוצא בבוקר שאחריהם (החלטה 931)
    if not _in_window(t):
        out["waiting"] += 1
        return False
    if call.kind == VoiceCallKind.reminder:
        nobody = False
        if call.coordinator_notified_at is None:
            # נוצר אחרי התכנון היומי: קודם התראה, ושליחה רק אחרי זמן ההתראה. לא נשלחה אף התראה – אין למה לחכות (החלטה 925)
            nobody = not _alert_coordinators(db, call)
        if not nobody and call.coordinator_notified_at is not None and t < call.coordinator_notified_at + lead:
            out["waiting"] += 1
            return False
    if limit is not None and sent_today >= limit:
        out["over_limit"] += 1
        return False
    phone = call.student.phone
    if not phone:
        _fail(db, call, "אין מספר טלפון לתלמידה")
        out["failed"] += 1
        return False
    status = voice.place_call(db, phone, call_text(call), ref=f"call-{call.id}", student_id=call.student_id)
    log = db.query(CallLog).filter_by(ref=f"call-{call.id}").order_by(CallLog.id.desc()).first()
    call.provider_ref = log.provider_ref if log else None
    if status == voice.FAILED:
        call.status = FAILED  # המזכירות כבר קיבלו התראה מהספק (§5.7)
        call.error = log.error if log else None
        out["failed"] += 1
    else:
        call.status = SENT
        call.sent_at = t
        out["sent"] += 1
    record(db, "call", call.id, "צינתוק נשלח" if call.status == SENT else "צינתוק נכשל",
           new={"status": call.status})
    _close_alerts(db, call, None)
    return call.status == SENT


def dispatch(db: Session) -> dict:
    """voice.dispatch: שולחת צינתוקים שהגיע זמנם דרך הספק הפעיל, בתוך חלון השעות המותר. תזכורת נשלחת רק אחרי
    שהמרכזת הותרעה (`voice.alert_lead_minutes` לפחות), וכשהמכסה היומית (`voice.daily_limit`) לא מלאה.
    כל שיחה נשמרת (commit) מיד אחרי השליחה: כישלון בשיחה מאוחרת לא מחזיר שיחות שכבר יצאו ל"מתוכננת"
    ולא גורם לשליחה כפולה. שיחה שהטיפול בה זרק חריגה מסומנת `failed` והמזכירות מקבלות התראה. אידמפוטנטית."""
    t = now()
    out = {"sent": 0, "failed": 0, "expired": 0, "waiting": 0, "over_limit": 0}
    limit = app_settings.get("voice.daily_limit")
    db.flush()
    sent_today = db.query(VoiceCall).filter(VoiceCall.status == SENT, VoiceCall.sent_at >= datetime.combine(
        today(), time.min)).count()
    due_ids = [c.id for c in db.query(VoiceCall).filter(VoiceCall.status == PLANNED, VoiceCall.send_date <= today())
               .order_by(VoiceCall.send_date, VoiceCall.id).all()]
    lead = timedelta(minutes=int(app_settings.get("voice.alert_lead_minutes")))
    for cid in due_ids:
        call = db.get(VoiceCall, cid)
        try:
            if call is not None and _dispatch_one(db, call, t, lead, limit, sent_today, out):
                sent_today += 1
            db.commit()
        except Exception as exc:  # noqa: BLE001 – שיחה אחת לא מפילה את השאר
            db.rollback()
            log_.exception("voice dispatch failed for call %s", cid)
            call = db.get(VoiceCall, cid)
            if call is not None and call.status == PLANNED:
                _fail(db, call, f"שגיאה בשליחה: {type(exc).__name__}")
                out["failed"] += 1
            db.commit()
    return out
