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

### PDF ואקסל: תלויות מערכת

הפקת PDF (`backend/app/services/pdf.py`) וייצוא לאקסל (`backend/app/services/excel.py`) עובדים עם ספריות Python בלבד: reportlab, python-bidi ו-pypdf ל-PDF, ו-openpyxl לאקסל. כולן מותקנות ב-`pip install -r requirements.txt`, ו**אין צורך בחבילות מערכת** (לא ב-Linux, לא ב-Windows/Mac ולא ב-Docker או ב-Render).

- הגופן העברי (DejaVu Sans) נמצא בקוד, ב-`backend/app/assets/DejaVuSans.ttf`, ומוטמע בכל PDF. אין צורך להתקין גופנים במחשב או בשרת.
- ב-Docker: אפשר להשתמש בתמונה הרגילה `python:3.13-slim` בלי `apt-get` נוסף.
- WeasyPrint היא רק המלצה באפיון הטכנולוגי (💬) ולא נבחרה (ראו `DECISIONS.md`, החלטה 66). אם תאושר בעתיד, היא תצטרך חבילות מערכת (Pango ו-HarfBuzz; בדביאן/אובונטו: `apt-get install -y libpango-1.0-0 libpangoft2-1.0-0 libharfbuzz0b fonts-dejavu-core`), ואז יש להוסיף אותן כאן וב-Dockerfile.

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
    services/          הלוגיקה: clash (מנוע התנגשויות), events, makeup, after_exam, lifecycle, home, digest, notify, importer, kit, pdf, excel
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
