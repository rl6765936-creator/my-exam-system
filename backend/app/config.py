"""הגדרות המערכת. כל ברירת מחדל של שאלה פתוחה (⏳) מרוכזת כאן, בהגדרה אחת שקל לשנות."""
import os
from dataclasses import dataclass, field


def _load_dotenv(path: str = ".env") -> None:
    """טעינת קובץ .env מקומי (אם קיים) בלי לדרוס משתני סביבה שכבר הוגדרו."""
    if not os.path.exists(path):
        return
    for line in open(path, encoding="utf-8"):
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            if v.strip() and k.strip() not in os.environ:
                os.environ[k.strip()] = v.strip()


_load_dotenv()


def _env(name: str, default: str | None = None) -> str | None:
    return os.environ.get(name, default)


DEV_JWT_SECRET = "dev-only-secret-change-me"


@dataclass
class Settings:
    database_url: str = field(default_factory=lambda: _env("DATABASE_URL", "postgresql+psycopg://exam:exam@localhost:5432/exam"))
    jwt_secret: str = field(default_factory=lambda: _env("JWT_SECRET", DEV_JWT_SECRET))
    jwt_hours: int = 12
    frontend_url: str = field(default_factory=lambda: _env("FRONTEND_URL", "http://localhost:5173"))
    cors_origins: str = field(default_factory=lambda: _env("CORS_ORIGINS", "http://localhost:5173"))
    upload_dir: str = field(default_factory=lambda: _env("UPLOAD_DIR", "./uploads"))
    max_upload_mb: int = 10
    # מייל: console (ברירת מחדל, רק לוג) או smtp
    email_backend: str = field(default_factory=lambda: _env("EMAIL_BACKEND", "console"))
    smtp_host: str | None = field(default_factory=lambda: _env("SMTP_HOST"))
    smtp_port: int = field(default_factory=lambda: int(_env("SMTP_PORT", "587")))
    smtp_user: str | None = field(default_factory=lambda: _env("SMTP_USER"))
    smtp_password: str | None = field(default_factory=lambda: _env("SMTP_PASSWORD"))
    smtp_from: str = field(default_factory=lambda: _env("SMTP_FROM", "exams@example.org"))
    # SMTP_SSL=1: חיבור מוצפן מההתחלה (בדרך כלל פורט 465). אחרת STARTTLS (פורט 587), אלא אם SMTP_STARTTLS=0
    smtp_ssl: bool = field(default_factory=lambda: _env("SMTP_SSL", "0") == "1")
    smtp_starttls: bool = field(default_factory=lambda: _env("SMTP_STARTTLS", "1") == "1")
    smtp_timeout: int = 20
    # שם השולחת שמוצג בתיבת הדואר, כש-SMTP_FROM הוא כתובת בלבד
    email_from_name: str = "מערכת ניהול מבחנים"
    # ספק שיחות: dummy (ברירת מחדל)
    caller_backend: str = field(default_factory=lambda: _env("CALLER_BACKEND", "dummy"))
    secretary_phone: str = field(default_factory=lambda: _env("SECRETARY_PHONE", "03-0000000"))
    # משימות רקע (אפיון טכנולוגי §6). הן רצות בתהליך Worker נפרד: python -m app.worker
    # ENABLE_SCHEDULER=1 מריץ את המתזמן גם בתוך תהליך ה-API (רק כשאין Worker, למשל Render חינמי).
    enable_scheduler: bool = field(default_factory=lambda: _env("ENABLE_SCHEDULER", "0") == "1")
    # ⏳ שאלה טכנית 11: procrastinate או המתזמן הקיים. ברירת מחדל: המתזמן הקיים (APScheduler).
    job_runner: str = field(default_factory=lambda: _env("JOB_RUNNER", "apscheduler"))
    digest_hour: int = field(default_factory=lambda: int(_env("DIGEST_HOUR", "7")))
    daily_jobs_minute: int = 0  # המשימות היומיות ב-digest_hour:00
    digest_minute: int = 5  # הסיכום היומי אחריהן, כדי שיכלול את מה שהן יצרו
    approvals_tick_minutes: int = 5  # אפיון טכנולוגי §6: approvals.tick כל 5 דקות
    job_queue_poll_seconds: int = 5  # כל כמה שניות ה-Worker בודק את תור המשימות
    job_misfire_grace_minutes: int = 60  # ריצה שהתאחרה (Worker עמוס או עלה באיחור) עדיין רצה בטווח הזה
    timezone: str = "Asia/Jerusalem"

    # ---- סביבות, ניטור וגיבוי (אפיון טכנולוגי §12, §13.1) ----
    # local (פיתוח) · staging (נתוני דמה) · production (המוסד)
    app_env: str = field(default_factory=lambda: _env("APP_ENV", "local"))
    # כתובת Sentry. ריקה = ניטור כבוי (כך מקומית ובבדיקות).
    sentry_dsn: str | None = field(default_factory=lambda: _env("SENTRY_DSN") or None)
    # גרסה = ה-commit שנפרס. Render מגדיר RENDER_GIT_COMMIT בעצמו.
    release: str | None = field(default_factory=lambda: _env("APP_RELEASE") or _env("RENDER_GIT_COMMIT") or None)
    # אחוז הבקשות שנשלחות למדידת ביצועים. 0 = רק שגיאות.
    sentry_traces_sample_rate: float = 0.0
    # §12: שמירת גיבויים 30 יום, בדיקת שחזור פעם ברבעון (3 חודשים).
    backup_retention_days: int = 30
    restore_check_months: int = 3
    # אורך מינימלי ל-JWT_SECRET ב-staging וב-production
    min_secret_length: int = 32

    @property
    def is_deployed(self) -> bool:
        """staging או production: HTTPS בלבד, סודות חובה ממשתני סביבה."""
        return self.app_env in ("staging", "production")

    def deployment_errors(self) -> list[str]:
        """בדיקת הגדרות לפני עלייה. בסביבה פרוסה השרת לא עולה אם יש שגיאה."""
        errors: list[str] = []
        if self.app_env not in ("local", "staging", "production"):
            errors.append(f"APP_ENV לא מוכר: {self.app_env}")
        if not self.is_deployed:
            return errors
        if not self.jwt_secret or self.jwt_secret == DEV_JWT_SECRET or len(self.jwt_secret) < self.min_secret_length:
            errors.append(f"JWT_SECRET חייב להיות מוגדר במשתני הסביבה, באורך {self.min_secret_length} תווים לפחות")
        for name in ("frontend_url", "cors_origins"):
            for url in str(getattr(self, name)).split(","):
                url = url.strip()
                if url.startswith("http://"):
                    errors.append(f"{name.upper()} חייב להיות https: {url}")
        if self.email_backend not in ("console", "smtp"):
            errors.append(f"EMAIL_BACKEND לא מוכר: {self.email_backend} (console או smtp)")
        if self.email_backend == "smtp" and not self.smtp_host:
            errors.append("SMTP_HOST חייב להיות מוגדר במשתני הסביבה")
        if self.email_backend == "smtp" and not self.smtp_password:
            errors.append("SMTP_PASSWORD חייב להיות מוגדר במשתני הסביבה")
        return errors

    # ---- ברירות מחדל לשאלות פתוחות (⏳) ----
    # שאלה 11: ציון מספרי או עבר/לא עבר. כרגע עבר/לא עבר, ציון נשמר ולא מוצג.
    show_numeric_grade: bool = False
    # שאלה 12: אורך שרשרת החלפות. ברירת מחדל 2 החלפות.
    chain_max_swaps: int = 2
    # שאלה 16: צינתוק דלוק כברירת מחדל.
    call_enabled_by_default: bool = True
    # שאלה 23: מגבלת ניסיונות. None = אין מגבלה.
    max_attempts: int | None = None
    # שאלה 24: תזכורת על בקשת זכאות אחרי X ימי לימודים.
    eligibility_reminder_days: int = 3
    # שאלה 25: חובה ותיקה אחרי X חודשים.
    old_debt_months: int = 3
    # 6.1.5: תזכורת למזכירות על רשימה שלא אושרה אחרי 3 ימי לימודים.
    list_reminder_days: int = 3
    # 7.1.5: התראה על טופס חסר כמה ימי לימודים לפני מועד.
    missing_form_days: int = 3
    # 8.2: זמני תגובה.
    approval_hours_normal: int = 48
    approval_hours_urgent: int = 12
    urgent_if_exam_within_days: int = 3
    # 8.1: טווח חיפוש מועדים חלופיים (ימים קדימה).
    alternatives_search_days: int = 60
    # שאלה 8: רשימת עילות לבקשת דחייה.
    postpone_reasons: tuple = ("מחלה", "אירוע משפחתי", "התנגשות עם מבחן אחר", "אחר")
    # שאלה 20: תזכורת לבוגרות – תאריכים בשנה (חודש, יום). ללא סוף, עם "להפסיק לשלוח".
    grad_reminder_dates: tuple = ((1, 15), (7, 15))
    # שנת הלימודים: 1 בספטמבר עד 31 באוגוסט.
    school_year_start_month: int = 9


settings = Settings()
