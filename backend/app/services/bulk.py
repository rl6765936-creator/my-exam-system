"""פעולות על הרבה פריטים בבת אחת (U9, #448).

כל פריט עובר את אותה פונקציה של הפעולה הבודדת (אותן בדיקות הרשאה ואותה לוגיקה, כולל היסטוריה והודעות),
בלולאה, בעסקה נפרדת לכל פריט: הצלחה – commit; שגיאה – rollback של הפריט הזה בלבד, והסיבה נשמרת בסיכום.
כשל בפריט אחד לא מבטל את האחרים.

זה השירות היחיד שעושה commit, ולכן קוראים לו רק מנקודת קצה (router), ולא מתוך שירות אחר או מאזין.
"""
from __future__ import annotations

from collections.abc import Callable
from typing import Any

from fastapi import HTTPException
from sqlalchemy.orm import Session

from ..errors import error_body
from ..models import InvalidEventTransition, InvalidMakeupTransition
from ..security import bad

LIMIT = 200  # מקסימום פריטים בבקשה אחת (הלקוח שולח במנות)
TRANSITION_MESSAGE = "אי אפשר לבצע את הפעולה במצב הנוכחי. כדאי לרענן את המסך"


def checked_ids(ids: list[int]) -> list[int]:
    """בלי כפילויות, לפחות אחד, ולא יותר מ-LIMIT."""
    out = list(dict.fromkeys(ids))
    if not out:
        bad("יש לבחור לפחות פריט אחד")
    if len(out) > LIMIT:
        bad(f"אפשר לבצע פעולה על {LIMIT} פריטים לכל היותר בכל פעם")
    return out


def _reason(exc: Exception) -> str:
    if isinstance(exc, HTTPException):
        return str(error_body(exc.status_code, exc.detail)["message_he"])
    return TRANSITION_MESSAGE


def run_each(db: Session, ids: list[int], action: Callable[[int], dict[str, Any] | None]) -> dict[str, Any]:
    """מריצה את action(id) לכל פריט, בעסקה משלו. מחזירה סיכום: כמה הצליחו, כמה נכשלו, ותוצאה לכל פריט
    ({"id", "ok", "reason"} ומה ש-action החזירה)."""
    results: list[dict[str, Any]] = []
    for i in checked_ids(ids):
        try:
            extra = action(i) or {}
            db.commit()
            results.append({"id": i, "ok": True, "reason": None, **extra})
        except (HTTPException, InvalidMakeupTransition, InvalidEventTransition) as exc:
            db.rollback()
            results.append({"id": i, "ok": False, "reason": _reason(exc)})
    done = sum(1 for r in results if r["ok"])
    return {"done": done, "failed": len(results) - done, "results": results}
