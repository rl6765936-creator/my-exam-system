"""בחירת יום השלמה ושיבוץ (משימה M4, #153; הצעת האפיון 18.12 §4, §5, §6.3).

בקשה בשלב אחד: התלמידה בוחרת יום מימי ההשלמה שכוללים את המבחן שלה, וסיבה מהרשימה או סיבה חופשית.
המרכזת מאשרת ("מאושר" / "לא מאושר" / "תגשי אליי"), לפי ההגדרה האישית שלה (U2, `coordinator_prefs.approval_mode`):
- "בקשות במערכת": הבקשה מגיעה ל"בקשות ממתינות" במסך הבית שלה.
- "חובה להגיע אליה": התלמידה מגיעה, והמרכזת פותחת לפי ת"ז את הבקשות שלה (`requests_for_national_id`).

אין שלב זכאות נפרד ואין אישור שיבוץ של המזכירות (החלטות 310, 311). מצבי הבקשה:
- awaiting_eligibility = ממתינה לאישור המרכזת, עם יום וסיבה. מוצגת אצל התלמידה באפור, ולא ברשימת היום.
- placed = שובצה. awaiting_session_choice = אושרה (או לא צריכה אישור), אבל אין לה יום.
- expired = המרכזת לא אישרה עד יום לפני ההשלמה (`makeups.expire_school_days_before`): התלמידה לא באה
  (`expire_pending`, משימה יומית; FIX54, החלטה 1240). בקשה דחופה (`urgent`) – רק ביום ההשלמה עצמו (FIX65,
  החלטה 1351).

אישור נדרש רק כשהעילה "נעדרה" (החלטה 312). "לא עברה" משובצת אוטומטית ליום הבא בתור (`auto_place`, מאזין
ל-`bus.DutyCreated`), ו"דחייה מאושרת" כבר אושרה – בשתיהן בחירת יום והחלפת יום הן מיידיות.

כל מעבר סטטוס עובר דרך makeup.set_mr_status / set_debt_status (היסטוריה). אין כאן commit.
"""
from __future__ import annotations

from datetime import date, timedelta

from fastapi import HTTPException
from sqlalchemy.orm import Session

from ..clock import now, today
from ..models import (
    Availability, Debt, DebtReason, DebtStatus, MakeupRequest, MakeupSlot, MRStatus, SlotChangeRequest, SlotStatus,
    Student, User,
)
from ..security import bad, substitute_chain
from . import app_settings, bus, coordinator_prefs, postpone_details
from . import makeup_payment as payment
from .history import already_handled, handled_by_name, record
from .makeup import (
    active_request, cancel_calls_for, day_is_full, default_call_pref, schedule_call, set_debt_status, set_mr_status,
    slot_matches, slots_for, subject_coordinator,
)
from .notify import mark_handled, notify
from .school_calendar import SchoolDays
from .util import fmt_date, fmt_time

OPEN_SESSION = (SlotStatus.published, SlotStatus.changed)
OTHER_REASON = "אחר"


# ---------------- כללים ----------------

def needs_approval(debt: Debt) -> bool:
    """אישור מרכזת נדרש רק למי שלא עשתה את המבחן (הצעה §4: "בקשת השלמה"). החלטה 312."""
    return debt.reason == DebtReason.absent


def approvers(db: Session, debt: Debt, active: dict[int, Availability] | None = None) -> list[User]:
    """מרכזת המקצוע, ואם היא "לא זמינה" – גם כל שרשרת המחליפות (BR-04, החלטות 510, 1045).
    active – ההיעדרויות שכבר נטענו לכל הרשימה (security.active_availabilities, FIX76)."""
    coord = subject_coordinator(db, debt)
    if coord is None:
        return []
    return [coord] + substitute_chain(db, coord.id, active)


def approval_mode(db: Session, debt: Debt) -> str:
    """דרך האישור לפי ההגדרה האישית של מרכזת המקצוע (U2). מחליפה פועלת לפי ההגדרה של מי שהיא מחליפה."""
    coord = subject_coordinator(db, debt)
    if coord is None:
        return coordinator_prefs.APPROVAL_REQUESTS
    return coordinator_prefs.approval_mode(db, coord)


def reasons(db: Session | None = None) -> list[str]:
    """רשימת הסיבות לבחירה. אותה רשימה של בקשת הדחייה (`postponement.reasons`), כי זה אותו כפתור (החלטה 315)."""
    return list(app_settings.get("postponement.reasons", db) or [])


def reason_text(db: Session, reason: str | None, free_text: str | None) -> str:
    """סיבה מהרשימה, או טקסט חופשי. "אחר" (או סיבה שלא ברשימה בלי טקסט) מחייב טקסט."""
    reason = (reason or "").strip()
    free = (free_text or "").strip()
    if reason and reason != OTHER_REASON:
        if reason not in reasons(db):
            bad("יש לבחור סיבה מהרשימה, או לכתוב סיבה")
        return reason + (f": {free}" if free else "")
    if not free:
        bad("יש לבחור סיבה מהרשימה, או לכתוב סיבה")
    return free


def check_slot(db: Session, debt: Debt, slot: MakeupSlot | None, exclude_mr: int | None = None) -> MakeupSlot:
    """יום שאפשר לבחור: כולל את המבחן, פורסם או שונה, אחרי היום, ולא מלא (makeups.max_per_day)."""
    if slot is None:
        raise HTTPException(404, "יום ההשלמה לא נמצא")
    if not slot_matches(slot, debt) or slot.status not in OPEN_SESSION:
        bad("יום ההשלמה הזה לא כולל את המבחן")
    if slot.date <= today():
        bad("אפשר לבחור רק יום השלמה שעוד לא הגיע")
    if day_is_full(db, debt.student_id, slot.date, exclude_mr):
        bad(f"ביום הזה כבר יש לך {app_settings.get('makeups.max_per_day', db)} מבחני השלמה")
    return slot


def slot_options(db: Session, debt: Debt) -> list[dict]:
    """הימים האפשריים לחובה: רק ימים שכוללים את המבחן. יום מלא מסומן ולא ניתן לבחירה (החלטה 313)."""
    a = active_request(debt)
    exclude = a.id if a else None
    return [{"id": s.id, "date": s.date.isoformat(), "time": fmt_time(s.time),
             "full": day_is_full(db, debt.student_id, s.date, exclude), "current": bool(a and a.slot_id == s.id)}
            for s in slots_for(db, debt)]


def _when(slot: MakeupSlot) -> str:
    return f"{fmt_date(slot.date)} בשעה {fmt_time(slot.time)}"


def is_urgent(db: Session, slot: MakeupSlot | None, sd: SchoolDays | None = None) -> bool:
    """דחופה: נשארו פחות מ-`makeups.urgent_school_days` (2) ימי לימודים עד יום ההשלמה ("פחות מיומיים",
    תשובות המרכזות 20.12, ט32; החלטה 1240). ספירה בימי לימודים דרך SchoolDays, כך ששבת וחג לא נספרים (FIX6).
    between(היום, יום ההשלמה) סופר את ימי הלימודים מהיום ועד לפני יום ההשלמה."""
    if slot is None:
        return False
    return (sd or SchoolDays(db)).between(today(), slot.date) < app_settings.get("makeups.urgent_school_days", db)


def approval_deadline(db: Session, mr: MakeupRequest, sd: SchoolDays | None = None) -> date:
    """היום שבו בקשה שלא אושרה פגה, ומתחילתו כבר אי אפשר לאשר.
    בקשה רגילה: `makeups.expire_school_days_before` ימי לימודים לפני יום ההשלמה ("פגה יום לפני ההשלמה", ט31;
    החלטה 1240). 0 = יום ההשלמה עצמו. בקשה דחופה (`mr.urgent`): יום ההשלמה עצמו, כך שאפשר לאשר אותה עד אז
    (תשובות המרכזות 20.12, ט110; החלטה 1351, כמו החלטה 316)."""
    assert mr.slot is not None
    slot = mr.slot
    n = 0 if mr.urgent else app_settings.get("makeups.expire_school_days_before", db)
    return (sd or SchoolDays(db)).add(slot.date, -n) if n else slot.date


def _mark_urgent(db: Session, mr: MakeupRequest) -> None:
    """דחופה או רגילה נקבע כשהתלמידה בוחרת את היום (בהגשה או בהחלפת יום בבקשה הממתינה), ולא משתנה עם הזמן:
    אחרת כל בקשה הייתה נהיית דחופה ביום שלפני ההשלמה, ואף בקשה לא הייתה פגה יום לפני (ט110, החלטה 1351)."""
    mr.urgent = is_urgent(db, mr.slot)


def _notify_approvers(db: Session, mr: MakeupRequest, title: str) -> None:
    debt = mr.debt
    urgent = is_urgent(db, mr.slot)
    in_person = approval_mode(db, debt) == coordinator_prefs.APPROVAL_IN_PERSON
    # שם התלמידה בכל שורה: בקשות של כמה תלמידות מתאחדות לשורה אחת ביום, וכותרת כללית (החלטה 1036)
    body = f"{debt.student.full_name} · {debt.event.title}" + (f" · יום ההשלמה {_when(mr.slot)}" if mr.slot else "") + \
        (f" · סיבה: {mr.request_reason}" if mr.request_reason else "") + \
        (" · התלמידה צריכה להגיע אלייך" if in_person else "")
    for coord in approvers(db, debt):
        # בקשה רגילה: בפעמון בלבד. בסיכום היומי היא מופיעה פעם אחת, דרך הספק eligibility (החלטות 205, 1035)
        notify(db, coord, "makeup_request_new", title, body=body,
               link="/coordinator/makeup-lookup" if in_person else "/coordinator/eligibility",
               channels=("in_app", "email") if urgent else ("in_app",), urgent=urgent,
               group_key=None if urgent else f"makeup-req-{coord.id}-{today().isoformat()}",
               merged_title="בקשות השלמה חדשות")


# ---------------- שיבוץ ----------------

def _place(db: Session, mr: MakeupRequest, slot: MakeupSlot, actor: User | None, reason: str | None = None,
           approved: bool = False, typed_by: User | None = None) -> None:
    """שיבוץ סופי ליום: התלמידה מופיעה ברשימת היום, וצינתוק מתוזמן (M6 יחליט לפי ההגדרה של המרכזת).
    כשהתשלום במזכירות נדרש (`makeups.payment_required`, החלטה 1690) היא לא נרשמת: הסטטוס "אושרה, ממתינה
    לתשלום", המקום שמור לה עד המועד האחרון, בלי רשימה ובלי צינתוק, עד שהמזכירה מסמנת "שולם"."""
    mr.slot_id = slot.id
    db.flush()
    db.refresh(mr, ["slot"])
    if approved and actor is not None:
        mr.placement_approved_by_id = actor.id
        mr.placement_approved_at = now()
    if payment.gate(db, mr, slot):
        set_mr_status(db, mr, MRStatus.approved_unpaid, actor, reason, typed_by=typed_by)
        record(db, "makeup_request", mr.id,
               f"אושרה ליום השלמה {_when(slot)}, ממתינה לתשלום עד {fmt_date(mr.payment_due_at.date())}",  # type: ignore[union-attr]
               actor=actor, typed_by=typed_by, new={"session_id": slot.id, "date": slot.date,
                                                    "payment_due_at": mr.payment_due_at})
        cancel_calls_for(db, mr)
        return
    set_mr_status(db, mr, MRStatus.placed, actor, reason, typed_by=typed_by)
    record(db, "makeup_request", mr.id, f"שובצה ליום השלמה {_when(slot)}", actor=actor, typed_by=typed_by,
           new={"session_id": slot.id, "date": slot.date})
    cancel_calls_for(db, mr)
    schedule_call(db, mr)


def _notify_placed(db: Session, mr: MakeupRequest, title: str, body: str, kind: str = "assigned") -> None:
    """ההודעה לתלמידה אחרי `_place`: שובצה, או (כשהתשלום נדרש) ההשלמה אושרה וממתינה לתשלום."""
    if mr.status == MRStatus.approved_unpaid:
        payment.notify_unpaid(db, mr)
    else:
        notify(db, mr.debt.student, kind, title, body=body, link="/me/makeups")


def _new_request(db: Session, debt: Debt, status: MRStatus, actor: User | None, *, slot: MakeupSlot | None = None,
                 reason: str | None = None, action: str = "נפתחה בקשת השלמה", details: dict | None = None,
                 note: str | None = None) -> MakeupRequest:
    mr = MakeupRequest(debt_id=debt.id, attempt_no=len(debt.requests) + 1, opened_by_id=actor.id if actor else None,
                       status=status, call_pref=default_call_pref(), request_reason=reason, details=details, note=note,
                       slot_id=slot.id if slot and status == MRStatus.awaiting_eligibility else None)
    db.add(mr)
    db.flush()
    debt.requests.append(mr)
    record(db, "makeup_request", mr.id, action, actor=actor,
           new={"status": status, "attempt_no": mr.attempt_no, "session_id": mr.slot_id, "reason": reason,
                **({"details": postpone_details.summary(details)} if details else {}), **({"note": note} if note else {})})
    if debt.status == DebtStatus.open:
        set_debt_status(db, debt, DebtStatus.in_progress, actor)
    return mr


def request_makeup(db: Session, debt: Debt, slot: MakeupSlot | None, reason: str | None, free_text: str | None,
                   actor: User, details: dict | None = None, note: str | None = None) -> MakeupRequest:
    """כפתור "השלמה": יום וסיבה בשלב אחד. בעילה "נעדרה" – ממתינה לאישור המרכזת (באפור). אחרת – שובצה מיד."""
    from .makeup_requests import _check_can_open
    _check_can_open(db, debt)
    slot = check_slot(db, debt, slot)
    text = reason_text(db, reason, free_text)
    # פרטים והערה: אותו אימות כמו בבקשת דחייה, לפי תווית העילה שנבחרה (אחר/בלי סוג פרטים: הערה בלבד).
    # פרטים שלא נשלחו (לקוח ישן, שרשרת פנימית) לא נדרשים בשרת; הטופס של התלמידה והמזכירה מחייב אותם (החלטה 1680)
    clean = postpone_details.clean_details((reason or "").strip(), details) if details is not None else None
    note = postpone_details.clean_note(note)
    student = debt.student
    by_secretary = actor.student_id != student.id
    action = "נפתחה בקשת השלמה" + (" על ידי המזכירות בשם התלמידה" if by_secretary else "")  # FIX7
    if needs_approval(debt):
        mr = _new_request(db, debt, MRStatus.awaiting_eligibility, actor, slot=slot, reason=text, action=action,
                          details=clean, note=note)
        db.refresh(mr, ["slot"])
        _mark_urgent(db, mr)
        _notify_approvers(db, mr, f"בקשת השלמה: {student.full_name}")
    else:
        mr = _new_request(db, debt, MRStatus.awaiting_session_choice, actor, reason=text, action=action,
                          details=clean, note=note)
        _place(db, mr, slot, actor)
        _notify_placed(db, mr, f"שובצת להשלמה: {debt.event.title}", _when(slot))
    if by_secretary:
        notify(db, student, "makeup_request_by_secretary", "המזכירות פתחה בשמך בקשת השלמה",
               body=f"{debt.event.title} · {_when(slot)}", link="/me/makeups")
    return mr


def _not_on_or_after_placed_day(mr: MakeupRequest) -> None:
    """ביום ההשלמה או אחריו השיבוץ נעול: אחרת התלמידה נעלמת מרשימת היום שעבר,
    ואי אפשר לסמן לה "לא הגיעה" (FIX4, #204; כמו ב-withdraw)."""
    if mr.slot is not None and mr.slot.date <= today():
        bad("אי אפשר להחליף או לבטל ביום ההשלמה עצמו או אחריו")


def pick(db: Session, mr: MakeupRequest, slot: MakeupSlot | None, actor: User) -> dict:
    """בחירת יום (או החלפת יום) לבקשה פעילה. מחזיר מה קרה: placed / pending / change_requested."""
    debt = mr.debt
    if mr.status == MRStatus.approved_unpaid:
        bad("ההשלמה אושרה וממתינה לתשלום במזכירות. כדי לבחור יום אחר צריך לבטל אותה ולבקש מחדש")
    if mr.status == MRStatus.placed:
        _not_on_or_after_placed_day(mr)
    slot = check_slot(db, debt, slot, exclude_mr=mr.id)
    if mr.status == MRStatus.awaiting_session_choice:
        _place(db, mr, slot, actor)
        _notify_placed(db, mr, f"שובצת להשלמה: {debt.event.title}", _when(slot))
        return {"result": "unpaid" if mr.status == MRStatus.approved_unpaid else "placed"}
    if mr.status == MRStatus.awaiting_eligibility:
        # עוד לא אושרה: רק היום משתנה, והבקשה ממשיכה לחכות לאותה מרכזת
        if mr.slot_id == slot.id:
            bad("זה היום שכבר בחרת")
        old = mr.slot
        mr.slot_id = slot.id
        db.flush()
        db.refresh(mr, ["slot"])
        _mark_urgent(db, mr)
        record(db, "makeup_request", mr.id, "התלמידה החליפה יום בבקשה הממתינה", actor=actor,
               old={"session_id": old.id if old else None}, new={"session_id": slot.id})
        _notify_approvers(db, mr, f"בקשת השלמה – יום אחר: {debt.student.full_name}")
        return {"result": "pending"}
    if mr.status == MRStatus.placed:
        if mr.slot_id == slot.id:
            bad("זה היום שכבר שובצת אליו")
        if pending_change(db, mr):
            bad("כבר יש בקשה ממתינה להחלפת היום")
        if not needs_approval(debt):
            _move(db, mr, slot, actor, "התלמידה החליפה יום")
            return {"result": "placed"}
        cr = SlotChangeRequest(request_id=mr.id, kind="change", reason="החלפת יום", new_slot_id=slot.id)
        db.add(cr)
        db.flush()
        record(db, "makeup_request", mr.id, "בקשה להחלפת יום", actor=actor, new={"new_session_id": slot.id})
        for coord in approvers(db, debt):
            # לא דחופה: בפעמון בלבד. בסיכום היומי היא מופיעה פעם אחת, דרך הספק makeup_change (החלטות 205, 1160)
            notify(db, coord, "makeup_change_new", f"בקשה להחלפת יום השלמה: {debt.student.full_name}",
                   body=f"{debt.event.title} · מ-{_when(mr.slot)} ל-{_when(slot)}", link="/",
                   channels=("in_app", "email") if is_urgent(db, slot) else ("in_app",), urgent=is_urgent(db, slot))
        return {"result": "change_requested"}
    bad("אי אפשר לבחור יום לבקשה הזו")
    raise AssertionError  # bad זורקת


def _move(db: Session, mr: MakeupRequest, slot: MakeupSlot, actor: User | None, why: str,
          typed_by: User | None = None) -> None:
    old = mr.slot
    mr.slot_id = slot.id
    db.flush()
    db.refresh(mr, ["slot"])
    record(db, "makeup_request", mr.id, f"הוחלף יום ההשלמה: {_when(slot)}", actor=actor, typed_by=typed_by,
           old={"session_id": old.id if old else None}, new={"session_id": slot.id}, reason=why)
    cancel_calls_for(db, mr)
    schedule_call(db, mr)
    notify(db, mr.debt.student, "assigned", f"יום ההשלמה ב{mr.debt.event.title} הוחלף", body=_when(slot),
           link="/me/makeups")


def pending_change(db: Session, mr: MakeupRequest) -> SlotChangeRequest | None:
    return db.query(SlotChangeRequest).filter_by(request_id=mr.id, status="pending").first()


def withdraw(db: Session, mr: MakeupRequest, actor: User, reason: str | None) -> dict:
    """התלמידה מבטלת: בקשת החלפה שממתינה, בקשה שממתינה לאישור, או שיבוץ.
    ביטול שיבוץ שהמרכזת אישרה עובר לאישור המרכזת, והמקום משתחרר רק באישור (החלטה 317)."""
    debt = mr.debt
    cr = pending_change(db, mr)
    if cr is not None:
        cr.status = "cancelled"
        record(db, "makeup_request", mr.id, "התלמידה ביטלה את בקשת ההחלפה", actor=actor)
        return {"result": "change_withdrawn"}
    if mr.status == MRStatus.awaiting_eligibility:
        set_mr_status(db, mr, MRStatus.cancelled, actor, "התלמידה ביטלה את הבקשה")
        set_debt_status(db, debt, DebtStatus.open, actor)
        # הטיפול בבקשה הסתיים: התזכורת לא תחזור בסיכום היומי (החלטות 144, 970)
        mark_handled(db, "makeup_request", mr.id, actor, kind="eligibility_reminder")
        return {"result": "cancelled"}
    if mr.status == MRStatus.approved_unpaid:
        # עוד לא רשומה: אין מה לאשר, והמקום משתחרר מיד (החלטה 1690)
        _cancel_placed(db, mr, actor, (reason or "").strip() or "התלמידה ביטלה את ההשלמה שממתינה לתשלום")
        mr.payment_due_at = None
        return {"result": "cancelled"}
    if mr.status != MRStatus.placed or mr.slot is None:
        bad("אין שיבוץ לבטל")
    if mr.slot.date <= today():
        bad("אי אפשר לבטל ביום ההשלמה עצמו")
    if needs_approval(debt):
        text = (reason or "").strip()
        if not text:
            bad("סיבה היא שדה חובה")
        cr = SlotChangeRequest(request_id=mr.id, kind="cancel", reason=text)
        db.add(cr)
        db.flush()
        record(db, "makeup_request", mr.id, "בקשה לביטול השיבוץ", actor=actor, reason=text)
        urgent = is_urgent(db, mr.slot)
        for coord in approvers(db, debt):
            # לא דחופה: בפעמון בלבד. בסיכום היומי היא מופיעה פעם אחת, דרך הספק makeup_change (החלטות 205, 1160).
            # דחופה (`is_urgent`): גם במייל מיד, כמו בבקשה להחליף יום (FIX70, #358, החלטה 1424)
            notify(db, coord, "makeup_change_new", f"בקשה לביטול שיבוץ להשלמה: {debt.student.full_name}",
                   body=f"{debt.event.title} · {_when(mr.slot)} · {text}", link="/",
                   channels=("in_app", "email") if urgent else ("in_app",), urgent=urgent)
        return {"result": "change_requested"}
    _cancel_placed(db, mr, actor, (reason or "").strip() or "התלמידה ביטלה את השיבוץ")
    return {"result": "cancelled"}


def _cancel_placed(db: Session, mr: MakeupRequest, actor: User | None, why: str,
                   typed_by: User | None = None) -> None:
    cancel_calls_for(db, mr)
    set_mr_status(db, mr, MRStatus.cancelled, actor, why, typed_by=typed_by)
    if mr.debt.status == DebtStatus.in_progress:
        set_debt_status(db, mr.debt, DebtStatus.open, actor, typed_by=typed_by)


# ---------------- אישור המרכזת ----------------

def eligibility_handled_message(db: Session, mr: MakeupRequest) -> str:
    """בקשת השלמה שכבר לא ממתינה לאישור: מי אישרה או דחתה (FIX70, החלטה 1421). בלי החלטה (התלמידה ביטלה,
    פגה) – בלי שם."""
    if mr.eligibility_by_id is None:
        return already_handled(None)
    label = "לא אושרה" if mr.status == MRStatus.eligibility_rejected else "אושרה"
    return already_handled(handled_by_name(db, mr.eligibility_by_id, "makeup_request", mr.id), label)


CHANGE_STATUS_LABEL = {"approved": "אושרה", "rejected": "נדחתה", "cancelled": "התלמידה ביטלה", "expired": "פגה"}


def change_handled_message(db: Session, cr: SlotChangeRequest) -> str:
    """בקשה להחליף או לבטל יום שכבר טופלה: מי החליטה (FIX70, החלטה 1421)."""
    return already_handled(handled_by_name(db, cr.decided_by_id, "makeup_request", cr.request_id),
                           CHANGE_STATUS_LABEL.get(cr.status))


def decide(db: Session, mrs: list[MakeupRequest], actor: User, approve: bool, note: str | None, *,
           private: bool = False, show_note: bool = False, typed_by: User | None = None) -> None:
    """"מאושר" (גם מרוכז) או "לא מאושר" (אחת-אחת, עם נימוק – החלטה 265). באישור עם יום: שובצה.
    באישור בלי יום (היום בוטל בינתיים): אפשר לבחור יום בלי אישור נוסף. מהיום שבו הבקשה פגה – אי אפשר לאשר.
    private: הסיבה נשמרת רק בהיסטוריה (תפקיד-על, R1).
    show_note: בדחייה – התלמידה רואה את ההערה (בהודעה ובכרטיס). ברירת המחדל: לא מוצגת לה (ט29, החלטה 1240).
    typed_by: מזכירה שאישרה בשם המרכזת `actor` (R2, #241)."""
    note = (note or "").strip() or None
    if not approve:
        if note is None:
            bad("דחייה מחייבת נימוק")
        if len(mrs) != 1:
            bad("דחייה – בקשה אחת בכל פעם")
    for mr in mrs:
        if mr.status != MRStatus.awaiting_eligibility:
            raise HTTPException(409, eligibility_handled_message(db, mr))
        if approve and mr.slot is not None and approval_deadline(db, mr) <= today():
            when = "יום ההשלמה הגיע" if mr.urgent else "עבר המועד לאישור (יום לפני ההשלמה)"
            raise HTTPException(409, f"{when}. התלמידה צריכה לבחור יום אחר")
    for mr in mrs:
        mr.eligibility_by_id = actor.id
        mr.eligibility_at = now()
        mr.eligibility_note = None if private else note
        debt = mr.debt
        title = debt.event.title
        if approve:
            slot = mr.slot
            if slot is not None and slot.status in OPEN_SESSION:
                _place(db, mr, slot, actor, note, approved=True, typed_by=typed_by)
                _notify_placed(db, mr, f"בקשת ההשלמה ב{title} אושרה", f"שובצת ל-{_when(slot)}")
            else:
                mr.slot_id = None
                set_mr_status(db, mr, MRStatus.awaiting_session_choice, actor, note, typed_by=typed_by)
                notify(db, debt.student, "eligibility", f"בקשת ההשלמה ב{title} אושרה", body="אפשר לבחור יום השלמה",
                       link="/me/makeups", action_label="לבחירת יום")
        else:
            visible = show_note and not private
            mr.note_visible_to_student = visible
            set_mr_status(db, mr, MRStatus.eligibility_rejected, actor, note, typed_by=typed_by)
            if visible:
                record(db, "makeup_request", mr.id, "הערת הדחייה מוצגת לתלמידה", actor=actor,
                       new={"note_visible_to_student": True})
            if debt.status == DebtStatus.in_progress:
                set_debt_status(db, debt, DebtStatus.open, actor, typed_by=typed_by)
            # הנימוק לא נשלח לתלמידה (§12 #14), אלא אם המרכזת בחרה שהיא תראה אותו (ט29)
            notify(db, debt.student, "eligibility", f"בקשת ההשלמה ב{title} לא אושרה",
                   body=f"הערת המרכזת: {note}" if visible else "לפרטים אפשר לפנות למרכזת", link="/me/makeups")
        mark_handled(db, "makeup_request", mr.id, actor, kind="eligibility_reminder")


def see_me(db: Session, mr: MakeupRequest, actor: User) -> None:
    """"תגשי אליי": הבקשה נשארת ממתינה (ובאפור), והתלמידה מתבקשת להגיע למרכזת (החלטה 314)."""
    if mr.status != MRStatus.awaiting_eligibility:
        raise HTTPException(409, eligibility_handled_message(db, mr))
    if mr.see_me_at is not None:
        bad("כבר ביקשת שהתלמידה תגיע אלייך")
    mr.see_me_at = now()
    record(db, "makeup_request", mr.id, "המרכזת ביקשה שהתלמידה תגיע אליה", actor=actor)
    notify(db, mr.debt.student, "makeup_see_me", f"{actor.full_name} מבקשת שתגשי אליה",
           body=f"בעניין בקשת ההשלמה ב{mr.debt.event.title}", link="/me/makeups")


def decide_change(db: Session, cr: SlotChangeRequest, actor: User, approve: bool, note: str | None, *,
                  typed_by: User | None = None) -> None:
    """החלפת יום או ביטול של שיבוץ מאושר. באישור: המקום הקודם משתחרר. בדחייה: השיבוץ נשאר.
    typed_by: מזכירה שאישרה בשם המרכזת `actor` (R2, #241)."""
    if cr.status != "pending":
        raise HTTPException(409, change_handled_message(db, cr))
    mr = cr.request
    if mr.status != MRStatus.placed:
        raise HTTPException(409, "השיבוץ כבר לא בתוקף, ואין מה לאשר")  # למשל: כבר הוזנה תוצאה (FIX5)
    note = (note or "").strip() or None
    if approve:
        _not_on_or_after_placed_day(mr)
    if approve and cr.kind == "change":
        check_slot(db, mr.debt, cr.new_slot, exclude_mr=mr.id)
    cr.status = "approved" if approve else "rejected"
    cr.decided_by_id = actor.id
    record(db, "makeup_request", mr.id, ("אושרה " if approve else "נדחתה ") +
           ("החלפת היום" if cr.kind == "change" else "בקשת הביטול"), actor=actor, typed_by=typed_by, reason=note,
           approver=typed_by or actor)
    if not approve:
        notify(db, mr.debt.student, "slot_change", "הבקשה לא אושרה", body=f"השיבוץ נשאר: {_when(mr.slot)}",
               link="/me/makeups")
    elif cr.kind == "change":
        assert cr.new_slot is not None
        _move(db, mr, cr.new_slot, actor, "החלפת יום אושרה", typed_by=typed_by)
    else:
        _cancel_placed(db, mr, actor, cr.reason, typed_by=typed_by)
        notify(db, mr.debt.student, "slot_change", "ביטול השיבוץ אושר", body=mr.debt.event.title, link="/me/makeups")


def changes_for_secretary(db: Session, secretary: User | None = None) -> list[dict]:
    """בקשות להחלפת יום או ביטול שממתינות, ושמרכזת המקצוע התירה למזכירות לאשר בשמה (R2, #241).
    secretary – רק של מרכזות ששויכו אליה (U5, #412)."""
    from ..security import secretary_serves, served_coordinator_ids
    from .coordinator_prefs import SECRETARY_MAKEUP_CHANGE, secretary_allowed
    served = served_coordinator_ids(db, secretary) if secretary is not None else None
    out = []
    for cr in db.query(SlotChangeRequest).filter_by(status="pending").order_by(SlotChangeRequest.id).all():
        mr = cr.request
        coord = subject_coordinator(db, mr.debt)
        if mr.status != MRStatus.placed or coord is None or not secretary_allowed(db, coord, SECRETARY_MAKEUP_CHANGE):
            continue
        if secretary is not None and not secretary_serves(db, secretary, coord.id, served):
            continue
        out.append({"id": cr.id, "request_id": mr.id, "kind": cr.kind, "reason": cr.reason,
                    "student": mr.debt.student.full_name, "event": mr.debt.event.title,
                    "coordinator": coord.full_name, "slot": _when(mr.slot) if mr.slot else None,
                    "new_slot": _when(cr.new_slot) if cr.new_slot else None})
    return out


# ---------------- פקיעה יום לפני ההשלמה ----------------

def expire_pending(db: Session) -> dict:
    """המשימה makeups.expire_requests: בקשה שלא אושרה עד יום לפני ההשלמה (`approval_deadline`) – פגה,
    והתלמידה לא באה (הצעה §6.3; FIX54, ט31). בקשה דחופה – ביום ההשלמה עצמו (ט110, החלטה 1351). החובה חוזרת ל"פתוחה", והתלמידה צריכה לבחור יום חדש.
    בקשת החלפה שלא אושרה – פגה ביום החדש, והשיבוץ הקודם נשאר (לא השתנה). אידמפוטנטית: רק בקשות שעדיין ממתינות."""
    expired = changes = 0
    sd = SchoolDays(db)
    n = app_settings.get("makeups.expire_school_days_before", db)
    # רק מועדים קרובים: N ימי לימודים קדימה לא יכולים להיות רחוקים יותר מ-N שבועות (ועוד חגים)
    horizon = today() + timedelta(days=7 * n + 31)
    rows = (db.query(MakeupRequest).join(MakeupSlot, MakeupSlot.id == MakeupRequest.slot_id)
            .filter(MakeupRequest.status == MRStatus.awaiting_eligibility, MakeupSlot.date <= horizon).all())
    for mr in rows:
        assert mr.slot is not None
        if approval_deadline(db, mr, sd) > today():
            continue
        set_mr_status(db, mr, MRStatus.expired, None,
                      "המרכזת לא אישרה עד יום ההשלמה" if mr.urgent else "המרכזת לא אישרה עד יום לפני ההשלמה")
        mark_handled(db, "makeup_request", mr.id, None, kind="eligibility_reminder")  # החלטה 970
        if mr.debt.status == DebtStatus.in_progress:
            set_debt_status(db, mr.debt, DebtStatus.open, None)
        notify(db, mr.debt.student, "makeup_expired", f"בקשת ההשלמה ב{mr.debt.event.title} לא אושרה בזמן",
               body="יש לבחור יום השלמה חדש", link="/me/makeups", action_label="לבקשת השלמה")
        expired += 1
    for cr in (db.query(SlotChangeRequest).join(MakeupSlot, MakeupSlot.id == SlotChangeRequest.new_slot_id)
               .filter(SlotChangeRequest.status == "pending", MakeupSlot.date <= today()).all()):
        cr.status = "expired"
        record(db, "makeup_request", cr.request_id, "בקשת ההחלפה פגה: לא אושרה עד היום החדש")
        notify(db, cr.request.debt.student, "slot_change", "בקשת החלפת היום לא אושרה בזמן",
               body="השיבוץ הקודם נשאר", link="/me/makeups")
        changes += 1
    # בקשת ביטול שלא אושרה עד יום ההשלמה עצמו – פגה, והשיבוץ נשאר (החלטה 316, FIX5)
    for cr in (db.query(SlotChangeRequest).join(MakeupRequest, MakeupRequest.id == SlotChangeRequest.request_id)
               .join(MakeupSlot, MakeupSlot.id == MakeupRequest.slot_id)
               .filter(SlotChangeRequest.status == "pending", SlotChangeRequest.kind == "cancel",
                       MakeupSlot.date <= today()).all()):
        cr.status = "expired"
        record(db, "makeup_request", cr.request_id, "בקשת הביטול פגה: לא אושרה עד יום ההשלמה")
        notify(db, cr.request.debt.student, "slot_change", "בקשת ביטול השיבוץ לא אושרה בזמן",
               body="השיבוץ נשאר", link="/me/makeups")
        changes += 1
    return {"expired": expired, "changes_expired": changes}


# ---------------- יום השלמה שבוטל או שונה (M2) ----------------

def release_pending(db: Session, slot: MakeupSlot, actor: User | None, reason: str,
                    only: list[MakeupRequest] | None = None) -> int:
    """בקשות שממתינות לאישור עם היום הזה (או הרשימה only): היום יורד מהבקשה, והיא ממשיכה לחכות למרכזת.
    התלמידה מתבקשת לבחור יום אחר. בקשות החלפה ליום הזה מתבטלות (החלטה 319)."""
    pend = only if only is not None else db.query(MakeupRequest).filter(
        MakeupRequest.slot_id == slot.id, MakeupRequest.status == MRStatus.awaiting_eligibility).all()
    for mr in pend:
        mr.slot_id = None
        record(db, "makeup_request", mr.id, "היום הוסר מהבקשה הממתינה", actor=actor, reason=reason,
               old={"session_id": slot.id}, new={"session_id": None})
        notify(db, mr.debt.student, "session_cancelled", f"יום ההשלמה שבחרת ב{mr.debt.event.title} השתנה",
               body=f"{reason}. אפשר לבחור יום אחר", link="/me/makeups", action_label="לבחירת יום")
    if only is None:
        cancel_changes_to(db, slot, actor, reason)
    db.flush()
    return len(pend)


def cancel_changes_to(db: Session, slot: MakeupSlot, actor: User | None, reason: str,
                      unmatched_only: bool = False) -> None:
    """ביטול בקשות החלפה שממתינות ליום הזה. השיבוץ הקודם נשאר, והתלמידה מקבלת הודעה ויכולה לבקש יום אחר.
    unmatched_only: רק בקשות שהיום כבר לא כולל את המבחן שלהן (החלטות 319, 1191)."""
    for cr in db.query(SlotChangeRequest).filter_by(new_slot_id=slot.id, status="pending").all():
        debt = cr.request.debt
        if unmatched_only and slot_matches(slot, debt):
            continue
        cr.status = "cancelled"
        why = "היום החדש כבר לא כולל את המבחן" if unmatched_only else "היום החדש בוטל או שונה"
        record(db, "makeup_request", cr.request_id, f"בקשת ההחלפה בוטלה: {why}", actor=actor, reason=reason)
        notify(db, debt.student, "slot_change", f"בקשת החלפת היום ב{debt.event.title} בוטלה",
               body=f"{why}. {reason}. השיבוץ הקודם נשאר, ואפשר לבקש יום אחר", link="/me/makeups")
    db.flush()


# ---------------- שיבוץ אוטומטי של מי שלא עברה ----------------

def next_free_slot(db: Session, debt: Debt) -> MakeupSlot | None:
    """יום ההשלמה הבא בתור שכולל את המבחן ושאינו מלא לתלמידה."""
    for s in slots_for(db, debt):
        if not day_is_full(db, debt.student_id, s.date):
            return s
    return None


def auto_place(db: Session, debt: Debt, actor: User | None) -> MakeupRequest | None:
    """"לא עברה": שיבוץ ליום ההשלמה הבא בתור, בלי בקשה ובלי אישור (הצעה §4). אין יום מתאים: בקשה ב"לבחור
    מועד", והשיבוץ יקרה כשיתפרסם יום (`_on_session_published`). אידמפוטנטית: חובה עם בקשה פעילה מדולגת."""
    if debt.reason != DebtReason.failed or debt.status not in (DebtStatus.open, DebtStatus.in_progress):
        return None
    if active_request(debt) is not None:
        return None
    slot = next_free_slot(db, debt)
    mr = _new_request(db, debt, MRStatus.awaiting_session_choice, actor)
    title = debt.event.title
    if slot is not None:
        _place(db, mr, slot, actor, "שיבוץ אוטומטי: לא עברה")
        _notify_placed(db, mr, f"לא עברת את המבחן ב{title}: שובצת להשלמה",
                       f"{_when(slot)}. אם היום לא מתאים לך, אפשר לבחור יום אחר")
    else:
        notify(db, debt.student, "debt_new", f"לא עברת את המבחן ב{title}",
               body="עוד אין יום השלמה שכולל את המבחן. נשבץ אותך כשייפתח יום, ואפשר גם לבחור בעצמך",
               link="/me/makeups")
    return mr


@bus.subscribe(bus.DutyCreated)
def _on_duty_created(db: Session, ev: bus.DutyCreated) -> None:
    auto_place(db, ev.debt, ev.actor)


@bus.subscribe(bus.MakeupSessionPublished)
def _on_session_published(db: Session, ev: bus.MakeupSessionPublished) -> None:
    """יום השלמה חדש: מי שלא עברה ומחכה לשיבוץ (לבחור מועד, בלי יום) משובצת אליו, אם הוא כולל את המבחן."""
    slot = ev.slot
    if slot.date <= today():
        return
    waiting = (db.query(MakeupRequest).join(Debt, Debt.id == MakeupRequest.debt_id)
               .filter(MakeupRequest.status == MRStatus.awaiting_session_choice, MakeupRequest.slot_id.is_(None),
                       Debt.reason == DebtReason.failed).order_by(MakeupRequest.id).all())
    for mr in waiting:
        debt = mr.debt
        if not slot_matches(slot, debt) or day_is_full(db, debt.student_id, slot.date):
            continue
        _place(db, mr, slot, ev.actor, "שיבוץ אוטומטי: נפתח יום השלמה")
        _notify_placed(db, mr, f"שובצת להשלמה ב{debt.event.title}",
                       f"{_when(slot)}. אם היום לא מתאים לך, אפשר לבחור יום אחר")


# ---------------- "חובה להגיע אליה": חיפוש לפי ת"ז ----------------

def requests_for_national_id(db: Session, user: User, national_id: str) -> tuple[Student | None, list[MakeupRequest]]:
    """המרכזת פותחת את האזור האישי של תלמידה לפי ת"ז (מצב "חובה להגיע אליה"): הבקשות הממתינות שלה בתחום
    של המרכזת (ושל מי שהיא מחליפה). תלמידה לא קיימת: (None, []). מחוץ לתחום – לא מופיע."""
    from ..security import in_coordinator_scope
    from .importer import student_by_nid
    st = student_by_nid(db, national_id)
    if st is None:
        return None, []
    rows = (db.query(MakeupRequest).join(Debt, Debt.id == MakeupRequest.debt_id)
            .filter(Debt.student_id == st.id, MakeupRequest.status == MRStatus.awaiting_eligibility)
            .order_by(MakeupRequest.created_at, MakeupRequest.id).all())
    return st, [mr for mr in rows if in_coordinator_scope(db, user, mr.debt.subject_id, mr.debt.event.owner_id)]


__all__ = ["approval_mode", "approvers", "auto_place", "check_slot", "decide", "decide_change", "expire_pending",
           "needs_approval", "pending_change", "pick", "reason_text", "reasons", "release_pending", "request_makeup",
           "requests_for_national_id", "see_me", "slot_matches", "slot_options", "withdraw"]
