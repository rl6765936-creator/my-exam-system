"""גיבוי ושחזור של מסד PostgreSQL (אפיון טכנולוגי §12: גיבוי יומי, שמירה ל-30 יום, בדיקת שחזור ברבעון).

שימוש (מתוך backend/):
    python -m app.infra.backup dump    --url "$DATABASE_URL" --out backups/
    python -m app.infra.backup restore --url "$TARGET_DATABASE_URL" --file backups/exam-....dump
    python -m app.infra.backup verify  --url "$TARGET_DATABASE_URL"

הגיבוי עצמו בפורמט custom של pg_dump. ההצפנה (gpg) וההעלאה נעשות ב-GitHub Actions, ראו docs/operations.md.
המודול לא מייבא את הגדרות השרת, כדי שאפשר יהיה להריץ אותו מול כל מסד.
"""
from __future__ import annotations

import argparse
import datetime as dt
import os
import shutil
import subprocess
import sys
from pathlib import Path

# טבלאות שחייבות להיות במסד משוחזר תקין
REQUIRED_TABLES = ("alembic_version", "users", "students", "events", "audit_log")
BACKEND_DIR = Path(__file__).resolve().parents[2]


class BackupError(RuntimeError):
    pass


def libpq_url(url: str) -> str:
    """pg_dump ו-psql מבינים postgresql://, בלי '+psycopg' של SQLAlchemy."""
    if url.startswith("postgres://"):
        url = "postgresql://" + url[len("postgres://"):]
    return url.replace("postgresql+psycopg://", "postgresql://", 1)


def backup_filename(now: dt.datetime, label: str = "exam") -> str:
    """שם קובץ שממוין לפי זמן (UTC): exam-20261216T000000Z.dump"""
    return f"{label}-{now.astimezone(dt.timezone.utc):%Y%m%dT%H%M%SZ}.dump"


def _need(tool: str) -> str:
    path = shutil.which(tool)
    if not path:
        raise BackupError(f"הכלי {tool} לא מותקן (postgresql-client)")
    return path


def _run(cmd: list[str]) -> subprocess.CompletedProcess:
    res = subprocess.run(cmd, capture_output=True, text=True)
    if res.returncode != 0:
        raise BackupError(f"{Path(cmd[0]).name} נכשל: {res.stderr.strip()}")
    return res


def dump(url: str, out_dir: str | Path, now: dt.datetime | None = None, label: str = "exam") -> Path:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    target = out / backup_filename(now or dt.datetime.now(dt.timezone.utc), label)
    _run([_need("pg_dump"), "--format=custom", "--no-owner", "--no-acl", f"--file={target}", f"--dbname={libpq_url(url)}"])
    if target.stat().st_size == 0:
        raise BackupError("קובץ הגיבוי ריק")
    return target


def restore(url: str, file: str | Path) -> None:
    """משחזר לתוך מסד קיים. טבלאות קיימות נמחקות ונבנות מחדש מהגיבוי (--clean)."""
    if not Path(file).is_file():
        raise BackupError(f"קובץ הגיבוי לא נמצא: {file}")
    _run([_need("pg_restore"), "--no-owner", "--no-acl", "--clean", "--if-exists", "--exit-on-error",
          "--single-transaction", f"--dbname={libpq_url(url)}", str(file)])


def _psql(url: str, sql: str) -> str:
    return _run([_need("psql"), "--no-psqlrc", "--tuples-only", "--no-align", "-v", "ON_ERROR_STOP=1",
                 f"--dbname={libpq_url(url)}", "-c", sql]).stdout.strip()


def alembic_heads() -> set[str]:
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    return set(ScriptDirectory.from_config(cfg).get_heads())


def verify(url: str, expect_users: bool = True) -> dict:
    """בדיקה שמסד משוחזר שמיש: כל הטבלאות קיימות, גרסת המיגרציה היא העדכנית, ויש משתמשות."""
    tables = set(_psql(url, "SELECT tablename FROM pg_tables WHERE schemaname = 'public'").split())
    missing = [t for t in REQUIRED_TABLES if t not in tables]
    if missing:
        raise BackupError(f"חסרות טבלאות: {', '.join(missing)}")
    version = set(_psql(url, "SELECT version_num FROM alembic_version").split())
    heads = alembic_heads()
    if version != heads:
        raise BackupError(f"גרסת מיגרציה {sorted(version)} שונה מהעדכנית {sorted(heads)}")
    users = int(_psql(url, "SELECT count(*) FROM users"))
    if expect_users and users == 0:
        raise BackupError("אין משתמשות במסד המשוחזר")
    return {"tables": len(tables), "alembic": sorted(version), "users": users}


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="python -m app.infra.backup")
    sub = p.add_subparsers(dest="cmd", required=True)
    d = sub.add_parser("dump")
    d.add_argument("--url", default=os.environ.get("DATABASE_URL"))
    d.add_argument("--out", default="backups")
    d.add_argument("--label", default="exam")
    r = sub.add_parser("restore")
    r.add_argument("--url", required=True)
    r.add_argument("--file", required=True)
    v = sub.add_parser("verify")
    v.add_argument("--url", required=True)
    v.add_argument("--allow-empty", action="store_true")
    a = p.parse_args(argv)
    try:
        if a.cmd == "dump":
            if not a.url:
                raise BackupError("חסר --url או DATABASE_URL")
            print(dump(a.url, a.out, label=a.label))
        elif a.cmd == "restore":
            restore(a.url, a.file)
            print("השחזור הסתיים")
        else:
            print(verify(a.url, expect_users=not a.allow_empty))
    except BackupError as e:
        print(f"שגיאה: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
