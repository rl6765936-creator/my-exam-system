# הנחיות לעבודה על הפרויקט

- מקור האמת: `docs/spec.md` ושתי התוספות ב-`docs/`. לא מוסיפים פיצ'רים שלא מופיעים שם.
- כל החלטה עצמאית נרשמת ב-`DECISIONS.md` (מספר, נושא, החלטה, סיבה, מיקום בקוד).
- ברירות מחדל לשאלות פתוחות נמצאות רק ב-`backend/app/config.py`.
- כל חישוב ימים נעשה בימי לימודים דרך `services/school_calendar.SchoolDays`.
- כל שינוי משמעותי נרשם בהיסטוריה (`services/history.record`), וכל הודעה עוברת דרך `services/notify.notify`.
- קשר בין מודולים עובר דרך אירועי מערכת (`services/bus.py`, אפיון טכנולוגי §2.3): מודול לא כותב לטבלאות של מודול אחר. שליחה: `bus.publish(db, bus.AttendanceListApproved(event=e, results=res, actor=user))`. האזנה: `@bus.subscribe(bus.AttendanceListApproved)` על פונקציה `(db, ev)`. כל האירועים מוגדרים כמחלקות עם שדות קבועים ב-`bus.py` (`bus.ALL_EVENTS`). המאזינים רצים מיד, באותה טרנזקציה, ומאזין שנכשל מבטל את כל הפעולה. לכן לא תופסים שגיאות סביב `publish`, ולא עושים `commit` בתוך מאזין.
- הרשאות נבדקות בשרת (`security.py`), לא רק בלקוח.
- טקסט למשתמשות בעברית, בלשון נקבה.
- עיצוב: פינות חדות, מסגרות דיו 2px, צל קשה מוסט. הצבעים והגופנים ב-`frontend/src/styles.css`.
- בדיקות: `cd backend && pytest` (מסד `exam_test`). בנייה: `cd frontend && npm run build`.
