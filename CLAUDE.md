# הנחיות לעבודה על הפרויקט

- מקור האמת: `docs/spec.md` ושתי התוספות ב-`docs/`. לא מוסיפים פיצ'רים שלא מופיעים שם.
- איך בונים: `docs/tech-spec.md` (האפיון הטכנולוגי: ארכיטקטורה, מודל נתונים, מנועים, API, משימות רקע, הגדרות). החלטות ✅ שם מחייבות; המלצות 💬 עוד לא אושרו, ועד שיאושרו לא מחליפים ספרייה שכבר קיימת במאגר.
- ניתוח ותרשימים: `docs/uml/uml-analysis.md` (התרשימים ב-`docs/uml/media/`, המקור ב-`uml-analysis.docx`). מכונות המצבים בפרק 10 שם והכללים בפרק 12 מחייבים; ממצאי פרק 14 (F1–F14) הם המלצות עד שהצוות מחליט.
- כל החלטה עצמאית נרשמת ב-`DECISIONS.md` (מספר, נושא, החלטה, סיבה, מיקום בקוד).
- ערכים לשאלות פתוחות (⏳) וכל ערך עסקי שעלול להשתנות נמצאים בטבלת `settings` (אפיון טכנולוגי §14), ולא בקוד. קוראים אותם רק דרך שירות אחד: `services/app_settings.get("<מפתח>")`. מפתח חדש מוסיפים ל-`REGISTRY` שם (מפתח, סוג, ברירת מחדל, תיאור ומקור באפיון) ובמיגרציה שמכניסה את השורה. בעלת תפקיד-על משנה ערכים במסך "הגדרות מערכת" (`/admin/settings`). `backend/app/config.py` מיועד רק להגדרות פריסה (חיבורים, מפתחות, ספקים).
- כל חישוב ימים נעשה בימי לימודים דרך `services/school_calendar.SchoolDays` (`is_school_day`, `add(d, n)`, `between(a, b)`, `next_school_day`, `ordinal`). בשאילתת SQL אפשר לעשות JOIN על הטבלה המחושבת `school_days` (date, ordinal). שינוי בלוח המוסד רק דרך `set_period` / `replace_period` / `remove_period` / `remove_day` באותו קובץ: הן בונות מחדש את `school_days`, רושמות היסטוריה ושולחות `InstitutionCalendarChanged`.
- שבת וחג: המערכת לא פועלת (החלטה 900). `services/rest_days` (`is_rest_time`, `reopens_at`, `is_rest_day`, `last_open_day_before`) הוא המקור היחיד; ה-API נסגר ב-`rest_guard.RestTimeMiddleware`, ומשימות מתוזמנות ותור לא רצים. כל מועד שליחה חדש (צינתוק, מייל מתוזמן) מזיזים מחוץ לשבת וחג דרך `last_open_day_before`.
- כל שינוי משמעותי נרשם בהיסטוריה דרך פונקציה אחת: `services/history.record(db, "<סוג>", <מזהה>, "<פעולה>", actor=<בשם מי>, typed_by=<מי הקלידה>, old=..., new=..., reason=..., approver=...)`. בלי commit בתוכה – הרשומה נכתבת באותה טרנזקציה של השינוי. סוג ישות חדש מוסיפים ל-`ENTITY_TYPES` (ול-`can_view` אם מרכזות צריכות לראות אותו). קריאה: `GET /api/history/{סוג}/{מזהה}`, עם בדיקת הרשאה לפי סוג הישות. הטבלה: `audit_log`.
- כל הודעה עוברת דרך `services/notify.notify`.
- קשר בין מודולים עובר דרך אירועי מערכת (`services/bus.py`, אפיון טכנולוגי §2.3): מודול לא כותב לטבלאות של מודול אחר. שליחה: `bus.publish(db, bus.AttendanceListApproved(event=e, results=res, actor=user))`. האזנה: `@bus.subscribe(bus.AttendanceListApproved)` על פונקציה `(db, ev)`. כל האירועים מוגדרים כמחלקות עם שדות קבועים ב-`bus.py` (`bus.ALL_EVENTS`). המאזינים רצים מיד, באותה טרנזקציה, ומאזין שנכשל מבטל את כל הפעולה. לכן לא תופסים שגיאות סביב `publish`, ולא עושים `commit` בתוך מאזין.
- התראות: `notify(db, to, kind, title, body=None, link=None, channels=("in_app",), urgent=False, group_key=None, ref_type=None, ref_id=None, needs_action=False, action_label=None)`. `to` היא `User` או `Student` (התראה לתלמידה מגיעה לפעמון של חשבון התלמידה; בוגרת מקבלת אוטומטית אזור אישי, מייל ושיחה). ערוצים: `in_app` (פעמון ומונה), `digest` (פעמון, בלי מייל מיד; נאסף לסיכום היומי של המרכזת – `services/digest.py`, החלטות 140–145), `email`, `call`. `link` הוא הנתיב בלקוח שהפעמון פותח. `group_key` מאחד: התראה שלא נקראה, לאותה נמענת, עם אותו מפתח, מאותו יום, מתעדכנת במקום שורה חדשה, ושורת תוכן זהה לא נכפלת (למשל `event-change-<id>` לשינויים באירוע). לכמה נמענות: `notify_many`. לא כותבות ישירות לטבלת `notifications`.
- ת"ז מוצגת במסכים רק דרך `maskNationalId`, ושורות אקסל גולמיות דרך `maskRawCell` (`frontend/src/nationalId.ts`, `*****1234`). סיסמאות וקישורי איפוס לא נכתבים ללוג; מייל עם קישור אישי נשלח עם `send_email(..., sensitive=True)` (החלטות 153, 156).
- הרשאות נבדקות בשרת (`security.py`), לא רק בלקוח.
  - **הגנה על נקודת קצה חדשה:** תמיד `user: User = Depends(require_roles(Role.X, ...))` (או `STAFF` / `WORKERS`). תפקיד לא מתאים מקבל 403, ובלי התחברות 401. `super_role` (תפקיד-על) נוסף לתפקיד אחר, רואה את כל המוסד ומנהלת את המערכת, אבל **אינו** נחשב מזכירה. אישור במקום מרכזת – רק דרך `services/super_role.py`.
  - **תחום אחריות:** רשימות מסננים בשאילתה עם `scope_filter(db, user, query, subject_col=..., owner_col=...)` – מה שמחוץ לתחום פשוט לא מופיע (גם כשמבקשות במפורש מקצוע אחר: רשימה ריקה). פעולה או צפייה בפריט בודד מחוץ לתחום: 403, עם `in_scope` (צפייה) או `in_coordinator_scope` (פעולה של מרכזת המקצוע בלבד) ואז `forbid(...)`. לאירועים: `can_manage_event`. מזכירה פועלת בשם מרכזת רק אם שויכה אליה (`can_act_for` / `secretary_serves`, ואחרת `forbid(NOT_ASSIGNED)`; #412). צפייה – כל המוסד.
  - **בדיקות:** כל נקודת קצה חדשה נכנסת למטריצה ב-`backend/tests/test_permissions.py` (מי מקבלת 200 ומי 403).
  - **בלקוח:** מסך שלם נרשם ב-`ROUTE_ROLES` ועוטפים ב-`<RequireRole pattern="...">` (`frontend/src/access.tsx`); כפתור או תפריט מסתירים עם `has(...)`. זה רק הסתרה, ההגנה היא בשרת.
- לקוח: מסך חדש נרשם ב-`ROUTE_ROLES` (`frontend/src/access.tsx`) ונעטף ב-`RequireRole`; טקסטים חדשים ב-`frontend/src/texts.ts`; שגיאות בשרת בפורמט `{code, message_he, details}` (`app/errors.py`). אחרי שינוי ב-API: `cd frontend && npm run gen:api`.
- טקסט למשתמשות בעברית, בלשון נקבה.
- עיצוב: פינות חדות, מסגרות דיו 2px, צל קשה מוסט. הצבעים והגופנים ב-`frontend/src/styles.css`.
- בדיקות: `cd backend && pytest` (מסד `exam_test`). בנייה: `cd frontend && npm run build`.

## מבנה תיקיות

- `backend/app/` – השרת: `main.py` (נקודת כניסה ו-`/health`), `config.py` (הגדרות), `db.py`, `models.py` (כל הישויות), `security.py` (התחברות והרשאות), `services/` (לוגיקה עסקית, קובץ לכל נושא), `routers/` (נקודות קצה תחת `/api`), `seed.py` (נתוני דמו).
- `backend/alembic/versions/` – מיגרציות. `backend/tests/` – בדיקות pytest, קובץ `test_<נושא>.py` לכל נושא.
- `frontend/src/` – הלקוח: `pages/` (מסך לכל תהליך, `pages/student/` למסכי תלמידה), `components/` (רכיבים משותפים), `api.ts` (תקשורת עם השרת), `ui.tsx` ו-`styles.css`.
- מבנה המודולים של האפיון הטכנולוגי (§2.4) עוד לא אומץ. ראו `DECISIONS.md`, החלטה 27.

## שמות

- Python: קבצים ופונקציות ב-`snake_case`, מחלקות ב-`PascalCase`. טבלאות ברבים ב-`snake_case`.
- TypeScript: רכיבים וקבצי מסכים ב-`PascalCase.tsx`, שאר הקבצים ב-`camelCase.ts`. בדיקה ליד הקובץ: `X.test.tsx`.
- ענף לכל משימה: `task/<מספר>-<שם-קצר>`. PR עם `Closes #<issue>`.

## בדיקות, לינט וטיפוסים (כמו ב-CI)

```bash
docker compose up -d                 # PostgreSQL עם המסדים exam ו-exam_test
cd backend
pip install -r requirements-dev.txt
ruff check . && mypy                 # לינט וטיפוסים (הגדרות ב-pyproject.toml)
pytest -q                            # מסד אחר: TEST_DATABASE_URL=postgresql+psycopg://...
cd ../frontend
npm ci
npm run lint && npm run typecheck && npm test && npm run build
```

כל כלל עסקי מקבל לפחות בדיקה אחת, וכל נקודת קצה חדשה נבדקת לכל תפקיד (מי מורשית ומי מקבלת 403).

## הוספת מיגרציה

1. משנים את המודל ב-`backend/app/models.py`.
2. `cd backend && alembic revision --autogenerate -m "תיאור קצר באנגלית"`.
3. בודקות את הקובץ שנוצר ב-`alembic/versions/` (במיוחד `downgrade`), ומתקנות ידנית אם צריך.
4. `alembic upgrade head && alembic check && alembic downgrade -1 && alembic upgrade head` – המיגרציה עוברת קדימה ואחורה ותואמת למודלים.
5. ראש מיגרציות אחד בלבד. אם שתי משימות הוסיפו מיגרציה במקביל: `alembic merge heads`.
## ייבוא אקסל: הגדרת תבנית ייבוא חדשה (אפיון טכנולוגי §9)

רכיב ייבוא אחד לכל המערכת: `services/importer.py`. כל סוג ייבוא הוא "תבנית": מחלקה שיורשת מ-`Template` ונרשמת ב-`@register`.

```python
@register
class QuizTemplate(Template):
    kind = "quiz"                       # הערך שנשלח בשדה kind
    title = "בחנים"                     # כותרת בעברית (מסך, תור, היסטוריה)
    columns = ["ת\"ז", "פריט", "תאריך"]  # עמודות חובה; עמודה חסרה = 400
    queue_unknown = True                # שורה שלא זוהתה: לתור המזכירות (False = שגיאה)
    can_commit = True                   # False = תצוגה מקדימה בלבד (כמו תבנית הדוגמה students)
    check_duplicate_file = True         # False = בלי חסימה של קובץ שכבר נקלט (החלטה 130)

    def key(self, row): ...             # לזיהוי שורה כפולה. ברירת מחדל: ת"ז מנורמלת (normalize_nid)
    def classify(self, db, row, ctx):   # ("ok", data) | ("unknown", סיבה) | ("duplicate", סיבה) | ("error", סיבה). לא כותבת כלום
                                        # ctx = ה-context מהלקוח + import_id ו-uploader_id מהשרת (importer.job_ctx, החלטה 194)
        st = student_by_nid(db, row["ת\"ז"])   # תלמידה מזוהה לפי ת"ז בלבד, לא לפי שם
        ...
    def save(self, db, items, ctx, user) -> int: ...      # שמירת השורות התקינות (שלב 2)
    def resolve(self, db, row, target_id, ctx, user) -> dict: ...  # שיוך ידני מהתור. לא חובה: ברירת המחדל מציבה את ת"ז התלמידה שנבחרה, ומריצה classify ו-save. דריסה מחזירה את data
```

- **הרשאות:** מוסיפים את ה-`kind` ל-`IMPORT_ROLES` ב-`routers/ops.py` (מי מורשית לייבא), ובודקות 403 לכל תפקיד.
- **תהליך:** `POST /api/imports/preview` (שדות `kind`, `context` ו-`file`) בודק את הקובץ כמו כל העלאה (`files.read_checked_upload`: רק xlsx, עד `max_upload_mb`), מפענח ומחזיר ארבע קבוצות: `ok` (תקינות), `unknown` (לא זוהו), `duplicates` (כפולות), `errors`. שום נתון עסקי לא נכתב (רק הקובץ, `imports` ושורה ב-`import_rows` לכל שורה בקובץ). קובץ גדול מ-`import_background_kb` מפוענח ברקע (`imports.process`, התשובה `processing=true`, ואז `GET /api/imports/{id}`). `POST /api/imports/{id}/commit` שומר את התקינות בטרנזקציה אחת (בלי `commit` בתוך `save`), ו"לא זוהו" עוברות לתור. קובץ שכבר נקלט: 409 (החלטה 130). התור: `GET /api/imports/queue`, טיפול: `PATCH /api/import-rows/{id}` עם `target_id` או `reject` (החלטה 132). תבנית אקסל להורדה: `GET /api/imports/templates/<kind>.xlsx`.
- **בלקוח:** מוסיפים את הסוג ל-`KINDS` ב-`pages/Imports.tsx`. התצוגה המקדימה הגנרית היא `ImportPreview`. דוגמה לתבנית שמייבאת ממסך משלה: `pages/QuizRecords.tsx` (בחנים וצפייה, 052).
- **"כבר נקלט" ברמת השורה:** כשאותו תוכן יכול להגיע בקובץ אחר, `classify` מחזירה `("duplicate", "השורה כבר נקלטה בייבוא קודם")`, ובמסד יש אילוץ ייחודי עם `ON CONFLICT DO NOTHING` ב-`save` (החלטה 191, `after_exam._QuizBase`).
- **בדיקות:** קובצי אקסל קטנים ב-`backend/tests/fixtures/` (נוצרים מחדש עם `python tests/fixtures/make_fixtures.py`), והבדיקות ב-`tests/test_import.py`.
## ספק חדש ל"בקשות ממתינות" (מסך הבית של המרכזת)

כל סוג בקשה שממתינה למרכזת (אישור התנגשות, זכאות, בקשת דחייה, אישור רשימה...) הוא "ספק" ב-`backend/app/services/home.py`. המסך, מונה התפריט והסיכום היומי אוספים מכל הספקים הרשומים.

```python
@register_provider("postpone", "בקשת דחייה")          # סוג (מפתח באנגלית) ושם הקבוצה בעברית
def p_postpone(db, user, ids):                         # ids = המרכזת ומי שהיא מחליפה (acting_ids)
    return [_item("postpone", r.id, "כותרת", "שורת משנה", urgent=r.urgent, due=r.due_at,
                  link=f"/events/{e.id}", actions=["approve", "reject"]) for r in ...]
```

- הפונקציה מחזירה רק פריטים בתחום של `ids` (תחום אחריות), ולא משנה נתונים.
- `urgent=True` או `due` בעוד פחות מ-24 שעות – הפריט דחוף. `group_items` מקבץ לפי סוג, עם מונה, והדחופות ראשונות.
- בלקוח: אייקון ושם לסוג ב-`TYPE_ICON` / `TYPE_LABEL` (`frontend/src/pages/CoordinatorHome.tsx`), ופעולות חדשות ב-`ActionItem`. בלי זה מוצג השם מהשרת.
- בדיקה: ספק דוגמה ב-`backend/tests/test_pending_requests.py` (`register_provider` בפיקסצ'ר ו-`unregister_provider` בסוף).

## משימות רקע ומשימות מתוזמנות (אפיון טכנולוגי §6)

- הן רצות בתהליך Worker נפרד מאותו קוד: `cd backend && python -m app.worker` (ב-Docker Compose: השירות `worker` ב-`docker-compose.override.yml`). המתזמן: APScheduler (החלטה 54).
- התשתית: `services/jobs.py`. המשימות עצמן: `app/tasks.py`. כל ריצה נרשמת בטבלה `job_runs` (סטטוס, תוצאה, שגיאה, זמנים).
- **משימה מתוזמנת חדשה:** ב-`app/tasks.py`, בלי מספר בקוד: שעה עסקית מטבלת `settings` (פונקציה שמחזירה `time`, נקראת מחדש בכל תזמון), ותדירות טכנית מ-`config.py`. שינוי של `jobs.daily_time` במסך ההגדרות מתזמן מחדש את המשימות היומיות בלי הפעלה מחדש (`worker.watch_settings`). הסיכום היומי (`digest.daily`) רץ כל כמה דקות ושולח לכל מרכזת בשעה שלה (הגדרה אישית ב-`services/coordinator_prefs`, או `digest.send_time`; החלטות 565–566):

  ```python
  @job("makeups.missing_forms", daily_at=daily_jobs_time)   # או every_minutes=settings.xxx
  def missing_forms(db):
      ...                      # בלי db.commit() חובה – התשתית עושה commit בסוף, ו-rollback בכישלון
      return {"notified": n}  # התוצאה נשמרת ב-job_runs (JSON)
  ```

- **משימה לפי דרישה (תור):** `@job("imports.process")` בלי תזמון, עם פרמטרים: `def process(db, import_id): ...`. מוסיפים לתור מתוך פעולה: `jobs.enqueue(db, "imports.process", import_id=imp.id)` – נכנסת לתור רק אם הפעולה עשתה commit, וה-Worker מריץ אותה תוך כמה שניות.
- **משימה שמפיקה קובץ למשתמשת (דוגמה: `pdf.session_kit`, M5):** נקודת POST מכניסה לתור עם `user_id` ב-payload ומחזירה מיד; המשימה שומרת את הקובץ עם `files.store_bytes` על שם מי שביקשה ומחזירה `{"file_id": ...}`; נקודת GET קוראת את הריצה האחרונה מ-`job_runs` (`routers/makeup_sessions._kit_run`), והלקוח שואל עד שהיא מוכנה ומוריד דרך `/files/{id}/url` (`components/SessionResults.tsx`).
- **אידמפוטנטיות:** משימה חייבת להיות בטוחה להרצה חוזרת (למשל לבדוק `group_key` לפני הודעה). בנוסף, משימה יומית מתוזמנת רצה בהצלחה פעם אחת ביום, שתי ריצות של אותה משימה לא רצות במקביל, וכשה-Worker עולה הוא משלים משימה יומית שהשעה שלה עברה היום (`catch_up`).
- **הרצה ידנית:** `python -m app.worker list` · `python -m app.worker run digest.daily --at 2026-12-16T07:00` (שעון מזויף) · `python -m app.worker queue`.
- **בבדיקות:** `jobs.run_job("name", at=datetime(...))` מריץ עם שעון מזויף ומחזיר את רשומת הריצה (`status`, `result`, `error`); `jobs.run_queued()` מריץ את התור. כדי לא להריץ משימות אמיתיות על נתוני הדמו: `monkeypatch.setattr(jobs, "_registry", {})` ורישום משימת בדיקה. דוגמאות: `tests/test_jobs.py`.

## צינתוק לפני מבחן השלמה (M6, #159)

- הכול ב-`services/voice_calls.py` (ישות `VoiceCall`, פריט לכל מבחן `VoiceCallItem`); שליחה דרך הספק ב-`services/voice.py` (`place_call`). שיבוץ בקשה קורא ל-`schedule_call`; שינוי או ביטול של שיבוץ, בקשה או חובה – `cancel_calls_for` ו-`bus.DutyClosed`. צינתוק אחד ביום לתלמידה: מבחן מצטרף לשיחה מתוכננת רק כשהיא יוצאת באותו יום (ואז ברגע המוקדם, בוקר גובר); ביום אחר – שיחה נפרדת (החלטות 1101, 1105). מועד השליחה בפועל רק דרך `send_at` (שבת וחג ← שעה אחרי `rest.end_time`, `voice.after_rest_delay_minutes`; אחרי חצות – 07:00 למחרת, החלטות 1100, 1107); צינתוק שהוחמץ יוצא ברגע שאפשר בין `voice.window_start` לחצות, כל עוד המבחן לא התחיל (1103, 1106).
- משימות: `voice.plan_tomorrow` (שעה `voice.plan_time`: התראה למרכזות עם כפתור ביטול, וצינתוק סוף שנה) ו-`voice.dispatch` (כל כמה דקות, בשעות `voice.send_time` / `voice.morning_send_time`). ערכים עסקיים (שעות, מכסה `voice.daily_limit`) רק בהגדרות.
- ביטול: `POST /voice-calls/{id}/cancel` (מרכזת המבחן לפי `item_coordinator`, כמו מי שמקבלת את ההתראה; החלטה 922); `GET /voice-calls`. התלמידה לא בוחרת ולא מקבלת הודעה על ביטול. בבדיקות: ספק מדומה דרך `voice.PROVIDERS` ושעון מזויף `clock.frozen` (`tests/test_voice_calls.py`).
