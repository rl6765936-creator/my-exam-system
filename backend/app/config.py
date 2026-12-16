"""הגדרות פריסה: חיבורים, מפתחות, ספקים. הגדרות עסקיות נמצאות בטבלת settings (services/app_settings.py)."""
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


@dataclass
class Settings:
    database_url: str = field(default_factory=lambda: _env("DATABASE_URL", "postgresql+psycopg://exam:exam@localhost:5432/exam"))
    jwt_secret: str = field(default_factory=lambda: _env("JWT_SECRET", "dev-only-secret-change-me"))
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
    # ספק שיחות: dummy (ברירת מחדל)
    caller_backend: str = field(default_factory=lambda: _env("CALLER_BACKEND", "dummy"))
    secretary_phone: str = field(default_factory=lambda: _env("SECRETARY_PHONE", "03-0000000"))
    enable_scheduler: bool = field(default_factory=lambda: _env("ENABLE_SCHEDULER", "1") == "1")
    timezone: str = "Asia/Jerusalem"

    # ערכים לשאלות פתוחות (⏳) וערכים שעלולים להשתנות לא נמצאים כאן, אלא בטבלת settings.
    # קוראים אותם רק דרך services/app_settings.get (משימה 106, אפיון טכנולוגי §14).

    # שנת הלימודים: 1 בספטמבר עד 31 באוגוסט.
    school_year_start_month: int = 9


settings = Settings()
