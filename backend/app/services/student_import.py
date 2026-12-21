"""קליטת תלמידות מאקסל ששומרת בפועל (U12, #453; החלטות 1630–1636).

תבנית ייבוא רגילה של services/importer.py (אותו תהליך: העלאה ← תצוגה מקדימה ← שמירה). תבנית הדוגמה
"students" (רשימת תלמידות לבדיקה בלבד) נשארת כמו שהיא.

עמודות (שורה ראשונה בקובץ):
    ת"ז           – חובה, עם בדיקת ספרת ביקורת. מזהה את התלמידה: ת"ז קיימת = עדכון, חדשה = הוספה.
    שם פרטי, שם משפחה – או במקומן "שם מלא" (המילה הראשונה = שם פרטי, השאר = שם משפחה).
    כיתת אם        – חובה, שם של כיתה קיימת.
    שנת סיום       – רשות: בוחרת בין כמה כיתות אם באותו שם (בשנים שונות). בלי שנה ועם כמה התאמות – שגיאה.
    התמחויות       – רשות: שמות מופרדים בפסיק. ריק בתלמידה קיימת = ההתמחויות לא משתנות; מלא = מחליף אותן.
    טלפון, מייל    – רשות. ריק בתלמידה קיימת = לא משתנה.
שמות כיתות והתמחויות מותאמים בלי רווחים מיותרים, ובלי הבדל בגרשיים ובאותיות סופיות (החלטה 1632).
השיוך לכיתה ולהתמחויות עובר דרך המנגנון של השיוך הידני (routers/core._set_membership), כדי שהרשימות של
מבחנים עתידיים יתעדכנו בדיוק כמו בשיוך ידני (GroupMembershipChanged).
"""
from __future__ import annotations

import re
from typing import Any

from sqlalchemy.orm import Session

from ..models import HomeClass, ImportJob, Specialization, Student, StudentStatus, User
from .history import changed_fields, record
from .importer import Template, register, student_by_nid
from .input_rules import InputProblem, excel_phone, optional_email, optional_phone, required_text
from .lifecycle import membership_impact
from .util import normalize_national_id, valid_national_id

NID, FIRST, LAST, FULL, CLASS, YEAR, SPECS, PHONE, EMAIL = (
    "ת\"ז", "שם פרטי", "שם משפחה", "שם מלא", "כיתת אם", "שנת סיום", "התמחויות", "טלפון", "מייל")

# פרטי התלמידה שהייבוא מעדכן (השיוך לכיתה ולהתמחויות נרשם בנפרד, ב-_set_membership)
FIELDS = ("first_name", "last_name", "phone", "email")

_check_first = required_text(Student, "first_name", "שם פרטי", "חסר שם פרטי")
_check_last = required_text(Student, "last_name", "שם משפחה", "חסר שם משפחה")
_check_phone = optional_phone(Student)
_check_email = optional_email(Student)

_FINALS = str.maketrans("ךםןףץ", "כמנפצ")
_QUOTES = re.compile(r"[\"'`״׳“”„‘’]")
_DASH = re.compile(r"\s*[-–—־‐]\s*")


def name_key(name: str) -> str:
    """מפתח להתאמת שם כיתה או התמחות: בלי גרשיים, אותיות סופיות כרגילות, כל סוגי המקף כמקף אחד בלי רווחים
    סביבו ("שנה א' – כיתה 1" = "שנה א-כיתה 1"), ורווח אחד בין מילים (החלטה 1632)."""
    s = _DASH.sub("-", _QUOTES.sub("", name or ""))
    return re.sub(r"\s+", " ", s).strip().translate(_FINALS).casefold()


def split_list(value: str) -> list[str]:
    """"א, ב ,ג" ← ["א", "ב", "ג"]. גם פסיק עברי/ערבי ונקודה-פסיק."""
    return [x.strip() for x in re.split(r"[,،;]", value or "") if x.strip()]


def _by_key(rows) -> dict[str, list]:
    out: dict[str, list] = {}
    for r in rows:
        out.setdefault(name_key(r.name), []).append(r)
    return out


def _pick_class(db: Session, name: str, year: str, errors: list[str]) -> HomeClass | None:
    """כיתת האם לפי שם, ו"שנת סיום" (רשות) כשיש כמה כיתות באותו שם בשנים שונות (#452, החלטה 1636).
    לא לוקחים סתם את הראשונה: כמה התאמות בלי שנה – שגיאה בשורה. עובד גם כשלכיתה אין שדה שנה במסד."""
    found = _by_key(db.query(HomeClass).all()).get(name_key(name), [])
    if not found:
        errors.append(f"כיתת האם \"{name}\" לא קיימת")
        return None
    if year:
        if not year.isdigit():
            errors.append(f"שנת הסיום \"{year}\" אינה תקינה")
            return None
        if hasattr(HomeClass, "graduation_year"):
            found = [c for c in found if getattr(c, "graduation_year", None) == int(year)]
            if not found:
                errors.append(f"אין כיתת אם \"{name}\" עם שנת סיום {year}")
                return None
    if len(found) > 1:
        errors.append(f"יש כמה כיתות אם בשם \"{name}\" – ציינו גם שנת סיום")
        return None
    return found[0]


def _nid_digits(raw: str) -> str:
    """ת"ז כמו שהוקלדה, רק הספרות (רווחים, מקפים ותווי כיווניות מהעתקה מוסרים, כמו normalize_nid)."""
    return re.sub(r"\D", "", raw or "")


def _names(row: dict) -> tuple[str, str]:
    first, last = (row.get(FIRST) or "").strip(), (row.get(LAST) or "").strip()
    if not first and not last and (row.get(FULL) or "").strip():
        parts = row[FULL].split()
        first, last = parts[0], " ".join(parts[1:])
    return first, last


def _membership_ids(st: Student) -> tuple[int | None, list[int]]:
    return st.home_class_id, sorted(s.id for s in st.specializations)


@register
class StudentRosterTemplate(Template):
    kind = "student_roster"
    title = "קליטת תלמידות"
    columns = [NID, CLASS]  # חובה; ושם: "שם פרטי" + "שם משפחה" או "שם מלא" (missing_columns)
    queue_unknown = False  # אין "לא זוהו": ת"ז חדשה היא תלמידה חדשה
    # ייבוא חוזר של אותו קובץ מותר: הוא מעדכן לפי ת"ז ולא יוצר כפילות (החלטה 1631)
    check_duplicate_file = False
    extensions = (".xlsx", ".csv")

    def missing_columns(self, header: set[str]) -> list[str]:
        missing = [c for c in self.columns if c not in header]
        if FULL not in header:
            missing += [c for c in (FIRST, LAST) if c not in header]
        return missing

    def template_columns(self) -> list[str]:
        return [NID, FIRST, LAST, CLASS, YEAR, SPECS, PHONE, EMAIL]

    def classify(self, db: Session, row: dict, ctx: dict):
        errors: list[str] = []
        data: dict[str, Any] = {}

        raw_nid = _nid_digits(row.get(NID, ""))
        if not raw_nid:
            errors.append("חסרה ת\"ז")
        elif not valid_national_id(raw_nid):
            errors.append("ת\"ז לא תקינה (ספרת הביקורת לא מתאימה)")
        st = student_by_nid(db, raw_nid) if raw_nid and not errors else None
        if st is not None and st.status != StudentStatus.active:
            errors.append("התלמידה בוגרת. את הפרטים של בוגרת מעדכנים בכרטיס שלה")

        first, last = _names(row)
        for check, value, key in ((_check_first, first, "first_name"), (_check_last, last, "last_name"),
                                  (_check_phone, excel_phone(row.get(PHONE)), "phone"), (_check_email, row.get(EMAIL), "email")):
            try:
                data[key] = check(value or "")
            except InputProblem as p:
                errors.append(p.message_he)

        class_name = (row.get(CLASS) or "").strip()
        home_class = None
        if not class_name:
            errors.append("חסרה כיתת אם")
        else:
            home_class = _pick_class(db, class_name, (row.get(YEAR) or "").strip(), errors)

        spec_ids: list[int] | None = None  # None = העמודה ריקה: לא משנים את ההתמחויות (החלטה 1633)
        spec_names = split_list(row.get(SPECS, ""))
        if spec_names:
            specs = _by_key(db.query(Specialization).all())
            spec_ids = []
            for name in spec_names:
                found = specs.get(name_key(name), [])
                if not found:
                    errors.append(f"ההתמחות \"{name}\" לא קיימת")
                elif len(found) > 1:
                    errors.append(f"יש כמה התמחויות בשם \"{name}\"")
                elif not found[0].active:
                    errors.append(f"ההתמחות \"{name}\" הורדה מהבחירה")
                elif found[0].id not in spec_ids:
                    spec_ids.append(found[0].id)

        if errors:
            return "error", "; ".join(errors)
        assert home_class is not None
        data.update(national_id=normalize_national_id(raw_nid), home_class_id=home_class.id,
                    home_class=home_class.name, specialization_ids=spec_ids,
                    student=f"{data['first_name']} {data['last_name']}")
        if st is None:
            return "ok", {**data, "action": "new", "student_id": None, "changes": [], "impact": None}

        # תלמידה קיימת: מה ישתנה. ריק בטלפון או במייל לא מוחק (החלטה 1633)
        changes = [f for f in FIELDS if data[f] is not None and data[f] != getattr(st, f)]
        old_class, old_specs = _membership_ids(st)
        new_specs = sorted(spec_ids) if spec_ids is not None else old_specs
        if home_class.id != old_class:
            changes.append("home_class")
        if new_specs != old_specs:
            changes.append("specializations")
        impact = None
        if "home_class" in changes or "specializations" in changes:
            # ההשפעה על מבחנים עתידיים – אותו חישוב כמו לפני שמירת שיוך ידני (POST /students/impact)
            imp = membership_impact(db, st, home_class.id, set(new_specs))
            if imp["events_added"] or imp["events_removed"] or imp["clashes"]:
                impact = {"events_added": imp["events_added"], "events_removed": imp["events_removed"],
                          "clashes": len(imp["clashes"])}
        return "ok", {**data, "action": "update" if changes else "same", "student_id": st.id,
                      "changes": changes, "impact": impact}

    def save(self, db: Session, items: list[dict], ctx: dict, user: User) -> int:
        """יצירה או עדכון לפי ת"ז, שוב בזמן השמירה (מצב המסד יכול להשתנות אחרי התצוגה המקדימה)."""
        from ..routers.core import _set_membership  # אותו שיוך כמו בטופס התלמידה (בתוך הפונקציה: מניעת מעגל ייבוא)

        added = updated = unchanged = 0
        reason = "ייבוא תלמידות מאקסל"
        for it in items:
            st = student_by_nid(db, it["national_id"])
            if st is None:
                st = Student(first_name=it["first_name"], last_name=it["last_name"], national_id=it["national_id"],
                             phone=it["phone"], email=it["email"])
                db.add(st)
                db.flush()
                record(db, "student", st.id, "הוספת תלמידה", actor=user, reason=reason)
                _set_membership(db, st, it["home_class_id"], it["specialization_ids"] or [], user)
                added += 1
                continue
            if st.status != StudentStatus.active:
                unchanged += 1  # עברה לבוגרת אחרי התצוגה המקדימה: לא נוגעים
                continue
            before = {f: getattr(st, f) for f in FIELDS}
            membership_before = _membership_ids(st)
            for f in FIELDS:
                if it[f] is not None:
                    setattr(st, f, it[f])
            old_diff, new_diff = changed_fields(before, {f: getattr(st, f) for f in FIELDS})
            if new_diff:
                record(db, "student", st.id, "עריכת פרטים", actor=user, old=old_diff, new=new_diff, reason=reason)
            specs = it["specialization_ids"] if it["specialization_ids"] is not None else membership_before[1]
            _set_membership(db, st, it["home_class_id"], specs, user)
            if new_diff or _membership_ids(st) != membership_before:
                updated += 1
            else:
                unchanged += 1
        job = db.get(ImportJob, ctx["import_id"])
        if job is not None:
            # נשמר במונים של הייבוא, ולכן גם ברשומת ההיסטוריה "שמירת ייבוא" (importer.commit)
            job.counts = {**(job.counts or {}), "added": added, "updated": updated, "unchanged": unchanged}
        return added + updated

    def commit_report(self, db: Session, job: ImportJob) -> Any:
        c = job.counts or {}
        return {"added": c.get("added", 0), "updated": c.get("updated", 0), "unchanged": c.get("unchanged", 0)}
