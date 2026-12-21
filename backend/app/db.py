from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, sessionmaker

from .config import settings


def _normalize(url: str) -> str:
    # Render נותן postgres:// או postgresql://; SQLAlchemy עם psycopg 3 צריך postgresql+psycopg://
    if url.startswith("postgres://"):
        url = "postgresql://" + url[len("postgres://"):]
    if url.startswith("postgresql://"):
        url = "postgresql+psycopg://" + url[len("postgresql://"):]
    return url


def direct_url(url: str) -> str:
    """כתובת חיבור ישיר: ספקי Postgres מנוהלים (למשל Neon) מציעים כתובת "pooled" (מארח עם -pooler, מאחורי pgbouncer במצב transaction).
    נעילות advisory ופקודות ברמת session לא עובדות דרכה, לכן כלים חד-פעמיים (טעינת דמו) מסירים את הסיומת. כתובת רגילה לא משתנה."""
    from sqlalchemy.engine import make_url
    parsed = make_url(url)
    host = parsed.host or ""
    first, dot, rest = host.partition(".")
    if first.endswith("-pooler"):
        return parsed.set(host=first[: -len("-pooler")] + dot + rest).render_as_string(hide_password=False)
    return url


# pool_pre_ping + pool_recycle: מסד חיצוני "נרדם" ומנתק חיבורים סרק (Neon autosuspend אחרי 5 דקות); החיבור הבא נפתח מחדש
engine = create_engine(_normalize(settings.database_url), pool_pre_ping=True, pool_recycle=300)
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


class Base(DeclarativeBase):
    pass


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
