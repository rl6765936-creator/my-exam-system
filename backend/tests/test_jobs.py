"""תשתית משימות רקע (issue #106, אפיון טכנולוגי §6): רישום ריצות, אידמפוטנטיות, תור, שעון מזויף, Worker."""
import os
import uuid
from dataclasses import replace
from datetime import date, datetime, time
from time import monotonic, sleep

import pytest
from sqlalchemy import inspect

from app import clock
from app.db import engine
from app.models import JobRun, Note
from app.services import jobs


@pytest.fixture()
def reg(monkeypatch):
    """רישום משימות בדיקה בלבד, כדי לא להריץ את המשימות האמיתיות על נתוני הדמו."""
    monkeypatch.setattr(jobs, "_registry", {})
    calls: list[dict] = []
    tag = uuid.uuid4().hex[:8]

    @jobs.job(f"t{tag}.daily", daily_at=time(7, 0))
    def daily(db):
        calls.append({"job": "daily", "today": clock.today()})
        return {"today": clock.today(), "n": len(calls)}

    @jobs.job(f"t{tag}.tick", every_minutes=5)
    def tick(db):
        calls.append({"job": "tick"})
        return len(calls)

    @jobs.job(f"t{tag}.boom")
    def boom(db):
        from app.models import User
        db.add(Note(author_id=db.query(User.id).first()[0], target_type="event", target_id=0, text="לא אמור להישמר"))
        db.flush()
        raise RuntimeError("בום")

    @jobs.job(f"t{tag}.echo")
    def echo(db, value=None):
        calls.append({"job": "echo", "value": value})
        return {"value": value}

    return {"tag": tag, "calls": calls, "daily": f"t{tag}.daily", "tick": f"t{tag}.tick",
            "boom": f"t{tag}.boom", "echo": f"t{tag}.echo"}


def test_real_tasks_registered_with_spec_schedule():
    from app import tasks  # noqa: F401
    from app.config import settings
    r = jobs.registry()
    assert r["approvals.tick"].every_minutes == settings.approvals_tick_minutes == 5
    # השעה מגיעה מההגדרה jobs.daily_time (טבלת settings, ברירת מחדל 07:00; החלטה 566)
    assert r["lifecycle.daily"].daily_time == time(7, 0)
    # התזכורת החצי-שנתית לבוגרות היא משימה נפרדת (§6, #413), לא חלק מ-lifecycle.daily
    assert r["graduates.semiannual"].daily_time == time(7, 0)
    # הסיכום בודק כל כמה דקות למי הגיעה השעה שלה (U2, החלטה 565)
    assert r["digest.daily"].every_minutes == settings.digest_tick_minutes


def test_every_run_is_recorded_with_result_and_fake_clock(reg, db):
    at = datetime(2031, 3, 4, 9, 30)
    run = jobs.run_job(reg["daily"], at=at)
    assert run.status == "ok"
    assert run.result == {"today": "2031-03-04", "n": 1}
    assert run.trigger == "manual" and run.run_key is None
    assert run.started_at == at and run.finished_at == at
    assert reg["calls"][0]["today"] == date(2031, 3, 4)
    assert clock._fake_now is None  # השעון חזר לקדמותו
    stored = db.get(JobRun, run.id)
    assert stored.status == "ok" and stored.result["n"] == 1


def test_failed_run_is_recorded_and_rolled_back(reg, db):
    run = jobs.run_job(reg["boom"])
    assert run.status == "failed"
    assert "בום" in run.error and run.finished_at is not None
    assert db.query(Note).filter_by(text="לא אמור להישמר").count() == 0


def test_scheduled_daily_job_runs_once_per_day(reg):
    first = jobs.run_job(reg["daily"], trigger="schedule", at=datetime(2031, 5, 6, 7, 0))
    again = jobs.run_job(reg["daily"], trigger="schedule", at=datetime(2031, 5, 6, 7, 1))
    assert first.status == "ok" and first.run_key == f"{reg['daily']}:2031-05-06"
    assert again.status == "skipped" and again.result == {"reason": "already_done"}
    assert len(reg["calls"]) == 1
    # יום חדש – רצה שוב
    assert jobs.run_job(reg["daily"], trigger="schedule", at=datetime(2031, 5, 7, 7, 0)).status == "ok"
    # ריצה ידנית (כלי הדמו) רצה תמיד ולא נחשבת לריצה של היום
    assert jobs.run_job(reg["daily"], at=datetime(2031, 5, 7, 8, 0)).status == "ok"
    assert len(reg["calls"]) == 3


def test_failed_scheduled_run_does_not_count_as_done(reg, monkeypatch):
    spec = jobs.get(reg["daily"])
    monkeypatch.setitem(jobs._registry, reg["daily"], jobs.JobSpec(spec.name, lambda db: 1 / 0, None, spec.daily_at))
    at = datetime(2031, 6, 1, 7, 0)
    assert jobs.run_job(reg["daily"], trigger="schedule", at=at).status == "failed"
    monkeypatch.setitem(jobs._registry, reg["daily"], spec)
    assert jobs.run_job(reg["daily"], trigger="schedule", at=at).status == "ok"


def test_same_job_does_not_run_twice_in_parallel(reg):
    with jobs._lock(reg["tick"]) as got:
        assert got
        run = jobs.run_job(reg["tick"], trigger="schedule")
    assert run.status == "skipped" and run.result == {"reason": "already_running"}
    assert reg["calls"] == []
    assert jobs.run_job(reg["tick"], trigger="schedule").status == "ok"


def test_queue_runs_only_after_commit_and_only_once(reg, db):
    run = jobs.enqueue(db, reg["echo"], value=7)
    assert run.status == "queued"
    db.rollback()  # הקוראת לא עשתה commit – המשימה לא נכנסה לתור
    assert [r for r in jobs.run_queued() if r.name == reg["echo"]] == []

    jobs.enqueue(db, reg["echo"], value=8)
    db.commit()
    done = [r for r in jobs.run_queued(at=datetime(2031, 7, 1, 10, 0)) if r.name == reg["echo"]]
    assert [(r.status, r.result, r.trigger) for r in done] == [("ok", {"value": 8}, "queue")]
    assert done[0].finished_at == datetime(2031, 7, 1, 10, 0)
    assert jobs.run_queued() == []
    with pytest.raises(KeyError):
        jobs.enqueue(db, "no.such.job")


def test_queued_job_waits_while_same_job_is_running(reg, db):
    """FIX26 (#267): ריצה מהתור לוקחת את נעילת שם המשימה, כמו run_job. כשהיא תפוסה – נשארת בתור."""
    run = jobs.enqueue(db, reg["echo"], value=9)
    db.commit()
    with jobs._lock(reg["echo"]) as got:
        assert got
        assert [r for r in jobs.run_queued() if r.name == reg["echo"]] == []
    db.refresh(run)
    assert (run.status, run.started_at) == ("queued", None)
    assert reg["calls"] == []
    done = [r for r in jobs.run_queued() if r.name == reg["echo"]]
    assert [(r.id, r.status, r.result) for r in done] == [(run.id, "ok", {"value": 9})]


def _wait_for_blocked_backend(timeout: float = 10.0) -> bool:
    """מחכה עד שחיבור אחר במסד ממתין לנעילה (pg_locks שלא ניתנה)."""
    import time as _t

    from sqlalchemy import text
    deadline = _t.monotonic() + timeout
    with engine.connect() as conn:
        while _t.monotonic() < deadline:
            if conn.execute(text("SELECT count(*) FROM pg_locks WHERE NOT granted AND pid <> pg_backend_pid()")).scalar():
                return True
            conn.rollback()
            _t.sleep(0.05)
    return False


def test_queued_calendar_recompute_during_concurrent_rebuild(monkeypatch, db):
    """FIX26 (#267): שינוי בלוח (school_days נבנה מחדש, הטרנזקציה עוד פתוחה) במקביל ל-calendar.recompute
    מהתור. הריצה מהתור מחכה עד שהשינוי נשמר, ושתיהן מצליחות (בלי IntegrityError על school_days.date)."""
    import threading

    from app.db import SessionLocal
    from app.models import SchoolDay
    from app.services.school_calendar import rebuild_school_days

    spec = jobs.get("calendar.recompute")
    monkeypatch.setattr(jobs, "_registry", {spec.name: spec})
    queued = jobs.enqueue(db, spec.name)
    db.commit()

    other = SessionLocal()  # כמו שינוי בלוח בבקשת API: DELETE + INSERT, עוד בלי commit
    results: list = []
    worker = threading.Thread(target=lambda: results.extend(jobs.run_queued()), daemon=True)
    try:
        rebuild_school_days(other)
        worker.start()
        assert _wait_for_blocked_backend(), "הריצה מהתור לא חיכתה לבנייה מחדש שבמקביל"
        other.commit()
    finally:
        other.rollback()
        other.close()
        worker.join(timeout=30)
    assert not worker.is_alive()
    mine = [r for r in results if r.id == queued.id]
    assert [r.status for r in mine] == ["ok"], (mine[0].error or "")[-300:] if mine else results
    n = db.query(SchoolDay).count()
    assert n and mine[0].result["school_days"] == n


def test_catch_up_runs_missed_daily_job_once(reg):
    # לפני השעה – לא רצה
    assert jobs.catch_up(at=datetime(2031, 8, 3, 6, 59)) == []
    # ה-Worker עלה ב-09:00 ולא הייתה ריצה היום – רצה עכשיו
    runs = jobs.catch_up(at=datetime(2031, 8, 3, 9, 0))
    assert [(r.name, r.trigger, r.status) for r in runs] == [(reg["daily"], "catch_up", "ok")]
    assert jobs.catch_up(at=datetime(2031, 8, 3, 9, 5)) == []
    # משימה מתוזמנת של אותו יום מזהה שהעבודה כבר נעשתה
    assert jobs.run_job(reg["daily"], trigger="schedule", at=datetime(2031, 8, 3, 9, 6)).status == "skipped"


def test_worker_cli_list_and_run(reg, capsys):
    from app import worker
    assert worker.main(["list"]) == 0
    out = capsys.readouterr().out
    assert reg["tick"] in out and "כל 5 דקות" in out and "כל יום ב-07:00" in out
    assert worker.main(["run", reg["echo"], "--payload", '{"value": "א"}', "--at", "2031-09-01T07:00"]) == 0
    assert '"value": "א"' in capsys.readouterr().out
    assert worker.main(["run", reg["boom"]]) == 1


def test_worker_scheduler_has_every_job_and_queue(reg):
    from apscheduler.schedulers.background import BackgroundScheduler

    from app import worker
    sched = worker.build_scheduler(BackgroundScheduler)
    ids = {j.id for j in sched.get_jobs()}
    assert ids == {reg["daily"], reg["tick"], "queue"}  # משימה בלי תזמון רצה רק מהתור או ידנית
    daily = next(j for j in sched.get_jobs() if j.id == reg["daily"])
    assert str(daily.trigger.fields[5]) == "7" and str(daily.trigger.fields[6]) == "0"  # hour, minute
    assert daily.kwargs == {"trigger": "schedule"}


def test_api_process_does_not_run_scheduler_by_default():
    from app.config import Settings
    os.environ.pop("ENABLE_SCHEDULER", None)
    try:
        assert Settings().enable_scheduler is False
    finally:
        os.environ["ENABLE_SCHEDULER"] = "0"


# ---------------- הרשאות: הרצה ידנית דרך כלי הדמו ----------------

def test_demo_run_daily_permissions(client, as_):
    assert client.post("/api/demo/run-daily").status_code == 401
    for u in ("talmida", "leah"):
        assert client.post("/api/demo/run-daily", headers=as_(u)).status_code == 403


@pytest.mark.parametrize("username", ["miriam", "sara", "rivka"])
def test_demo_run_daily_goes_through_jobs(client, as_, db, monkeypatch, username):
    monkeypatch.setattr(jobs, "_registry", {})
    jobs.job("lifecycle.daily", daily_at=time(7, 0))(lambda db: {"approvals": {"expired": 0}})
    jobs.job("graduates.semiannual", daily_at=time(7, 0))(lambda db: {"prepared": None, "sent": 0})
    jobs.job("digest.daily", every_minutes=5)(lambda db, force=False: {"sent": 4 if force else 0})
    names = ["lifecycle.daily", "graduates.semiannual", "digest.daily"]
    before = db.query(JobRun).filter(JobRun.name.in_(names)).count()
    r = client.post("/api/demo/run-daily", headers=as_(username))
    assert r.status_code == 200, r.text
    assert r.json() == {"approvals": {"expired": 0}, "digest": 4}
    runs = db.query(JobRun).filter(JobRun.name.in_(names)).order_by(JobRun.id).all()
    assert len(runs) == before + 3 and {x.trigger for x in runs[-3:]} == {"manual"}


def test_demo_run_daily_failure_is_reported(client, as_, monkeypatch):
    monkeypatch.setattr(jobs, "_registry", {})
    jobs.job("lifecycle.daily")(lambda db: 1 / 0)
    jobs.job("graduates.semiannual")(lambda db: {})
    jobs.job("digest.daily")(lambda db, force=False: {"sent": 0})
    r = client.post("/api/demo/run-daily", headers=as_("miriam"))
    assert r.status_code == 500 and "נכשלה" in r.json()["detail"]


# ---------------- FIX32 (#284): כלי הדמו לא קיימים בסביבה פרוסה ----------------

@pytest.mark.parametrize("env", ["staging", "production"])
def test_demo_tools_are_404_when_deployed(client, as_, monkeypatch, env):
    from app.config import settings
    monkeypatch.setattr(settings, "app_env", env)
    for u in ("miriam", "sara", "rivka"):
        assert client.get("/api/demo/outbox", headers=as_(u)).status_code == 404
        assert client.post("/api/demo/run-daily", headers=as_(u)).status_code == 404


def test_demo_tools_unchanged_locally(client, as_):
    """בסביבת הדמו ההרשאות לא משתנות (החלטה 15)."""
    assert client.get("/api/demo/outbox", headers=as_("miriam")).status_code == 200
    assert client.get("/api/demo/outbox", headers=as_("talmida")).status_code == 403


# ---------------- מיגרציה ----------------

def test_job_runs_migration_down_and_up():
    from alembic import command
    from alembic.config import Config
    base = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    cfg = Config(os.path.join(base, "alembic.ini"))
    cfg.set_main_option("script_location", os.path.join(base, "alembic"))
    command.downgrade(cfg, "e4d0e309436b")  # המיגרציה שלפני job_runs
    assert "job_runs" not in inspect(engine).get_table_names()
    command.upgrade(cfg, "head")
    assert "job_runs" in inspect(engine).get_table_names()


def test_daily_jobs_follow_jobs_daily_time_setting(db, monkeypatch):
    """104 + 106 + U2: שעת המשימות היומיות מגיעה מ-jobs.daily_time (החלטה 566), ושינוי שלה מתזמן מחדש את
    ה-Worker. digest.send_time כבר לא מזיז אותן."""
    from apscheduler.schedulers.background import BackgroundScheduler

    from app import tasks, worker  # noqa: F401
    from app.services import app_settings

    current = {"jobs.daily_time": "07:00", "digest.send_time": "22:00"}
    real_get = app_settings.get
    monkeypatch.setattr(app_settings, "get", lambda key, db=None: current.get(key) or real_get(key, db))
    r = jobs.registry()
    assert r["lifecycle.daily"].daily_time == time(7, 0)

    sched = worker.build_scheduler(BackgroundScheduler)
    current["digest.send_time"] = "15:00"
    assert r["lifecycle.daily"].daily_time == time(7, 0)
    current["jobs.daily_time"] = "06:30"
    assert r["lifecycle.daily"].daily_time == time(6, 30)
    assert "06:30" in r["lifecycle.daily"].schedule_text
    worker.reschedule_daily(sched)
    trig = sched.get_job("lifecycle.daily").trigger
    fields = {f.name: str(f) for f in trig.fields}
    assert fields["hour"] == "6" and fields["minute"] == "30"


@pytest.fixture()
def sched(reg, monkeypatch):
    """מתזמן אמיתי עם משימות הבדיקה בלבד, בשעה 08:00 ביום לימודים. המשימה היומית ב-09:00, עוד לא רצה היום."""
    from apscheduler.schedulers.background import BackgroundScheduler

    from app import worker

    monkeypatch.setattr(jobs, "run_queued", lambda: [])  # לא מריצים את התור האמיתי
    with clock.frozen(datetime(2031, 8, 3, 8, 0)):
        _move_daily(reg, time(9, 0))
        s = worker.build_scheduler(BackgroundScheduler)
        s.start()
        try:
            yield s
        finally:
            s.shutdown(wait=True)


def _move_daily(reg, at: time) -> None:
    jobs._registry[reg["daily"]] = replace(jobs._registry[reg["daily"]], daily_at=at)


def _wait_runs(db, reg, n: int) -> list[JobRun]:
    """הריצה בתהליכון של המתזמן, ולכן ממתינים לה. תמיד עוד רגע, כדי לתפוס גם ריצה מיותרת."""
    deadline = monotonic() + 10
    while True:
        db.rollback()
        runs = db.query(JobRun).filter_by(name=reg["daily"], status="ok").all()
        if len(runs) >= n or monotonic() > deadline:
            sleep(0.3)
            db.rollback()
            return db.query(JobRun).filter_by(name=reg["daily"], status="ok").all()
        sleep(0.05)


def test_moving_daily_time_to_an_hour_that_passed_still_runs_today(reg, db, sched):
    """FIX51: ב-08:00 הקדימו את השעה מ-09:00 ל-06:00. המשימה רצה עוד היום, ופעם אחת בלבד."""
    from app import worker

    _move_daily(reg, time(6, 0))
    worker.reschedule_daily(sched)
    [run] = _wait_runs(db, reg, 1)
    assert run.trigger == "catch_up" and run.run_key == f"{reg['daily']}:2031-08-03"
    # שינוי נוסף באותו יום: המשימה כבר רצה היום ולא רצה שוב
    _move_daily(reg, time(5, 0))
    worker.reschedule_daily(sched)
    sleep(0.5)
    assert len(_wait_runs(db, reg, 1)) == 1


def test_moving_daily_time_to_a_later_hour_does_not_run_now(reg, db, sched):
    from app import worker

    _move_daily(reg, time(10, 0))
    worker.reschedule_daily(sched)
    sleep(0.5)
    assert _wait_runs(db, reg, 0) == []


# ---------------- FIX66 (#349), ממצא 1: ריצה שנתקעה ב-running אחרי שהתהליך מת (החלטה 1360) ----------------

@pytest.fixture()
def stale(monkeypatch):
    """משימת בדיקה מהתור, ופונקציה שמסמנת ריצה כאילו תהליך לקח אותה ומת לפני `minutes` דקות."""
    from datetime import timedelta

    from app.db import SessionLocal
    monkeypatch.setattr(jobs, "_registry", {})
    name = f"t{uuid.uuid4().hex[:8]}.echo"
    calls: list = []
    abandoned: list = []

    @jobs.job(name, on_abandon=lambda db, payload: abandoned.append(payload))
    def echo(db, value=None):
        calls.append(value)
        return {"value": value}

    ids: list[int] = []

    def make(minutes: int, *, trigger: str = "queue", result=None) -> int:
        with SessionLocal() as s:
            r = JobRun(name=name, trigger=trigger, payload={"value": 1}, status="running", result=result,
                       created_at=clock.now() - timedelta(minutes=minutes), started_at=clock.now() - timedelta(minutes=minutes))
            s.add(r)
            s.commit()
            ids.append(r.id)
            return r.id

    def get(rid: int) -> JobRun:
        with SessionLocal() as s:
            r = s.get(JobRun, rid)
            assert r is not None
            return r

    yield type("S", (), {"name": name, "calls": calls, "abandoned": abandoned, "make": staticmethod(make),
                         "get": staticmethod(get)})
    with SessionLocal() as s:
        s.query(JobRun).filter(JobRun.id.in_(ids)).delete()
        s.commit()


def test_stale_queued_run_is_requeued_and_runs(stale):
    """התהליך לקח ריצה מהתור ומת (פריסה, קריסה). בסבב הבא של התור היא חוזרת לתור ורצה."""
    rid = stale.make(180)
    jobs.run_queued()
    r = stale.get(rid)
    assert r.status == "ok" and stale.calls == [1]
    assert stale.abandoned == []


def test_stale_queued_run_fails_after_second_crash(stale):
    """ריצה שכבר הוחזרה לתור פעם אחת ונתקעה שוב נכשלת (כדי שמשימה שמפילה את התהליך לא תרוץ שוב ושוב),
    ו-on_abandon של המשימה מקבל את ה-payload (למשל ייבוא שלא יישאר "בפענוח")."""
    rid = stale.make(180, result={"recovered": 1})
    jobs.run_queued()
    r = stale.get(rid)
    assert r.status == "failed" and r.finished_at is not None
    assert "נעצר" in (r.error or "")
    assert stale.calls == [] and stale.abandoned == [{"value": 1}]


def test_stale_scheduled_run_is_marked_failed(stale):
    """ריצה מתוזמנת או ידנית שנתקעה לא חוזרת לתור (המתזמן יריץ אותה שוב), אבל לא נשארת "רצה" ביומן."""
    rid = stale.make(180, trigger="schedule")
    jobs.run_queued()
    r = stale.get(rid)
    assert r.status == "failed" and r.finished_at is not None
    assert stale.calls == []


def test_recent_running_run_is_untouched(stale):
    rid = stale.make(5)
    jobs.run_queued()
    assert stale.get(rid).status == "running" and stale.calls == []


def test_stale_run_with_held_lock_is_untouched(stale):
    """נעילת השם תפוסה: תהליך אחר מריץ את המשימה עכשיו, ולכן הריצה לא מתה. לא נוגעים בה."""
    rid = stale.make(180)
    with jobs._lock(stale.name) as got:
        assert got
        jobs.run_queued()
    assert stale.get(rid).status == "running" and stale.calls == []


def test_imports_process_abandoned_cancels_import():
    """ייבוא שהפענוח שלו ברקע נעצר פעמיים לא נשאר "בפענוח": הוא מבוטל עם הודעה, כמו בכישלון רגיל (החלטה 990)."""
    from app import tasks  # noqa: F401  רישום המשימות
    from app.db import SessionLocal
    from app.models import ImportJob, ImportStatus, User
    spec = jobs.get("imports.process")
    assert spec.on_abandon is not None
    with SessionLocal() as s:
        u = s.query(User).filter(User.username == "chana").one()
        job = ImportJob(kind="quiz", filename="גדול.xlsx", file_hash=uuid.uuid4().hex, user_id=u.id,
                        status=ImportStatus.preview, counts=None)
        s.add(job)
        s.commit()
        jid = job.id
    try:
        with SessionLocal() as s:
            spec.on_abandon(s, {"import_id": jid})
            s.commit()
        with SessionLocal() as s:
            job = s.get(ImportJob, jid)
            assert job.status == ImportStatus.cancelled and job.error
    finally:
        with SessionLocal() as s:
            from app.models import Notification
            s.query(Notification).filter(Notification.ref_type == "import", Notification.ref_id == jid).delete()
            s.query(ImportJob).filter(ImportJob.id == jid).delete()
            s.commit()
