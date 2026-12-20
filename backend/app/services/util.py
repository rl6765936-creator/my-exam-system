from datetime import date, time



def plural_he(n: int, one: str, many: str) -> str:
    """מספר עם שם עצם בעברית: 1 = הצורה היחידה בלי ספרה ("בקשת השלמה אחת"), אחרת "N <רבים>"."""
    return one if n == 1 else f"{n} {many}"


WEEKDAYS = ["שני", "שלישי", "רביעי", "חמישי", "שישי", "שבת", "ראשון"]

EVENT_TYPE_LABEL = {
    "internal_exam": "מבחן פנימי", "external_exam": "מבחן חיצוני", "submission": "הגשה", "project": "פרויקט",
    "trip": "טיול", "activity": "פעילות",
}
EVENT_STATUS_LABEL = {
    "draft": "טיוטה (מועד לא סופי)", "pending_approval": "ממתין לאישור", "published": "מפורסם", "rejected": "נדחה",
    "expired": "בוטל – עבר הזמן", "cancelled": "בוטל",
}
ATT_LABEL = {
    "not_entered": "טרם הוזן", "present": "נכחה", "absent": "נעדרה", "passed": "עברה", "failed": "לא עברה",
    "postponed": "נדחה באישור",
}
DEBT_REASON_LABEL = {"absent": "נעדרה", "failed": "לא עברה", "postponement_approved": "דחייה מאושרת"}
DEBT_REASON_STUDENT = {"absent": "נעדרת", "failed": "לא עברת", "postponement_approved": "דחייה מאושרת"}
DEBT_STATUS_LABEL = {
    "open": "פתוחה", "in_progress": "בתהליך", "closed_passed": "נסגרה – עברה", "closed_manual": "נסגרה ידנית",
    "cancelled": "בוטלה",
}
MR_STATUS_LABEL = {
    "awaiting_eligibility": "ממתינה לאישור המרכזת", "eligibility_rejected": "נדחתה", "awaiting_session_choice": "אושרה – לבחור יום",
    "awaiting_exception": "ממתינה לאישור חריגה", "awaiting_placement": "ממתינה לאישור שיבוץ", "placed": "שובצה", "passed": "עברה", "failed": "לא עברה",
    "no_show": "לא הגיעה", "cancelled": "בוטלה", "expired": "פגה – לא אושרה עד יום לפני ההשלמה",
}
SLOT_STATUS_LABEL = {
    "published": "פורסם", "changed": "שונה", "cancelled": "בוטל", "held": "התקיים – ממתין לתוצאות",
    "completed": "הושלם",
}
REQ_STATUS_LABEL = {
    "pending": "ממתינה", "approved": "אושרה", "rejected": "נדחתה", "cancelled": "בוטלה", "expired": "בוטלה – עבר הזמן",
}
REQ_KIND_LABEL = {"create": "יצירה", "date": "שינוי תאריך", "cancel": "ביטול", "list": "שינוי רשימה", "chain": "שרשרת החלפות"}
POSTPONE_STATUS_LABEL = {"pending": "ממתינה", "approved": "אושרה", "rejected": "נדחתה", "cancelled": "בוטלה", "expired": "לא טופלה"}
GRAD_STATUS_LABEL = {"no_cert": "בוגרת – ללא תעודה", "waiting_cert": "ממתינה לתעודה", "got_cert": "קיבלה תעודה"}
ROLE_LABEL = {"coordinator": "מרכזת", "secretary": "מזכירה", "super_role": "תפקיד-על", "student": "תלמידה"}
PERM_LABEL = {"kodesh": "כיתות אם וכל המוסד"}
CALL_PREF_LABEL = {"2_days": "יומיים לפני", "1_day": "יום לפני", "morning": "בבוקר המבחן", "none": "בלי תזכורת"}


def fmt_date(d: date | None) -> str:
    if d is None:
        return ""
    return f"יום {WEEKDAYS[d.weekday()]}, {d.day}.{d.month}.{d.year}"


def fmt_time(t: time | None) -> str:
    return t.strftime("%H:%M") if t else ""


def normalize_national_id(nid: str) -> str:
    """ת"ז כפי שנשמרת: ספרות בלבד, 9 ספרות עם אפסים מובילים."""
    nid = (nid or "").strip()
    return nid.zfill(9) if nid.isdigit() else nid


def valid_national_id(nid: str) -> bool:
    """בדיקת ספרת הביקורת של ת"ז ישראלית: עד 9 ספרות, הסכום המשוקלל מתחלק ב-10."""
    nid = (nid or "").strip()
    if not nid.isdigit() or len(nid) > 9 or int(nid) == 0:
        return False
    total = 0
    for i, ch in enumerate(nid.zfill(9)):
        d = int(ch) * (1 if i % 2 == 0 else 2)
        total += d - 9 if d > 9 else d
    return total % 10 == 0


def with_check_digit(base8: str) -> str:
    """מוסיפה ספרת ביקורת ל-8 ספרות (לנתוני דמו ולבדיקות)."""
    base8 = base8.zfill(8)
    for c in "0123456789":
        if valid_national_id(base8 + c):
            return base8 + c
    raise ValueError(base8)


_HUNDREDS = ["", "ק", "ר", "ש", "ת", "תק", "תר", "תש", "תת", "תתק"]
_TENS = ["", "י", "כ", "ל", "מ", "נ", "ס", "ע", "פ", "צ"]
_UNITS = ["", "א", "ב", "ג", "ד", "ה", "ו", "ז", "ח", "ט"]


def hebrew_year_name(school_year_start: int) -> str:
    """שם השנה העברית של שנת הלימודים שמתחילה בסתיו של school_year_start (FIX70, החלטה 1423), למשל 2026 – תשפ"ז.
    ראש השנה חל תמיד בספטמבר או בתחילת אוקטובר, ולכן השנה העברית היא school_year_start + 3761.
    באותיות בלי האלפים, עם גרשיים לפני האות האחרונה. 15 ו-16 נכתבים ט"ו וט"ז."""
    n = (school_year_start + 3761) % 1000
    tens_units = n % 100
    letters = _HUNDREDS[n // 100] + ({15: "טו", 16: "טז"}.get(tens_units)
                                     or _TENS[tens_units // 10] + _UNITS[tens_units % 10])
    return letters + "'" if len(letters) == 1 else f'{letters[:-1]}"{letters[-1]}'
