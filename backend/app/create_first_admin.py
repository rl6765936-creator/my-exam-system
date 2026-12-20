"""יצירת מזכירת-על ראשונה בייצור (OPS3, #396). פקודה חד-פעמית, בלי נתוני דמו.

הרצה:  python -m app.create_first_admin --username <שם> --name "<שם מלא>" [--email ...] [--phone ...]

- מסרבת לרוץ אם כבר קיימת משתמשת עם תפקיד-על (בטוחה להרצה חוזרת).
- הסיסמה הזמנית נוצרת אקראית ומוצגת פעם אחת בפלט. אפשר לקבוע אותה במשתנה הסביבה FIRST_ADMIN_PASSWORD
  (ואז היא לא מודפסת). היא לא נכתבת ללוג ולא להיסטוריה.
- הכניסה הראשונה מאלצת החלפת סיסמה (`must_change_password`, משימה 107).
"""
import argparse
import os
import sys

from sqlalchemy import text
from sqlalchemy.orm import Session

from .models import Role, User
from .security import hash_password
from .services import auth_security
from .services.history import record

PASSWORD_ENV = "FIRST_ADMIN_PASSWORD"
EXIT_REFUSED = 2
EXIT_INVALID = 3
_LOCK_KEY = 396_001  # נעילה מייעצת: שתי הרצות במקביל לא יוצרות שתיים


class FirstAdminError(Exception):
    """סירוב או קלט לא תקין. ההודעה בעברית ומיועדת להדפסה."""

    def __init__(self, message: str, code: int):
        super().__init__(message)
        self.code = code


def super_role_exists(db: Session) -> bool:
    return any(Role.super_role.value in (u.roles or []) for u in db.query(User).all())


def create_first_admin(db: Session, *, username: str, full_name: str, email: str | None = None,
                       phone: str | None = None, password: str | None = None) -> tuple[User, str | None]:
    """יוצרת את מזכירת-העל הראשונה ועושה commit. מחזירה (המשתמשת, הסיסמה שנוצרה או None אם נמסרה מבחוץ)."""
    username, full_name = (username or "").strip(), (full_name or "").strip()
    email, phone = (email or "").strip() or None, (phone or "").strip() or None
    if not username or not full_name:
        raise FirstAdminError("חובה למלא שם משתמשת ושם מלא", EXIT_INVALID)
    if db.get_bind().dialect.name == "postgresql":
        db.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": _LOCK_KEY})
    if super_role_exists(db):
        raise FirstAdminError("כבר קיימת משתמשת עם תפקיד-על. הפקודה חד-פעמית ולא נוצר דבר. "
                              "משתמשות נוספות נוצרות במסך הניהול.", EXIT_REFUSED)
    if db.query(User).filter(User.username == username).first():
        raise FirstAdminError("שם המשתמשת תפוס", EXIT_INVALID)
    if auth_security.email_taken(db, email):
        raise FirstAdminError("המייל כבר רשום אצל משתמשת אחרת", EXIT_INVALID)
    generated = None
    if not password:
        password = generated = auth_security.temp_password(16)
    else:
        problem = auth_security.password_problem(db, password)
        if problem:
            raise FirstAdminError(problem, EXIT_INVALID)
    u = User(username=username, full_name=full_name, password_hash=hash_password(password), must_change_password=True,
             roles=[Role.super_role.value, Role.secretary.value], perms=[], phone=phone, email=email)
    db.add(u)
    db.flush()
    record(db, "user", u.id, "יצירת מזכירת-על ראשונה (פקודה חד-פעמית)", new={"roles": u.roles})
    db.commit()
    return u, generated


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="יצירת מזכירת-על ראשונה (חד-פעמי)")
    ap.add_argument("--username", required=True, help="שם המשתמשת לכניסה")
    ap.add_argument("--name", required=True, help="שם מלא")
    ap.add_argument("--email")
    ap.add_argument("--phone")
    args = ap.parse_args(argv)
    from .db import SessionLocal
    with SessionLocal() as db:
        try:
            u, generated = create_first_admin(db, username=args.username, full_name=args.name, email=args.email,
                                              phone=args.phone, password=os.environ.get(PASSWORD_ENV))
        except FirstAdminError as e:
            print(str(e), file=sys.stderr)
            return e.code
    print(f"נוצרה מזכירת-על: {u.username}")
    if generated:
        print(f"סיסמה זמנית (מוצגת פעם אחת, לא נשמרת): {generated}")
    else:
        print(f"הסיסמה הזמנית נלקחה מ-{PASSWORD_ENV}.")
    print("בכניסה הראשונה תידרש החלפת סיסמה.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
