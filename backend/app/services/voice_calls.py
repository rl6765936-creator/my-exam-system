"""צינתוק לפני מבחן השלמה (M6, Issue #159; עסקי §7.1.6 ו-§7.2.3, טכנולוגי §4.6, §5.7 ו-§6).

הישות: `VoiceCall` (תלמידה, תאריך שליחה, סטטוס, מי ביטלה) ופריטים (`VoiceCallItem`) – מבחן אחד לכל פריט.
צינתוק אחד ביום לתלמידה: מבחן חדש מצטרף לשיחה המתוכננת שלה רק כשהשיחה שלו יוצאת באותו יום, והשיחה יוצאת ברגע
המוקדם מבין המבחנים; מבחן שהצינתוק שלו ביום אחר מקבל שיחה משלו (החלטות 1101, 1105; האינדקס הייחודי החלקי במסד חוסם
שתי שיחות מתוכננות באותו יום). מועד השליחה בפועל – `send_at`: שעה שנופלת בשבת או בחג זזה למוצאיהם, שעה אחרי
`rest.end_time` (`voice.after_rest_delay_minutes`, החלטות 1100, 1107). צינתוק שהוחמץ יוצא ברגע שאפשר, בין
`voice.window_start` (07:00) לחצות, כל עוד המבחן לא התחיל; אחרת הוא פג (החלטות 1103, 1106).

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
from .rest_days import MAX_RUN, closes_at, is_rest_time, last_open_day_before, reopens_at
from .school_calendar import SchoolDays, school_year_bounds
from .util import fmt_date, fmt_date_heb, fmt_time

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
    send_t = _hhmm("voice.send_time")
    for _ in range(MAX_RUN):
        if not is_rest_time(db, datetime.combine(d, send_t)):
            break
        d = last_open_day_before(db, d - timedelta(days=1))
    return d


def _days_before(sd: SchoolDays, slot_date: date, days: int) -> date:
    """N ימי לימודים לפני המועד (החלטה 723). אם בין יום הלימודים הזה למועד יש יותר מסוף שבוע רגיל – יום שאינו
    יום לימודים ואינו שישי או שבת, כלומר חופשה או חג – הצינתוק יוצא בסוף החופשה: N ימים קלנדריים לפני המועד,
    ולא לפני היציאה לחופשה (החלטה 1102). שבת או חג באותו יום מטופלים אחר כך ב-`_open_day_hook`."""
    prev = sd.add(slot_date, -days)
    gap = (prev + timedelta(days=i) for i in range(1, (slot_date - prev).days))
    if any(g.weekday() not in (4, 5) and not sd.is_school_day(g) for g in gap):
        return slot_date - timedelta(days=days)
    return prev


def _after_rest_delay() -> timedelta:
    return timedelta(minutes=int(app_settings.get("voice.after_rest_delay_minutes")))


def _moment(db: Session, send_date: date, morning: bool) -> tuple[datetime, bool]:
    """הרגע שבו שיחה של יום `send_date` יוצאת, ואם הוא זז למוצאי שבת או חג. השעה היא `voice.morning_send_time`
    או `voice.send_time`; אם היא נופלת בזמן מנוחה – `voice.after_rest_delay_minutes` (שעה) אחרי שהמערכת נפתחת,
    כלומר 22:00 כש-`rest.end_time` = 21:00 (החלטות 1100, 1107). אם זה כבר אחרי חצות – למחרת ב-`voice.window_start`
    (07:00), כי לא מתקשרים אחרי חצות (החלטה 1106); אז הדגל השני False, כי זה כבר לא "מוצאי שבת"."""
    at = datetime.combine(send_date, _hhmm("voice.morning_send_time" if morning else "voice.send_time"))
    reopen = reopens_at(db, at)
    if reopen is None:
        return at, False
    late = reopen + _after_rest_delay()
    if late.date() == reopen.date():
        return late, True
    return max(late, datetime.combine(reopen.date() + timedelta(days=1), _hhmm("voice.window_start"))), False


def send_at(db: Session, call: VoiceCall) -> datetime:
    """מועד השליחה בפועל של שיחה (לתצוגה, להתראה למרכזת ולשליחה): גם שיחה שיום השליחה שלה נפל בשבת או בחג
    (למשל ששובצה ביום שישי) מוצגת במועד שבו היא יוצאת – מוצאי השבת או החג (החלטה 1100)."""
    return _moment(db, call.send_date, call.send_morning)[0]


def call_send_date(db: Session, slot_date: date, pref: CallPref) -> tuple[date, bool]:
    """תאריך השליחה ואם היא בבוקר. "יום לפני" ו"יומיים לפני" נספרים בימי לימודים (N ימי לימודים לפני), אבל
    למועד שאחרי חופשה – בסוף החופשה (`_days_before`, החלטה 1102). משם ליום הפתוח שבו `voice.send_time` אינה
    בזמן מנוחה (`_open_day_hook`): למועד ביום ראשון הצינתוק יוצא ביום חמישי, לא בשבת ולא בערב שבת אחרי הסגירה
    (החלטה 930). לא לפני היום; וכשהיום כבר אחרי הסגירה (שיבוץ ביום שישי) – במוצאי השבת או החג (החלטה 1100)."""
    sd = SchoolDays(db)
    if pref == CallPref.morning:
        return slot_date, True
    days = 2 if pref == CallPref.two_days else 1
    send = max(_open_day_hook(db, _days_before(sd, slot_date, days)), today())
    actual = _moment(db, send, False)[0]
    # נשמר התאריך שבו השיחה יוצאת בפועל (מוצאי שבת), אלא אם הרגע עבר את חצות: אז נשמר היום שממנו הוא נגזר,
    # כדי ש-send_at יחשב שוב את אותו רגע (07:00 למחרת) ולא את voice.send_time של אותו יום (החלטה 1107)
    return (actual.date() if _moment(db, actual.date(), False)[0] == actual else send), False


def _coordinator_allows(db: Session, mr: MakeupRequest) -> bool:
    """הגדרה אישית של מרכזת המקצוע (#185): צינתוק לפני השלמה דלוק או כבוי. בלי מרכזת – לפי ברירת המחדל."""
    from .makeup import subject_coordinator
    coord = subject_coordinator(db, mr.debt)
    return True if coord is None else coordinator_prefs.voice_before_makeup(db, coord)


def _pref_of(mr: MakeupRequest) -> CallPref:
    if mr.debt.student.status == StudentStatus.graduate and mr.call_pref == CallPref.none:
        return CallPref.one_day  # בוגרת: צינתוק יום לפני (עסקי §7.2.5)
    return mr.call_pref


def _set_send(db: Session, call: VoiceCall, send: date, morning: bool, action: str, **extra: object) -> None:
    """מעבירה שיחה מתוכננת למועד אחר. המרכזות שכבר קיבלו התראה עם המועד הקודם מקבלות התראה מעודכנת, וזמן
    ביטול מחדש (החלטה 722)."""
    old = {"send_date": call.send_date, "morning": call.send_morning}
    call.send_date, call.send_morning = send, morning
    record(db, "call", call.id, action, old=old, new={"send_date": send, "morning": morning, **extra})
    if call.coordinator_notified_at is not None:
        # ההתראה הקודמת מסומנת "טופל" ובמקומה תצא התראה מעודכנת (החלטות 925 ב, 1104)
        mark_handled(db, "voice_call", call.id, None, kind=ALERT_KIND)
        call.coordinator_notified_at = None


def _send_day(at: datetime) -> date:
    """היום שבו שיחה עם הרגע `at` יוצאת בפועל: היום של `at`, ואם הוא כבר עבר (צינתוק שהוחמץ) – היום, כי היא יוצאת
    ברגע שאפשר (החלטה 1106). לפי זה מחליטים אם מבחנים מצטרפים לאותה שיחה (החלטה 1105)."""
    return max(at, now()).date()


def _resync(db: Session, call: VoiceCall) -> None:
    """מבחן יצא משיחה משותפת (בוטל, הוזז, המרכזת ביטלה או כיבתה): השיחה עוברת לרגע המוקדם מבין המבחנים שנשארו
    בה (כולם באותו יום, החלטה 1105), כדי שלא תצא מוקדם מדי בגלל מבחן שכבר לא בה – למשל בבוקר במקום אחר
    הצהריים. רק לשיחה שעוד לא הגיע זמנה (החלטה 1101)."""
    if call.kind != VoiceCallKind.reminder or call.status != PLANNED or send_at(db, call) <= now():
        return
    wanted = [call_send_date(db, i.request.slot.date, _pref_of(i.request)) for i in call.items
              if not i.cancelled and i.request is not None and i.request.slot is not None
              and _pref_of(i.request) != CallPref.none]
    if not wanted:
        return
    send, morning = min(wanted, key=lambda w: _moment(db, w[0], w[1])[0])
    new, cur = _moment(db, send, morning)[0], send_at(db, call)
    # רק בתוך אותו יום (בוקר ← אחר הצהריים): כל המבחנים בשיחה יוצאים באותו יום (1105), ותאריך אחר נובע רק מכך
    # ש-call_send_date מחושב שוב מהיום (למשל שיחה של 07:00 אחרי מוצאי שבת מאוחרים, 1107) – לא דוחים אליו
    if new > cur and new.date() == cur.date():
        _set_send(db, call, send, morning, "מועד הצינתוק נדחה (מבחן יצא מהשיחה)")


def schedule_call(db: Session, mr: MakeupRequest) -> VoiceCall | None:
    """יוצרת (או מצרפת לשיחה קיימת) את הצינתוק של בקשה משובצת. לא יוצרת כשהצינתוק כבוי: בקשה בלי העדפה
    ("בלי תזכורת" כברירת מחדל), מרכזת שכיבתה, יום שאין לו תאריך, או יום השלמה שהוא היום או שעבר."""
    if mr.status != MRStatus.placed or not mr.slot:
        return None
    if mr.slot.date <= today():
        return None
    student = mr.debt.student
    pref = _pref_of(mr)
    if pref == CallPref.none or not _coordinator_allows(db, mr):
        return None
    send, morning = call_send_date(db, mr.slot.date, pref)
    day = _send_day(_moment(db, send, morning)[0])
    db.flush()
    # צינתוק אחד ביום: אם לתלמידה כבר יש שיחה מתוכננת שיוצאת באותו יום, המבחן מצטרף אליה, והשיחה יוצאת ברגע
    # המוקדם מבין המבחנים שבה. בוקר ואחר הצהריים באותו יום: בוקר (החלטות 924, 1101). שיחה שיוצאת ביום אחר לא
    # נוגעים בה – המבחן מקבל שיחה משלו (ההחלטה של רות, 1105)
    planned = db.query(VoiceCall).filter_by(student_id=student.id, kind=VoiceCallKind.reminder, status=PLANNED) \
        .order_by(VoiceCall.send_date, VoiceCall.id).all()
    call = next((c for c in planned if c.send_date == send or _send_day(send_at(db, c)) == day), None)
    if call is None:
        call = VoiceCall(student_id=student.id, send_date=send, send_morning=morning)
        db.add(call)
        db.flush()
        record(db, "call", call.id, "צינתוק תוכנן", new={"send_date": send, "student_id": student.id})
    elif _moment(db, send, morning)[0] < send_at(db, call):
        _set_send(db, call, send, morning, "מועד הצינתוק הוקדם (מבחן נוסף)", request_id=mr.id)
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
    else:
        _resync(db, call)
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
    return send_at(db, call).date().isoformat() if call else None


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
    # בשיחה מוקרא רק התאריך העברי, בלי לועזי (FIX80)
    parts = [f"{i.request.debt.event.title} ב-{fmt_date_heb(i.request.slot.date)} בשעה {fmt_time(i.request.slot.time)}"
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
    at, after_rest = _moment(db, call.send_date, call.send_morning)
    when = (f"במוצאי השבת או החג, בשעה {fmt_time(at.time())}" if after_rest
            else "בבוקר" if call.send_morning or at.time() < time(12, 0) else "אחר הצהריים")
    for coord, items in by_coord.values():
        n = notify(db, coord, ALERT_KIND, f"צינתוק יוצא ל{call.student.full_name} ב{fmt_date(at.date())}",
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


def _alert_upcoming(db: Session) -> int:
    """התראה למרכזות על כל צינתוק מתוכנן שיוצא עד יום הלימודים הבא ועוד לא הותרעה. אידמפוטנטית."""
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
    return sum(1 for c in calls if c.status == PLANNED)


def plan_tomorrow(db: Session) -> dict:
    """voice.plan_tomorrow: לכל צינתוק מתוכנן שיוצא ביום הלימודים הבא (או היום, אם נוצר אחרי שהתכנון רץ) –
    התראה למרכזות. אידמפוטנטית: שיחה שכבר הותרעה לא מותרעת שוב. סוף שנה: מתכנן גם אותו."""
    return {"alerted": _alert_upcoming(db)} | plan_year_end(db)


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


def _expired(call: VoiceCall, t: datetime) -> bool:
    """צינתוק תזכורת שכל מועדי ההשלמה שלו כבר עברו (גם שעת המבחן של היום): כבר לא רלוונטי, ולא שולחים. צינתוק
    שרק הוחמץ – בגלל שבת או חג, שיבוץ או אישור מאוחר, איפוס מאוחר של זמן ההתראה או Worker שהיה למטה – עדיין
    רלוונטי, ויוצא ברגע שאפשר לפני המבחן (החלטות 1103, 1106)."""
    live = [i for i in call.items if not i.cancelled]
    if call.kind != VoiceCallKind.reminder or not live:
        return False

    def over(i: VoiceCallItem) -> bool:
        slot = i.request.slot if i.request is not None else None
        return slot is None or datetime.combine(slot.date, slot.time) <= t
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


def _in_window(t: datetime, at: datetime, after_rest: bool) -> bool:
    """שעות מותרות לשליחה: לא לפני `voice.window_start` (07:00) ולא אחרי חצות. חלון השליחה הרגיל נגמר
    ב-`voice.window_end` (21:00, החלטה 734); אחריו, עד חצות, יוצאים רק צינתוק שהוחמץ – שהרגע שלו היה עד סוף
    החלון (היום או ביום קודם) ולא יצא – וצינתוק של מוצאי שבת או חג, גם כש-`rest.end_time` ועוד שעה אחרי סוף
    החלון (ההחלטות של רות, 1106 ו-1107). מחצות עד 07:00 – ממתינים לבוקר."""
    if t.time() < _hhmm("voice.window_start"):
        return False
    end = datetime.combine(t.date(), _hhmm("voice.window_end"))
    return t <= end or after_rest or at <= end


def can_call_now(db: Session, t: datetime) -> bool:
    """האם מותר להוציא עכשיו צינתוק שאינו לפני מבחן (הודעה לכיתה, U10 #449): לא בשבת ובחג, וגם לא בשעה שאחרי
    צאתם (`voice.after_rest_delay_minutes`), ורק בחלון השעות הרגיל – בין `voice.window_start` ל-`voice.window_end`.
    אותם כללים כמו `_dispatch_one`, בלי ההרחבה עד חצות של צינתוק שהוחמץ (שהיא רק לתזכורת לפני מבחן)."""
    if is_rest_time(db, t) or is_rest_time(db, t - _after_rest_delay()):
        return False
    return _hhmm("voice.window_start") <= t.time() <= _hhmm("voice.window_end")


def _drop_disabled(db: Session, call: VoiceCall) -> None:
    """מרכזת שכיבתה את הצינתוק (#185) אחרי התכנון: המבחנים שלה יוצאים מהשיחה (החלטה 733)."""
    if call.kind != VoiceCallKind.reminder:
        return
    dropped = False
    for it in call.items:
        if it.cancelled:
            continue
        coord = item_coordinator(db, it)
        if coord is not None and not coordinator_prefs.voice_before_makeup(db, coord):
            _cancel_item(it, None, "המרכזת כיבתה צינתוק")
            dropped = True
    if dropped:
        db.flush()
        _close_if_empty(db, call, None)


def _dispatch_one(db: Session, call: VoiceCall, t: datetime, lead: timedelta, limit: int | None,
                  sent_today: int, out: dict) -> bool:
    """מטפלת בשיחה אחת. מחזירה True אם נשלחה (לספירת המכסה)."""
    _drop_disabled(db, call)
    if call.status != PLANNED:
        return False
    if _expired(call, t):
        call.status = CANCELLED
        call.cancelled_at = t
        record(db, "call", call.id, "צינתוק פג (מועד ההשלמה עבר)", new={"status": call.status})
        _close_alerts(db, call, None)
        out["expired"] += 1
        return False
    at, after_rest = _moment(db, call.send_date, call.send_morning)
    if t < at:
        return False
    if is_rest_time(db, t) or is_rest_time(db, t - _after_rest_delay()):
        out["waiting"] += 1  # לא בשבת ובחג, וגם צינתוק שהוחמץ יוצא רק שעה אחרי צאתם (החלטות 900, 1107)
        return False
    if not _in_window(t, at, after_rest):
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
    out = {"sent": 0, "failed": 0, "expired": 0, "waiting": 0, "over_limit": 0, "alerted": 0}
    limit = app_settings.get("voice.daily_limit")
    db.flush()
    sent_today = db.query(VoiceCall).filter(VoiceCall.status == SENT, VoiceCall.sent_at >= datetime.combine(
        today(), time.min)).count()
    if t.time() >= _hhmm("voice.plan_time") or closes_at(db, today()) is not None:
        # נוצר אחרי התכנון היומי: התראה כבר עכשיו (החלטה 720). בערב שבת או חג – גם לפני שעת התכנון, כדי שהצינתוק
        # יוכל לצאת במוצאי השבת (החלטה 1100)
        try:
            out["alerted"] = _alert_upcoming(db)
            db.commit()
        except Exception:  # noqa: BLE001 – תקלה בהתראה לא עוצרת את השליחה; plan_tomorrow ו-_dispatch_one מתריעות שוב
            db.rollback()
            log_.exception("voice dispatch: alerting coordinators failed")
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
