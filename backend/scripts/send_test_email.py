"""בדיקת שליחת מייל אמיתית דרך ההגדרות הנוכחיות (Brevo או כל SMTP).

הרצה מתיקיית backend, אחרי הגדרת משתני הסביבה (ראו docs/operations.md, סעיף Brevo):

    python scripts/send_test_email.py someone@example.org

הסקריפט לא מדפיס סיסמאות או מפתחות, ולא נוגע במסד הנתונים.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.config import settings  # noqa: E402
from app.services.notify import _redact, email_provider, render_email, render_email_text  # noqa: E402


def main(argv: list[str]) -> int:
    if len(argv) != 2 or "@" not in argv[1]:
        print("שימוש: python scripts/send_test_email.py כתובת@דוגמה.org")
        return 2
    to = argv[1]
    if settings.email_backend != "smtp":
        print(f"EMAIL_BACKEND={settings.email_backend!r}: לא יישלח מייל אמיתי. הגדירו EMAIL_BACKEND=smtp.")
        return 2
    missing = [n for n, v in (("SMTP_HOST", settings.smtp_host), ("SMTP_USER", settings.smtp_user),
                              ("SMTP_PASSWORD", settings.smtp_password)) if not v]
    if missing:
        print("חסרים משתני סביבה: " + ", ".join(missing))
        return 2
    title = "בדיקת מייל ממערכת ניהול המבחנים"
    body = "אם המייל הזה הגיע, שליחת המיילים מוגדרת נכון.\nשורה שנייה בעברית, לבדיקת כיווניות."
    print(f"שולח דרך {settings.smtp_host}:{settings.smtp_port} מ-{settings.smtp_from} אל {to} ...")
    try:
        email_provider().send(to, title, render_email(title, body, None), render_email_text(title, body, None))
    except Exception as exc:  # noqa: BLE001
        print(f"השליחה נכשלה: {type(exc).__name__}: {_redact(str(exc))}")
        return 1
    print("נשלח בהצלחה. בדקו את תיבת הדואר (וגם את הספאם).")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
