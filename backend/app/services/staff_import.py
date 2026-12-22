"""ייבוא צוות מאקסל: מרכזות ומזכירות (U14, #455; החלטות 1650–1655).

תבנית ייבוא אחת בשירות הייבוא המשותף (`services/importer.py`): תצוגה מקדימה עם חדשות, עדכונים ושגיאות,
ושמירה רק אחרי אישור. ייבוא חוזר מזהה משתמשת לפי שם המשתמש (בלי הבדל בין אותיות גדולות לקטנות) ומעדכן אותה,
ולא יוצר כפילות. רק תפקיד-על (`routers/staff_import.py`).

העמודות:
- חובה: "שם מלא", "שם משתמש", "תפקיד" (מרכזת / מזכירה / שתיהן, למשל "מרכזת, מזכירה" או "מרכזת ומזכירה").
- רשות: "מייל", "טלפון", "מקצועות" ו"התמחויות" (למרכזת, לפי שם קיים, מופרדים בפסיק), "מרכזות" (למזכירה: שמות
  המשתמש של המרכזות שהיא משויכת אליהן, לפי השיוך של U5 – `secretary_assignment`).
- תא ריק בשורת עדכון = בלי שינוי בשדה הזה.

יצירת משתמשת – כמו הוספה ידנית בניהול המשתמשות: סיסמה זמנית שחובה להחליף בכניסה הראשונה. כאן הסיסמה נוצרת
אקראית בשמירה (`auth_security.temp_password`), מוחזרת פעם אחת בתשובת השמירה לרשימה להדפסה, ולא נשמרת בשום מקום.
"""
from __future__ import annotations

import io
import re
from typing import Any

from openpyxl import Workbook
from sqlalchemy import func
from sqlalchemy.orm import Session

from ..models import ImportJob, Role, Specialization, Subject, User
from ..security import bad, hash_password
from . import app_settings, auth_security, files, importer, secretary_assignment
from .history import record
from .input_rules import InputProblem, excel_phone, optional_email, optional_phone, required_text
from .notify import notify

KIND = "staff"

FULL_NAME, USERNAME, ROLE = "שם מלא", "שם משתמש", "תפקיד"
EMAIL, PHONE, SUBJECTS, SPECS, COORDS = "מייל", "טלפון", "מקצועות", "התמחויות", "מרכזות"
COLUMNS = [FULL_NAME, USERNAME, ROLE]
OPTIONAL_COLUMNS = [EMAIL, PHONE, SUBJECTS, SPECS, COORDS]

# התפקידים שהקובץ קובע. תפקיד-על והרשאות לא נקבעים מאקסל, ובעדכון הם נשמרים כמו שהם (החלטה 1652)
IMPORTED_ROLES = (Role.coordinator.value, Role.secretary.value)
ROLE_WORDS = {"מרכזת": Role.coordinator.value, "מרכזות": Role.coordinator.value, "coordinator": Role.coordinator.value,
              "מזכירה": Role.secretary.value, "מזכירות": Role.secretary.value, "secretary": Role.secretary.value}
ROLE_LABEL = {Role.coordinator.value: "מרכזת", Role.secretary.value: "מזכירה"}

# הסיסמאות שנוצרו בשמירה, עד שהן מוחזרות בתשובה (commit_report באותה בקשה). לא נשמרות במסד ולא בלוג
_PASSWORDS: dict[int, dict[str, Any]] = {}

_check_name = required_text(User, "full_name", "השם המלא", "חסר שם מלא")
_check_username = required_text(User, "username", "שם המשתמש", "חסר שם משתמש")
_check_email = optional_email(User)
_check_phone = optional_phone(User)


def split_list(v: Any) -> list[str]:
    """רשימה בתא אחד: מופרדת בפסיק, נקודה-פסיק או שורה חדשה. בלי כפילויות, בסדר המקורי."""
    return list(dict.fromkeys(x.strip() for x in re.split(r"[,;\n،]", str(v or "")) if x.strip()))


def parse_roles(v: Any) -> list[str]:
    """"מרכזת", "מזכירה", "מרכזת, מזכירה", "מרכזת ומזכירה". מילה לא מוכרת – InputProblem."""
    out: list[str] = []
    for word in re.split(r"[\s,;/+&\n]+", str(v or "").strip()):
        if not word:
            continue
        w = word.lower()
        if w not in ROLE_WORDS and w.startswith("ו") and w[1:] in ROLE_WORDS:
            w = w[1:]  # "ומזכירה"
        if w == "ו":
            continue
        if w not in ROLE_WORDS:
            raise InputProblem(f"תפקיד לא מוכר: \"{word}\". אפשר לכתוב מרכזת, מזכירה או שתיהן")
        if ROLE_WORDS[w] not in out:
            out.append(ROLE_WORDS[w])
    if not out:
        raise InputProblem("חסר תפקיד (מרכזת, מזכירה או שתיהן)")
    return [r for r in IMPORTED_ROLES if r in out]


def user_by_username(db: Session, username: str) -> User | None:
    """משתמשת לפי שם משתמש, בלי הבדל בין אותיות גדולות לקטנות (כדי ש-Miriam ו-miriam לא יהיו שתיים)."""
    rows = db.query(User).filter(func.lower(User.username) == username.strip().lower()).order_by(User.id).all()
    exact = [u for u in rows if u.username == username.strip()]
    found = exact or rows
    return found[0] if found else None


def _file_roles(db: Session, ctx: dict) -> dict[str, list[str]]:
    """שם משתמש (אותיות קטנות) ← התפקידים שלה בקובץ. כדי שמזכירה תוכל להיות משויכת למרכזת שנוספת באותו קובץ.
    נקרא פעם אחת לייבוא ונשמר בהקשר של הפענוח (אותו ctx לכל השורות ב-parse_rows)."""
    cached = ctx.get("_staff_roles")
    if cached is not None:
        return cached
    out: dict[str, list[str]] = {}
    job = db.get(ImportJob, ctx.get("import_id")) if ctx.get("import_id") else None
    if job is not None and job.file is not None:
        for _, raw in importer.read_lines(files.read_file(job.file), job.filename):
            name = str(raw.get(USERNAME) or "").strip().lower()
            try:
                roles = parse_roles(raw.get(ROLE))
            except InputProblem:
                continue
            if name and name not in out:
                out[name] = roles
    ctx["_staff_roles"] = out
    return out


def _names(db: Session, model: Any, names: list[str], what: str) -> list[Any]:
    """שורות לפי שם קיים ופעיל (מקצוע או התמחות). שם שלא נמצא – InputProblem."""
    found = {x.name.strip(): x for x in db.query(model).filter(model.name.in_(names)).all()} if names else {}
    missing = [n for n in names if n not in found]
    if missing:
        raise InputProblem(f"{what} לא קיים במערכת: " + ", ".join(missing))
    retired = [n for n in names if not found[n].active]
    if retired:
        raise InputProblem(f"{what} הורד מהבחירה: " + ", ".join(retired))
    return [found[n] for n in names]


def _coordinator_names(db: Session, u: User) -> list[str]:
    ids = secretary_assignment.coordinator_ids_of(db, u)
    return sorted(x.username for x in db.query(User).filter(User.id.in_(ids)).all()) if ids else []


@importer.register
class StaffTemplate(importer.Template):
    kind = KIND
    title = "צוות (מרכזות ומזכירות)"
    columns = COLUMNS
    queue_unknown = False  # אין תור למזכירות: כל שורה שלא נקלטת היא שגיאה
    check_duplicate_file = False  # ייבוא חוזר של אותו קובץ מעדכן ולא מכפיל (החלטה 1651)

    def key(self, row: dict):
        return str(row.get(USERNAME) or "").strip().lower()

    def sample(self, db: Session, ctx: dict) -> list[list]:
        return []

    def classify(self, db: Session, row: dict, ctx: dict):
        try:
            return "ok", self._classify(db, row, ctx)
        except InputProblem as e:
            return "error", e.message_he

    def _classify(self, db: Session, row: dict, ctx: dict) -> dict:
        full_name = _check_name(str(row.get(FULL_NAME) or ""))
        username = _check_username(str(row.get(USERNAME) or ""))
        if re.search(r"\s", username):
            raise InputProblem("שם המשתמש לא יכול להכיל רווחים")
        roles = parse_roles(row.get(ROLE))
        email = _check_email(str(row.get(EMAIL) or ""))
        phone = _check_phone(excel_phone(row.get(PHONE)))
        subjects = split_list(row.get(SUBJECTS))
        specs = split_list(row.get(SPECS))
        coords = split_list(row.get(COORDS))

        u = user_by_username(db, username)
        if u is not None and u.has(Role.student):
            raise InputProblem("שם המשתמש שייך לחשבון של תלמידה")
        if u is not None and not u.active:
            raise InputProblem("המשתמשת מושבתת. אפשר לעדכן אותה רק בניהול המשתמשות")
        is_coord, is_sec = Role.coordinator.value in roles, Role.secretary.value in roles

        if email:
            if auth_security.email_taken(db, email, except_id=u.id if u else None):
                raise InputProblem("המייל כבר רשום אצל משתמשת אחרת")
            seen_emails = ctx.setdefault("_staff_emails", {})
            other = seen_emails.setdefault(email.lower(), username.lower())
            if other != username.lower():
                raise InputProblem("המייל מופיע בקובץ גם אצל משתמשת אחרת")

        spec_rows = _names(db, Specialization, specs, "התמחות")
        if subjects and not is_coord:
            raise InputProblem("מקצועות אפשר לשייך רק למרכזת")
        subject_rows = _names(db, Subject, subjects, "מקצוע")
        seen_subjects = ctx.setdefault("_staff_subjects", {})
        for s in subject_rows:
            if s.coordinator_id is not None and (u is None or s.coordinator_id != u.id):
                owner = db.get(User, s.coordinator_id)
                raise InputProblem(f"המקצוע {s.name} כבר שייך ל{owner.full_name if owner else 'מרכזת אחרת'}. "
                                   "העברת מקצוע נעשית בניהול המשתמשות, במסך המקצועות")
            if seen_subjects.setdefault(s.id, username.lower()) != username.lower():
                raise InputProblem(f"המקצוע {s.name} מופיע בקובץ גם אצל מרכזת אחרת")

        if coords and not is_sec:
            raise InputProblem("מרכזות אפשר לשייך רק למזכירה")
        in_file = _file_roles(db, ctx)
        for c in coords:
            if c.lower() == username.lower():
                raise InputProblem("מזכירה לא משויכת לעצמה")
            if c.lower() in in_file:
                if Role.coordinator.value not in in_file[c.lower()]:
                    raise InputProblem(f"{c} לא מוגדרת בקובץ כמרכזת")
                continue
            cu = user_by_username(db, c)
            if cu is None or not cu.active or not cu.has(Role.coordinator):
                raise InputProblem(f"לא נמצאה מרכזת פעילה עם שם המשתמש {c}")

        if u is not None and Role.coordinator.value not in roles and u.has(Role.coordinator) \
                and db.query(Subject).filter(Subject.coordinator_id == u.id).count():
            raise InputProblem("אי אפשר להסיר תפקיד מרכזת ממי שעדיין יש לה מקצועות. קודם מעבירים אותם")

        data: dict[str, Any] = {
            "username": username, "full_name": full_name, "name": full_name, "roles": roles,
            "email": email, "phone": phone,
            "specialization_ids": [s.id for s in spec_rows], "subject_ids": [s.id for s in subject_rows],
            "coordinators": coords, "user_id": u.id if u else None,
        }
        if u is None:
            data["action"], data["changes"] = "create", []
            return data
        changes = []
        if full_name != u.full_name:
            changes.append("שם")
        if email and email != (u.email or ""):
            changes.append("מייל")
        if phone and phone != (u.phone or ""):
            changes.append("טלפון")
        if sorted(r for r in (u.roles or []) if r in IMPORTED_ROLES) != sorted(roles):
            changes.append("תפקיד")
        if spec_rows and sorted(data["specialization_ids"]) != sorted(s.id for s in u.specializations):
            changes.append("התמחויות")
        if any(s.coordinator_id != u.id for s in subject_rows):
            changes.append("מקצועות")
        if coords and sorted(c.lower() for c in coords) != [n.lower() for n in _coordinator_names(db, u)]:
            changes.append("מרכזות")
        data["action"] = "update" if changes else "same"
        data["changes"] = changes
        return data

    def save(self, db: Session, items: list[dict], ctx: dict, user: User) -> int:
        """שתי סבבים: קודם המשתמשות (חדשות ועדכונים), ואז השיוך של המזכירות, כדי שמרכזת שנוספה באותו קובץ
        כבר תהיה קיימת. בלי commit."""
        min_len = int(app_settings.get("auth.password_min_length", db))
        passwords: list[dict[str, str]] = []
        by_name: dict[str, User] = {}
        created = updated = 0
        for it in items:
            if it.get("action") == "same":
                u = db.get(User, it["user_id"])
                if u is not None:
                    by_name[u.username.lower()] = u
                continue
            if it.get("action") == "create":
                if user_by_username(db, it["username"]) is not None:
                    bad(f"שם המשתמש {it['username']} נתפס מאז התצוגה המקדימה. אפשר להעלות את הקובץ שוב")
                u = self._create(db, it, user, passwords, min_len, int(ctx["import_id"]))
                created += 1
            else:
                u = db.get(User, it["user_id"])
                if u is None:
                    bad("משתמשת מהתצוגה המקדימה לא נמצאה. אפשר להעלות את הקובץ שוב")
                assert u is not None
                self._update(db, u, it, user)
                updated += 1
            self._assign_subjects(db, u, it.get("subject_ids") or [], user)
            by_name[u.username.lower()] = u
        db.flush()
        skipped = self._assign_secretaries(db, items, by_name, user)
        _PASSWORDS[int(ctx["import_id"])] = {"created": created, "updated": updated,
                                             "unchanged": sum(1 for it in items if it.get("action") == "same"),
                                             "passwords": passwords, "skipped_assignments": skipped}
        return created + updated

    def _create(self, db: Session, it: dict, actor: User, passwords: list, min_len: int, import_id: int) -> User:
        temp = auth_security.temp_password(max(10, min_len))
        u = User(username=it["username"], full_name=it["full_name"], password_hash=hash_password(temp),
                 must_change_password=True, roles=list(it["roles"]), perms=[], phone=it.get("phone"),
                 email=it.get("email"))
        u.specializations = self._specs(db, it)
        db.add(u)
        db.flush()
        record(db, "user", u.id, "יצירת חשבון מייבוא", actor=actor,
               new={"roles": u.roles, "perms": u.perms, "import_id": import_id})
        passwords.append({"full_name": u.full_name, "username": u.username, "password": temp})
        return u

    @staticmethod
    def _specs(db: Session, it: dict) -> list[Specialization]:
        ids = it.get("specialization_ids") or []
        return db.query(Specialization).filter(Specialization.id.in_(ids)).all() if ids else []

    def _update(self, db: Session, u: User, it: dict, actor: User) -> None:
        old_d = {"full_name": u.full_name, "phone": u.phone, "email": u.email}
        u.full_name = it["full_name"]
        if it.get("phone"):
            u.phone = it["phone"]
        if it.get("email"):
            u.email = it["email"]
        new_d = {"full_name": u.full_name, "phone": u.phone, "email": u.email}
        diff_old = {k: v for k, v in old_d.items() if new_d[k] != v}
        if diff_old:
            record(db, "user", u.id, "עריכת פרטים מייבוא", actor=actor, old=diff_old,
                   new={k: new_d[k] for k in diff_old})
        old_a = {"roles": sorted(u.roles or []), "specializations": sorted(s.id for s in u.specializations)}
        u.roles = [r for r in (u.roles or []) if r not in IMPORTED_ROLES] + list(it["roles"])
        if it.get("specialization_ids"):
            u.specializations = self._specs(db, it)
        new_a = {"roles": sorted(u.roles), "specializations": sorted(s.id for s in u.specializations)}
        if old_a != new_a:
            record(db, "user", u.id, "שינוי הרשאות מייבוא", actor=actor, old=old_a, new=new_a)
            notify(db, u, "perm_change", "ההרשאות שלך עודכנו: תפקידים או התמחויות", channels=("in_app", "digest"))

    @staticmethod
    def _assign_subjects(db: Session, u: User, subject_ids: list[int], actor: User) -> None:
        for sid in subject_ids:
            s = db.get(Subject, sid)
            if s is None or s.coordinator_id == u.id:
                continue
            if s.coordinator_id is not None:
                bad(f"המקצוע {s.name} שויך למרכזת אחרת מאז התצוגה המקדימה. אפשר להעלות את הקובץ שוב")
            s.coordinator_id = u.id
            record(db, "subject", s.id, "שיוך מרכזת מייבוא", actor=actor, old={"coordinator_id": None},
                   new={"coordinator_id": u.id})

    @staticmethod
    def _assign_secretaries(db: Session, items: list[dict], by_name: dict[str, User], actor: User) -> list[str]:
        """המרכזות של כל מזכירה בקובץ – דרך secretary_assignment.set_secretaries (היסטוריה והודעות של U5).
        מרכזת שהשורה שלה לא נשמרה (שגיאה) – השיוך אליה מדולג, ומוחזר בדוח."""
        skipped: list[str] = []
        wanted: dict[int, set[int]] = {}  # מזכירה ← המרכזות שלה לפי הקובץ
        for it in items:
            if not it.get("coordinators") or Role.secretary.value not in it["roles"]:
                continue
            sec = by_name.get(it["username"].lower())
            if sec is None:
                continue
            ids = set()
            for c in it["coordinators"]:
                cu = by_name.get(c.lower()) or user_by_username(db, c)
                if cu is None or not cu.active or not cu.has(Role.coordinator):
                    skipped.append(f"{sec.full_name} ← {c}")
                    continue
                ids.add(cu.id)
            wanted[sec.id] = ids
        if not wanted:
            return skipped
        current: dict[int, set[int]] = {sid: set(secretary_assignment.coordinator_ids_of(db, db.get(User, sid)))
                                        for sid in wanted}
        affected = sorted({c for sid in wanted for c in wanted[sid] ^ current[sid]})
        for cid in affected:
            coord = db.get(User, cid)
            assert coord is not None
            ids = set(secretary_assignment.secretary_ids_of(db, cid))
            for sid, cs in wanted.items():
                if cid in cs:
                    ids.add(sid)
                else:
                    ids.discard(sid)
            secretary_assignment.set_secretaries(db, coord, sorted(ids), actor=actor)
        return skipped

    def commit_report(self, db: Session, job: ImportJob) -> Any:
        """הסיכום והסיסמאות הזמניות של החדשות. מוחזר פעם אחת בלבד (pop), ולא נשמר."""
        return _PASSWORDS.pop(job.id, None)


def forget(import_id: int) -> None:
    """מחיקת הסיסמאות של ייבוא מהזיכרון (גם כשהשמירה נכשלה אחרי save)."""
    _PASSWORDS.pop(import_id, None)


def template_xlsx() -> bytes:
    """תבנית להורדה: גיליון ראשון עם הכותרות בלבד (הוא שנקרא בייבוא), וגיליון שני עם הסבר ודוגמה."""
    wb = Workbook()
    ws = wb.active
    assert ws is not None
    ws.title = "צוות"
    ws.sheet_view.rightToLeft = True
    ws.append(COLUMNS + OPTIONAL_COLUMNS)
    for col in "ABCDEFGH":
        ws.column_dimensions[col].width = 22
    help_ = wb.create_sheet("הסבר ודוגמה")
    help_.sheet_view.rightToLeft = True
    help_.column_dimensions["A"].width = 18
    help_.column_dimensions["B"].width = 90
    help_.append(["עמודה", "מה כותבים"])
    for row in [
        [FULL_NAME, "חובה"],
        [USERNAME, "חובה, בלי רווחים. ייבוא חוזר מעדכן את המשתמשת לפי שם המשתמש, ולא יוצר כפילות"],
        [ROLE, "חובה: מרכזת, מזכירה, או שתיהן (\"מרכזת, מזכירה\")"],
        [EMAIL, "רשות. משמש לכניסה למערכת ולשחזור סיסמה"],
        [PHONE, "רשות"],
        [SUBJECTS, "רשות, למרכזת: שמות מקצועות קיימים שעוד אין להם מרכזת, מופרדים בפסיק"],
        [SPECS, "רשות, למרכזת: שמות התמחויות קיימות, מופרדים בפסיק"],
        [COORDS, "רשות, למזכירה: שמות המשתמש של המרכזות שהיא משויכת אליהן, מופרדים בפסיק"],
        ["", "תא ריק בשורה של משתמשת קיימת = בלי שינוי בשדה הזה. תפקיד-על והרשאות נקבעים רק בניהול המשתמשות"],
        ["", ""],
        ["דוגמה", "  |  ".join(COLUMNS + OPTIONAL_COLUMNS)],
        ["", "רחל כהן  |  rachel  |  מרכזת  |  rachel@example.org  |  050-0000000  |  תנ\"ך  |  חינוך  |"],
        ["", "שושנה לוי  |  shoshana  |  מזכירה  |  |  |  |  |  rachel"],
    ]:
        help_.append(row)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()

