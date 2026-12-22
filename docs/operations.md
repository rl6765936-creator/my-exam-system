# תפעול: סביבות, פריסה, גיבויים וניטור

מקור: אפיון טכנולוגי §12 ו-§13 (משימה TECH-18, issue #112). ההחלטות שמאחורי המסמך: `DECISIONS.md`, החלטות 63 עד 70.

## 1. הסביבות

| סביבה | איפה | נתונים | איך מתעדכנת |
|---|---|---|---|
| `local` | המחשב של המפתחת | נתוני דמה (`python -m app.seed`) | ידנית |
| `staging` | Render, `exam-*-staging` | נתוני דמה | **אוטומטית** אחרי כל מיזוג ל-`main` שה-CI שלו עבר |
| `production` | Render, `exam-*-production` | אמיתיים | **ידנית** בלבד, אחרי גיבוי ואישור סוקרת |

כל הרכיבים מוגדרים ב-`render.yaml` (Blueprint אחד, פרויקט `exam-system` עם שתי סביבות). בכל סביבה:
- `exam-api-<env>`: שרת FastAPI (כרגע גם מריץ את המשימות המתוזמנות, `ENABLE_SCHEDULER=1`. ה-Worker הנפרד מ-#106, `python -m app.worker`, עוד לא מוגדר כשירות. ראו DECISIONS.md, החלטה 54).
- `exam-web-<env>`: הלקוח כאתר סטטי.
- `exam-db-<env>`: PostgreSQL 16 מנוהל, אזור פרנקפורט.

השרת יודע באיזו סביבה הוא רץ לפי `APP_ENV`. ב-`staging` וב-`production` הוא **לא עולה** אם `JWT_SECRET` חסר או חלש, או אם כתובת לקוח מוגדרת ב-`http://` (`Settings.deployment_errors` ב-`backend/app/config.py`).

## 2. סודות

סודות נשמרים **רק במשתני סביבה**: ב-Render (לשרת וללקוח) וב-GitHub Environments (לפריסה ולגיבוי). אף סוד לא נכתב בקוד, ב-`render.yaml` או בלוג. בדיקה אוטומטית (`test_render_secrets_never_inline`) נכשלת אם סוד נכתב ב-`render.yaml`.

| סוד / משתנה | איפה | מה |
|---|---|---|
| `JWT_SECRET` | Render, שרת | נוצר אוטומטית (`generateValue`) |
| `DATABASE_URL` | Render, שרת | מחובר אוטומטית למסד של אותה סביבה |
| `SEED_PASSWORD` | Render, `exam-api-staging` | סיסמת משתמשות הדמו ב-staging. **חובה:** בלעדיה (או עם `demo1234`, או קצרה מ-8 תווים) `python -m app.seed` נכשל ו-staging לא עולה. בייצור ה-seed לא רץ בכלל, גם לא `--reset` (החלטות 1361–1362) |
| `SENTRY_DSN` | Render, שרת | כתובת פרויקט Sentry של השרת |
| `VITE_SENTRY_DSN` | Render, לקוח | כתובת פרויקט Sentry של הלקוח (נכנסת לבנייה) |
| `SECRETARY_PHONE` | Render, `exam-api-production` | טלפון המזכירות האמיתי |
| `RENDER_DEPLOY_HOOK_API`, `RENDER_DEPLOY_HOOK_WEB` | GitHub Environment `staging` ו-`production` (ערכים שונים בכל אחת) | Deploy Hook של השרת ושל הלקוח באותה סביבה |
| `API_URL` (משתנה) | GitHub Environment `staging` ו-`production` | כתובת השרת, למשל `https://exam-api-staging.onrender.com` |
| `DEPLOY_ENABLED=true` (משתנה) | GitHub Environment `staging` | מפעיל את הפריסה האוטומטית |
| `PRODUCTION_DATABASE_URL` | GitHub Environment `production-backup` | External Database URL של `exam-db-production` |
| `BACKUP_PASSPHRASE` | GitHub Environment `production-backup` | סיסמת ההצפנה של הגיבויים. **לשמור עותק גם מחוץ ל-GitHub** (בלעדיה אי אפשר לשחזר) |
| `BACKUP_ENABLED=true` (משתנה) | GitHub, ברמת המאגר | מפעיל את הגיבוי היומי ואת בדיקת השחזור |

## 3. הקמה ראשונה (בעלת המערכת, פעם אחת)

**Render**
1. dashboard.render.com ← **New** ← **Blueprint** ← בוחרים את המאגר. Render קורא את `render.yaml` ויוצר את שתי הסביבות. לוחצים **Apply**.
2. ממלאים את המשתנים שמסומנים בלוח הבקרה כחסרים (`SEED_PASSWORD`, `SENTRY_DSN`, `VITE_SENTRY_DSN`, `SECRETARY_PHONE`).
3. בכל אחד מארבעת השירותים: **Settings** ← **Deploy Hook** ← מעתיקים את הכתובת.
4. ב-`exam-db-production`: **Info** ← מעתיקים את ה-**External Database URL**.
5. אם מחברים דומיין משלנו: **Settings** ← **Custom Domains**. Render מנפיק תעודת HTTPS בעצמו. אחר כך מעדכנים את `API_URL` ב-GitHub.

**GitHub** (Settings ← Environments)
1. `staging`: הסודות `RENDER_DEPLOY_HOOK_API`, `RENDER_DEPLOY_HOOK_WEB` של staging; המשתנים `API_URL`, `DEPLOY_ENABLED=true`. Deployment branches: רק `main`.
2. `production`: הסודות `RENDER_DEPLOY_HOOK_API`, `RENDER_DEPLOY_HOOK_WEB` של production; המשתנה `API_URL`. **Required reviewers**: לפחות אחת. Deployment branches: רק `main`.
3. `production-backup`: הסודות `PRODUCTION_DATABASE_URL`, `BACKUP_PASSPHRASE`. Deployment branches: רק `main` (בלי סוקרות, כדי שהגיבוי הלילי ירוץ לבד).
4. Settings ← Secrets and variables ← Actions ← Variables: `BACKUP_ENABLED=true`.
5. Settings ← Branches: הגנה על `main` (PR עם סקירה אחת, CI חייב לעבור).

**Sentry**
1. יוצרים ארגון ושני פרויקטים: `exam-api` (Python/FastAPI) ו-`exam-web` (React).
2. את ה-DSN של כל פרויקט מכניסים ל-`SENTRY_DSN` / `VITE_SENTRY_DSN` בשתי הסביבות. הסביבה (`staging`/`production`) והגרסה (ה-commit) נשלחות עם כל שגיאה.
3. Alerts: התראה במייל על כל שגיאה חדשה ב-`production`.

**סינון אינטרנט** (שאלה טכנית 4): לבקש מנטפרי ומספקי סינון דומים לאשר את דומיין הלקוח, את דומיין השרת ואת הדומיין של Sentry (`*.ingest.sentry.io`). בלי זה המערכת לא תיפתח אצל חלק מהמשתמשות.

## 4. עדכון staging (אוטומטי)

1. PR ממוזג ל-`main`.
2. ה-CI רץ על ה-commit ב-`main`.
3. אם עבר, `.github/workflows/deploy-staging.yml` מפעיל את ה-Deploy Hooks של staging עם `ref=<commit>` (בדיוק ה-commit שעבר CI) ומחכה עד ש-`/health` מחזיר את ה-commit החדש.
4. אם ה-CI נכשל, staging לא מתעדכנת. אם השרת לא עלה תוך 15 דקות, הריצה נכשלת ומקבלים מייל מ-GitHub.

ב-staging השרת מריץ בכל עלייה מיגרציות (`alembic upgrade head`) ונתוני דמה אם המסד ריק.

## 5. עלייה ל-production (ידנית)

**לפני:** לוודא שהגרסה עובדת ב-staging, ולהודיע למזכירות אם צפויה הפסקה. עדיף בחלון התחזוקה (ערב/לילה, §12).

1. GitHub ← **Actions** ← **Deploy production** ← **Run workflow**. בשדה `sha` משאירים ריק (הקצה של `main`) או מדביקים commit מסוים מ-`main`.
2. השלב `verify` בודק שה-commit נמצא ב-`main` ושה-CI שלו עבר.
3. השלב `backup` מגבה את המסד (מוצפן, נשמר 30 יום כ-artifact בשם `db-backup-pre-deploy-...`). אם הגיבוי נכשל – אין עלייה.
4. השלב `deploy` מחכה לאישור של סוקרת (**Review deployments** ← **Approve**).
5. אחרי האישור: Render בונה, מריץ מיגרציות (`preDeployCommand`) ורק אז מחליף גרסה. אם המיגרציה נכשלת, הגרסה הקודמת ממשיכה לרוץ.
6. הריצה מחכה ש-`/health` יחזיר את ה-commit החדש. אחר כך: כניסה למערכת ובדיקה קצרה של מסך הבית.

**חזרה לגרסה קודמת:** מריצות שוב את **Deploy production** עם ה-commit הקודם. אם הגרסה החדשה כללה מיגרציה שצריך לבטל: קודם `alembic downgrade <revision>` מ-Shell של `exam-api-production` (כל מיגרציה חייבת לעבור גם אחורה, §15.3), ואז פריסת ה-commit הקודם. אם הנתונים נפגעו: שחזור מהגיבוי `pre-deploy` (סעיף 7).

## 6. גיבוי יומי

- `.github/workflows/backup.yml` רץ כל לילה ב-00:00 UTC (02:00 או 03:00 שעון ישראל).
- `pg_dump` בפורמט custom ← הצפנה ב-gpg (AES256) עם `BACKUP_PASSPHRASE` ← artifact ב-GitHub בשם `db-backup-daily-<run>` עם `retention-days: 30`. GitHub מוחק לבד גיבוי בן יותר מ-30 יום.
- הקובץ הלא מוצפן נמחק מיד; שום דבר לא נשמר בלי הצפנה.
- גיבוי שנכשל = ריצה אדומה ומייל מ-GitHub לבעלת המאגר.
- בנוסף, Render שומר גיבויים משלו למסדים בתוכנית בתשלום (לשחזור לנקודת זמן). זה גיבוי שני, לא תחליף.

## 7. נוהל שחזור

**שחזור ל-production** (רק בהחלטה של בעלת המערכת):
1. לעצור כתיבה: Render ← `exam-api-production` ← **Suspend** (המשתמשות רואות שהמערכת לא זמינה).
2. GitHub ← Actions ← הריצה של הגיבוי הרצוי ← **Artifacts** ← הורדה ופתיחת ה-zip.
3. פענוח (במחשב עם `gpg` ו-`postgresql-client-16`):
   ```bash
   gpg --decrypt --output restore.dump exam-daily-20261216T000000Z.dump.gpg   # מבקש את BACKUP_PASSPHRASE
   ```
4. שחזור ובדיקה (מתוך `backend/`, עם ה-External Database URL):
   ```bash
   python -m app.infra.backup restore --url "$PRODUCTION_DATABASE_URL" --file restore.dump
   python -m app.infra.backup verify  --url "$PRODUCTION_DATABASE_URL"
   ```
   השחזור רץ בטרנזקציה אחת: אם משהו נכשל, המסד נשאר כמו שהיה.
5. אם הגיבוי מגרסה ישנה יותר של הקוד: לפרוס את ה-commit שהיה אז, או להריץ `alembic upgrade head`.
6. **Resume** לשירות, כניסה ובדיקה. לרשום בטבלה בסעיף 8.

**בדיקת שחזור רבעונית (אוטומטית):** `.github/workflows/restore-check.yml` רץ ב-1 בינואר, אפריל, יולי ואוקטובר (ואפשר ידנית: Run workflow). הוא מוריד את הגיבוי היומי האחרון, משחזר אותו למסד ריק ובודק שכל הטבלאות קיימות, שגרסת המיגרציה עדכנית ושיש משתמשות. התוצאה נכתבת בסיכום הריצה; ריצה אדומה = הגיבויים לא שמישים, לטפל מיד.

## 8. יומן בדיקות שחזור

| תאריך | מה נבדק | איפה | תוצאה | מי |
|---|---|---|---|---|
| 2026-12-16 | גיבוי ← מחיקת נתונים ← שחזור ← `verify` (הבדיקה `test_backup_restore_roundtrip`, רצה בכל CI) | מסד בדיקות מקומי ו-CI | עבר | סוכן הקוד, PR של #112 |
| | הרצה ראשונה של **DB restore check** על גיבוי אמיתי | GitHub Actions | | בעלת המערכת |

## 9. ניטור

- **שרת:** `backend/app/monitoring.py`. Sentry עולה רק כש-`SENTRY_DSN` מוגדר. כל שגיאה שלא נתפסה נשלחת עם הסביבה וה-commit.
- **לקוח:** `frontend/src/monitoring.ts`. Sentry עולה רק כש-`VITE_SENTRY_DSN` הוגדר בזמן הבנייה. שגיאות JavaScript ודחיות Promise שלא נתפסו נשלחות.
- **פרטיות (§12):** לא נשלחים גוף בקשות, עוגיות, מחרוזות שאילתה, כותרות הזדהות, משתנים מקומיים או פרטי משתמשת (רק מזהה פנימי). ת"ז, טלפונים ותוצאות לא יוצאים לכלי הניטור.
- **חיים:** `GET /health` מחזיר `status`, `env` ו-`commit`, ובודק שהמסד זמין. Render משתמש בו לבדיקת חיים, והפריסה מחכה לו.

## 10. HTTPS בלבד

- Render מנפיק תעודות ומפנה http ל-https בכל הדומיינים.
- השרת ב-`staging`/`production` מפנה כל בקשת http ל-https (308) ומוסיף `Strict-Transport-Security` (`HTTPSOnlyMiddleware`). `/health` פטור, כי בדיקת החיים של Render פונה מבפנים.
- האתר הסטטי שולח `Strict-Transport-Security`, `X-Content-Type-Options` ו-`Referrer-Policy` (ב-`render.yaml`).
- השרת לא עולה אם `FRONTEND_URL` או `CORS_ORIGINS` מוגדרים ב-`http://`.

## 11. שיחות צינתוק אמיתיות (Twilio)

ברירת המחדל היא `CALLER_BACKEND=dummy` (רק לוג). ספק ישראלי (טלפון כשר): סעיף 11א. לחיבור Twilio:

1. פותחים חשבון ב-twilio.com. בחשבון ניסיון (trial): מתקשרים רק למספרים מאומתים, כ-75 דקות בסך הכול, ו-Twilio מקריאה בתחילת כל שיחה הודעת ניסיון.
2. ב-Console: Phone Numbers, Verified Caller IDs: מאמתים את המספר שאליו מתקשרים. Phone Numbers, Buy a number (או מספר הניסיון החינמי): זה מספר השולח.
3. ב-Console בדף הראשי מעתיקים Account SID ו-Auth Token. הערכים נשמרים רק כסודות בסביבה (ב-Render: Environment), לעולם לא בגיט:

| משתנה | ערך |
|---|---|
| `CALLER_BACKEND` | `twilio` |
| `TWILIO_ACCOUNT_SID` | Account SID (מתחיל ב-AC) |
| `TWILIO_AUTH_TOKEN` | Auth Token |
| `TWILIO_FROM_NUMBER` | מספר השולח, בפורמט E.164 (`+1555...`) |

4. בדיקת עשן מקומית (מתוך `backend/`; מספר היעד בפורמט E.164, מאומת):

```
CALLER_BACKEND=twilio TWILIO_ACCOUNT_SID=... TWILIO_AUTH_TOKEN=... TWILIO_FROM_NUMBER=+1555... python -m scripts.smoke_call +972501234567
```

הסקריפט מזמין שיחה ומציג את הסטטוס. שגיאות Twilio (למשל מספר לא מאומת) מוצגות כהודעה ברורה, ובמערכת השיחה מסומנת `failed` והמזכירות מקבלות התראה.

**שיחות מתוזמנות.** Twilio לא מתזמנת שיחה לעתיד, ולכן התזמון אצלנו: `place_call` עם `at` עתידי רק שומרת שורה ב-`call_log` (סטטוס `scheduled`, בלי מזהה ספק). משימת הרקע `voice.deliver_due` רצה כל דקה ב-Worker, ושולחת דרך הספק כל שיחה שהגיע זמנה (`scheduled_at` עבר): ניסיון ועוד ניסיון חוזר אחד, ובכישלון כפול הסטטוס `failed` והמזכירות מקבלות התראה. כל שורה ננעלת (`FOR UPDATE SKIP LOCKED`) ונשלחת פעם אחת, ולכן שני Workers לא ישלחו אותה פעמיים. שיחה בלי `at` או עם `at` שעבר יוצאת מיד. הרצה ידנית: `python -m app.worker run voice.deliver_due`.

## 11א. צינתוק ישראלי דרך Micropay (עובד בטלפון כשר)

ספק ישראלי שמקריא טקסט בעברית (TTS, קול גברי או נשי) בשיחת טלפון רגילה, ולכן מתאים גם לטלפון כשר. נבחר עם `CALLER_BACKEND=micropay`. הקוד: `MicropayVoiceProvider` ב-`backend/app/services/voice.py`.

**הקמת חשבון (בעלת המערכת):**

1. נרשמים ב-site.micropay.co.il (פתיחת חשבון חינם, לפי האתר ללא כרטיס אשראי).
2. מטעינים יתרת הודעות קוליות (חבילה). סכום הטעינה, הקרדיט לבדיקה ומחיר ההמרה מטקסט לדיבור בשליחה דרך API לא מופיעים בתיעוד: לברר מול Micropay.
3. מספר שולח מזוהה: הממשק דורש בפרמטר `from` מספר מזוהה. לפי האתר מקבלים מספר ייעודי עם חבילת ההודעות הקוליות, או מאמתים מספר קיים של המוסד באימות טלפוני (ממשק `sender-verify` בתיעוד ה-API). מספר שאינו מזוהה יחזיר שגיאה `invalid caller number`.
4. יוצרים טוקן: ניהול חשבון ותתי מנהלים, טוקנים לממשקים. מסמנים את ההרשאה "שירותי טלפוניה" (נדרשת גם לשליחה וגם לשאילתת סטטוס). הטוקן הוא סוד: רק במשתני הסביבה (Render: Environment), לעולם לא בגיט ולא בצילומי מסך.

| משתנה | ערך |
|---|---|
| `CALLER_BACKEND` | `micropay` |
| `MICROPAY_TOKEN` | הטוקן (סוד) |
| `MICROPAY_FROM` | מספר השולח המזוהה (`035555555`; גם `+972` מתקבל ומומר) |
| `MICROPAY_VOICE` | אופציונלי: `male` (ברירת מחדל) או `female` |
| `MICROPAY_BASE_URL` | אופציונלי; ברירת מחדל `https://www.micropay.co.il` |

כתובת ה-API לפי התיעוד היא `https://www.micropay.co.il/extApi/...` (לא `site.micropay.co.il`, שהוא אתר השיווק; נבדק: `site.` מחזיר דף HTML). בסביבה פרוסה (staging, production) עם `CALLER_BACKEND=micropay` השרת לא עולה בלי `MICROPAY_TOKEN` ו-`MICROPAY_FROM`, או עם `MICROPAY_VOICE` שאינו `male`/`female` (`Settings.deployment_errors`).

**בדיקת עשן (שיחה אמיתית אחת, מחויבת מהיתרה; מתוך `backend/`):**

```
CALLER_BACKEND=micropay MICROPAY_TOKEN=... MICROPAY_FROM=035555555 python -m scripts.smoke_micropay 0501234567
```

הסקריפט מזמין שיחה למספר שניתן, מדפיס את מזהה הקמפיין ואת הסטטוס (בדיקה כל 5 שניות, עד חצי דקה), ולא מדפיס סודות. קוד יציאה 1 בכישלון.

**איך זה עובד.**

- שליחה: `POST` ב-JSON (UTF-8) אל `/extApi/scheduleVms.php` עם `tts` (עד 1,000 תווים; ארוך יותר נחתך ונרשם אזהרה בלוג), `lang=he`, `gender`, `from`, `list` (מספר היעד) ו-`desc` קבוע (בלי שם התלמידה). ב-JSON אין קידוד URL ואין XML: העברית נשלחת כמות שהיא. הטוקן נשלח בגוף הבקשה ולא בכתובת, כדי שלא יופיע בלוגים של httpx או של פרוקסי. המספר מנורמל לפורמט מקומי (`+972-50-123-4567` ו-`972501234567` הופכים ל-`0501234567`); מספר לא תקין הוא `VoiceError`.
- תשובה: `{"status":1,"message":"OK","data":{"taskId":"34556"}}`. ה-`taskId` נשמר כ-`provider_ref`. לפי התיעוד `status=0` רק בשגיאת פרמטרים, ותקלות אחרות (למשל `NOT_ENOUGH_CREDIT`) חוזרות עם `status=1` והקוד ב-`message`, ולכן כל תשובה ש-`message` בה אינו `OK` נחשבת כישלון.
- כשל (שגיאת רשת, timeout של 15 שניות, שגיאת ממשק, תשובה לא תקינה): `VoiceError` עם הודעה ברורה בלי הטוקן. `place_call` מנסה ניסיון חוזר אחד, ואחריו `failed` והתראה למזכירות, בדיוק כמו ב-Twilio.
- סטטוס: `POST` אל `/extApi/taskStatus.php` עם `tid`. המיפוי: `pending`, `running`, `stop` ל-`scheduled`; `done` ל-`sent`; `empty`, `cancel`, `error`, `noMsgLeft` (נגמרה יתרה), `abort`, `na` (קמפיין לא קיים) ל-`failed`. תקלה בשאילתה או סטטוס לא מוכר משאירים `scheduled` ונבדקים שוב. חשוב: `done` אומר שהקמפיין הסתיים בצד Micropay, לא שהנמענת ענתה. דוח לכל שיחה (נענתה או לא, משך, מקשים) קיים אצלם רק במסך הדוחות ובוובהוק, ולא נקרא על ידינו.
- תזמון: אצלנו בלבד. `place_call` עם `at` עתידי שומרת שורה, ו-`voice.deliver_due` קוראת ל-Micropay רק כשהזמן הגיע (ראו סעיף 11). לא משתמשים בפרמטרי התזמון של Micropay (`dh`, `di`...), כדי שהחלטות השבת והחלון יישארו במקום אחד.

**שבת וחגים, ושעות מותרות.** Micropay לא חוסמת שבת (בעמוד האתר רק המלצה לא לשלוח בשבת, ואפשר להגדיר שעות מותרות לכל רשימת תפוצה, מה שלא רלוונטי כאן). החסימה אצלנו, ונבדקה בקוד: `voice_calls._dispatch_one` לא שולחת בזמן מנוחה (`is_rest_time`, וגם שעה אחרי צאת השבת או החג) ורק בין `voice.window_start` ל-`voice.window_end`; `class_messages.dispatch_calls` בודקת `voice_calls.can_call_now` באותו אופן. שים לב: `notify(..., channels=("call",))` קורא ל-`place_call` ישירות, בלי בדיקת שעות או שבת בנתיב הזה. הנתיב הזה קיים מלפני הספק הזה ואינו ייחודי ל-Micropay. לפני שימוש בו בייצור יש לוודא שהקורא בודק זמן מנוחה.

**מה לא נקבע בתיעוד של Micropay (לבדוק בפועל לפני הצגה או עלייה):** איכות וטבעיות הקול העברי; קרדיט חינם לבדיקה; מחיר ההמרה בשליחת API; ניקוד (לא מתועד, לא מועבר); קודי שגיאה מספריים (יש רק `ERROR` ותיאור באנגלית); מגבלת קצב; הגבלת IP לטוקן; האם מספר ללא זיהוי נדחה מיד או בזמן השליחה; האם הודעת "תא קולי" נספרת כ-`done`. הממשק הזה נכתב מהתיעוד ונבדק רק מול תשובות מדומות. בקשת סטטוס עם טוקן לא תקין הוחזרה מהשרת בפורמט הצפוי (`status:0`, `token parameter is not valid`), אבל לא הוצאה שום שיחה אמיתית.

## 12. מייל אמיתי דרך Brevo (SMTP חינמי)

Brevo נותן 300 מיילים ביום בחינם, בלי הגבלת זמן. הכול דרך משתני סביבה. **לא כותבים מפתח בקוד, ב-`render.yaml` או בצ'אט.**

**א. פתיחת חשבון**
1. נכנסים ל-brevo.com ופותחים חשבון חינמי (Free) עם מייל של המוסד.
2. מאשרים את כתובת המייל בהודעת האימות שמגיעה.

**ב. איפה מעתיקים את מפתח ה-SMTP**
1. בפינה העליונה: שם החשבון, ואז **SMTP & API**.
2. בלשונית **SMTP** רואים את השרת, הפורט ואת **Login** (כתובת בצורת `xxxx@smtp-brevo.com`).
3. לוחצים **Generate a new SMTP key**, נותנים שם (למשל `exam-system`) ומעתיקים את המפתח מיד. הוא מוצג פעם אחת. זו לא סיסמת ההתחברות לאתר Brevo.

**ג. איזה משתנה מקבל איזה ערך** (ב-Render, בשרת `exam-api-<env>`, תחת Environment)

| משתנה | ערך |
|---|---|
| `EMAIL_BACKEND` | `smtp` |
| `SMTP_HOST` | `smtp-relay.brevo.com` |
| `SMTP_PORT` | `587` |
| `SMTP_STARTTLS` | `1` (ברירת המחדל; `SMTP_SSL` נשאר `0`) |
| `SMTP_USER` | ה-Login מ-Brevo |
| `SMTP_PASSWORD` | מפתח ה-SMTP שנוצר (סוד) |
| `SMTP_FROM` | כתובת השולחת המאומתת, למשל `מערכת מבחנים <exams@school.org.il>` |

בלי `SMTP_FROM` אמיתי השרת ב-staging/production לא עולה (החלטה 942).

**ד. אימות כתובת שולחת (חובה)**
1. ב-Brevo: **Senders, Domains & Dedicated IPs**, ואז **Senders**, ואז **Add a sender**.
2. מזינים שם וכתובת (זו שתהיה ב-`SMTP_FROM`), ולוחצים על קישור האימות שמגיע לאותה תיבה.
3. כתובת שלא אומתה נדחית, והמייל נרשם כ-`failed` (הבקשה עצמה לא נופלת).
4. כתובת gmail או yahoo כשולחת גורמת להגעה לספאם. עדיף כתובת בדומיין של המוסד.

**ה. מומלץ: SPF ו-DKIM לדומיין של הסמינר** (כך המיילים לא יסומנו כספאם)
1. ב-Brevo: **Senders, Domains...**, ואז **Domains**, ואז **Add a domain**, ומזינים את הדומיין.
2. Brevo מציג רשומות DNS: רשומת **TXT** לאימות (`brevo-code:...`), רשומת **DKIM** ורשומת **DMARC**. מוסיפים אותן אצל מי שמנהל את ה-DNS של הדומיין.
3. אם כבר קיימת רשומת SPF, מוסיפים אליה `include:spf.brevo.com` ולא יוצרים שנייה.
4. לוחצים **Authenticate** ומחכים עד כמה שעות.

**ו. בדיקה מקומית בפקודה אחת** (מתיקיית `backend`; המפתח רק בסביבת הטרמינל)

```
$env:EMAIL_BACKEND="smtp"; $env:SMTP_HOST="smtp-relay.brevo.com"; $env:SMTP_PORT="587"; $env:SMTP_USER="<login>"; $env:SMTP_PASSWORD="<key>"; $env:SMTP_FROM="exams@school.org.il"; python scripts/send_test_email.py me@example.org
```

(זה PowerShell. ב-bash: `EMAIL_BACKEND=smtp SMTP_HOST=... python scripts/send_test_email.py me@example.org`.) הסקריפט לא מדפיס מפתחות. קוד יציאה 0 = נשלח.

**ז. תקלות נפוצות**
- `SMTPAuthenticationError 535`: Login או מפתח שגויים (בדקו שהעתקתם את מפתח ה-SMTP ולא את סיסמת האתר).
- `SMTPSenderRefused`: כתובת `SMTP_FROM` לא אומתה ב-Brevo.
- `TimeoutError`: חסימת פורט 587 ברשת. אפשר לנסות `SMTP_PORT=465` עם `SMTP_SSL=1`.
- מייל שנכשל נרשם בלוג (בלי סודות) ובתיבת הדמו עם סטטוס `failed`. מגבלה: 300 ביום.
