"""ייבוא לוח המוסד מאקסל (U15, #456): חגים וחופשות לכל השנה בבת אחת, במקום הוספה אחת אחת.

תבנית ייבוא רגילה של `services/importer.py` (תצוגה מקדימה, ושמירה רק אחרי אישור). כל שורה היא תקופה:
    תאריך התחלה · תאריך סיום (רשות; בלי – יום אחד) · סוג (חג / חופשה) · שם · הערה (רשות)

- תאריך: תא תאריך של אקסל, או טקסט יום/חודש/שנה (גם עם נקודה או מקף), או yyyy-mm-dd (החלטה 1662).
- הסוגים: רק אלה שבלוח המוסד היום (`DayType`: חג, חופשה). אין סוג נפרד ל"יום חסום" – יום שהמוסד
  לא פועל בו נרשם כחופשה (החלטה 1660).
- שורה שכל הימים שלה כבר בלוח עם אותו סוג ואותו שם: "כבר קיים בלוח", ולא נוצרת שוב. שורה זהה בקובץ: כפולה.
- אזהרה: מבחנים שכבר נקבעו בימים שנחסמים מוצגים בתצוגה המקדימה (`data["exams"]`), ולא זזים לבד –
  הם מסומנים לטיפול, והמרכזת מקבלת הודעה (החלטה 1661).
- השמירה רק דרך `school_calendar.set_period` (היסטוריה, school_days, `InstitutionCalendarChanged`).
- ההערה נשארת בשורת הייבוא (import_rows) בלבד: בלוח המוסד אין שדה הערה (החלטה 1663).
"""
from __future__ import annotations

import re
from datetime import date, timedelta

from sqlalchemy.orm import Session

from ..models import EXAM_TYPES, DayType, Event, InstitutionDay, User
from . import app_settings
from .clash import ACTIVE
from .importer import Template, register
from .school_calendar import MAX_PERIOD_DAYS, set_period
from .util import fmt_date

START, END, TYPE, NAME, NOTE = "תאריך התחלה", "תאריך סיום", "סוג", "שם", "הערה"
NAME_MAX = 200

TYPE_BY_LABEL = {"חג": DayType.holiday, "חופשה": DayType.vacation,
                 "holiday": DayType.holiday, "vacation": DayType.vacation}
TYPE_LABEL = {DayType.holiday: "חג", DayType.vacation: "חופשה"}

# מספר סידורי של תאריך באקסל (תא שעוצב כמספר): ימים מ-30.12.1899. טווח סביר בלבד, כדי לא לבלבל עם שנה
EXCEL_EPOCH = date(1899, 12, 30)
EXCEL_SERIAL = range(20000, 80000)

_DMY = re.compile(r"^(\d{1,2})[./\-](\d{1,2})[./\-](\d{2}|\d{4})$")
_ISO = re.compile(r"^(\d{4})-(\d{1,2})-(\d{1,2})$")


def parse_day(value: str) -> date | None:
    """תאריך מתא בקובץ. None = ריק. ValueError = לא תאריך."""
    v = (value or "").strip()
    if not v:
        return None
    if v.isdigit() and int(v) in EXCEL_SERIAL:
        return EXCEL_EPOCH + timedelta(days=int(v))
    m = _ISO.match(v)
    if m:
        return date(int(m[1]), int(m[2]), int(m[3]))
    m = _DMY.match(v)
    if m:
        year = int(m[3]) + (2000 if len(m[3]) == 2 else 0)
        return date(year, int(m[2]), int(m[1]))
    raise ValueError(v)


def _days(start: date, end: date) -> list[date]:
    return [start + timedelta(days=i) for i in range((end - start).days + 1)]


def exams_on(db: Session, days: list[date]) -> list[dict]:
    """מבחנים פעילים (פורסמו או ממתינים לאישור) בימים שנחסמים. סוג שמותר ביום שאינו יום לימודים לא מוצג,
    כמו במאזין של שינוי הלוח (החלטה 1151)."""
    if not days:
        return []
    from .events import NON_SCHOOL_DAY_TYPES_KEY
    exempt = set(app_settings.get(NON_SCHOOL_DAY_TYPES_KEY, db))
    rows = (db.query(Event)
            .filter(Event.date.in_(days), Event.type.in_(list(EXAM_TYPES)), Event.status.in_(ACTIVE))
            .order_by(Event.date, Event.id).all())
    return [{"id": e.id, "title": e.title, "date": e.date.isoformat(), "date_text": fmt_date(e.date),
             "owner": e.owner.full_name if e.owner else ""}
            for e in rows if e.type.value not in exempt]


@register
class CalendarTemplate(Template):
    kind = "calendar"
    title = "לוח המוסד: חגים וחופשות"
    columns = [START, TYPE, NAME]
    optional_columns = [END, NOTE]
    queue_unknown = False  # אין מה לשייך ידנית: שורה לא תקינה היא שגיאה
    check_duplicate_file = False  # קובץ חוזר לא נחסם: שורה שכבר בלוח מסומנת "כבר קיים" (החלטה 1662)

    def _read(self, row: dict) -> tuple[date, date, DayType, str] | str:
        """הפענוח של שורה, או סיבת שגיאה בעברית."""
        try:
            start = parse_day(row.get(START, ""))
        except ValueError:
            return "תאריך ההתחלה לא תקין. אפשר תאריך של אקסל או יום/חודש/שנה"
        if start is None:
            return "חסר תאריך התחלה"
        try:
            end = parse_day(row.get(END, "")) or start
        except ValueError:
            return "תאריך הסיום לא תקין. אפשר תאריך של אקסל או יום/חודש/שנה"
        if end < start:
            return "תאריך הסיום לפני תאריך ההתחלה"
        if (end - start).days + 1 > MAX_PERIOD_DAYS:
            return f"אפשר עד {MAX_PERIOD_DAYS} ימים בשורה אחת"
        type_ = TYPE_BY_LABEL.get((row.get(TYPE) or "").strip())
        if type_ is None:
            return "סוג לא מוכר. אפשר: חג או חופשה"
        name = (row.get(NAME) or "").strip()
        if not name:
            return "חסר שם"
        if len(name) > NAME_MAX:
            return f"השם ארוך מדי (עד {NAME_MAX} תווים)"
        return start, end, type_, name

    def key(self, row: dict):
        """שורה כפולה בקובץ: אותה תקופה, אותו סוג ואותו שם."""
        got = self._read(row)
        if isinstance(got, str):
            return None
        start, end, type_, name = got
        return (start.isoformat(), end.isoformat(), type_.value, name)

    def classify(self, db: Session, row: dict, ctx: dict):
        got = self._read(row)
        if isinstance(got, str):
            return "error", got
        start, end, type_, name = got
        days = _days(start, end)
        existing = {d.date: d for d in db.query(InstitutionDay).filter(InstitutionDay.date.in_(days))}
        if len(existing) == len(days) and all(d.type == type_ and d.name == name for d in existing.values()):
            return "duplicate", "כבר קיים בלוח"
        changed = sum(1 for d in existing.values() if d.type != type_ or d.name != name)
        label = f"{TYPE_LABEL[type_]}: {name}" + ("" if len(days) == 1 else f" ({len(days)} ימים)")
        if changed:
            label += f" · {changed} ימים שכבר בלוח יקבלו את השם והסוג האלה"
        # מבחנים רק בימים שעוד אינם בלוח: על יום שכבר היה חג או חופשה הם כבר סומנו קודם
        exams = exams_on(db, [d for d in days if d not in existing])
        return "ok", {"start": start.isoformat(), "end": end.isoformat(), "type": type_.value, "name": label,
                      "title": name, "days": len(days), "exams": exams}

    def save(self, db: Session, items: list[dict], ctx: dict, user: User) -> int:
        saved = 0
        for it in items:
            start, end = date.fromisoformat(it["start"]), date.fromisoformat(it["end"])
            type_ = DayType(it["type"])
            days = _days(start, end)
            existing = db.query(InstitutionDay).filter(InstitutionDay.date.in_(days)).all()
            if len(existing) == len(days) and all(d.type == type_ and d.name == it["title"] for d in existing):
                continue  # נוסף ללוח בין התצוגה המקדימה לשמירה
            set_period(db, start, end, type_, it["title"], actor=user, auto_move=False,
                       action="ייבוא ללוח המוסד מאקסל")
            saved += 1
        return saved

    def template_columns(self) -> list[str]:
        return [START, END, TYPE, NAME, NOTE]

    def sample(self, db: Session, ctx: dict) -> list[list]:
        """שורות דוגמה בתבנית להורדה, לפי template_columns. למחוק לפני ההעלאה."""
        return [["14/12/2031", "21/12/2031", "חופשה", "דוגמה: חופשת חנוכה", "שורת דוגמה – למחוק לפני ההעלאה"],
                ["29/09/2031", "", "חג", "דוגמה: חג של יום אחד", ""]]
