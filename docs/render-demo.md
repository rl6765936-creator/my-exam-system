# דמו חינמי ב-Render: מדריך להצגה בפני הנהלת הסמינר

מטרה: המערכת אונליין (לא localhost) עם נתוני דמו עשירים, בלי תשלום. הכול מוכן בריפו: הקובץ `render-demo.yaml` והענף `deploy/demo`. **אל תמזגו את הענף ל-main.**

> סטטוס: ההכנה נבדקה מקומית (מיגרציות, פתיחת פורט מהירה, טעינת נתונים ברקע, הפעלה חוזרת בלי טעינה חוזרת, בנייה של הפרונט). **הפריסה עצמה ב-Render לא נוסתה.** לכן כדאי לעשות אותה כמה ימים לפני ההצגה, ולא ברגע האחרון.

## מה תקבלי

| רכיב | שם ב-Render | כתובת צפויה |
|---|---|---|
| אתר (מה שפותחים בדפדפן) | `examsys-demo-web` | `https://examsys-demo-web.onrender.com` |
| שרת (API) | `examsys-demo-api` | `https://examsys-demo-api.onrender.com` |
| בדיקת תקינות | | `https://examsys-demo-api.onrender.com/health` |
| מסד נתונים | `examsys-demo-db` (Postgres 16, פרנקפורט) | פנימי |

אם אחד השמות תפוס ב-Render, הוא יוסיף סיומת אקראית לכתובת (ראו "אם הכתובות שונות" למטה).

## שלב 1: הקמה (כ-15 דקות, רובן המתנה)

1. נכנסים ל-https://render.com ולוחצים **Get Started** ואז **GitHub**, ומאשרים. זה יוצר את החשבון. ייתכן ש-Render יבקש כרטיס אשראי לאימות בלבד; שירותים חינמיים לא מחויבים.
2. מאשרים ל-Render גישה לריפו `rl6765936-creator/my-exam-system` (במסך ההרשאות של GitHub: **Only select repositories** ובוחרים אותו).
3. בלוח הבקרה: **New +** (למעלה) ואז **Blueprint**.
4. בוחרים את הריפו `my-exam-system` ולוחצים **Connect**.
5. בשדה **Branch** בוחרים `deploy/demo`. בשדה **Blueprint Path** כותבים `render-demo.yaml` (לא `render.yaml`!). שם ה-Blueprint: כל שם.
6. Render יציג רשימת משתנים לפני היצירה. ממלאים:

| משתנה | מה לכתוב | חובה? |
|---|---|---|
| `SEED_PASSWORD` | סיסמה אחת לכל משתמשות הדמו. לפחות 8 תווים, **לא** `demo1234`. מומלץ משהו קל להקלדה מול קהל, כמו `Seminar-2026` (אות גדולה, מקף, מספר). זו הסיסמה שתקלידי בכניסה | חובה |
| `EMAIL_BACKEND` | ריק = לא יוצא שום מייל (מומלץ אם לא צריך). `smtp` = שליחה אמיתית דרך Brevo | לא |
| `SMTP_USER`, `SMTP_PASSWORD`, `SMTP_FROM` | פרטי חשבון Brevo (SMTP login, מפתח SMTP, וכתובת שולחת מאומתת). השרת הוא `smtp-relay.brevo.com` פורט 587 והם כבר מוגדרים. נדרשים רק עם `EMAIL_BACKEND=smtp`; אם `smtp` בלי הערכים האלה, השרת **לא יעלה** | לא |
| `DEMO_EMAIL_BASE` | כתובת תיבה שלך, למשל `name@gmail.com`: כל מיילי הצוות יגיעו אליה בצורה `name+miriam@gmail.com`. רק עם שליחה אמיתית | לא |
| `DEMO_PEOPLE_JSON` | שמות צוות אמיתיים (JSON, הפורמט ב-`docs/demo-data.md` בסעיף "התאמה מקומית"). ריק = שמות בדויים. **לא להכניס לגיט** | לא |
| `TWILIO_ACCOUNT_SID`, `TWILIO_AUTH_TOKEN`, `TWILIO_FROM_NUMBER` | רק אם רוצים צינתוק אמיתי (ואז גם לשנות `CALLER_BACKEND` ל-`twilio`). ברירת המחדל `dummy` לא מתקשרת | לא |

   שדה שאינו חובה אפשר להשאיר ריק.
7. **Apply** / **Deploy Blueprint**. Render יקים את המסד, השרת והאתר. הבנייה הראשונה לוקחת כ-5 עד 10 דקות.

## שלב 2: בדיקה

1. ב-Render, בשירות `examsys-demo-api` > **Logs**: מחפשים `Uvicorn running`. אחריה שורות `[demo-seed ...]`: "מסד ריק: טוענת נתוני דמו" ואחרי כשתי דקות וחצי "נתוני הדמו נטענו בהצלחה". **עד שהשורה האחרונה מופיעה, הנתונים חלקיים.**
2. פותחים `https://examsys-demo-api.onrender.com/health`: צריך להופיע `{"status":"ok","env":"staging",...}`.
3. פותחים את כתובת האתר (`examsys-demo-web`). נכנסים עם שם משתמשת וה-`SEED_PASSWORD`.

### משתמשות להצגה
- `miriam` (רכזת חינוך מיוחד), `sara` (מזכירה ראשית), `rivka` (מנהלת אדמיניסטרטיבית, תפקיד-על), `leah` (מנהלת הסמינר), `chana`, `esther`, `dvora`, `bracha`, `pessi`, ועוד. רשימה מלאה: `docs/demo-data.md`.
- עם `DEMO_PEOPLE_JSON`: אנשי הצוות האמיתיים נכנסים לפי ה-`username` שהגדרת בו, באותה סיסמה.
- כניסה היא לפי **שם משתמשת**, לא מייל.

### אם הכתובות שונות
אם Render הוסיף סיומת לשם (למשל `examsys-demo-web-ab12`): בשירות ה-API > **Environment** מעדכנים `CORS_ORIGINS` ו-`FRONTEND_URL` לכתובת האתר האמיתית (עם `https://`). בשירות האתר > **Environment** מעדכנים `VITE_API_URL` לכתובת ה-API. ואז באתר: **Manual Deploy** > **Clear build cache & deploy** (הכתובת נצרבת בבנייה). סימן לבעיה: הכניסה נכשלת עם שגיאת רשת.

## שלב 3: חימום לפני ההצגה (חשוב)

שירות חינמי ב-Render **נרדם אחרי 15 דקות בלי תנועה**, והעלייה הראשונה אחר כך לוקחת **כדקה**. לכן:
- 20 דקות לפני ההצגה פותחים בדפדפן: `https://examsys-demo-api.onrender.com/health` (מחכים ל-`ok`), ואז את כתובת האתר, ונכנסים פעם אחת.
- בזמן ההצגה כל קליק מחזיק אותו ער. אם יש הפסקה ארוכה (יותר מ-15 דקות), רעננו לפני שממשיכים.
- מה לומר אם הטעינה הראשונה איטית: "זו סביבת הדגמה בענן חינמי שנרדמת כשלא משתמשים בה. בסביבה אמיתית היא רצה ברציפות".
- אופציונלי: שירות ניטור חינמי (למשל UptimeRobot) שפונה ל-`/health` כל 5 דקות מחזיק אותו ער.

### תאריכים טריים
כל התאריכים בנתונים יחסיים ליום הטעינה ("מבחנים השבוע", "השלמה מחר"), ולכן הנתונים נטענים ביום הקמת המסד. לרענון סמוך להצגה (בלי shell): בשירות ה-API > **Environment** משנים את `DEMO_RESEED_TOKEN` לכל ערך אחר (למשל `2`) ושומרים. השרת יופעל מחדש, ימחק את נתוני הדמו ויבנה אותם מחדש (כשתי דקות וחצי, ובזמן הזה הנתונים חלקיים). **עושים זאת לפחות חצי שעה לפני ההצגה.** בלי שינוי הערך, הפעלה מחדש או רדימה **לא** מאפסות נתונים.

## אם Render מבקש תשלום על המסד: להשתמש ב-Neon

ב-Render מותר מסד Postgres חינמי **אחד** לכל חשבון. אם כבר יש אחד (גם לא בשימוש), ה-Blueprint הרגיל יבקש תשלום על המסד השני. הפתרון: `render-demo-neon.yaml`. זהה ל-`render-demo.yaml` אבל בלי מסד של Render, והמסד הוא Postgres חינמי של Neon (שלא פג אחרי 30 יום, אבל הוא נרדם אחרי 5 דקות בלי שימוש, וההתעוררות לוקחת שנייה-שתיים).

1. נכנסים ל-https://neon.com ונרשמים (חינם, בלי כרטיס אשראי).
2. **Create project**. שם חופשי (למשל `examsys-demo`), Postgres **16** (או גרסה חדשה יותר), **Region: AWS Europe (Frankfurt) / eu-central-1** (קרוב לשרת ב-Render).
3. אחרי היצירה: **Connect** (או Dashboard > **Connect to your database**). **לבטל את הסימון Connection pooling** (חשוב: צריך את החיבור **הישיר**, שבכתובת שלו אין `-pooler` בשם המארח). לבחור Database `neondb` (ברירת המחדל) ו-Role ברירת המחדל, ולהעתיק את המחרוזת, בצורה:
   `postgresql://USER:PASSWORD@ep-xxxx.eu-central-1.aws.neon.tech/neondb?sslmode=require`
   המחרוזת היא סוד: לא לשמור בגיט ולא לשלוח בצ'אט.
4. ב-Render: **New > Blueprint** > הריפו > ענף `deploy/demo` > **Blueprint Path: `render-demo-neon.yaml`**.
5. Render ישאל ערכים לפני היצירה. ב-`DATABASE_URL` **מדביקים את מחרוזת Neon** (בלי לשנות כלום, גם `postgresql://` ו-`?sslmode=require` כפי שהם: האפליקציה ממירה לבד ל-`postgresql+psycopg://`). ב-`SEED_PASSWORD` בוחרים סיסמה (לפחות 8 תווים). שאר הערכים אפשר להשאיר ריקים.
6. Apply. ההמשך זהה לשלבים 2 ואילך למעלה (בדיקה, חימום, תאריכים טריים). את `DATABASE_URL` אפשר להחליף אחר כך בלוח הבקרה: API > **Environment**.

מה חשוב לדעת:
- **חיבור ישיר, לא pooled.** טעינת הנתונים משתמשת בנעילת Postgres (`pg_try_advisory_lock`) שלא עובדת מאחורי ה-pgbouncer של Neon. אם בכל זאת הודבקה כתובת עם `-pooler`, סקריפט הטעינה מסיר את הסיומת בעצמו, אבל האפליקציה והמיגרציות ישתמשו בכתובת כפי שהודבקה. לכן להדביק ישיר.
- **התעוררות**: אחרי רדימה של המסד, הבקשה הראשונה איטית בשנייה-שתיים. החיבורים הישנים נזרקים אוטומטית (`pool_pre_ping`, `pool_recycle`), בלי שגיאה למשתמשת.
- **מגבלת החינם של Neon** (נפח אחסון ושעות חישוב חודשיות, ללא תפוגה ב-30 יום): לבדוק את המספרים העדכניים בעמוד התמחור של Neon. נתוני הדמו קטנים. לא נבדק מול Neon בפועל.
- `DATABASE_URL` לא נשמר בגיט: ב-Blueprint הוא `sync: false`.

**חלופה: לפנות את המקום ב-Render.** אם המסד החינמי הישן לא בשימוש: Render > **Dashboard** > המסד הישן > **Settings** > **Delete Database** (פעולה בלתי הפיכה, לוודא שאין בו נתונים נחוצים; אפשר קודם `pg_dump`). אחרי המחיקה אפשר להשתמש ב-`render-demo.yaml` הרגיל.

### שימוש בכל Postgres חיצוני אחר

האפליקציה לא תלויה בספק: הכול דרך `DATABASE_URL`. כל Postgres 16 ומעלה (Neon, Supabase, Aiven, שרת עצמאי) מתאים, כל עוד:
- כתובת בצורת `postgresql://...` או `postgres://...` (האפליקציה ממירה ל-`postgresql+psycopg://`), עם `?sslmode=require` אם הספק דורש TLS.
- **חיבור ישיר או pooler במצב session**, לא pooler במצב transaction (בעיה בנעילות advisory).
- מספיקים כמה חיבורים בו-זמנית (מאגר ברירת מחדל של SQLAlchemy: עד 15).
- להשתמש ב-`render-demo-neon.yaml` (או להסיר את הערך `fromDatabase` מ-`render-demo.yaml` ולהחליף ב-`sync: false`) ולהדביק את הכתובת.

## מגבלות החינם (לפי https://render.com/docs/free)

- **שרת נרדם** אחרי 15 דקות בלי תנועה, חזרה כדקה. 750 שעות הרצה חינם בחודש לכל החשבון.
- **מסד Postgres חינמי פג 30 יום אחרי יצירתו**, ויש עוד 14 יום לשדרג לפני שהוא נמחק לגמרי. אחרי זה נתוני הדמו אובדים. להקמה מחדש: למחוק את ה-Blueprint וליצור חדש. רק מסד חינמי אחד פעיל לכל חשבון (אם כבר יש: ראו "אם Render מבקש תשלום על המסד" למעלה).
- **אחסון קבצים זמני**: קבצים שמועלים נמחקים בכל הפעלה/רדימה. בדמו להעלות רק להצגה מיידית.
- **המתזמן** (תזכורות, צינתוקים אוטומטיים) רץ רק כשהשרת ער.
- **זיכרון**: 512MB. הטעינה רצה במקביל לשרת. לא נבדק על Render. אם בלוג מופיע `Out of memory`, להשתמש בטעינה מהמחשב (למטה) או לשדרג זמנית את ה-API ל-Starter.

## חלופה: טעינה מהמחשב (אם הטעינה ברקע נכשלת)

ב-Render, המסד > **Connections** > **External Database URL** (סוד, לא לשמור בגיט). מהמחשב, בתיקיית `backend`:

```bash
export DATABASE_URL='<External Database URL>' APP_ENV=staging SEED_PASSWORD='<אותה סיסמה>' JWT_SECRET='<כל מחרוזת של 32 תווים ומעלה>' FRONTEND_URL=https://examsys-demo-web.onrender.com
python scripts/demo_seed.py --migrate
```

הסקריפט מריץ מיגרציות וטוען, רק אם המסד ריק (או שהטעינה הקודמת נקטעה).

## הסקריפטים (כלליים, לא קשורים ל-Render)

- `backend/scripts/start_demo.py`: `alembic upgrade head`, מפעיל ברקע את `demo_seed.py`, ומחליף את עצמו ב-uvicorn מיד (פורט מהמשתנה `PORT`). עובד בכל מארח או ב-Docker.
- `backend/scripts/demo_seed.py`: טוען `python -m app.seed --demo-rich` רק כשאין סימון בטבלת `demo_seed_marker`. סימון קיים = לא נוגע. יש משתמשות בלי סימון (טעינה שנקטעה) = מאפס ובונה. `DEMO_RESEED_TOKEN` ששונה = איפוס מכוון. נעילת Postgres מונעת שתי טעינות במקביל. בהפעלה רגילה לעולם לא מאפס.
- קוד האפליקציה (`backend/app`, `frontend/src`) לא יודע על Render. הכול דרך משתני סביבה; מה שמיוחד ל-Render נמצא רק ב-`render-demo.yaml` ובמסמך הזה.

## מעבר למארח אחר (שרת של הסמינר או ספק אחר)

1. **משתני סביבה** להעתיק מהשירות (Render > Environment): `DATABASE_URL`, `JWT_SECRET` (להשאיר זהה כדי שהתחברויות קיימות יישארו תקפות), `APP_ENV`, `CORS_ORIGINS`, `FRONTEND_URL` (כתובות חדשות, https), `SEED_PASSWORD` (רק אם טוענים דמו), `EMAIL_BACKEND`, `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD`, `SMTP_FROM`, `CALLER_BACKEND`, `TWILIO_*`, `SECRETARY_PHONE`, `ENABLE_SCHEDULER`, `UPLOAD_DIR`, `TZ`, ולדמו בלבד `DEMO_EMAIL_BASE`/`DEMO_PEOPLE_JSON`. בייצור: `APP_ENV=production`, בלי seed.
2. **מסד נתונים**: מהישן `pg_dump --format=custom --no-owner --no-acl "<URL ישן>" -f exam.dump`, ובחדש `pg_restore --no-owner --no-acl --clean --if-exists -d "<URL חדש>" exam.dump`. אחר כך `alembic upgrade head`. נדרש Postgres 16 ומעלה.
3. **שרת**: `pip install -r backend/requirements.txt`, ואז `python scripts/start_demo.py` (או `alembic upgrade head` ו-`uvicorn app.main:app --host 0.0.0.0 --port $PORT --proxy-headers --forwarded-allow-ips='*'`). אפשר גם `backend/Dockerfile`. תיקיית `UPLOAD_DIR` צריכה אחסון קבוע.
4. **פרונט**: `cd frontend && npm ci && VITE_API_URL=https://<כתובת ה-API החדשה> npm run build`, ומגישים את `dist/` מכל שרת קבצים סטטי עם fallback ל-`/index.html` (SPA). הכתובת נצרבת בבנייה, לכן בונים מחדש אחרי כל שינוי כתובת.
5. לעדכן `CORS_ORIGINS` ו-`FRONTEND_URL` לכתובת האתר החדשה.
