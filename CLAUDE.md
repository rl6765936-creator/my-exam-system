# הנחיות לעבודה על הפרויקט

- מקור האמת: `docs/spec.md` ושתי התוספות ב-`docs/`. לא מוסיפים פיצ'רים שלא מופיעים שם.
- איך בונים: `docs/tech-spec.md` (האפיון הטכנולוגי: ארכיטקטורה, מודל נתונים, מנועים, API, משימות רקע, הגדרות). החלטות ✅ שם מחייבות; המלצות 💬 עוד לא אושרו, ועד שיאושרו לא מחליפים ספרייה שכבר קיימת במאגר.
- ניתוח ותרשימים: `docs/uml/uml-analysis.md` (התרשימים ב-`docs/uml/media/`, המקור ב-`uml-analysis.docx`). מכונות המצבים בפרק 10 שם והכללים בפרק 12 מחייבים; ממצאי פרק 14 (F1–F14) הם המלצות עד שהצוות מחליט.
- כל החלטה עצמאית נרשמת ב-`DECISIONS.md` (מספר, נושא, החלטה, סיבה, מיקום בקוד).
- ברירות מחדל לשאלות פתוחות נמצאות רק ב-`backend/app/config.py`.
- כל חישוב ימים נעשה בימי לימודים דרך `services/school_calendar.SchoolDays`.
- כל שינוי משמעותי נרשם בהיסטוריה (`services/history.record`), וכל הודעה עוברת דרך `services/notify.notify`.
- הרשאות נבדקות בשרת (`security.py`), לא רק בלקוח.
- לקוח: מסך חדש נרשם ב-`ROUTE_ROLES` (`frontend/src/access.tsx`) ונעטף ב-`RequireRole`; טקסטים חדשים ב-`frontend/src/texts.ts`; שגיאות בשרת בפורמט `{code, message_he, details}` (`app/errors.py`). אחרי שינוי ב-API: `cd frontend && npm run gen:api`.
- טקסט למשתמשות בעברית, בלשון נקבה.
- עיצוב: פינות חדות, מסגרות דיו 2px, צל קשה מוסט. הצבעים והגופנים ב-`frontend/src/styles.css`.
- בדיקות: `cd backend && pytest` (מסד `exam_test`). בנייה: `cd frontend && npm run build`.
