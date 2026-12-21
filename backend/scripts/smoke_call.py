"""בדיקת עשן לשיחת Twilio: python -m scripts.smoke_call +972501234567  (מתוך backend/).

דורש CALLER_BACKEND=twilio ו-TWILIO_ACCOUNT_SID / TWILIO_AUTH_TOKEN / TWILIO_FROM_NUMBER במשתני הסביבה.
בחשבון ניסיון המספר חייב להיות מאומת ב-Twilio. הסקריפט לא מדפיס סודות.
"""
import sys
import time

from app.config import settings
from app.services import voice


def main() -> int:
    if len(sys.argv) != 2:
        print("שימוש: python -m scripts.smoke_call <מספר בפורמט E.164>")
        return 2
    if settings.caller_backend != "twilio":
        print("CALLER_BACKEND חייב להיות twilio")
        return 2
    try:
        p = voice.provider()
        ref = p.schedule_call(sys.argv[1], "זוהי שיחת בדיקה ממערכת ניהול המבחנים.")
    except voice.VoiceError as exc:
        print(f"נכשל: {exc}")
        return 1
    print(f"השיחה הוזמנה, מזהה {ref}")
    for _ in range(6):
        time.sleep(5)
        status = p.get_status(ref)
        print(f"סטטוס: {status}")
        if status != voice.SCHEDULED:
            break
    return 0


if __name__ == "__main__":
    sys.exit(main())
