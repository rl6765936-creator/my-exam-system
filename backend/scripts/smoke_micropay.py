"""בדיקת עשן לצינתוק Micropay: python -m scripts.smoke_micropay 0501234567  (מתוך backend/).

דורש CALLER_BACKEND=micropay ו-MICROPAY_TOKEN / MICROPAY_FROM (ואופציונלי MICROPAY_VOICE, MICROPAY_BASE_URL)
במשתני הסביבה. מוציא שיחה אחת אמיתית (מחויבת מהיתרה) למספר שניתן, ומדפיס מזהה וסטטוס. לא מדפיס סודות.
"""
import sys
import time

from app.config import settings
from app.services import voice


def main() -> int:
    if len(sys.argv) != 2:
        print("שימוש: python -m scripts.smoke_micropay <מספר יעד, למשל 0501234567 או +972501234567>")
        return 2
    if settings.caller_backend != "micropay":
        print("CALLER_BACKEND חייב להיות micropay")
        return 2
    try:
        p = voice.provider()
        ref = p.schedule_call(sys.argv[1], "זוהי שיחת בדיקה ממערכת ניהול המבחנים.")
    except voice.VoiceError as exc:
        print(f"נכשל: {exc}")
        return 1
    print(f"השיחה הוזמנה, מזהה קמפיין {ref}")
    status = voice.SCHEDULED
    for _ in range(6):
        time.sleep(5)
        status = p.get_status(ref)
        print(f"סטטוס: {status}")
        if status != voice.SCHEDULED:
            break
    return 1 if status == voice.FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
