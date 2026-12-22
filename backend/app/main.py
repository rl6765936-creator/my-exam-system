"""נקודת הכניסה של השרת."""
import logging

from fastapi import Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text
from sqlalchemy.orm import Session

from . import errors
from .config import settings, url_list
from .db import get_db
from .monitoring import HTTPSOnlyMiddleware, init_sentry
from .rest_guard import RestTimeMiddleware
from .routers import attendance, calendar, conflicts, core, events, makeup, makeup_payments, makeup_requests, makeup_sessions, ops, student, voice_calls
from .services import after_exam, lifecycle, makeup as _mk  # noqa: F401  (רישום מאזינים ותבניות ייבוא)
from .services import auto_sync as _sync  # noqa: F401  (E7: מאזיני הסנכרון האוטומטי)
from .services import assistant as assistant_svc
from . import tasks  # noqa: F401  (רישום משימות הרקע)
from .routers import staff_calendar  # E5: הלוח המרכזי לצוות
from .routers import postponements  # P1: בקשות דחייה

logging.basicConfig(level=logging.INFO)


# סביבה פרוסה (staging/production) לא עולה עם הגדרות חסרות או לא בטוחות
_config_errors = settings.deployment_errors()
if _config_errors and settings.is_deployed:
    raise RuntimeError("הגדרות לא תקינות: " + "; ".join(_config_errors))

init_sentry(settings)

app = FastAPI(title="מערכת ניהול מבחנים", version="0.1.0")
app.add_middleware(errors.ServerErrorMiddleware)  # 500 אחיד. הפנימית מכולן, כדי שגם הוא יקבל כותרות CORS (FIX58)
if settings.is_deployed:
    app.add_middleware(HTTPSOnlyMiddleware)
app.add_middleware(RestTimeMiddleware)  # שבת וחג: ה-API סגור (החלטה 900). לפני CORS, כדי שגם ה-503 יקבל כותרות CORS
app.add_middleware(
    CORSMiddleware,
    allow_origins=url_list(settings.cors_origins),
    allow_credentials=True, allow_methods=["*"], allow_headers=["*"],
)
errors.install(app)  # שגיאות בפורמט אחד: {code, message_he, details}


@app.get("/health")
def health(db: Session = Depends(get_db)):
    """בדיקת חיים לספק הענן ולתהליך הפריסה: המסד זמין, ואיזו גרסה רצה. assistant_enabled – האם הלקוח מציג
    את כפתור העוזרת (החלטה 1740)."""
    db.execute(text("SELECT 1"))
    return {"status": "ok", "env": settings.app_env, "commit": settings.release,
            "assistant_enabled": assistant_svc.enabled()}


for r in (core.router, calendar.router, events.router, makeup.router, ops.router, student.router, attendance.router,
          conflicts.router, makeup_sessions.router):
    app.include_router(r, prefix="/api", responses=errors.ERROR_RESPONSES)
app.include_router(makeup_requests.router, prefix="/api", responses=errors.ERROR_RESPONSES)  # M3
app.include_router(makeup_payments.router, prefix="/api", responses=errors.ERROR_RESPONSES)  # PAY, החלטה 1690
app.include_router(voice_calls.router, prefix="/api", responses=errors.ERROR_RESPONSES)  # M6
app.include_router(staff_calendar.router, prefix="/api", responses=errors.ERROR_RESPONSES)  # E5
for r in (postponements.student_router, postponements.router):  # P1
    app.include_router(r, prefix="/api", responses=errors.ERROR_RESPONSES)

from .routers import event_edit  # noqa: E402  E6 (#155): תיקון פרטים, קבצים והיסטוריה לפי ישות
app.include_router(event_edit.router, prefix="/api", responses=errors.ERROR_RESPONSES)


@app.on_event("startup")
def _start_scheduler():
    """המשימות רצות בתהליך Worker נפרד (python -m app.worker). כאן רק כשאין Worker (ENABLE_SCHEDULER=1)."""
    if settings.enable_scheduler:
        from .worker import start_background
        start_background()


# בקשות אישור על התנגשות (E4, #154)
from .routers import approvals as _approvals_router  # noqa: E402
from .routers import super_role as _super_router  # noqa: E402  R1 (#201): תפקיד-על

app.include_router(_approvals_router.router, prefix="/api", responses=errors.ERROR_RESPONSES)
app.include_router(_super_router.router, prefix="/api", responses=errors.ERROR_RESPONSES)

# הודעה לכל הכיתה (U10, #449)
from .routers import class_messages as _class_messages_router  # noqa: E402

app.include_router(_class_messages_router.router, prefix="/api", responses=errors.ERROR_RESPONSES)
from .routers import home_classes as _home_classes_router  # noqa: E402  U11 (#452): ניהול כיתות אם

app.include_router(_home_classes_router.router, prefix="/api", responses=errors.ERROR_RESPONSES)
from .routers import student_passwords as _student_passwords  # noqa: E402  U13 (#454): סיסמאות זמניות לכיתות
app.include_router(_student_passwords.router, prefix="/api", responses=errors.ERROR_RESPONSES)
from .routers import institution as _institution_router  # noqa: E402  U16 (#457): שם הסמינר למסך הכניסה

app.include_router(_institution_router.router, prefix="/api", responses=errors.ERROR_RESPONSES)

from .routers import search as _search_router  # noqa: E402  U6 (#445): חיפוש מהיר בכל המערכת

app.include_router(_search_router.router, prefix="/api", responses=errors.ERROR_RESPONSES)

from .routers import staff_import as _staff_import_router  # noqa: E402  U14 (#455): ייבוא צוות מאקסל
app.include_router(_staff_import_router.router, prefix="/api", responses=errors.ERROR_RESPONSES)

from .routers import assistant as _assistant_router  # noqa: E402  עוזרת חכמה לצוות (החלטה 1740)
app.include_router(_assistant_router.router, prefix="/api", responses=errors.ERROR_RESPONSES)
