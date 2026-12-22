"""בדיקות קלט משותפות לסכמות הכתיבה (QA397/QA398, החלטה 1531).

כל פונקציה כאן רצה כ-validator של Pydantic ומחזירה ערך נקי, או זורקת `InputProblem` עם הודעה בעברית.
`errors.py` הופך `InputProblem` ל-400 בפורמט `{code, message_he, details}` (כמו `bad()`), ולא ל-422 הכללי.
אורכי הטקסט נלקחים מהעמודות במסד, כדי שערך ארוך מדי לא יגיע למסד ויחזיר 500.
"""
import re
from collections.abc import Callable
from typing import Annotated, Any

from pydantic import BeforeValidator
from sqlalchemy import String

from ..models import Perm, Role, Student, User


class InputProblem(ValueError):
    """קלט לא תקין עם הודעה מוכנה למשתמשת (400)."""

    def __init__(self, message_he: str, field: str | None = None):
        super().__init__(message_he)
        self.message_he = message_he
        self.field = field


# טווח שנת סיום: בכוונה רחב (המפרט לא קובע טווח), ורק דוחה ערכים שברור שהם טעות הקלדה כמו 1900 או 20250
GRADUATION_YEAR_MIN = 2000
GRADUATION_YEAR_MAX = 2100

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s.]+$")
_PHONE_CHARS_RE = re.compile(r"^\+?[0-9\s\-()]+$")
PHONE_MIN_DIGITS, PHONE_MAX_DIGITS = 7, 15


def column_limit(model: Any, column: str) -> int:
    length = model.__table__.c[column].type
    assert isinstance(length, String) and length.length is not None
    return int(length.length)


def _checked_length(value: str, model: Any, column: str, label: str) -> str:
    limit = column_limit(model, column)
    if len(value) > limit:
        raise InputProblem(f"{label} יכול להכיל עד {limit} תווים")
    return value


def required_text(model: Any, column: str, label: str, missing: str) -> Callable[[Any], str]:
    """טקסט חובה: בלי רווחים בקצוות, לא ריק, ולא ארוך מהעמודה. `missing` היא הודעת השדה הריק."""
    def check(v: Any) -> str:
        if not isinstance(v, str):
            raise InputProblem(missing)
        v = v.strip()
        if not v:
            raise InputProblem(missing)
        return _checked_length(v, model, column, label)
    return check


def optional_email(model: Any, column: str = "email") -> Callable[[Any], str | None]:
    def check(v: Any) -> str | None:
        if v is None:
            return None
        if not isinstance(v, str):
            raise InputProblem("כתובת המייל אינה תקינה")
        v = v.strip()
        if not v:
            return None
        _checked_length(v, model, column, "כתובת המייל")
        if not _EMAIL_RE.match(v):
            raise InputProblem("כתובת המייל אינה תקינה")
        return v
    return check


def optional_phone(model: Any, column: str = "phone") -> Callable[[Any], str | None]:
    def check(v: Any) -> str | None:
        if v is None:
            return None
        if not isinstance(v, str):
            raise InputProblem("מספר הטלפון אינו תקין")
        v = v.strip()
        if not v:
            return None
        _checked_length(v, model, column, "מספר הטלפון")
        digits = sum(ch.isdigit() for ch in v)
        if not _PHONE_CHARS_RE.match(v) or not PHONE_MIN_DIGITS <= digits <= PHONE_MAX_DIGITS:
            raise InputProblem("מספר הטלפון אינו תקין")
        return v
    return check


_PHONE_SEPARATORS_RE = re.compile(r"[\s\-]")


def excel_phone(v: Any) -> str:
    """טלפון מתא באקסל, לפני הבדיקה של optional_phone. תא שנשמר כמספר מאבד את ה-0 שבהתחלה
    (0501234567 נקרא 501234567), ולכן: מספר (int, או float שלם) הופך למחרוזת בלי ‎.0, ואם אחרי
    הסרת רווחים ומקפים נשארות 8 או 9 ספרות שלא מתחילות ב-0, מוסיפים 0 בהתחלה."""
    if v is None:
        return ""
    if isinstance(v, bool):
        return str(v)
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    text = str(v).strip()
    bare = _PHONE_SEPARATORS_RE.sub("", text)
    if bare.isdigit() and len(bare) in (8, 9) and not bare.startswith("0"):
        return "0" + text
    return text


def graduation_year(v: Any) -> int | None:
    if v is None:
        return None
    if isinstance(v, bool) or not isinstance(v, int) or not GRADUATION_YEAR_MIN <= v <= GRADUATION_YEAR_MAX:
        raise InputProblem(f"שנת הסיום אינה תקינה. אפשר להזין שנה בין {GRADUATION_YEAR_MIN} ל-{GRADUATION_YEAR_MAX}")
    return v


# תפקידים שהוסרו בהחלטה 800 (R1): עדיין נשלחים מלקוחות ישנים, ונזרקים בשקט כמו שנבדק ב-test_old_roles_cannot_be_assigned
RETIRED_ROLES = ("super_secretary", "management")


def known_values(enum_cls: Any, label_one: str, label_all: str, *, skip: tuple[str, ...] = (),
                 retired: tuple[str, ...] = ()) -> Callable[[Any], list[str]]:
    """רשימת ערכים של Enum: ערך לא מוכר נדחה (במקום להיזרק בשקט).

    `skip` – ערכים מוכרים שלא נקלטים כאן. `retired` – ערכים ישנים שמתעלמים מהם בלי שגיאה."""
    known = {m.value for m in enum_cls} | set(retired)

    def check(v: Any) -> list[str]:
        if not isinstance(v, list) or not all(isinstance(x, str) for x in v):
            raise InputProblem(label_all)
        for x in v:
            if x not in known:
                raise InputProblem(f"{label_one} \"{x}\" אינו מוכר")
        return [x for x in v if x not in skip and x not in retired]
    return check


# טיפוסים מוכנים לסכמות
FirstName = Annotated[str, BeforeValidator(required_text(Student, "first_name", "שם פרטי", "יש למלא שם פרטי"))]
LastName = Annotated[str, BeforeValidator(required_text(Student, "last_name", "שם משפחה", "יש למלא שם משפחה"))]
StudentEmail = Annotated[str | None, BeforeValidator(optional_email(Student))]
StudentPhone = Annotated[str | None, BeforeValidator(optional_phone(Student))]
UserEmail = Annotated[str | None, BeforeValidator(optional_email(User))]
UserPhone = Annotated[str | None, BeforeValidator(optional_phone(User))]
GraduationYear = Annotated[int | None, BeforeValidator(graduation_year)]
Username = Annotated[str, BeforeValidator(required_text(User, "username", "שם המשתמשת", "יש למלא שם משתמשת"))]
FullName = Annotated[str, BeforeValidator(required_text(User, "full_name", "השם המלא", "יש למלא שם מלא"))]


def _roles(v: Any) -> list[str]:
    out = known_values(Role, "התפקיד", "רשימת התפקידים אינה תקינה", skip=("student",),
                       retired=RETIRED_ROLES)(v)
    if not out:
        raise InputProblem("יש לבחור לפחות תפקיד אחד")
    return out


UserRoles = Annotated[list[str], BeforeValidator(_roles)]
UserPerms = Annotated[list[str], BeforeValidator(known_values(Perm, "ההרשאה", "רשימת ההרשאות אינה תקינה"))]
