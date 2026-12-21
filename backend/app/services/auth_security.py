"""אבטחת התחברות (משימה 107, אפיון טכנולוגי §3.3): נעילה, הגבלת קצב, סיסמה ראשונה ואיפוס.

- נעילה: אחרי auth.lockout_attempts ניסיונות כושלים רצופים החשבון נעול auth.lockout_minutes דקות,
  גם לסיסמה הנכונה. כניסה מוצלחת מאפסת את הספירה. מזהה שלא קיים "ננעל" באותו אופן (בזיכרון),
  כדי שהתשובה לא תגלה אם יש משתמשת כזו (החלטה 151).
- הגבלת קצב: לכל כתובת רשת, לכל נקודת קצה של התחברות ואיפוס, auth.login_rate_per_minute בקשות בדקה.
- סיסמה זמנית: משתמשת שקיבלה סיסמה ממישהי אחרת (יצירת חשבון, איפוס במזכירות) חייבת להחליף אותה.
- איפוס לצוות: קישור במייל, לשימוש אחד, בתוקף auth.reset_link_minutes. במסד נשמר רק גיבוב SHA-256
  של הקישור. קישור חדש מבטל את הקודמים. תלמידות מאופסות במזכירות.

אסור לכתוב ללוג סיסמאות או קישורי איפוס.
"""
from __future__ import annotations

import hashlib
import secrets
import threading
from collections import OrderedDict, deque
from datetime import datetime, timedelta

from fastapi import HTTPException
from sqlalchemy import func
from sqlalchemy.orm import Session

from ..clock import now
from ..config import settings
from ..models import PasswordResetToken, Role, User
from . import app_settings

# ---------------- הודעות ----------------

LOCKED_CODE = "account_locked"


def locked_message(minutes: int) -> str:
    return (f"בגלל כמה ניסיונות כניסה כושלים, הכניסה נחסמה ל-{minutes} דקות. "
            "אפשר לנסות שוב אחר כך, או לפנות למזכירות")


RATE_MESSAGE = "יותר מדי ניסיונות בזמן קצר. כדאי לחכות דקה ולנסות שוב"
FORGOT_MESSAGE = "אם הכתובת רשומה במערכת, נשלח אליה קישור לאיפוס הסיסמה"
BAD_LINK_MESSAGE = "הקישור לאיפוס לא תקין או שפג תוקפו. אפשר לבקש קישור חדש"
CHANGE_REQUIRED_CODE = "password_change_required"
CHANGE_REQUIRED_MESSAGE = "יש להחליף את הסיסמה הזמנית לפני שממשיכים"


def _locked_error(minutes: int) -> HTTPException:
    return HTTPException(423, {"code": LOCKED_CODE, "message_he": locked_message(minutes),
                               "details": {"minutes": minutes}})


# ---------------- הגבלת קצב (בזיכרון התהליך) ----------------

_lock = threading.Lock()
# לפי סדר השימוש האחרון: הראשונה היא זו שלא נראתה הכי הרבה זמן (FIX58)
_hits: OrderedDict[tuple[str, str], deque[datetime]] = OrderedDict()
_MAX_KEYS = 10000  # לא לתת לזיכרון לגדול בלי סוף, גם כשמגיעות בקשות מהרבה כתובות שונות


def check_rate(bucket: str, address: str | None, db: Session | None = None) -> None:
    """זורקת 429 אם מהכתובת הגיעו יותר מדי בקשות לנקודת הקצה בדקה האחרונה."""
    limit = int(app_settings.get("auth.login_rate_per_minute", db))
    t = now()
    key = (bucket, address or "unknown")
    with _lock:
        q = _hits.setdefault(key, deque())
        _hits.move_to_end(key)
        while q and q[0] <= t - timedelta(minutes=1):
            q.popleft()
        if len(q) >= limit:
            raise HTTPException(429, {"code": "rate_limited", "message_he": RATE_MESSAGE})
        q.append(t)
        while len(_hits) > _MAX_KEYS:  # הכתובת שלא נראתה הכי הרבה זמן יוצאת ראשונה (LRU)
            _hits.popitem(last=False)


def reset_state() -> None:
    """ניקוי הגבלת הקצב והנעילות בזיכרון (בבדיקות)."""
    with _lock:
        _hits.clear()
        _phantoms.clear()


# ---------------- נעילה ----------------

# מזהים שלא שייכים לאף משתמשת: מספר כישלונות ונעילה, כדי לענות בדיוק כמו לחשבון קיים
_phantoms: dict[str, tuple[int, datetime | None]] = {}


def _phantom_key(identifier: str) -> str:
    return hashlib.sha256((identifier or "").strip().lower().encode()).hexdigest()


def _limits(db: Session) -> tuple[int, int]:
    return int(app_settings.get("auth.lockout_attempts", db)), int(app_settings.get("auth.lockout_minutes", db))


def lock_row(db: Session, user: User) -> User:
    """נועלת את שורת המשתמשת עד סוף הטרנזקציה וקוראת אותה מחדש מהמסד (FIX58, החלטה 1280).

    כך בקשות מקבילות לאותו חשבון נבדקות אחת אחרי השנייה: כל אחת רואה את הכישלונות של הקודמות,
    ואחרי הסף כולן מקבלות 423 בלי שהסיסמה נבדקת.
    """
    return (db.query(User).filter(User.id == user.id).with_for_update().populate_existing().one())


def ensure_not_locked(db: Session, user: User | None, identifier: str) -> None:
    """423 אם החשבון (או המזהה הלא קיים) נעול כרגע."""
    _, minutes = _limits(db)
    if user is not None:
        until = user.locked_until
    else:
        with _lock:
            until = _phantoms.get(_phantom_key(identifier), (0, None))[1]
    if until is not None and until > now():
        raise _locked_error(minutes)


def register_failure(db: Session, user: User | None, identifier: str) -> None:
    """ניסיון כושל. בניסיון שמגיע לסף – נעילה ו-423 (אחרת הקוראת מחזירה 401). ה-commit כאן."""
    attempts, minutes = _limits(db)
    t = now()
    if user is not None:
        if user.locked_until is not None and user.locked_until <= t:
            user.failed_logins, user.locked_until = 0, None  # נעילה קודמת פגה: מתחילות מחדש
        user.failed_logins = (user.failed_logins or 0) + 1
        locked = user.failed_logins >= attempts
        if locked:
            user.locked_until, user.failed_logins = t + timedelta(minutes=minutes), 0
        db.commit()
    else:
        key = _phantom_key(identifier)
        with _lock:
            count, until = _phantoms.get(key, (0, None))
            if until is not None and until > t:
                locked = True  # ננעל בינתיים בבקשה מקבילה: כמו בחשבון קיים, 423 (FIX58)
            else:
                count = 0 if until is not None else count
                count += 1
                locked = count >= attempts
                _phantoms[key] = (0, t + timedelta(minutes=minutes)) if locked else (count, None)
            if len(_phantoms) > 10000:
                _phantoms.clear()
    if locked:
        raise _locked_error(minutes)


def register_success(user: User) -> None:
    user.failed_logins, user.locked_until = 0, None


# ---------------- סיסמאות ----------------

_TEMP_ALPHABET = "abcdefghjkmnpqrstuvwxyz23456789"  # בלי תווים שמתבלבלים (l/1, o/0)


def temp_password(length: int = 10) -> str:
    """סיסמה זמנית אקראית, למסירה לתלמידה. מוצגת פעם אחת למזכירה ולא נשמרת."""
    return "".join(secrets.choice(_TEMP_ALPHABET) for _ in range(length))


def password_problem(db: Session, new: str, current: str | None = None) -> str | None:
    """None אם הסיסמה החדשה תקינה, אחרת הודעה בעברית."""
    min_len = int(app_settings.get("auth.password_min_length", db))
    if len(new or "") < min_len:
        return f"הסיסמה צריכה להיות באורך {min_len} תווים לפחות"
    if current is not None and new == current:
        return "הסיסמה החדשה צריכה להיות שונה מהנוכחית"
    return None


def set_password(user: User, new: str, *, temporary: bool) -> None:
    from ..security import hash_password
    user.password_hash = hash_password(new)
    user.must_change_password = temporary
    register_success(user)


# ---------------- קישור איפוס לצוות ----------------

def _hash_token(raw: str) -> str:
    return hashlib.sha256(raw.encode()).hexdigest()


def staff_by_email(db: Session, email: str) -> User | None:
    """משתמשת צוות פעילה לפי מייל (תלמידות מאופסות במזכירות)."""
    e = (email or "").strip().lower()
    if not e or "@" not in e:
        return None
    rows = [u for u in db.query(User).filter(func.lower(User.email) == e, User.active.is_(True)).all()
            if not u.has(Role.student)]
    return rows[0] if len(rows) == 1 else None


def email_taken(db: Session, email: str | None, *, except_id: int | None = None) -> bool:
    """המייל כבר רשום אצל משתמשת צוות פעילה אחרת, בלי הבדל בין אותיות גדולות לקטנות (FIX48, החלטה 1170).
    שתי משתמשות פעילות עם אותו מייל לא יכולות להיכנס לפי מייל."""
    e = (email or "").strip().lower()
    if not e:
        return False
    rows = db.query(User).filter(func.lower(func.trim(User.email)) == e, User.active.is_(True)).all()
    return any(u.id != except_id and not u.has(Role.student) for u in rows)


def create_reset_token(db: Session, user: User) -> str:
    """קישור חדש. הקודמים שלא נוצלו מבוטלים. מחזירה את הקישור הגולמי (לא נשמר)."""
    t = now()
    db.query(PasswordResetToken).filter(PasswordResetToken.user_id == user.id,
                                        PasswordResetToken.used_at.is_(None)).update({"used_at": t})
    raw = secrets.token_urlsafe(32)
    minutes = int(app_settings.get("auth.reset_link_minutes", db))
    db.add(PasswordResetToken(user_id=user.id, token_hash=_hash_token(raw), created_at=t,
                              expires_at=t + timedelta(minutes=minutes)))
    db.flush()
    return raw


def reset_link(raw: str) -> str:
    # הקישור אחרי # – לא נשלח לשרת ולא נרשם בלוגים של שרת הלקוח (החלטה 153)
    return f"{settings.frontend_base}/reset-password#token={raw}"


def send_reset_email(db: Session, user: User, raw: str) -> None:
    from .notify import render_email, render_email_text, send_email
    minutes = int(app_settings.get("auth.reset_link_minutes", db))
    title = "איפוס סיסמה למערכת ניהול המבחנים"
    # מרכזות פונות כ"המורה" (משוב הבעלים); שאר התפקידים נשארים בשם המלא
    hello = f"שלום המורה {(user.full_name or '').split(' ')[0]}" if user.has("coordinator") else f"שלום {user.full_name}"
    body = (f"{hello},\nביקשת לאפס את הסיסמה. הקישור בתוקף {minutes} דקות ולשימוש אחד.\n"
            "אם לא ביקשת – אפשר להתעלם מההודעה, והסיסמה לא תשתנה.")
    link = reset_link(raw)
    send_email(db, user.email, title, render_email(title, body, link), render_email_text(title, body, link),
               sensitive=True)


def consume_reset_token(db: Session, raw: str) -> User | None:
    """המשתמשת של קישור תקף (לא נוצל, לא פג, חשבון פעיל). מסמנת אותו כמנוצל."""
    if not raw:
        return None
    tok = db.query(PasswordResetToken).filter(PasswordResetToken.token_hash == _hash_token(raw)).first()
    if tok is None or tok.used_at is not None or tok.expires_at <= now():
        return None
    user = db.get(User, tok.user_id)
    if user is None or not user.active or user.has(Role.student):
        return None
    tok.used_at = now()
    return user
