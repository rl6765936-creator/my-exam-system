"""העלאת קבצים (משימה 009). שמירה מקומית מאחורי ממשק שאפשר להחליף לאחסון ענן."""
import os
import uuid

from fastapi import UploadFile
from sqlalchemy.orm import Session

from ..config import settings
from ..models import StoredFile, User
from ..security import bad

ALLOWED = {
    "application/pdf": ".pdf", "application/msword": ".doc",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": ".docx",
    "image/png": ".png", "image/jpeg": ".jpg", "image/gif": ".gif",
}
ALLOWED_EXT = {".pdf", ".doc", ".docx", ".png", ".jpg", ".jpeg", ".gif"}


class LocalStorage:
    def __init__(self, root: str):
        self.root = root
        os.makedirs(root, exist_ok=True)

    def put(self, data: bytes, ext: str) -> str:
        name = uuid.uuid4().hex + ext
        with open(os.path.join(self.root, name), "wb") as f:
            f.write(data)
        return name

    def get(self, path: str) -> bytes:
        with open(os.path.join(self.root, path), "rb") as f:
            return f.read()


def storage() -> LocalStorage:
    return LocalStorage(settings.upload_dir)


async def save_upload(db: Session, file: UploadFile, user: User) -> StoredFile:
    data = await file.read()
    ext = os.path.splitext(file.filename or "")[1].lower()
    if (file.content_type not in ALLOWED) and ext not in ALLOWED_EXT:
        bad("סוג קובץ לא נתמך (PDF, Word או תמונה)")
    if len(data) > settings.max_upload_mb * 1024 * 1024:
        bad(f"הקובץ גדול מ-{settings.max_upload_mb}MB")
    path = storage().put(data, ext or ALLOWED.get(file.content_type, ""))
    f = StoredFile(name=file.filename or "file", mime=file.content_type or "application/octet-stream",
                   size=len(data), path=path, uploaded_by_id=user.id)
    db.add(f)
    db.flush()
    return f


def read_file(f: StoredFile) -> bytes:
    return storage().get(f.path)
