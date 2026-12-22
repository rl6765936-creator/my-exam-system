"""נתוני דמו עשירים, חלק 3: תוצאות מבחנים, חובות, מועדי השלמה ובקשות השלמה בכל הסטטוסים. ראו seed_rich.py.

הכול רץ דרך שכבת השירותים (נוכחות, חובות, בקשות, אישור זכאות, תשלום, תוצאות), כדי שהמצבים יהיו אמיתיים.
"""
from __future__ import annotations

from datetime import date, datetime, time, timedelta

from fastapi import HTTPException

from .clock import now
from .models import (
    AttStatus, CallLog, Debt, DebtReason, DebtStatus, Event, EventType, GroupType, MakeupRequest, MakeupSlot, MRStatus,
    SlotStatus, User, VoiceCall, VoiceCallItem, VoiceCallStatus,
)
from .seed_events import make_event, school_days_between
from .seed_rich import Rich
from .services import after_exam as ae
from .services import makeup as mk
from .services import makeup_payment as payment
from .services import makeup_placement as placement
from .services.notify import notify_many, users_with
from .services.util import fmt_date, fmt_time

ABSENT_RATE = 0.065
FAIL_RATE = 0.07
REASONS_TXT = ["מחלה", "שמחה משפחתית", "התנגשות עם מבחן אחר", "שני מבחנים באותו יום", "צרכי הסמינר", "אחר"]
OTHER_TEXT = ["היה לי אירוע משפחתי דחוף", "הייתי אצל רופא", "בעיה בהגעה בשל מזג האוויר", "טיפול רפואי שנקבע מראש"]


def student_users(r: Rich) -> dict[int, User]:
    return {u.student_id: u for u in r.db.query(User).filter(User.student_id.isnot(None)).all() if u.student_id is not None}


def details_for(r: Rich, reason: str, on: date) -> tuple[dict | None, str | None]:
    """(פרטים לפי עילה, טקסט חופשי) כפי שהטופס של התלמידה שולח."""
    if reason == "מחלה":
        return {"from": (r.T - timedelta(days=r.rng.randint(1, 4))).isoformat()}, None
    if reason == "שמחה משפחתית":
        return {"simcha_type": r.rng.choice(["wedding", "brit", "bar_mitzvah", "bat_mitzvah"]),
                "date": on.isoformat(), "kinship": r.rng.choice([1, 2, 2, 3])}, None
    if reason == "אחר":
        return None, r.rng.choice(OTHER_TEXT)
    return None, None


def _attendance(r: Rich, e: Event, actor: User, absent_rate: float, fail_rate: float) -> set[int]:
    failed: set[int] = set()
    for sid in sorted(r.group_ids(e.group_type, e.group_id)) + sorted(_extra(r, e)):
        absent = r.rng.random() < absent_rate
        ae.set_attendance(r.db, e, sid, AttStatus.absent if absent else AttStatus.present, actor, "import")
        if not absent and r.rng.random() < fail_rate:
            failed.add(sid)
    return failed


def _extra(r: Rich, e: Event) -> list[int]:
    from .models import EventParticipant
    base = set(r.group_ids(e.group_type, e.group_id))
    return [p.student_id for p in r.db.query(EventParticipant).filter_by(event_id=e.id) if p.student_id not in base]


def old_events(r: Rich) -> None:
    """מבחנים של סוף השנה שעברה (לפני שלושה חודשים ויותר): חובות ותיקות, גם של בוגרות."""
    rng = r.rng
    days = school_days_between(r, date(2026, 5, 12), date(2026, 7, 2))
    spec_names = list(r.specs)
    r.old_events = []
    for _ in range(14):
        n = rng.choice(spec_names)
        sub = rng.choice(r.spec_subjects[n])
        grads = [g.id for g in r.graduates if any(sp.name == n for sp in g.specializations)]
        d = rng.choice(days)
        owner = r.db.get(User, sub.coordinator_id)
        e = make_event(r, owner, EventType.internal_exam, f"{sub.name} – מבחן מסכם שנתי", sub,
                       GroupType.specialization, r.specs[n].id, d, "09:00", duration_minutes=120,
                       teacher_name=f"הגב' {rng.choice(['לנדאו', 'גבאי', 'פרץ', 'סגל', 'חדד'])}",
                       created_days_before=25, extra_ids=grads)
        r.old_events.append(e)
    r.db.flush()
    for e in sorted(r.old_events, key=lambda x: x.date):
        owner = r.db.get(User, e.owner_id)
        failed = _attendance(r, e, owner, 0.07, 0.0)
        ae.mark_list_pending(r.db, e)
        ae.enter_failed(r.db, e, failed, owner)
        e.list_pending_since = e.date + timedelta(days=1)
    r.db.flush()
    for d in r.db.query(Debt).filter(Debt.event_id.in_([e.id for e in r.old_events])).all():
        d.created_at = datetime.combine(d.event.date + timedelta(days=rng.randint(2, 6)), time(10, 30))
        r.old_debt_ids.append(d.id)


def results(r: Rich) -> None:
    """נוכחות ותוצאות לכל מבחן שעבר. כמה מהאחרונים בלי נוכחות או עם נוכחות בלבד (מונים אמיתיים בבית)."""
    rng = r.rng
    exams = sorted(r.exams_past, key=lambda e: e.date)
    last = [e for e in exams if e.date >= r.T - timedelta(days=9)]
    skip = set(x.id for x in last[-3:-1]) if len(last) >= 3 else set()
    pend = set(x.id for x in last[-1:] + exams[-6:-4])
    r.exams_no_att = [e for e in exams if e.id in skip]
    for e in exams:
        owner = r.db.get(User, e.owner_id)
        if e.id in skip:
            continue
        failed = _attendance(r, e, owner, ABSENT_RATE, FAIL_RATE)
        ae.mark_list_pending(r.db, e)
        e.list_pending_since = e.date + timedelta(days=1)
        if e.id in pend:
            continue  # נוכחות הוזנה, ורשימת מי שלא עברה עוד לא
        ae.enter_failed(r.db, e, failed, owner)
    r.db.flush()
    # תאריך יצירת החובות והבקשות: אחרי המבחן, לא "עכשיו"
    for d in r.db.query(Debt).filter(Debt.event_id.in_([e.id for e in exams])).all():
        d.created_at = datetime.combine(min(d.event.date + timedelta(days=rng.randint(1, 3)), r.T), time(9, 40))
        for mr in d.requests:
            mr.created_at = d.created_at + timedelta(minutes=rng.randint(5, 40))
    r.db.flush()


def _set_placed_past(r: Rich, mr: MakeupRequest, slot: MakeupSlot, actor: User | None, sec: User) -> None:
    mr.slot_id = slot.id
    mr.placement_approved_by_id = sec.id
    mr.placement_approved_at = datetime.combine(slot.date - timedelta(days=r.rng.randint(5, 9)), time(11, 0))
    r.db.flush()
    r.db.refresh(mr, ["slot"])
    mk.set_mr_status(r.db, mr, MRStatus.placed, actor)


def past_slots(r: Rich) -> None:
    """מועדי השלמה שהתקיימו (ואחד שממתין לתוצאות), עם נבחנות ותוצאות."""
    db, rng, T = r.db, r.rng, r.T
    sec = r.user("sara")
    susers = student_users(r)
    offsets = [-44, -37, -30, -23, -16, -9, -3]
    r.past_slots = []
    for off in offsets:
        d = T + timedelta(days=off)
        while not r.sd.is_school_day(d) or d.weekday() == 4:
            d -= timedelta(days=1)
        s = MakeupSlot(date=d, time=time(rng.choice([14, 14, 15]), rng.choice([0, 30])), created_by_id=sec.id,
                       created_at=datetime.combine(d - timedelta(days=12), time(9, 0)))
        db.add(s)
        r.past_slots.append(s)
    db.flush()
    held_last = r.past_slots[-1]

    debts = db.query(Debt).filter(Debt.status.in_([DebtStatus.open, DebtStatus.in_progress])).order_by(Debt.id).all()
    placed_by_slot: dict[int, list[MakeupRequest]] = {s.id: [] for s in r.past_slots}
    pool = [d for d in debts if d.id not in set(r.old_debt_ids) and d.event.date < T - timedelta(days=8)]
    for d in pool:
        cands = [s for s in r.past_slots if s.date >= d.event.date + timedelta(days=6)]
        if not cands or rng.random() > 0.78:
            continue
        if d.reason == DebtReason.absent and d.event.date >= T - timedelta(days=50):
            continue  # היעדרות אחרונה: הבקשה עוד בתהליך (בקשות העתיד)
        slot = rng.choice(cands)
        mr = mk.active_request(d)
        student = d.student
        stu_user = susers.get(student.id)
        coord = mk.subject_coordinator(db, d)
        if mr is None:  # נעדרה: בקשה, אישור זכאות ושיבוץ
            reason = rng.choice(["מחלה", "שמחה משפחתית", "מחלה", "שני מבחנים באותו יום", "אחר"])
            details, free = details_for(r, reason, slot.date)
            mr = placement._new_request(db, d, MRStatus.awaiting_eligibility, stu_user, slot=slot,
                                        reason=placement.reason_text(db, reason, free), details=details)
            mr.eligibility_by_id = coord.id if coord else None
            mr.eligibility_at = datetime.combine(slot.date - timedelta(days=rng.randint(5, 10)), time(12, 0))
            mr.created_at = mr.eligibility_at - timedelta(days=1)
        if mr.status not in (MRStatus.awaiting_session_choice, MRStatus.awaiting_eligibility):
            continue
        _set_placed_past(r, mr, slot, None, sec)
        placed_by_slot[slot.id].append(mr)

    for slot in r.past_slots:
        mrs = placed_by_slot[slot.id]
        mk.set_session_status(db, slot, SlotStatus.held, sec)
        if slot is held_last:
            continue  # ממתין להזנת תוצאות
        for mr in mrs:
            roll = rng.random()
            coord = mk.subject_coordinator(db, mr.debt) or sec
            if roll < 0.68:
                mk.set_result(db, mr, "passed", coord)
            elif roll < 0.85:
                mk.set_result(db, mr, "failed", coord)
            else:
                mk.set_result(db, mr, "no_show", coord, reason=rng.choice(["חלתה בבוקר המבחן", "בעיית הגעה", "שכחה"]))
        mk.complete_if_empty(db, slot, sec)
        if slot.status == SlotStatus.held:
            mk.set_session_status(db, slot, SlotStatus.completed, sec)
    db.flush()
    r.counts["makeup_past_examinees"] = sum(len(v) for v in placed_by_slot.values())


def future_slots(r: Rich) -> None:
    db, rng, T = r.db, r.rng, r.T
    sec = r.user("sara")
    offsets = [1, 4, 8, 12, 17, 24, 33, 45]
    r.future_slots = []
    days = [d for d in school_days_between(r, T + timedelta(days=1), T + timedelta(days=60))]
    all_subjects = list(r.subjects.values())
    cover = {s.id: set(rng.sample(range(len(offsets)), 5)) for s in all_subjects}
    for i, off in enumerate(offsets):
        d = next((x for x in days if x >= T + timedelta(days=off)), days[-1])
        slot = MakeupSlot(date=d, time=time(rng.choice([14, 15, 16]), rng.choice([0, 30])), created_by_id=sec.id,
                          created_at=datetime.combine(max(T - timedelta(days=rng.randint(3, 12)), d - timedelta(days=30)),
                                                      time(9, 20)) if i < 5 else now() - timedelta(hours=rng.randint(3, 40)))
        slot.subjects = [s for s in all_subjects if i in cover[s.id]]
        db.add(slot)
        r.future_slots.append(slot)
    db.flush()
    for s in r.future_slots:
        from .services.makeup_sessions import _names, _when
        notify_many(db, users_with(db, "coordinator"), kind="session_published", title=f"פורסם מועד השלמה: {_when(s)}",
                    body=_names(s), link=f"/slots/{s.id}", ref_type="slot", ref_id=s.id)


def _slot_for(r: Rich, debt: Debt, *, prefer_soon: bool = False, min_gap_days: int = 0) -> MakeupSlot | None:
    opts = [s for s in r.future_slots if placement.slot_matches(s, debt) and s.status in placement.OPEN_SESSION
            and s.date >= r.T + timedelta(days=min_gap_days)]
    opts = [s for s in opts if not mk.day_is_full(r.db, debt.student_id, s.date)]
    if not opts:
        return None
    if prefer_soon:
        return opts[0]
    w = [max(1, 9 - i) for i in range(len(opts))]
    return r.rng.choices(opts, w)[0]


def _try(r: Rich, label: str, fn, *a, **kw):
    """שגיאת כלל עסקי (409/400) בנתוני דמו = מדלגים על הפריט, ולא מפילים את כל ה-seed."""
    try:
        with r.db.begin_nested():
            return fn(*a, **kw)
    except HTTPException:
        r.counts["skipped_" + label] = r.counts.get("skipped_" + label, 0) + 1
        return None


def future_flows(r: Rich) -> None:
    """שיבוץ מי שלא עברה לימים הקרובים, ובקשות השלמה (נעדרה) בכל הסטטוסים."""
    db, rng, T = r.db, r.rng, r.T
    sec = r.user("sara")
    susers = student_users(r)
    open_debts = db.query(Debt).filter(Debt.status.in_([DebtStatus.open, DebtStatus.in_progress])).order_by(Debt.id).all()
    old_ids = set(r.old_debt_ids)

    # "לא עברה": בקשה בלי יום (אין מה לבחור כשעוד לא פורסם יום) משובצת לאחד הימים הקרובים
    for d in open_debts:
        mr = mk.active_request(d)
        if mr is None or mr.status != MRStatus.awaiting_session_choice or d.reason != DebtReason.failed:
            continue
        slot = _slot_for(r, d)
        if slot is None:
            continue
        _try(r, "place_failed", placement._place, db, mr, slot, None, "שיבוץ אוטומטי: לא עברה")
        if mr.status == MRStatus.placed:
            mr.call_pref = rng.choice([_pref("1_day"), _pref("2_days"), _pref("morning"), _pref("1_day")])
            placement._notify_placed(db, mr, f"לא עברת את המבחן ב{d.event.title}: שובצת להשלמה",
                                     f"{placement._when(slot)}. אם היום לא מתאים לך, אפשר לבחור יום אחר")

    # "נעדרה": בקשות באופנים שונים
    absent = [d for d in open_debts if d.reason == DebtReason.absent and d.id not in old_ids and mk.active_request(d) is None
              and d.status == DebtStatus.open and d.event.date >= T - timedelta(days=50)]
    fates = (["pending"] * 14 + ["pending_urgent"] * 5 + ["approved"] * 6 + ["unpaid"] * 7 + ["paid"] * 6
             + ["rejected"] * 6 + ["cancelled"] * 2 + ["expired"] * 2 + ["change"] * 3 + ["open"] * 10)
    rng.shuffle(fates)
    r.fate_log = {}
    for d, fate in zip(absent, fates + ["open"] * len(absent)):
        if fate == "open":
            continue
        stu_user = susers.get(d.student_id)
        coord = mk.subject_coordinator(db, d) or r.user("miriam")
        slot = _slot_for(r, d, prefer_soon=(fate == "pending_urgent"), min_gap_days=1)
        if slot is None:
            continue
        reason = rng.choice(REASONS_TXT[:2] + REASONS_TXT[:2] + REASONS_TXT[2:])
        details, free = details_for(r, reason, slot.date)
        mr = _try(r, "request", placement.request_makeup, db, d, slot, reason, free, stu_user, details=details,
                  note=rng.choice([None, "יש אישור רפואי"] if reason == "מחלה" else [None, None, "אשמח לדעת בהקדם", "החתונה בעיר אחרת"]))
        if mr is None:
            continue
        mr.created_at = now() - timedelta(hours=rng.randint(2, 100))
        r.fate_log[mr.id] = fate
        if fate in ("pending", "pending_urgent"):
            continue
        if fate == "rejected":
            _try(r, "decide", placement.decide, db, [mr], coord, False,
                 rng.choice(["אין אישור על האירוע", "ההיעדרות לא מוצדקת לפי הנהלים", "כבר ניתנה הזדמנות נוספת"]),
                 show_note=rng.random() < 0.4)
        elif fate == "cancelled":
            _try(r, "withdraw", placement.withdraw, db, mr, stu_user, None)
        elif fate == "expired":
            mk.set_mr_status(db, mr, MRStatus.expired, None, "המרכזת לא אישרה עד יום לפני ההשלמה")
            mk.set_debt_status(db, d, DebtStatus.open, None)
        elif fate in ("approved", "change"):
            _try(r, "decide", placement.decide, db, [mr], coord, True, None)
            if fate == "change" and mr.status == MRStatus.placed:
                _try(r, "withdraw", placement.withdraw, db, mr, stu_user, "השתנה לי המצב, אפשר יום אחר?")
        else:  # unpaid / paid: התשלום במזכירות נדרש
            payment._suspended = False
            try:
                _try(r, "decide", placement.decide, db, [mr], coord, True, None)
            finally:
                payment._suspended = True
            if mr.status == MRStatus.approved_unpaid and fate == "unpaid":
                due = [1, 1, 2, 3, 4, 5][len([1 for x in r.fate_log.values() if x == "unpaid"]) % 6]
                mr.payment_due_at = payment.due_at_for(min(slot.date - timedelta(days=1), T + timedelta(days=due)))
            elif mr.status == MRStatus.approved_unpaid and fate == "paid":
                _try(r, "paid", payment.mark_paid, db, mr, sec)
    db.flush()

    # נבחנות שנכשלו או לא הגיעו במועדים הקודמים: בקשה חדשה ליום נוסף (ניסיון שני)
    for d in db.query(Debt).filter(Debt.status == DebtStatus.open).all():
        if d.id in old_ids or mk.active_request(d) is not None or not d.requests:
            continue
        last = d.requests[-1]
        if last.status != MRStatus.failed:
            continue
        slot = _slot_for(r, d, min_gap_days=2)
        if slot is None or rng.random() < 0.3:
            continue
        mr = placement._new_request(db, d, MRStatus.awaiting_session_choice, susers.get(d.student_id))
        mr.created_at = now() - timedelta(days=rng.randint(1, 8))
        _try(r, "second", placement._place, db, mr, slot, None, "ניסיון נוסף")
        if mr.status == MRStatus.placed:
            placement._notify_placed(db, mr, f"שובצת להשלמה נוספת: {d.event.title}", placement._when(slot))
    # "לא הגיעה" שחזרה לבחירת מועד: חלקן בחרו כבר יום
    for mr in db.query(MakeupRequest).filter(MakeupRequest.status == MRStatus.awaiting_session_choice).all():
        d = mr.debt
        if d.reason == DebtReason.postponement_approved or mr.slot_id is None and mr.result is None:
            continue
        if d.id in old_ids or rng.random() < 0.4:
            continue
        slot = _slot_for(r, d, min_gap_days=2)
        if slot is not None:
            _try(r, "renew", placement._place, db, mr, slot, None)
    db.flush()

    # צינתוקים: העדפה לכל נבחנת קרובה, ותזמון (לפי ההגדרה של המרכזת)
    from .services.voice_calls import cancel_calls_for, schedule_call
    for mr in db.query(MakeupRequest).filter(MakeupRequest.status == MRStatus.placed).all():
        if mr.slot is None or mr.slot.date <= T:
            continue
        mr.call_pref = rng.choice([_pref("1_day")] * 4 + [_pref("2_days")] * 2 + [_pref("morning")] * 2 + [_pref("none")])
        cancel_calls_for(db, mr)
        schedule_call(db, mr)
    # שיחות שבוטלו בתזמון מחדש: משאירים מעט (ביטול אמיתי), ומוחקים את שאר השאריות הטכניות
    cancelled = db.query(VoiceCall).filter(VoiceCall.status == VoiceCallStatus.cancelled).order_by(VoiceCall.id).all()
    for c in cancelled[6:]:
        db.delete(c)
    db.flush()


def _pref(v: str):
    from .models import CallPref
    return CallPref(v)


def old_debt_fates(r: Rich) -> None:
    """חובות ותיקות: חלק נסגרות ידנית (פטור, עבודה חלופית), חלק נשארות פתוחות (מופיעות בדוח הוותיקות)."""
    rng = r.rng
    db = r.db
    olds = db.query(Debt).filter(Debt.id.in_(r.old_debt_ids), Debt.status == DebtStatus.open).order_by(Debt.id).all()
    for i, d in enumerate(olds):
        coord = mk.subject_coordinator(db, d) or r.user("miriam")
        if i % 4 == 1:
            _try(r, "close", mk.close_manually, db, d, coord, rng.choice(["אישור רפואי שהוגש", "ניתן פטור בהסכמת ההנהלה"]),
                 "exemption")
        elif i % 4 == 3:
            _try(r, "close", mk.close_manually, db, d, coord, "הוגשה עבודה במקום המבחן", "alternative_work")
    # שלוש חובות שבוטלו אחרי תיקון נוכחות
    cur = db.query(Debt).filter(Debt.status == DebtStatus.open, Debt.id.notin_(r.old_debt_ids)).limit(40).all()
    for d in cur[::13][:3]:
        _try(r, "cancel", mk.cancel_debt, db, d, mk.subject_coordinator(db, d), "תוקנה הנוכחות: הייתה במבחן")
    db.flush()


def past_calls(r: Rich) -> None:
    """צינתוקים שכבר יצאו (למי שהשלימה במועדים שעברו), עם רשומת שיחה בספק."""
    db, rng = r.db, r.rng
    n = 0
    for mr in db.query(MakeupRequest).filter(MakeupRequest.slot_id.in_([s.id for s in r.past_slots])).all():
        if rng.random() < 0.35 or mr.slot is None:
            continue
        st = mr.debt.student
        send = mr.slot.date - timedelta(days=1)
        sent_at = datetime.combine(send, time(rng.choice([16, 17, 17, 18]), rng.randint(0, 59)))
        call = VoiceCall(student_id=st.id, send_date=send, send_morning=False, status=VoiceCallStatus.sent,
                         sent_at=sent_at, provider_ref=f"demo-{mr.id:05d}", created_at=sent_at - timedelta(days=2))
        call.items.append(VoiceCallItem(request_id=mr.id))
        db.add(call)
        db.flush()
        text = ("שלום, מזכירות הסמינר. תזכורת למבחן השלמה: "
                f"{mr.debt.event.title} ב-{fmt_date(mr.slot.date)} בשעה {fmt_time(mr.slot.time)}.")
        failed = rng.random() < 0.06
        db.add(CallLog(phone=st.phone or "050-555-0000", student_id=st.id, text=text, ref=f"call-{call.id}",
                       status="failed" if failed else "sent", scheduled_at=sent_at, provider="dummy",
                       provider_ref=call.provider_ref, attempts=2 if failed else 1,
                       error="המספר לא זמין" if failed else None, created_at=sent_at, updated_at=sent_at))
        if failed:
            call.status = VoiceCallStatus.failed
            call.error = "המספר לא זמין"
        n += 1
    db.flush()
    r.counts["calls_delivered"] = n


def forms(r: Rich) -> None:
    """טופס השלמה לרוב המבחנים שיש להם נבחנות במועדים הקרובים. כמה בלי טופס (המונה "חסר טופס")."""
    from .models import MakeupForm
    from .services import files as files_svc
    db, rng = r.db, r.rng
    pdf = (b"%PDF-1.4\n1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj\n2 0 obj<</Type/Pages/Kids[3 0 R]/Count 1>>endobj\n"
           b"3 0 obj<</Type/Page/Parent 2 0 R/MediaBox[0 0 200 200]>>endobj\ntrailer<</Root 1 0 R>>\n%%EOF\n")
    seen: set[int] = set()
    for slot in r.future_slots + r.past_slots:
        for mr in db.query(MakeupRequest).filter(MakeupRequest.slot_id == slot.id).all():
            e = mr.debt.event
            if e.id in seen:
                continue
            seen.add(e.id)
            if rng.random() < 0.28 and slot.date > r.T:
                continue  # חסר טופס
            owner = db.get(User, e.subject.coordinator_id) if e.subject else db.get(User, e.owner_id)
            f = files_svc.store_bytes(db, pdf, ".pdf", f"טופס השלמה – {e.title}.pdf", owner)
            db.add(MakeupForm(event_id=e.id, file_id=f.id, uploaded_by_id=owner.id,
                              uploaded_at=now() - timedelta(days=rng.randint(1, 15))))
    db.flush()


def run(r: Rich) -> None:
    r.old_debt_ids = []
    old_events(r)
    results(r)
    past_slots(r)
    future_slots(r)
    future_flows(r)
    old_debt_fates(r)
    past_calls(r)
    forms(r)
    r.counts["debts"] = r.db.query(Debt).count()
    r.counts["makeup_requests"] = r.db.query(MakeupRequest).count()
