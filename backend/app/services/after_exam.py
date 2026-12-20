"""אחרי המבחן: נוכחות ותוצאות, אישור רשימה, בחנים וצפייה, חוסרים (בקשות דחייה – services/postponements.py).

משימות 019–021, 052–056, 098–101.
"""
from __future__ import annotations

from datetime import date

from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from ..clock import today
from ..models import (
    Attendance, AttendanceResult, Debt, DebtStatus, Event, ListStatus, MakeupRequest,
    MRStatus, QuizRecord, ResultStatus, Subject, User,
)
from ..security import in_scope
from .importer import Template, normalize_nid, register, student_by_nid
from .makeup import set_result

# נוכחות ותוצאות של המבחן המקורי עברו למודול attendance (services/attendance.py, #144; שני שלבים – U1).
# השמות נשארים זמינים מכאן לקוד קיים (seed, בדיקות, דחיות).
from .attendance import (  # noqa: E402,F401
    approver_for_list, enter_failed, list_counts, mark_list_pending, mark_postponed, results_for, set_attendance,
)


# ---------------- בחנים ונוכחות בצפייה (052) ----------------

QUIZ_COLUMNS = ["ת\"ז", "פריט", "תאריך", "מקצוע", "נכחה"]
PRESENT_VALUES = {"כן", "נכחה", "1", "v", "✓", "+"}
ABSENT_VALUES = {"לא", "חסרה", "נעדרה", "0", "x", "-"}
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
    columns = QUIZ_COLUMNS
    rec_kind = "quiz"

    def key(self, row):
        return (normalize_nid(row.get("ת\"ז")), (row.get("פריט") or "").strip(), parse_day(row.get("תאריך")),
                (row.get("מקצוע") or "").strip())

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
        raw_presence = (row.get("נכחה") or "").strip()
        present = parse_presence(raw_presence)
        if present is None:
            return "error", ("חסר ערך" if not raw_presence else "ערך לא מוכר") + " בעמודה נכחה (כן / לא)"
        st = student_by_nid(db, row.get("ת\"ז"))
        if st is None:
            return "unknown", "ת\"ז לא קיימת במערכת"
        if db.query(QuizRecord.id).filter_by(kind=self.rec_kind, student_id=st.id, subject_id=subj.id,
                                             item_name=item[:200], date=d).first():
            return "duplicate", "השורה כבר נקלטה בייבוא קודם"
        return "ok", {"student_id": st.id, "item": item[:200], "date": d.isoformat(), "subject_id": subj.id,
                      "subject": subj.name, "present": present, "name": st.full_name}

    def save(self, db, items, ctx, user):
        """הוספה בלבד. שורה שנקלטה בינתיים (ייבוא מקביל) מדולגת ולא נספרת (ON CONFLICT DO NOTHING)."""
        saved = 0
        for it in items:
            res = db.execute(pg_insert(QuizRecord).values(
                kind=self.rec_kind, item_name=it["item"], date=date.fromisoformat(it["date"]),
                subject_id=it["subject_id"], student_id=it["student_id"], present=it["present"],
                import_id=ctx.get("import_id"),
            ).on_conflict_do_nothing(constraint="uq_quiz_records_fact").returning(QuizRecord.id))
            saved += res.first() is not None
        return saved


@register
class QuizTemplate(_QuizBase):
    kind = "quiz"
    title = "בחנים"
    rec_kind = "quiz"


@register
class ViewingTemplate(_QuizBase):
    kind = "viewing"
    title = "נוכחות בצפייה"
    rec_kind = "viewing"


@register
class MakeupResultsTemplate(Template):
    kind = "makeup_results"
    title = "תוצאות מועד השלמה"
    columns = ["ת\"ז", "תוצאה"]
    queue_unknown = False  # שורה לא מתאימה – שגיאה
    MAP = {"עברה": "passed", "לא עברה": "failed", "לא הגיעה": "no_show"}

    def classify(self, db, row, ctx):
        st = student_by_nid(db, row.get("ת\"ז"))
        if st is None:
            return "error", "ת\"ז לא קיימת במערכת"
        mr = (db.query(MakeupRequest).join(Debt, Debt.id == MakeupRequest.debt_id)
              .filter(MakeupRequest.slot_id == ctx["slot_id"], Debt.student_id == st.id,
                      MakeupRequest.status == MRStatus.placed).first())
        if mr is None:
            return "error", "התלמידה לא משובצת במועד הזה"
        res = self.MAP.get((row.get("תוצאה") or "").strip())
        if res is None:
            return "error", "תוצאה חייבת להיות: עברה / לא עברה / לא הגיעה"
        if res == "no_show" and not (row.get("סיבה") or "").strip():
            return "error", "חסרה סיבה לאי-הגעה"
        return "ok", {"request_id": mr.id, "result": res, "reason": row.get("סיבה"), "name": st.full_name}

    def save(self, db, items, ctx, user):
        for it in items:
            set_result(db, db.get(MakeupRequest, it["request_id"]), it["result"], user, it.get("reason"))
        return len(items)


# ---------------- חוסרים (053) ----------------

def missing_for_student(db: Session, student_id: int, start: date | None = None, end: date | None = None,
                        subject_ids: set[int] | None = None) -> list[dict]:
    """שירות אחד: מבחן שנעדרה בו (U1: מיד כשהוזנה נוכחות), בוחן או צפייה שחסרה. דחייה מאושרת לא נספרת."""
    out = []
    q = (db.query(AttendanceResult, Event).join(Event, Event.id == AttendanceResult.event_id)
         .filter(AttendanceResult.student_id == student_id, AttendanceResult.status == ResultStatus.entered,
                 AttendanceResult.attendance == Attendance.absent, Event.list_status != ListStatus.none))
    if start:
        q = q.filter(Event.date >= start)
    if end:
        q = q.filter(Event.date <= end)
    for r, e in q.all():
        if subject_ids is not None and e.subject_id not in subject_ids:
            continue
        done = db.query(Debt).filter(Debt.student_id == student_id, Debt.event_id == e.id,
                                     Debt.status == DebtStatus.closed_passed).first() is not None
        out.append({"kind": "exam", "kind_label": "מבחן", "item": e.title, "date": e.date.isoformat(),
                    "subject": e.subject.name if e.subject else None, "subject_id": e.subject_id, "completed": done})
    q2 = db.query(QuizRecord).filter(QuizRecord.student_id == student_id, QuizRecord.present.is_(False))
    if start:
        q2 = q2.filter(QuizRecord.date >= start)
    if end:
        q2 = q2.filter(QuizRecord.date <= end)
    for qr in q2.all():
        if subject_ids is not None and qr.subject_id not in subject_ids:
            continue
        out.append({"kind": qr.kind, "kind_label": QUIZ_KIND_LABEL.get(qr.kind, qr.kind), "item": qr.item_name,
                    "date": qr.date.isoformat(), "subject": qr.subject.name if qr.subject else None,
                    "subject_id": qr.subject_id, "completed": False})
    out.sort(key=lambda x: x["date"])
    return out


def my_results(db: Session, student_id: int) -> list[dict]:
    """תוצאות ונוכחות לתלמידה – services/attendance.student_results (רק אחרי אישור, בלי ציון)."""
    from .attendance import student_results
    return student_results(db, student_id)
