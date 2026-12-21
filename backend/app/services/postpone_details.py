"""פרטים לפי עילה בבקשת דחייה (V5, החלטה 1592): שמחה משפחתית ומחלה מחייבות פרטים, לכל עילה יש הערה אופציונלית.

המיפוי מתווית העילה (`postponement.reasons`) לסוג הפרטים נמצא כאן בלבד (`DETAIL_KIND_BY_REASON`), והלקוח מקבל
אותו מהשרת (`postpone_state`, `/auth/me`). הפרטים נשמרים בעמודה `details` (JSONB) עם השדה `kind`; ההערה בעמודה `note`.
"""
from __future__ import annotations

from datetime import date

from ..clock import today
from ..security import bad

NOTE_MAX = 500
SIMCHA_OTHER_MAX = 100

FAMILY_EVENT = "family_event"
ILLNESS = "illness"

# תווית עילה -> סוג פרטים. עילה שאינה כאן: בלי פרטים חובה, רק הערה
DETAIL_KIND_BY_REASON: dict[str, str] = {
    "שמחה משפחתית": FAMILY_EVENT,
    "אירוע משפחתי": FAMILY_EVENT,  # התווית הישנה: בהגדרות ששמורות מלפני ההחלפה
    "מחלה": ILLNESS,
}

SIMCHA_TYPES = {"wedding": "חתונה", "brit": "ברית", "bar_mitzvah": "בר מצווה", "bat_mitzvah": "בת מצווה",
                "other": "אחר"}
KINSHIP_NAMES = {1: "קרבה ראשונה", 2: "קרבה שנייה", 3: "קרבה שלישית", 4: "קרבה רביעית"}


def kind_for(reason: str | None) -> str | None:
    return DETAIL_KIND_BY_REASON.get(reason or "")


def _date(value: object, what: str) -> date:
    try:
        return date.fromisoformat(str(value))
    except ValueError:
        bad(f"{what}: תאריך לא תקין")
    raise AssertionError  # pragma: no cover


def clean_note(note: str | None) -> str | None:
    note = (note or "").strip() or None
    if note is not None and len(note) > NOTE_MAX:
        bad(f"ההערה למרכזת ארוכה מדי (עד {NOTE_MAX} תווים)")
    return note


def clean_details(reason: str, details: dict | None) -> dict | None:
    """מנקה ומאמתת את הפרטים לפי סוג העילה. עילה בלי סוג פרטים: מתעלמת מהפרטים."""
    kind = kind_for(reason)
    if kind is None:
        return None
    d = details if isinstance(details, dict) else {}
    if kind == FAMILY_EVENT:
        stype = d.get("simcha_type")
        if stype not in SIMCHA_TYPES:
            bad("יש לבחור את סוג השמחה")
        other = str(d.get("simcha_other") or "").strip()
        if stype == "other":
            if not other:
                bad("יש לכתוב איזו שמחה")
            if len(other) > SIMCHA_OTHER_MAX:
                bad(f"תיאור השמחה ארוך מדי (עד {SIMCHA_OTHER_MAX} תווים)")
        if not d.get("date"):
            bad("יש לבחור את תאריך השמחה")
        when = _date(d["date"], "תאריך השמחה")
        kin = d.get("kinship")
        if isinstance(kin, bool) or kin not in KINSHIP_NAMES:
            bad("יש לבחור את מידת הקרבה")
        return {"kind": kind, "simcha_type": stype, **({"simcha_other": other} if stype == "other" else {}),
                "date": when.isoformat(), "kinship": kin}
    # מחלה: מתאריך (חובה), עד תאריך (אופציונלי, לא לפני "מתאריך")
    if not d.get("from"):
        bad("יש לבחור באילו ימים לא הרגשת טוב (מתאריך)")
    start = _date(d["from"], "מתאריך")
    if start > today():
        bad("'מתאריך' לא יכול להיות בעתיד")
    out: dict = {"kind": kind, "from": start.isoformat()}
    if d.get("to"):
        end = _date(d["to"], "עד תאריך")
        if end > today():
            bad("'עד תאריך' לא יכול להיות בעתיד")
        if end < start:
            bad("'עד תאריך' לא יכול להיות לפני 'מתאריך'")
        out["to"] = end.isoformat()
    return out


def summary(details: dict | None) -> str:
    """שורה קצרה לטקסט חופשי (היסטוריה, מסך הבית של המרכזת). הלקוח מציג את הפרטים לפי הקודים."""
    if not details:
        return ""
    if details.get("kind") == FAMILY_EVENT:
        t = details.get("simcha_other") if details.get("simcha_type") == "other" else SIMCHA_TYPES.get(
            details.get("simcha_type", ""), "")
        return f"{t}, {_fmt(details.get('date'))}, {KINSHIP_NAMES.get(details.get('kinship', 0), '')}"
    if details.get("kind") == ILLNESS:
        to = details.get("to")
        return f"חולה: {_fmt(details.get('from'))}" + (f" עד {_fmt(to)}" if to else "")
    return ""


def _fmt(iso: str | None) -> str:
    return date.fromisoformat(iso).strftime("%d/%m/%Y") if iso else ""
