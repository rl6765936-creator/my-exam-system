from datetime import date, time

WEEKDAYS = ["שני", "שלישי", "רביעי", "חמישי", "שישי", "שבת", "ראשון"]

EVENT_TYPE_LABEL = {
    "internal_exam": "מבחן פנימי", "external_exam": "מבחן חיצוני", "submission": "הגשה", "project": "פרויקט",
    "trip": "טיול", "activity": "פעילות",
}
EVENT_STATUS_LABEL = {
    "draft": "טיוטה (מועד לא סופי)", "pending": "ממתין לאישור", "published": "מפורסם", "rejected": "נדחה",
    "expired": "בוטל – עבר הזמן", "cancelled": "בוטל",
}
ATT_LABEL = {
    "not_entered": "טרם הוזן", "present": "נכחה", "absent": "נעדרה", "passed": "עברה", "failed": "לא עברה",
    "postponed": "נדחה באישור",
}
DEBT_REASON_LABEL = {"absent": "נעדרה", "failed": "לא עברה", "postponed": "דחייה מאושרת"}
DEBT_REASON_STUDENT = {"absent": "נעדרת", "failed": "לא עברת", "postponed": "דחייה מאושרת"}
DEBT_STATUS_LABEL = {
    "open": "פתוחה", "in_progress": "בתהליך", "closed_passed": "נסגרה – עברה", "closed_manual": "נסגרה ידנית",
    "cancelled": "בוטלה",
}
MR_STATUS_LABEL = {
    "pending_eligibility": "ממתינה לזכאות", "rejected": "נדחתה", "eligible": "זכאות אושרה",
    "pending_assignment": "ממתינה לאישור שיבוץ", "assigned": "שובצה", "passed": "עברה", "failed": "לא עברה",
    "no_show": "לא הגיעה", "cancelled": "בוטלה",
}
SLOT_STATUS_LABEL = {
    "published": "פורסם", "changed": "שונה", "cancelled": "בוטל", "held": "התקיים – ממתין לתוצאות",
    "done": "הושלם",
}
REQ_STATUS_LABEL = {
    "pending": "ממתינה", "approved": "אושרה", "rejected": "נדחתה", "cancelled": "בוטלה", "expired": "בוטלה – עבר הזמן",
}
REQ_KIND_LABEL = {"create": "יצירה", "date": "שינוי תאריך", "cancel": "ביטול", "list": "שינוי רשימה", "chain": "שרשרת החלפות"}
POSTPONE_STATUS_LABEL = {"pending": "ממתינה", "approved": "אושרה", "rejected": "נדחתה", "cancelled": "בוטלה"}
GRAD_STATUS_LABEL = {"no_cert": "בוגרת – ללא תעודה", "waiting_cert": "ממתינה לתעודה", "got_cert": "קיבלה תעודה"}
CALL_PREF_LABEL = {"two_days": "יומיים לפני", "one_day": "יום לפני", "morning": "בבוקר המבחן", "none": "בלי תזכורת"}


def fmt_date(d: date | None) -> str:
    if d is None:
        return ""
    return f"יום {WEEKDAYS[d.weekday()]}, {d.day}.{d.month}.{d.year}"


def fmt_time(t: time | None) -> str:
    return t.strftime("%H:%M") if t else ""
