"""פקודת ההפעלה של שירות ה-API בדמו של הדמו (סקריפט כללי, מונע משתני סביבה; עובד בכל מארח או ב-Docker. ב-Render: render-demo.yaml).

1. alembic upgrade head (מהיר; נכשל = השרת לא עולה, כדי שלא נעבוד על סכמה שבורה)
2. מפעילה ברקע את demo_seed.py (טעינה חד-פעמית של הנתונים, כשתי דקות וחצי, רק כשהמסד ריק)
3. מחליפה את התהליך ב-uvicorn מיד, כדי שהפורט ייפתח מהר ובדיקת /health תעבור

הלוג של הטעינה מופיע בלוגים של השירות בשורות [demo-seed ...].
"""
import os
import subprocess
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent


def main() -> None:
    os.chdir(BACKEND)
    subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], check=True)
    subprocess.Popen([sys.executable, "scripts/demo_seed.py"], cwd=BACKEND)  # ממשיכה לרוץ אחרי ה-exec
    port = os.environ.get("PORT", "10000")
    os.execvp(sys.executable, [sys.executable, "-m", "uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", port,
                               "--proxy-headers", "--forwarded-allow-ips=*"])


if __name__ == "__main__":
    main()
