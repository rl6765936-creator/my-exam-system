"""הגדרות מערכת (משימה 106; אפיון טכנולוגי §14 ו-§4.7).

כל ערך שעדיין פתוח (⏳ – ממתין לתשובת המרכזות) או עלול להשתנות נשמר בטבלה settings,
ולא בקוד. מזכירת-על משנה אותו במסך "הגדרות מערכת", והשינוי נרשם בהיסטוריה.

שירות הקריאה היחיד:
    from app.services import app_settings
    app_settings.get("makeups.max_per_day")          # → 2

- המפתחות, הסוגים וברירות המחדל רשומים כאן, ב-REGISTRY. ברירת המחדל משמשת כשאין שורה בטבלה
  (למשל במסד חדש לפני seed), והמיגרציה יוצרת שורה לכל מפתח.
- הערכים נשמרים במטמון בזיכרון לכל היותר CACHE_SECONDS, ומתרעננים מיד בתהליך שבו נשמר שינוי –
  אחרי ה-commit, ושם גם רצים המאזינים (on_change). תהליך אחר (למשל worker) רואה את השינוי אחרי
  פקיעת המטמון.
- מפתח לא מוכר הוא שגיאה (KeyError), כדי שטעות הקלדה לא תחזיר בשקט ערך ריק.
"""
from __future__ import annotations

import logging
import re
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import event
from sqlalchemy.orm import Session

from ..clock import now
from ..models import Role, Setting, User
from .util import EVENT_TYPE_LABEL

CACHE_SECONDS = 60

log = logging.getLogger(__name__)

EXAM_EXCEPTIONAL_WEEKDAYS_KEY = "events.exam_exceptional_weekdays"
INSTITUTION_NAME_KEY = "institution.name"  # U16 (#457)
SECRETARY_PHONE_KEY = "institution.secretary_phone"  # U16 (#457)
# ימי הלימודים בשבוע, בסדר הישראלי (לבחירה בהגדרה); date.weekday(): שני = 0 ... ראשון = 6
SCHOOL_WEEKDAYS: tuple[tuple[str, str], ...] = (
    ("sun", "ראשון"), ("mon", "שני"), ("tue", "שלישי"), ("wed", "רביעי"), ("thu", "חמישי"), ("fri", "שישי"),
)
PY_WEEKDAY = {6: "sun", 0: "mon", 1: "tue", 2: "wed", 3: "thu", 4: "fri"}

# FIX36 (#289, החלטה 1060): הגדרות שגם מזכירה (לא רק תפקיד-על) רשאית לראות ולשנות.
# תשובת המרכזות 20.12 (ט62): המזכירה קובעת מתי יוצא צינתוק סוף השנה
SECRETARY_EDITABLE = frozenset({"voice.year_end_enabled", "voice.year_end_school_days_before"})


def can_edit(user: User, key: str) -> bool:
    """תפקיד-על – כל ההגדרות; מזכירה – רק אלה שב-SECRETARY_EDITABLE."""
    if user.has(Role.super_role):
        return True
    return user.has(Role.secretary) and key in SECRETARY_EDITABLE


@dataclass(frozen=True)
class SettingDef:
    key: str
    default: Any
    kind: str  # int / bool / time / choice / choice_list / str_list / day_month_list / text
    label: str  # תיאור בעברית, למסך הניהול
    source: str  # מקור באפיון
    group: str  # כותרת במסך
    minimum: int | None = None
    maximum: int | None = None
    nullable: bool = False  # int בלבד: null = "ללא"
    choices: tuple[tuple[str, str], ...] = field(default_factory=tuple)
    # text בלבד (U16, החלטה 1670): maximum = אורך מרבי; pattern = ביטוי שהערך (כשאינו ריק) חייב להתאים לו
    pattern: str = ""
    pattern_error: str = ""


_DEFS: list[SettingDef] = [
    # ---- בקשות אישור על התנגשות ----
    SettingDef("approval.response_hours.normal", 48, "int", "זמן תגובה לבקשת אישור רגילה (שעות)",
               "עסקי §8.2", "בקשות אישור", minimum=1, maximum=720),
    SettingDef("approval.response_hours.urgent", 12, "int", "זמן תגובה לבקשת אישור דחופה (שעות)",
               "עסקי §8.2", "בקשות אישור", minimum=1, maximum=720),
    SettingDef("approval.urgent_if_days_before", 2, "int",
               "בקשה דחופה אוטומטית כשהמבחן בעוד X ימי לימודים או פחות", "הצעת האפיון 18.12 §3 (היה 3); החלטה 504",
               "בקשות אישור", minimum=0, maximum=60),
    SettingDef("approval.school_hours_only", True, "bool",
               "זמן התגובה נספר רק בשעות של ימי לימודים (שבת וחג לא נספרים)", "UML F4; החלטה 503",
               "בקשות אישור"),
    # ---- שינויים באירוע שפורסם (C1, #163) ----
    SettingDef("changes.call_on_advance", True, "bool",
               "הקדמת מבחן: התלמידות מקבלות הודעה במערכת וגם צינתוק", "הצעת האפיון 18.12 §6; החלטה 760",
               "שינויים באירוע שפורסם"),
    SettingDef("changes.auto_move_makeup", True, "bool",
               "מבחן שהוזז ליום השלמה שתלמידה כבר משובצת אליו: היא עוברת אוטומטית ליום השלמה אחר, עם צינתוק",
               "הצעת האפיון 18.12 §6; החלטה 762", "שינויים באירוע שפורסם"),
    SettingDef("changes.cancel_approved_postponement_duties", True, "bool",
               "ביטול או הזזה של מבחן מבטלים חובות בסיבה \"דחייה מאושרת\" שלו, והתלמידה מקבלת הודעה",
               "UML F7; החלטה 761", "שינויים באירוע שפורסם"),
    SettingDef("changes.late_trip_alert", True, "bool",
               "טיול או מחנה שנקבעו אחרי שמבחנים שובצו: התראה למרכזות של המבחנים שנפגעים (בלי הזזה אוטומטית)",
               "החלטה 20.12 (#183, ט); החלטה 765", "שינויים באירוע שפורסם"),
    SettingDef("changes.late_trip_alert_days_after", 1, "int",
               "טיול שנקבע מאוחר: מתריעים גם על מבחנים בימי הלימודים שאחרי הטיול (כמה ימים; 0 = רק באותו יום)",
               "תשובות המרכזות 20.12 (ט74); החלטה 1240", "שינויים באירוע שפורסם", minimum=0, maximum=5),
    # ---- מועדים חלופיים ושרשרת ----
    SettingDef("alternatives.count", 3, "int", "כמה מועדים חלופיים מציעים", "עסקי §8.1", "מועדים חלופיים ושרשרת",
               minimum=1, maximum=10),
    SettingDef("alternatives.window_school_days", 20, "int", "טווח החיפוש של מועדים חלופיים (ימי לימודים לכל כיוון)",
               "עסקי §8.1; החלון 💬", "מועדים חלופיים ושרשרת", minimum=1, maximum=200),
    SettingDef("find_day.morning_time", "08:30", "time",
               "חיפוש יום מתאים: שעת ההתחלה כשבוחרים \"בוקר\"", "Issue #409 (U4); החלטה 1543",
               "מועדים חלופיים ושרשרת"),
    SettingDef("find_day.afternoon_time", "13:00", "time",
               "חיפוש יום מתאים: שעת ההתחלה כשבוחרים \"אחר הצהריים\"", "Issue #409 (U4); החלטה 1543",
               "מועדים חלופיים ושרשרת"),
    SettingDef("chain.max_swaps", 3, "int", "תקרת השרשרת: מספר המבחנים המרבי שזזים בה, כולל המבחן הראשון",
               "הצעת האפיון 18.12 §3, §6.4; ⏳ ט3 (3, לא סופי); החלטה 830", "מועדים חלופיים ושרשרת",
               minimum=1, maximum=6),
    # ---- אחרי המבחן ----
    SettingDef("attendance.list_reminder_school_days", 3, "int",
               "תזכורת למזכירות על רשימה שלא אושרה אחרי (ימי לימודים)", "עסקי §6.1.5", "אחרי המבחן",
               minimum=1, maximum=60),
    SettingDef("results.store_score", False, "bool", "שמירת ציון מספרי (ולא רק עבר / לא עבר)", "⏳ שאלה 11",
               "אחרי המבחן"),
    # ---- בקשות דחייה ----
    SettingDef("postponement.secretary_review", False, "bool", "בקשת דחייה עוברת קודם בדיקת מזכירות", "⏳ שאלה 7",
               "בקשות דחייה"),
    SettingDef("postponement.urgent_days", 2, "int",
               "בקשת דחייה דחופה (התראה מיידית) כשמוגשת פחות מ- (ימים) לפני המבחן",
               "ממצא F2; החלטה 743; תשובות המרכזות 20.12 (ט743, היה 3); החלטה 1240",
               "בקשות דחייה", minimum=0, maximum=60),
    SettingDef("history.secretary_view", "all", "choice", "מה המזכירות רואות בהיסטוריית השינויים", "⏳ שאלה 9",
               "היסטוריה", choices=(("all", "הכול"),)),
    SettingDef("postponement.reasons", ["מחלה", "שמחה משפחתית", "התנגשות עם מבחן אחר", "שני מבחנים באותו יום", "צרכי הסמינר", "אחר"],
               "str_list", "רשימת הסיבות לבקשת דחייה ולבקשת השלמה",
               "שאלה 8; תשובות המרכזות 20.12 (ט742, ט30: נוספה \"צרכי הסמינר\"); החלטה 1240; החלטה 1592 (\"שמחה משפחתית\" במקום \"אירוע משפחתי\"; נוספה \"שני מבחנים באותו יום\")", "בקשות דחייה"),
    # ---- השלמות ----
    SettingDef("makeups.max_per_day", 2, "int", "מבחני השלמה ביום לתלמידה בלי אישור חריגה", "עסקי §7.1.4",
               "השלמות", minimum=1, maximum=5),
    SettingDef("makeups.urgent_school_days", 2, "int",
               "בקשת השלמה דחופה (מייל מיד) כשנשארו פחות מ- (ימי לימודים) עד יום ההשלמה",
               "תשובות המרכזות 20.12 (ט32: פחות מיומיים); החלטה 1240", "השלמות", minimum=0, maximum=60),
    SettingDef("makeups.expire_school_days_before", 1, "int",
               "בקשת השלמה שלא אושרה פגה (ימי לימודים) לפני יום ההשלמה; 0 = ביום ההשלמה עצמו",
               "תשובות המרכזות 20.12 (ט31: יום לפני); החלטה 1240", "השלמות", minimum=0, maximum=10),
    SettingDef("makeups.eligibility_reminder_days", 5, "int", "תזכורת למרכזת על בקשת זכאות שממתינה אחרי (ימי לימודים)",
               "⏳ שאלה 24", "השלמות", minimum=1, maximum=60),
    SettingDef("makeups.old_duty_months", 3, "int", "חובה נחשבת ותיקה אחרי (חודשים)", "⏳ שאלה 25", "השלמות",
               minimum=1, maximum=36),
    SettingDef("makeups.max_attempts", None, "int", "מספר ניסיונות מרבי לחובה (ריק = ללא הגבלה)", "⏳ שאלה 23",
               "השלמות", minimum=1, maximum=20, nullable=True),
    SettingDef("makeups.missing_form_school_days", 3, "int", "התראה על טופס השלמה חסר כשהמועד בעוד (ימי לימודים)",
               "עסקי §7.1.5", "השלמות", minimum=1, maximum=30),
    SettingDef("payments.enabled", False, "bool", "תשלום על השלמה פעיל", "⏳ שאלה 21", "השלמות"),
    SettingDef("makeups.payment_required", True, "bool",
               "השלמה נרשמת רק אחרי תשלום במזכירות. כשזה דלוק, השלמה שאושרה ממתינה לתשלום, והמקום שמור לה עד המועד האחרון",
               "החלטת הבעלים 21.12; החלטה 1690", "השלמות"),
    SettingDef("makeups.payment_due_days", 7, "int",
               "ימים מרגע האישור (או הבחירה) ועד שהתלמידה צריכה לשלם במזכירות; אחריהם המקום משתחרר",
               "החלטת הבעלים 21.12; החלטה 1690", "השלמות", minimum=1, maximum=60),
    # ---- צינתוק ----
    SettingDef("voice.enabled_by_default", True, "bool", "צינתוק דלוק כברירת מחדל", "⏳ שאלה 16", "צינתוק"),
    SettingDef("voice.default_timing", "1_day", "choice", "מועד ברירת המחדל לצינתוק", "עסקי §7.2.3", "צינתוק",
               choices=(("2_days", "יומיים לפני"), ("1_day", "יום לפני"), ("morning", "בבוקר המבחן"))),
    SettingDef("voice.plan_time", "12:00", "time", "שעת התכנון היומי של הצינתוקים והתראה למרכזות (יום לפני השליחה)",
               "טכנולוגי §6; החלטה 720", "צינתוק"),
    SettingDef("voice.send_time", "17:00", "time", "שעת שליחת צינתוק (יומיים או יום לפני)",
               "החלטה 721", "צינתוק"),
    SettingDef("voice.morning_send_time", "07:30", "time", "שעת שליחת צינתוק בבוקר המבחן",
               "החלטה 721", "צינתוק"),
    SettingDef("voice.window_start", "07:00", "time", "תחילת חלון השעות המותר לשליחת צינתוק", "החלטה 734", "צינתוק"),
    SettingDef("voice.window_end", "21:00", "time", "סוף חלון השעות המותר לשליחת צינתוק", "החלטה 734", "צינתוק"),
    SettingDef("voice.after_rest_delay_minutes", 60, "int",
               "צינתוק שנדחה בגלל שבת או חג יוצא כך וכך דקות אחרי צאת השבת או החג (rest.end_time)",
               "החלטה 1107", "צינתוק", minimum=0, maximum=180),
    SettingDef("voice.alert_lead_minutes", 60, "int",
               "זמן מינימלי בין ההתראה למרכזת לבין השליחה, כדי שתספיק לבטל (דקות)", "החלטה 722", "צינתוק",
               minimum=0, maximum=1440),
    SettingDef("voice.daily_limit", None, "int", "מכסת צינתוקים ליום (ריק = ללא הגבלה)",
               "⏳ שאלה ט4; החלטה 725", "צינתוק", minimum=1, maximum=10000, nullable=True),
    SettingDef("voice.year_end_enabled", True, "bool", "צינתוק סוף שנה עם כל המבחנים שנשאר להשלים",
               "הצעה §6.4; החלטה 726", "צינתוק"),
    SettingDef("voice.year_end_school_days_before", 3, "int",
               "צינתוק סוף שנה יוצא כך שנותרו עד סוף השנה (ימי לימודים)", "החלטה 726", "צינתוק",
               minimum=0, maximum=30),
    # ---- הודעה לכל הכיתה (U10, #449) ----
    SettingDef("messages.call_max_chars", 200, "int", "אורך מרבי לטקסט שמוקרא בצינתוק של הודעה לכיתה (תווים)",
               "U10 #449; החלטה 1690", "הודעה לכיתה", minimum=20, maximum=500),
    # ---- התראות ובוגרות ----
    # U2 (#185): ברירת המחדל לכל המרכזות; כל מרכזת יכולה לקבוע שעה לכל יום (services/coordinator_prefs)
    SettingDef("digest.send_time", "22:00", "time", "שעת הסיכום היומי במייל (ברירת מחדל, כשמרכזת לא קבעה שעה משלה)",
               "הצעת האפיון 18.12 §5", "התראות ובוגרות"),
    SettingDef("jobs.daily_time", "07:00", "time",
               "שעת המשימות היומיות (תזכורות, צינתוקים, בדיקות יומיות)", "טכנולוגי §6; החלטה 566", "התראות ובוגרות"),
    SettingDef("graduates.reminder_dates", [[1, 9], [1, 3]], "day_month_list",
               "תאריכי התזכורת החצי-שנתית לבוגרות (יום.חודש)", "💬; ⏳ שאלה 20", "התראות ובוגרות"),
    # ---- אירועים ----
    SettingDef("events.non_school_day_types", [], "choice_list",
               "סוגי אירוע שמותר לקבוע ביום שאינו יום לימודים (ריק = אף סוג)", "טכנולוגי §5.1; ⏳ החלטה 182",
               "אירועים", choices=tuple(EVENT_TYPE_LABEL.items())),
    # FIX36 (#289): תשובת המרכזות 20.12 (ח3) – מבחן ביום שישי רק במקרה חריג
    SettingDef(EXAM_EXCEPTIONAL_WEEKDAYS_KEY, ["fri"], "choice_list",
               "ימים שבהם קביעה או הזזה של מבחן היא מקרה חריג ודורשת אישור מפורש (ריק = בלי אישור)",
               "תשובת המרכזות 20.12 (ח3); החלטה 1060", "אירועים", choices=SCHOOL_WEEKDAYS),
    # ---- לוח עומס צבוע (E3, החלטה 401) ----
    SettingDef("load.medium_from_percent", 50, "int",
               "לוח עומס: עומס בינוני מ- (ניקוד עומס באחוזים ממספר המשתתפות)", "עסקי §5.1.1; החלטה 5", "לוח עומס",
               minimum=1, maximum=1000),
    SettingDef("load.heavy_from_percent", 200, "int",
               "לוח עומס: עומס כבד מ- (ניקוד עומס באחוזים ממספר המשתתפות)", "עסקי §5.1.1; החלטה 5", "לוח עומס",
               minimum=1, maximum=2000),
    # ---- שבת וחג (services/rest_days, החלטה 900) ----
    SettingDef("rest.enabled", True, "bool", "המערכת סגורה בשבת ובחג (אתר, הודעות ומשימות רקע)",
               "החלטת המשתמשת 20.12; החלטה 900", "שבת וחג"),
    SettingDef("rest.start_time", "13:00", "time", "שעת הסגירה בערב שבת ובערב חג", "החלטה 900", "שבת וחג"),
    SettingDef("rest.end_time", "21:00", "time", "שעת הפתיחה במוצאי שבת ובמוצאי חג", "החלטה 900", "שבת וחג"),
    # ---- אבטחה ----
    SettingDef("auth.student_idle_logout_minutes", 30, "int",
               "ניתוק תלמידה אחרי חוסר פעילות (דקות; 0 = בלי ניתוק)", "טכנולוגי §3.3 💬", "אבטחה",
               minimum=0, maximum=480),
    # משימה 107 (החלטה 150): הערכים מהאפיון, בטבלה כדי שאפשר יהיה לכוון אותם בלי פריסה
    SettingDef("auth.lockout_attempts", 5, "int", "נעילת חשבון אחרי ניסיונות כניסה כושלים (מספר)",
               "טכנולוגי §3.3", "אבטחה", minimum=3, maximum=20),
    SettingDef("auth.lockout_minutes", 15, "int", "משך הנעילה (דקות)", "טכנולוגי §3.3", "אבטחה",
               minimum=1, maximum=1440),
    SettingDef("auth.login_rate_per_minute", 60, "int",
               "הגבלת קצב: בקשות התחברות ואיפוס מכתובת רשת אחת בדקה", "טכנולוגי §3.3 (הערך ⏳)", "אבטחה",
               minimum=5, maximum=1000),
    SettingDef("auth.reset_link_minutes", 60, "int", "תוקף קישור לאיפוס סיסמה במייל (דקות)", "טכנולוגי §3.3",
               "אבטחה", minimum=10, maximum=1440),
    SettingDef("auth.password_min_length", 8, "int", "אורך מינימלי לסיסמה (תווים)", "⏳ (לא באפיון)", "אבטחה",
               minimum=6, maximum=64),
    # ---- פרטי המוסד (U16, #457, החלטה 1670). הקריאה רק דרך services/institution ----
    SettingDef(INSTITUTION_NAME_KEY, "", "text",
               "שם הסמינר: בראש המערכת, במסך הכניסה, בהודעות ובהדפסות (ריק = בלי שם)", "U16 (#457); החלטה 1670",
               "פרטי המוסד", maximum=80),
    SettingDef(SECRETARY_PHONE_KEY, "", "text",
               "טלפון המזכירות: בהודעות לבוגרות ובאזור האישי (ריק = הטלפון מהגדרות השרת)", "U16 (#457); החלטה 1670",
               "פרטי המוסד", maximum=30, pattern=r"[0-9+()\- ]+",
               pattern_error="טלפון: ספרות בלבד, ואפשר גם מקף, רווח, סוגריים ו-+"),
]

REGISTRY: dict[str, SettingDef] = {d.key: d for d in _DEFS}

_lock = threading.Lock()
_cache: dict[str, Any] | None = None
_loaded_at = 0.0
_listeners: dict[str, list[Callable[[Any], None]]] = {}


class SettingError(ValueError):
    """ערך לא תקין. ההודעה בעברית, ומוצגת למשתמשת."""


# ---------------- קריאה ----------------

def _load(db: Session | None) -> dict[str, Any]:
    from ..db import SessionLocal

    own = db is None
    s = SessionLocal() if own else db
    try:
        rows = {r.key: r.value for r in s.query(Setting).all()}
    finally:
        if own:
            s.close()
    return {k: rows.get(k, d.default) for k, d in REGISTRY.items()}


def _values(db: Session | None = None) -> dict[str, Any]:
    global _cache, _loaded_at
    with _lock:
        if _cache is None or time.monotonic() - _loaded_at > CACHE_SECONDS:
            _cache = _load(db)
            _loaded_at = time.monotonic()
        return _cache


def get(key: str, db: Session | None = None) -> Any:
    """הערך הנוכחי של הגדרה. db – אופציונלי; בלעדיו נפתח חיבור קצר כשהמטמון פג."""
    if key not in REGISTRY:
        raise KeyError(f"הגדרה לא מוכרת: {key}")
    return _values(db)[key]


def invalidate() -> None:
    """ניקוי המטמון. נקרא אוטומטית אחרי שמירה; בבדיקות – אחרי שינוי ישיר בטבלה."""
    global _cache
    with _lock:
        _cache = None


def on_change(key: str, fn: Callable[[Any], None]) -> None:
    """פונקציה שתרוץ בתהליך הנוכחי אחרי שינוי של key (למשל תזמון מחדש של הסיכום היומי).

    רצה רק אחרי שהשינוי נשמר (commit), כך שקריאה ל-get() בלי db כבר רואה את הערך החדש
    (FIX55, החלטה 1250). מאזין שנכשל נרשם בלוג ולא מכשיל את השמירה, שכבר בוצעה."""
    _listeners.setdefault(key, []).append(fn)


_PENDING = "app_settings.changed"  # מפתח ב-Session.info: ההגדרות שהשתנו בטרנזקציה ועוד לא נשמרו


@event.listens_for(Session, "after_commit")
def _after_commit(session: Session) -> None:
    if session.in_nested_transaction():
        return  # commit של SAVEPOINT: השינוי עוד לא נשמר, וחיבור אחר לא רואה אותו
    changed: dict[str, Any] | None = session.info.pop(_PENDING, None)
    if not changed:
        return
    invalidate()  # מה שנכנס למטמון בין ה-flush ל-commit (מחיבור אחר) הוא הערך הישן
    for key, value in changed.items():
        for fn in list(_listeners.get(key, [])):
            try:
                fn(value)
            except Exception:
                log.exception("מאזין לשינוי ההגדרה %s נכשל", key)


@event.listens_for(Session, "after_rollback")
def _after_rollback(session: Session) -> None:
    if session.info.pop(_PENDING, None):
        invalidate()  # ייתכן שנקרא הערך שלא נשמר, דרך אותו session


# ---------------- כתיבה ----------------

_TIME = re.compile(r"([01][0-9]|2[0-3]):[0-5][0-9]")
# מספר שלם בטקסט: ספרות ASCII בלבד ואורך מוגבל. isdigit() מאשרת גם "²" ו-"--5" (אחרי lstrip),
# ו-int() נכשלת עליהן ב-ValueError שאינה SettingError – 500 במקום 422 (FIX55)
_INT = re.compile(r"-?[0-9]{1,9}")

# זוגות הגדרות שהראשונה חייבת להיות קטנה מהשנייה (FIX55, החלטה 1251): (קטנה, גדולה, הודעה)
_ORDERED_PAIRS: list[tuple[str, str, str]] = [
    ("voice.window_start", "voice.window_end", "תחילת חלון הצינתוק צריכה להיות לפני הסוף שלו"),
    ("load.medium_from_percent", "load.heavy_from_percent", "סף העומס הבינוני צריך להיות נמוך מסף העומס הכבד"),
]


def validate(key: str, value: Any) -> Any:
    """בודקת ומנרמלת ערך לפי סוג ההגדרה. זורקת SettingError עם הודעה בעברית."""
    d = REGISTRY.get(key)
    if d is None:
        raise SettingError(f"הגדרה לא מוכרת: {key}")
    if d.kind == "int":
        if value is None or value == "":
            if d.nullable:
                return None
            raise SettingError("חובה למלא מספר")
        if isinstance(value, bool) or not isinstance(value, (int, str)):
            raise SettingError("צריך להיות מספר שלם")
        if isinstance(value, str):
            if not _INT.fullmatch(value.strip()):
                raise SettingError("צריך להיות מספר שלם")
            value = int(value.strip())
        if d.minimum is not None and value < d.minimum:
            raise SettingError(f"הערך המינימלי הוא {d.minimum}")
        if d.maximum is not None and value > d.maximum:
            raise SettingError(f"הערך המרבי הוא {d.maximum}")
        return value
    if d.kind == "bool":
        if not isinstance(value, bool):
            raise SettingError("צריך להיות כן או לא")
        return value
    if d.kind == "time":
        if not isinstance(value, str) or not _TIME.fullmatch(value):
            raise SettingError("שעה בפורמט HH:MM, למשל 07:00")
        return value
    if d.kind == "choice":
        allowed = [c for c, _ in d.choices]
        if value not in allowed:
            raise SettingError("ערך לא מהרשימה")
        return value
    if d.kind == "choice_list":  # בחירה מרובה מתוך הרשימה. רשימה ריקה מותרת
        allowed = [c for c, _ in d.choices]
        if not isinstance(value, list) or not all(isinstance(x, str) and x in allowed for x in value):
            raise SettingError("ערך לא מהרשימה")
        if len(set(value)) != len(value):
            raise SettingError("יש ערך שמופיע פעמיים")
        return [c for c in allowed if c in value]
    if d.kind == "str_list":
        if not isinstance(value, list) or not all(isinstance(x, str) for x in value):
            raise SettingError("צריכה להיות רשימה של טקסטים")
        items = [x.strip() for x in value if x.strip()]
        if not items:
            raise SettingError("הרשימה לא יכולה להיות ריקה")
        if len(set(items)) != len(items):
            raise SettingError("יש ערך שמופיע פעמיים")
        return items
    if d.kind == "day_month_list":
        if not isinstance(value, list) or not value:
            raise SettingError("צריך לפחות תאריך אחד")
        out = []
        for x in value:
            if (not isinstance(x, (list, tuple)) or len(x) != 2
                    or not all(isinstance(n, int) and not isinstance(n, bool) for n in x)):
                raise SettingError("כל תאריך הוא יום וחודש")
            day, month = x
            if not (1 <= month <= 12 and 1 <= day <= 28):
                raise SettingError("יום בין 1 ל-28 וחודש בין 1 ל-12")
            out.append([day, month])
        if len({tuple(x) for x in out}) != len(out):
            raise SettingError("יש תאריך שמופיע פעמיים")
        return out
    if d.kind == "text":  # טקסט חופשי בשורה אחת; ריק מותר (U16, החלטה 1670)
        if value is None:
            value = ""
        if not isinstance(value, str):
            raise SettingError("צריך להיות טקסט")
        value = " ".join(value.split())  # בלי ירידות שורה ורווחים כפולים: מוצג בכותרות ובהודעות
        if d.maximum is not None and len(value) > d.maximum:
            raise SettingError(f"עד {d.maximum} תווים")
        if value and d.pattern and not re.fullmatch(d.pattern, value):
            raise SettingError(d.pattern_error or "ערך לא תקין")
        return value
    raise SettingError("סוג הגדרה לא מוכר")  # pragma: no cover


def _current(db: Session, key: str) -> Any:
    row = db.get(Setting, key)
    return row.value if row is not None else REGISTRY[key].default


def _check_pairs(db: Session, key: str, value: Any) -> None:
    """הגדרות שתלויות זו בזו: חלון צינתוק הפוך או סף בינוני מעל הכבד נשמרו בלי שגיאה,
    ואז שום צינתוק לא יצא / הצבע "בינוני" נעלם מהלוח (FIX55, החלטה 1251)."""
    for low, high, msg in _ORDERED_PAIRS:
        if key == low and not value < _current(db, high):
            raise SettingError(msg)
        if key == high and not _current(db, low) < value:
            raise SettingError(msg)


def set_value(db: Session, key: str, value: Any, actor: User) -> Any:
    """שומרת ערך חדש ורושמת בהיסטוריה. ה-commit באחריות הקוראת; אחרי ה-commit המטמון מתנקה
    והמאזינים רצים (_after_commit), וב-rollback הם לא רצים."""
    from .history import record

    value = validate(key, value)
    row = db.get(Setting, key)
    old = row.value if row is not None else REGISTRY[key].default
    if old == value:
        return value
    _check_pairs(db, key, value)
    if row is None:
        row = Setting(key=key)
        db.add(row)
    row.value = value
    row.updated_by_id = actor.id
    row.updated_at = now()
    record(db, "setting", 0, f"שינוי הגדרה: {REGISTRY[key].label}"[:100], actor=actor,
           old={"key": key, "value": old}, new={"key": key, "value": value})
    db.flush()
    invalidate()  # קריאה עם אותו db רואה מיד את הערך החדש; אחרי commit המטמון מתנקה שוב
    db.info.setdefault(_PENDING, {})[key] = value
    return value


def ensure_defaults(db: Session) -> int:
    """יוצרת שורה עם ברירת המחדל לכל מפתח שחסר בטבלה. מחזירה כמה נוצרו."""
    have = {k for (k,) in db.query(Setting.key).all()}
    added = 0
    for k, d in REGISTRY.items():
        if k not in have:
            db.add(Setting(key=k, value=d.default))
            added += 1
    db.flush()
    invalidate()
    return added


def listing(db: Session) -> list[dict]:
    """כל ההגדרות למסך הניהול, לפי סדר הרישום."""
    rows = {r.key: r for r in db.query(Setting).all()}
    out = []
    for k, d in REGISTRY.items():
        r = rows.get(k)
        out.append({
            "key": k, "label": d.label, "group": d.group, "source": d.source, "kind": d.kind,
            "value": r.value if r is not None else d.default, "default": d.default,
            "min": d.minimum, "max": d.maximum, "nullable": d.nullable,
            "choices": [{"value": c, "label": lbl} for c, lbl in d.choices],
            "updated_at": r.updated_at.isoformat() if r is not None and r.updated_at else None,
            "updated_by": r.updated_by.full_name if r is not None and r.updated_by else None,
        })
    return out
