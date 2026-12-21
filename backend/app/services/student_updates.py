"""איחוד הודעות לתלמידה על אותו אירוע, כל עוד ההודעה הקודמת לא נקראה (#295).

הודעה חדשה נוספת להודעה הקיימת ולא מוחקת אותה. בשינוי תאריך יורדים מהשורות הקודמות רק התאריכים,
כי התלמידה רואה רק את התאריך החדש (החלטה 812).
"""
from __future__ import annotations

import re

from ..models import Notification

NEW_DATE_PREFIX = "המועד החדש:"
# הודעות שהמידע שלהן נמצא בכותרת ("נוספת למבחן: <שם>"), ובגוף יש רק מועד
_HEADLINE_KINDS = {"event_new", "list_added"}
# fmt_date ("יום ראשון, י׳ טבת תשפ״ז (20.12.26)"), ואחריו אולי "בשעה" fmt_time.
# החלופה השנייה: הנוסח הלועזי שלפני FIX80 ("יום שני, 4.1.2027"), בהודעות שנשמרו לפניו ועוד לא נקראו
_WHEN = re.compile(r"יום \S+, (?:[א-ת׳״]+ [א-ת׳״]+(?: [אב]׳)? [א-ת׳״]+ \(\d{1,2}\.\d{1,2}\.\d{2}\)|\d{1,2}\.\d{1,2}\.\d{4})"
                   r"(?: בשעה(?: \d{2}:\d{2})?)?")


def _lines(n: Notification) -> list[str]:
    lines = (n.body or "").splitlines()
    if n.kind in _HEADLINE_KINDS:
        headline = n.title.split(":")[0]
        if headline not in lines:
            lines.insert(0, headline)
    return lines


def merge_details(n: Notification, line: str) -> str:
    """תיקון פרטים: השורה נוספת, ושורה זהה לא נכפלת."""
    lines = _lines(n)
    return "\n".join(lines if line in lines else [*lines, line])


def merge_date_change(n: Notification, line: str) -> str:
    """שינוי תאריך: מה שכבר נכתב נשאר, בלי שום תאריך קודם, ובסוף התאריך החדש."""
    kept: list[str] = []
    new_headline = n.title.split(":")[0]
    for old in _lines(n):
        if n.kind == "event_new" and old == new_headline and new_headline.endswith(" חדש"):
            # ההודעה על המבחן החדש לא נקראה והמועד זז: כותרת שמתאימה להזזה ולא "חדש"
            old = f"המועד של {new_headline.removesuffix(' חדש')} שונה"
        if old.startswith(NEW_DATE_PREFIX):
            continue
        if _WHEN.search(old):
            old = _WHEN.sub("", old).strip(" .")
        if old and old not in kept:
            kept.append(old)
    return "\n".join([*kept, line])
