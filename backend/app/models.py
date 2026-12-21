"""כל הישויות של המערכת (פרק 9.2 באפיון)."""
from __future__ import annotations

import enum
from datetime import date, datetime, time
from typing import Any

from sqlalchemy import (
    JSON, Boolean, CheckConstraint, Date, DateTime, Enum, ForeignKey, Index, Integer, String, Text, Time,
    UniqueConstraint, false, text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship, synonym, validates

from .clock import now
from .db import Base


def E(enum_cls):
    return Enum(enum_cls, native_enum=False, length=40, values_callable=lambda e: [m.value for m in e])


# ---------------- נתוני בסיס (SH-01) ----------------

class Role(str, enum.Enum):
    """תפקידים בסיסיים (אפיון הרשאות, 2.1). משתמשת יכולה להחזיק כמה תפקידים."""
    coordinator = "coordinator"  # מרכזת
    secretary = "secretary"  # מזכירה
    super_role = "super_role"  # תפקיד-על (R1 #201): נוסף לכל תפקיד אחר, ואינו כולל את עבודת המזכירות
    student = "student"  # תלמידה


class Perm(str, enum.Enum):
    """הרשאות נוספות (אפיון הרשאות, 2.2)."""
    kodesh = "kodesh"  # אירועי כיתות אם וכל המוסד (ברכה ופסי)


class StudentStatus(str, enum.Enum):
    active = "active"  # פעילה
    graduate = "graduate"  # בוגרת


class GradStatus(str, enum.Enum):
    no_cert = "no_cert"  # ללא תעודה
    waiting_cert = "waiting_cert"  # ממתינה לתעודה
    got_cert = "got_cert"  # קיבלה תעודה


class HomeClass(Base):
    __tablename__ = "home_classes"
    # אותו שם מותר בשנות סיום שונות, אבל לא פעמיים באותה שנה. שנה ריקה נחשבת ערך אחד (U11, #452, החלטה 1620)
    __table_args__ = (UniqueConstraint("name", "graduation_year", name="uq_home_classes_name_year",
                                       postgresql_nulls_not_distinct=True),)
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(100))
    graduation_year: Mapped[int | None] = mapped_column(Integer)  # שנת הסיום של הכיתה (כמו בתלמידה)


class Specialization(Base):
    __tablename__ = "specializations"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(100), unique=True)
    color: Mapped[str | None] = mapped_column(String(20))  # צבע ההתמחות בלוחות
    # הורדה מהבחירה (החלטה 1431): לא מופיעה בטפסים, אבל נשארת במבחנים, בחובות ובהיסטוריה הישנים
    active: Mapped[bool] = mapped_column(Boolean, default=True, server_default=text("true"))


class Subject(Base):
    __tablename__ = "subjects"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(100), unique=True)
    # מקצוע משויך להתמחות, או לכיתות האם (specialization_id ריק)
    specialization_id: Mapped[int | None] = mapped_column(ForeignKey("specializations.id"))
    # לכל מקצוע מרכזת אחת בלבד (אפיון הרשאות, החלטה 3)
    coordinator_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    is_kodesh: Mapped[bool] = mapped_column(Boolean, default=False)  # מקצוע קודש (כיתות אם)
    # הורדה מהבחירה (החלטה 1431): לא מופיע בטפסים, אבל נשאר במבחנים, בחובות ובהיסטוריה הישנים
    active: Mapped[bool] = mapped_column(Boolean, default=True, server_default=text("true"))
    specialization: Mapped[Specialization | None] = relationship()
    coordinator: Mapped["User | None"] = relationship(foreign_keys=[coordinator_id])


class Student(Base):
    __tablename__ = "students"
    id: Mapped[int] = mapped_column(primary_key=True)
    first_name: Mapped[str] = mapped_column(String(100))
    last_name: Mapped[str] = mapped_column(String(100))
    national_id: Mapped[str] = mapped_column(String(20), unique=True, index=True)
    phone: Mapped[str | None] = mapped_column(String(30))
    email: Mapped[str | None] = mapped_column(String(200))
    status: Mapped[StudentStatus] = mapped_column(E(StudentStatus), default=StudentStatus.active)
    home_class_id: Mapped[int | None] = mapped_column(ForeignKey("home_classes.id"))
    graduation_year: Mapped[int | None] = mapped_column(Integer)  # שנת סיום מתוכננת
    # בוגרת
    grad_status: Mapped[GradStatus | None] = mapped_column(E(GradStatus))
    grad_since: Mapped[date | None] = mapped_column(Date)
    grad_cert_date: Mapped[date | None] = mapped_column(Date)
    stop_reminders: Mapped[bool] = mapped_column(Boolean, default=False)

    home_class: Mapped[HomeClass | None] = relationship()
    specializations: Mapped[list[Specialization]] = relationship(secondary="student_specializations")

    @property
    def full_name(self) -> str:
        return f"{self.first_name} {self.last_name}"


class StudentSpecialization(Base):
    __tablename__ = "student_specializations"
    student_id: Mapped[int] = mapped_column(ForeignKey("students.id", ondelete="CASCADE"), primary_key=True)
    specialization_id: Mapped[int] = mapped_column(ForeignKey("specializations.id", ondelete="CASCADE"), primary_key=True)
    joined_at: Mapped[datetime] = mapped_column(DateTime, default=now)


class User(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(primary_key=True)
    username: Mapped[str] = mapped_column(String(100), unique=True)
    password_hash: Mapped[str] = mapped_column(String(200))
    full_name: Mapped[str] = mapped_column(String(200))
    roles: Mapped[list] = mapped_column(JSON, default=list)  # רשימת Role
    perms: Mapped[list] = mapped_column(JSON, default=list)  # רשימת Perm
    settings: Mapped[dict] = mapped_column(JSON, default=dict)  # הגדרות תצוגה (מסך הבית של המרכזת, פרק 9)
    phone: Mapped[str | None] = mapped_column(String(30))
    email: Mapped[str | None] = mapped_column(String(200))
    student_id: Mapped[int | None] = mapped_column(ForeignKey("students.id"))
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime)
    updates_read_at: Mapped[datetime | None] = mapped_column(DateTime)  # "קראתי הכול"
    last_digest_at: Mapped[datetime | None] = mapped_column(DateTime)
    first_login_year: Mapped[int | None] = mapped_column(Integer)  # כניסה ראשונה בשנה
    # אבטחת התחברות (משימה 107, אפיון טכנולוגי §3.3)
    must_change_password: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    failed_logins: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    locked_until: Mapped[datetime | None] = mapped_column(DateTime)

    student: Mapped[Student | None] = relationship(foreign_keys=[student_id])
    subjects: Mapped[list[Subject]] = relationship(foreign_keys="Subject.coordinator_id", viewonly=True)
    specializations: Mapped[list[Specialization]] = relationship(secondary="coordinator_specializations")

    def has(self, *roles) -> bool:
        vals = {r.value if hasattr(r, "value") else r for r in roles}
        return bool(vals & set(self.roles or []))

    def has_perm(self, perm) -> bool:
        return (perm.value if hasattr(perm, "value") else perm) in (self.perms or [])


class PasswordResetToken(Base):
    """קישור לאיפוס סיסמה של צוות (משימה 107). נשמר רק הגיבוב (SHA-256) של הקישור, לשימוש אחד ועם תוקף."""
    __tablename__ = "password_reset_tokens"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)
    expires_at: Mapped[datetime] = mapped_column(DateTime)
    used_at: Mapped[datetime | None] = mapped_column(DateTime)


class CoordinatorSpecialization(Base):
    __tablename__ = "coordinator_specializations"
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    specialization_id: Mapped[int] = mapped_column(ForeignKey("specializations.id", ondelete="CASCADE"), primary_key=True)


class Note(Base):
    """הערת תפקיד-על על אירוע או על תלמידה. תלמידות לא רואות אותן."""
    __tablename__ = "notes"
    id: Mapped[int] = mapped_column(primary_key=True)
    author_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    target_type: Mapped[str] = mapped_column(String(20))  # event / student
    target_id: Mapped[int] = mapped_column(Integer)
    text: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)
    author: Mapped["User"] = relationship()


class Availability(Base):
    """זמינות מרכזת: לא זמינה עד, ומחליפה (חובה). טכנולוגי §4.1 – הטבלה coordinator_availability (E4, החלטה 501)."""
    __tablename__ = "coordinator_availability"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), unique=True)
    unavailable_until: Mapped[date] = mapped_column(Date)
    substitute_id: Mapped[int] = mapped_column("substitute_user_id", ForeignKey("users.id"), nullable=False)
    substitute: Mapped[User] = relationship(foreign_keys=[substitute_id])


class SecretaryCoordinator(Base):
    """שיוך מזכירה למרכזת (U5, #412): רבים-לרבים. מזכירה רואה את כל המוסד, אבל פועלת בשם מרכזת
    (אירועים, רשימות, אישור בשמה) רק על המרכזות ששויכו אליה. מרכזת בלי שורה כאן – עובדת לבד."""
    __tablename__ = "secretary_coordinators"
    secretary_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    coordinator_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True,
                                                index=True)


# ---------------- משותף: היסטוריה, התראות, קבצים, ייבוא ----------------

class History(Base):
    """היסטוריית שינויים משותפת (משימה 006; עסקי §8.6, אפיון טכנולוגי §4.7 – הטבלה audit_log).

    כותבים רק דרך services/history.record, באותה טרנזקציה של השינוי (UML §13).
    שמות התכונות בפייתון נשארו כמו באב הטיפוס; שמות העמודות לפי האפיון.
    """
    __tablename__ = "audit_log"
    __table_args__ = (Index("ix_audit_log_entity_entity_id", "entity", "entity_id"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    # על מה: סוג הישות (services/history.ENTITY_TYPES) ומזהה
    entity_type: Mapped[str] = mapped_column("entity", String(50))
    entity_id: Mapped[int] = mapped_column(Integer)
    action: Mapped[str] = mapped_column(String(100))
    actor_id: Mapped[int | None] = mapped_column("actor_user_id", ForeignKey("users.id"))  # בשם מי
    typed_by_id: Mapped[int | None] = mapped_column("typed_by_user_id", ForeignKey("users.id"))  # מי הקלידה
    approver_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))  # מאשרת
    old_value: Mapped[dict | None] = mapped_column("old", JSON)
    new_value: Mapped[dict | None] = mapped_column("new", JSON)
    reason: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column("at", DateTime, default=now)

    actor: Mapped[User | None] = relationship(foreign_keys=[actor_id])
    typed_by: Mapped[User | None] = relationship(foreign_keys=[typed_by_id])
    approver: Mapped[User | None] = relationship(foreign_keys=[approver_id])


class Setting(Base):
    """הגדרת מערכת (אפיון טכנולוגי §4.7 ו-§14). המפתחות וברירות המחדל: services/app_settings.REGISTRY."""
    __tablename__ = "settings"
    key: Mapped[str] = mapped_column(String(100), primary_key=True)
    value: Mapped[object | None] = mapped_column(JSON(none_as_null=False))
    updated_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    updated_at: Mapped[datetime | None] = mapped_column(DateTime)

    updated_by: Mapped[User | None] = relationship()


class CoordinatorPreference(Base):
    """הגדרה אישית של מרכזת (U2, הצעת האפיון 18.12 §5): שורה לכל מרכזת ומפתח.

    המפתחות, הסוגים וברירות המחדל: services/coordinator_prefs.REGISTRY. אין שורה = ברירת המחדל.
    """
    __tablename__ = "coordinator_preferences"
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    key: Mapped[str] = mapped_column(String(100), primary_key=True)
    value: Mapped[object | None] = mapped_column(JSON(none_as_null=False))
    updated_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    updated_at: Mapped[datetime | None] = mapped_column(DateTime)


class StudentMessageAck(Base):
    """"ראיתי" של תלמידה על ההודעה הקבועה של מרכזת (V5): שורה לכל תלמידה ומרכזת, עם גיבוב הנוסח שראתה.

    ההודעה נחשבת נקראה רק כשהגיבוב השמור שווה לגיבוב הנוסח הנוכחי: מרכזת ששינתה את הנוסח – ההודעה שוב לא נקראה לכולן.
    """
    __tablename__ = "student_message_acks"
    student_id: Mapped[int] = mapped_column(ForeignKey("students.id", ondelete="CASCADE"), primary_key=True)
    coordinator_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    text_hash: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)


class Channel(str, enum.Enum):
    in_app = "in_app"
    email = "email"
    digest = "digest"
    call = "call"


class Delivery(str, enum.Enum):
    """מתי ההתראה נמסרת במייל (אפיון טכנולוגי §4.7, §7.1): מיד, או בסיכום היומי של המרכזת."""
    immediate = "immediate"
    digest = "digest"


class Notification(Base):
    __tablename__ = "notifications"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), index=True)
    student_id: Mapped[int | None] = mapped_column(ForeignKey("students.id"), index=True)  # לבוגרות
    kind: Mapped[str] = mapped_column(String(60))
    title: Mapped[str] = mapped_column(String(300))
    body: Mapped[str | None] = mapped_column(Text)
    link: Mapped[str | None] = mapped_column(String(300))
    channel: Mapped[Channel] = mapped_column(E(Channel), default=Channel.in_app)
    urgent: Mapped[bool] = mapped_column(Boolean, default=False)
    read: Mapped[bool] = mapped_column(Boolean, default=False)
    group_key: Mapped[str | None] = mapped_column(String(100))
    ref_type: Mapped[str | None] = mapped_column(String(50))
    ref_id: Mapped[int | None] = mapped_column(Integer)
    needs_action: Mapped[bool] = mapped_column(Boolean, default=False)
    delivery: Mapped[Delivery] = mapped_column(E(Delivery), default=Delivery.immediate,
                                               server_default=Delivery.immediate.value)
    digest_sent_at: Mapped[datetime | None] = mapped_column(DateTime)
    # "טופל" – נפרד מ"נקראה": התראה שדורשת טיפול חוזרת בסיכום היומי עד שמסמנים אותה (החלטה 144)
    handled_at: Mapped[datetime | None] = mapped_column(DateTime)
    handled_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    action_label: Mapped[str | None] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)


class ClassMessage(Base):
    """הודעה לכל הכיתה (U10, #449): מרכזת, מזכירה או תפקיד-על שולחת הודעה אחת לכיתות, להתמחויות או לתלמידות
    שנבחרו. הפעמון תמיד; מייל וצינתוק לפי בחירה. הנמענות – `ClassMessageRecipient` (שורה לכל תלמידה)."""
    __tablename__ = "class_messages"
    id: Mapped[int] = mapped_column(primary_key=True)
    sender_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    title: Mapped[str] = mapped_column(String(120))
    body: Mapped[str | None] = mapped_column(Text)
    # הטקסט שמוקרא בצינתוק (ריק = בלי צינתוק). אורך מרבי: messages.call_max_chars
    call_text: Mapped[str | None] = mapped_column(String(500))
    send_email: Mapped[bool] = mapped_column(Boolean, default=False)
    # למי נבחר לשלוח, לתצוגה: [{"group_type", "group_id", "name"}] ומספר התלמידות שנבחרו אחת אחת
    targets: Mapped[list] = mapped_column(JSON, default=list)
    picked_count: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)
    sender: Mapped["User"] = relationship()
    recipients: Mapped[list["ClassMessageRecipient"]] = relationship(back_populates="message",
                                                                     cascade="all, delete-orphan")


class ClassMessageRecipient(Base):
    """תלמידה אחת בהודעה לכיתה. "ראתה" = ההתראה שלה בפעמון נקראה (notification_id → notifications.read).
    email_status: sent / failed / no_address (ריק = בלי מייל). call_status: planned / sent / failed / no_phone
    (ריק = בלי צינתוק); הצינתוק יוצא במשימה `class_messages.dispatch_calls`, רק בחלון השעות המותר."""
    __tablename__ = "class_message_recipients"
    message_id: Mapped[int] = mapped_column(ForeignKey("class_messages.id", ondelete="CASCADE"), primary_key=True)
    student_id: Mapped[int] = mapped_column(ForeignKey("students.id", ondelete="CASCADE"), primary_key=True)
    notification_id: Mapped[int | None] = mapped_column(ForeignKey("notifications.id", ondelete="SET NULL"))
    email_status: Mapped[str | None] = mapped_column(String(20))
    call_status: Mapped[str | None] = mapped_column(String(20), index=True)
    call_sent_at: Mapped[datetime | None] = mapped_column(DateTime)
    message: Mapped[ClassMessage] = relationship(back_populates="recipients")
    student: Mapped["Student"] = relationship()
    notification: Mapped["Notification | None"] = relationship()


class DigestRun(Base):
    """סיכום יומי שנשלח למרכזת (אפיון טכנולוגי §4.7). שורה אחת לכל מרכזת ביום, רק כשנשלח מייל."""
    __tablename__ = "digest_runs"
    __table_args__ = (UniqueConstraint("user_id", "run_date", name="uq_digest_runs_user_date"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    run_date: Mapped[date] = mapped_column(Date)
    sent_at: Mapped[datetime] = mapped_column(DateTime, default=now)
    item_count: Mapped[int] = mapped_column(Integer, default=0)


class EmailOutbox(Base):
    __tablename__ = "email_outbox"
    id: Mapped[int] = mapped_column(primary_key=True)
    to: Mapped[str] = mapped_column(String(200))
    subject: Mapped[str] = mapped_column(String(300))
    html: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(20), default="sent")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)


class CallLog(Base):
    """כל שיחה שנשלחה דרך ספק השיחות (SH-06): למי, מתי, מה הוקרא, וסטטוס. ראו services/voice.py."""
    __tablename__ = "call_log"
    id: Mapped[int] = mapped_column(primary_key=True)
    phone: Mapped[str] = mapped_column(String(30))
    # למי: התלמידה או הבוגרת (אם השיחה נשלחה לטלפון שלא שייך לתלמידה – ריק)
    student_id: Mapped[int | None] = mapped_column(ForeignKey("students.id", ondelete="SET NULL"), index=True)
    text: Mapped[str] = mapped_column(Text)
    # מזהה פנימי, למשל call-17 לצינתוק לפני מבחן השלמה
    ref: Mapped[str | None] = mapped_column(String(100))
    # scheduled / sent / failed
    status: Mapped[str] = mapped_column(String(20), default="scheduled")
    # מתי השיחה אמורה לצאת
    scheduled_at: Mapped[datetime | None] = mapped_column(DateTime)
    # איזה ספק טיפל בשיחה, והמזהה שלה אצלו
    provider: Mapped[str | None] = mapped_column(String(30))
    provider_ref: Mapped[str | None] = mapped_column(String(100))
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    error: Mapped[str | None] = mapped_column(String(500))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)
    updated_at: Mapped[datetime | None] = mapped_column(DateTime)
    student: Mapped["Student | None"] = relationship()


class JobRun(Base):
    """ריצה של משימת רקע: מתוזמנת, ידנית או מהתור (אפיון טכנולוגי §6). כל ריצה נרשמת עם התוצאה."""
    __tablename__ = "job_runs"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(80), index=True)
    trigger: Mapped[str] = mapped_column(String(20))  # schedule / catch_up / manual / queue
    # מפתח אידמפוטנטיות: משימה יומית רצה בהצלחה פעם אחת ליום (name:YYYY-MM-DD)
    run_key: Mapped[str | None] = mapped_column(String(120), index=True)
    payload: Mapped[dict | None] = mapped_column(JSON)
    status: Mapped[str] = mapped_column(String(20), index=True)  # queued / running / ok / failed / skipped
    result: Mapped[Any] = mapped_column(JSON, nullable=True)
    error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)
    started_at: Mapped[datetime | None] = mapped_column(DateTime)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime)


class StoredFile(Base):
    __tablename__ = "files"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(300))
    mime: Mapped[str] = mapped_column(String(100))
    size: Mapped[int] = mapped_column(Integer)
    path: Mapped[str] = mapped_column(String(500))
    uploaded_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)
    uploaded_by: Mapped[User | None] = relationship()


class ImportStatus(str, enum.Enum):
    preview = "preview"  # הועלה (ופוענח, אם counts מלא); עוד לא נשמר
    committed = "committed"  # נשמר
    cancelled = "cancelled"  # בוטל, או שהפענוח ברקע נכשל (error)


class ImportJob(Base):
    """ישות ייבוא (אפיון טכנולוגי §4.7): קובץ, סוג, מי, מתי ומונים."""
    __tablename__ = "imports"
    id: Mapped[int] = mapped_column(primary_key=True)
    kind: Mapped[str] = mapped_column(String(50))
    filename: Mapped[str] = mapped_column(String(300))
    file_id: Mapped[int | None] = mapped_column(ForeignKey("files.id"))
    file_hash: Mapped[str] = mapped_column(String(64), index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    context: Mapped[dict | None] = mapped_column(JSON)
    status: Mapped[ImportStatus] = mapped_column(E(ImportStatus), default=ImportStatus.preview)
    counts: Mapped[dict | None] = mapped_column(JSON)  # None = עוד לא פוענח (משימת רקע)
    error: Mapped[str | None] = mapped_column(String(500))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)
    committed_at: Mapped[datetime | None] = mapped_column(DateTime)
    user: Mapped[User] = relationship()
    file: Mapped[StoredFile | None] = relationship()


class ImportRow(Base):
    """שורה מהקובץ (אפיון טכנולוגי §4.7, §9). שורה "unmatched" בייבוא שנשמר, בלי resolution, היא בתור המזכירות."""
    __tablename__ = "import_rows"
    id: Mapped[int] = mapped_column(primary_key=True)
    import_id: Mapped[int] = mapped_column(ForeignKey("imports.id", ondelete="CASCADE"), index=True)
    row_no: Mapped[int | None] = mapped_column(Integer)  # מספר השורה באקסל
    raw: Mapped[dict] = mapped_column(JSON)
    parsed: Mapped[dict | None] = mapped_column(JSON)
    status: Mapped[str] = mapped_column(String(20))  # valid / unmatched / duplicate / error
    error: Mapped[str | None] = mapped_column(String(300))
    resolution: Mapped[str | None] = mapped_column(String(20))  # assigned / rejected (טיפול ידני)
    resolved_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime)
    student_id: Mapped[int | None] = mapped_column(ForeignKey("students.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)
    import_job: Mapped[ImportJob] = relationship()
    resolved_by: Mapped[User | None] = relationship()


# ---------------- לוח המוסד ----------------

class DayType(str, enum.Enum):
    holiday = "holiday"  # חג
    vacation = "vacation"  # חופשה


class InstitutionDay(Base):
    __tablename__ = "institution_days"
    id: Mapped[int] = mapped_column(primary_key=True)
    date: Mapped[date] = mapped_column(Date, unique=True, index=True)
    type: Mapped[DayType] = mapped_column(E(DayType))
    name: Mapped[str] = mapped_column(String(200))


class SchoolDay(Base):
    """טבלה מחושבת (אפיון טכנולוגי §4.2, §5.1): כל יום לימודים בחלון הלוח ומספרו הסידורי.

    נבנית מחדש רק דרך `services/school_calendar.rebuild_school_days`. המספור מתחיל מחדש בכל בנייה,
    ולכן לא שומרים ordinal בטבלאות אחרות – רק מחסרים ומשווים בתוך אותה שאילתה.
    """
    __tablename__ = "school_days"
    date: Mapped[date] = mapped_column(Date, primary_key=True)
    ordinal: Mapped[int] = mapped_column(Integer, unique=True)


# ---------------- נושא 1: אירועים ----------------

class EventType(str, enum.Enum):
    internal_exam = "internal_exam"  # מבחן פנימי
    external_exam = "external_exam"  # מבחן חיצוני
    submission = "submission"  # הגשה
    project = "project"  # פרויקט
    trip = "trip"  # טיול
    activity = "activity"  # פעילות


EXAM_TYPES = {EventType.internal_exam, EventType.external_exam}


class GroupType(str, enum.Enum):
    home_class = "home_class"
    specialization = "specialization"
    institution = "institution"  # כל המוסד


class EventStatus(str, enum.Enum):
    draft = "draft"  # טיוטה (מועד לא סופי)
    pending_approval = "pending_approval"  # ממתין לאישור
    published = "published"  # מפורסם
    rejected = "rejected"  # נדחה
    expired = "expired"  # בוטל – עבר הזמן
    cancelled = "cancelled"  # בוטל


# מכונת המצבים של אירוע (UML §10.1). כל מעבר שלא מופיע כאן אסור, והבדיקה רצה בכל השמה ל-Event.status,
# כך שאי אפשר לעקוף אותה. None = יצירה. השמה של אותו סטטוס אינה מעבר ותמיד מותרת.
# מעבר לתרשים (החלטה 122): ממתין ← טיוטה (המבקשת ביטלה את בקשת היצירה), ונדחה / עבר הזמן ← טיוטה,
# ממתין או מפורסם (עריכה ושליחה מחדש של אירוע שמעולם לא פורסם).
EVENT_TRANSITIONS: dict[EventStatus | None, frozenset[EventStatus]] = {
    None: frozenset({EventStatus.draft, EventStatus.pending_approval, EventStatus.published}),
    EventStatus.draft: frozenset({EventStatus.pending_approval, EventStatus.published}),
    EventStatus.pending_approval: frozenset({EventStatus.published, EventStatus.rejected, EventStatus.expired,
                                             EventStatus.draft}),
    EventStatus.rejected: frozenset({EventStatus.draft, EventStatus.pending_approval, EventStatus.published}),
    EventStatus.expired: frozenset({EventStatus.draft, EventStatus.pending_approval, EventStatus.published}),
    EventStatus.published: frozenset({EventStatus.cancelled}),
    EventStatus.cancelled: frozenset(),
}
# מחיקה רק לפני פרסום (טכנולוגי §4): אירוע שמעולם לא פורסם. אחרי פרסום – רק ביטול (שינוי סטטוס).
EVENT_DELETABLE = frozenset({EventStatus.draft, EventStatus.pending_approval, EventStatus.rejected,
                             EventStatus.expired})


def can_transition(old: EventStatus | str | None, new: EventStatus | str) -> bool:
    old_s = EventStatus(old) if old is not None else None
    new_s = EventStatus(new)
    return new_s == old_s or new_s in EVENT_TRANSITIONS[old_s]


class InvalidEventTransition(ValueError):
    """מעבר סטטוס שאינו במכונת המצבים. מוחזר ללקוח כ-409 (errors.py)."""

    def __init__(self, old: EventStatus | None, new: EventStatus):
        self.old, self.new = old, new
        super().__init__(f"invalid event status transition: {old} -> {new}")



class EventSource(str, enum.Enum):
    manual = "manual"  # ידני
    import_ = "import"  # ייבוא


class ListStatus(str, enum.Enum):
    none = "none"
    pending = "pending"  # ממתינה לאישור מרכזת
    approved = "approved"  # אושרה והועברה לזוג 3


def _in_values(column: str, enum_cls) -> str:
    return f"{column} IN ({', '.join(repr(m.value) for m in enum_cls)})"


EXTERNAL_FIXED_SQL = ("type <> 'external_exam' OR (fixed AND NOT postponable AND NOT allow_advance "
                      "AND max_postpone_days IS NULL AND max_advance_days IS NULL)")


class Event(Base):
    __tablename__ = "events"
    __table_args__ = (  # הסטטוס והמקור הם enum גם במסד (טכנולוגי §4: "סטטוסים: enum")
        CheckConstraint(_in_values("status", EventStatus), name="ck_events_status"),
        CheckConstraint(_in_values("source", EventSource), name="ck_events_source"),
        # מבחן חיצוני: קבוע אוטומטית, ושדות הדחייה נעולים (עסקי §5.1.3, טכנולוגי §4.3, החלטה 180)
        CheckConstraint(EXTERNAL_FIXED_SQL, name="ck_events_external_fixed"),
        Index("ix_events_date_status", "date", "status"),  # מנוע ההתנגשויות (טכנולוגי §5.2)
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    type: Mapped[EventType] = mapped_column(E(EventType))
    title: Mapped[str] = mapped_column(String(200))  # שם או מקצוע
    subject_id: Mapped[int | None] = mapped_column(ForeignKey("subjects.id"))
    group_type: Mapped[GroupType] = mapped_column(E(GroupType))
    group_id: Mapped[int | None] = mapped_column(Integer)
    date: Mapped[date] = mapped_column(Date, index=True)
    time: Mapped[time] = mapped_column(Time)
    prep_start: Mapped[date | None] = mapped_column(Date)
    duration_minutes: Mapped[int | None] = mapped_column(Integer)  # משך משוער (U3: בטופס בשעות, נשמר בדקות)
    teacher_name: Mapped[str | None] = mapped_column(String(200))
    description: Mapped[str | None] = mapped_column(Text)
    internal_notes: Mapped[str | None] = mapped_column(Text)
    fixed: Mapped[bool] = mapped_column(Boolean, default=False)  # קבוע / גמיש
    blocked_before: Mapped[int] = mapped_column(Integer, default=0)
    blocked_after: Mapped[int] = mapped_column(Integer, default=0)
    postponable: Mapped[bool] = mapped_column(Boolean, default=False)
    max_postpone_days: Mapped[int | None] = mapped_column(Integer)
    allow_advance: Mapped[bool] = mapped_column(Boolean, default=False)
    max_advance_days: Mapped[int | None] = mapped_column(Integer)  # U3: ריק = בלי הגבלה (כשמותר להקדים)
    partial_class: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())  # U3: לחלק מהכיתה
    status: Mapped[EventStatus] = mapped_column(E(EventStatus), default=EventStatus.published)
    owner_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    typed_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    source: Mapped[EventSource] = mapped_column(E(EventSource), default=EventSource.manual)
    moved: Mapped[bool] = mapped_column(Boolean, default=False)  # הוזז
    needs_attention: Mapped[str | None] = mapped_column(String(300))  # נפל על חג וכו'
    list_status: Mapped[ListStatus] = mapped_column(E(ListStatus), default=ListStatus.none)
    list_pending_since: Mapped[date | None] = mapped_column(Date)
    list_secretary_reminded: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)
    # הבחירה בתיבה "לעדכן את התלמידות" בתיקון הפרטים האחרון (טכנולוגי §4.3, עסקי §12 #8, החלטה 527)
    notify_students_on_edit: Mapped[bool] = mapped_column(Boolean, default=True, server_default=text("true"))

    owner: Mapped[User] = relationship(foreign_keys=[owner_id])
    typed_by: Mapped[User | None] = relationship(foreign_keys=[typed_by_id])
    subject: Mapped[Subject | None] = relationship()
    participants: Mapped[list["EventParticipant"]] = relationship(back_populates="event", cascade="all, delete-orphan")
    files: Mapped[list[StoredFile]] = relationship(secondary="event_files")

    @validates("status")
    def _check_status(self, _key: str, new: EventStatus | str) -> EventStatus:
        new_s = EventStatus(new)
        old = self.status
        if not can_transition(old, new_s):
            raise InvalidEventTransition(EventStatus(old) if old is not None else None, new_s)
        return new_s


class EventFile(Base):
    __tablename__ = "event_files"
    event_id: Mapped[int] = mapped_column(ForeignKey("events.id", ondelete="CASCADE"), primary_key=True)
    file_id: Mapped[int] = mapped_column(ForeignKey("files.id", ondelete="CASCADE"), primary_key=True)


class ParticipantOrigin(str, enum.Enum):
    """איך נכנסה לרשימה (טכנולוגי §4.3). מי שנכנסה כי הצטרפה לקבוצה אחרי היצירה – גם group (החלטה 161)."""
    group = "group"  # מהקבוצה של האירוע
    manual = "manual"  # נוספה ידנית מקבוצה אחרת שבאחריות המרכזת


class EventParticipant(Base):
    """משתתפת באירוע (עסקי §5.1.4, §9.2). המנוע עובד רק עם manually_excluded=false (groups.participant_ids)."""
    __tablename__ = "event_participants"
    __table_args__ = (
        UniqueConstraint("event_id", "student_id"),
        CheckConstraint(_in_values("origin", ParticipantOrigin), name="ck_event_participants_origin"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    event_id: Mapped[int] = mapped_column(ForeignKey("events.id", ondelete="CASCADE"), index=True)
    student_id: Mapped[int] = mapped_column(ForeignKey("students.id"), index=True)
    origin: Mapped[ParticipantOrigin] = mapped_column(E(ParticipantOrigin), default=ParticipantOrigin.group)
    manually_excluded: Mapped[bool] = mapped_column(Boolean, default=False)  # הוצאה ידנית – לא חוזרת אוטומטית
    pending_add: Mapped[bool] = mapped_column(Boolean, default=False)  # ממתינה לאישור הוספה
    seen_at: Mapped[datetime | None] = mapped_column(DateTime)  # לתגית "חדש"
    event: Mapped[Event] = relationship(back_populates="participants")
    student: Mapped[Student] = relationship()

    # השמות הישנים (לפני 018), לקוד בענפים מקבילים בלבד. קוד חדש משתמש ב-origin / manually_excluded (החלטה 160)
    how = synonym("origin")
    excluded = synonym("manually_excluded")


class Clash(Base):
    __tablename__ = "clashes"
    id: Mapped[int] = mapped_column(primary_key=True)
    event_id: Mapped[int] = mapped_column(ForeignKey("events.id", ondelete="CASCADE"))
    existing_event_id: Mapped[int | None] = mapped_column(ForeignKey("events.id", ondelete="CASCADE"))
    kind: Mapped[str] = mapped_column(String(20))  # clash / load
    subkind: Mapped[str] = mapped_column(String(30))
    student_ids: Mapped[list] = mapped_column(JSON)
    source: Mapped[str] = mapped_column(String(20), default="import")  # import / calendar / join
    resolved: Mapped[bool] = mapped_column(Boolean, default=False)  # "השאר כך" או הוזז
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)
    # מאיזה ייבוא של לוח המבחנים (E8, דוח ההתנגשויות אחרי הייבוא; החלטה 558)
    import_id: Mapped[int | None] = mapped_column(ForeignKey("imports.id", ondelete="SET NULL"), index=True)
    event: Mapped["Event"] = relationship(foreign_keys=[event_id])
    existing_event: Mapped["Event | None"] = relationship(foreign_keys=[existing_event_id])


class RequestKind(str, enum.Enum):
    create = "create"
    date = "date"
    cancel = "cancel"
    list = "list"
    chain = "chain"


class RequestStatus(str, enum.Enum):
    pending = "pending"
    approved = "approved"
    rejected = "rejected"
    cancelled = "cancelled"
    expired = "expired"


class ApprovalRequest(Base):
    __tablename__ = "approval_requests"
    id: Mapped[int] = mapped_column(primary_key=True)
    event_id: Mapped[int] = mapped_column(ForeignKey("events.id", ondelete="CASCADE"))
    kind: Mapped[RequestKind] = mapped_column(E(RequestKind))
    old_value: Mapped[dict | None] = mapped_column(JSON)
    new_value: Mapped[dict | None] = mapped_column(JSON)
    reason: Mapped[str | None] = mapped_column(Text)
    urgent: Mapped[bool] = mapped_column(Boolean, default=False)
    requester_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    due_at: Mapped[datetime] = mapped_column(DateTime)
    reminded: Mapped[bool] = mapped_column(Boolean, default=False)
    status: Mapped[RequestStatus] = mapped_column(E(RequestStatus), default=RequestStatus.pending)
    clashes: Mapped[list | None] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)
    # E4 (#154): מתי התזכורת (חצי מזמן התגובה, בשעות של ימי לימודים), ומתי ולמה נסגרה
    reminder_at: Mapped[datetime | None] = mapped_column(DateTime)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime)
    close_reason: Mapped[str | None] = mapped_column(Text)
    # FIX53 (#316): מי שהקלידה את הבקשה בשם אחרת (מזכירה, מחליפה). None – מי ששלחה פעלה בעצמה (החלטה 1221)
    typed_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    # #260: בשם מי נשלחה בפועל, כשזו לא המבקשת (בעלת האירוע) – שותפה לקודש או מרכזת שהמקצוע הועבר אליה
    # (security.acting_for, החלטה 1580). None – המבקשת עצמה
    sent_actor_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    event: Mapped[Event] = relationship()
    requester: Mapped[User] = relationship(foreign_keys=[requester_id])
    typed_by: Mapped[User | None] = relationship(foreign_keys=[typed_by_id])
    sent_actor: Mapped[User | None] = relationship(foreign_keys=[sent_actor_id])
    decisions: Mapped[list["ApprovalDecision"]] = relationship(back_populates="request", cascade="all, delete-orphan")

    @property
    def actor(self) -> User:
        """בשם מי נרשם השינוי בהיסטוריה. המבקשת (בעלת האירוע) קובעת רק מי מאשרת ומי מקבלת את התשובה."""
        return self.sent_actor or self.requester


class ApprovalDecision(Base):
    """קול של מאשרת בבקשה. טכנולוגי §4.4 – הטבלה approval_votes (E4, החלטה 501)."""
    __tablename__ = "approval_votes"
    id: Mapped[int] = mapped_column(primary_key=True)
    request_id: Mapped[int] = mapped_column(ForeignKey("approval_requests.id", ondelete="CASCADE"))
    approver_id: Mapped[int] = mapped_column(ForeignKey("users.id"))  # המאשרת המקורית
    acting_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))  # מי פעלה בפועל (מחליפה)
    decision: Mapped[str | None] = mapped_column(String(20))  # approved / rejected
    note: Mapped[str | None] = mapped_column(Text)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime)
    recorded_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    request: Mapped[ApprovalRequest] = relationship(back_populates="decisions")
    approver: Mapped[User] = relationship(foreign_keys=[approver_id])
    acting: Mapped[User | None] = relationship(foreign_keys=[acting_id])


class Chain(Base):
    __tablename__ = "chains"
    id: Mapped[int] = mapped_column(primary_key=True)
    # FIX69: בלי בקשה – הזזה רגילה שנשמרה מיד וגררה השלמות של מבחן קודש (`chain.move_now_with_kodesh`)
    request_id: Mapped[int | None] = mapped_column(ForeignKey("approval_requests.id", ondelete="CASCADE"))
    steps: Mapped[list] = mapped_column(JSON)  # [{event_id, from, to}]
    fail_reason: Mapped[str | None] = mapped_column(Text)
    # C2 (#166): תלמידות שמבחן הקודש שלהן נופל ביום שאליו מבחן בשרשרת זז. הן עוברות להשלמה של מבחן הקודש
    # (מבחני קודש לא זזים). [{event_id, student_ids, can_return, debt_ids (אחרי הביצוע)}]
    kodesh_makeups: Mapped[list | None] = mapped_column(JSON)


# ---------------- נושא 2: אחרי המבחן ----------------

class PostponeStatus(str, enum.Enum):
    pending = "pending"  # ממתינה
    approved = "approved"  # אושרה
    rejected = "rejected"  # נדחתה
    cancelled = "cancelled"  # בוטלה (התלמידה, או המבחן בוטל)
    expired = "expired"  # לא טופלה: ביום המבחן המרכזת עוד לא החליטה, והמבחן מתקיים במועדו (P1, F2)


# מכונת המצבים של בקשת דחייה (UML §10.3). None = יצירה. כל מעבר אחר אסור (409), והבדיקה רצה בכל השמה ל-status.
POSTPONE_TRANSITIONS: dict[PostponeStatus | None, frozenset[PostponeStatus]] = {
    None: frozenset({PostponeStatus.pending}),
    PostponeStatus.pending: frozenset({PostponeStatus.approved, PostponeStatus.rejected, PostponeStatus.cancelled,
                                       PostponeStatus.expired}),
    # אושרה ← בוטלה: רק כשהמבחן זז לתאריך אחר (החלטה 950): החובה בוטלה ו"נדחה באישור" מתאפס
    PostponeStatus.approved: frozenset({PostponeStatus.cancelled}),
    PostponeStatus.rejected: frozenset(),
    PostponeStatus.cancelled: frozenset(),
    PostponeStatus.expired: frozenset(),
}
# בקשה פעילה = ממתינה או שאושרה: אחת לכל מבחן ותלמידה (טכנולוגי §4.5). אחרי ביטול אפשר להגיש שוב, אחרי דחייה לא
ACTIVE_POSTPONE_SQL = "status IN ('pending', 'approved')"


class PostponeRequest(Base):
    __tablename__ = "postpone_requests"
    __table_args__ = (
        Index("uq_postpone_requests_active", "event_id", "student_id", unique=True,
              postgresql_where=text(ACTIVE_POSTPONE_SQL)),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    student_id: Mapped[int] = mapped_column(ForeignKey("students.id"))
    event_id: Mapped[int] = mapped_column(ForeignKey("events.id", ondelete="CASCADE"))
    reason: Mapped[str] = mapped_column(String(200))
    reason_text: Mapped[str | None] = mapped_column(Text)
    details: Mapped[dict | None] = mapped_column(JSONB)  # פרטים לפי עילה (שמחה משפחתית, מחלה), V5: services/postpone_details
    note: Mapped[str | None] = mapped_column(Text)  # "להוסיף למרכזת עוד משהו": אופציונלי לכל עילה (V5)
    submitted_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))  # מזכירה שהגישה בשם התלמידה
    status: Mapped[PostponeStatus] = mapped_column(E(PostponeStatus), default=PostponeStatus.pending)
    urgent: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())  # הוגשה קרוב למבחן (F2)
    decided_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    decision_note: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime)
    student: Mapped[Student] = relationship()
    event: Mapped[Event] = relationship()

    @validates("status")
    def _check_status(self, _key: str, new: PostponeStatus | str) -> PostponeStatus:
        return _checked("postpone", PostponeStatus, POSTPONE_TRANSITIONS, self.status, new)


class AttStatus(str, enum.Enum):
    """מצב התלמידה במבחן המקורי, כמו בעסקי פרק 10 (שש האפשרויות). לא נשמר כעמודה: מחושב מ-exam_results
    (attendance, result, status) דרך AttendanceResult.outcome (החלטה 200)."""
    not_entered = "not_entered"  # טרם הוזן
    present = "present"  # נכחה
    absent = "absent"  # נעדרה
    passed = "passed"  # עברה
    failed = "failed"  # לא עברה
    postponed = "postponed"  # נדחה באישור


class Attendance(str, enum.Enum):
    """נוכחות (טכנולוגי §4.5)."""
    present = "present"
    absent = "absent"


class ExamOutcome(str, enum.Enum):
    """תוצאה (טכנולוגי §4.5): עברה / לא עברה."""
    pass_ = "pass"
    fail = "fail"


class ResultStatus(str, enum.Enum):
    """סטטוס השורה (טכנולוגי §4.5)."""
    not_entered = "not_entered"  # טרם הוזן
    entered = "entered"  # הוזן (נוכחות, ואולי תוצאה)
    postponed_approved = "postponed_approved"  # נדחה באישור – רק מבקשת דחייה


# מצב עסקי ← (status, attendance, result)
OUTCOME_COLUMNS: dict[AttStatus, tuple[ResultStatus, Attendance | None, ExamOutcome | None]] = {
    AttStatus.not_entered: (ResultStatus.not_entered, None, None),
    AttStatus.present: (ResultStatus.entered, Attendance.present, None),
    AttStatus.absent: (ResultStatus.entered, Attendance.absent, None),
    AttStatus.passed: (ResultStatus.entered, Attendance.present, ExamOutcome.pass_),
    AttStatus.failed: (ResultStatus.entered, Attendance.present, ExamOutcome.fail),
    AttStatus.postponed: (ResultStatus.postponed_approved, None, None),
}
_COLUMNS_OUTCOME = {v: k for k, v in OUTCOME_COLUMNS.items()}


class AttendanceResult(Base):
    """נוכחות ותוצאה של תלמידה במבחן המקורי (טכנולוגי §4.5, הטבלה exam_results; משימות 019–021).

    שם המחלקה נשאר מאב הטיפוס (כמו History ← audit_log), ו-ExamResult הוא שם נרדף. המצב העסקי (פרק 10)
    הוא outcome, שמחושב משלוש העמודות ונכתב רק דרך set_outcome (החלטה 200)."""
    __tablename__ = "exam_results"
    __table_args__ = (
        UniqueConstraint("event_id", "student_id", name="uq_exam_results_event_student"),
        CheckConstraint(_in_values("status", ResultStatus), name="ck_exam_results_status"),
        CheckConstraint("attendance IS NULL OR " + _in_values("attendance", Attendance), name="ck_exam_results_attendance"),
        CheckConstraint("result IS NULL OR " + _in_values("result", ExamOutcome), name="ck_exam_results_result"),
        # עקביות: תוצאה רק למי שנכחה; נוכחות רק בשורה שהוזנה; שורה שהוזנה – עם נוכחות
        CheckConstraint("result IS NULL OR attendance = 'present'", name="ck_exam_results_result_needs_presence"),
        CheckConstraint("(status = 'entered') = (attendance IS NOT NULL)", name="ck_exam_results_entered_has_attendance"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    event_id: Mapped[int] = mapped_column(ForeignKey("events.id", ondelete="CASCADE"), index=True)
    student_id: Mapped[int] = mapped_column(ForeignKey("students.id"), index=True)
    attendance: Mapped[Attendance | None] = mapped_column(E(Attendance))
    result: Mapped[ExamOutcome | None] = mapped_column(E(ExamOutcome))
    score: Mapped[float | None] = mapped_column()  # רק אם results.store_score (⏳ שאלה 11)
    status: Mapped[ResultStatus] = mapped_column(E(ResultStatus), default=ResultStatus.not_entered)
    source: Mapped[str] = mapped_column(String(20), default="manual")  # import / manual / postpone
    import_row_id: Mapped[int | None] = mapped_column(ForeignKey("import_rows.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)
    created_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=now)
    updated_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    student: Mapped[Student] = relationship()

    def __init__(self, outcome: AttStatus | None = None, **kw: Any) -> None:
        super().__init__(**kw)
        if outcome is not None or "status" not in kw:
            self.set_outcome(outcome or AttStatus.not_entered)

    @property
    def outcome(self) -> AttStatus:
        key = (ResultStatus(self.status or ResultStatus.not_entered),
               Attendance(self.attendance) if self.attendance else None,
               ExamOutcome(self.result) if self.result else None)
        return _COLUMNS_OUTCOME[key]

    def set_outcome(self, outcome: AttStatus) -> None:
        self.status, self.attendance, self.result = OUTCOME_COLUMNS[AttStatus(outcome)]


ExamResult = AttendanceResult


class ResultListApproval(Base):
    """אישור רשימת הנעדרות ומי שלא עברו (טכנולוגי §4.5; משימה 021). שורה אחת לכל מבחן, נוצרת באישור."""
    __tablename__ = "result_list_approvals"
    event_id: Mapped[int] = mapped_column(ForeignKey("events.id", ondelete="CASCADE"), primary_key=True)
    approved_by_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    approved_at: Mapped[datetime] = mapped_column(DateTime, default=now)
    absent_count: Mapped[int] = mapped_column(Integer, default=0)
    failed_count: Mapped[int] = mapped_column(Integer, default=0)
    approved_by: Mapped[User] = relationship()


class QuizRecord(Base):
    """בוחן או נוכחות בצפייה (פריט, תאריך, מקצוע, תלמידה, נכחה / חסרה). אפיון טכנולוגי §4.5, משימה 052.

    רשומה אחת לכל (סוג, תלמידה, מקצוע, פריט, תאריך): אותה שורה מקובץ אחר מזוהה ככפולה (החלטה 191).
    """
    __tablename__ = "quiz_records"
    __table_args__ = (
        UniqueConstraint("kind", "student_id", "subject_id", "item_name", "date", name="uq_quiz_records_fact"),
        CheckConstraint("kind IN ('quiz', 'viewing')", name="ck_quiz_records_kind"),
        CheckConstraint("result IS NULL OR " + _in_values("result", ExamOutcome), name="ck_quiz_records_result"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    kind: Mapped[str] = mapped_column(String(20))  # quiz / viewing
    item_name: Mapped[str] = mapped_column(String(200))
    date: Mapped[date] = mapped_column(Date)
    subject_id: Mapped[int | None] = mapped_column(ForeignKey("subjects.id"), index=True)
    student_id: Mapped[int] = mapped_column(ForeignKey("students.id"), index=True)
    present: Mapped[bool] = mapped_column(Boolean)
    # בוחן (R1 #201, החלטה 804): נרשמת רק מי שלא עברה, בלי ציון. ציון בעתיד = עמודה נוספת לצד result
    result: Mapped[ExamOutcome | None] = mapped_column(E(ExamOutcome))
    import_id: Mapped[int | None] = mapped_column(ForeignKey("imports.id"), index=True)
    student: Mapped[Student] = relationship()
    subject: Mapped[Subject | None] = relationship()
    import_job: Mapped["ImportJob | None"] = relationship()


# ---------------- נושא 3: השלמות ובוגרות ----------------
# משימה 022 (טכנולוגי §4.6, UML §10.4–10.5, החלטות 170–179). שמות הטבלאות, העמודות והסטטוסים לפי §4.6.
# שמות המחלקות והתכונות בפייתון נשארו כמו באב הטיפוס (Debt = חובת השלמה, MakeupSlot = מועד השלמה),
# כמו ב-History (החלטה 170).

class DebtReason(str, enum.Enum):
    absent = "absent"  # נעדרה
    failed = "failed"  # לא עברה
    postponement_approved = "postponement_approved"  # דחייה מאושרת


class DebtStatus(str, enum.Enum):
    open = "open"  # פתוחה
    in_progress = "in_progress"  # בתהליך
    closed_passed = "closed_passed"  # נסגרה – עברה
    closed_manual = "closed_manual"  # נסגרה ידנית
    cancelled = "cancelled"  # בוטלה


class MRStatus(str, enum.Enum):
    """סטטוס בקשת השלמה (ניסיון). §4.6, ועוד awaiting_exception מתרשים UML §10.5 (החלטה 172).

    מאז M4 (הצעת האפיון 18.12, החלטה 310): בקשה בשלב אחד. awaiting_eligibility = התלמידה בחרה יום וסיבה,
    וממתינה לאישור המרכזת (מוצגת אצלה באפור). awaiting_exception ו-awaiting_placement נשארו רק בשביל
    התאימות של המסד וההיסטוריה: אין אליהם מעבר.
    """
    awaiting_eligibility = "awaiting_eligibility"  # ממתינה לאישור המרכזת (יום וסיבה)
    eligibility_rejected = "eligibility_rejected"  # נדחתה
    awaiting_session_choice = "awaiting_session_choice"  # אושרה (או לא צריכה אישור) – לבחור מועד
    awaiting_exception = "awaiting_exception"  # לא בשימוש מאז M4 (היה: ממתינה לאישור חריגה)
    awaiting_placement = "awaiting_placement"  # לא בשימוש מאז M4 (היה: ממתינה לאישור שיבוץ של המזכירות)
    # אושרה (או לא צריכה אישור) ויש לה יום, אבל עוד לא שילמה במזכירות, ולכן עוד לא רשומה (החלטה 1690).
    # המקום שמור לה עד payment_due_at; אחריו הוא משתחרר והיא חוזרת ל"אפשר לבחור יום"
    approved_unpaid = "approved_unpaid"
    placed = "placed"  # שובצה (רשומה: שולם, או שהתשלום לא נדרש)
    passed = "passed"  # עברה
    failed = "failed"  # לא עברה
    no_show = "no_show"  # לא הגיעה
    cancelled = "cancelled"  # בוטלה
    expired = "expired"  # פגה: המרכזת לא אישרה עד יום לפני ההשלמה (דחופה – עד יום ההשלמה), והתלמידה לא באה (הצעה §6.3, החלטות 316, 1240, 1351)


class MRResult(str, enum.Enum):
    """תוצאת ניסיון (עסקי §9.2 "תוצאה"). נשמרת גם כשהבקשה חוזרת לבחירת מועד אחרי "לא הגיעה"."""
    passed = "passed"
    failed = "failed"
    no_show = "no_show"


class SlotStatus(str, enum.Enum):
    published = "published"  # פורסם
    changed = "changed"  # שונה
    cancelled = "cancelled"  # בוטל
    held = "held"  # התקיים – ממתין לתוצאות
    completed = "completed"  # הושלם


class CallPref(str, enum.Enum):
    """voice_timing (§4.6): מתי יוצא הצינתוק."""
    two_days = "2_days"
    one_day = "1_day"
    morning = "morning"
    none = "none"


# מכונות המצבים (UML §10.4, §10.5; עסקי §10). כל מעבר שלא מופיע כאן אסור. None = יצירה.
# הבדיקה רצה בכל השמה ל-status (@validates), כך שאי אפשר לעקוף אותה. השמה של אותו סטטוס אינה מעבר.
# הפונקציות שמבצעות מעבר ורושמות היסטוריה: services/makeup.set_debt_status / set_mr_status / set_session_status.
DUTY_TRANSITIONS: dict[DebtStatus | None, frozenset[DebtStatus]] = {
    None: frozenset({DebtStatus.open}),
    DebtStatus.open: frozenset({DebtStatus.in_progress, DebtStatus.closed_manual, DebtStatus.cancelled}),
    # בתהליך ← פתוחה: לא עברה, הזכאות נדחתה או בקשת ביטול אושרה – צריך בקשה חדשה (החלטה 173)
    DebtStatus.in_progress: frozenset({DebtStatus.open, DebtStatus.closed_passed, DebtStatus.closed_manual,
                                       DebtStatus.cancelled}),
    # תיקון תוצאת השלמה שהוזנה בטעות (M5, החלטה 710): "עברה" שגויה פותחת את החובה מחדש, עם נימוק
    DebtStatus.closed_passed: frozenset({DebtStatus.in_progress}),
    DebtStatus.closed_manual: frozenset(),
    DebtStatus.cancelled: frozenset(),
}
# חובה שבוטלה או נסגרה ידנית מבטלת את הבקשה הפעילה, בכל שלב (עסקי §7.1.2, BR-15; החלטה 173)
_CANCEL = frozenset({MRStatus.cancelled})
REQUEST_TRANSITIONS: dict[MRStatus | None, frozenset[MRStatus]] = {
    # M4 (החלטה 311): בקשה עם יום וסיבה נולדת ב"ממתינה לאישור המרכזת". דחייה מאושרת, או "לא עברה" בלי יום
    # השלמה פנוי – ב"לבחור מועד". "לא עברה" עם יום פנוי ובוגרת שהמזכירות משבצת – ישר "שובצה"
    None: frozenset({MRStatus.awaiting_eligibility, MRStatus.awaiting_session_choice, MRStatus.placed,
                     MRStatus.approved_unpaid}),
    # אישור עם יום ← שובצה; אישור בלי יום (היום בוטל בינתיים) ← לבחור מועד; פקיעה יום לפני ההשלמה ← פגה
    MRStatus.awaiting_eligibility: frozenset({MRStatus.eligibility_rejected, MRStatus.awaiting_session_choice,
                                              MRStatus.placed, MRStatus.approved_unpaid, MRStatus.expired}) | _CANCEL,
    MRStatus.awaiting_session_choice: frozenset({MRStatus.placed, MRStatus.approved_unpaid}) | _CANCEL,
    # אושרה וממתינה לתשלום: שולמה ← שובצה; לא שולמה בזמן, או שהמועד בוטל ← לבחור מועד (החלטה 1690)
    MRStatus.approved_unpaid: frozenset({MRStatus.placed, MRStatus.awaiting_session_choice}) | _CANCEL,
    MRStatus.awaiting_exception: frozenset(),  # לא בשימוש מאז M4
    MRStatus.awaiting_placement: frozenset(),  # לא בשימוש מאז M4
    # ← לבחור מועד: המועד בוטל או שהמבחן הוצא ממנו
    # ← ממתינה לתשלום: רק ביטול סימון "שולם" שנעשה בטעות, באותו יום (החלטה 1690)
    MRStatus.placed: frozenset({MRStatus.passed, MRStatus.failed, MRStatus.no_show,
                                MRStatus.awaiting_session_choice, MRStatus.approved_unpaid}) | _CANCEL,
    MRStatus.no_show: frozenset({MRStatus.awaiting_session_choice}),  # הזכאות בתוקף (BR-17)
    MRStatus.eligibility_rejected: frozenset(),
    # חזרה ל"שובצה" רק בתיקון תוצאה עם נימוק (M5, החלטה 710): הבקשה חוזרת לרשימת המועד והתוצאה מוזנת מחדש
    MRStatus.passed: frozenset({MRStatus.placed}),
    MRStatus.failed: frozenset({MRStatus.placed}),  # ניסיון חדש = בקשה חדשה (או תיקון תוצאה)
    MRStatus.cancelled: frozenset(),
    MRStatus.expired: frozenset(),  # ניסיון חדש = בקשה חדשה
}
SESSION_TRANSITIONS: dict[SlotStatus | None, frozenset[SlotStatus]] = {
    None: frozenset({SlotStatus.published}),  # פרסום מיידי בלי אישור (עסקי §7.1.1)
    # ← הושלם ישר: מועד שעבר בלי אף נבחנת משובצת (החלטה 175)
    SlotStatus.published: frozenset({SlotStatus.changed, SlotStatus.cancelled, SlotStatus.held,
                                     SlotStatus.completed}),
    SlotStatus.changed: frozenset({SlotStatus.cancelled, SlotStatus.held, SlotStatus.completed}),
    SlotStatus.held: frozenset({SlotStatus.completed}),
    SlotStatus.cancelled: frozenset(),
    SlotStatus.completed: frozenset(),
}
ACTIVE_MR = frozenset({MRStatus.awaiting_eligibility, MRStatus.awaiting_session_choice, MRStatus.approved_unpaid,
                       MRStatus.placed})
OPEN_DEBT = frozenset({DebtStatus.open, DebtStatus.in_progress})


def _can(table: dict, enum_cls, old, new) -> bool:
    old_s = enum_cls(old) if old is not None else None
    new_s = enum_cls(new)
    return new_s == old_s or new_s in table[old_s]


def can_transition_duty(old: DebtStatus | str | None, new: DebtStatus | str) -> bool:
    return _can(DUTY_TRANSITIONS, DebtStatus, old, new)


def can_transition_request(old: MRStatus | str | None, new: MRStatus | str) -> bool:
    return _can(REQUEST_TRANSITIONS, MRStatus, old, new)


def can_transition_session(old: SlotStatus | str | None, new: SlotStatus | str) -> bool:
    return _can(SESSION_TRANSITIONS, SlotStatus, old, new)


class InvalidMakeupTransition(ValueError):
    """מעבר סטטוס שאינו במכונת המצבים של חובה, בקשה או מועד השלמה. מוחזר ללקוח כ-409 (errors.py)."""

    def __init__(self, entity: str, old: enum.Enum | None, new: enum.Enum):
        self.entity, self.old, self.new = entity, old, new
        super().__init__(f"invalid {entity} status transition: {old} -> {new}")


def _checked(entity: str, enum_cls, table: dict, old, new):
    new_s = enum_cls(new)
    if not _can(table, enum_cls, old, new_s):
        raise InvalidMakeupTransition(entity, enum_cls(old) if old is not None else None, new_s)
    return new_s


class Debt(Base):
    """חובת השלמה (טבלה makeup_duties). ישות הציר של ההשלמות (UML §9.1)."""
    __tablename__ = "makeup_duties"
    __table_args__ = (
        CheckConstraint(_in_values("status", DebtStatus), name="ck_makeup_duties_status"),
        CheckConstraint(_in_values("reason", DebtReason), name="ck_makeup_duties_reason"),
        # §4.6: חובה אחת לא מבוטלת לכל תלמידה ומבחן מקורי
        Index("uq_makeup_duties_student_event_active", "student_id", "original_event_id", unique=True,
              postgresql_where=text("status <> 'cancelled'")),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    student_id: Mapped[int] = mapped_column(ForeignKey("students.id"), index=True)
    event_id: Mapped[int] = mapped_column("original_event_id", ForeignKey("events.id"))
    reason: Mapped[DebtReason] = mapped_column(E(DebtReason))
    subject_id: Mapped[int | None] = mapped_column(ForeignKey("subjects.id"))
    specialization_id: Mapped[int | None] = mapped_column(ForeignKey("specializations.id"))  # class_id ב-§4.6
    teacher_name: Mapped[str | None] = mapped_column(String(200))
    status: Mapped[DebtStatus] = mapped_column(E(DebtStatus), default=DebtStatus.open)
    close_reason: Mapped[str | None] = mapped_column(Text)  # סיבת סגירה או ביטול
    closed_by_id: Mapped[int | None] = mapped_column("closed_by", ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)
    student: Mapped[Student] = relationship()
    event: Mapped[Event] = relationship()
    subject: Mapped[Subject | None] = relationship()
    closed_by: Mapped[User | None] = relationship(foreign_keys=[closed_by_id])
    requests: Mapped[list["MakeupRequest"]] = relationship(back_populates="debt", order_by="MakeupRequest.attempt_no")

    def __init__(self, **kw: Any) -> None:
        kw.setdefault("status", DebtStatus.open)  # כך גם יצירה בלי סטטוס מפורש עוברת את בדיקת המעבר
        super().__init__(**kw)

    @validates("status")
    def _check_status(self, _key: str, new: DebtStatus | str) -> DebtStatus:
        return _checked("makeup_duty", DebtStatus, DUTY_TRANSITIONS, self.status, new)


class MakeupRequest(Base):
    """בקשת השלמה – ניסיון אחד של חובה (טבלה makeup_requests)."""
    __tablename__ = "makeup_requests"
    __table_args__ = (
        CheckConstraint(_in_values("status", MRStatus), name="ck_makeup_requests_status"),
        CheckConstraint(f"result IS NULL OR {_in_values('result', MRResult)}", name="ck_makeup_requests_result"),
        CheckConstraint(_in_values("voice_timing", CallPref), name="ck_makeup_requests_voice_timing"),
        UniqueConstraint("duty_id", "attempt_no", name="uq_makeup_requests_duty_attempt"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    debt_id: Mapped[int] = mapped_column("duty_id", ForeignKey("makeup_duties.id"), index=True)
    attempt_no: Mapped[int] = mapped_column(Integer)
    opened_by_id: Mapped[int | None] = mapped_column("opened_by_user_id", ForeignKey("users.id"))
    batch_id: Mapped[str | None] = mapped_column(String(36), index=True)  # כמה חובות שנשלחו יחד (§7.2.1 #4)
    status: Mapped[MRStatus] = mapped_column(E(MRStatus))
    eligibility_by_id: Mapped[int | None] = mapped_column("eligibility_by", ForeignKey("users.id"))
    eligibility_at: Mapped[datetime | None] = mapped_column(DateTime)
    eligibility_note: Mapped[str | None] = mapped_column(Text)
    # הערת הדחייה מוצגת לתלמידה רק אם המרכזת בחרה בכך (FIX54, ט29; החלטה 1240)
    note_visible_to_student: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    # הוגשה כשנשארו פחות מ-makeups.urgent_school_days ימי לימודים עד יום ההשלמה: אפשר לאשר עד יום ההשלמה עצמו
    # (FIX65, ט110; החלטה 1351). רגילה – פגה יום לפני (makeups.expire_school_days_before)
    urgent: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    slot_id: Mapped[int | None] = mapped_column("session_id", ForeignKey("makeup_sessions.id"))
    placement_approved_by_id: Mapped[int | None] = mapped_column("placement_approved_by", ForeignKey("users.id"))
    placement_approved_at: Mapped[datetime | None] = mapped_column(DateTime)
    result: Mapped[MRResult | None] = mapped_column(E(MRResult))
    no_show_reason: Mapped[str | None] = mapped_column(Text)  # סיבת אי-הגעה
    grade: Mapped[float | None] = mapped_column()
    call_pref: Mapped[CallPref] = mapped_column("voice_timing", E(CallPref), default=CallPref.one_day)
    # M4: הסיבה שהתלמידה בחרה מהרשימה או כתבה (הצעה §4 "בקשת השלמה" #4), ו"תגשי אליי" של המרכזת (החלטה 314)
    request_reason: Mapped[str | None] = mapped_column(Text)
    # פרטים לפי עילה והערה למרכזת: אותה סכמה ואימות כמו בבקשת דחייה (services/postpone_details, החלטה 1680)
    details: Mapped[dict | None] = mapped_column(JSONB)
    note: Mapped[str | None] = mapped_column(Text)
    see_me_at: Mapped[datetime | None] = mapped_column(DateTime)
    # תשלום במזכירות (החלטה 1690): עד מתי צריך לשלם, מתי ועל ידי מי סומן "שולם", ותזכורת שכבר נשלחה
    payment_due_at: Mapped[datetime | None] = mapped_column(DateTime)
    paid_at: Mapped[datetime | None] = mapped_column(DateTime)
    paid_by_id: Mapped[int | None] = mapped_column("paid_by", ForeignKey("users.id"))
    payment_reminded_at: Mapped[datetime | None] = mapped_column(DateTime)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)
    debt: Mapped[Debt] = relationship(back_populates="requests")
    slot: Mapped["MakeupSlot | None"] = relationship()
    opened_by: Mapped[User | None] = relationship(foreign_keys=[opened_by_id])

    @validates("status")
    def _check_status(self, _key: str, new: MRStatus | str) -> MRStatus:
        return _checked("makeup_request", MRStatus, REQUEST_TRANSITIONS, self.status, new)


class MakeupSlot(Base):
    """מועד השלמה (טבלה makeup_sessions)."""
    __tablename__ = "makeup_sessions"
    __table_args__ = (CheckConstraint(_in_values("status", SlotStatus), name="ck_makeup_sessions_status"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    date: Mapped[date] = mapped_column(Date, index=True)
    time: Mapped[time] = mapped_column("start_time", Time)
    status: Mapped[SlotStatus] = mapped_column(E(SlotStatus), default=SlotStatus.published)
    reason: Mapped[str | None] = mapped_column("change_reason", Text)  # נימוק שינוי או ביטול
    created_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)
    subjects: Mapped[list[Subject]] = relationship(secondary="makeup_session_subjects")
    events: Mapped[list[Event]] = relationship(secondary="makeup_session_exams")
    comments: Mapped[list["SlotComment"]] = relationship(cascade="all, delete-orphan")

    def __init__(self, **kw: Any) -> None:
        kw.setdefault("status", SlotStatus.published)
        super().__init__(**kw)

    @validates("status")
    def _check_status(self, _key: str, new: SlotStatus | str) -> SlotStatus:
        return _checked("makeup_session", SlotStatus, SESSION_TRANSITIONS, self.status, new)


class SlotSubject(Base):
    """אילו מקצועות נבחנים במועד (עסקי §7.1.1: "מקצועות או מבחנים מקוריים")."""
    __tablename__ = "makeup_session_subjects"
    slot_id: Mapped[int] = mapped_column("session_id", ForeignKey("makeup_sessions.id", ondelete="CASCADE"),
                                         primary_key=True)
    subject_id: Mapped[int] = mapped_column(ForeignKey("subjects.id", ondelete="CASCADE"), primary_key=True)


class SlotEvent(Base):
    """אילו מבחנים מקוריים נבחנים במועד (טבלה makeup_session_exams)."""
    __tablename__ = "makeup_session_exams"
    slot_id: Mapped[int] = mapped_column("session_id", ForeignKey("makeup_sessions.id", ondelete="CASCADE"),
                                         primary_key=True)
    event_id: Mapped[int] = mapped_column("original_event_id", ForeignKey("events.id", ondelete="CASCADE"),
                                          primary_key=True)


class SlotComment(Base):
    __tablename__ = "slot_comments"
    id: Mapped[int] = mapped_column(primary_key=True)
    slot_id: Mapped[int] = mapped_column(ForeignKey("makeup_sessions.id", ondelete="CASCADE"))
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    text: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)
    user: Mapped[User] = relationship()


class MakeupForm(Base):
    """טופס מבחן השלמה: אחד לכל מבחן מקורי (§4.6: PK original_event_id). העלאה חוזרת מחליפה (החלטה 255)."""
    __tablename__ = "makeup_forms"
    # מחיקת אירוע לפני פרסום מוחקת גם את הטופס שהועלה לו (החלטה 1290)
    event_id: Mapped[int] = mapped_column("original_event_id", ForeignKey("events.id", ondelete="CASCADE"),
                                          primary_key=True)
    file_id: Mapped[int] = mapped_column(ForeignKey("files.id"))
    uploaded_by_id: Mapped[int] = mapped_column("uploaded_by", ForeignKey("users.id"))
    uploaded_at: Mapped[datetime] = mapped_column(DateTime, default=now)
    file: Mapped[StoredFile] = relationship()
    uploaded_by: Mapped[User] = relationship()


class ExceptionRequest(Base):
    """חריגה: מבחן השלמה שלישי באותו יום."""
    __tablename__ = "exceptions"
    id: Mapped[int] = mapped_column(primary_key=True)
    request_id: Mapped[int] = mapped_column(ForeignKey("makeup_requests.id"))
    kind: Mapped[str] = mapped_column(String(30), default="third_exam")
    approver_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    status: Mapped[str] = mapped_column(String(20), default="pending")  # pending / approved / rejected
    reason: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)
    request: Mapped[MakeupRequest] = relationship()


class SlotChangeRequest(Base):
    """בקשת החלפת יום או ביטול של שיבוץ שהמרכזת אישרה (M4, החלטה 317). המקום הקודם משתחרר רק באישור."""
    __tablename__ = "slot_change_requests"
    id: Mapped[int] = mapped_column(primary_key=True)
    request_id: Mapped[int] = mapped_column(ForeignKey("makeup_requests.id"))
    kind: Mapped[str] = mapped_column(String(20))  # change / cancel
    reason: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(20), default="pending")  # pending / approved / rejected / cancelled / expired
    decided_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    new_slot_id: Mapped[int | None] = mapped_column("new_session_id", ForeignKey("makeup_sessions.id"))  # בהחלפה
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)
    request: Mapped[MakeupRequest] = relationship()
    new_slot: Mapped["MakeupSlot | None"] = relationship()


class VoiceCallStatus(str, enum.Enum):
    """voice_calls.status (§4.6)."""
    planned = "planned"
    cancelled = "cancelled"
    sent = "sent"
    failed = "failed"


class VoiceCallKind(str, enum.Enum):
    reminder = "reminder"  # "מחר יש לך השלמת מבחן" (M6, הצעה §6.4)
    year_end = "year_end"  # סוף השנה: כל המבחנים שעוד צריך להשלים


class VoiceCall(Base):
    """צינתוק (טבלה voice_calls, §4.6): שיחה אחת ביום לתלמידה. המבחנים בה הם הפריטים (voice_call_items).
    שמות הפייתון נשארו כמו באב הטיפוס (send_date, items), כמו בהחלטה 170."""
    __tablename__ = "voice_calls"
    __table_args__ = (
        CheckConstraint(_in_values("status", VoiceCallStatus), name="ck_voice_calls_status"),
        CheckConstraint(_in_values("kind", VoiceCallKind), name="ck_voice_calls_kind"),
        # שיחה אחת ביום לתלמידה: שני מבחנים באותו יום נכנסים לאותה שיחה (§5.7)
        Index("uq_voice_calls_student_day_planned", "student_id", "call_date", "kind", unique=True,
              postgresql_where=text("status = 'planned'")),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    student_id: Mapped[int] = mapped_column(ForeignKey("students.id"), index=True)
    send_date: Mapped[date] = mapped_column("call_date", Date, index=True)
    send_morning: Mapped[bool] = mapped_column(Boolean, default=False)  # יוצאת בבוקר ולא אחר הצהריים
    kind: Mapped[VoiceCallKind] = mapped_column(E(VoiceCallKind), default=VoiceCallKind.reminder)
    status: Mapped[VoiceCallStatus] = mapped_column(E(VoiceCallStatus), default=VoiceCallStatus.planned)
    cancelled_by_id: Mapped[int | None] = mapped_column("cancelled_by", ForeignKey("users.id"))
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime)
    coordinator_notified_at: Mapped[datetime | None] = mapped_column(DateTime)  # מתי נשלחה למרכזת ההתראה "יוצא מחר"
    sent_at: Mapped[datetime | None] = mapped_column(DateTime)
    provider_ref: Mapped[str | None] = mapped_column(String(100))
    error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)
    student: Mapped[Student] = relationship()
    items: Mapped[list["VoiceCallItem"]] = relationship(back_populates="call", cascade="all, delete-orphan")

    def __init__(self, **kw: Any) -> None:
        kw.setdefault("status", VoiceCallStatus.planned)
        kw.setdefault("kind", VoiceCallKind.reminder)
        super().__init__(**kw)

    @property
    def request_ids(self) -> list[int]:
        """request_ids של §4.6: הבקשות שהשיחה מזכירה (בלי מה שבוטל)."""
        return [i.request_id for i in self.items if i.request_id and not i.cancelled]


class VoiceCallItem(Base):
    """מבחן אחד בצינתוק: בקשת השלמה (תזכורת) או חובה שעוד לא הושלמה (סוף שנה). ביטול נעשה לפי פריט, כי
    בשיחה אחת יכולים להיות מבחנים של שתי מרכזות (עסקי §7.1.6)."""
    __tablename__ = "voice_call_items"
    __table_args__ = (CheckConstraint("request_id IS NOT NULL OR duty_id IS NOT NULL", name="ck_voice_call_items_ref"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    call_id: Mapped[int] = mapped_column(ForeignKey("voice_calls.id", ondelete="CASCADE"), index=True)
    request_id: Mapped[int | None] = mapped_column(ForeignKey("makeup_requests.id"), index=True)
    debt_id: Mapped[int | None] = mapped_column("duty_id", ForeignKey("makeup_duties.id"))
    cancelled: Mapped[bool] = mapped_column(Boolean, default=False)
    cancelled_by_id: Mapped[int | None] = mapped_column("cancelled_by", ForeignKey("users.id"))  # ריק = המערכת
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime)
    cancel_reason: Mapped[str | None] = mapped_column(String(200))
    call: Mapped[VoiceCall] = relationship(back_populates="items")
    request: Mapped[MakeupRequest | None] = relationship()
    duty: Mapped[Debt | None] = relationship()

    @property
    def debt_of(self) -> Debt:
        return self.request.debt if self.request is not None else self.duty


class GradReminder(Base):
    __tablename__ = "grad_reminders"
    id: Mapped[int] = mapped_column(primary_key=True)
    date: Mapped[date] = mapped_column(Date, unique=True)
    status: Mapped[str] = mapped_column(String(20), default="prepared")  # prepared / sent
    channels: Mapped[list] = mapped_column(JSON, default=lambda: ["email", "call"])
    recipients: Mapped[list["GradReminderRecipient"]] = relationship(cascade="all, delete-orphan")


class GradReminderRecipient(Base):
    __tablename__ = "grad_reminder_recipients"
    id: Mapped[int] = mapped_column(primary_key=True)
    reminder_id: Mapped[int] = mapped_column(ForeignKey("grad_reminders.id", ondelete="CASCADE"))
    student_id: Mapped[int] = mapped_column(ForeignKey("students.id"))
    removed: Mapped[bool] = mapped_column(Boolean, default=False)
    removed_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    student: Mapped[Student] = relationship()


# ---------------- שינויים באירוע (E6, #155) ----------------

class ChangeType(str, enum.Enum):
    """סוג שינוי באירוע שפורסם (טכנולוגי §4.4)."""
    date = "date"  # שינוי תאריך
    cancel = "cancel"  # ביטול
    participants = "participants"  # שינוי רשימת נבחנות
    details = "details"  # תיקון פרטים (שם, תיאור, משך, מורה, קבצים, הערות, שעה באותו יום)


class EventChange(Base):
    """שינוי באירוע אחרי הפרסום (טכנולוגי §4.4): בסיס ל"הוזז" ולדוח השינויים.

    כותבים רק דרך services/event_edit.record_change, שרושמת גם את audit_log באותה טרנזקציה (החלטה 526).
    """
    __tablename__ = "event_changes"
    __table_args__ = (CheckConstraint(_in_values("change_type", ChangeType), name="ck_event_changes_change_type"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    event_id: Mapped[int] = mapped_column(ForeignKey("events.id", ondelete="CASCADE"), index=True)
    change_type: Mapped[ChangeType] = mapped_column(E(ChangeType))
    old_value: Mapped[dict | None] = mapped_column(JSON)
    new_value: Mapped[dict | None] = mapped_column(JSON)
    reason: Mapped[str | None] = mapped_column(Text)
    approval_request_id: Mapped[int | None] = mapped_column(ForeignKey("approval_requests.id", ondelete="SET NULL"))
    notify_students: Mapped[bool | None] = mapped_column(Boolean)  # בתיקון פרטים: האם נשלח עדכון לתלמידות
    actor_id: Mapped[int | None] = mapped_column("actor_user_id", ForeignKey("users.id"))  # בשם מי
    typed_by_id: Mapped[int | None] = mapped_column("typed_by_user_id", ForeignKey("users.id"))  # מי הקלידה
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)
