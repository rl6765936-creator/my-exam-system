"""העוזרת החכמה: שיחה קצרה ליצירת אירוע (אפיון §8.9, החלטה 1740). `POST /api/assistant/event-step`.

ה-AI מפענח רק את המשפט הראשון (services/assistant.interpret). מכאן והלאה – בלי AI: הלקוח שולח בכל צעד את
הערכים שנאספו עד עכשיו (ואת התשובה האחרונה, אם נכתבה), והשרת:
1. בודק כל ערך מחדש מול ההרשאות (סוג, מקצוע, בשם מי, קבוצה, תאריך, שעה, משך). ערך שלא מותר – נמחק ונשאל שוב.
2. מחזיר את השאלה הבאה, רק על שדה חובה שחסר, עם האפשרויות שמותרות למשתמשת. אפשרות אחת – ממולאת לבד.
   בסוף: שעה ומשך, לא חובה ("דלגי").
3. כשהכול מולא: סיכום, ותוצאת הבדיקה הקיימת (POST /conflicts/check), בלי לשמור.

השיחה לא נשמרת בשרת: כל צעד עומד בפני עצמו, והערכים נשארים בחלונית עד שנסגרת.
"""
from __future__ import annotations

import re
from datetime import date, timedelta
from datetime import time as Time
from typing import Any

from fastapi import HTTPException
from sqlalchemy.orm import Session

from ..clock import today
from ..models import EXAM_TYPES, EventType, GroupType, HomeClass, Role, Specialization, Subject, User
from ..security import allowed_groups, has_role, is_secretary, served_coordinator_ids, serves_all
from . import app_settings, create_flow
from . import events as event_svc
from .assistant import (
    MAX_DESCRIPTION, MAX_SAID, MAX_TEACHER, SUBJECT_TYPES, _date, _duration, _pick, _time, subject_options,
)
from .quick_search import normalize
from .util import EVENT_TYPE_LABEL

# סדר השאלות. time ו-duration – לא חובה
ORDER = ("type", "subject", "coordinator", "title", "group", "date", "time", "duration")
OPTIONAL = ("time", "duration")
SAID_FIELDS = ("subject", "group")  # שדות שהמשפט הראשון מעביר כמו שנכתבו, כשלא הותאמו בדיוק
# השדה בשיחה ← המפתח בערכים (אותם שמות כמו AssistantPrefill, כדי שהערכים יעברו לטופס כמו שהם)
KEY = {"type": "type", "subject": "subject_id", "coordinator": "on_behalf_of", "title": "title", "group": "group",
       "date": "date", "time": "time", "duration": "duration_hours"}
INSTITUTION = "כל המוסד"
DATE_OPTIONS = 3
DURATION_OPTIONS = [1, 1.5, 2, 3]
# ברירות המחדל של הטופס (frontend/src/eventForm.ts, emptyEventForm): הבדיקה בסיכום היא מה שהטופס יבדוק
FORM_TIME = Time(9, 0)
FORM_BLOCKED_BEFORE = 1  # במבחן
MAX_TITLE = 200


# ---------- האפשרויות לכל שאלה (רק מה שמותר) ----------

def _opt(value: Any, label: str | None = None) -> dict[str, Any]:
    return {"value": value, "label": label}


def _coordinators(db: Session, user: User) -> list[User]:
    """בשם מי מזכירה יכולה לקבוע: מרכזות פעילות ששויכה אליהן (מזכירה עם תפקיד-על – כולן)."""
    q = db.query(User).filter(User.active.is_(True))
    if not serves_all(user):
        q = q.filter(User.id.in_(served_coordinator_ids(db, user) or {-1}))
    return [u for u in q.order_by(User.full_name).all() if u.has(Role.coordinator) and u.id != user.id]


def _groups(db: Session, owner: User, etype: EventType) -> list[dict[str, Any]]:
    """הקבוצות שבעלת האירוע רשאית (allowed_groups), בפורמט של הטופס, בלי התמחות שהורדה מהבחירה."""
    allowed = allowed_groups(db, owner, etype)
    out = []
    homes = {gid for gt, gid in allowed if gt == GroupType.home_class.value}
    specs = {gid for gt, gid in allowed if gt == GroupType.specialization.value}
    if homes:
        out += [_opt(f"home_class:{h.id}", h.name)
                for h in db.query(HomeClass).filter(HomeClass.id.in_(homes)).order_by(HomeClass.name)]
    if specs:
        out += [_opt(f"specialization:{s.id}", s.name)
                for s in db.query(Specialization).filter(Specialization.id.in_(specs), Specialization.active.is_(True))
                .order_by(Specialization.name)]
    if (GroupType.institution.value, None) in allowed:
        out.append(_opt("institution:", INSTITUTION))
    return out


def _split_group(g: str) -> tuple[GroupType, int | None]:
    gt, _, gid = g.partition(":")
    return GroupType(gt), (int(gid) if gid else None)


def _free_days(db: Session, etype: EventType, group: str) -> list[dict[str, Any]]:
    """3 ימים פנויים קרובים לקבוצה, דרך "מצאי לי יום" (create_flow.find_day, שבועיים מהיום), לפי התאריך."""
    gt, gid = _split_group(group)
    ids = create_flow.form_participants(db, gt, gid)
    start, end = create_flow.find_day_range("two_weeks", today())
    found = create_flow.find_day(db, start, end, ids, event_type=etype,
                                 blocked_before=FORM_BLOCKED_BEFORE if etype in EXAM_TYPES else 0)
    days = sorted(d["date"] for d in found["days"])[:DATE_OPTIONS]
    if not days and found["next_period"]:
        days = [found["next_period"]["date"]]
    return [_opt(d) for d in days]


def _time_options() -> list[dict[str, Any]]:
    """שעות לבחירה מהירה: "בוקר" ו"אחר הצהריים" של "מצאי לי יום" (find_day.morning_time / afternoon_time)."""
    return [_opt(str(app_settings.get(k))) for k in ("find_day.morning_time", "find_day.afternoon_time")]


# ---------- תשובה כתובה ← ערך (בלי AI) ----------

def _n(words: str) -> str:
    return normalize(words)


WEEKDAY_WORDS = {_n(k): v for k, v in {"שני": 0, "שלישי": 1, "רביעי": 2, "חמישי": 3, "שישי": 4, "ראשון": 6}.items()}
RELATIVE_DAYS = {_n("היום"): 0, _n("מחר"): 1, _n("מחרתיים"): 2}
FILLER = {_n(w) for w in ("יום", "ביום", "הבא", "הקרוב", "ב")}
_DMY = re.compile(r"^(\d{1,2})[./-](\d{1,2})(?:[./-](\d{2}|\d{4}))?$")


def parse_date(text: str, today_: date) -> date | None:
    """"היום", "מחר", "מחרתיים", יום בשבוע ("שני", "ביום שני", "שני הבא" – היום הזה הקרוב, אחרי היום),
    21.12, 21/12/2026, 2026-12-21. תאריך בלי שנה שכבר עבר – בשנה הבאה. אחרת None."""
    words = [w for w in _n(text).split() if w not in FILLER]
    words = [w[1:] if w.startswith("ב") and w[1:] in WEEKDAY_WORDS else w for w in words]
    if len(words) == 1 and words[0] in RELATIVE_DAYS:
        return today_ + timedelta(days=RELATIVE_DAYS[words[0]])
    if len(words) == 1 and words[0] in WEEKDAY_WORDS:
        ahead = (WEEKDAY_WORDS[words[0]] - today_.weekday()) % 7 or 7
        return today_ + timedelta(days=ahead)
    raw = re.sub(r"\s", "", text).removeprefix("ב").lstrip("-–־")
    try:
        return date.fromisoformat(raw)
    except ValueError:
        pass
    m = _DMY.match(raw)
    if not m:
        return None
    day, month, year = int(m.group(1)), int(m.group(2)), m.group(3)
    y = (2000 + int(year) if len(year) == 2 else int(year)) if year else today_.year
    try:
        d = date(y, month, day)
    except ValueError:
        return None
    if not year and d < today_:
        d = d.replace(year=y + 1)
    return d


HOUR_WORDS = {_n(k): v for k, v in {
    "אחת": 1, "שתיים": 2, "שתים": 2, "שלוש": 3, "ארבע": 4, "חמש": 5, "שש": 6, "שבע": 7, "שמונה": 8, "תשע": 9,
    "עשר": 10, "אחת עשרה": 11, "שתים עשרה": 12, "שתיים עשרה": 12}.items()}
FIRST_SCHOOL_HOUR = 7  # "בשתיים" = 14:00; "בשמונה" = 08:00
HOUR_PARTS = ((_n(" וחצי"), 30), (_n(" ורבע"), 15))


def parse_time(text: str) -> str | None:
    """10, 10:30, 10.30, "בעשר", "בשמונה וחצי", "בשתיים ורבע". שעה במילים לפני 7 – אחר הצהריים."""
    m = re.fullmatch(r"ב?-?(\d{1,2})(?:[:.](\d{2}))?", re.sub(r"\s", "", text))
    if m:
        return _time(f"{m.group(1)}:{m.group(2) or '00'}")
    t = _n(text).removeprefix("ב").strip()
    minutes = 0
    for suffix, mins in HOUR_PARTS:
        if t.endswith(suffix):
            t, minutes = t[: -len(suffix)].strip(), mins
    hour = HOUR_WORDS.get(t)
    if hour is None:
        return None
    if hour < FIRST_SCHOOL_HOUR:
        hour += 12
    return f"{hour:02d}:{minutes:02d}"


DURATION_WORDS = {_n(k): v for k, v in {
    "חצי שעה": 0.5, "שעה": 1, "שעה וחצי": 1.5, "שעתיים": 2, "שעתיים וחצי": 2.5, "שלוש שעות": 3,
    "ארבע שעות": 4}.items()}
_HOURS = re.compile(r"(\d+(?:[.,]\d+)?)\s*(?:שעות|שעה|ש)?")


def parse_duration(text: str) -> float | None:
    """1.5, "2 שעות", "שעה", "שעתיים", "שעה וחצי", "חצי שעה"."""
    m = _HOURS.fullmatch(" ".join(text.split()))
    if m:
        return _duration(m.group(1).replace(",", "."))
    return DURATION_WORDS.get(_n(text))


def _match(field: str, text: str, options: list[dict[str, Any]]) -> Any:
    """תשובה כתובה ← ערך מהאפשרויות, בלי AI. None – אין התאמה (נשאלת שוב)."""
    text = " ".join(str(text or "").split())[:MAX_TITLE]
    if field == "title":
        return text or None
    if field == "date":
        d = parse_date(text, today())
        return d.isoformat() if d else None
    if field == "time":
        return parse_time(text)
    if field == "duration":
        return parse_duration(text)
    return _pick([(o["value"], o["label"]) for o in options], text)


# ---------- מה שנכתב במשפט הראשון ולא הותאם בדיוק ← האפשרויות הקרובות (בלי AI) ----------

# מילים כלליות שלא חייבות להופיע בשם: "שנה ב'" מתאים גם לכיתה "ב' 1"
GENERIC_WORDS = {_n(w) for w in ("שנה", "שנת", "כיתה", "כיתת", "קבוצה", "קבוצת", "שכבה", "שכבת", "מקצוע",
                                   "התמחות", "מגמה", "מגמת")}
PREFIXES = "בהלו"  # "לשנה" = "שנה", "בתנך" = "תנך"


def _variants(term: str) -> set[str]:
    return {term, term[1:]} if len(term) >= 3 and term[0] in PREFIXES else {term}


def _in_name(term: str, words: list[str]) -> bool:
    """אות אחת ("ב") – רק כמילה שלמה בשם; יותר – גם כחלק ממילה."""
    return term in words if len(term) == 1 else any(term in w for w in words)


def near_options(options: list[dict[str, Any]], said: str) -> list[dict[str, Any]]:
    """האפשרויות הקרובות למה שנכתב: שם זהה (אחרי נרמול); אם אין – כל השמות שמכילים את כל המילים; ואם אין –
    אותו דבר בלי המילים הכלליות (שנה, כיתה...) ובלי אות שימוש בתחילת מילה. אף אחת – רשימה ריקה."""
    n = _n(said)
    named = [o for o in options if o.get("label")]
    if not n:
        return []
    exact = [o for o in named if _n(o["label"]) == n]
    if exact:
        return exact
    terms = n.split()
    for ts in (terms, [t for t in terms if not _variants(t) & GENERIC_WORDS]):
        if not ts:
            continue
        found = [o for o in named
                 if all(any(_in_name(v, _n(o["label"]).split()) for v in _variants(t)) for t in ts)]
        if found:
            return found
    return []


# ---------- הצעד ----------

def _clean(values: dict[str, Any]) -> dict[str, Any]:
    """רק המפתחות המוכרים, בטיפוסים הנכונים. ערך לא תקין – נמחק (וייבדק שוב בהמשך)."""
    v: dict[str, Any] = {}
    if values.get("type") in {t.value for t in EventType}:
        v["type"] = values["type"]
    for k in ("subject_id", "on_behalf_of"):
        if isinstance(values.get(k), int) and not isinstance(values.get(k), bool):
            v[k] = values[k]
    for k in ("title", "group", "date", "time"):
        if isinstance(values.get(k), str) and values[k].strip():
            v[k] = values[k].strip()
    v["date"] = _date(v["date"]) if "date" in v else None
    v["time"] = _time(v["time"]) if "time" in v else None
    v["duration_hours"] = _duration(values.get("duration_hours")) if values.get("duration_hours") is not None else None
    if isinstance(values.get("teacher_name"), str):
        v["teacher_name"] = " ".join(values["teacher_name"].split())[:MAX_TEACHER] or None
    if isinstance(values.get("description"), str):
        v["description"] = values["description"].strip()[:MAX_DESCRIPTION] or None
    return {k: x for k, x in v.items() if x is not None}


class _Step:
    """צעד אחד בשיחה. ask() מחזיר את השאלה הבאה, או None כשהכול מולא."""

    def __init__(self, db: Session, user: User, values: dict[str, Any], skipped: set[str],
                 answer: tuple[str, str] | None, change: str | None, said: dict[str, str] | None = None):
        self.db, self.user = db, user
        self.v = _clean(values)
        self.skipped = set(skipped) - ({change} if change else set())
        self.answer = answer
        self.change = change
        # מה שנכתב במשפט הראשון ולא הותאם בדיוק (מקצוע, קבוצה). נבדק פעם אחת, כשמגיעים לשדה, ואז נמחק
        self.said = {f: " ".join(str(t).split())[:MAX_SAID] for f, t in (said or {}).items()
                     if f in SAID_FIELDS and isinstance(t, str) and t.strip() and f != change}
        if change in KEY:
            self.v.pop(KEY[change], None)
            if change == "subject":
                self.v.pop("on_behalf_of", None)
        self.auto: list[dict[str, Any]] = []  # מה שמולא לבד (אפשרות אחת)
        self.labels: dict[str, str] = {}  # לסיכום: השם של כל ערך
        self.owner: User | None = None

    def _resolve(self, field: str, options: list[dict[str, Any]] | None, *, auto: bool = True) -> dict | None:
        """הערך של השדה: מהתשובה הכתובה, או מהערכים – רק אם הוא מבין האפשרויות. None – יש ערך; אחרת – השאלה."""
        key = KEY[field]
        reason = None
        if self.answer and self.answer[0] == field:
            got = _match(field, self.answer[1], options or [])
            if got is None:
                reason = "no_match"
            else:
                self.v[key] = got
        if options is not None and key in self.v:
            found = next((o for o in options if o["value"] == self.v[key]), None)
            if found is None:
                self.v.pop(key)
            elif found["label"] is not None:
                self.labels[field] = found["label"]
        if key in self.v:
            self.said.pop(field, None)
            return None
        said = self.said.pop(field, None)
        if said and options is not None:
            near = near_options(options, said)
            if len(near) == 1:  # התאמה קרובה אחת: ממלאים, והחלונית כותבת מה מולא
                self.v[key] = near[0]["value"]
                self.labels[field] = near[0]["label"] or ""
                self.auto.append({"field": field, "label": near[0]["label"], "said": said})
                return None
            if near:  # כמה: "כתבת X, לאיזו מהן התכוונת?" – רק הקרובות, ו"אחרת" בלקוח מציגה את כל הרשימה
                return {"field": field, "key": key, "options": near, "optional": field in OPTIONAL,
                        "reason": "ambiguous", "said": said, "all_options": options}
            reason = "no_match"
        if auto and options is not None and len(options) == 1 and field != self.change:
            self.v[key] = options[0]["value"]
            self.labels[field] = options[0]["label"] or ""
            self.auto.append({"field": field, "label": options[0]["label"]})
            return None
        return {"field": field, "key": key, "options": options or [], "optional": field in OPTIONAL,
                "reason": reason, "said": said if reason == "no_match" else None}

    def ask(self) -> dict | None:
        db, user = self.db, self.user
        types = [_opt(t.value, EVENT_TYPE_LABEL[t.value]) for t in EventType]
        q = self._resolve("type", types, auto=False)
        if q:
            return q
        etype = EventType(self.v["type"])
        self.owner = user if has_role(user, Role.coordinator) else None
        if etype in SUBJECT_TYPES:
            subjects = {s.id: s for s in subject_options(db, user)}
            q = self._resolve("subject", [_opt(s.id, s.name) for s in subjects.values()])
            if q:
                return q
            subj: Subject = subjects[self.v["subject_id"]]
            self.v["title"] = subj.name  # במקצוע – השם הוא שם המקצוע (בטופס אפשר לשנות)
            if subj.coordinator_id != user.id:
                self.owner = subj.coordinator
                self.v["on_behalf_of"] = subj.coordinator_id
                self.labels["coordinator"] = subj.coordinator.full_name
            else:
                self.v.pop("on_behalf_of", None)
        else:
            self.v.pop("subject_id", None)
            if self.owner is None and is_secretary(user):
                coords = {c.id: c for c in _coordinators(db, user)}
                q = self._resolve("coordinator", [_opt(c.id, c.full_name) for c in coords.values()])
                if q:
                    return q
                self.owner = coords[self.v["on_behalf_of"]]
            else:
                self.v.pop("on_behalf_of", None)
            q = self._resolve("title", None)
            if q:
                return q
            self.v["title"] = self.v["title"][:MAX_TITLE]
        if self.owner is None:  # לא מרכזת ולא מזכירה (בפועל: נחסם כבר ב-require_roles)
            return {"field": "coordinator", "key": "on_behalf_of", "options": [], "optional": False, "reason": None}
        q = self._resolve("group", _groups(db, self.owner, etype))
        if q:
            return q
        q = self._date(etype)
        if q:
            return q
        for field, opts in (("time", _time_options()), ("duration", [_opt(h) for h in DURATION_OPTIONS])):
            if field in self.skipped and KEY[field] not in self.v:
                continue
            q = self._resolve(field, None)
            if q:
                q["options"] = opts
                return q
        return None

    def _date(self, etype: EventType) -> dict | None:
        """התאריך: לא עבר, ויום לימודים. האפשרויות – 3 ימים פנויים, ועוד "תאריך אחר" בלקוח."""
        q = self._resolve("date", None)
        reason, text = None, None
        if q is None:
            d = date.fromisoformat(self.v["date"])
            text = None if d >= today() else "past"
            err = event_svc.school_day_error(self.db, etype, d) if text is None else None
            if text or err:
                self.v.pop("date")
                reason, text = (text or "not_school_day"), err
                q = {"field": "date", "key": "date", "options": [], "optional": False, "reason": reason}
        if q is None:
            return None
        q["options"] = _free_days(self.db, etype, self.v["group"])
        q["reason_text"] = text
        return q

    def summary(self) -> dict[str, Any]:
        """הסיכום: הפרטים ותוצאת הבדיקה הקיימת (conflicts_check), בלי לשמור."""
        from ..routers.conflicts import CheckIn, conflicts_check  # הבדיקה עצמה – כמו בטופס

        v = self.v
        etype = EventType(v["type"])
        gt, gid = _split_group(v["group"])
        duration = round(v["duration_hours"] * 60) if v.get("duration_hours") else None
        body = CheckIn(type=etype, title=v["title"], subject_id=v.get("subject_id"), group_type=gt, group_id=gid,
                       date=date.fromisoformat(v["date"]), time=_as_time(v.get("time")) or FORM_TIME,
                       duration_minutes=duration, blocked_before=FORM_BLOCKED_BEFORE if etype in EXAM_TYPES else 0,
                       blocked_after=0, fixed=False, on_behalf_of=v.get("on_behalf_of"))
        try:
            r = conflicts_check(body, self.user, self.db)
        except HTTPException:  # לא אמור לקרות: כל ערך כבר נבדק. הטופס יבדוק שוב
            r = None
        items = [{"field": "type", "value": EVENT_TYPE_LABEL[etype.value]}]
        for field in ("subject", "coordinator"):
            if field in self.labels:
                items.append({"field": field, "value": self.labels[field]})
        if "subject" not in self.labels:
            items.append({"field": "title", "value": v["title"]})
        items += [{"field": "group", "value": self.labels.get("group", "")}, {"field": "date", "value": v["date"]},
                  {"field": "time", "value": v.get("time")}, {"field": "duration", "value": v.get("duration_hours")}]
        for k in ("teacher_name", "description"):
            if v.get(k):
                items.append({"field": k, "value": v[k]})
        check = None
        if r is not None:
            findings = r["findings"]
            check = {
                "status": r["status"],
                "findings": [{"title": f.get("title"), "date": f.get("date"), "label": f["subkind_label"],
                              "clash": f["kind"] == "clash"} for f in findings],
                "approvers": r["needs_approval_from"],
                "own_clash": any(f["own_event"] for f in findings),
                "alternatives": [a["date"] for a in r["alternatives"]][:DATE_OPTIONS],
                # מבחן אחר באותו יום: שעה ומשך שלא חופפים יכולים לחסוך אישור (החלטה 611, U3)
                "same_day_hint": any(f["subkind"] == "same_day" for f in findings)
                and not (v.get("time") and v.get("duration_hours")),
                "exceptional_day": bool(event_svc.exceptional_day(self.db, etype, body.date)),
            }
        prefill = {k: v.get(k) for k in ("type", "title", "subject_id", "group", "date", "time", "duration_hours",
                                          "teacher_name", "description", "on_behalf_of")}
        # "לשנות משהו": השדות של השיחה. בשם מי – נקבע לפי המקצוע, ולכן משנים את המקצוע
        changeable = [i["field"] for i in items if i["field"] in KEY and not (
            i["field"] == "coordinator" and "subject" in self.labels)]
        return {"items": items, "check": check, "prefill": prefill, "changeable": changeable}


def _as_time(s: str | None) -> Time | None:
    return Time.fromisoformat(s) if s else None


def event_step(db: Session, user: User, values: dict[str, Any], skipped: set[str] | None = None,
               answer: tuple[str, str] | None = None, change: str | None = None,
               said: dict[str, str] | None = None) -> dict[str, Any]:
    """צעד בשיחה: הערכים אחרי בדיקה, מה מולא לבד, והשאלה הבאה – או הסיכום כשהכול מולא.
    said – מה שנכתב במשפט הראשון ולא הותאם בדיוק; מה שעוד לא נבדק חוזר בתשובה, והלקוח שולח אותו שוב."""
    step = _Step(db, user, values, skipped or set(), answer, change, said)
    q = step.ask()
    return {"values": step.v, "skipped": sorted(step.skipped), "auto": step.auto, "ask": q,
            "summary": None if q else step.summary(), "said": step.said}
