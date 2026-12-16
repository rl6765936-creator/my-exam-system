# הנחיות לעבודה על הפרויקט

- מקור האמת: `docs/spec.md` ושתי התוספות ב-`docs/`. לא מוסיפים פיצ'רים שלא מופיעים שם.
- איך בונים: `docs/tech-spec.md` (האפיון הטכנולוגי: ארכיטקטורה, מודל נתונים, מנועים, API, משימות רקע, הגדרות). החלטות ✅ שם מחייבות; המלצות 💬 עוד לא אושרו, ועד שיאושרו לא מחליפים ספרייה שכבר קיימת במאגר.
- ניתוח ותרשימים: `docs/uml/uml-analysis.md` (התרשימים ב-`docs/uml/media/`, המקור ב-`uml-analysis.docx`). מכונות המצבים בפרק 10 שם והכללים בפרק 12 מחייבים; ממצאי פרק 14 (F1–F14) הם המלצות עד שהצוות מחליט.
- כל החלטה עצמאית נרשמת ב-`DECISIONS.md` (מספר, נושא, החלטה, סיבה, מיקום בקוד).
- ברירות מחדל לשאלות פתוחות נמצאות רק ב-`backend/app/config.py`.
- כל חישוב ימים נעשה בימי לימודים דרך `services/school_calendar.SchoolDays`.
- כל שינוי משמעותי נרשם בהיסטוריה (`services/history.record`), וכל הודעה עוברת דרך `services/notify.notify`.
- הרשאות נבדקות בשרת (`security.py`), לא רק בלקוח.
- טקסט למשתמשות בעברית, בלשון נקבה.
- עיצוב: פינות חדות, מסגרות דיו 2px, צל קשה מוסט. הצבעים והגופנים ב-`frontend/src/styles.css`.
- בדיקות: `cd backend && pytest` (מסד `exam_test`). בנייה: `cd frontend && npm run build`.

## משימות רקע ומשימות מתוזמנות (אפיון טכנולוגי §6)

- הן רצות בתהליך Worker נפרד מאותו קוד: `cd backend && python -m app.worker` (ב-Docker Compose: השירות `worker` ב-`docker-compose.override.yml`). המתזמן: APScheduler (החלטה 61).
- התשתית: `services/jobs.py`. המשימות עצמן: `app/tasks.py`. כל ריצה נרשמת בטבלה `job_runs` (סטטוס, תוצאה, שגיאה, זמנים).
- **משימה מתוזמנת חדשה:** ב-`app/tasks.py`, עם התזמון מתוך `config.py` (לא מספר בקוד):

  ```python
  @job("makeups.missing_forms", daily_at=time(settings.digest_hour, 0))   # או every_minutes=settings.xxx
  def missing_forms(db):
      ...                      # בלי db.commit() חובה – התשתית עושה commit בסוף, ו-rollback בכישלון
      return {"notified": n}  # התוצאה נשמרת ב-job_runs (JSON)
  ```

- **משימה לפי דרישה (תור):** `@job("imports.process")` בלי תזמון, עם פרמטרים: `def process(db, import_id): ...`. מוסיפים לתור מתוך פעולה: `jobs.enqueue(db, "imports.process", import_id=imp.id)` – נכנסת לתור רק אם הפעולה עשתה commit, וה-Worker מריץ אותה תוך כמה שניות.
- **אידמפוטנטיות:** משימה חייבת להיות בטוחה להרצה חוזרת (למשל לבדוק `group_key` לפני הודעה). בנוסף, משימה יומית מתוזמנת רצה בהצלחה פעם אחת ביום, שתי ריצות של אותה משימה לא רצות במקביל, וכשה-Worker עולה הוא משלים משימה יומית שהשעה שלה עברה היום (`catch_up`).
- **הרצה ידנית:** `python -m app.worker list` · `python -m app.worker run digest.daily --at 2026-12-16T07:00` (שעון מזויף) · `python -m app.worker queue`.
- **בבדיקות:** `jobs.run_job("name", at=datetime(...))` מריץ עם שעון מזויף ומחזיר את רשומת הריצה (`status`, `result`, `error`); `jobs.run_queued()` מריץ את התור. כדי לא להריץ משימות אמיתיות על נתוני הדמו: `monkeypatch.setattr(jobs, "_registry", {})` ורישום משימת בדיקה. דוגמאות: `tests/test_jobs.py`.
