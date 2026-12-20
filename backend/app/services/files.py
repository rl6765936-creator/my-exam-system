"""העלאה והורדה של קבצים (משימה 009, אפיון טכנולוגי §8.3).

מתאם אחסון אחד (`Storage`) עם put / get / get_signed_url. כרגע יש מימוש מקומי (תיקייה על הדיסק),
ואחסון ענן (💬 R2) יתווסף כמימוש נוסף של אותו ממשק בלי לגעת בשאר הקוד.
הורדה רק דרך קישור חתום לזמן קצר, שנוצר אחרי בדיקת הרשאה (`security.can_download_file`).
"""
import hashlib
import hmac
import io
import os
import re
import time
import uuid
import zipfile
from typing import Protocol
from urllib.parse import quote

from fastapi import HTTPException, UploadFile
from sqlalchemy import event
from sqlalchemy.orm import Session, SessionTransaction

from ..config import settings
from ..models import StoredFile, User

# סוג הקובץ נקבע לפי הסיומת ונבדק מול תחילת התוכן. הסוג שהדפדפן שולח לא נשמר.
MIME = {
    ".pdf": "application/pdf",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".gif": "image/gif", ".webp": "image/webp",
    ".csv": "text/csv",  # רק לייבוא לוח המבחנים (E8, החלטה 555); לא ב-upload_extensions
}
KEY_RE = re.compile(r"^[0-9a-f]{32}\.[a-z]{2,5}$")
SIGNED_PATH = "/api/files/signed/"


def _zip_has(data: bytes, member: str) -> bool:
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            return member in z.namelist()
    except zipfile.BadZipFile:
        return False


def content_matches(ext: str, data: bytes) -> bool:
    """התוכן באמת מהסוג שהסיומת מצהירה עליו (חתימת הקובץ)."""
    if ext == ".pdf":
        return data.startswith(b"%PDF-")
    if ext == ".docx":
        return data.startswith(b"PK") and _zip_has(data, "word/document.xml")
    if ext == ".xlsx":
        return data.startswith(b"PK") and _zip_has(data, "xl/workbook.xml")
    if ext == ".png":
        return data.startswith(b"\x89PNG\r\n\x1a\n")
    if ext in (".jpg", ".jpeg"):
        return data.startswith(b"\xff\xd8\xff")
    if ext == ".gif":
        return data[:6] in (b"GIF87a", b"GIF89a")
    if ext == ".webp":
        return data[:4] == b"RIFF" and data[8:12] == b"WEBP"
    if ext == ".csv":  # טקסט: בלי בתים אפסיים, ומתפענח כ-UTF-8 או כ-Windows-1255 (E8)
        return b"\x00" not in data[:4096] and decode_text(data) is not None
    return False


def decode_text(data: bytes) -> str | None:
    """פענוח קובץ טקסט (CSV): UTF-8 (עם BOM או בלי), ואחרת Windows-1255 של Excel בעברית."""
    for enc in ("utf-8-sig", "cp1255"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    return None


class Storage(Protocol):
    def put(self, data: bytes, ext: str) -> str: ...
    def get(self, key: str) -> bytes: ...
    def get_signed_url(self, key: str, expires_in: int) -> str: ...
    def delete(self, key: str) -> None: ...


def _sign(key: str, exp: int) -> str:
    msg = f"file:{key}:{exp}".encode()
    return hmac.new(settings.jwt_secret.encode(), msg, hashlib.sha256).hexdigest()


def verify_signature(key: str, exp: int, sig: str) -> bool:
    """הקישור לא פג תוקף והחתימה שלו נכונה."""
    return exp >= int(time.time()) and hmac.compare_digest(_sign(key, exp), sig)


class LocalStorage:
    """קבצים בתיקייה על הדיסק. הקישור החתום מוביל לנקודת קצה בשרת שבודקת את החתימה."""

    def __init__(self, root: str):
        self.root = root
        os.makedirs(root, exist_ok=True)

    def put(self, data: bytes, ext: str) -> str:
        key = uuid.uuid4().hex + ext
        with open(os.path.join(self.root, key), "wb") as f:
            f.write(data)
        return key

    def get(self, key: str) -> bytes:
        with open(os.path.join(self.root, key), "rb") as f:
            return f.read()

    def get_signed_url(self, key: str, expires_in: int) -> str:
        exp = int(time.time()) + expires_in
        return f"{SIGNED_PATH}{quote(key)}?exp={exp}&sig={_sign(key, exp)}"

    def delete(self, key: str) -> None:
        try:
            os.remove(os.path.join(self.root, key))
        except FileNotFoundError:
            pass


def storage() -> Storage:
    if settings.storage_backend != "local":
        raise RuntimeError(f"STORAGE_BACKEND לא נתמך: {settings.storage_backend}")
    return LocalStorage(settings.upload_dir)


def _reject(status: int, code: str, message: str):
    raise HTTPException(status, {"code": code, "message_he": message, "details": None})


def type_label() -> str:
    return "PDF, Word (DOCX), Excel (XLSX) או תמונה"


async def read_checked_upload(file: UploadFile, extensions: tuple | None = None, label: str | None = None) -> tuple[str, bytes]:
    """בדיקת סוג, גודל ותוכן של קובץ שהועלה, בלי לשמור אותו. מחזירה (סיומת, תוכן).
    משמשת את save_upload ואת ייבוא האקסל (משימה 010, החלטה 89)."""
    allowed = extensions or settings.upload_extensions
    label = label or type_label()
    ext = os.path.splitext(file.filename or "")[1].lower()
    if ext not in allowed or ext not in MIME:
        _reject(415, "unsupported_file_type", f"סוג הקובץ לא נתמך. אפשר להעלות {label}")
    limit = settings.max_upload_mb * 1024 * 1024
    data = await file.read(limit + 1)
    if len(data) > limit:
        _reject(413, "file_too_large", f"הקובץ גדול מ-{settings.max_upload_mb}MB")
    if not data:
        _reject(400, "empty_file", "הקובץ ריק")
    if not content_matches(ext, data):
        _reject(415, "unsupported_file_type", f"תוכן הקובץ לא תואם לסיומת {ext}. אפשר להעלות {label}")
    return ext, data


async def save_upload(db: Session, file: UploadFile, user: User, extensions: tuple | None = None,
                      label: str | None = None) -> StoredFile:
    """בדיקת סוג וגודל, שמירה באחסון ורישום ישות הקובץ (שם, סוג, גודל, מי העלתה, מתי).
    extensions – לצמצם את הסוגים המותרים לישות מסוימת (למשל טופס השלמה)."""
    ext, data = await read_checked_upload(file, extensions, label)
    return store_bytes(db, data, ext, file.filename or "file", user)


def store_bytes(db: Session, data: bytes, ext: str, filename: str, user: User) -> StoredFile:
    """שמירת תוכן שכבר נבדק (read_checked_upload) באחסון, ורישום ישות הקובץ. משמש גם את הייבוא (011)."""
    key = storage().put(data, ext)
    db.info.setdefault(UNCOMMITTED, []).append(key)  # יימחק מהאחסון אם הטרנזקציה לא תגיע ל-commit
    f = StoredFile(name=os.path.basename(filename)[:300], mime=MIME[ext],
                   size=len(data), path=key, uploaded_by_id=user.id)
    db.add(f)
    db.flush()
    return f


# קבצים שנשמרו באחסון בטרנזקציה שעוד לא הגיעה ל-commit (FIX61, החלטה 1311). השורה ב-files מתבטלת עם ה-rollback,
# ולכן גם הקובץ עצמו נמחק מהאחסון – כדי שלא יישארו קבצים יתומים (החלטה 87): בקשה שנדחתה אחרי השמירה (400),
# ייבוא שנכשל, או commit שנכשל. הבדיקה רצה כשהטרנזקציה הראשית מסתיימת: ב-rollback וגם ב-close בלי commit.
UNCOMMITTED = "uncommitted_file_keys"


@event.listens_for(Session, "after_commit")
def _keep_committed_files(session: Session) -> None:
    session.info.pop(UNCOMMITTED, None)


@event.listens_for(Session, "after_transaction_end")
def _discard_uncommitted_files(session: Session, transaction: SessionTransaction) -> None:
    if transaction.parent is not None:  # savepoint או טרנזקציה פנימית: מחכים לטרנזקציה הראשית
        return
    keys = session.info.pop(UNCOMMITTED, None)
    for key in keys or ():
        try:
            storage().delete(key)
        except OSError:
            pass


def read_file(f: StoredFile) -> bytes:
    return storage().get(f.path)


def signed_url(f: StoredFile) -> tuple[str, int]:
    """קישור חתום לזמן קצר. לקרוא רק אחרי בדיקת הרשאה."""
    return storage().get_signed_url(f.path, settings.signed_url_seconds), settings.signed_url_seconds
