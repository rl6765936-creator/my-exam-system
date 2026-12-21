"""טעינת נתוני הדמו העשירים למסד של הדמו בענן, בצורה בטוחה לחזרה (כשאין shell, למשל בשכבות חינמיות בענן).

שימוש:
    python scripts/demo_seed.py              # ממלאת רק אם עדיין לא מולא (סימון בטבלת demo_seed_marker)
    python scripts/demo_seed.py --migrate    # גם alembic upgrade head לפני (להרצה מהמחשב מול כתובת חיצונית)

כללים:
* סימון קיים ואותו DEMO_RESEED_TOKEN (או בלי טוקן) = לא נוגעים בכלום. הפעלה מחדש של השרת לעולם לא מאפסת נתונים.
* אין סימון ואין משתמשות במסד = טעינה רגילה (ללא --reset).
* אין סימון אבל יש משתמשות = טעינה קודמת שנקטעה (למשל השרת הוחלף באמצע) ולכן מאפסים ובונים מחדש.
* DEMO_RESEED_TOKEN הוגדר ושונה מהערך שבסימון = איפוס מכוון ובנייה מחדש (כך מרעננים תאריכים בלי shell).
* נעילת Postgres מונעת משני תהליכים לטעון במקביל.
הסיסמה: SEED_PASSWORD (חובה כשהסביבה staging; לא demo1234). ייצור (APP_ENV=production) נחסם ע"י app.seed.
"""
import os
import subprocess
import sys
import time
from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent
LOCK_ID = 7_265_001  # מספר שרירותי קבוע לנעילת הטעינה


def log(msg: str) -> None:
    print(f"[demo-seed {time.strftime('%H:%M:%S')}] {msg}", flush=True)


def _connect():
    import psycopg

    from app.config import settings
    from app.db import _normalize, direct_url  # postgres:// ← postgresql+psycopg://
    # נעילת advisory דורשת חיבור ישיר (לא pgbouncer במצב transaction), ולכן כתובת -pooler הופכת לישירה
    url = direct_url(_normalize(settings.database_url)).replace("postgresql+psycopg://", "postgresql://", 1)
    return psycopg.connect(url, autocommit=True)


def decide(has_marker: bool, marker_token: str | None, env_token: str | None, users: int) -> str:
    """'skip' / 'seed' / 'reset' (פונקציה טהורה, נבדקת בבדיקות)."""
    if has_marker:
        if env_token and env_token != (marker_token or ""):
            return "reset"
        return "skip"
    return "reset" if users else "seed"


def run(migrate: bool = False) -> int:
    sys.path.insert(0, str(BACKEND))
    os.chdir(BACKEND)
    if migrate:
        log("alembic upgrade head")
        subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], check=True)
    conn = _connect()
    try:
        got = conn.execute("SELECT pg_try_advisory_lock(%s)", (LOCK_ID,)).fetchone()[0]
        if not got:
            log("תהליך אחר טוען כרגע נתוני דמו. יוצאת")
            return 0
        conn.execute("CREATE TABLE IF NOT EXISTS demo_seed_marker (token text NOT NULL DEFAULT '', seeded_at timestamptz NOT NULL DEFAULT now())")
        row = conn.execute("SELECT token FROM demo_seed_marker ORDER BY seeded_at DESC LIMIT 1").fetchone()
        try:
            users = conn.execute("SELECT count(*) FROM users").fetchone()[0]
        except Exception:  # הטבלה לא קיימת (מיגרציות לא רצו)
            log("טבלת users לא קיימת: להריץ קודם alembic upgrade head (או --migrate)")
            return 1
        env_token = os.environ.get("DEMO_RESEED_TOKEN", "").strip() or None
        action = decide(row is not None, row[0] if row else None, env_token, users)
        if action == "skip":
            log("נתוני הדמו כבר נטענו. לא נוגעת בכלום")
            return 0
        cmd = [sys.executable, "-m", "app.seed", "--demo-rich"]
        if action == "reset":
            log("איפוס ובנייה מחדש של נתוני הדמו (אין סימון תקין, או שהוחלף DEMO_RESEED_TOKEN)")
            cmd.insert(3, "--reset")
        else:
            log("מסד ריק: טוענת נתוני דמו עשירים (כשתי דקות וחצי)")
        started = time.time()
        rc = subprocess.run(cmd, cwd=BACKEND).returncode
        if rc != 0:
            log(f"הטעינה נכשלה (קוד {rc}). בהפעלה הבאה תנסה שוב (אין סימון)")
            return rc
        conn.execute("DELETE FROM demo_seed_marker")
        conn.execute("INSERT INTO demo_seed_marker (token) VALUES (%s)", (env_token or "",))
        log(f"נתוני הדמו נטענו בהצלחה ({time.time() - started:.0f} שניות)")
        return 0
    finally:
        conn.close()  # סוגר גם את הנעילה


if __name__ == "__main__":
    sys.exit(run(migrate="--migrate" in sys.argv))
