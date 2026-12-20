| 1141 || 1140 |"""אחרי המבחן: נוכחות ותוצאות, אישור רשימה, בחנים וצפייה (בקשות דחייה: services/postponements.py).
| 1141 || 1140 |
| 1141 || 1140 |משימות 019–021, 052–056, 098–101.
| 1141 || 1140 |"""
| 1141 || 1140 |from __future__ import annotations
| 1141 || 1140 |
| 1141 || 1140 |from datetime import date
| 1141 || 1140 |
| 1141 || 1140 |from fastapi import HTTPException
| 1141 || 1140 |from sqlalchemy.dialects.postgresql import insert as pg_insert
| 1141 || 1140 |from sqlalchemy.orm import Session
| 1141 || 1140 |
| 1141 || 1140 |from ..clock import today
| 1141 || 1140 |from ..models import (
| 1141 || 1140 |    ExamOutcome, MakeupSlot,
| 1141 || 1140 |    QuizRecord, Subject, User,
| 1141 || 1140 |)
| 1141 || 1140 |from ..security import bad, in_scope
| 1141 || 1140 |from . import makeup_results as mkr
| 1141 || 1140 |from .importer import Template, normalize_nid, register, student_by_nid
| 1141 || 1140 |
| 1141 || 1140 |# נוכחות ותוצאות של המבחן המקורי עברו למודול attendance (services/attendance.py, #144; שני שלבים – U1).
| 1141 || 1140 |# השמות נשארים זמינים מכאן לקוד קיים (seed, בדיקות, דחיות).
| 1141 || 1140 |from .attendance import (  # noqa: E402,F401
| 1141 || 1140 |    approver_for_list, enter_failed, list_counts, mark_list_pending, mark_postponed, results_for, set_attendance,
| 1141 || 1140 |)
| 1141 || 1140 |
| 1141 || 1140 |
| 1141 || 1140 |# ---------------- בחנים ונוכחות בצפייה (052) ----------------
| 1141 || 1140 |
| 1141 || 1140 |QUIZ_COLUMNS = ["ת\"ז", "פריט", "תאריך", "מקצוע"]  # בוחן: רק מי שלא עברה (R1 #201, החלטה 804)
| 1141 || 1140 |VIEWING_COLUMNS = [*QUIZ_COLUMNS, "נכחה"]
| 1141 || 1140 |PRESENT_VALUES = {"כן", "נכחה", "1", "v", "✓", "+"}
| 1141 || 1140 |ABSENT_VALUES = {"לא", "חסרה", "נעדרה", "0", "x", "-"}
| 1141 || 1140 |NOT_RECORDED = "עברה, ולכן לא תירשם"
| 1141 || 1140 |QUIZ_KIND_LABEL = {"quiz": "בוחן", "viewing": "צפייה"}
| 1141 || 1140 |
| 1141 || 1140 |
| 1141 || 1140 |def parse_presence(value) -> bool | None:
| 1141 || 1140 |    """כן / לא (וגם נכחה / חסרה, 1 / 0, V / X). ערך לא מוכר: None (שגיאה, לא "חסרה" – החלטה 192)."""
| 1141 || 1140 |    v = str(value or "").strip().lower()
| 1141 || 1140 |    if v in PRESENT_VALUES:
| 1141 || 1140 |        return True
| 1141 || 1140 |    if v in ABSENT_VALUES:
| 1141 || 1140 |        return False
| 1141 || 1140 |    return None
| 1141 || 1140 |
| 1141 || 1140 |
| 1141 || 1140 |def parse_day(value) -> date | None:
| 1141 || 1140 |    """YYYY-MM-DD (גם תא תאריך באקסל) או DD/MM/YYYY (גם DD.MM.YYYY)."""
| 1141 || 1140 |    v = str(value or "").strip()
| 1141 || 1140 |    try:
| 1141 || 1140 |        return date.fromisoformat(v[:10])
| 1141 || 1140 |    except ValueError:
| 1141 || 1140 |        pass
| 1141 || 1140 |    for sep in ("/", ".", "-"):
| 1141 || 1140 |        parts = v.split(sep)
| 1141 || 1140 |        if len(parts) == 3 and all(p.isdigit() for p in parts):
| 1141 || 1140 |            d, m, y = (int(p) for p in parts)
| 1141 || 1140 |            try:
| 1141 || 1140 |                return date(y + 2000 if y < 100 else y, m, d)
| 1141 || 1140 |            except ValueError:
| 1141 || 1140 |                return None
| 1141 || 1140 |    return None
| 1141 || 1140 |
| 1141 || 1140 |
| 1141 || 1140 |class _QuizBase(Template):
| 1141 || 1140 |    """בחנים ונוכחות בצפייה: שורה לכל תלמידה ופריט (אפיון עסקי §6.1.6, אפיון טכנולוגי §4.5)."""
| 1141 || 1140 |    columns = VIEWING_COLUMNS
| 1141 || 1140 |    rec_kind = "viewing"
| 1141 || 1140 |
| 1141 || 1140 |    def outcome(self, row) -> tuple[dict | None, str]:
| 1141 || 1140 |        """(מה נרשם, שגיאה). בצפייה: נכחה / חסרה."""
| 1141 || 1140 |        raw = (row.get("נכחה") or "").strip()
| 1141 || 1140 |        present = parse_presence(raw)
| 1141 || 1140 |        if present is None:
| 1141 || 1140 |            return None, ("חסר ערך" if not raw else "ערך לא מוכר") + " בעמודה נכחה (כן / לא)"
| 1141 || 1140 |        return {"present": present, "result": None}, ""
| 1141 || 1140 |
| 1141 || 1140 |    def key(self, row):
| 1141 || 1140 |        # בלי ת"ז אין מפתח: שורות כאלה הן של תלמידות שונות, ולא "שורה כפולה" (FIX40, החלטה 1141)
| 1141 || 1140 |        nid = normalize_nid(row.get("ת\"ז"))
| 1141 || 1140 |        if not nid:
| 1141 || 1140 |            return None
| 1141 || 1140 |        return (nid, (row.get("פריט") or "").strip(), parse_day(row.get("תאריך")), (row.get("מקצוע") or "").strip())
| 1141 || 1140 |
| 1141 || 1140 |    def classify(self, db, row, ctx):
| 1141 || 1140 |        item = (row.get("פריט") or "").strip()
| 1141 || 1140 |        if not item:
| 1141 || 1140 |            return "error", "חסר שם הפריט"
| 1141 || 1140 |        d = parse_day(row.get("תאריך"))
| 1141 || 1140 |        if d is None:
| 1141 || 1140 |            return "error", "תאריך לא תקין (YYYY-MM-DD או DD/MM/YYYY)"
| 1141 || 1140 |        if d > today():
| 1141 || 1140 |            return "error", "התאריך עוד לא הגיע"
| 1141 || 1140 |        subj = db.query(Subject).filter(Subject.name == (row.get("מקצוע") or "").strip()).first()
| 1141 || 1140 |        if subj is None:
| 1141 || 1140 |            return "error", "מקצוע לא מוכר"
| 1141 || 1140 |        uploader = db.get(User, ctx.get("uploader_id")) if ctx.get("uploader_id") else None
| 1141 || 1140 |        if uploader is None or not in_scope(db, uploader, subj.id):
| 1141 || 1140 |            return "error", "המקצוע אינו באחריותך"
| 1141 || 1140 |        outcome, err = self.outcome(row)
| 1141 || 1140 |        if outcome is None:
| 1141 || 1140 |            return "error", err
| 1141 || 1140 |        if outcome.get("not_recorded"):
| 1141 || 1140 |            return "ok", {"not_recorded": True, "name": NOT_RECORDED}
| 1141 || 1140 |        st = student_by_nid(db, row.get("ת\"ז"))
| 1141 || 1140 |        if st is None:
| 1141 || 1140 |            return "unknown", "ת\"ז לא קיימת במערכת"
| 1141 || 1140 |        if db.query(QuizRecord.id).filter_by(kind=self.rec_kind, student_id=st.id, subject_id=subj.id,
| 1141 || 1140 |                                             item_name=item[:200], date=d).first():
| 1141 || 1140 |            return "duplicate", "השורה כבר נקלטה בייבוא קודם"
| 1141 || 1140 |        return "ok", {"student_id": st.id, "item": item[:200], "date": d.isoformat(), "subject_id": subj.id,
| 1141 || 1140 |                      "subject": subj.name, **outcome, "name": st.full_name}
| 1141 || 1140 |
| 1141 || 1140 |    def save(self, db, items, ctx, user):
| 1141 || 1140 |        """הוספה בלבד. שורה שנקלטה בינתיים (ייבוא מקביל) מדולגת ולא נספרת (ON CONFLICT DO NOTHING)."""
| 1141 || 1140 |        saved = 0
| 1141 || 1140 |        for it in items:
| 1141 || 1140 |            if it.get("not_recorded"):
| 1141 || 1140 |                continue
| 1141 || 1140 |            res = db.execute(pg_insert(QuizRecord).values(
| 1141 || 1140 |                kind=self.rec_kind, item_name=it["item"], date=date.fromisoformat(it["date"]),
| 1141 || 1140 |                subject_id=it["subject_id"], student_id=it["student_id"], present=it["present"],
| 1141 || 1140 |                result=it.get("result"),
| 1141 || 1140 |                import_id=ctx.get("import_id"),
| 1141 || 1140 |            ).on_conflict_do_nothing(constraint="uq_quiz_records_fact").returning(QuizRecord.id))
| 1141 || 1140 |            saved += res.first() is not None
| 1141 || 1140 |        return saved
| 1141 || 1140 |
| 1141 || 1140 |
| 1141 || 1140 |@register
| 1141 || 1140 |class QuizTemplate(_QuizBase):
| 1141 || 1140 |    kind = "quiz"
| 1141 || 1140 |    title = "בחנים"
| 1141 || 1140 |    rec_kind = "quiz"
| 1141 || 1140 |    columns = QUIZ_COLUMNS
| 1141 || 1140 |    stored_columns = VIEWING_COLUMNS  # ציונים לא נשמרים, גם לא בקובץ המקורי (R1 #201)
| 1141 || 1140 |
| 1141 || 1140 |    def outcome(self, row):
| 1141 || 1140 |        """כל שורה היא תלמידה שלא עברה. עמודת ציון לא נדרשת, ואם היא קיימת היא לא נשמרת.
| 1141 || 1140 |        בתבנית הישנה "נכחה" מזהה מי לא עברה: "לא" = לא עברה, "כן" = לא נרשמת."""
| 1141 || 1140 |        if "נכחה" in row:
| 1141 || 1140 |            data, err = super().outcome(row)
| 1141 || 1140 |            if data is None:
| 1141 || 1140 |                return None, err
| 1141 || 1140 |            if data["present"]:
| 1141 || 1140 |                return {"not_recorded": True}, ""
| 1141 || 1140 |            return {"present": False, "result": ExamOutcome.fail.value}, ""
| 1141 || 1140 |        return {"present": True, "result": ExamOutcome.fail.value}, ""
| 1141 || 1140 |
| 1141 || 1140 |
| 1141 || 1140 |@register
| 1141 || 1140 |class ViewingTemplate(_QuizBase):
| 1141 || 1140 |    kind = "viewing"
| 1141 || 1140 |    title = "נוכחות בצפייה"
| 1141 || 1140 |    rec_kind = "viewing"
| 1141 || 1140 |
| 1141 || 1140 |
| 1141 || 1140 |@register
| 1141 || 1140 |class MakeupResultsTemplate(Template):
| 1141 || 1140 |    """תוצאות מועד השלמה (M5, #158). אותה לוגיקה כמו ההזנה הידנית: `makeup_results.enter` (החלטה 711).
| 1141 || 1140 |    זיהוי לפי ת"ז בלבד; תלמידה שמשובצת בכמה מבחנים באותו מועד מציינת גם "מבחן". שורה לא מתאימה = שגיאה."""
| 1141 || 1140 |    kind = "makeup_results"
| 1141 || 1140 |    title = "תוצאות מועד השלמה"
| 1141 || 1140 |    columns = ["ת\"ז", "תוצאה"]
| 1141 || 1140 |    queue_unknown = False  # שורה לא מתאימה – שגיאה
| 1141 || 1140 |
| 1141 || 1140 |    def key(self, row):
| 1141 || 1140 |        nid = normalize_nid(row.get("ת\"ז"))  # בלי ת"ז אין מפתח (FIX40, החלטה 1141)
| 1141 || 1140 |        return (nid, (row.get("מבחן") or "").strip()) if nid else None
| 1141 || 1140 |
| 1141 || 1140 |    def _slot(self, db, ctx):
| 1141 || 1140 |        slot = db.get(MakeupSlot, ctx.get("slot_id")) if isinstance(ctx.get("slot_id"), int) else None
| 1141 || 1140 |        if slot is None:
| 1141 || 1140 |            bad("יש לבחור מועד השלמה לייבוא")
| 1141 || 1140 |        return slot
| 1141 || 1140 |
| 1141 || 1140 |    def classify(self, db, row, ctx):
| 1141 || 1140 |        slot = self._slot(db, ctx)
| 1141 || 1140 |        try:
| 1141 || 1140 |            mkr.ensure_open_for_results(slot)
| 1141 || 1140 |            e = mkr.Entry(result=mkr.RESULT_FROM_HE.get((row.get("תוצאה") or "").strip(), ""),
| 1141 || 1140 |                          reason=(row.get("סיבה") or "").strip() or None, national_id=row.get("ת\"ז"),
| 1141 || 1140 |                          event=row.get("מבחן"))
| 1141 || 1140 |            mkr.check_entry(e)
| 1141 || 1140 |            mr = mkr.find_request(db, slot, e)
| 1141 || 1140 |        except HTTPException as ex:
| 1141 || 1140 |            return "error", str(ex.detail)
| 1141 || 1140 |        return "ok", {"request_id": mr.id, "result": e.result, "reason": e.reason, "name": mr.debt.student.full_name}
| 1141 || 1140 |
| 1141 || 1140 |    def save(self, db, items, ctx, user):
| 1141 || 1140 |        slot = self._slot(db, ctx)
| 1141 || 1140 |        return mkr.enter(db, slot, [mkr.Entry(result=it["result"], reason=it.get("reason"), request_id=it["request_id"])
| 1141 || 1140 |                                    for it in items], user)
| 1141 || 1140 |
| 1141 || 1140 |
| 1141 || 1140 |
| 1141 || 1140 |
| 1141 || 1140 |def my_results(db: Session, student_id: int) -> list[dict]:
| 1141 || 1140 |    """תוצאות ונוכחות לתלמידה – services/attendance.student_results (רק אחרי אישור, בלי ציון)."""
| 1141 || 1140 |    from .attendance import student_results
| 1141 || 1140 |    return student_results(db, student_id)
