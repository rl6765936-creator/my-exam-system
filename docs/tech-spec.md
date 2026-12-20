# אפיון טכנולוגי – מערכת ניהול מבחנים

- **גרסה:** טיוטה 1.0, 16.12.2026
- **מקור:** "אפיון מאוחד - מערכת ניהול מבחנים" (להלן: **האפיון העסקי**). הפניות בצורה "עסקי §8.1" הן לסעיפים שם.
- **מה המסמך עושה:** מתרגם את האפיון העסקי להחלטות בנייה: טכנולוגיות, ארכיטקטורה, מודל נתונים, מנועי חישוב, API, ממשק, תשתיות ומשימות טכניות.
- **מה המסמך לא עושה:** לא משנה החלטות עסקיות. כל ⏳ ו-🔶 מהאפיון העסקי נשארים פתוחים, והמערכת נבנית כך שאפשר יהיה לקבוע אותם בהגדרות בלי שינוי קוד (פרק 14).
- **סימונים:**
  - ✅ החלטה טכנית
  - 💬 המלצה טכנית שלא נדונה, וצריך לאשר
  - ⏳ תלוי בתשובת המרכזות
  - ❓ שאלה טכנית פתוחה

---

## 1. סיכום ההחלטות הטכנולוגיות

| נושא | החלטה | סטטוס |
|---|---|---|
| שרת | Python עם FastAPI. SQLAlchemy 2 לגישה לנתונים, Alembic לשינויים במבנה | ✅ |
| לקוח | React עם TypeScript, בנייה עם Vite | ✅ |
| מסד נתונים | PostgreSQL | ✅ |
| אירוח | ענן מנוהל. הצעה: Render (שרת, worker, מסד נתונים מנוהל, cron) | ✅ ענן / 💬 Render |
| התחברות | שם משתמש וסיסמה. תלמידה – ת"ז; צוות – מייל | ✅ |
| צינתוק | ספק ישראלי עם API, דרך שכבת מתאם (adapter) | ✅ סוג / ❓ ספק |
| מייל | שירות מייל ייעודי (למשל Brevo או SendGrid), דרך מתאם | ✅ סוג / ❓ ספק |
| מבנה קוד | מאגר אחד (monorepo), שרת אחד מחולק למודולים לפי נושא | ✅ |
| היקף | 1,000+ תלמידות | ✅ |
| משימות רקע | תור משימות מבוסס PostgreSQL (procrastinate), בלי Redis | 💬 |
| קבצים | אחסון קבצים תואם S3 (למשל Cloudflare R2) | 💬 |
| PDF | WeasyPrint (HTML ל-PDF, תומך בעברית מימין לשמאל) | 💬 |
| אקסל | openpyxl לקריאה ולכתיבה | 💬 |
| ממשק | MUI עם תמיכה בכיוון RTL, FullCalendar ללוחות | 💬 |

---

## 2. ארכיטקטורה

### 2.1 תמונה כללית ✅

**מונולית מודולרי:** שרת FastAPI אחד, מסד נתונים אחד, וכל נושא עסקי הוא מודול עם גבולות ברורים. שישה מפתחים עובדים במקביל בלי לנהל כמה שרתים.

| רכיב | תפקיד |
|---|---|
| **Web (React)** | אפליקציית דפדפן אחת, עם אזורים לפי תפקיד: מרכזת, מזכירות, תלמידה |
| **API (FastAPI)** | כל הלוגיקה העסקית. REST תחת `/api/v1` |
| **Worker** | אותו קוד שרת, רץ כתהליך נפרד: משימות מתוזמנות (סיכום יומי, פקיעת זמני אישור, צינתוקים) ועבודות כבדות (ייבוא, PDF) |
| **PostgreSQL** | הנתונים, וגם תור המשימות של ה-Worker |
| **אחסון קבצים** | טפסי מבחן, קבצי ייבוא, ערכות PDF |
| **ספקים חיצוניים** | מייל, צינתוק |

### 2.2 מודולים בשרת ✅

| מודול | אחריות | מקור בעסקי |
|---|---|---|
| `core` | משתמשות, תפקידים, הרשאות, תלמידות, כיתות אם, התמחויות, שיוכים | §4, SH-01 |
| `calendar` | לוח השנה של המוסד, ימי לימודים | §8.3 |
| `events` | אירועים, משתתפות, טיוטות, לוח מרכזי, ייבוא Google Sheets | §5.1 |
| `conflicts` | מנוע התנגשויות ועומס, מועדים חלופיים | §8.1 |
| `approvals` | בקשות אישור על התנגשות, זמינות ומחליפה, שרשרת החלפות | §8.2, §6.1.2 |
| `changes` | שינוי תאריך, ביטול, שינוי רשימה | §6.1.1–6.1.3 |
| `postponements` | בקשות דחייה של תלמידות | §6.1.4, §6.2.1 |
| `attendance` | נוכחות ותוצאות, אישור רשימה, בחנים וצפייה, חוסרים, סף, זימון | §6.1.5–6.1.8 |
| `makeups` | חובות, בקשות השלמה, מועדים, שיבוץ, תוצאות, צינתוק | §7 |
| `graduates` | בוגרות, תזכורת חצי-שנתית, תעודה | §7.1.9, §7.2.5 |
| `notifications` | התראות, סיכום יומי, ערוצים | §8.5, §11 |
| `imports` | תשתית ייבוא אחידה: העלאה, תצוגה מקדימה, תור לטיפול | §8.4 |
| `audit` | היסטוריית שינויים | §8.6 |
| `files` | העלאה והורדה של קבצים | SH-05 |
| `settings` | ערכים שניתנים להגדרה (פרק 14) | – |

**כללי גבולות:**
- מודול לא כותב ישירות לטבלאות של מודול אחר. הוא קורא לשירות שלו, או שולח **אירוע מערכת** (2.3).
- `conflicts`, `notifications`, `audit` ו-`calendar` הם שירותים משותפים שכל המודולים משתמשים בהם.

### 2.3 אירועי מערכת בין מודולים ✅

הקשרים בין הנושאים עוברים דרך אירועי מערכת פנימיים (בתוך אותו תהליך, באותה טרנזקציה), כדי שהמודולים לא יהיו כרוכים זה בזה:

| אירוע מערכת | נשלח מ | מי מאזין | מה קורה |
|---|---|---|---|
| `EventPublished` | events | notifications | התראה לתלמידות המשתתפות (חוץ מייבוא) |
| `AttendanceListApproved` | attendance | makeups | יצירת חובה לכל "נעדרה" / "לא עברה" (🔶 עסקי §12 #1) |
| `AttendanceStatusCorrected` | attendance | makeups | ביטול החובה וכל מה שתלוי בה (עסקי §12 #3) |
| `PostponementApproved` | postponements | makeups, attendance | חובה בעילה "דחייה מאושרת" עם זכאות מאושרת; סימון "נדחה באישור" |
| `PostponementCancelled` | changes | attendance | בקשת דחייה שאושרה בוטלה כי המבחן זז לתאריך אחר: "נדחה באישור" חוזר ל"טרם הוזן" (FIX16, החלטה 950) |
| `EventDateChanged` / `EventCancelled` | changes | conflicts, notifications, makeups | בדיקה מחדש, התראות |
| `InstitutionCalendarChanged` | calendar | conflicts | חישוב מחדש של ימים חסומים והתנגשויות |
| `GroupMembershipChanged` | core | events | עדכון משתתפות באירועים עתידיים |
| `MakeupResultEntered` | makeups | attendance | סימון "הושלם" בדוח החוסרים |
| `DutyClosed` | makeups | graduates | בדיקה אם לבוגרת נסגרו כל החובות |

### 2.4 מבנה המאגר ✅

```
exam-system/
  backend/
    app/
      main.py
      config.py
      db/                # connection, base models
      modules/
        core/  calendar/  events/  conflicts/  approvals/
        changes/  postponements/  attendance/  makeups/
        graduates/  notifications/  imports/  audit/  files/  settings/
          (each: models.py, schemas.py, service.py, router.py, events.py, tests/)
      jobs/              # background jobs & schedules
      integrations/      # adapters: email, voice, storage
    migrations/          # Alembic
    tests/
  frontend/
    src/
      app/               # routing, shell, permissions
      features/          # per module: events, makeups, ...
      components/        # shared components
      api/               # API client generated from OpenAPI
      i18n/              # Hebrew strings
  docs/
  .github/workflows/
```

---

## 3. משתמשות, התחברות והרשאות

### 3.1 תפקידים ✅

| תפקיד | מי | התחברות |
|---|---|---|
| `student` | תלמידה | ת"ז + סיסמה |
| `coordinator` | מרכזת מקצוע או התמחות | מייל + סיסמה |
| `coordinator` עם היקף "כיתות אם ומוסד" | ברכה שרייבר, פסי קינסטלכר | מייל + סיסמה |
| `secretary` | מזכירות | מייל + סיסמה |
| `admin` | ניהול משתמשות והגדרות | מייל + סיסמה |
| בוגרת | – | **לא מתחברת.** רשומה בלבד |

❓ מי מקבלת את תפקיד `admin`? הצעה: מזכירה אחת.

### 3.2 הרשאות לפי היקף ✅

ההרשאה נקבעת לפי **תפקיד + היקף**:
- לכל מרכזת יש רשימת **תחומי אחריות**: מקצועות, התמחויות, כיתות אם, או "כל המוסד".
- כל שאילתה של מרכזת מסוננת לפי תחומי האחריות שלה (חובות, חוסרים, רשימות, בקשות).
- תלמידה רואה רק נתונים שלה, ורק אירועים בסטטוס "מפורסם".
- מזכירות רואות את כל המוסד, חוץ מנתונים שהוגבלו במפורש (⏳ היסטוריה, שאלה 9).
- ההרשאות נאכפות **בשרת**. הלקוח רק מסתיר כפתורים.

### 3.3 התחברות ✅

| נושא | החלטה |
|---|---|
| סיסמאות | גיבוב Argon2 |
| סשן | JWT קצר (15 דק') ב-cookie מסוג httpOnly + Secure + SameSite, ו-refresh token ל-8 שעות |
| נעילה | 5 ניסיונות כושלים ← נעילה ל-15 דקות. הגבלת קצב בכתובת ההתחברות |
| סיסמה ראשונה | המזכירות יוצרות משתמשת עם סיסמה זמנית, וחובה להחליף בכניסה הראשונה |
| שכחתי סיסמה – צוות | קישור איפוס במייל, תקף לשעה |
| שכחתי סיסמה – תלמידה | 💬 המזכירות מאפסות (לתלמידות אין בהכרח מייל) |
| מחשבים משותפים | 💬 התנתקות אוטומטית אחרי 30 דקות ללא פעילות, כי התלמידות נכנסות מחדרי מחשבים |
| ת"ז | נבדקת ספרת ביקורת. מוצגת במסכים מוסתרת חלקית (`*****1234`) |

---

## 4. מודל נתונים

**מוסכמות:**
- מזהים: `id` מסוג `bigint` (identity).
- זמנים: `timestamptz` נשמר ב-UTC, ומוצג בשעון ישראל (`Asia/Jerusalem`). תאריכים בלבד: `date`.
- סטטוסים: `enum` של PostgreSQL. שמות באנגלית בקוד, תרגום לעברית בלקוח.
- כל טבלה עם `created_at`, `updated_at`, `created_by`.
- מחיקה: רק לפני פרסום. אחרי פרסום – שינוי סטטוס בלבד.

### 4.1 ליבה (`core`)

| טבלה | שדות עיקריים | הערות |
|---|---|---|
| `users` | id, role, username (ת"ז או מייל, ייחודי), password_hash, full_name, phone, email, is_active, must_change_password, last_login_at | |
| `students` | id, user_id (nullable לבוגרת), national_id (ייחודי), status (`active` / `graduate` / `left`), homeroom_class_id, graduated_at | בוגרת = `status=graduate`, בלי התחברות |
| `classes` | id, name, type (`homeroom` / `specialization`), academic_year | כיתת אם או התמחות |
| `class_memberships` | id, class_id, student_id, valid_from, valid_to | היסטוריית שיוך |
| `subjects` | id, name | מקצועות |
| `coordinator_scopes` | id, user_id, scope_type (`subject` / `class` / `institution`), subject_id, class_id | תחומי אחריות |
| `coordinator_availability` | id, user_id, unavailable_until, substitute_user_id (NOT NULL) | עסקי §8.2 #9 |

### 4.2 לוח השנה (`calendar`)

| טבלה | שדות עיקריים | הערות |
|---|---|---|
| `institution_days` | date (PK), type (`holiday` / `vacation`), name | חגים וחופשות |
| `school_days` | date (PK), ordinal (int, עולה) | **טבלה מחושבת**: כל יום לימודים ומספרו הסידורי. נבנית מחדש כש-`institution_days` משתנה |

`ordinal` מאפשר לחשב "X ימי לימודים לפני/אחרי" בחיסור פשוט (5.1).

💬 טעינה ראשונית של חגים בעזרת הספרייה `hebcal` (לוח עברי), והמזכירות מתקנות.

### 4.3 אירועים (`events`)

| טבלה | שדות עיקריים | הערות |
|---|---|---|
| `events` | id, type (`internal_exam` / `external_exam` / `submission` / `project` / `trip` / `activity` / `vacation`), title, subject_id, group_class_id, date, start_time, duration_minutes, teacher_name, description, internal_notes, prep_start_date, is_fixed, blocked_before, blocked_after (default 0), postponable, max_postpone_days, allow_advance, status, owner_coordinator_id, typed_by_user_id, source (`manual` / `import`), notify_students_on_edit | עסקי §9.1. מבחן חיצוני: `is_fixed=true`, `postponable=false` – נאכף ב-CHECK |
| `event_participants` | event_id, student_id, origin (`group` / `manual`), manually_excluded (bool) | PK כפול. המנוע עובד רק עם `manually_excluded=false` |
| `event_files` | event_id, file_id | |

סטטוס אירוע: `draft` / `pending_approval` / `published` / `rejected` / `expired` / `cancelled`.

### 4.4 אישורים ושינויים (`approvals`, `changes`)

| טבלה | שדות עיקריים | הערות |
|---|---|---|
| `approval_requests` | id, kind (`create` / `date_change` / `participants_change` / `chain`), event_id, requested_by, proposed_date, reason, is_urgent, deadline_at, reminder_sent_at, status | 48/12 שעות מההגדרות |
| `approval_votes` | id, request_id, approver_user_id, original_approver_id, decision (`pending` / `approved` / `rejected`), comment, decided_at, recorded_by_user_id | `recorded_by` שונה מהמאשרת אם המזכירות רשמה בשמה (⏳ שאלה 10) |
| `chain_steps` | id, request_id, step_no, event_id, from_date, to_date | עד 2 החלפות (הגדרה) |
| `event_changes` | id, event_id, change_type (`date` / `cancel` / `participants` / `details`), old_value (jsonb), new_value (jsonb), reason, approval_request_id | בסיס ל"הוזז" ולדוח השינויים |

### 4.5 דחיות ונוכחות (`postponements`, `attendance`)

| טבלה | שדות עיקריים | הערות |
|---|---|---|
| `postponement_reasons` | id, label, is_active | ⏳ הרשימה מהמרכזות |
| `postponement_requests` | id, event_id, student_id, reason_id, status (`pending` / `approved` / `rejected` / `cancelled`), decided_by, decision_note, decided_at | אינדקס ייחודי חלקי: בקשה פעילה אחת לכל (event, student). אין שדה מסמך |
| `exam_results` | id, event_id, student_id, attendance (`present` / `absent`), result (`pass` / `fail`), score (nullable, ⏳ שאלה 11), status (`not_entered` / `entered` / `postponed_approved`), import_row_id | |
| `result_list_approvals` | event_id (PK), approved_by, approved_at | אחרי אישור – שולחים `AttendanceListApproved` |
| `quiz_records` | id, student_id, subject_id, kind (`quiz` / `viewing`), item_name, date, present (bool), import_id | בחנים וצפייה |
| `subject_settings` | subject_id, threshold, weight_exam, weight_quiz, weight_viewing | ⏳ שאלות 4, 15 |
| `summons` | id, student_id, subject_id, status (`to_summon` / `summoned` / `held` / `closed`), meeting_at, summary | ⏳ שאלה 13 |

**החוסרים לא נשמרים כטבלה.** הם מחושבים בשאילתה (VIEW) מ-`exam_results`, `quiz_records` ו-`makeup_duties`, כדי שלא יהיו שתי גרסאות לאותה אמת.

### 4.6 השלמות ובוגרות (`makeups`, `graduates`)

| טבלה | שדות עיקריים | הערות |
|---|---|---|
| `makeup_duties` | id, student_id, original_event_id, reason (`absent` / `failed` / `postponement_approved`), subject_id, class_id, teacher_name, status (`open` / `in_progress` / `closed_passed` / `closed_manual` / `cancelled`), close_reason, closed_by | ייחודי: (student, original_event) לחובה לא מבוטלת |
| `makeup_requests` | id, duty_id, attempt_no, opened_by_user_id, batch_id, status, eligibility_by, eligibility_at, eligibility_note, session_id, placement_approved_by, placement_approved_at, result, no_show_reason, voice_timing | `batch_id` – כמה חובות שנשלחו יחד מהתלמידה (עסקי §7.2.1 #4). `voice_timing`: `2_days` / `1_day` / `morning` / `none` |
| `makeup_sessions` | id, date, start_time, status (`published` / `changed` / `cancelled` / `held` / `completed`), change_reason | מועדי השלמה |
| `makeup_session_exams` | session_id, original_event_id | אילו מבחנים נבחנים במועד |
| `makeup_forms` | original_event_id (PK), file_id, uploaded_by | טופס אחד לכל מבחן מקורי |
| `makeup_exceptions` | id, request_id, type (`third_exam_same_day`), approved_by, reason, approved_at | |
| `makeup_change_requests` | id, request_id, kind (`change` / `cancel`), reason (חובה), status, decided_by | בקשת שינוי או ביטול של שיבוץ |
| `voice_calls` | id, student_id, call_date, request_ids (array), status (`planned` / `cancelled` / `sent` / `failed`), cancelled_by, provider_ref | שיחה אחת ביום לתלמידה |
| `graduates` | student_id (PK), grad_status (`no_certificate` / `awaiting_certificate` / `certificate_received`), phone, email, certificate_at | |
| `graduate_reminders` | id, scheduled_for, status (`draft` / `sent`), sent_at | |
| `graduate_reminder_recipients` | reminder_id, student_id, removed_by_secretary (bool) | |
| `payments` | ⏳ | שאלה 21. השדה יתווסף כשיוגדר |

סטטוסי `makeup_requests`: `awaiting_eligibility` / `eligibility_rejected` / `awaiting_session_choice` / `awaiting_placement` / `placed` / `passed` / `failed` / `no_show` / `cancelled`.

### 4.7 תשתית (`notifications`, `imports`, `audit`, `files`, `settings`)

| טבלה | שדות עיקריים | הערות |
|---|---|---|
| `notifications` | id, recipient_user_id או recipient_student_id, type, payload (jsonb), link, channel (`in_app` / `email` / `voice`), priority (`urgent` / `normal`), delivery (`immediate` / `digest`), dedupe_key, created_at, read_at, sent_at | |
| `digest_runs` | id, user_id, run_date, sent_at, item_count | |
| `imports` | id, kind (`gsheet_calendar` / `attendance` / `quiz` / `viewing` / `makeup_results`), file_id, file_hash, uploaded_by, status (`preview` / `committed` / `cancelled`), counts (jsonb) | `file_hash` מזהה קובץ שנקלט פעמיים |
| `import_rows` | id, import_id, row_no, raw (jsonb), parsed (jsonb), status (`valid` / `unmatched` / `duplicate` / `error`), error, resolved_by, resolution | תור לטיפול ידני |
| `audit_log` | id, entity, entity_id, action, old (jsonb), new (jsonb), reason, approver_id, actor_user_id, typed_by_user_id, at | עסקי §8.6 |
| `files` | id, storage_key, filename, mime, size, uploaded_by | |
| `settings` | key (PK), value (jsonb), updated_by | פרק 14 |

---

## 5. מנועי חישוב

### 5.1 ימי לימודים ✅

- `school_days` מחושבת מחדש בכל שינוי ב-`institution_days`: כל התאריכים בשנה, חוץ משבתות וימים בטבלה.
- `ordinal(d)` = מספר יום הלימודים. "N ימי לימודים לפני d" = `ordinal(d) - N`.
- אירוע לא יכול לחול ביום שאינו יום לימודים (חוץ מסוג `vacation`).

### 5.2 מנוע התנגשויות ✅

**קלט:** אירוע מועמד (תאריך d, רשימת משתתפות P, ימים חסומים לפני/אחרי, סוג).
**פלט:** רשימת התנגשויות ועומסים, עם האירועים, סוג, תלמידות מושפעות והמאשרות.

**כלל:** עבור כל אירוע קיים E בסטטוס `published` או `pending_approval`, שיש לו משתתפת משותפת עם P:

| מצב | תנאי (ב-ordinal) | סוג |
|---|---|---|
| שני מבחנים באותו יום | `d = E.date` | התנגשות |
| המועמד בתוך החסימה של E | `E.ord - E.before ≤ d.ord ≤ E.ord + E.after` | התנגשות, מאשרת: בעלת E |
| E בתוך החסימה של המועמד | `d.ord - before ≤ E.ord ≤ d.ord + after` | התנגשות, מאשרת: בעלת E |
| מבחן מול הגשה / פרויקט / טיול / פעילות / מועד השלמה ששובצה אליו | אותו יום | עומס |

- טיוטות לא נבדקות ולא נספרות.
- **מימוש:** שאילתת SQL אחת עם JOIN על `event_participants` ו-`school_days`. אינדקסים: `event_participants(student_id)`, `events(date, status)`.
- **ביצועים:** כ-1,000 תלמידות, כמה אלפי אירועים בשנה, עשרות אלפי שורות משתתפות. יעד: פחות מ-200 מ"ש לבדיקה.
- **לוח עומס צבוע:** שאילתה שמחזירה לכל יום בחודש את מספר האירועים של המשתתפות ואת סוג ההתנגשות הצפוי. נקודת קצה אחת שמשמשת גם יצירה וגם שינוי מועד.

### 5.3 מועדים חלופיים ✅

1. סורקים ימי לימודים לפני ואחרי התאריך שנבחר, בחלון של ±20 ימי לימודים (הגדרה).
2. מסננים ימים שיש בהם התנגשות למשתתפת כלשהי.
3. ממיינים לפי עומס (מספר אירועים של המשתתפות באותו יום), ואחר כך לפי מרחק מהתאריך המקורי.
4. מחזירים 3 (הגדרה). אם אין – "אין תאריך פנוי בטווח".

### 5.4 שרשרת החלפות ✅

- חיפוש לרוחב (BFS) בעומק 2 לכל היותר (הגדרה; ⏳ עד 5 במקרה קריטי).
- צומת = מבחן שמתנגש. מעבר = הזזת המבחן למועד פנוי בטווח `max_postpone_days` שלו (וקדימה רק אם `allow_advance`).
- נכנסים רק מבחנים עם `postponable=true` ו-`is_fixed=false`.
- מחזיר את השרשרת הקצרה ביותר, ומתוכן את זו שמשפיעה על הכי מעט תלמידות.
- הביצוע בטרנזקציה אחת אחרי שכל המרכזות אישרו. אם מבחן בשרשרת השתנה בינתיים – השרשרת נכשלת ומחושבת מחדש.
- כשל ← הודעה עם סיבה ("גורר שינויים רבים מדי") והצעת מועדים חלופיים.

### 5.5 מחזור חיים של בקשת אישור ✅

1. נוצרת בקשה, ולכל מרכזת נפגעת נוצרת שורת `approval_votes`. אם המרכזת "לא זמינה" – השורה נוצרת על המחליפה, עם `original_approver_id`.
2. `deadline_at` = עכשיו + 48 שעות, או 12 שעות אם דחופה. דחופה אוטומטית אם האירוע בעוד פחות מ-3 ימים.
3. משימת רקע כל 5 דקות:
   - חצי מהזמן עבר ואין תזכורת ← תזכורת.
   - עבר הזמן ← `expired`, והמבקשת מקבלת מועדים חלופיים.
4. כל הקולות `approved` ← ביצוע. קול אחד `rejected` ← דחייה של כל הבקשה.
5. **אין אישור אוטומטי בשום מקרה.**
6. בקשה פתוחה נועלת את האירוע לשינויים נוספים עד שהיא נסגרת.

### 5.6 השלמות ✅

- **יצירת חובה:** מאזין ל-`AttendanceListApproved`. פעולה אידמפוטנטית: לא יוצרת חובה כפולה.
- **כלל שני מבחנים ביום:** בבחירת מועד סופרים בקשות `awaiting_placement` + `placed` של התלמידה באותו יום. שלישי ← `makeup_exceptions` ובקשה לאישור מרכזת המבחן השלישי.
- **אישור שיבוץ מרוכז:** המזכירות שולחת רשימת מזהים. השרת מאשר רק את התקינות, ומחזיר את החריגות.
- **לא הגיעה:** הבקשה חוזרת ל-`awaiting_session_choice`, והזכאות נשמרת (עסקי §12 #13).
- **לא עברה:** הבקשה נסגרת, החובה חוזרת ל-`open`, וניסיון חדש מתחיל ב-`awaiting_eligibility`.
- **דחייה מאושרת:** החובה נוצרת עם בקשה ב-`awaiting_session_choice` ישירות.

### 5.7 צינתוק ✅

- משימה יומית יוצרת `voice_calls` ליום הבא, לפי `voice_timing` של כל שיבוץ. תלמידה עם כמה מבחנים ביום אחד ← שיחה אחת.
- יום לפני השליחה – התראה למרכזת עם רשימה ואפשרות ביטול. ביטול לא מודיע לתלמידה.
- השליחה דרך מתאם `VoiceProvider` (8.2). כישלון ← ניסיון חוזר אחד, ואז `failed` ודיווח למזכירות.
- ⏳ אם הצינתוק דלוק כברירת מחדל – הגדרה (פרק 14).

### 5.8 דוח חוסרים וסף ✅

- VIEW אחד מחשב לכל תלמידה ומקצוע: מבחנים שנעדרה בהם (בלי "נדחה באישור"), בחנים וצפייה שנעדרה בהם, ומה הושלם.
- הסף: `weight_exam × מבחנים + weight_quiz × בחנים + weight_viewing × צפייה ≥ threshold`.
- משימה יומית בודקת מעבר סף ← הודעה אחת (מסומנת ב-`summons` כדי לא לחזור).
- ⏳ כל התהליך מוסתר מאחורי הגדרה עד תשובת המרכזות (שאלה 13).

---

## 6. משימות רקע ✅

| משימה | תזמון (שעון ישראל) | מה עושה |
|---|---|---|
| `approvals.tick` | כל 5 דקות | תזכורות ופקיעה של בקשות אישור |
| `digest.daily` | כל 5 דקות; לכל מרכזת בשעה שלה לאותו יום (ברירת מחדל 22:00, U2 – החלטה 565) | סיכום יומי במייל לכל מרכזת, דחוף ראשון |
| `attendance.unapproved_lists` | כל יום | רשימות שלא אושרו 3 ימי לימודים ← תזכורת למזכירות |
| `absences.threshold_check` | כל יום | אזהרה מוקדמת והגעה לסף (⏳) |
| `makeups.eligibility_reminders` | כל יום | בקשות זכאות ממתינות יותר מ-X ימים (⏳) |
| `makeups.missing_forms` | כל יום | מועד מתקרב בלי טופס ← התראה למרכזת |
| `voice.plan_tomorrow` | כל יום ב-12:00 | תכנון צינתוקים ליום הבא והתראה למרכזות |
| `voice.dispatch` | לפי `voice_timing` | שליחת שיחות |
| `graduates.semiannual` | פעמיים בשנה (הגדרה) | רשימה למזכירות שבוע לפני, ואז שליחה |
| `calendar.recompute` | באירוע מערכת | בניה מחדש של `school_days` ובדיקת התנגשויות |
| `imports.process` | באירוע מערכת | פענוח קובץ שהועלה |
| `pdf.session_kit` | באירוע מערכת | הפקת ערכת PDF למועד השלמה |

**כלי:** 💬 procrastinate (תור משימות על PostgreSQL), שמריץ גם משימות מתוזמנות. אין צורך ב-Redis. כל משימה אידמפוטנטית ורושמת תוצאה.

---

## 7. התראות ✅

### 7.1 מנגנון

1. מודול שולח `notify(recipients, type, payload, priority)`.
2. השירות קובע לכל נמענת ערוץ ומסירה לפי תפקיד:

| נמענת | ערוץ | מסירה |
|---|---|---|
| תלמידה | `in_app` | מיידית; מוצגת בחלונית העדכונים בכניסה הבאה |
| תלמידה, לפני מבחן השלמה | `voice` | לפי תזמון הצינתוק |
| בוגרת | `email` + `voice` | מיידית |
| מרכזת – בקשת אישור | `in_app` + `email` עם קישור | מיידית |
| מרכזת – כל השאר | `in_app` + סיכום יומי | `digest` |
| מזכירות | `in_app` | מיידית |

3. `dedupe_key` מונע כפילויות. כמה שינויים באותו אירוע לאותה תלמידה באותו יום ← שורה אחת, מעודכנת.
4. התלמידה מקבלת התראה רק על אירוע `published` ועל שינוי שאושר.
5. טקסטים: תבניות בעברית לכל `type`, בקובץ אחד בשרת.

### 7.2 חלונית העדכונים של התלמידה

- `GET /me/notifications?unread=true` בכניסה. החלונית מציגה את כולן.
- "קיבלתי" ← `POST /me/notifications/read-all`. סגירה ב-X ← לא משנה כלום.
- "חדש" בלוח = אירוע עם התראה שלא נקראה.

---

## 8. שילובים חיצוניים

### 8.1 מייל ✅

- מתאם `EmailProvider.send(to, subject, html, text)`. מימוש ראשון: ספק ייעודי (❓ Brevo או SendGrid).
- תבניות HTML בעברית, מימין לשמאל.
- ❓ דומיין שולח של המוסד, עם הגדרות SPF ו-DKIM, כדי שהמיילים לא ייכנסו לספאם.

### 8.2 צינתוק ✅

- מתאם `VoiceProvider.schedule_call(phone, message, at) → provider_ref` ו-`get_status(provider_ref)`.
- ❓ בחירת ספק ישראלי. לא בדקתי את ממשקי ה-API של הספקים – צריך לבדוק מול התיעוד שלהם לפני מימוש.
- 💬 ההודעה: טקסט להקראה (TTS) עם מקצוע, תאריך ושעה. הקלטה קבועה + משתנים אם הספק לא תומך ב-TTS טוב בעברית.
- סביבת פיתוח: מתאם מדומה שרק כותב ללוג.

### 8.3 אחסון קבצים ✅

- מתאם `Storage.put / get_signed_url`. 💬 Cloudflare R2 או האחסון של ספק הענן.
- הורדה רק דרך קישור חתום לזמן קצר, אחרי בדיקת הרשאה.
- הגבלת גודל: 20MB. סוגים מותרים: PDF, DOCX, XLSX, תמונות.

### 8.4 Google Sheets ✅

- ייבוא **חד-פעמי**, ולכן 💬 בלי חיבור ל-Google API: המזכירות מורידות את הגיליון כ-XLSX או CSV ומעלות אותו לתשתית הייבוא הרגילה.
- ⏳ מיפוי העמודות ייקבע אחרי שנקבל דוגמה (שאלה 1).

---

## 9. תשתית ייבוא ✅

תהליך אחד לכל סוגי הייבוא (עסקי §8.4):

1. **העלאה:** הקובץ נשמר, ומחושב `file_hash`. קובץ זהה שכבר נקלט ← חסימה.
2. **פענוח:** כל שורה נשמרת ב-`import_rows` עם `raw` ו-`parsed`.
3. **זיהוי:** תלמידה לפי ת"ז בלבד (לא לפי שם). מקצוע ומבחן לפי מזהה או שם מדויק.
4. **סיווג שורה:** `valid` / `unmatched` / `duplicate` / `error`.
5. **תצוגה מקדימה:** מונים ורשימת שגיאות. שום דבר עוד לא נכתב.
6. **שמירה:** רק השורות התקינות, בטרנזקציה אחת. השאר עוברות לתור המזכירות.
7. **טיפול ידני:** המזכירה מתאימה שורה לתלמידה או מוחקת אותה, והשורה נכנסת.

לכל סוג ייבוא יש **מחלקת מפענח** עם תבנית עמודות, ותבנית אקסל להורדה. המורות ממלאות את התבנית.

---

## 10. API

### 10.1 מוסכמות ✅

- REST, JSON, תחת `/api/v1`. תיעוד OpenAPI אוטומטי ב-`/docs`.
- הלקוח מייצר טיפוסי TypeScript מתוך ה-OpenAPI (`openapi-typescript`), כך שהשרת והלקוח מסונכרנים.
- שגיאות בפורמט אחד: `{code, message_he, details}`.
- רשימות: עימוד `?page=&page_size=`, סינון בפרמטרים.
- כל פעולה שמשנה מועד מחזירה מראש **תצוגת השפעה** בנקודת קצה נפרדת (`/preview`), בלי לשמור.

### 10.2 נקודות קצה עיקריות

| מודול | נקודות קצה |
|---|---|
| auth | `POST /auth/login`, `/auth/logout`, `/auth/refresh`, `/auth/change-password`, `/auth/reset-request`, `/auth/reset` |
| core | `GET/POST /students`, `/classes`, `/classes/{id}/members`, `/users`, `/me` |
| calendar | `GET/POST/DELETE /institution-days`, `GET /school-days?from=&to=` |
| events | `GET/POST /events`, `GET/PATCH/DELETE /events/{id}`, `POST /events/{id}/publish`, `GET /events/{id}/participants`, `PATCH /events/{id}/participants`, `GET /calendar/central` |
| conflicts | `POST /conflicts/check`, `GET /conflicts/load-map?month=&participants=`, `POST /conflicts/alternatives` |
| approvals | `GET /approvals/pending`, `GET /approvals/mine`, `POST /approvals/{id}/vote`, `PUT /me/availability` |
| changes | `POST /events/{id}/change-date/preview`, `POST /events/{id}/change-date`, `POST /events/{id}/cancel`, `POST /events/{id}/chain/preview` |
| postponements | `POST /postponements`, `POST /postponements/{id}/cancel`, `POST /postponements/{id}/decide`, `GET /me/postponements` |
| attendance | `POST /events/{id}/results/import`, `POST /events/{id}/results/approve`, `PATCH /results/{id}`, `GET /absences`, `GET /me/absences`, `GET/PUT /subjects/{id}/settings`, `GET/PATCH /summons` |
| makeups | `GET /me/duties`, `POST /makeup-requests` (כמה חובות), `POST /makeup-requests/eligibility` (מרוכז), `POST /makeup-requests/{id}/choose-session`, `POST /makeup-requests/placements/approve` (מרוכז), `POST /makeup-requests/{id}/change-request`, `PATCH /makeup-requests/{id}/voice-timing`, `GET/POST/PATCH /makeup-sessions`, `POST /makeup-sessions/{id}/results`, `POST /makeup-sessions/{id}/kit`, `POST /duties/{id}/close` |
| graduates | `GET /graduates`, `POST /graduates/transition`, `PATCH /graduates/{id}`, `GET/PATCH /graduate-reminders/{id}` |
| notifications | `GET /me/notifications`, `POST /me/notifications/read-all`, `POST /voice-calls/{id}/cancel` |
| imports | `POST /imports`, `GET /imports/{id}`, `POST /imports/{id}/commit`, `GET /imports/queue`, `PATCH /import-rows/{id}` |
| files | `POST /files`, `GET /files/{id}/url` |
| audit | `GET /audit?entity=&entity_id=` |
| settings | `GET/PUT /settings` (admin) |

---

## 11. לקוח (Frontend)

### 11.1 טכנולוגיות ✅ / 💬

| נושא | בחירה |
|---|---|
| מסגרת | React + TypeScript + Vite ✅ |
| רכיבי ממשק | 💬 MUI, עם `stylis-plugin-rtl` לכיוון מימין לשמאל |
| לוחות שנה | 💬 FullCalendar, עם `locale: he` ו-`direction: rtl` |
| שליפת נתונים | 💬 TanStack Query (מטמון, רענון) |
| טפסים | 💬 react-hook-form + zod (אימות עם אותם כללים כמו בשרת) |
| ניתוב | 💬 React Router, עם שמירה על תפקיד |
| תאריכים | 💬 dayjs עם עברית; `@hebcal/core` לתאריך עברי (❓ פרק 16) |
| טבלאות | 💬 MUI DataGrid (סינון, מיון, ייצוא) |

### 11.2 אזורים לפי תפקיד

| אזור | מסכים עיקריים |
|---|---|
| תלמידה | מסך בית (פס 7 ימים + לוח שבועי), לשוניות, חלונית אירוע, חלונית עדכונים, הבקשות שלי, החוסרים שלי, החובות שלי, בחירת מועד, הדפסה |
| מרכזת | לוח מרכזי, אירוע חדש, הטיוטות שלי, בקשות ממתינות, הבקשות שלי, זמינות, אישור רשימות, דוח חוסרים, זכאות להשלמה, חובות, צינתוקים למחר, הגדרות מקצוע, "מה מחכה לי היום" |
| מזכירות | לוח השנה של המוסד, ייבוא ותור טיפול, אירוע בשם מרכזת, מועדי השלמה, אישור שיבוצים, תוצאות השלמה, ערכות PDF, בוגרות, תזכורת חצי-שנתית, זימונים, "מה מחכה לי היום" |
| ניהול | משתמשות, כיתות ושיוכים, תחומי אחריות, הגדרות |

### 11.3 דרישות ממשק ✅

- עברית בלבד, `dir="rtl"` בכל האפליקציה.
- **מחשב בלבד.** רוחב מינימלי 1280px. אין התאמה לטלפון (עסקי §3).
- גופן גדול וקריא (בסיס 16px), כל פרט בעד שתי לחיצות.
- **הדפסה:** גיליון CSS נפרד (`@media print`), קריא בשחור-לבן. עם סמלים: סמל + שם. עם צבעים: גם מילת הסוג.
- **נגישות:** ✅ יעד – תקן ישראלי 5568 (מבוסס WCAG 2.0 AA): ניווט במקלדת, ניגודיות, תוויות לשדות.

---

## 12. דרישות לא פונקציונליות ✅

| נושא | דרישה |
|---|---|
| ביצועים | מסך נטען תוך 2 שניות; בדיקת התנגשויות פחות מ-200 מ"ש; ייבוא של 1,000 שורות פחות מ-30 שניות (ברקע) |
| זמינות | שעות לימודים. חלון תחזוקה בלילה |
| גיבוי | גיבוי יומי של המסד, שמירה ל-30 יום, ובדיקת שחזור פעם ברבעון |
| אבטחה | HTTPS בלבד, הרשאות בשרת, הגנה מ-CSRF (SameSite + טוקן), אימות קלט ב-Pydantic, ללא SQL ידני עם קלט משתמשת, תלויות נסרקות ב-CI |
| פרטיות | ת"ז, טלפונים ותוצאות הם מידע אישי. גישה לפי היקף, הצפנה במנוחה (של ספק הענן), רישום גישה לנתונים רגישים. ❓ בדיקה מול חוק הגנת הפרטיות ותקנות אבטחת מידע |
| יומן | כל שינוי משמעותי ב-`audit_log`. לוגים טכניים מרוכזים |
| ניטור | 💬 Sentry לשגיאות, בשרת ובלקוח |
| שעון | כל החישובים בשעון ישראל |
| **סינון אינטרנט** | ❓ חלק מהמשתמשות גולשות דרך סינון (כמו נטפרי). צריך לבקש אישור לדומיין המערכת, לדומיין הקבצים ולקישורים במיילים, אחרת המערכת לא תיפתח אצלן |

---

## 13. סביבות, CI/CD ובדיקות

### 13.1 סביבות ✅

| סביבה | שימוש | נתונים |
|---|---|---|
| `local` | פיתוח, עם Docker Compose (PostgreSQL + שרת + worker) | נתוני דמה |
| `staging` | בדיקה לפני עלייה, הדגמה למרכזות | נתוני דמה |
| `production` | המוסד | אמיתיים |

### 13.2 GitHub ✅

- ענף `main` מוגן. כל שינוי ב-Pull Request עם סקירה של מפתחת אחת לפחות.
- GitHub Actions בכל PR:
  - שרת: `ruff` (סגנון), `mypy` (טיפוסים), `pytest`, בדיקת מיגרציות Alembic.
  - לקוח: `eslint`, `tsc`, `vitest`, בנייה.
- מיזוג ל-`main` ← פריסה אוטומטית ל-staging. עלייה ל-production ידנית.
- תבנית issue אחידה: מקור בעסקי, קריטריוני קבלה, תלויות.

### 13.3 בדיקות ✅

| רמה | מה | כלי |
|---|---|---|
| יחידה | מנוע התנגשויות, ימי לימודים, מועדים חלופיים, שרשרת, מעברי סטטוס, חישוב סף | pytest |
| אינטגרציה | נקודות קצה מול מסד אמיתי בקונטיינר, הרשאות לכל תפקיד | pytest + testcontainers |
| קצה לקצה | המסלולים המרכזיים: מבחן ← נוכחות ← חובה ← בקשה ← שיבוץ ← תוצאה; יצירה עם התנגשות ואישור | Playwright |
| לקוח | רכיבים מרכזיים | vitest + Testing Library |

**יעד:** כל כלל עסקי מסעיף "כללים עסקיים" ו"מקרי קצה" באפיונים של הזוגות – לפחות בדיקה אחת.

---

## 14. הגדרות במקום קוד

כל ערך שעדיין פתוח או עלול להשתנות נשמר בטבלת `settings`, עם ערך ברירת מחדל:

| מפתח | ברירת מחדל | מקור |
|---|---|---|
| `approval.response_hours.normal` / `.urgent` | 48 / 12 | עסקי §8.2 |
| `approval.urgent_if_days_before` | 3 | עסקי §8.2 |
| `alternatives.count` / `.window_school_days` | 3 / 20 | עסקי §8.1; החלון 💬 |
| `chain.max_swaps` | 2 | ⏳ שאלה 12 |
| `attendance.list_reminder_school_days` | 3 | עסקי §6.1.5 |
| `absences.enabled` / `summons.enabled` | false | ⏳ שאלה 13 |
| `makeups.max_per_day` | 2 | עסקי §7.1.4 |
| `makeups.eligibility_reminder_days` | 5 | ⏳ שאלה 24 |
| `makeups.old_duty_months` | 3 | ⏳ שאלה 25 |
| `makeups.max_attempts` | ללא | ⏳ שאלה 23 |
| `voice.enabled_by_default` | true | ⏳ שאלה 16 |
| `voice.default_timing` | `1_day` | עסקי §7.2.3 |
| `results.store_score` | false | ⏳ שאלה 11 |
| `postponement.secretary_review` | false | ⏳ שאלה 7 |
| `digest.send_time` | 22:00 (הצעת האפיון 18.12 §5; כל מרכזת יכולה לקבוע שעה לכל יום) | 💬 |
| `jobs.daily_time` | 07:00 (שעת המשימות היומיות, החלטה 566) | 💬 |
| `graduates.reminder_dates` | 1.9, 1.3 | 💬 |
| `payments.enabled` | false | ⏳ שאלה 21 |

---

## 15. משימות טכניות

### 15.1 משימות תשתית (TECH)

אלה המשימות שצריכות להיות מוכנות לפני שאפשר לפתח את משימות הנושאים. הן מחליפות ומפרטות את SH-01 עד SH-07 מהאפיון העסקי.

| # | כותרת | מחליפה | תלויה ב |
|---|---|---|---|
| TECH-01 | שלד המאגר: backend + frontend, Docker Compose, README | – | – |
| TECH-02 | CI ב-GitHub Actions ותבנית issue | – | TECH-01 |
| TECH-03 | חיבור למסד, בסיס מודלים, Alembic | – | TECH-01 |
| TECH-04 | מודלי ליבה: משתמשות, תלמידות, כיתות, שיוכים, תחומי אחריות | SH-01 | TECH-03 |
| TECH-05 | התחברות: סיסמאות, JWT, נעילה, איפוס | – | TECH-04 |
| TECH-06 | הרשאות לפי תפקיד והיקף | – | TECH-05 |
| TECH-07 | תור משימות רקע ומשימות מתוזמנות | – | TECH-03 |
| TECH-08 | אירועי מערכת בין מודולים | – | TECH-03 |
| TECH-09 | היסטוריית שינויים | SH-04 | TECH-08 |
| TECH-10 | התראות: אזור אישי, ערוצים, סיכום יומי | SH-02 | TECH-07, TECH-12 |
| TECH-11 | תשתית ייבוא | SH-03 | TECH-07, TECH-13 |
| TECH-12 | מתאם מייל ותבניות | – | TECH-01 |
| TECH-13 | אחסון קבצים | SH-05 | TECH-01 |
| TECH-14 | מתאם צינתוק (כולל מתאם מדומה) | SH-06 | TECH-07 |
| TECH-15 | טבלת הגדרות ומסך ניהול | – | TECH-06 |
| TECH-16 | מעטפת הלקוח: RTL, ניתוב לפי תפקיד, התחברות, רכיבים משותפים, לקוח API מ-OpenAPI | SH-07 (חלקי) | TECH-05 |
| TECH-17 | לוח השנה של המוסד וימי לימודים | 1A-02 | TECH-04 |
| TECH-18 | סביבות staging ו-production, גיבויים, ניטור | – | TECH-02 |
| TECH-19 | נתוני דמה להדגמה ולבדיקות | – | TECH-04 |
| TECH-20 | הפקת PDF (WeasyPrint, גופן עברי) וייצוא אקסל | – | TECH-01 |

### 15.2 סדר הפיתוח

לפי ההחלטה העסקית – קודם מסלול ההשלמות:

1. **שלב 0 – תשתית:** TECH-01 עד TECH-16, TECH-19.
2. **שלב 1 – מסלול ההשלמות:** מבחן בסיסי (1A-01, 1A-03 בלי התנגשויות), נוכחות ותוצאות (2A-09, 2A-10, 2A-11), השלמות (3A-01 עד 3A-10), צד התלמידה (3B-01 עד 3B-06), אזור אישי בסיסי.
3. **שלב 2 – לוח ואירועים:** TECH-17, 1A-04 עד 1A-16, 1B-01 עד 1B-10.
4. **שלב 3 – שינויים ואישורים:** 2A-02 עד 2A-08, 2B-01 עד 2B-03.
5. **שלב 4 – חוסרים, בוגרות וצינתוק:** 2A-12 עד 2A-16, 2B-04, 2B-05, 3A-11 עד 3A-17, 3B-07, TECH-14.
6. **שלב 5 – עלייה:** TECH-18, ייבוא Google Sheets (1A-13), בדיקות קצה לקצה.

### 15.3 הגדרת "גמור" לכל משימה ✅

- קוד ממוזג ל-`main` אחרי סקירה.
- בדיקות יחידה לכל כלל עסקי במשימה.
- הרשאות נבדקו לכל תפקיד.
- מיגרציה (אם יש) עוברת קדימה ואחורה.
- טקסטים בעברית, מימין לשמאל, ונראה תקין בהדפסה (אם רלוונטי).

---

## 16. שאלות טכניות פתוחות ❓

| # | שאלה | למה זה חשוב |
|---|---|---|
| 1 | איזה ספק צינתוק? (ספק ישראלי) | הממשק, העלות, תמיכה בהקראה בעברית |
| 2 | איזה ספק מייל, ומאיזה דומיין שולחים? | הגעה לתיבה ולא לספאם |
| 3 | Render או ספק ענן אחר? | עלות, מיקום השרתים, ניהול |
| 4 | אישור הדומיין בסינון האינטרנט (נטפרי וכדומה) | בלי זה המשתמשות לא יוכלו להיכנס |
| 5 | מאיפה מגיעה רשימת התלמידות והשיוכים בהקמה? ייבוא מאקסל של המזכירות? | SH-01, נתוני פתיחה |
| 6 | מי מנהלת משתמשות (תפקיד `admin`)? | הרשאות |
| 7 | להציג תאריך עברי בלוחות? | נפוץ במוסדות כאלה; משפיע על רכיבי הלוח וההדפסה |
| 8 | איך תלמידה מאפסת סיסמה בלי מייל? | הצעה: המזכירות |
| 9 | כמה זמן שומרים נתונים של בוגרות ותלמידות שעזבו? | פרטיות, נפח |
| 10 | בדיקה מול חוק הגנת הפרטיות (ת"ז, טלפונים, תוצאות) | חובה חוקית אפשרית |
| 11 | אישור ההמלצות הטכניות המסומנות 💬 | procrastinate, R2, WeasyPrint, MUI, FullCalendar ועוד |
