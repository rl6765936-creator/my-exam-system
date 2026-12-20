"""אחרי המבחן: נוכחות ותוצאות, אישור רשימה, בחנים וצפייה (בקשות דחייה: services/postponements.py).

משימות 019–021, 052–056, 098–101.
"""
from __future__ import annotations

from datetime import date

from fastapi import HTTPException
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from ..clock import today
from ..models import (
    ExamOutcome, MakeupSlot,
    QuizRecord, Subject, User,
)
from ..security import bad, in_scope
from . import makeup_results as mkr
from .importer import Template, normalize_nid, register, student_by_nid

# נוכחות ותוצאות של המבחן המקורי עברו למודול attendance (services/attendance.py, #144; שני שלבים – U1).
# השמות נשארים זמינים מכאן לקוד קיים (seed, בדיקות, דחיות).
from .attendance import (  # noqa: E402,F401
    approver_for_list, enter_failed, list_counts, mark_list_pending, mark_postponed, results_for, set_attendance,
)


# ---------------- בחנים ונוכחות בצפייה (052) ----------------

QUIZ_COLUMNS = ["ת\"ז", "פריט", "תאריך", "מקצוע"]  # בוחן: רק מי שלא עברה (R1 #201, החלטה 804)
VIEWING_COLUMNS = [*QUIZ_COLUMNS, "נכחה"]
PRESENT_VALUES = {"כן", "נכחה", "1", "v", "✓", "+"}
ABSENT_VALUES = {"לא", "חסרה", "נעדרה", "0", "x", "-"}
NOT_RECORDED = "עברה, ולכן לא תירשם"
QUIZ_KIND_LABEL = {"quiz": "בוחן", "viewing": "צפייה"}


def parse_presence(value) -> bool | None:
    """כן / לא (וגם נכחה / חסרה, 1 / 0, V / X). ערך לא מוכר: None (שגיאה, לא "חסרה" – החלטה 192)."""
    v = str(value or "").strip().lower()
    if v in PRESENT_VALUES:
        return True
    if v in ABSENT_VALUES:
        return False
    return None


def parse_day(value) -> date | None:
    """YYYY-MM-DD (גם תא תאריך באקסל) או DD/MM/YYYY (גם DD.MM.YYYY)."""
    v = str(value or "").strip()
    try:
        return date.fromisoformat(v[:10])
    except ValueError:
        pass
    for sep in ("/", ".", "-"):
        parts = v.split(sep)
        if len(parts) == 3 and all(p.isdigit() for p in parts):
            d, m, y = (int(p) for p in parts)
            try:
                return date(y + 2000 if y < 100 else y, m, d)
            except ValueError:
                return None
    return None


class _QuizBase(Template):
    """בחנים ונוכחות בצפייה: שורה לכל תלמידה ופריט (אפיון עסקי §6.1.6, אפיון טכנולוגי §4.5)."""
    columns = VIEWING_COLUMNS
    rec_kind = "viewing"

    def outcome(self, row) -> tuple[dict | None, str]:
        """(מה נרשם, שגיאה). בצפייה: נכחה / חסרה."""
        raw = (row.get("נכחה") or "").strip()
        present = parse_presence(raw)
        if present is None:
            return None, ("חסר ערך" if not raw else "ערך לא מוכר") + " בעמודה נכחה (כן / לא)"
        return {"present": present, "result": None}, ""

    def key(self, row):
        # בלי ת"ז אין מפתח: שורות כאלה הן של תלמידות שונות, ולא "שורה כפולה" (FIX40, החלטה 1101)
        nid = normalize_nid(row.get("ת\"ז"))
        if not nid:
            return None
        return (nid, (row.get("פריט") or "").strip(), parse_day(row.get("תאריך")), (row.get("מקצוע") or "").strip())

    def classify(self, db, row, ctx):
        item = (row.get("פריט") or "").strip()
        if not item:
            return "error", "חסר שם הפריט"
        d = parse_day(row.get("תאריך"))
        if d is None:
            return "error", "תאריך לא תקין (YYYY-MM-DD או DD/MM/YYYY)"
        if d > today():
            return "error", "התאריך עוד לא הגיע"
        subj = db.query(Subject).filter(Subject.name == (row.get("מקצוע") or "").strip()).first()
        if subj is None:
            return "error", "מקצוע לא מוכר"
        uploader = db.get(User, ctx.get("uploader_id")) if ctx.get("uploader_id") else None
        if uploader is None or not in_scope(db, uploader, subj.id):
            return "error", "המקצוע אינו באחריותך"
        outcome, err = self.outcome(row)
        if outcome is None:
            return "error", err
        if outcome.get("not_recorded"):
            return "ok", {"not_recorded": True, "name": NOT_RECORDED}
        st = student_by_nid(db, row.get("ת\"ז"))
        if st is None:
            return "unknown", "ת\"ז לא קיימת במערכת"
        if db.query(QuizRecord.id).filter_by(kind=self.rec_kind, student_id=st.id, subject_id=subj.id,
                                             item_name=item[:200], date=d).first():
            return "duplicate", "השורה כבר נקלטה בייבוא קודם"
        return "ok", {"student_id": st.id, "item": item[:200], "date": d.isoformat(), "subject_id": subj.id,
                      "subject": subj.name, **outcome, "name": st.full_name}

    def save(self, db, items, ctx, user):
        """הוספה בלבד. שורה שנקלטה בינתיים (ייבוא מקביל) מדולגת ולא נספרת (ON CONFLICT DO NOTHING)."""
        saved = 0
        for it in items:
            if it.get("not_recorded"):
                continue
            res = db.execute(pg_insert(QuizRecord).values(
                kind=self.rec_kind, item_name=it["item"], date=date.fromisoformat(it["date"]),
                subject_id=it["subject_id"], student_id=it["student_id"], present=it["present"],
                result=it.get("result"),
                import_id=ctx.get("import_id"),
            ).on_conflict_do_nothing(constraint="uq_quiz_records_fact").returning(QuizRecord.id))
            saved += res.first() is not None
        return saved


@register
class QuizTemplate(_QuizBase):
    kind = "quiz"
    title = "בחנים"
    rec_kind = "quiz"
    columns = QUIZ_COLUMNS
    stored_columns = VIEWING_COLUMNS  # ציונים לא נשמרים, גם לא בקובץ המקורי (R1 #201)

    def outcome(self, row):
        """כל שורה היא תלמידה שלא עברה. עמודת ציון לא נדרשת, ואם היא קיימת היא לא נשמרת.
        בתבנית הישנה "נכחה" מזהה מי לא עברה: "לא" = לא עברה, "כן" = לא נרשמת."""
        if "נכחה" in row:
            data, err = super().outcome(row)
            if data is None:
                return None, err
            if data["present"]:
                return {"not_recorded": True}, ""
            return {"present": False, "result": ExamOutcome.fail.value}, ""
        return {"present": True, "result": ExamOutcome.fail.value}, ""


@register
class ViewingTemplate(_QuizBase):
    kind = "viewing"
    title = "נוכחות בצפייה"
    rec_kind = "viewing"


@register
class MakeupResultsTemplate(Template):
    """תוצאות מועד השלמה (M5, #158). אותה לוגיקה כמו ההזנה הידנית: `makeup_results.enter` (החלטה 711).
    זיהוי לפי ת"ז בלבד; תלמידה שמשובצת בכמה מבחנים באותו מועד מציינת גם "מבחן". שורה לא מתאימה = שגיאה."""
    kind = "makeup_results"
    title = "תוצאות מועד השלמה"
    columns = ["ת\"ז", "תוצאה"]
    queue_unknown = False  # שורה לא מתאימה – שגיאה

    def key(self, row):
        nid = normalize_nid(row.get("ת\"ז"))  # בלי ת"ז אין מפתח (FIX40, החלטה 1101)
        return (nid, (row.get("מבחן") or "").strip()) if nid else None

    def _slot(self, db, ctx):
        slot = db.get(MakeupSlot, ctx.get("slot_id")) if isinstance(ctx.get("slot_id"), int) else None
        if slot is None:
            bad("יש לבחור מועד השלמה לייבוא")
        return slot

    def classify(self, db, row, ctx):
        slot = self._slot(db, ctx)
        try:
            mkr.ensure_open_for_results(slot)
            e = mkr.Entry(result=mkr.RESULT_FROM_HE.get((row.get("תוצאה") or "").strip(), ""),
                          reason=(row.get("סיבה") or "").strip() or None, national_id=row.get("ת\"ז"),
                          event=row.get("מבחן"))
            mkr.check_entry(e)
            mr = mkr.find_request(db, slot, e)
        except HTTPException as ex:
            return "error", str(ex.detail)
        return "ok", {"request_id": mr.id, "result": e.result, "reason": e.reason, "name": mr.debt.student.full_name}

    def save(self, db, items, ctx, user):
        slot = self._slot(db, ctx)
        return mkr.enter(db, slot, [mkr.Entry(result=it["result"], reason=it.get("reason"), request_id=it["request_id"])
                                    for it in items], user)




def my_results(db: Session, student_id: int) -> list[dict]:
    """תוצאות ונוכחות לתלמידה – services/attendance.student_results (רק אחרי אישור, בלי ציון)."""
    from .attendance import student_results
    return student_results(db, student_id)
