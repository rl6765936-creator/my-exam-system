from datetime import date, datetime, time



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
    "awaiting_exception": "ממתינה לאישור חריגה", "awaiting_placement": "ממתינה לאישור שיבוץ", "approved_unpaid": "אושרה, ממתינה לתשלום במזכירות", "placed": "שובצה", "passed": "עברה", "failed": "לא עברה",
    "no_show": "לא הגיעה", "cancelled": "בוטלה", "expired": "פגה – לא אושרה בזמן",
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


# ---------------- תאריך עברי (FIX80, החלטה 1520) ----------------
# המרה לפי האלגוריתם המקובל (מולד תשרי ודחיות ראש השנה), בלי תלות חיצונית.
# date.toordinal() הוא מספר הימים מ-1.1.1 לספירה, וממנו מחשבים.

_HEB_EPOCH = -1373427  # א׳ תשרי שנה 1, באותה ספירת ימים של toordinal
_LETTERS = [(400, "ת"), (300, "ש"), (200, "ר"), (100, "ק"), (90, "צ"), (80, "פ"), (70, "ע"), (60, "ס"), (50, "נ"),
            (40, "מ"), (30, "ל"), (20, "כ"), (10, "י"), (9, "ט"), (8, "ח"), (7, "ז"), (6, "ו"), (5, "ה"), (4, "ד"),
            (3, "ג"), (2, "ב"), (1, "א")]


def gematria(n: int) -> str:
    """מספר באותיות, עם גרש או גרשיים: 1 ← א׳, 15 ← ט״ו, 5787 ← תשפ״ז (בלי האלפים)."""
    n %= 1000
    out = ""
    for value, letter in _LETTERS:
        if value < 100 and n % 100 in (15, 16):  # ט״ו, ט״ז ולא י״ה, י״ו
            out += "ט" + ("ו" if n % 100 == 15 else "ז")
            break
        while n >= value:
            out += letter
            n -= value
    return out + "׳" if len(out) == 1 else out[:-1] + "״" + out[-1]


def _elapsed_days(year: int) -> int:
    """ימים מתחילת הספירה העברית עד מולד תשרי של השנה, אחרי דחיית מולד זקן ולא אד"ו ראש."""
    months = (235 * year - 234) // 19
    parts = 12084 + 13753 * months
    day = months * 29 + parts // 25920
    return day + 1 if (3 * (day + 1)) % 7 < 3 else day


def _year_delay(year: int) -> int:
    """דחיות גט"ד ובטו"תקפט: שנה לא יכולה להיות באורך 356 או 382 ימים."""
    ny0, ny1, ny2 = _elapsed_days(year - 1), _elapsed_days(year), _elapsed_days(year + 1)
    if ny2 - ny1 == 356:
        return 2
    return 1 if ny1 - ny0 == 382 else 0


def _new_year(year: int) -> int:
    return _HEB_EPOCH + _elapsed_days(year) + _year_delay(year)


def _is_leap(year: int) -> bool:
    return (7 * year + 1) % 19 < 7


def _months(year: int) -> list[tuple[str, int]]:
    """חודשי השנה מתשרי, עם מספר הימים. חשוון וכסלו לפי אורך השנה (חסרה, כסדרה או שלמה)."""
    length = _new_year(year + 1) - _new_year(year)
    heshvan = 30 if length % 10 == 5 else 29
    kislev = 29 if length % 10 == 3 else 30
    adar = [("אדר א׳", 30), ("אדר ב׳", 29)] if _is_leap(year) else [("אדר", 29)]
    return [("תשרי", 30), ("חשוון", heshvan), ("כסלו", kislev), ("טבת", 29), ("שבט", 30), *adar,
            ("ניסן", 30), ("אייר", 29), ("סיוון", 30), ("תמוז", 29), ("אב", 30), ("אלול", 29)]


def hebrew_ymd(d: date) -> tuple[int, str, int]:
    """(שנה, שם החודש, יום בחודש). למשל 20.12.2026 ← (5787, "טבת", 10)."""
    fixed = d.toordinal()
    year = (fixed - _HEB_EPOCH) * 98496 // 35975351 + 1  # אורך שנה ממוצע; מתקנים בשתי הלולאות
    while _new_year(year + 1) <= fixed:
        year += 1
    while _new_year(year) > fixed:
        year -= 1
    day = fixed - _new_year(year)
    for name, days in _months(year):
        if day < days:
            return year, name, day + 1
        day -= days
    raise AssertionError(d)  # לא אמור לקרות: סכום החודשים הוא אורך השנה


def heb_date(d: date, with_year: bool = True) -> str:
    """"י׳ טבת תשפ״ז". בלי שנה כשההקשר ברור: "י׳ טבת"."""
    year, month, day = hebrew_ymd(d)
    return f"{gematria(day)} {month} {gematria(year)}" if with_year else f"{gematria(day)} {month}"


def greg_date(d: date) -> str:
    """הלועזי הקצר שמוצג ליד העברי: "20.12.26"."""
    return f"{d.day}.{d.month}.{d.year % 100:02d}"


def fmt_date_heb(d: date | None) -> str:
    """עברי בלבד, עם יום בשבוע. לשיחה הקולית (צינתוק), שבה אין טעם להקריא גם לועזי."""
    if d is None:
        return ""
    return f"יום {WEEKDAYS[d.weekday()]}, {heb_date(d)}"


def fmt_date(d: date | None) -> str:
    """תאריך בטקסט שהשרת שולח (התראות, מיילים, היסטוריה, שגיאות): עברי, ואחריו הלועזי בסוגריים."""
    if d is None:
        return ""
    return f"{fmt_date_heb(d)} ({greg_date(d)})"


def fmt_datetime(t: datetime | None) -> str:
    """"י׳ טבת תשפ״ז 14:05 (20.12.26)"."""
    if t is None:
        return ""
    return f"{heb_date(t.date())} {t:%H:%M} ({greg_date(t.date())})"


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
