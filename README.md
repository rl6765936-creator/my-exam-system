# מערכת ניהול מבחנים – אב טיפוס

מערכת web לסמינר: קביעת מבחנים ואירועים בלי התנגשויות, בקשות אישור בין מרכזות, נוכחות ותוצאות, חובות השלמה ומועדי השלמה, בוגרות, ולוח אישי לכל תלמידה.

- **שרת:** Python 3.13, FastAPI, SQLAlchemy, Alembic, Pydantic (`backend/`)
- **לקוח:** React + TypeScript + Vite (`frontend/`)
- **מסד נתונים:** PostgreSQL
- **מקור האמת:** `docs/spec.md` (האפיון המאוחד), `docs/permissions-spec.md` ו-`docs/coordinator-home-spec.md` (התוספות), `docs/tasks.json` (103 המשימות)
- **אפיון טכנולוגי:** `docs/tech-spec.md`
- **תרשימי UML וניתוח מערכת:** `docs/uml/uml-analysis.md` (ו-`uml-analysis.docx`)
- **החלטות עצמאיות:** `DECISIONS.md`

## הרצה מקומית

צריך: Docker (או PostgreSQL מקומי), Python 3.12 ומעלה, ו-Node 20 ומעלה.

```bash
# 1. מסד נתונים: PostgreSQL עם המסדים exam ו-exam_test (משתמשת exam, סיסמה exam)
docker compose up -d

# 2. שרת
cd backend
python -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
cp .env.example .env            # אפשר להשאיר כמו שהוא
alembic upgrade head
python -m app.seed              # נתוני דמו (רק אם המסד ריק). --reset בונה הכול מחדש
uvicorn app.main:app --reload   # http://localhost:8000  ·  בדיקה: http://localhost:8000/health
python -m app.worker            # בחלון נוסף: משימות רקע ומתוזמנות (Worker)

# 3. לקוח (בחלון נוסף)
cd frontend
npm ci
npm run dev                     # http://localhost:5173  (בדף הכניסה מוצג אם השרת פעיל)
```

בלי Docker: `createuser -s exam && psql -c "ALTER USER exam PASSWORD 'exam'" && createdb -O exam exam && createdb -O exam exam_test`.

## בדיקות, לינט ו-CI

```bash
cd backend && ruff check . && mypy && pytest -q
cd frontend && npm run lint && npm run typecheck && npm test && npm run build
```

`pytest` משתמש במסד `exam_test` (אפשר לשנות עם `TEST_DATABASE_URL`) ובונה אותו מחדש בכל ריצה. GitHub Actions (`.github/workflows/ci.yml`) מריץ את כל אלה בכל PR, וגם בודק שהמיגרציות עולות, תואמות למודלים ויורדות חזרה. הקונבנציות, ואיך מוסיפים מיגרציה: `CLAUDE.md`.

## נתוני הדמו (seed)

הסקריפט `backend/app/seed.py` ממלא מסד ריק בנתוני בסיס שכל המשימות משתמשות בהם בפיתוח ובבדיקות:
4 כיתות אם, 5 התמחויות, 13 מקצועות (משויכים להתמחות או לכיתות האם), ו-40 תלמידות (אחת מהן בוגרת). כל תלמידה משויכת לכיתת אם אחת ולהתמחות אחת או שתיים, ולכל אחת ת"ז תקינה לפי ספרת ביקורת. בנוסף נוצרות משתמשות הדמו, ואירועים ובקשות סביב התאריך של היום.

```bash
cd backend
python -m app.seed          # ממלא רק אם המסד ריק
python -m app.seed --reset  # מוחק הכול ובונה מחדש
python -m app.seed --reset --demo-rich  # מוסד גדול ועסוק להצגה: כ-500 תלמידות, כ-220 אירועים, כל התהליכים מלאים (docs/demo-data.md)
# בייצור (APP_ENV=production) שתי הפקודות מסרבות לרוץ. ב-staging חובה SEED_PASSWORD חזקה (החלטות 1361–1362)
```

הבדיקות (`pytest`) מריצות `seed.reset()` ו-`seed.run()` בתחילת הריצה על המסד שב-`TEST_DATABASE_URL` (ברירת מחדל `exam_test`).

בדיקות הלקוח: `cd frontend && npm test` (vitest).

### טיפוסים מה-API (OpenAPI)

הלקוח משתמש בטיפוסי TypeScript שנוצרים מה-OpenAPI של השרת. אחרי כל שינוי בנקודת קצה או במודל קלט/פלט:

```bash
cd frontend
npm run gen:api     # מייצא את backend ל-openapi.json, ומייצר ממנו src/generated/api-schema.ts
```

לא צריך שרת רץ או מסד. צריך את סביבת ה-Python של `backend` פעילה (הפקודה מריצה `python -m app.openapi_export`). את שני הקבצים שנוצרו מכניסים ל-commit. אם שכחת, הבדיקה `test_frontend_openapi_is_in_sync` בשרת תיכשל.

שגיאות מהשרת מגיעות תמיד בפורמט `{code, message_he, details}`, והלקוח מציג את `message_he` (ראו `backend/app/errors.py` ו-`frontend/src/api.ts`).

### PDF ואקסל: תלויות מערכת

הפקת PDF (`backend/app/services/pdf.py`) וייצוא לאקסל (`backend/app/services/excel.py`) עובדים עם ספריות Python בלבד: reportlab, python-bidi ו-pypdf ל-PDF, ו-openpyxl לאקסל. כולן מותקנות ב-`pip install -r requirements.txt`, ו**אין צורך בחבילות מערכת** (לא ב-Linux, לא ב-Windows/Mac ולא ב-Docker או ב-Render).

- הגופן העברי (DejaVu Sans) נמצא בקוד, ב-`backend/app/assets/DejaVuSans.ttf`, ומוטמע בכל PDF. אין צורך להתקין גופנים במחשב או בשרת.
- ב-Docker: אפשר להשתמש בתמונה הרגילה `python:3.13-slim` בלי `apt-get` נוסף.
- WeasyPrint היא רק המלצה באפיון הטכנולוגי (💬) ולא נבחרה (ראו `DECISIONS.md`, החלטה 59). אם תאושר בעתיד, היא תצטרך חבילות מערכת (Pango ו-HarfBuzz; בדביאן/אובונטו: `apt-get install -y libpango-1.0-0 libpangoft2-1.0-0 libharfbuzz0b fonts-dejavu-core`), ואז יש להוסיף אותן כאן וב-Dockerfile.

## משתמשות הדמו

הסיסמה של כולן: `demo1234` (או מה שהוגדר ב-`SEED_PASSWORD`). במסך הכניסה יש כפתורים שנכנסים בלחיצה.

**איך מתחברות:** תלמידה עם מספר תעודת הזהות שלה, וצוות עם כתובת המייל: `<שם המשתמשת>@example.org` (למשל `miriam@example.org`). הת"ז של כל תלמידה מופיעה במסך "תלמידות" של המזכירות. במשתמשות הדמו אפשר להקליד גם את שם המשתמשת שבטבלה (החלטה 35). בוגרת לא מתחברת בשום דרך. הסיסמאות נשמרות בגיבוב Argon2.

משתמשת לכל תפקיד:

| תפקיד | משתמשות |
|---|---|
| מרכזת (`coordinator`) | `miriam`, `chana`, `dvora`, ו-`esther` (גם מזכירה) |
| מרכזת עם היקף "כיתות אם ומוסד" (`coordinator` + `kodesh`) | `bracha`, `pessi` |
| מזכירה (`secretary`) | `sara` |
| תפקיד-על (`super_role`): צפייה בכול, אישור במקום מרכזת, ניהול המערכת | `rivka` (גם מזכירה), `leah` |
| תלמידה (`student`) | `talmida`, `student2` … `student40` |
| בוגרת (לא מתחברת) | `student39` |

| שם משתמשת | מי | מה כדאי לנסות |
|---|---|---|
| `miriam` | מרים, מרכזת חינוך מיוחד | מסך הבית: בקשת אישור, רשימת נוכחות, זכאות, טיוטה ובקשת דחייה שמחכות לה |
| `chana` | חנה, מרכזת מחשבים וגרפיקה | לקבוע מבחן ב-22.12 ולראות התנגשות, חלופות ובקשת אישור |
| `esther` | אסתר, מרכזת אנגלית וגם מזכירה | אירוע שנוצר בשמה על ידי המזכירה |
| `dvora` | דבורה, מרכזת גננות | אירוע שיובא מהלוח |
| `bracha`, `pessi` | ברכה ופסי, אחראיות קודש | אירועים לכיתות אם ולכל המוסד, בעלות משותפת |
| `sara` | שרה, מזכירה | "מה מחכה לי היום", אישור שיבוצים, מועדי השלמה, ערכת PDF, ייבוא |
| `leah`, `rivka` | תפקיד-על (רבקה גם מזכירה) | אישור במקום מרכזת, ניהול משתמשות, מקצועות והעברת מקצוע, הגדרות מערכת |
| `talmida` | אסתי כהן, תלמידה | הלוח שלי, חלונית עדכונים, בקשת דחייה, ההשלמות שלי |
| `student2` … `student40` | שאר התלמידות | |
| `student39` | חוה, בוגרת | הכניסה חסומה ומוצגת הודעה עם טלפון המזכירות |

במסך **כלי דמו** אפשר להריץ את המשימות היומיות (תזכורות, פקיעת בקשות, צינתוקים, סיכום יומי) ולראות את כל המיילים והצינתוקים שהמערכת "שלחה". באב הטיפוס שום מייל לא יוצא החוצה.

## העלאה ל-GitHub

הקוד כבר נמצא במאגר `my-exam-system`. כדי להעלות שינויים משלך:

```bash
git add -A
git commit -m "תיאור השינוי"
git push
```

## סביבות, פריסה וגיבויים

שתי סביבות ב-Render, מוגדרות ב-`render.yaml`: **staging** (נתוני דמה) מתעדכנת אוטומטית אחרי כל מיזוג ל-`main` שעבר CI, ו-**production** עולה רק ידנית (Actions ← Deploy production), אחרי גיבוי ואישור סוקרת. גיבוי יומי מוצפן נשמר 30 יום, ובדיקת שחזור רצה פעם ברבעון. שגיאות נשלחות ל-Sentry.

הקמה ראשונה, נוהל עלייה, חזרה לגרסה קודמת, שחזור מגיבוי וכל הסודות: **`docs/operations.md`**.

## מייל

המערכת שולחת מיילים לבוגרות, למרכזות ולמזכירות (בקשות אישור, הודעות דחופות והסיכום היומי). כל מייל עובר דרך `notify` עם הערוץ `email`. ספק מייל עוד לא נבחר (שאלה טכנית 2), ולכן יש שני מימושים, והבחירה ביניהם רק בהגדרות:

- **`console`** (ברירת המחדל, בפיתוח ובבדיקות): שום מייל לא יוצא. המייל נכתב ללוג ונשמר בטבלה `email_outbox`, שמוצגת במסך **כלי דמו**. הבדיקות תמיד רצות עם `console`, גם אם בסביבה מוגדר אחרת.
- **`smtp`**: שליחה אמיתית דרך שרת SMTP. רק כשמגדירות במפורש `EMAIL_BACKEND=smtp`.

הקוד ב-`backend/app/services/notify.py`: הממשק `EmailProvider.send(to, subject, html, text)`, המימושים `ConsoleEmail` ו-`SmtpEmail` (במילון `PROVIDERS`), והתבנית `render_email` (HTML בעברית, מימין לשמאל, עם קישור "כניסה למערכת") ו-`render_email_text` (אותו תוכן כטקסט). כל מייל נשלח עם שני החלקים. כשהספק נכשל הפעולה לא נופלת, והמייל נרשם ב-`email_outbox` בסטטוס `failed`.

### הגדרות SMTP (משתני סביבה, ב-`backend/.env` או ב-Render)

| משתנה | ברירת מחדל | הסבר |
|---|---|---|
| `EMAIL_BACKEND` | `console` | `console` או `smtp` |
| `SMTP_HOST` | – | כתובת שרת ה-SMTP (חובה עם `smtp`) |
| `SMTP_PORT` | `587` | פורט. בדרך כלל 587 עם STARTTLS, או 465 עם `SMTP_SSL=1` |
| `SMTP_USER` | – | שם משתמשת להתחברות. ריק = בלי התחברות |
| `SMTP_PASSWORD` | – | סיסמה. סוד: רק במשתני סביבה, לא בקוד (חובה עם `smtp` ב-staging וב-production) |
| `SMTP_FROM` | `exams@example.org` | כתובת השולחת. אפשר גם `שם <כתובת>`; בלי שם מוצג "מערכת ניהול מבחנים" (חובה עם `smtp` ב-staging וב-production, לא כתובת הדוגמה) |
| `SMTP_SSL` | `0` | `1` = חיבור מוצפן מההתחלה (פורט 465) |
| `SMTP_STARTTLS` | `1` | `0` = בלי STARTTLS (רק לשרת בדיקה מקומי, למשל MailHog) |
| `FRONTEND_URL` | `http://localhost:5173` | הכתובת שהקישור במייל ובאיפוס הסיסמה מפנה אליה. שם מארח בלי סכמה (כמו שמגיע מ-Render) מקבל `https://` |

ב-staging וב-production השרת לא עולה עם `EMAIL_BACKEND=smtp` בלי `SMTP_HOST`, `SMTP_PASSWORD` ו-`SMTP_FROM`, או עם ערך לא מוכר ב-`EMAIL_BACKEND`. כדי שהמיילים לא ייכנסו לספאם צריך דומיין שולח של המוסד עם SPF ו-DKIM (שאלה פתוחה באפיון הטכנולוגי §8.1).

ב-Render (`render.yaml`) `EMAIL_BACKEND` ו-`SMTP_*` מוגדרים `sync: false`: ממלאים אותם בלוח הבקרה, וסנכרון Blueprint לא דורס אותם. ריק = `console`.

**ספק ייעודי (Brevo או SendGrid):** מוסיפות ב-`notify.py` מחלקה שיורשת מ-`EmailProvider` ומממשת `send`, רושמות אותה ב-`PROVIDERS`, ומוסיפות את השם לבדיקה ב-`config.py` (`deployment_errors`). הרבה ספקים נותנים גם SMTP, ואז מספיק למלא את המשתנים שלמעלה.

## ספק שיחות (צינתוק)

המערכת שולחת שיחות מוקלטות (הקראת טקסט) לפני מבחני השלמה, ולבוגרות. ספק אמיתי עוד לא נבחר, ולכן כרגע עובד **ספק דמה**: הוא לא מתקשר לאף אחד, רק כותב ללוג. כל שיחה מופיעה בטבלה `call_log` ובמסך **כלי דמו**.

הקוד נמצא ב-`backend/app/services/voice.py`:

- `VoiceProvider` הוא הממשק שכל ספק מממש:
  - `schedule_call(phone, message, at) → provider_ref`: מבקש מהספק להוציא שיחה למספר `phone` עם הקראת `message`, בזמן `at` (‏`None` = עכשיו). מחזיר את מזהה השיחה אצל הספק. בכישלון זורק `VoiceError`.
  - `get_status(provider_ref)`: מחזיר `scheduled`, `sent` או `failed`.
- `place_call(...)` שולחת דרך הספק הפעיל ורושמת כל שיחה ב-`call_log`: למי (טלפון ותלמידה), מתי, מה הוקרא, סטטוס, מספר ניסיונות ושגיאה.
- כשהספק נכשל, יש **ניסיון חוזר אחד**. אם גם הוא נכשל, הסטטוס הוא `failed` וכל המזכירות מקבלות התראה (אפיון טכנולוגי §5.7).

### איך מחברים ספק אמיתי

1. בודקות מול התיעוד של הספק שהוא תומך בהקראת טקסט בעברית (TTS). אם לא: הקלטה קבועה עם משתנים (מקצוע, תאריך ושעה).
2. מוסיפות ב-`voice.py` מחלקה שיורשת מ-`VoiceProvider`, עם `name` ייחודי, ומממשות את `schedule_call` ו-`get_status` מול ה-API של הספק. מפתחות גישה נקראים ממשתני סביבה, ולא נכתבים בקוד.
3. רושמות אותה במילון `PROVIDERS`.
4. מגדירות `CALLER_BACKEND=<name>` (ומפתחות הגישה) ב-`.env` או ב-Render. ברירת המחדל היא `dummy`.
5. מוסיפות בדיקה עם ספק מדומה שמחקה את התשובות של הספק, כמו ב-`backend/tests/test_voice.py`.

## מבנה

```
backend/
  app/
    models.py          כל הישויות
    security.py        התחברות והרשאות לפי תפקיד ותחום אחריות
    services/          הלוגיקה: clash (מנוע התנגשויות), events, makeup, after_exam, lifecycle, home, digest, notify, importer, kit, pdf, excel
    routers/           ה-API (‎/api/...)
    seed.py            נתוני דמו
  alembic/             מיגרציות
  tests/               pytest
  pyproject.toml       הגדרות ruff ו-mypy
frontend/src/
  pages/               מסך לכל תהליך באפיון; pages/student למסכי התלמידה
  components/          רכיבים משותפים (ובדיקות vitest לידם)
  ui.tsx, styles.css   רכיבים ועיצוב
docs/                  האפיון והמשימות
render.yaml            שתי סביבות ב-Render (staging, production)
docker-compose.yml     PostgreSQL לפיתוח מקומי
.github/workflows/     CI, פריסה, גיבוי ובדיקת שחזור
DECISIONS.md           החלטות שקיבלתי בעצמי
```
