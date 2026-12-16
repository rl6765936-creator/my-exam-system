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

בדיקות הלקוח: `cd frontend && npm test` (vitest).

### טיפוסים מה-API (OpenAPI)

הלקוח משתמש בטיפוסי TypeScript שנוצרים מה-OpenAPI של השרת. אחרי כל שינוי בנקודת קצה או במודל קלט/פלט:

```bash
cd frontend
npm run gen:api     # מייצא את backend ל-openapi.json, ומייצר ממנו src/generated/api-schema.ts
```

לא צריך שרת רץ או מסד. צריך את סביבת ה-Python של `backend` פעילה (הפקודה מריצה `python -m app.openapi_export`). את שני הקבצים שנוצרו מכניסים ל-commit. אם שכחת, הבדיקה `test_frontend_openapi_is_in_sync` בשרת תיכשל.

שגיאות מהשרת מגיעות תמיד בפורמט `{code, message_he, details}`, והלקוח מציג את `message_he` (ראו `backend/app/errors.py` ו-`frontend/src/api.ts`).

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

## מבנה

```
backend/
  app/
    models.py          כל הישויות
    security.py        התחברות והרשאות לפי תפקיד ותחום אחריות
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
