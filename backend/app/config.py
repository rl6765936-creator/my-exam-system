"""הגדרות פריסה: חיבורים, מפתחות, ספקים. הגדרות עסקיות נמצאות בטבלת settings (services/app_settings.py)."""
import os
from dataclasses import dataclass, field
from email.utils import parseaddr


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
# כתובת השולחת לדוגמה. בסביבה פרוסה עם smtp אסור להשאיר אותה (החלטה 942)
PLACEHOLDER_SMTP_FROM = "exams@example.org"


def with_scheme(url: str) -> str:
    """ב-Render מתקבל שם מארח בלי https:// – משלימים. בלי / בסוף. כתובת עם סכמה נשארת כמו שהיא (החלטה 940)."""
    url = url.strip().rstrip("/")
    if url and not url.lower().startswith(("http://", "https://")):
        url = f"https://{url}"
    return url


def url_list(raw: str) -> list[str]:
    """רשימת כתובות מופרדות בפסיקים (CORS_ORIGINS), כל אחת עם סכמה."""
    return [u for u in (with_scheme(o) for o in raw.split(",")) if u]


@dataclass
class Settings:
    database_url: str = field(default_factory=lambda: _env("DATABASE_URL", "postgresql+psycopg://exam:exam@localhost:5432/exam"))
    jwt_secret: str = field(default_factory=lambda: _env("JWT_SECRET", DEV_JWT_SECRET))
    jwt_hours: int = 12
    frontend_url: str = field(default_factory=lambda: _env("FRONTEND_URL", "http://localhost:5173"))
    cors_origins: str = field(default_factory=lambda: _env("CORS_ORIGINS", "http://localhost:5173"))
    # ---- קבצים (אפיון טכנולוגי §8.3) ----
    # local = תיקייה על הדיסק (UPLOAD_DIR). אחסון ענן (💬 R2) יתווסף כמימוש נוסף של אותו מתאם.
    storage_backend: str = field(default_factory=lambda: _env("STORAGE_BACKEND", "local"))
    upload_dir: str = field(default_factory=lambda: _env("UPLOAD_DIR", "./uploads"))
    max_upload_mb: int = 20
    # סיומות מותרות: PDF, DOCX, XLSX ותמונות. בלי DOC ו-XLS הישנים (החלטה 84).
    upload_extensions: tuple = (".pdf", ".docx", ".xlsx", ".png", ".jpg", ".jpeg", ".gif", ".webp")
    # תוקף הקישור החתום להורדה, בשניות (החלטה 85).
    signed_url_seconds: int = 300
    # ייבוא אקסל: קובץ גדול מזה (KB) מפוענח כמשימת רקע imports.process (אפיון טכנולוגי §6, §9; החלטה 133)
    import_background_kb: int = 300
    # מייל: console (ברירת מחדל, רק לוג) או smtp
    email_backend: str = field(default_factory=lambda: _env("EMAIL_BACKEND") or "console")  # ריק = console (החלטה 941)
    smtp_host: str | None = field(default_factory=lambda: _env("SMTP_HOST"))
    smtp_port: int = field(default_factory=lambda: int(_env("SMTP_PORT", "587")))
    smtp_user: str | None = field(default_factory=lambda: _env("SMTP_USER"))
    smtp_password: str | None = field(default_factory=lambda: _env("SMTP_PASSWORD"))
    smtp_from: str = field(default_factory=lambda: _env("SMTP_FROM", PLACEHOLDER_SMTP_FROM))
    # SMTP_SSL=1: חיבור מוצפן מההתחלה (בדרך כלל פורט 465). אחרת STARTTLS (פורט 587), אלא אם SMTP_STARTTLS=0
    smtp_ssl: bool = field(default_factory=lambda: _env("SMTP_SSL", "0") == "1")
    smtp_starttls: bool = field(default_factory=lambda: _env("SMTP_STARTTLS", "1") == "1")
    smtp_timeout: int = 20
    # שם השולחת שמוצג בתיבת הדואר, כש-SMTP_FROM הוא כתובת בלבד
    email_from_name: str = "מערכת ניהול מבחנים"
    # ספק שיחות: dummy (ברירת מחדל), twilio או micropay
    caller_backend: str = field(default_factory=lambda: _env("CALLER_BACKEND", "dummy"))
    twilio_account_sid: str | None = field(default_factory=lambda: _env("TWILIO_ACCOUNT_SID"))
    twilio_auth_token: str | None = field(default_factory=lambda: _env("TWILIO_AUTH_TOKEN"))
    twilio_from_number: str | None = field(default_factory=lambda: _env("TWILIO_FROM_NUMBER"))
    micropay_token: str | None = field(default_factory=lambda: _env("MICROPAY_TOKEN"))
    micropay_from: str | None = field(default_factory=lambda: _env("MICROPAY_FROM"))
    micropay_voice: str = field(default_factory=lambda: (_env("MICROPAY_VOICE") or "male").lower())  # male / female
    micropay_base_url: str = field(default_factory=lambda: _env("MICROPAY_BASE_URL") or "https://www.micropay.co.il")
    secretary_phone: str = field(default_factory=lambda: _env("SECRETARY_PHONE", "03-0000000"))
    # משימות רקע (אפיון טכנולוגי §6). הן רצות בתהליך Worker נפרד: python -m app.worker
    # ENABLE_SCHEDULER=1 מריץ את המתזמן גם בתוך תהליך ה-API (רק כשאין Worker, למשל Render חינמי).
    enable_scheduler: bool = field(default_factory=lambda: _env("ENABLE_SCHEDULER", "0") == "1")
    # שבת וחג (services/rest_days, החלטה 900). REST_GUARD=0 רק בבדיקות, כדי שריצה בשבת לא תיחסם
    rest_guard: bool = field(default_factory=lambda: _env("REST_GUARD", "1") == "1")
    # ⏳ שאלה טכנית 11: procrastinate או המתזמן הקיים. ברירת מחדל: המתזמן הקיים (APScheduler).
    job_runner: str = field(default_factory=lambda: _env("JOB_RUNNER", "apscheduler"))
    # שעת המשימות היומיות: ההגדרה jobs.daily_time בטבלת settings (services/app_settings).
    # הסיכום היומי נשלח לכל מרכזת בשעה שלה (U2, החלטה 565): המשימה digest.daily בודקת כל כמה דקות.
    digest_tick_minutes: int = 5
    settings_poll_minutes: int = 5  # כל כמה דקות ה-Worker בודק אם שעת המשימות היומיות השתנתה במסך ההגדרות
    voice_dispatch_minutes: int = 5  # voice.dispatch: כל כמה דקות בודקים אם יש צינתוק לשלוח
    approvals_tick_minutes: int = 5  # אפיון טכנולוגי §6: approvals.tick כל 5 דקות
    job_queue_poll_seconds: int = 5  # כל כמה שניות ה-Worker בודק את תור המשימות
    job_misfire_grace_minutes: int = 60  # ריצה שהתאחרה (Worker עמוס או עלה באיחור) עדיין רצה בטווח הזה
    # ריצה שנשארה running יותר מזה, ונעילת השם שלה פנויה, נחשבת ריצה שהתהליך שלה מת (jobs.recover_stale, החלטה 1360)
    job_stale_minutes: int = 30
    timezone: str = "Asia/Jerusalem"

    # ---- סביבות, ניטור וגיבוי (אפיון טכנולוגי §12, §13.1) ----
    # local (פיתוח) · staging (נתוני דמה) · production (המוסד)
    app_env: str = field(default_factory=lambda: _env("APP_ENV", "local"))
    # כתובת Sentry. ריקה = ניטור כבוי (כך מקומית ובבדיקות).
    sentry_dsn: str | None = field(default_factory=lambda: _env("SENTRY_DSN") or None)
    # גרסה = ה-commit שנפרס. Render מגדיר RENDER_GIT_COMMIT בעצמו.
    release: str | None = field(default_factory=lambda: _env("APP_RELEASE") or _env("RENDER_GIT_COMMIT") or None)
    # הכותרת שבה הפרוקסי האמין כותב את כתובת הלקוחה (FIX58, החלטה 1280). ב-Render: CF-Connecting-IP.
    # ריק = לא קוראות שום כותרת, ומזהה הלקוחה הוא כתובת החיבור (פיתוח מקומי ובבדיקות).
    client_ip_header: str | None = field(default_factory=lambda: _env("CLIENT_IP_HEADER") or None)
    # אחוז הבקשות שנשלחות למדידת ביצועים. 0 = רק שגיאות.
    sentry_traces_sample_rate: float = 0.0
    # §12: שמירת גיבויים 30 יום, בדיקת שחזור פעם ברבעון (3 חודשים).
    backup_retention_days: int = 30
    restore_check_months: int = 3
    # אורך מינימלי ל-JWT_SECRET ב-staging וב-production
    min_secret_length: int = 32

    @property
    def frontend_base(self) -> str:
        """כתובת הלקוח לקישורים (מייל, איפוס סיסמה): תמיד עם סכמה ובלי / בסוף (החלטה 940)."""
        return with_scheme(self.frontend_url)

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
        if not self.frontend_base:
            # ריק = קישורים יחסיים במיילים ובאיפוס סיסמה (החלטה 943)
            errors.append("FRONTEND_URL חייב להיות מוגדר במשתני הסביבה")
        for name in ("frontend_url", "cors_origins"):
            for url in str(getattr(self, name)).split(","):
                url = url.strip()
                if url.lower().startswith("http://"):
                    errors.append(f"{name.upper()} חייב להיות https: {url}")
        if self.caller_backend == "twilio":
            for name in ("twilio_account_sid", "twilio_auth_token", "twilio_from_number"):
                if not getattr(self, name):
                    errors.append(f"{name.upper()} חייב להיות מוגדר במשתני הסביבה (CALLER_BACKEND=twilio)")
        if self.caller_backend == "micropay":
            for name in ("micropay_token", "micropay_from"):
                if not getattr(self, name):
                    errors.append(f"{name.upper()} חייב להיות מוגדר במשתני הסביבה (CALLER_BACKEND=micropay)")
            if self.micropay_voice not in ("male", "female"):
                errors.append(f"MICROPAY_VOICE חייב להיות male או female: {self.micropay_voice}")
            if not self.micropay_base_url.lower().startswith("https://"):
                errors.append("MICROPAY_BASE_URL חייב להיות https")
        if self.email_backend not in ("console", "smtp"):
            errors.append(f"EMAIL_BACKEND לא מוכר: {self.email_backend} (console או smtp)")
        if self.email_backend == "smtp" and not self.smtp_host:
            errors.append("SMTP_HOST חייב להיות מוגדר במשתני הסביבה")
        if self.email_backend == "smtp" and not self.smtp_password:
            errors.append("SMTP_PASSWORD חייב להיות מוגדר במשתני הסביבה")
        if self.email_backend == "smtp" and parseaddr(self.smtp_from or "")[1].lower() in ("", PLACEHOLDER_SMTP_FROM):
            errors.append("SMTP_FROM חייב להיות מוגדר במשתני הסביבה (כתובת השולחת של המוסד)")
        return errors

    # ערכים לשאלות פתוחות (⏳) וערכים שעלולים להשתנות לא נמצאים כאן, אלא בטבלת settings.
    # קוראים אותם רק דרך services/app_settings.get (משימה 106, אפיון טכנולוגי §14).

    # שנת הלימודים: 1 בספטמבר עד 31 באוגוסט.
    school_year_start_month: int = 9


settings = Settings()
