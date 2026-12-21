# רשימת עלייה לענן (go-live)

מיועד לבעלת המערכת, בלי צורך בידע טכני. הנוהל המלא והמפורט: `docs/operations.md`.
**אין לכתוב סיסמאות או מפתחות בקובץ הזה, ולא לשלוח אותם במייל או בצ'אט.** מעתיקים אותם ישר ללוח הבקרה.

מקרא: **[נבדק]** = הורץ בפועל בבדיקת המוכנות. **[לא נבדק]** = אפשר לבדוק רק בענן אמיתי, לשים לב בזמן העלייה.

## 0. שני דברים שחייבים להכריע לפני שלוחצים (חוסמים; הראשון טופל)

1. ~~**אין דרך ליצור את המשתמשת הראשונה ב-production.**~~ **טופל (OPS3, #396, החלטה 1530).** פקודה חד-פעמית: ב-Shell של `exam-api-production` להריץ `python -m app.create_first_admin --username <שם> --name "<שם מלא>" --email <מייל>`. הפקודה יוצרת מזכירת-על אחת עם סיסמה זמנית אקראית שמוצגת **פעם אחת** בפלט (לשמור מיד, היא לא נשמרת בשום מקום), ובכניסה הראשונה חייבים להחליף אותה. מסרבת לרוץ אם כבר קיימת מזכירת-על, ולכן בטוחה להרצה חוזרת. אפשר לקבוע סיסמה זמנית במשתנה `FIRST_ADMIN_PASSWORD` (אז היא לא מודפסת). אין להשתמש בנתוני הדמה (סעיף 6). אחרי הכניסה הראשונה, שאר המשתמשות נוצרות במסך הניהול. [נבדק בבדיקות אוטומטיות; הרצה ב-Render לא נבדקה]
2. **קבצים שמועלים נשמרים על הדיסק של השרת (`UPLOAD_DIR=./uploads`), ובקובץ `render.yaml` לא מוגדר דיסק קבוע.** [נבדק בקובץ; ההתנהגות ב-Render לא נבדקה] לפי הידע הכללי על Render, קבצים כאלה נמחקים בכל פריסה או הפעלה מחדש. לשאול את המפתחת אם מעלים קבצים אמיתיים ב-production, ואם כן להוסיף דיסק קבוע (Disk) או אחסון ענן לפני העלייה.

## 1. Render (פעם אחת)

1. dashboard.render.com ← **New** ← **Blueprint** ← בוחרים את המאגר `rl6765936-creator/my-exam-system` ← **Apply**. נוצרות שתי סביבות (`staging`, `production`), בכל אחד שרת, אתר ומסד נתונים.
2. נכנסים לשירות **`exam-api-production`** ← **Environment**, וממלאים (הערכים שמסומנים "ריק" יופיעו כחסרים):

| משתנה | מה לשים |
|---|---|
| `SECRETARY_PHONE` | הטלפון האמיתי של המזכירות (מוצג בוגרות במסך הכניסה). **חובה:** בלי זה יופיע `03-0000000` |
| `EMAIL_BACKEND` | להשאיר **ריק** (= מייל לא יוצא, ראו סעיף 8) |
| `SENTRY_DSN` | אופציונלי. ריק = בלי ניטור שגיאות |
| `SMTP_HOST`, `SMTP_USER`, `SMTP_PASSWORD`, `SMTP_FROM` | להשאיר ריקים בינתיים |

3. בשירות **`exam-web-production`** ← **Environment**: `VITE_SENTRY_DSN` אופציונלי (ריק = בלי ניטור).
4. אל תיגעי ב: `APP_ENV`, `DATABASE_URL`, `JWT_SECRET` (נוצר אוטומטית), `FRONTEND_URL`, `CORS_ORIGINS`, `VITE_API_URL`, `ENABLE_SCHEDULER`, `CLIENT_IP_HEADER`. הם נקבעים לבד.
5. בכל אחד מהשירותים (שרת ואתר, בשתי הסביבות) ← **Settings** ← **Deploy Hook** ← **Copy**. שומרים בצד (זה סוד).
6. בשירות **`exam-db-production`** ← **Info** ← מעתיקים **External Database URL** (סוד).
7. לא להכין `SEED_PASSWORD` ב-production. הוא לא נחוץ שם (ראו סעיף 6).
8. **חובה לפני ההפעלה הראשונה של staging:** בשירות **`exam-api-staging`** ← **Environment** ← **Add Environment Variable**: שם `SEED_PASSWORD`, וערך סיסמה חדשה באורך 8 תווים לפחות שאינה `demo1234`. בלי זה השרת של staging לא עולה, כי ה-seed מסרב לרוץ (FIX66, #349, החלטה 1362). זו גם הסיסמה של משתמשות הדמו ב-staging.

הערות:
- `CORS_ORIGINS`, `FRONTEND_URL` ו-`VITE_API_URL` מתמלאים אוטומטית מכתובות Render. **אם מחברים דומיין משלנו** (Settings ← Custom Domains), צריך לעדכן אותם ידנית לכתובות החדשות (חייבות להיות `https://`) ואת `API_URL` ב-GitHub. [לא נבדק]
- `CLIENT_IP_HEADER=CF-Connecting-IP` נכון רק אם Cloudflare עומד לפני Render. אם לא, לשאול את המפתחת מה לשים. [לא נבדק]

## 2. GitHub (פעם אחת)

GitHub ← המאגר ← **Settings** ← **Environments** ← **New environment**. ארבעה דברים:

| איפה | שם | סוג | ערך |
|---|---|---|---|
| Environment `production` | `RENDER_DEPLOY_HOOK_API` | Secret | ה-Deploy Hook של `exam-api-production` |
| Environment `production` | `RENDER_DEPLOY_HOOK_WEB` | Secret | ה-Deploy Hook של `exam-web-production` |
| Environment `production` | `API_URL` | Variable | כתובת השרת, למשל `https://exam-api-production.onrender.com` (בלי `/` בסוף) |
| Environment `production-backup` | `PRODUCTION_DATABASE_URL` | Secret | ה-External Database URL של `exam-db-production` |
| Environment `production-backup` | `BACKUP_PASSPHRASE` | Secret | סיסמה ארוכה שאת בוחרת. **לשמור עותק גם מחוץ ל-GitHub** (בלעדיה אי אפשר לשחזר גיבוי) |
| המאגר (Settings ← Secrets and variables ← Actions ← Variables) | `BACKUP_ENABLED` | Variable | `true` (מפעיל גיבוי יומי; אפשר אחרי העלייה הראשונה) |

עוד:
- בסביבה `production`: **Required reviewers** ← מוסיפים לפחות אחת (את). **Deployment branches**: רק `main`.
- בסביבה `production-backup`: Deployment branches: רק `main`, בלי סוקרות.
- בסביבה `staging` (אם רוצים עדכון אוטומטי של staging): Secrets `RENDER_DEPLOY_HOOK_API`, `RENDER_DEPLOY_HOOK_WEB` של staging; Variables `API_URL` של staging ו-`DEPLOY_ENABLED` = `true`. בלי `DEPLOY_ENABLED` ה-staging פשוט לא מתעדכן (זה לא כשל).
- הגנה על `main`: Settings ← Branches (PR + CI חייב לעבור).

**שימי לב:** גם העלייה הראשונה ל-production מריצה גיבוי חובה לפני הפריסה. לכן `PRODUCTION_DATABASE_URL` ו-`BACKUP_PASSPHRASE` חייבים להיות מוגדרים **לפני** הלחיצה, אחרת העלייה נעצרת בשלב `backup` עם הודעת שגיאה. [נבדק בקוד ה-workflow]

## 3. הפעלה

1. GitHub ← **Actions** ← **Deploy production** ← **Run workflow**. את השדה `sha` משאירים ריק.
2. ממתינים לשלבים `verify` (בודק ש-CI ירוק) ו-`backup`.
3. בשלב `deploy` מופיע **Review deployments**: **Approve and deploy**.
4. ממתינים עד ~15 דקות. הצלחה = כל השלבים ירוקים וכתובת ה-`/health` מחזירה את הגרסה החדשה. בהצלחה המיגרציות של המסד רצו אוטומטית לפני החלפת הגרסה (`preDeployCommand`).

## 4. בדיקה אחרי העלייה

1. פותחים בדפדפן `https://<כתובת-השרת>/health`. צריך לראות: `"status":"ok"` ו-`"env":"production"`. אם `env` אחר, משהו בהגדרות לא נכון.
2. פותחים את כתובת האתר (`exam-web-production`). מסך הכניסה נטען, ובוגרות רואות את טלפון המזכירות **האמיתי**.
3. נכנסים עם המשתמשת האמיתית הראשונה (ראו סעיף 0.1), מחליפות סיסמה זמנית, ורואות את מסך הבית.
4. בדפדפן אין שגיאת CORS או "Network error" בכניסה. אם יש: `CORS_ORIGINS` או `VITE_API_URL` לא תואמים לכתובות. [לא נבדק בענן]
5. שום משתמשת דמו לא קיימת: ניסיון כניסה עם `demo1234` חייב להיכשל.
6. אם הוגדר `SENTRY_DSN`: שגיאת בדיקה מגיעה ל-Sentry.

## 5. אם משהו השתבש (חזרה לאחור)

- **המיגרציה נכשלה:** הגרסה הקודמת ממשיכה לרוץ לבד. לא צריך לעשות כלום חוץ מלדווח למפתחת.
- **גרסה חדשה עלתה אבל פגומה:** Actions ← **Deploy production** ← Run workflow, ובשדה `sha` מדביקים את ה-commit של הגרסה הקודמת (מכתובת הריצה הקודמת ב-Actions).
- **נתונים נפגעו:** Render ← `exam-api-production` ← **Suspend**, ואז שחזור מהגיבוי `db-backup-pre-deploy-...` (Actions ← הריצה ← Artifacts) לפי סעיף 7 ב-`docs/operations.md`. את הסעיף הזה מבצעת המפתחת, לא לבד.
- **ביטול מיגרציה (downgrade):** רק מפתחת, מה-Shell של `exam-api-production`.

## 6. משתמשות הדמו אסורות ב-production

- משתמשות הדמו (למשל `rivka`, `leah`) וכל נתוני הדמה (תלמידות, אירועים) נוצרים רק ב-`python -m app.seed`. הפקודה הזו **רצה אוטומטית רק ב-staging**; ב-production היא לא רצה. [נבדק ב-`render.yaml`]
- `SEED_PASSWORD` נחוץ **רק ב-staging**: ב-Render ← `exam-api-staging` ← Environment, לקבוע סיסמה ארוכה משלך. אם לא מוגדר, סיסמת הדמה היא `demo1234` וידועה לכולם. [נבדק: seed על מסד ריק עבד וכתב "סיסמה: demo1234"]
- **אסור** להריץ `python -m app.seed` ב-Shell של production. זה יוצר משתמשות עם סיסמה ידועה ותלמידות בדויות במערכת האמיתית. אין כפתור "מחק נתוני דמה", ולכן מי שהריצה ב-production טעות צריכה לשחזר מגיבוי.
- אם בכל זאת הועלו נתוני דמה בטעות: לעצור את העלייה, לא להכניס נתונים אמיתיים, ולפנות למפתחת.

## 7. מה נבדק מראש (בעותק נקי, מסד ריק)

- מסד חדש עלה ל-`head` (`f71b3c8d4e10`), `alembic check` נקי ("No new upgrade operations detected"), `python -m app.seed` עבד על מסד ריק והרצה שנייה דילגה. [נבדק]
- `APP_ENV=staging` בלי `JWT_SECRET`, עם `JWT_SECRET` קצר, או עם כתובות `http://`: השרת לא עולה ומדפיס שגיאה. עם מפתח של 32 תווים ומעלה וכתובות https (או שם מארח בלי סכמה, כמו ש-Render נותן): עולה ו-`/health` מחזיר 200. אותו דבר ב-`production`. [נבדק]
- `npm ci && npm run build` בפרונט עובד (הבנייה כוללת בדיקת טיפוסים). משתני הבנייה: `VITE_API_URL` (חובה: נצרב בקוד בזמן הבנייה; בלי זה האתר פונה ל-`localhost:8000`), `VITE_APP_ENV`, `VITE_RELEASE`, `VITE_SENTRY_DSN` (אופציונליים). Render מגדיר אותם. כלומר שינוי כתובת שרת דורש **בנייה מחדש** של האתר, לא רק שינוי משתנה. [נבדק]
- ההגדרות של המתזמן עקביות: `ENABLE_SCHEDULER=1` ב-`render.yaml` ובמסמכים, ואין שירות Worker נפרד (`app.worker` קיים בקוד, ב-Docker מקומי בלבד). כשיתווסף Worker, צריך להפוך ל-`0` בשרת. [נבדק בקבצים]

## 8. מה לא מוכן בכוונה

- **ספק שיחות (צינתוק) אמיתי: לא נבחר.** `CALLER_BACKEND` לא מוגדר ב-`render.yaml`, ברירת המחדל `dummy`: רק כותב ללוג ולא מתקשר לאף אחד. [נבדק בקוד: הספק היחיד הרשום הוא `dummy`] **אין להוסיף `CALLER_BACKEND` בלוח הבקרה.** שם לא מוכר לא נתפס בעלייה, אלא רק כשמגיע הצינתוק הראשון.
- **מייל אמיתי: לא מוגדר.** `EMAIL_BACKEND` ריק = `console`: המייל נכתב ללוג ולטבלת תיבת הדמו, ולא יוצא החוצה. [נבדק בקוד: ב-`notify.py` רק `smtplib` מוציא מייל, והוא נטען רק עם `EMAIL_BACKEND=smtp`] משמעות: בוגרות ומרכזות **לא יקבלו מיילים** (איפוס סיסמה, סיכום יומי) עד שיוגדר SMTP. לתכנן איך מאפסים סיסמה ידנית דרך המזכירות בינתיים. [לא נבדק: ההתנהגות ב-production בפועל]
- כדי להפעיל מייל בהמשך: `EMAIL_BACKEND=smtp` ו-`SMTP_HOST`, `SMTP_PASSWORD`, `SMTP_FROM` (כתובת של המוסד, לא `exams@example.org`) ב-Render. אם חסר אחד, השרת לא עולה. נדרש גם דומיין שולח עם SPF ו-DKIM.
- **החלטות פתוחות:** ספק שיחות (שאלה טכנית 1), ספק מייל (שאלה טכנית 2), סינון אינטרנט (נטפרי: לאשר את דומיין האתר, השרת ו-`*.ingest.sentry.io`, שאלה טכנית 4), אחסון קבצים (סעיף 0.2), יצירת המשתמשת הראשונה (סעיף 0.1). פירוט: `docs/open-questions.md`.
- מערכות שלא נבדקו בכלל: Render ו-GitHub Actions האמיתיים (לא רצנו מחוץ למחשב), Cloudflare, Sentry, שליחת SMTP.
