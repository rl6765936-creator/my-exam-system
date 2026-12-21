"""שכבה לכל ה-API: בשבת ובחג המערכת סגורה (services/rest_days, החלטה 900).

כל בקשה תחת /api מקבלת 503 בפורמט האחיד {code: "rest_day", message_he, details: {reopens_at}}.
/health לא נחסם (ספק הענן בודק אותו כל הזמן).
"""
from fastapi import Request
from fastapi.responses import JSONResponse, Response
from starlette.concurrency import run_in_threadpool
from starlette.middleware.base import BaseHTTPMiddleware

from .db import SessionLocal
from .services import rest_days
from .services.util import greg_date, heb_date


def _reopens_at():
    with SessionLocal() as db:
        return rest_days.reopens_at(db)


class RestTimeMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next) -> Response:
        if request.method == "OPTIONS" or not request.url.path.startswith("/api"):
            return await call_next(request)
        until = await run_in_threadpool(_reopens_at)
        if until is None:
            return await call_next(request)
        d = until.date()
        msg = f"המערכת סגורה בשבת ובחג. היא תחזור לפעול ב-{heb_date(d)} בשעה {until:%H:%M} ({greg_date(d)})"
        body = {"code": "rest_day", "message_he": msg, "details": {"reopens_at": until.isoformat()}, "detail": msg}
        return JSONResponse(body, status_code=503, headers={"Retry-After": "3600"})
