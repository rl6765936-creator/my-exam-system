"""ניטור שגיאות (Sentry) ואכיפת HTTPS בסביבות פרוסות. אפיון טכנולוגי §12."""
from __future__ import annotations

import logging
from typing import Any

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import RedirectResponse, Response

from .config import Settings

log = logging.getLogger(__name__)

# שדות שלא יוצאים לכלי הניטור: ת"ז, טלפונים, תוצאות וסיסמאות הם מידע אישי (§12 פרטיות)
_SENSITIVE_HEADERS = {"authorization", "cookie", "set-cookie", "x-csrf-token"}


def scrub_event(event: dict[str, Any], hint: dict[str, Any] | None = None) -> dict[str, Any]:
    """מוחק מהאירוע גוף בקשה, עוגיות, כותרות הזדהות ופרטי משתמשת, לפני שליחה."""
    req = event.get("request")
    if isinstance(req, dict):
        req.pop("data", None)
        req.pop("cookies", None)
        req.pop("query_string", None)
        headers = req.get("headers")
        if isinstance(headers, dict):
            req["headers"] = {k: v for k, v in headers.items() if k.lower() not in _SENSITIVE_HEADERS}
    user = event.get("user")
    if isinstance(user, dict):
        # משאירים רק מזהה פנימי, בלי שם, מייל או כתובת IP
        event["user"] = {"id": user["id"]} if "id" in user else {}
    return event


def init_sentry(cfg: Settings, transport: Any = None) -> bool:
    """מפעיל Sentry רק כש-SENTRY_DSN מוגדר. מחזיר True אם הופעל."""
    if not cfg.sentry_dsn:
        return False
    import sentry_sdk

    kwargs: dict[str, Any] = dict(
        dsn=cfg.sentry_dsn,
        environment=cfg.app_env,
        release=cfg.release,
        # לא אוספים פרטי משתמשת, גוף בקשות, עוגיות, שאילתות או משתנים מקומיים (בהם עלולה להיות ת"ז)
        data_collection={"user_info": False, "cookies": False, "http_bodies": [], "url_query_params": False,
                         "stack_frame_variables": False, "database_query_data": False},
        traces_sample_rate=cfg.sentry_traces_sample_rate,
        before_send=scrub_event,
    )
    if transport is not None:
        kwargs["transport"] = transport
    sentry_sdk.init(**kwargs)
    log.info("Sentry פעיל (סביבה %s)", cfg.app_env)
    return True


class HTTPSOnlyMiddleware(BaseHTTPMiddleware):
    """מאחורי הפרוקסי של ספק הענן: בקשת http מופנית ל-https, וכל תשובה מקבלת HSTS."""

    def __init__(self, app, exempt_paths: tuple[str, ...] = ("/health",)):
        super().__init__(app)
        self.exempt_paths = exempt_paths

    async def dispatch(self, request: Request, call_next) -> Response:
        proto = request.headers.get("x-forwarded-proto", request.url.scheme).split(",")[0].strip()
        if proto != "https" and request.url.path not in self.exempt_paths:
            return RedirectResponse(str(request.url.replace(scheme="https")), status_code=308)
        response = await call_next(request)
        response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
        return response
