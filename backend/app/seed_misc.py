"""נתוני דמו עשירים, חלק 5: ייבוא ודוח התנגשויות, בחנים, צינתוקים ומיילים, התראות לכל תפקיד, היסטוריה. ראו seed_rich.py."""
from __future__ import annotations

from collections import defaultdict
from datetime import datetime, time, timedelta

from .clock import now
from .models import (
    ApprovalRequest, CallLog, Clash, DebtStatus, DigestRun, EmailOutbox, Event, EventSource, EventStatus, EventType, ExamOutcome,
    GradReminder, GradReminderRecipient, History, ImportJob, ImportRow, ImportStatus, MakeupRequest, MakeupSlot,
    Notification, PostponeRequest, QuizRecord, Role, Student, StudentStatus, User, VoiceCall, VoiceCallStatus,
)
from .models import Debt
from .seed_events import teacher
from .seed_rich import Rich
from .services import events as ev
from .services.board_import import ALREADY_ON_BOARD, GROUP_UNKNOWN
from .services.notify import notify, render_email
from .services.util import fmt_date, fmt_time


def imports(r: Rich) -> None:
    db, rng, T = r.db, r.rng, r.T
    sara, rivka, chana = r.user("sara"), r.user("rivka"), r.user("chana")
    # אירועים שהגיעו מהלוח המיובא: חלק מהאירועים העתידיים
    future = [e for e in r.events if e.status == EventStatus.published and e.date > T and e.source == EventSource.manual
              and e.type in (EventType.internal_exam, EventType.submission, EventType.project)]
    imported = rng.sample(future, 34)
    for e in imported:
        e.source = EventSource.import_
        e.typed_by_id = sara.id
    job = ImportJob(kind="board", filename="לוח-מבחנים-מחצית-א.xlsx", file_hash="demo-board-1", user_id=sara.id,
                    status=ImportStatus.committed, created_at=now() - timedelta(days=9, hours=2),
                    committed_at=now() - timedelta(days=9, hours=1))
    db.add(job)
    db.flush()
    # ההתנגשות האמיתית מהלוח המיובא: שני מבחנים באותו יום ובשעות חופפות, לתלמידות משותפות (נוצרו ב-focus_events)
    if r.import_conflict:
        ea, eb = r.import_conflict
        for f in ev.check_event(db, eb):
            if f.kind == "clash" and f.event_id == ea.id:
                db.add(Clash(event_id=eb.id, existing_event_id=ea.id, kind="clash", subkind=f.subkind,
                             student_ids=list(f.student_ids), source="import", import_id=job.id))
    job.counts = {"total": 44, "valid": 36, "unmatched": 3, "duplicate": 3, "error": 2, "saved": 36, "queued": 3}
    cols = ["סוג", "שם או מקצוע", "קבוצה", "תאריך", "שעה", "מורה"]
    unknown = [("מבחן", "מבוא לפסיכולוגיה", "שנה ג' – סדנה"), ("מבחן", "אנגלית מתקדמת", "קבוצת שבת"),
               ("הגשה", "עבודת גמר", "שנה ד'")]
    for i, (typ, title, grp) in enumerate(unknown):
        d = T + timedelta(days=14 + i * 4)
        db.add(ImportRow(import_id=job.id, row_no=12 + i * 9, status="unmatched", error=GROUP_UNKNOWN,
                         raw=dict(zip(cols, [typ, title, grp, d.strftime("%d/%m/%Y"), "09:00", teacher(r)]))))
    for i in range(3):
        e = rng.choice(imported)
        db.add(ImportRow(import_id=job.id, row_no=30 + i, status="duplicate", error=ALREADY_ON_BOARD,
                         raw=dict(zip(cols, ["מבחן", e.title.split(" – ")[0], "", e.date.strftime("%d/%m/%Y"), "09:00", ""]))))
    for i in range(2):
        db.add(ImportRow(import_id=job.id, row_no=40 + i, status="error", error="תאריך לא תקין",
                         raw=dict(zip(cols, ["מבחן", "מדעי הטבע", "מדעים וטכנולוגיה", "31/02/2027", "09:00", ""]))))
    # ייבואים נוספים בהיסטוריה
    other = [
        ("students", "תלמידות-תשפז.xlsx", rivka, 62, ImportStatus.committed, {"total": 470, "valid": 468, "unmatched": 0,
                                                                              "duplicate": 2, "error": 0, "saved": 468, "queued": 0}),
        ("staff", "צוות-ומרכזות.xlsx", rivka, 61, ImportStatus.committed, {"total": 31, "valid": 31, "unmatched": 0,
                                                                          "duplicate": 0, "error": 0, "saved": 31, "queued": 0}),
        ("board", "לוח-מבחנים-מחצית-א-גרסה-ראשונה.xlsx", sara, 27, ImportStatus.cancelled,
         {"total": 40, "valid": 30, "unmatched": 6, "duplicate": 0, "error": 4, "saved": 0, "queued": 0}),
        ("quiz", "בחנים-אנגלית.xlsx", r.user("ayelet"), 16, ImportStatus.committed,
         {"total": 9, "valid": 8, "unmatched": 1, "duplicate": 0, "error": 0, "saved": 8, "queued": 1}),
        ("quiz", "בחנים-גרפיקה.xlsx", r.user("naomi"), 11, ImportStatus.committed,
         {"total": 6, "valid": 6, "unmatched": 0, "duplicate": 0, "error": 0, "saved": 6, "queued": 0}),
        ("viewing", "צפייה-בשיעור-מצולם-דצמבר.xlsx", chana, 5, ImportStatus.committed,
         {"total": 24, "valid": 24, "unmatched": 0, "duplicate": 0, "error": 0, "saved": 24, "queued": 0}),
        ("quiz", "בחנים-חינוך-מיוחד.xlsx", r.user("miriam"), 1, ImportStatus.preview,
         {"total": 12, "valid": 11, "unmatched": 1, "duplicate": 0, "error": 0, "saved": 0, "queued": 0}),
    ]
    jobs = []
    for kind, fname, who, days_ago, status, counts in other:
        j = ImportJob(kind=kind, filename=fname, file_hash=f"demo-{kind}-{days_ago}", user_id=who.id, status=status,
                      counts=counts, created_at=now() - timedelta(days=days_ago, hours=3))
        if status == ImportStatus.committed:
            j.committed_at = j.created_at + timedelta(minutes=14)
        db.add(j)
        jobs.append(j)
    db.flush()
    # בחנים ונוכחות בצפייה (נרשמות רק מי שלא עברה / שנעדרה)
    sub_by = r.subjects
    spec_stu = lambda name: sorted(r.by_spec[r.specs[name].id])  # noqa: E731
    plans = [(jobs[3], "quiz", "בוחן 2", "ספרות אנגלית", "הוראת אנגלית", 8), (jobs[4], "quiz", "בוחן 1", "תוכנות עיצוב", "גרפיקה", 6),
             (jobs[5], "viewing", "צפייה בשיעור מצולם – אבחון", "לקויות למידה", "חינוך מיוחד", 24)]
    for j, kind, item, subj, spec, n in plans:
        sids = spec_stu(spec)
        for i in range(n):
            sid = sids[(i * 7) % len(sids)]
            db.add(QuizRecord(kind=kind, item_name=item, date=T - timedelta(days=rng.randint(3, 14)),
                              subject_id=sub_by[subj].id, student_id=sid, present=(kind == "viewing" and i % 5 != 0),
                              result=None if kind == "viewing" else ExamOutcome.fail,
                              import_id=j.id))
    db.add(ImportRow(import_id=jobs[3].id, row_no=7, status="unmatched", error="ת\"ז לא קיימת במערכת",
                     raw={"ת\"ז": "312000007", "פריט": "בוחן 2", "תאריך": (T - timedelta(days=16)).isoformat(),
                          "מקצוע": "ספרות אנגלית"}))
    db.add(ImportRow(import_id=jobs[6].id, row_no=4, status="unmatched", error="ת\"ז לא קיימת במערכת",
                     raw={"ת\"ז": "215500019", "פריט": "בוחן 1", "תאריך": T.isoformat(), "מקצוע": "הוראה מתקנת"}))
    db.flush()
    r.counts["import_jobs"] = db.query(ImportJob).count()
    r.counts["board_clashes"] = db.query(Clash).count()


def grad_reminders(r: Rich) -> None:
    db = r.db
    rem = GradReminder(date=r.T - timedelta(days=45), status="sent", channels=["email", "call"])
    db.add(rem)
    db.flush()
    for g in [s for s in r.graduates if s.grad_status and s.grad_status.value == "no_cert"][:8]:
        db.add(GradReminderRecipient(reminder_id=rem.id, student_id=g.id))
    db.flush()


def scheduled_calls(r: Rich) -> None:
    """רשומת שיחה "מתוזמנת" בספק לכל צינתוק מתוכנן (כמו שהמערכת רושמת ביום השליחה)."""
    db, rng = r.db, r.rng
    n = 0
    for c in db.query(VoiceCall).filter(VoiceCall.status == VoiceCallStatus.planned).all():
        live = [i for i in c.items if not i.cancelled]
        if not live:
            continue
        it = live[0]
        text = ("שלום, מזכירות הסמינר. תזכורת למבחן השלמה: "
                f"{it.request.debt.event.title} ב-{fmt_date(it.request.slot.date)} בשעה {fmt_time(it.request.slot.time)}.")
        at = datetime.combine(c.send_date, time(9, 0) if c.send_morning else time(17, rng.choice([0, 15, 30])))
        db.add(CallLog(phone=c.student.phone or "054-555-0000", student_id=c.student_id, text=text, ref=f"call-{c.id}",
                       status="scheduled", scheduled_at=at, provider="dummy", attempts=0, created_at=now() - timedelta(hours=rng.randint(1, 50))))
        n += 1
    db.flush()
    r.counts["calls_scheduled"] = n


# ---------------- התראות ומיילים לכל תפקיד ----------------

def staff_notifications(r: Rich) -> None:
    """התראות שהמערכת שולחת ולא נוצרו בתהליכים למעלה: למנהלות, למזכירות ולמרכזות (בנוסף לאמיתיות)."""
    db, rng, T = r.db, r.rng, r.T
    rivka, leah = r.user("rivka"), r.user("leah")
    n_stu = db.query(Student).filter(Student.status == StudentStatus.active).count()
    open_debts = db.query(Debt).filter(Debt.status.in_([DebtStatus.open, DebtStatus.in_progress])).count()
    items = {
        rivka: [("system", "הגיבוי הלילי הסתיים בהצלחה", "כל הנתונים נשמרו", "/admin"),
                ("import_done", "ייבוא לוח המבחנים הסתיים", "36 אירועים נשמרו, 3 שורות ממתינות לשיוך ו-2 התנגשויות", "/import-clashes"),
                ("report", "דוח שבועי: חובות פתוחות", f"{open_debts} חובות השלמה פתוחות, מתוכן {db.query(Debt).filter(Debt.created_at < now() - timedelta(days=90), Debt.status.in_([DebtStatus.open, DebtStatus.in_progress])).count()} ותיקות", "/reports/old-debts"),
                ("user_new", "נוספה משתמשת חדשה למערכת", "הודיה פרלמן נוספה כמזכירה", "/admin"),
                ("approval_overdue", "בקשת אישור ממתינה מעל 24 שעות", "מבחן בהוראה מתקנת, ממתין למרכזת", "/super/requests")],
        leah: [("report", "סיכום שבועי למנהלת", f"{n_stu} תלמידות פעילות, מבחנים השבוע: 12, בקשות ממתינות: 9", "/home"),
               ("import_done", "ייבוא תלמידות הסתיים", "468 תלמידות נטענו, 2 כפולות", "/secretary/students"),
               ("approval_overdue", "בקשות אישור שממתינות לתפקיד-על", "2 בקשות עברו את זמן התגובה", "/super/requests"),
               ("system", "ההגדרות של המערכת עודכנו", "שעות פתיחה לאישורים", "/admin/settings")],
    }
    for sec in ("sara", "hodaya", "aliza", "yael"):
        u = r.user(sec)
        items[u] = [("makeup_day", "מחר מועד השלמה", "יש נבחנות רשומות. כדאי להדפיס את הרשימה", "/secretary/today"),
                    ("payment", "תשלומי השלמה שממתינים", "יש נבחנות שאושרו וממתינות לתשלום", "/secretary/today"),
                    ("list_pending", "רשימת נוכחות שממתינה להזנה", "מבחן שהתקיים בשבוע שעבר", "/secretary/today"),
                    ("queue", "שורות ייבוא שממתינות לשיוך", "3 שורות מהלוח המיובא", "/secretary/queue")]
    for coord in [u for u in r.users.values() if u.has(Role.coordinator)]:
        n_mine = db.query(Event).filter(Event.owner_id == coord.id, Event.date >= T, Event.date <= T + timedelta(days=7),
                                        Event.status == EventStatus.published).count()
        items.setdefault(coord, []).append(
            ("week", "מה מחכה לך השבוע", f"{n_mine} אירועים בשבוע הקרוב, כולל מבחנים של התלמידות שלך" if n_mine else "אין אירועים השבוע, כדאי לבדוק את הלוח", "/home"))
    t0 = now()
    for u, rows in items.items():
        for i, (kind, title, body, link) in enumerate(rows):
            n = notify(db, u, kind, title, body=body, link=link, needs_action=kind in ("queue", "approval_overdue", "list_pending"))
            if n is not None:
                n.created_at = t0 - timedelta(hours=rng.randint(1, 60))


def digests_and_emails(r: Rich) -> None:
    """סיכומים יומיים ותיבת מיילים (התיבה בדמו): מיילי התראה לצוות ולתלמידות, וסיכום בוקר לכל מרכזת."""
    db, rng, T = r.db, r.rng, r.T
    coords = [u for u in r.users.values() if u.has(Role.coordinator)]
    for u in coords:
        for k in range(1, 6):
            d = T - timedelta(days=k)
            if d.weekday() == 5:
                continue
            cnt = rng.randint(2, 9)
            db.add(DigestRun(user_id=u.id, run_date=d, item_count=cnt, sent_at=datetime.combine(d, time(7, 30))))
            html = render_email(f"סיכום יומי: {cnt} פריטים שדורשים טיפול", "בקשות אישור, בקשות דחייה והשלמות שממתינות לך.", "/home")
            db.add(EmailOutbox(to=u.email or "", subject=f"סיכום יומי: {cnt} פריטים שדורשים טיפול", html=html,
                               status="sent", created_at=datetime.combine(d, time(7, 30))))
    # מיילים של התראות חשובות (דחוף, בקשות אישור, השלמות)
    notes = db.query(Notification).filter(Notification.user_id.isnot(None)).order_by(Notification.id).all()
    chosen = [n for n in notes if n.urgent or n.kind in ("approval_request", "makeup_request_new", "postpone_new")]
    rng.shuffle(chosen)
    for n in chosen[:120]:
        u = db.get(User, n.user_id)
        if u is None or not u.email:
            continue
        status = "failed" if rng.random() < 0.02 else "sent"
        db.add(EmailOutbox(to=u.email, subject=n.title, html=render_email(n.title, n.body, n.link), status=status,
                           created_at=n.created_at))
    db.flush()
    # שורות המייל שנוצרו בתהליכים: פזורות בשבועיים האחרונים
    rows = db.query(EmailOutbox).order_by(EmailOutbox.id).all()
    base = now()
    for i, row in enumerate(rows):
        if row.created_at >= base - timedelta(minutes=30):
            row.created_at = base - timedelta(hours=rng.uniform(0.5, 320))
    r.counts["emails"] = len(rows)


def normalize_notifications(r: Rich) -> None:
    """פיזור זמני ההתראות על פני ימים אחרונים, ו"נקראה" לרוב: בכל פעמון כמה פריטים טריים שלא נקראו."""
    db, rng = r.db, r.rng
    by_user: dict[int | None, list[Notification]] = defaultdict(list)
    for n in db.query(Notification).order_by(Notification.id).all():
        by_user[n.user_id if n.user_id else -(n.student_id or 0)].append(n)
    t_now = now()
    for key, rows in by_user.items():
        total = len(rows)
        fresh = max(3, min(9, total // 4))
        for i, n in enumerate(rows):
            if i >= total - fresh:  # הטריים: בשעות האחרונות, לא נקראו
                n.read = False
                n.created_at = t_now - timedelta(minutes=rng.randint(8, 60 * 20))
            else:
                frac = (i + 1) / max(1, total - fresh)
                n.created_at = t_now - timedelta(hours=26 + (1 - frac) * 24 * 11 + rng.uniform(0, 5))
                n.read = rng.random() < 0.85 if not n.needs_action else rng.random() < 0.4
    # טיפול: התראות "דורשות טיפול" שכבר טופלו
    db.flush()


def backdate_history(r: Rich) -> None:
    """רשומות ההיסטוריה נוצרו עכשיו: מפזרים אותן אחרי רגע היצירה של הישות שלהן, לפי הסדר."""
    db, rng = r.db, r.rng
    t_now = now()
    anchors: dict[tuple[str, int], datetime] = {}
    for e in db.query(Event.id, Event.created_at, Event.date):
        anchors[("event", e.id)] = e.created_at
    for d in db.query(Debt.id, Debt.created_at):
        anchors[("debt", d.id)] = d.created_at
    for m in db.query(MakeupRequest.id, MakeupRequest.created_at):
        anchors[("makeup_request", m.id)] = m.created_at
    for p in db.query(PostponeRequest.id, PostponeRequest.created_at):
        anchors[("postpone", p.id)] = p.created_at
    for a in db.query(ApprovalRequest.id, ApprovalRequest.created_at):
        anchors[("approval", a.id)] = a.created_at
    for s in db.query(MakeupSlot.id, MakeupSlot.created_at):
        anchors[("slot", s.id)] = s.created_at
    for c in db.query(VoiceCall.id, VoiceCall.created_at):
        anchors[("call", c.id)] = c.created_at
    event_dates = {e.id: e.date for e in db.query(Event.id, Event.date)}
    seen: dict[tuple[str, int], int] = defaultdict(int)
    last: dict[tuple[str, int], datetime] = {}
    for h in db.query(History).order_by(History.id).all():
        key = (h.entity_type, h.entity_id)
        base = anchors.get(key)
        if base is None:
            h.created_at = t_now - timedelta(days=rng.uniform(0.1, 12))
            continue
        k = seen[key]
        seen[key] += 1
        if k == 0:
            t = base
        else:
            prev = last[key]
            t = prev + timedelta(minutes=rng.randint(25, 60 * 7))
            if h.entity_type == "event" and event_dates.get(h.entity_id) and event_dates[h.entity_id] < t_now.date():
                t = max(t, datetime.combine(event_dates[h.entity_id], time(13, 0)) + timedelta(minutes=k * 3))
        t = min(t, t_now - timedelta(minutes=rng.randint(1, 30)))
        t = max(t, last.get(key, t))
        last[key] = t
        h.created_at = t
    db.flush()


def run(r: Rich) -> None:
    imports(r)
    grad_reminders(r)
    scheduled_calls(r)
    staff_notifications(r)
    digests_and_emails(r)
    normalize_notifications(r)
    backdate_history(r)
