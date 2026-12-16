"""רכיב ייבוא אקסל אחד לכל המערכת (משימות 010, 011). איך מגדירים תבנית חדשה: CLAUDE.md, "ייבוא אקסל".

תבנית = מחלקה שיורשת מ-Template ונרשמת ב-@register:
    kind, title, columns (כותרות צפויות), key(row) לזיהוי כפולות (ברירת מחדל: ת"ז מנורמלת),
    classify(db, row, ctx) -> ("ok", data) | ("unknown", reason) | ("error", reason)
    save(db, items, ctx, user) -> שומרת את השורות התקינות (can_commit = False לתבנית לתצוגה בלבד)
    resolve(db, row, student_id, ctx, user) -> שמירה אחרי שיוך ידני (לא חובה)
התצוגה המקדימה (preview) לא כותבת שום נתון עסקי: רק רשומת ImportJob עם התוצאה.
"""
from __future__ import annotations

import hashlib
import io
from datetime import date, datetime

from openpyxl import load_workbook
from sqlalchemy.orm import Session

from ..models import ImportJob, ImportRow, ImportStatus, Student, User
from ..security import bad
from .excel import table_xlsx
from .notify import notify, secretaries

TEMPLATES: dict[str, "Template"] = {}


def register(cls):
    TEMPLATES[cls.kind] = cls()
    return cls


class Template:
    kind = ""
    title = ""
    columns: list[str] = []
    queue_unknown = True  # שורה שלא זוהתה עוברת לתור של המזכירות (אחרת – שגיאה)
    check_duplicate_file = True
    can_commit = True  # False: תבנית לתצוגה מקדימה בלבד, בלי שמירה (החלטה 89)

    def key(self, row: dict):
        """מפתח לזיהוי שורה כפולה בקובץ. ברירת מחדל: ת"ז בלי אפסים מובילים (החלטה 87)."""
        return normalize_nid(row.get("ת\"ז"))

    def classify(self, db: Session, row: dict, ctx: dict):
        raise NotImplementedError

    def save(self, db: Session, items: list[dict], ctx: dict, user: User) -> int:
        raise NotImplementedError

    def resolve(self, db: Session, row: ImportRow, target_id: int, ctx: dict, user: User) -> None:
        bad("אי אפשר לשייך שורה מהסוג הזה")

    def sample(self, db: Session, ctx: dict) -> list[list]:
        return []


def cell(v) -> str:
    if v is None:
        return ""
    if isinstance(v, datetime):
        return v.date().isoformat()
    if isinstance(v, date):
        return v.isoformat()
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return str(v).strip()


def parse_xlsx(content: bytes) -> list[dict]:
    return [row for _, row in parse_xlsx_lines(content)]


def parse_xlsx_lines(content: bytes) -> list[tuple[int, dict]]:
    """(מספר השורה באקסל, השורה). שורות ריקות מדולגות, אבל המספור נשאר כמו בקובץ."""
    try:
        wb = load_workbook(io.BytesIO(content), read_only=True, data_only=True)
    except Exception:
        bad("הקובץ אינו קובץ אקסל תקין (xlsx)")
    ws = wb.worksheets[0]
    rows = list(ws.iter_rows(values_only=True))
    if not rows:
        return []
    header = [cell(h) for h in rows[0]]
    out = []
    for line, r in enumerate(rows[1:], start=2):
        vals = [cell(v) for v in r]
        if not any(vals):
            continue
        out.append((line, {header[i]: vals[i] if i < len(vals) else "" for i in range(len(header)) if header[i]}))
    return out


def normalize_nid(nid) -> str:
    """ת"ז בלי רווחים ובלי אפסים מובילים: 012345678 ו-12345678 הן אותה תלמידה."""
    return str(nid or "").strip().lstrip("0")


def student_by_nid(db: Session, nid: str) -> Student | None:
    """זיהוי תלמידה לפי ת"ז בלבד, לא לפי שם (אפיון טכנולוגי §9)."""
    nid = normalize_nid(nid)
    if not nid:
        return None
    for s in db.query(Student).filter(Student.national_id.in_([nid, nid.zfill(9)])).all():
        return s
    return None


def preview(db: Session, kind: str, content: bytes, filename: str, user: User, ctx: dict) -> dict:
    t = TEMPLATES.get(kind)
    if t is None:
        bad("סוג ייבוא לא מוכר")
    lines = parse_xlsx_lines(content)
    rows = [row for _, row in lines]
    missing = [c for c in t.columns if rows and c not in rows[0]]
    if missing:
        bad("חסרות עמודות בקובץ: " + ", ".join(missing))
    h = hashlib.sha256(content).hexdigest()
    already = None
    if t.check_duplicate_file:
        already = db.query(ImportJob).filter(ImportJob.file_hash == h, ImportJob.kind == kind,
                                             ImportJob.status == ImportStatus.saved).first()
    ok, unknown, dups, errors = [], [], [], []
    seen = set()
    for i, row in lines:
        k = t.key(row)
        if k and k in seen:
            dups.append({"line": i, "row": row, "reason": "שורה כפולה"})
            continue
        if k:
            seen.add(k)
        status, data = t.classify(db, row, ctx)
        item = {"line": i, "row": row}
        if status == "ok":
            item["data"] = data
            ok.append(item)
        elif status == "unknown":
            item["reason"] = data
            (unknown if t.queue_unknown else errors).append(item)
        else:
            item["reason"] = data
            errors.append(item)
    job = ImportJob(kind=kind, filename=filename, file_hash=h, user_id=user.id, context=ctx,
                    preview={"ok": ok, "unknown": unknown, "duplicates": dups, "errors": errors})
    db.add(job)
    db.commit()
    return {"import_id": job.id, "title": t.title, "can_commit": t.can_commit, "ok": ok, "unknown": unknown, "duplicates": dups,
            "errors": errors, "already_imported": already is not None,
            "already_imported_at": already.created_at.isoformat() if already else None}


def commit(db: Session, import_id: int, user: User) -> dict:
    job = db.get(ImportJob, import_id)
    if job is None or job.status != ImportStatus.preview:
        bad("הייבוא לא נמצא או כבר נשמר")
    t = TEMPLATES[job.kind]
    if not t.can_commit:
        bad("את הייבוא הזה אפשר רק לבדוק בתצוגה מקדימה. הוא לא נשמר")
    p = job.preview
    saved = t.save(db, [x["data"] for x in p["ok"]], job.context or {}, user)
    queued = 0
    for u in p["unknown"]:
        db.add(ImportRow(import_id=job.id, content=u["row"], reason=u["reason"]))
        queued += 1
    job.status = ImportStatus.saved
    job.counts = {"saved": saved, "queued": queued, "duplicates": len(p["duplicates"]), "errors": len(p["errors"])}
    if queued:
        for s in secretaries(db):
            notify(db, s, "import_queue", f"{queued} שורות ייבוא לטיפול ידני ({t.title})", link="/secretary/queue",
                   group_key=f"import-queue-{s.id}")
    db.commit()
    return {"import_id": job.id, **job.counts, "report": getattr(t, "last_report", None)}


def resolve_row(db: Session, row: ImportRow, target_id: int | None, user: User, reject: bool = False) -> None:
    if row.status != "pending":
        bad("השורה כבר טופלה")
    row.handled_by_id = user.id
    if reject:
        row.status = "rejected"
        return
    job = row.import_job
    TEMPLATES[job.kind].resolve(db, row, target_id, job.context or {}, user)
    row.status = "resolved"
    row.student_id = target_id if job.kind != "board" else None


@register
class StudentListTemplate(Template):
    """תבנית דוגמה (משימה 010): רשימת תלמידות לפי ת"ז. בודקת שכל ת"ז קיימת במערכת, ולא שומרת כלום."""
    kind = "students"
    title = "רשימת תלמידות לפי ת\"ז"
    columns = ["ת\"ז", "שם"]
    can_commit = False
    check_duplicate_file = False

    def classify(self, db: Session, row: dict, ctx: dict):
        if not normalize_nid(row.get("ת\"ז")):
            return "error", "חסרה ת\"ז"
        st = student_by_nid(db, row["ת\"ז"])
        if st is None:
            return "unknown", "ת\"ז לא קיימת במערכת"
        return "ok", {"student_id": st.id, "student": st.full_name}


def template_xlsx(headers: list[str], rows: list[list]) -> bytes:
    """תבנית או ייצוא לאקסל. עוטף את השירות המשותף services/excel.table_xlsx."""
    return table_xlsx(headers, rows)
