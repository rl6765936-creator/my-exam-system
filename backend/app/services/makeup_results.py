"""תוצאות מועד השלמה (M5, #158; עסקי §7.1.7, טכנולוגי §5.6, UML §10.5).

פונקציה אחת להזנה: `enter` משמשת את מסך התוצאות ואת ייבוא האקסל (`MakeupResultsTemplate`), כך שהם זהים.
הזיהוי הוא לפי ת"ז בלבד (הצעת האפיון 18.12), או לפי מזהה בקשה כשהמזכירה לוחצת על שורה במסך.
תיקון תוצאה שהוזנה בטעות (F10, החלטה 710): חזרה ל"שובצה" עם נימוק חובה, והזנה מחדש. הכול בהיסטוריה.
"""
from __future__ import annotations

from dataclasses import dataclass

from fastapi import HTTPException
from sqlalchemy.orm import Session

from ..clock import today
from ..models import (
    ACTIVE_MR, DebtStatus, GradStatus, MakeupRequest, MakeupSlot, MRResult, MRStatus, SlotStatus, StudentStatus,
    User,
)
from ..security import bad
from .history import record
from .importer import student_by_nid
from .makeup import set_debt_status, set_mr_status, set_result, slot_examinees

RESULT_HE = {"passed": "עברה", "failed": "לא עברה", "no_show": "לא הגיעה"}
RESULT_VALUES = tuple(RESULT_HE)
RESULT_FROM_HE = {v: k for k, v in RESULT_HE.items()}


@dataclass
class Entry:
    """שורת תוצאה: מזהה בקשה, או ת"ז (ועם מבחן כשיש לה כמה מבחנים באותו מועד)."""
    result: str  # passed / failed / no_show
    reason: str | None = None
    request_id: int | None = None
    national_id: str | None = None
    event_id: int | None = None
    event: str | None = None  # שם המבחן (מהאקסל)


def ensure_open_for_results(slot: MakeupSlot) -> None:
    """תוצאות מזינים מיום המועד ואילך, ולא למועד שבוטל."""
    if slot.status == SlotStatus.cancelled:
        bad("המועד בוטל, אי אפשר להזין לו תוצאות")
    if slot.date > today():
        bad("אפשר להזין תוצאות מיום המועד")


def find_request(db: Session, slot: MakeupSlot, e: Entry) -> MakeupRequest:
    """הנבחנת המשובצת במועד לפי מזהה בקשה או ת"ז. שורה שלא מתאימה: שגיאה (לא תור, החלטה 711)."""
    if e.request_id is not None:
        mr = db.get(MakeupRequest, e.request_id)
        if mr is None or mr.slot_id != slot.id or mr.status != MRStatus.placed:
            bad("הנבחנת לא משובצת במועד הזה")
        assert mr is not None
        return mr
    st = student_by_nid(db, e.national_id or "")
    if st is None:
        bad("ת\"ז לא קיימת במערכת")
    assert st is not None
    rows = [m for m in slot_examinees(db, slot) if m.debt.student_id == st.id]
    if e.event_id is not None:
        rows = [m for m in rows if m.debt.event_id == e.event_id]
    if (e.event or "").strip():
        rows = [m for m in rows if m.debt.event.title == e.event.strip()]  # type: ignore[union-attr]
    if not rows:
        bad("התלמידה לא משובצת במועד הזה")
    if len(rows) > 1:
        bad("התלמידה משובצת בכמה מבחנים במועד הזה: יש לציין את שם המבחן")
    return rows[0]


def check_entry(e: Entry) -> None:
    if e.result not in RESULT_VALUES:
        bad("תוצאה חייבת להיות: עברה / לא עברה / לא הגיעה")
    if e.result == "no_show" and not (e.reason or "").strip():
        bad("חסרה סיבה לאי-הגעה")


def validate(db: Session, slot: MakeupSlot, entries: list[Entry]) -> tuple[list[tuple[MakeupRequest, Entry]], list[dict]]:
    """בודקת הכול בלי לכתוב: (שורות תקינות, שגיאות לפי מספר שורה). אותה בקשה פעמיים = שגיאה."""
    good: list[tuple[MakeupRequest, Entry]] = []
    errors: list[dict] = []
    seen: set[int] = set()
    for i, e in enumerate(entries, start=1):
        try:
            check_entry(e)
            mr = find_request(db, slot, e)
            if mr.id in seen:
                bad("הנבחנת מופיעה יותר מפעם אחת")
        except HTTPException as ex:
            errors.append({"row": i, "message": str(ex.detail)})
            continue
        seen.add(mr.id)
        good.append((mr, e))
    return good, errors


def enter(db: Session, slot: MakeupSlot, entries: list[Entry], actor: User) -> int:
    """הזנת תוצאות: הכול או כלום. שגיאה בשורה אחת מחזירה 400 עם רשימת השגיאות. מחזירה כמה הוזנו."""
    ensure_open_for_results(slot)
    if not entries:
        bad("לא נשלחו תוצאות")
    good, errors = validate(db, slot, entries)
    if errors:
        raise HTTPException(400, {"code": "results_invalid", "message_he": "יש שורות שלא ניתן להזין",
                                  "details": {"errors": errors}})
    for mr, e in good:
        set_result(db, mr, e.result, actor, e.reason)
    return len(good)


# ---------------- תיקון תוצאה (F10) ----------------

def is_latest_attempt(mr: MakeupRequest) -> bool:
    """הבקשה היא הניסיון האחרון של החובה (גם ניסיון מאוחר שכבר נסגר שולל תיקון של ניסיון ישן)."""
    return all(r.id <= mr.id for r in mr.debt.requests)


def correctable(mr: MakeupRequest, slot: MakeupSlot) -> bool:
    """אפשר לתקן רק את התוצאה האחרונה של הבקשה, במועד שבו הוזנה, כל עוד לא נפתח ניסיון חדש."""
    if mr.slot_id != slot.id or mr.result is None or not is_latest_attempt(mr):
        return False
    if mr.status == MRStatus.awaiting_session_choice:
        return mr.result == MRResult.no_show
    if mr.status in (MRStatus.passed, MRStatus.failed):
        d = mr.debt
        return all(r.id == mr.id or r.status not in ACTIVE_MR for r in d.requests)
    return False


def correct(db: Session, slot: MakeupSlot, mr: MakeupRequest, new_result: str, reason: str, actor: User) -> None:
    """מסלול תיקון: חוזרים ל"שובצה" ומזינים את התוצאה הנכונה, עם נימוק חובה."""
    if not (reason or "").strip():
        bad("יש לציין נימוק לתיקון")
    if new_result not in RESULT_VALUES:
        bad("תוצאה חייבת להיות: עברה / לא עברה / לא הגיעה")
    if slot.status == SlotStatus.cancelled:
        bad("המועד בוטל")
    if mr.slot_id != slot.id:
        bad("הנבחנת לא שייכת למועד")
    if not is_latest_attempt(mr):
        bad("אי אפשר לתקן: כבר נפתח ניסיון חדש, ואפשר לתקן תוצאה רק של הבקשה האחרונה של התלמידה בחובה הזו")
    if not correctable(mr, slot):
        bad("אי אפשר לתקן: כבר נפתח ניסיון חדש, או שאין תוצאה לתקן")
    old = mr.result.value if mr.result else None
    if old == new_result:
        bad("זו כבר התוצאה שהוזנה")
    debt = mr.debt
    st = debt.student
    if mr.status == MRStatus.passed and st.status == StudentStatus.graduate:
        if st.grad_status == GradStatus.got_cert:
            bad("הבוגרת כבר קיבלה תעודה, אי אפשר לפתוח מחדש את החובה")
        if st.grad_status == GradStatus.waiting_cert:
            # המעבר עובר במכונת המצבים של הבוגרות (services/graduates.py, החלטות 642, 646)
            from .graduates import set_grad_status
            set_grad_status(db, st, GradStatus.no_cert, actor, reason=reason,
                            action="חזרה ל\"ללא תעודה\": תוצאת השלמה תוקנה")
    if debt.status != DebtStatus.in_progress:
        set_debt_status(db, debt, DebtStatus.in_progress, actor, f"תיקון תוצאה: {reason}")
        debt.closed_by_id, debt.close_reason = None, None
    set_mr_status(db, mr, MRStatus.placed, actor, f"תיקון תוצאה: {reason}")
    mr.result, mr.no_show_reason = None, None
    record(db, "makeup_request", mr.id, "תוצאת השלמה תוקנה", actor=actor, old={"result": old},
           new={"result": new_result}, reason=reason)
    set_result(db, mr, new_result, actor, reason if new_result == "no_show" else None, corrected=True)
