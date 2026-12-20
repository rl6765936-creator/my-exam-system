"""פורמט שגיאות אחיד לכל ה-API: {code, message_he, details} (אפיון טכנולוגי §10.1).

כל HTTPException בקוד (כולל forbid / bad ב-security.py) עובר כאן לפורמט האחיד, וכך גם שגיאות אימות קלט.
אפשר להעביר קוד משלך: raise HTTPException(409, {"code": "clash", "message_he": "...", "details": {...}}).
השדה detail נשאר בגוף התשובה לתאימות לאחור (החלטה 47 ב-DECISIONS.md).
"""
import math
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from starlette.exceptions import HTTPException as StarletteHTTPException

from .models import InvalidEventTransition, InvalidMakeupTransition
from .services.input_rules import InputProblem

# קוד באנגלית (קבוע, לשימוש הלקוח) לפי סטטוס HTTP
CODES: dict[int, str] = {
    400: "bad_request",
    401: "unauthorized",
    403: "forbidden",
    404: "not_found",
    405: "method_not_allowed",
    409: "conflict",
    413: "too_large",
    422: "validation_error",
    500: "server_error",
}

# הודעה כללית בעברית, כשאין הודעה מפורשת מהקוד
DEFAULT_MESSAGES: dict[int, str] = {
    400: "הבקשה לא תקינה",
    401: "לא מחוברת",
    403: "אין הרשאה לפעולה הזו",
    404: "לא נמצא",
    405: "הפעולה לא נתמכת",
    409: "יש התנגשות עם נתונים קיימים",
    413: "הקובץ גדול מדי",
    422: "יש שדות שלא מולאו כמו שצריך",
    500: "אירעה שגיאה בשרת. אפשר לנסות שוב בעוד רגע",
}

VALIDATION_MESSAGE = DEFAULT_MESSAGES[422]


class ErrorOut(BaseModel):
    """גוף התשובה של כל שגיאה. נכנס ל-OpenAPI, וממנו נוצר הטיפוס בלקוח."""
    code: str
    message_he: str
    details: Any = None


# תשובת שגיאה שמתועדת בכל נקודות הקצה (ונכנסת לטיפוסים שנוצרים בלקוח).
# טווח 4XX אחד במקום רשומה לכל סטטוס, כדי שקובץ ה-OpenAPI יישאר קטן.
ERROR_RESPONSES: dict[int | str, dict[str, Any]] = {
    "4XX": {"model": ErrorOut, "description": "שגיאה בפורמט {code, message_he, details}"},
}


def code_for(status: int) -> str:
    return CODES.get(status, "server_error" if status >= 500 else "error")


def _has_hebrew(s: str) -> bool:
    return any("֐" <= ch <= "׿" for ch in s)


def error_body(status: int, detail: Any) -> dict[str, Any]:
    """בונה את גוף השגיאה. detail יכול להיות מחרוזת, או מילון עם code / message_he / details."""
    if isinstance(detail, dict) and "message_he" in detail:
        body = {
            "code": detail.get("code") or code_for(status),
            "message_he": detail["message_he"],
            "details": detail.get("details"),
        }
        body["detail"] = body["message_he"]
        return body
    if isinstance(detail, str) and detail and _has_hebrew(detail):
        message = detail
    else:
        # הודעות באנגלית של המסגרת (למשל "Not Found") לא מוצגות למשתמשת
        message = DEFAULT_MESSAGES.get(status, DEFAULT_MESSAGES[500] if status >= 500 else DEFAULT_MESSAGES[400])
    return {"code": code_for(status), "message_he": message, "details": None, "detail": detail}


def _json_safe(v: Any) -> Any:
    """NaN / Infinity (למשל בשדה input של שגיאת אימות) לא ניתנים לקידוד ב-JSON – מוחזרים כמחרוזת (FIX37)."""
    if isinstance(v, float) and not math.isfinite(v):
        return str(v)
    if isinstance(v, dict):
        return {k: _json_safe(x) for k, x in v.items()}
    if isinstance(v, list | tuple):
        return [_json_safe(x) for x in v]
    return v


def _validation_details(exc: RequestValidationError) -> list[dict[str, Any]]:
    out = []
    for e in exc.errors():
        out.append({"field": ".".join(str(p) for p in e.get("loc", ()) if p != "body"), "type": e.get("type")})
    return out


class ServerErrorMiddleware:
    """שגיאה לא צפויה בשרת: 500 בפורמט האחיד, בעברית (FIX58).

    נרשמת בתוך CORS (ב-main.py לפני CORSMiddleware), כדי שגם לתשובה הזו יהיו כותרות CORS,
    והדפדפן יציג את ההודעה ולא "שגיאת CORS". אחרי שהתשובה נשלחה השגיאה ממשיכה למעלה,
    ונרשמת בלוג וב-Sentry כמו קודם. פרטי השגיאה לא נשלחים ללקוח.
    """

    def __init__(self, app: Any) -> None:
        self.app = app

    async def __call__(self, scope: Any, receive: Any, send: Any) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        started = False

        async def _send(message: Any) -> None:
            nonlocal started
            if message["type"] == "http.response.start":
                started = True
            await send(message)
        try:
            await self.app(scope, receive, _send)
        except Exception:
            if not started:
                await JSONResponse(error_body(500, None), status_code=500)(scope, receive, send)
            raise


def install(app: FastAPI) -> None:
    @app.exception_handler(StarletteHTTPException)
    async def _http(request: Request, exc: StarletteHTTPException):
        return JSONResponse(error_body(exc.status_code, exc.detail), status_code=exc.status_code,
                            headers=getattr(exc, "headers", None))

    @app.exception_handler(InvalidEventTransition)
    async def _event_transition(request: Request, exc: InvalidEventTransition):
        body = error_body(409, {
            "code": "invalid_status_transition",
            "message_he": "אי אפשר להעביר את האירוע מהמצב הנוכחי למצב המבוקש",
            "details": {"from": exc.old.value if exc.old else None, "to": exc.new.value},
        })
        return JSONResponse(body, status_code=409)

    @app.exception_handler(InvalidMakeupTransition)
    async def _makeup_transition(request: Request, exc: InvalidMakeupTransition):
        # חובה, בקשה או מועד השלמה (UML §10.4, §10.5). אותו קוד כמו באירוע, והישות ב-details
        body = error_body(409, {
            "code": "invalid_status_transition",
            "message_he": "אי אפשר לבצע את הפעולה במצב הנוכחי. כדאי לרענן את המסך",
            "details": {"entity": exc.entity, "from": exc.old.value if exc.old else None, "to": exc.new.value},
        })
        return JSONResponse(body, status_code=409)

    @app.exception_handler(RequestValidationError)
    async def _validation(request: Request, exc: RequestValidationError):
        # בדיקת תקינות עם הודעה בעברית (services/input_rules.py): 400 בפורמט האחיד, כמו bad() (QA397/QA398)
        for e in exc.errors():
            problem = (e.get("ctx") or {}).get("error")
            if isinstance(problem, InputProblem):
                field = ".".join(str(p) for p in e.get("loc", ()) if p != "body")
                return JSONResponse(error_body(400, {"message_he": problem.message_he, "details": {"field": field}}),
                                    status_code=400)
        body = {"code": CODES[422], "message_he": VALIDATION_MESSAGE, "details": _validation_details(exc),
                "detail": _json_safe(jsonable_encoder(exc.errors()))}
        return JSONResponse(body, status_code=422)
