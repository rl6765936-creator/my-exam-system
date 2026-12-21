"""ספק AI לעוזרת החכמה לצוות (אפיון §8.9, החלטה 1710).

המערכת לא מדברת ישירות עם שירות AI. כל פנייה עוברת דרך המתאם AIProvider, כמו ספקי המייל והשיחות:
- complete(instructions, text, schema) → dict: מקבל הנחיות, את המשפט של המשתמשת ותבנית JSON, ומחזיר תשובה מובנית.

הספק נבחר לפי ההגדרה AI_BACKEND (ברירת מחדל dummy, שלא פונה החוצה). מה נשלח לספק נקבע ב-services/assistant.py:
רק המשפט, תאריך היום ורשימת הפעולות המותרות. התוכן לא נכתב ללוג.
"""
from __future__ import annotations

import json
import logging
import re
from abc import ABC, abstractmethod
from typing import Any

import httpx

from ..config import settings

log = logging.getLogger("ai")


class AIError(Exception):
    """הספק לא זמין, לא ענה בזמן, או החזיר תשובה לא תקינה. המשתמשת מקבלת "העוזרת לא זמינה כרגע"."""


class AIProvider(ABC):
    """ממשק לספק AI. ספק אמיתי יורש מהמחלקה הזו ומממש את complete."""

    name: str = "abstract"

    @abstractmethod
    def complete(self, instructions: str, text: str, schema: dict[str, Any]) -> dict[str, Any]:
        """מחזיר אובייקט JSON לפי schema. בכישלון זורק AIError."""


def _enum(schema: dict[str, Any], prop: str) -> list:
    return list(schema.get("properties", {}).get(prop, {}).get("enum", []))


class DummyAIProvider(AIProvider):
    """ספק דמה לפיתוח ולבדיקות: לא פונה החוצה. מזהה כמה מילות מפתח בלבד, ומשאיר ריק את כל השאר.

    התשובה צפויה: אותו משפט – אותה תשובה. בבדיקות אפשר לרשום ספק אחר ב-PROVIDERS (תשובה קבועה מראש).
    """

    name = "dummy"

    def complete(self, instructions: str, text: str, schema: dict[str, Any]) -> dict[str, Any]:
        allowed = _enum(schema, "action")
        out: dict[str, Any] = {k: None for k in schema.get("properties", {})}
        out["action"] = "none"
        number = re.search(r"\[מספר\d+\]", text)
        if ("חוב" in text or "השלמ" in text) and "check_debts" in allowed:
            out["action"] = "check_debts"
            out["national_id"] = number.group(0) if number else None
        elif ("לקבוע" in text or "מבחן" in text) and "create_event" in allowed:
            out["action"] = "create_event"
            out["event_type"] = "internal_exam" if "מבחן" in text else None
        elif "דחי" in text and "navigate" in allowed and "/postpone" in _enum(schema, "page"):
            out["action"] = "navigate"
            out["page"] = "/postpone"
        elif " של " in text and "find_student" in allowed:
            out["action"] = "find_student"
            out["student_name"] = text.split(" של ", 1)[1].strip(" ?.") or None
        return out


class OpenAIProvider(AIProvider):
    """OpenAI (Chat Completions) עם תשובת JSON מובנית (json_schema, strict). ההגדרות רק ממשתני סביבה:
    OPENAI_API_KEY, OPENAI_MODEL. בלי ספרייה נוספת: httpx, עם זמן קצוב קצר (ai_timeout_seconds)."""

    name = "openai"
    url = "https://api.openai.com/v1/chat/completions"

    def __init__(self) -> None:
        if not settings.openai_api_key:
            raise AIError("חסר משתנה סביבה: OPENAI_API_KEY")
        self.key = settings.openai_api_key
        self.model = settings.openai_model

    def complete(self, instructions: str, text: str, schema: dict[str, Any]) -> dict[str, Any]:
        body = {
            "model": self.model,
            "messages": [{"role": "system", "content": instructions}, {"role": "user", "content": text}],
            "response_format": {"type": "json_schema",
                                "json_schema": {"name": "assistant_action", "strict": True, "schema": schema}},
        }
        try:
            resp = httpx.post(self.url, json=body, headers={"Authorization": f"Bearer {self.key}"},
                              timeout=settings.ai_timeout_seconds)
        except httpx.HTTPError as exc:
            raise AIError(f"שגיאת רשת מול OpenAI: {exc.__class__.__name__}") from None
        if resp.status_code >= 400:
            # רק הסטטוס ללוג: גוף השגיאה עלול להכיל את המשפט שנשלח
            log.warning("openai error status=%s", resp.status_code)
            raise AIError(f"OpenAI {resp.status_code}")
        try:
            msg = resp.json()["choices"][0]["message"]
            if msg.get("refusal"):
                raise AIError("OpenAI סירבה לענות")
            data = json.loads(msg["content"])
        except (ValueError, KeyError, IndexError, TypeError):
            raise AIError("תשובה לא תקינה מ-OpenAI") from None
        if not isinstance(data, dict):
            raise AIError("תשובה לא תקינה מ-OpenAI")
        return data


# רישום הספקים. ספק נוסף נכנס כאן, עם השם שלו כערך של AI_BACKEND.
PROVIDERS: dict[str, type[AIProvider]] = {
    DummyAIProvider.name: DummyAIProvider,
    OpenAIProvider.name: OpenAIProvider,
}


def provider() -> AIProvider:
    """הספק הפעיל לפי ההגדרה AI_BACKEND. ספק לא מוכר או חסר מפתח – AIError."""
    cls = PROVIDERS.get(settings.ai_backend)
    if cls is None:
        raise AIError(f"ספק AI לא מוכר: {settings.ai_backend!r}")
    return cls()
