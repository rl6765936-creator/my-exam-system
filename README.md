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

צריך: Python 3.12 ומעלה, Node 20 ומעלה, ו-PostgreSQL.

```bash
# 1. מסד נתונים (פעם אחת)
createuser -s exam && psql -c "ALTER USER exam PASSWORD 'exam'" && createdb -O exam exam

# 2. שרת
cd backend
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env            # אפשר להשאיר כמו שהוא
alembic upgrade head
python -m app.seed              # נתוני דמו (רק אם המסד ריק). --reset בונה הכול מחדש
uvicorn app.main:app --reload   # http://localhost:8000

# 3. לקוח (בחלון נוסף)
cd frontend
npm install
npm run dev                     # http://localhost:5173
```

בדיקות: `cd backend && pytest` (צריך מסד נפרד בשם `exam_test`: `createdb -O exam exam_test`).

## משתמשות הדמו

הסיסמה של כולן: `demo1234` (או מה שהוגדר ב-`SEED_PASSWORD`). במסך הכניסה יש כפתורים שנכנסים בלחיצה.

| שם משתמשת | מי | מה כדאי לנסות |
|---|---|---|
| `miriam` | מרים, מרכזת חינוך מיוחד | מסך הבית: בקשת אישור, רשימת נוכחות, זכאות, טיוטה ובקשת דחייה שמחכות לה |
| `chana` | חנה, מרכזת מחשבים וגרפיקה | לקבוע מבחן ב-22.12 ולראות התנגשות, חלופות ובקשת אישור |
| `esther` | אסתר, מרכזת אנגלית וגם מזכירה | אירוע שנוצר בשמה על ידי המזכירה |
| `dvora` | דבורה, מרכזת גננות | אירוע שיובא מהלוח |
| `bracha`, `pessi` | ברכה ופסי, אחראיות קודש | אירועים לכיתות אם ולכל המוסד, בעלות משותפת |
| `sara` | שרה, מזכירה | "מה מחכה לי היום", אישור שיבוצים, מועדי השלמה, ערכת PDF, ייבוא |
| `rivka`, `leah` | מזכירות-על | ניהול משתמשות, מקצועות והעברת מקצוע |
| `hanhala` | הנהלה | צפייה בלוח, דוח חוסרים וחובות, הערות למרכזות |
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

## העלאה ל-Render, צעד אחר צעד

הקובץ `render.yaml` מגדיר הכול: מסד PostgreSQL, שירות לשרת ואתר סטטי ללקוח.

1. נכנסים ל-[dashboard.render.com](https://dashboard.render.com) ומתחברים עם GitHub.
2. לוחצים **New** ← **Blueprint**.
3. בוחרים את המאגר `my-exam-system` (אם הוא לא מופיע: **Configure account** ומאשרים ל-Render גישה אליו).
4. Render קורא את `render.yaml` ומציג שלושה רכיבים: `exam-db`, `exam-api`, `exam-web`. לוחצים **Apply**.
5. מחכים שהבנייה תסתיים (כמה דקות). השרת מריץ בעצמו את המיגרציות ואת נתוני הדמו.
6. פותחים את הכתובת של `exam-web` (משהו כמו `https://exam-web.onrender.com`) ונכנסים עם אחת ממשתמשות הדמו.

הערות:
- המשתנים `JWT_SECRET` ו-`DATABASE_URL` נוצרים אוטומטית. אין סיסמאות בקוד.
- אפשר לקבוע סיסמה אחרת למשתמשות הדמו במשתנה `SEED_PASSWORD` של `exam-api`, לפני הפריסה הראשונה.
- בתוכנית החינמית השרת "נרדם" אחרי זמן בלי שימוש, והכניסה הראשונה לוקחת כחצי דקה. גם קבצים שמעלים נמחקים כשהשרת מופעל מחדש.
- כל המשתנים מתוארים ב-`.env.example`.

## ספק שיחות (צינתוק)

הספק האמיתי עוד לא נבחר (אפיון טכנולוגי §8.2, שאלה טכנית 1). עד אז המערכת עובדת עם **מתאם דמה**: שום שיחה לא יוצאת, כל שיחה נכתבת ללוג השרת ולטבלה `call_log`, ומוצגת במסך **כלי דמו**.

**איך זה בנוי:**
- `backend/app/integrations/voice.py` – הממשק `VoiceProvider` עם שתי פעולות:
  - `schedule_call(phone, message, at) -> provider_ref` – תזמון שיחה מוקלטת: מספר, טקסט להקראה ושעה (שעון ישראל). מחזיר את המזהה של השיחה אצל הספק. אם הספק דחה את הבקשה או לא זמין, זורק `VoiceProviderError`.
  - `get_status(provider_ref)` – מחזיר `queued` (עוד לא ידוע), `sent` (נמסרה) או `failed` (נכשלה).
  - `DummyVoiceProvider` – מימוש הדמה, משמש בפיתוח ובבדיקות.
- `backend/app/services/voice.py` – כל השאר, בלי קשר לספק: רישום ב-`call_log` (למי, מתי, מה, סטטוס, ניסיונות), ניסיון חוזר אחד אחרי כישלון (`voice_retries` ב-`config.py`), ואז סטטוס `failed`, רישום בהיסטוריה והתראה לכל המזכירות. שיחות שנשארו `queued` נבדקות שוב כל 30 דקות (`refresh_calls`).
- כל שליחה במערכת עוברת דרך `services/voice.place_call` (צינתוק לפני מבחן השלמה, וערוץ `call` של `notify` לבוגרות).

**מה נדרש מספק אמיתי:**
1. API לתזמון שיחה יוצאת למספר ישראלי בשעה מסוימת (או שליחה מיידית, ואז התזמון נשאר אצלנו).
2. הקראה של טקסט בעברית (TTS) באיכות סבירה. אם אין: הקלטה קבועה עם משתנים (מקצוע, תאריך, שעה).
3. מזהה לכל שיחה ובדיקת סטטוס לפיו (או webhook), כדי לדעת אם נמסרה.
4. חשבון עם מפתח API. המפתח נשמר רק במשתנה סביבה, לא בקוד.

**איך מחברים:**
1. כותבים מחלקה חדשה ב-`integrations/voice.py` שיורשת מ-`VoiceProvider`, עם `name` משלה, ומממשת את שתי הפעולות מול ה-API של הספק. כל שגיאה של הספק הופכת ל-`VoiceProviderError`.
2. מוסיפים ל-`config.py` את משתני הסביבה של הספק (למשל `VOICE_API_KEY`), ומתעדים אותם ב-`.env.example`.
3. ב-`get_provider()` מחזירים את המחלקה החדשה כש-`CALLER_BACKEND` שווה לשם שלה.
4. בסביבה האמיתית מגדירים `CALLER_BACKEND=<שם הספק>`. בפיתוח ובבדיקות נשארים עם `dummy`.
5. מוסיפים בדיקות למחלקה החדשה עם תשובות מדומות של ה-API (בלי לחייג באמת). את הבדיקות של ניסיון חוזר ודיווח לא צריך לכתוב מחדש: הן ב-`tests/test_voice.py`.

## מבנה

```
backend/
  app/
    models.py          כל הישויות
    security.py        התחברות והרשאות לפי תפקיד ותחום אחריות
    integrations/      מתאמים לספקים חיצוניים (voice: ספק שיחות)
    services/          הלוגיקה: clash (מנוע התנגשויות), events, makeup, after_exam, lifecycle, home, digest, notify, importer, kit
    routers/           ה-API (‎/api/...)
    seed.py            נתוני דמו
  alembic/             מיגרציות
  tests/               pytest
frontend/src/
  pages/               מסך לכל תהליך באפיון; pages/student למסכי התלמידה
  ui.tsx, styles.css   רכיבים ועיצוב
docs/                  האפיון והמשימות
render.yaml            פריסה ל-Render
DECISIONS.md           החלטות שקיבלתי בעצמי
```
