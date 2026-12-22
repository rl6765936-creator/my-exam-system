"""עוזרת חכמה לצוות (אפיון §8.9, החלטה 1740). הלוגיקה וההרשאות – `services/assistant.py` ו-`assistant_chat.py`.

- `GET /api/assistant/hello` – משפט הפתיחה: השם הפרטי והפעולות שמותרות למשתמשת.
- `POST /api/assistant` – המשפט הראשון בלבד, דרך ה-AI (עם הסתרת המספרים והגבלת קצב).
- `POST /api/assistant/event-step` – שיחה ליצירת אירוע, בלי AI: השאלה הבאה או הסיכום, וכל ערך נבדק מחדש.
- `POST /api/assistant/student-debts` – בדיקת חובות לפי ת"ז שנכתבה בחלונית, בלי AI.

העוזרת לא שומרת ולא משנה כלום: היא מחזירה לאן לעבור ומה למלא. השמירה עצמה – בטופס, עם כל הבדיקות הרגילות.
השיחה לא נשמרת בשרת: כל בקשה עומדת בפני עצמה.
"""
import threading
import time
from collections import defaultdict, deque
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import Role, User
from ..security import STAFF, WORKERS, require_roles
from ..services import assistant as svc
from ..services import assistant_chat as chat

router = APIRouter()

UNAVAILABLE = "העוזרת לא זמינה כרגע"
TOO_LONG = f"אפשר לכתוב עד {svc.MAX_TEXT} תווים. כדאי לקצר את המשפט"
TOO_MANY = "יותר מדי בקשות, אפשר לנסות שוב בעוד דקה"
MAX_BODY_TEXT = 1000  # בקשה ענקית נחסמת כבר בקליטה (422). מעל 200 ועד 1000 – 400 בעברית

# הגבלת קצב: עד RATE_LIMIT בקשות ב-RATE_WINDOW שניות לכל משתמשת. בזיכרון של התהליך (פשוט; כל תהליך סופר לעצמו)
RATE_LIMIT = 20
RATE_WINDOW = 60.0
_hits: defaultdict[int, deque[float]] = defaultdict(deque)
_hits_lock = threading.Lock()
_now = time.monotonic  # בבדיקות מחליפים בשעון מזויף


def _rate_ok(user_id: int) -> bool:
    """רושמת את הבקשה ומחזירה False אם המשתמשת כבר הגיעה למכסה בדקה האחרונה (בקשה שנחסמה לא נספרת)."""
    now = _now()
    with _hits_lock:
        q = _hits[user_id]
        while q and now - q[0] >= RATE_WINDOW:
            q.popleft()
        if len(q) >= RATE_LIMIT:
            return False
        q.append(now)
        return True


def reset_rate_limit() -> None:
    with _hits_lock:
        _hits.clear()


class AssistantIn(BaseModel):
    # עד MAX_TEXT תווים (200). הבדיקה בנקודת הקצה, כדי שהשגיאה תהיה 400 בעברית; Field חוסם רק בקשה ענקית
    text: str = Field(max_length=MAX_BODY_TEXT)


class AssistantPrefill(BaseModel):
    """הערכים למסך היעד (עוברים ב-state של הניווט, לא בכתובת). רק מה שמולא מופיע."""
    search: str | None = None  # מסך התלמידות: שם; בקשות השלמה לפי ת"ז: ת"ז
    type: str | None = None
    title: str | None = None
    subject_id: int | None = None
    group: str | None = None  # כמו בטופס: home_class:3 / specialization:2 / institution:
    date: str | None = None
    time: str | None = None
    duration_hours: float | None = None
    teacher_name: str | None = None
    description: str | None = None
    on_behalf_of: int | None = None  # מזכירה: המרכזת של המקצוע שנמצא


class StudentChoice(BaseModel):
    label: str  # שם התלמידה
    sub: str | None  # הכיתה
    search: str  # הערך לחיפוש במסך (link): שם במסך התלמידות, ת"ז בבקשות ההשלמה


class Said(BaseModel):
    """מה שנכתב במשפט הראשון ולא הותאם בדיוק (כמה מתאימים, או אף אחד). השיחה מתאימה בשרת, בלי AI."""
    subject: str | None = Field(default=None, max_length=svc.MAX_SAID)
    group: str | None = Field(default=None, max_length=svc.MAX_SAID)


class NearFill(BaseModel):
    """התאמה קרובה אחת שמולאה מהמשפט הראשון: "כתבת X, ומילאתי Y"."""
    field: Literal["subject", "group"]
    said: str
    label: str


class AssistantOut(BaseModel):
    action: str  # create_event / find_student / check_debts / navigate / none
    link: str | None  # הנתיב בלקוח. None = נשארים במקום, ומציגים את message
    prefill: AssistantPrefill | None
    filled: list[str]  # שמות השדות שמולאו, בעברית
    missing: list[str]  # מה שנאמר ולא נמצא (נשאר ריק)
    message: str
    choices: list[StudentChoice] = []  # כמה תלמידות מתאימות: בוחרים בחלונית, ואז עוברים ל-link
    ask_nid: bool = False  # בדיקת חובות בלי ת"ז: החלונית שואלת עליה (POST /assistant/student-debts)
    said: Said = Said()  # create_event: מקצוע / קבוצה שנכתבו ולא הותאמו – עוברים לשיחה (event-step)
    near: list[NearFill] = []  # create_event: מה שמולא בהתאמה קרובה, לא בשם זהה


class HelloOut(BaseModel):
    message: str


Field_ = Literal["type", "subject", "coordinator", "title", "group", "date", "time", "duration"]


class EventValues(BaseModel):
    """מה שנאסף בשיחה עד עכשיו. אותם שמות כמו AssistantPrefill. השרת בודק כל ערך מחדש."""
    type: str | None = None
    subject_id: int | None = None
    on_behalf_of: int | None = None
    title: str | None = Field(default=None, max_length=MAX_BODY_TEXT)
    group: str | None = Field(default=None, max_length=50)
    date: str | None = Field(default=None, max_length=20)
    time: str | None = Field(default=None, max_length=10)
    duration_hours: float | None = None
    teacher_name: str | None = Field(default=None, max_length=MAX_BODY_TEXT)
    description: str | None = Field(default=None, max_length=MAX_BODY_TEXT)


class Answer(BaseModel):
    field: Field_
    text: str = Field(max_length=svc.MAX_TEXT)


class EventStepIn(BaseModel):
    values: EventValues = EventValues()
    skipped: list[Literal["time", "duration"]] = []  # "דלגי"
    answer: Answer | None = None  # תשובה כתובה לשאלה האחרונה (מותאמת לאפשרויות בלי AI)
    change: Field_ | None = None  # "לשנות משהו": לשאול שוב על השדה הזה
    said: Said = Said()  # מה שנכתב במשפט הראשון ועוד לא הותאם (חוזר בכל תשובה, עד שמגיעים לשדה)


class Option(BaseModel):
    value: str | int | float
    label: str | None  # None: תאריך, שעה או משך – הלקוח מציג לפי הערך


class Ask(BaseModel):
    field: Field_
    key: str  # המפתח ב-values
    options: list[Option]
    optional: bool  # שעה ומשך: אפשר "דלגי"
    reason: str | None = None  # no_match / past / not_school_day / ambiguous: למה נשאלת שוב
    reason_text: str | None = None
    said: str | None = None  # ambiguous / no_match: מה שנכתב במשפט הראשון
    all_options: list[Option] = []  # ambiguous: כל האפשרויות ("אחרת"); options – רק הקרובות


class AutoFilled(BaseModel):
    field: Field_
    label: str | None
    said: str | None = None  # מולא מהתאמה קרובה למה שנכתב (ולא כי זו האפשרות היחידה)


class SummaryItem(BaseModel):
    field: str
    value: str | float | None


class FindingOut(BaseModel):
    title: str | None
    date: str | None
    label: str
    clash: bool


class CheckOut(BaseModel):
    status: str  # free / load / clash
    findings: list[FindingOut]
    approvers: list[str]  # מי צריכה לאשר (מרכזות אחרות)
    own_clash: bool  # התנגשות עם אירוע שלה – מאשרת בעצמה בטופס
    alternatives: list[str]  # תאריכים פנויים אחרים
    same_day_hint: bool  # מבחן אחר באותו יום: שעה ומשך שלא חופפים יכולים לחסוך אישור
    exceptional_day: bool  # יום שישי וכו': מבחן רק במקרה חריג


class Summary(BaseModel):
    items: list[SummaryItem]
    check: CheckOut | None
    prefill: AssistantPrefill  # לטופס, ב-state של הניווט
    changeable: list[Field_]


class EventStepOut(BaseModel):
    values: EventValues
    skipped: list[str]
    auto: list[AutoFilled]  # מה שמולא לבד, כי הייתה אפשרות אחת
    ask: Ask | None
    summary: Summary | None
    said: Said = Said()


class NidIn(BaseModel):
    national_id: str = Field(max_length=20)


@router.post("/assistant", response_model=AssistantOut)
def ask_assistant(body: AssistantIn, user: User = Depends(require_roles(*STAFF)), db: Session = Depends(get_db)):
    """משפט חופשי ← פעולה מותרת, קישור ושדות ממולאים. ארוך מ-200 תווים – 400. יותר מ-20 בקשות בדקה – 429.
    שירות ה-AI לא זמין – 503."""
    if not _rate_ok(user.id):
        raise HTTPException(429, {"code": "too_many_requests", "message_he": TOO_MANY})
    if len(body.text.strip()) > svc.MAX_TEXT:
        raise HTTPException(400, {"code": "text_too_long", "message_he": TOO_LONG})
    try:
        return svc.interpret(db, user, body.text)
    except svc.AssistantUnavailable:
        raise HTTPException(503, {"code": "assistant_unavailable", "message_he": UNAVAILABLE}) from None


@router.get("/assistant/hello", response_model=HelloOut)
def assistant_hello(user: User = Depends(require_roles(*STAFF))):
    """משפט הפתיחה בחלונית: "שלום <שם פרטי>! אני יכולה לעזור לך ..." – רק הפעולות שמותרות לה."""
    return {"message": svc.greeting(user)}


@router.post("/assistant/event-step", response_model=EventStepOut)
def assistant_event_step(body: EventStepIn, user: User = Depends(require_roles(*WORKERS)),
                         db: Session = Depends(get_db)):
    """צעד בשיחה ליצירת אירוע: הערכים אחרי בדיקה מחדש מול ההרשאות, ואז השאלה הבאה (שדה חובה חסר, עם האפשרויות
    המותרות) או הסיכום עם בדיקת ההתנגשויות. בלי AI ובלי שמירה."""
    answer = (body.answer.field, body.answer.text) if body.answer else None
    return chat.event_step(db, user, body.values.model_dump(), set(body.skipped), answer, body.change,
                           body.said.model_dump(exclude_none=True))


@router.post("/assistant/student-debts", response_model=AssistantOut)
def assistant_student_debts(body: NidIn, user: User = Depends(require_roles(Role.coordinator)),
                            db: Session = Depends(get_db)):
    """בדיקת חובות לפי ת"ז שנכתבה בחלונית (כמו check_debts). הת"ז לא נשלחת ל-AI."""
    return svc.debts_by_nid(db, body.national_id).out()
