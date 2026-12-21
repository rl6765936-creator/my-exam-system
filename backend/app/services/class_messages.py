"""הודעה לכל הכיתה (U10, #449): הודעה אחת לכיתות, להתמחויות או לתלמידות שנבחרו.

- נמענות: קבוצות (`GroupType`: כיתת אם, התמחות, כל המוסד) ו/או רשימת מזהי תלמידות (`student_ids`). רק תלמידות
  פעילות; בוגרת לא מקבלת (היא לא מתחברת, ו-notify היה מוציא לה שיחה מיד, מחוץ לחלון השעות).
- הרשאות: מרכזת – רק קבוצות שבתחום שלה (`allowed_groups`, כמו ביצירת אירוע) ותלמידות מהקבוצות האלה.
  מזכירה ותפקיד-על – כל קבוצה וכל תלמידה פעילה. מחוץ לתחום: 403.
- ערוצים: פעמון תמיד (`notify`, ref_type="class_message"); מייל לפי בחירה, למי שיש לה כתובת (`send_email`);
  צינתוק לפי בחירה – נרשם כ"מתוכנן" ויוצא במשימה `class_messages.dispatch_calls`, רק כש-`voice_calls.can_call_now`
  (חלון `voice.window_start`–`voice.window_end`, לא בשבת וחג ולא בשעה שאחריהם) ובתוך המכסה `voice.daily_limit`.
- "מי ראתה": ההתראה של התלמידה בפעמון נקראה (`Notification.read`). מנגנון "ראיתי" של V5 (`StudentMessageAck`)
  שמור להודעה הקבועה של מרכזת (מפתח תלמידה+מרכזת), ולא להודעות בודדות (החלטה 1691).
- השירות משמש גם את הפעולה המרוכזת "שליחת הודעה לנבחרות" (#448): אותה נקודת קצה, עם `student_ids` בלבד.
"""
from __future__ import annotations

from datetime import datetime, time

from fastapi import HTTPException
from sqlalchemy.orm import Session, selectinload

from ..clock import now, today
from ..models import (
    ClassMessage, ClassMessageRecipient, GroupType, Student, StudentStatus, User, VoiceCall,
    VoiceCallStatus,
)
from ..security import allowed_groups, bad, forbid, sees_whole_institution
from . import app_settings, voice, voice_calls
from .groups import GroupNames, group_students
from .history import record
from .notify import notify, render_email, render_email_text, send_email

KIND = "class_message"
REF = "class_message"
PLANNED, SENT, FAILED, NO_PHONE = "planned", "sent", "failed", "no_phone"
EMAIL_NO_ADDRESS = "no_address"
TITLE_MAX = 120
BODY_MAX = 2000


# ---------------- נמענות ----------------

def _all_groups(db: Session) -> set[tuple[str, int | None]]:
    from ..models import HomeClass, Specialization
    out: set[tuple[str, int | None]] = {(GroupType.institution.value, None)}
    out |= {(GroupType.home_class.value, h.id) for h in db.query(HomeClass).all()}
    out |= {(GroupType.specialization.value, s.id) for s in db.query(Specialization).filter(Specialization.active.is_(True))}
    return out


def sendable_groups(db: Session, user: User) -> set[tuple[str, int | None]]:
    """הקבוצות שהמשתמשת רשאית לשלוח אליהן: מזכירה ותפקיד-על – כולן; מרכזת – כמו ביצירת אירוע."""
    return _all_groups(db) if sees_whole_institution(user) else allowed_groups(db, user)


def _norm(target: dict) -> tuple[str, int | None]:
    try:
        gt = GroupType(target.get("group_type"))
    except ValueError:
        bad("סוג קבוצה לא מוכר")
    gid = None if gt == GroupType.institution else target.get("group_id")
    if gt != GroupType.institution and not isinstance(gid, int):
        bad("חסרה קבוצה")
    return gt.value, gid


def options(db: Session, user: User) -> list[dict]:
    """הקבוצות לבחירה בטופס, עם מספר התלמידות בכל אחת. ממוין: כל המוסד, כיתות, התמחויות."""
    names = GroupNames(db)
    order = {GroupType.institution.value: 0, GroupType.home_class.value: 1, GroupType.specialization.value: 2}
    out = [{"group_type": gt, "group_id": gid, "name": names(gt, gid),
            "count": len(group_students(db, GroupType(gt), gid))} for gt, gid in sendable_groups(db, user)]
    return sorted(out, key=lambda g: (order[g["group_type"]], g["name"]))


def resolve(db: Session, user: User, targets: list[dict], student_ids: list[int]) -> tuple[list[Student], list[dict]]:
    """התלמידות שיקבלו את ההודעה (בלי כפילויות, ממוינות לפי שם) ותיאור הקבוצות. בודקת הרשאה לכל קבוצה ותלמידה."""
    allowed = sendable_groups(db, user)
    names = GroupNames(db)
    found: dict[int, Student] = {}
    described: list[dict] = []
    for t in targets:
        key = _norm(t)
        if key not in allowed:
            forbid("אפשר לשלוח רק לקבוצות שבתחום שלך")
        if any((d["group_type"], d["group_id"]) == key for d in described):
            continue
        described.append({"group_type": key[0], "group_id": key[1], "name": names(*key)})
        for s in group_students(db, GroupType(key[0]), key[1]):
            found.setdefault(s.id, s)
    picked = set(student_ids) - set(found)
    if picked:
        rows = {s.id: s for s in db.query(Student).filter(Student.id.in_(picked)).all()}
        missing = [i for i in picked if i not in rows or rows[i].status != StudentStatus.active]
        if missing:
            bad("יש בבחירה תלמידה שאינה פעילה או לא נמצאה")
        if not sees_whole_institution(user):
            mine: set[int] = set()
            for gt, gid in allowed:
                mine |= {s.id for s in group_students(db, GroupType(gt), gid)}
            if picked - mine:
                forbid("אפשר לשלוח רק לתלמידות שבתחום שלך")
        found.update(rows)
    return sorted(found.values(), key=lambda s: (s.last_name, s.first_name)), described


# ---------------- שליחה ----------------

def _clean(text: str | None) -> str:
    return (text or "").strip()


def validate(title: str, body: str | None, call: bool, call_text: str | None) -> tuple[str, str | None, str | None]:
    title, body_s, ct = _clean(title), _clean(body), _clean(call_text)
    if not title:
        bad("חסרה כותרת להודעה")
    if len(title) > TITLE_MAX:
        bad(f"הכותרת ארוכה מדי (עד {TITLE_MAX} תווים)")
    if len(body_s) > BODY_MAX:
        bad(f"ההודעה ארוכה מדי (עד {BODY_MAX} תווים)")
    if not call:
        return title, body_s or None, None
    limit = int(app_settings.get("messages.call_max_chars"))
    if not ct:
        bad("חסר הטקסט שיוקרא בצינתוק")
    if len(ct) > limit:
        bad(f"הטקסט לצינתוק ארוך מדי (עד {limit} תווים)")
    return title, body_s or None, ct


def _email_of(db: Session, st: Student) -> str | None:
    if st.email:
        return st.email
    u = db.query(User).filter(User.student_id == st.id).first()
    return u.email if u else None


def send(db: Session, user: User, title: str, body: str | None, targets: list[dict], student_ids: list[int],
         email: bool = False, call: bool = False, call_text: str | None = None) -> ClassMessage:
    """שולחת הודעה (בלי commit). פעמון לכל נמענת עכשיו, מייל עכשיו (אם נבחר), צינתוק – מתוכנן למשימה."""
    title, body, ct = validate(title, body, call, call_text)
    students, described = resolve(db, user, targets, student_ids)
    if not students:
        bad("לא נמצאו תלמידות לשליחה")
    in_groups = {s.id for t in described for s in group_students(db, GroupType(t["group_type"]), t["group_id"])}
    msg = ClassMessage(sender_id=user.id, title=title, body=body, call_text=ct, send_email=email, targets=described,
                       picked_count=len({i for i in student_ids if i not in in_groups}))
    db.add(msg)
    db.flush()
    bell_title = f"הודעה מ{user.full_name}: {title}"
    for st in students:
        n = notify(db, st, KIND, bell_title, body=body, channels=("in_app",), ref_type=REF, ref_id=msg.id)
        r = ClassMessageRecipient(message_id=msg.id, student_id=st.id, notification_id=n.id if n else None)
        if email:
            addr = _email_of(db, st)
            r.email_status = (send_email(db, addr, bell_title, render_email(bell_title, body, None),
                                         render_email_text(bell_title, body, None)) if addr else EMAIL_NO_ADDRESS)
        if ct:
            r.call_status = PLANNED if st.phone else NO_PHONE
        db.add(r)
    db.flush()
    record(db, "class_message", msg.id, "הודעה לכיתה נשלחה", actor=user,
           new={"title": title, "recipients": len(students), "groups": [d["name"] for d in described],
                "picked": msg.picked_count, "email": email, "call": bool(ct)})
    return msg


# ---------------- צינתוק ----------------

def _call_message(msg: ClassMessage) -> str:
    return f"שלום, הודעה מ{msg.sender.full_name}: {msg.call_text}"


def _sent_today(db: Session) -> int:
    start = datetime.combine(today(), time.min)
    voice_sent = db.query(VoiceCall).filter(VoiceCall.status == VoiceCallStatus.sent, VoiceCall.sent_at >= start).count()
    ours = db.query(ClassMessageRecipient).filter(ClassMessageRecipient.call_status == SENT,
                                                  ClassMessageRecipient.call_sent_at >= start).count()
    return voice_sent + ours


def dispatch_calls(db: Session) -> dict:
    """class_messages.dispatch_calls: מוציאה את הצינתוקים המתוכננים של הודעות לכיתה, רק בשעות המותרות
    (`voice_calls.can_call_now`) ובתוך המכסה היומית המשותפת עם צינתוקי ההשלמה (`voice.daily_limit`).
    כל שיחה נשמרת (commit) מיד אחרי השליחה, כדי שכישלון מאוחר לא יגרום לשליחה כפולה. אידמפוטנטית."""
    t = now()
    out = {"sent": 0, "failed": 0, "waiting": 0, "over_limit": 0}
    planned = (db.query(ClassMessageRecipient).filter(ClassMessageRecipient.call_status == PLANNED)
               .options(selectinload(ClassMessageRecipient.student)).order_by(ClassMessageRecipient.message_id).all())
    if not planned:
        return out
    if not voice_calls.can_call_now(db, t):
        out["waiting"] = len(planned)
        return out
    limit = app_settings.get("voice.daily_limit")
    sent_today = _sent_today(db)
    by_msg: dict[int, dict[str, int]] = {}
    for r in planned:
        if limit is not None and sent_today >= limit:
            out["over_limit"] += 1
            continue
        msg = r.message
        status = voice.place_call(db, r.student.phone, _call_message(msg), ref=f"class-msg-{msg.id}",
                                  student_id=r.student_id)
        r.call_status = FAILED if status in (voice.FAILED, voice.NO_PHONE) else SENT
        r.call_sent_at = t
        key = "failed" if r.call_status == FAILED else "sent"
        out[key] += 1
        by_msg.setdefault(msg.id, {"sent": 0, "failed": 0})[key] += 1
        if r.call_status == SENT:
            sent_today += 1
        db.commit()
    for mid, counts in by_msg.items():
        record(db, "class_message", mid, "צינתוקי ההודעה יצאו", new=counts)
    return out


# ---------------- מעקב ----------------

def _seen(r: ClassMessageRecipient) -> bool:
    return r.notification is not None and bool(r.notification.read)


def summary(msg: ClassMessage) -> dict:
    rs = msg.recipients
    calls = [r.call_status for r in rs if r.call_status]
    emails = [r.email_status for r in rs if r.email_status]
    return {
        "id": msg.id, "title": msg.title, "body": msg.body, "created_at": msg.created_at.isoformat(),
        "sender": msg.sender.full_name, "targets": msg.targets or [], "picked_count": msg.picked_count,
        "total": len(rs), "seen": sum(1 for r in rs if _seen(r)),
        "email": msg.send_email, "email_sent": sum(1 for s in emails if s == "sent"),
        "call": msg.call_text is not None, "call_text": msg.call_text,
        "calls_planned": sum(1 for s in calls if s == PLANNED), "calls_sent": sum(1 for s in calls if s == SENT),
        "calls_failed": sum(1 for s in calls if s in (FAILED, NO_PHONE)),
    }


def detail(msg: ClassMessage) -> dict:
    """הסיכום, ושורה לכל תלמידה: ראתה או לא, ומה קרה במייל ובצינתוק. מי שעוד לא ראתה – ראשונות."""
    rows = [{"student_id": r.student_id, "name": r.student.full_name,
             "home_class": r.student.home_class.name if r.student.home_class else None,
             "seen": _seen(r), "email_status": r.email_status, "call_status": r.call_status} for r in msg.recipients]
    rows.sort(key=lambda x: (x["seen"], x["name"]))
    return {**summary(msg), "recipients": rows}


def mine(db: Session, user: User, limit: int = 100) -> list[dict]:
    q = (db.query(ClassMessage).filter(ClassMessage.sender_id == user.id)
         .options(selectinload(ClassMessage.recipients).selectinload(ClassMessageRecipient.notification),
                  selectinload(ClassMessage.sender))
         .order_by(ClassMessage.id.desc()).limit(limit))
    return [summary(m) for m in q.all()]


def get_visible(db: Session, user: User, mid: int) -> ClassMessage:
    """השולחת רואה את ההודעה שלה; מזכירה ותפקיד-על – כל הודעה (צפייה בכל המוסד). אחרת 403."""
    msg = (db.query(ClassMessage).filter(ClassMessage.id == mid)
           .options(selectinload(ClassMessage.recipients).selectinload(ClassMessageRecipient.notification),
                    selectinload(ClassMessage.recipients).selectinload(ClassMessageRecipient.student)
                    .selectinload(Student.home_class)).first())
    if msg is None:
        raise HTTPException(404, "ההודעה לא נמצאה")
    if msg.sender_id != user.id and not sees_whole_institution(user):
        forbid("אפשר לראות רק הודעות ששלחת")
    return msg


