"""רכיב ייבוא אקסל אחד לכל המערכת (משימות 010, 011).

הגדרת תבנית חדשה: מחלקה עם
    kind, title, columns (כותרות צפויות), key(row) לזיהוי כפולות,
    classify(db, row, ctx) -> ("ok", data) | ("unknown", reason) | ("error", reason)
    save(db, items, ctx, user) -> שומרת את השורות התקינות
    resolve(db, row, student_id, ctx, user) -> שמירה אחרי שיוך ידני (לא חובה)
ורישום ב-TEMPLATES.
"""
from __future__ import annotations

import hashlib
import io
from datetime import date, datetime

from openpyxl import Workbook, load_workbook
from sqlalchemy.orm import Session

from ..models import ImportJob, ImportRow, ImportStatus, Student, User
from ..security import bad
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

    def key(self, row: dict):
        return row.get("ת\"ז")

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
    for r in rows[1:]:
        vals = [cell(v) for v in r]
        if not any(vals):
            continue
        out.append({header[i]: vals[i] if i < len(vals) else "" for i in range(len(header)) if header[i]})
    return out


def student_by_nid(db: Session, nid: str) -> Student | None:
    nid = (nid or "").strip().lstrip("0")
    if not nid:
        return None
    for s in db.query(Student).filter(Student.national_id.in_([nid, nid.zfill(9)])).all():
        return s
    return None


def preview(db: Session, kind: str, content: bytes, filename: str, user: User, ctx: dict) -> dict:
    t = TEMPLATES.get(kind)
    if t is None:
        bad("סוג ייבוא לא מוכר")
    rows = parse_xlsx(content)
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
    for i, row in enumerate(rows, start=2):
        k = t.key(row)
        if k in seen:
            dups.append({"line": i, "row": row, "reason": "שורה כפולה"})
            continue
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
    return {"import_id": job.id, "title": t.title, "ok": ok, "unknown": unknown, "duplicates": dups,
            "errors": errors, "already_imported": already is not None,
            "already_imported_at": already.created_at.isoformat() if already else None}


def commit(db: Session, import_id: int, user: User) -> dict:
    job = db.get(ImportJob, import_id)
    if job is None or job.status != ImportStatus.preview:
        bad("הייבוא לא נמצא או כבר נשמר")
    t = TEMPLATES[job.kind]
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


def template_xlsx(headers: list[str], rows: list[list]) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.sheet_view.rightToLeft = True
    ws.append(headers)
    for r in rows:
        ws.append(r)
    for col in ws.columns:
        ws.column_dimensions[col[0].column_letter].width = 18
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
