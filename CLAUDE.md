# הנחיות לעבודה על הפרויקט

- מקור האמת: `docs/spec.md` ושתי התוספות ב-`docs/`. לא מוסיפים פיצ'רים שלא מופיעים שם.
- כל החלטה עצמאית נרשמת ב-`DECISIONS.md` (מספר, נושא, החלטה, סיבה, מיקום בקוד).
- ברירות מחדל לשאלות פתוחות נמצאות רק ב-`backend/app/config.py`.
- כל חישוב ימים נעשה בימי לימודים דרך `services/school_calendar.SchoolDays`.
- כל שינוי משמעותי נרשם בהיסטוריה (`services/history.record`), וכל הודעה עוברת דרך `services/notify.notify`.
- הרשאות נבדקות בשרת (`security.py`), לא רק בלקוח.
- טקסט למשתמשות בעברית, בלשון נקבה.
- עיצוב: פינות חדות, מסגרות דיו 2px, צל קשה מוסט. הצבעים והגופנים ב-`frontend/src/styles.css`.
- בדיקות: `cd backend && pytest` (מסד `exam_test`). בנייה: `cd frontend && npm run build`.
