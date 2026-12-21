"""רכיב ייבוא אקסל אחד לכל המערכת (משימות 010, 011). איך מגדירים תבנית חדשה: CLAUDE.md, "ייבוא אקסל".

תבנית = מחלקה שיורשת מ-Template ונרשמת ב-@register:
    kind, title, columns (כותרות צפויות), key(row) לזיהוי כפולות (ברירת מחדל: ת"ז מנורמלת),
    classify(db, row, ctx) -> ("ok", data) | ("unknown", reason) | ("duplicate", reason) | ("error", reason)
        ("duplicate": השורה כבר נשמרה בייבוא קודם, למשל אותו תוכן בקובץ אחר – משימה 052)
    ctx: ההקשר שנשלח מהלקוח, ועוד שני מפתחות שהשרת קובע (job_ctx): import_id ו-uploader_id.
        data["warning"] (לא חובה): שורה תקינה שמוצגת בתצוגה המקדימה בקבוצת "אזהרות" (למשל "נדחה באישור"
        בנוכחות, ממצא F3). save מקבלת גם אותה ומחליטה מה לעשות בה.
    save מקבלת לכל שורה גם "_row_id" (המזהה ב-import_rows), כדי לקשר את הנתון העסקי לשורה שממנה נקלט.
    save(db, items, ctx, user) -> שומרת את השורות התקינות (can_commit = False לתבנית לתצוגה בלבד)
    resolve(db, row, target_id, ctx, user) -> שיוך ידני מהתור. ברירת המחדל: מחליפה את הת"ז בשורה בת"ז
        של התלמידה שנבחרה, מסווגת מחדש ושומרת דרך save.

התהליך (אפיון טכנולוגי §9):
    1. create: הקובץ נשמר (files), מחושב file_hash ונרשמת ישות ייבוא (imports).
       קובץ גדול (import_background_kb) מפוענח ברקע: משימת imports.process (tasks.py).
    2-5. parse_rows: כל שורה נרשמת ב-import_rows עם raw, parsed ו-status (valid / unmatched / duplicate / error).
       שום נתון עסקי לא נכתב.
    6. commit: רק השורות התקינות נשמרות, בטרנזקציה אחת (בלי commit בפנים: הקוראת עושה commit).
       קובץ זהה שכבר נקלט – 409. שורות "unmatched" עוברות לתור המזכירות, והמזכירות מקבלות התראה.
    7. resolve_row: המזכירה משייכת שורה מהתור לתלמידה (והשורה נשמרת) או דוחה אותה.
"""
from __future__ import annotations

import hashlib
import io
import logging
import os
import re
from datetime import date, datetime
from typing import Any

from fastapi import HTTPException
from openpyxl import load_workbook
from sqlalchemy import text
from sqlalchemy.orm import Query, Session

from ..clock import now
from ..config import settings
from ..models import ImportJob, ImportRow, ImportStatus, Student, User
from ..security import bad
from . import files
from .excel import table_xlsx
from .history import record
from .notify import notify, secretaries
from .util import plural_he

log = logging.getLogger(__name__)

TEMPLATES: dict[str, "Template"] = {}

# סטטוס שורה (אפיון טכנולוגי §4.7)
VALID, UNMATCHED, DUPLICATE, ERROR = "valid", "unmatched", "duplicate", "error"
ALREADY_COMMITTED = "הקובץ כבר נקלט"


def register(cls):
    TEMPLATES[cls.kind] = cls()
    return cls


class Template:
    kind = ""
    title = ""
    columns: list[str] = []
    optional_columns: list[str] = []  # עמודות רשות: נכנסות לתבנית להורדה, ואין שגיאה כשהן חסרות (U15)
    queue_unknown = True  # שורה שלא זוהתה עוברת לתור של המזכירות (אחרת – שגיאה)
    check_duplicate_file = True
    can_commit = True  # False: תבנית לתצוגה מקדימה בלבד, בלי שמירה (החלטה 90)
    stored_columns: list[str] | None = None  # אם הוגדר: רק העמודות האלה נשמרות (בקובץ ובשורות)
    extensions: tuple[str, ...] = (".xlsx",)  # סוגי הקובץ שהתבנית מקבלת (לוח המבחנים: גם .csv, החלטה 555)

    def missing_columns(self, header: set[str]) -> list[str]:
        """העמודות שחסרות בכותרת הקובץ (עמודה חסרה = 400). ברירת מחדל: כל columns. תבנית עם עמודות חלופיות
        (למשל "שם מלא" במקום "שם פרטי" ו"שם משפחה", U12) דורסת."""
        return [c for c in self.columns if c not in header]

    def key(self, row: dict):
        """מפתח לזיהוי שורה כפולה בקובץ. ברירת מחדל: ת"ז בלי אפסים מובילים (החלטה 88)."""
        return normalize_nid(row.get("ת\"ז"))

    def classify(self, db: Session, row: dict, ctx: dict):
        raise NotImplementedError

    def save(self, db: Session, items: list[dict], ctx: dict, user: User) -> int:
        raise NotImplementedError

    def resolve(self, db: Session, row: ImportRow, target_id: int, ctx: dict, user: User) -> dict:
        """שיוך ידני של שורה מהתור לתלמידה (החלטה 132): אותו סיווג ואותה שמירה כמו בייבוא עצמו."""
        st = db.get(Student, target_id)
        if st is None:
            bad("התלמידה לא נמצאה")
        assert st is not None
        data_row = {**row.raw, "ת\"ז": st.national_id}
        if self.key(data_row) in _taken_keys(db, self, row):
            bad("לתלמידה הזו כבר יש שורה בקובץ הזה")
        status, data = self.classify(db, data_row, ctx)
        if status != "ok":
            bad(f"אי אפשר לשייך את השורה: {data}")
        if data.get("warning"):
            # FIX64: שורה עם אזהרה לא נשמרת (למשל "נדחה באישור" בנוכחות). בשיוך ידני – 400, והשורה נשארת בתור
            bad(data["warning"])
        self.save(db, [{**data, "_row_id": row.id}], ctx, user)
        return data

    def sample(self, db: Session, ctx: dict) -> list[list]:
        return []

    def template_columns(self) -> list[str]:
        """הכותרות בתבנית להורדה: החובה ואז הרשות. תבנית יכולה לקבוע סדר אחר (U15)."""
        return list(self.columns) + list(self.optional_columns)

    def commit_report(self, db: Session, job: ImportJob) -> Any:
        """דוח שמוחזר בתשובת השמירה (לוח המבחנים: דוח ההתנגשויות, E8). ברירת מחדל: אין."""
        return None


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


def _xlsx_rows(content: bytes) -> list[tuple]:
    """שורות הגיליון הראשון. read_only קורא את הגיליון רק ב-iter_rows, ולכן גם הקריאה בתוך ה-try:
    גיליון פגום (XML קטוע) הוא קובץ לא תקין (400), לא שגיאת שרת."""
    try:
        wb = load_workbook(io.BytesIO(content), read_only=True, data_only=True)
        return list(wb.worksheets[0].iter_rows(values_only=True))
    except Exception:
        bad("הקובץ אינו קובץ אקסל תקין (xlsx)")
        raise  # לא מגיעים לכאן: bad זורקת


def parse_xlsx_lines(content: bytes) -> list[tuple[int, dict]]:
    """(מספר השורה באקסל, השורה). שורות ריקות מדולגות, אבל המספור נשאר כמו בקובץ."""
    rows = _xlsx_rows(content)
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


def parse_csv_lines(content: bytes) -> list[tuple[int, dict]]:
    """כמו parse_xlsx_lines, לקובץ CSV (ייצוא של Google Sheets, E8). שורה ראשונה = כותרות."""
    import csv

    text_ = files.decode_text(content)
    if text_ is None:
        bad("הקובץ אינו קובץ CSV תקין")
    assert text_ is not None
    try:
        dialect = csv.Sniffer().sniff(text_[:4096], delimiters=",;	")
    except csv.Error:
        dialect = csv.excel  # type: ignore[assignment]
    rows = list(csv.reader(io.StringIO(text_), dialect))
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


def read_lines(content: bytes, filename: str | None = None) -> list[tuple[int, dict]]:
    """פענוח לפי סוג הקובץ: .csv – CSV, כל השאר – xlsx."""
    if os.path.splitext(filename or "")[1].lower() == ".csv":
        return parse_csv_lines(content)
    return parse_xlsx_lines(content)


def normalize_nid(nid) -> str:
    """ת"ז – רק הספרות, בלי אפסים מובילים: 012345678 ו-12345678 הן אותה תלמידה. תווים שאינם ספרות (רווחים,
    מקפים, תווי כיווניות בלתי נראים מהעתקה מ-Word או Excel) מוסרים, כמו nidKey בלקוח (FIX64)."""
    return re.sub(r"\D", "", str(nid or "")).lstrip("0")


def student_by_nid(db: Session, nid: str) -> Student | None:
    """זיהוי תלמידה לפי ת"ז בלבד, לא לפי שם (אפיון טכנולוגי §9)."""
    nid = normalize_nid(nid)
    if not nid:
        return None
    for s in db.query(Student).filter(Student.national_id.in_([nid, nid.zfill(9)])).all():
        return s
    return None


SERVER_CTX_KEYS = ("import_id", "uploader_id")


def job_ctx(job: ImportJob) -> dict:
    """ההקשר שתבנית מקבלת: מה שהלקוח שלח, ועוד מזהה הייבוא ומי שהעלתה – תמיד מהשרת, לא מהלקוח."""
    return {**(job.context or {}), "import_id": job.id, "uploader_id": job.user_id}


def template(kind: str) -> Template:
    t = TEMPLATES.get(kind)
    if t is None:
        bad("סוג ייבוא לא מוכר")
    assert t is not None
    return t


# ---------------- 1. העלאה ----------------

def _lines(t: Template, content: bytes, filename: str | None = None) -> list[tuple[int, dict]]:
    """פענוח ובדיקת עמודות. קובץ לא תקין או עמודה חסרה – 400."""
    lines = read_lines(content, filename)
    missing = t.missing_columns(set(lines[0][1])) if lines else []
    if missing:
        bad("חסרות עמודות בקובץ: " + ", ".join(missing))
    return lines


def keep_columns(content: bytes, allowed: list[str]) -> bytes:
    """עותק של הקובץ (הגיליון הראשון) רק עם העמודות המותרות. מספרי השורות לא משתנים."""
    try:
        wb = load_workbook(io.BytesIO(content), read_only=True, data_only=True)
        rows = list(wb.worksheets[0].iter_rows(values_only=True))
    except Exception:
        bad("הקובץ אינו קובץ אקסל תקין (xlsx)")
    if not rows:
        return content
    keep = [i for i, h in enumerate(rows[0]) if cell(h) in allowed]
    if len(keep) == len([h for h in rows[0] if h is not None]) and len(wb.worksheets) == 1:
        return content
    from openpyxl import Workbook
    out = Workbook()
    for n, r in enumerate(rows, start=1):
        for c, i in enumerate(keep, start=1):
            out.worksheets[0].cell(row=n, column=c, value=r[i] if i < len(r) else None)
    buf = io.BytesIO()
    out.save(buf)
    return buf.getvalue()


def create(db: Session, kind: str, content: bytes, filename: str, user: User, ctx: dict) -> ImportJob:
    """שמירת הקובץ ורישום ישות הייבוא. קובץ קטן מפוענח מיד; קובץ גדול נכנס לתור imports.process.
    בלי commit: הקוראת עושה commit (ורק אז המשימה נכנסת לתור)."""
    from . import jobs

    t = template(kind)
    ctx = {k: v for k, v in (ctx or {}).items() if k not in SERVER_CTX_KEYS}  # הלקוח לא קובע אותם
    file_hash = hashlib.sha256(content).hexdigest()  # של הקובץ כמו שהועלה, לזיהוי קובץ כפול
    if t.stored_columns is not None:
        content = keep_columns(content, t.stored_columns)
    background = len(content) > settings.import_background_kb * 1024
    lines = None if background else _lines(t, content, filename)  # קובץ שגוי נדחה לפני שנשמר משהו
    ext = os.path.splitext(filename)[1].lower() or ".xlsx"
    f = files.store_bytes(db, content, ext, filename, user)
    job = ImportJob(kind=kind, filename=os.path.basename(filename)[:300], file_id=f.id,
                    file_hash=file_hash, user_id=user.id, context=ctx)
    db.add(job)
    db.flush()
    if lines is None:
        jobs.enqueue(db, "imports.process", import_id=job.id)
    else:
        parse_rows(db, job, lines)
    return job


def process(db: Session, import_id: int) -> dict:
    """משימת הרקע imports.process: פענוח קובץ גדול. שגיאה בקובץ נרשמת בייבוא (error), לא מפילה את המשימה."""
    job = db.get(ImportJob, import_id)
    if job is None or job.status != ImportStatus.preview or job.counts is not None:
        return {"skipped": True}  # אידמפוטנטית: כבר פוענח, בוטל או נמחק
    try:
        assert job.file is not None
        with db.begin_nested():  # כישלון באמצע הפענוח לא משאיר שורות חלקיות
            parse_rows(db, job, _lines(template(job.kind), files.read_file(job.file), job.filename))
    except HTTPException as e:
        return _failed(db, job, str(e.detail))
    except Exception:
        # רשת ביטחון: שגיאה לא צפויה לא משאירה את הייבוא "בפענוח" לתמיד (החלטה 990)
        log.exception("פענוח ייבוא %s נכשל", job.id)
        return _failed(db, job, "שגיאה לא צפויה בפענוח הקובץ. אפשר לנסות להעלות אותו שוב")
    notify(db, job.user, "import_ready", f"התצוגה המקדימה של {job.filename} מוכנה", link=_link(job),
           ref_type="import", ref_id=job.id)
    return {"counts": job.counts}


def abandon(db: Session, import_id: int | None) -> None:
    """משימת הפענוח ננטשה (התהליך נעצר באמצע פעמיים, jobs.recover_stale): ביטול כמו בשגיאה לא צפויה (החלטות 990, 1360)."""
    job = db.get(ImportJob, import_id) if import_id else None
    if job is None or job.status != ImportStatus.preview or job.counts is not None:
        return
    _failed(db, job, "הפענוח של הקובץ נעצר באמצע. אפשר לנסות להעלות אותו שוב")


def _failed(db: Session, job: ImportJob, error: str) -> dict:
    job.counts = None
    job.status = ImportStatus.cancelled
    job.error = error[:500]
    notify(db, job.user, "import_ready", f"הייבוא של {job.filename} נכשל", body=job.error, link=_link(job),
           ref_type="import", ref_id=job.id)
    return {"error": job.error}


def _link(job: ImportJob) -> str:
    """איפה ממשיכים ייבוא שפוענח ברקע: במסך שממנו הועלה."""
    ctx = job.context or {}
    if ctx.get("event_id"):
        return f"/events/{ctx['event_id']}?tab=attendance"
    if ctx.get("slot_id"):
        return f"/slots/{ctx['slot_id']}"
    if job.kind == "staff":
        return f"/admin/staff-import?import_id={job.id}"  # ייבוא צוות (U14): רק תפקיד-על
    if job.kind in ("quiz", "viewing"):
        # מסך הבחנים פתוח גם למרכזת, ומסך הייבואים רק למזכירה (FIX60, החלטה 1300)
        return f"/quiz-records?import_id={job.id}"
    return "/secretary/imports"


# ---------------- 2-5. פענוח, זיהוי וסיווג ----------------

def parse_rows(db: Session, job: ImportJob, lines: list[tuple[int, dict]]) -> None:
    """כל שורה בקובץ נרשמת ב-import_rows עם הסיווג שלה. לא נכתב שום נתון עסקי."""
    t = template(job.kind)
    ctx = job_ctx(job)
    seen = set()
    counts = {"total": len(lines), VALID: 0, UNMATCHED: 0, DUPLICATE: 0, ERROR: 0}
    for line, raw in lines:
        row = ImportRow(import_id=job.id, row_no=line, raw=raw)
        k = t.key(raw)
        if k and k in seen:
            row.status, row.error = DUPLICATE, "שורה כפולה"
        else:
            if k:
                seen.add(k)
            status, data = t.classify(db, raw, ctx)
            if status == "ok":
                row.status, row.parsed = VALID, data
                row.student_id = data.get("student_id") if isinstance(data, dict) else None
            elif status == "unknown" and t.queue_unknown:
                row.status, row.error = UNMATCHED, data
            elif status == "duplicate":
                row.status, row.error = DUPLICATE, data
            else:
                row.status, row.error = ERROR, data
        counts[row.status] += 1
        db.add(row)
    job.counts = counts
    db.flush()


def already_committed(db: Session, job: ImportJob) -> ImportJob | None:
    """ייבוא קודם, שנשמר, של אותו קובץ בדיוק (file_hash), מאותו סוג ולאותו הקשר (context). אותו קובץ למבחן
    אחר (נוכחות: context.event_id שונה) אינו כפילות (החלטה 206)."""
    if not template(job.kind).check_duplicate_file:
        return None
    same = (db.query(ImportJob)
            .filter(ImportJob.file_hash == job.file_hash, ImportJob.kind == job.kind, ImportJob.id != job.id,
                    ImportJob.status == ImportStatus.committed)
            .order_by(ImportJob.id).all())
    return next((j for j in same if (j.context or {}) == (job.context or {})), None)


def view(db: Session, job: ImportJob) -> dict:
    """התצוגה המקדימה: ארבע הקבוצות, המונים והאזהרה על קובץ שכבר נקלט."""
    t = template(job.kind)
    groups: dict[str, list[dict[str, Any]]] = {VALID: [], UNMATCHED: [], DUPLICATE: [], ERROR: []}
    warnings: list[dict[str, Any]] = []
    for r in db.query(ImportRow).filter(ImportRow.import_id == job.id).order_by(ImportRow.row_no, ImportRow.id):
        item: dict[str, Any] = {"id": r.id, "line": r.row_no, "row": r.raw}
        if r.status == VALID:
            item["data"] = r.parsed
            if isinstance(r.parsed, dict) and r.parsed.get("warning"):
                warnings.append({**item, "reason": r.parsed["warning"]})
                continue
        else:
            item["reason"] = r.error
        groups[r.status].append(item)
    prev = already_committed(db, job)
    processing = job.status == ImportStatus.preview and job.counts is None
    return {"import_id": job.id, "kind": job.kind, "title": t.title, "filename": job.filename,
            "status": job.status.value, "processing": processing, "error": job.error, "counts": job.counts,
            "can_commit": t.can_commit and prev is None and job.status == ImportStatus.preview and not processing,
            "ok": groups[VALID], "unknown": groups[UNMATCHED], "duplicates": groups[DUPLICATE],
            "errors": groups[ERROR], "warnings": warnings, "already_imported": prev is not None,
            "already_imported_at": prev.committed_at.isoformat() if prev and prev.committed_at else None}


# ---------------- 6. שמירה ----------------

def commit(db: Session, import_id: int, user: User) -> dict:
    """שמירת השורות התקינות והעברת "לא זוהו" לתור. בלי commit: הכול בטרנזקציה אחת של הקוראת."""
    job = db.get(ImportJob, import_id, with_for_update=True)
    if job is None or job.status != ImportStatus.preview:
        bad("הייבוא לא נמצא או כבר נשמר")
    assert job is not None
    if job.counts is None:
        bad("הקובץ עוד בפענוח. אפשר לשמור כשהתצוגה המקדימה מוכנה")
    t = template(job.kind)
    if not t.can_commit:
        bad("את הייבוא הזה אפשר רק לבדוק בתצוגה מקדימה. הוא לא נשמר")
    # נעילה לפי ה-hash: שתי שמירות במקביל של אותו קובץ לא יעברו שתיהן
    db.execute(text("SELECT pg_advisory_xact_lock(hashtext(:h))"), {"h": f"import:{job.kind}:{job.file_hash}"})
    if already_committed(db, job) is not None:
        raise HTTPException(409, {"code": "import_already_committed", "message_he": ALREADY_COMMITTED, "details": None})
    rows = db.query(ImportRow).filter(ImportRow.import_id == job.id).order_by(ImportRow.row_no).all()
    saved = t.save(db, [{**r.parsed, "_row_id": r.id} for r in rows if r.status == VALID and r.parsed is not None],
                   job_ctx(job), user)
    queued = sum(1 for r in rows if r.status == UNMATCHED)
    job.status = ImportStatus.committed
    job.committed_at = now()
    job.counts = {**(job.counts or {}), "saved": saved, "queued": queued}
    record(db, "import", job.id, "שמירת ייבוא", actor=user, new=job.counts)
    db.flush()
    if queued:
        _notify_queue(db, job, queued, t)
    return {"import_id": job.id, "saved": saved, "queued": queued, "duplicates": job.counts[DUPLICATE],
            "errors": job.counts[ERROR], "report": t.commit_report(db, job)}


def cancel(db: Session, job: ImportJob) -> None:
    if job.status != ImportStatus.preview:
        bad("הייבוא לא נמצא או כבר נשמר")
    job.status = ImportStatus.cancelled


def _notify_queue(db: Session, job: ImportJob, queued: int, t: Template) -> None:
    """התראה למזכירות על שורות חדשות בתור (אפיון עסקי §11). התראה אחת ליום שמתעדכנת (group_key)."""
    total = queue_query(db).count()
    for s in secretaries(db):
        notify(db, s, "import_queue", ("שורת ייבוא אחת ממתינה לטיפול ידני" if total == 1 else f"{total} שורות ייבוא ממתינות לטיפול ידני"),
               body=f"{plural_he(queued, 'שורה אחת', 'שורות')} מהקובץ {job.filename} ({t.title})", link="/secretary/queue",
               group_key="import-queue", ref_type="import", ref_id=job.id)


# ---------------- 7. תור לטיפול ידני ----------------

def queue_query(db: Session) -> Query:
    """השורות שמחכות למזכירות: "לא זוהו", בייבוא שנשמר, ועוד לא טופלו."""
    return (db.query(ImportRow).join(ImportJob, ImportJob.id == ImportRow.import_id)
            .filter(ImportJob.status == ImportStatus.committed, ImportRow.status == UNMATCHED,
                    ImportRow.resolution.is_(None)))


def _taken_keys(db: Session, t: Template, row: ImportRow) -> set:
    """מפתחות השורות שכבר נכנסו מאותו קובץ (תקינות ומשויכות), כדי ששיוך ידני לא ייצור כפילות."""
    keys = set()
    for r in db.query(ImportRow).filter(ImportRow.import_id == row.import_id, ImportRow.id != row.id):
        if r.status == VALID:
            keys.add(t.key(r.raw))
        elif r.resolution == "assigned" and r.student_id:
            st = db.get(Student, r.student_id)
            keys.add(t.key({**r.raw, "ת\"ז": st.national_id if st else ""}))
    return keys


def resolve_row(db: Session, row: ImportRow, target_id: int | None, user: User, reject: bool = False) -> None:
    """שיוך ידני (השורה נשמרת דרך התבנית) או דחייה. בלי commit."""
    if row.resolution is not None:
        bad("השורה כבר טופלה")
    if row.status != UNMATCHED or row.import_job.status != ImportStatus.committed:
        bad("השורה לא נמצאת בתור לטיפול")
    job = row.import_job
    if reject:
        row.resolution = "rejected"
        action = "דחיית שורה"
    else:
        if not target_id:
            bad("יש לבחור למי לשייך את השורה")
        assert target_id is not None
        row.parsed = TEMPLATES[job.kind].resolve(db, row, target_id, job_ctx(job), user)
        row.resolution = "assigned"
        row.student_id = target_id if job.kind != "board" else None
        action = "שיוך ידני של שורה"
    row.resolved_by_id = user.id
    row.resolved_at = now()
    record(db, "import", job.id, action, actor=user,
           new={"row_no": row.row_no, "target_id": None if reject else target_id})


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


# תבניות בקבצים נפרדים שנרשמות עם הרכיב עצמו (גם ב-Worker), בסוף הקובץ כי הן מייבאות ממנו
from . import student_import as _student_import  # noqa: E402,F401  (U12: קליטת תלמידות)
