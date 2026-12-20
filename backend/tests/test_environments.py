"""סביבות, פריסה, גיבוי וניטור (משימה #112, אפיון טכנולוגי §12, §13)."""
import datetime as dt
import os
import shutil
from pathlib import Path

import pytest
import yaml
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sentry_sdk.transport import Transport

from app.config import DEV_JWT_SECRET, Settings, settings, url_list, with_scheme
from app.infra import backup, deploy
from app.monitoring import HTTPSOnlyMiddleware, init_sentry, scrub_event

ROOT = Path(__file__).resolve().parents[2]
WF = ROOT / ".github" / "workflows"
GOOD_SECRET = "x" * 40


def _yaml(path: Path) -> dict:
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    # PyYAML קורא את המפתח on כ-True
    if True in data:
        data["on"] = data.pop(True)
    return data


def _render_envs() -> dict:
    data = yaml.safe_load((ROOT / "render.yaml").read_text(encoding="utf-8"))
    return {e["name"]: e for e in data["projects"][0]["environments"]}


def _svc(env: dict, name: str) -> dict:
    return next(s for s in env["services"] if s["name"] == name)


def _env_vars(svc: dict) -> dict:
    return {v["key"]: v for v in svc["envVars"]}


# ---------- הגדרות: סודות במשתני סביבה בלבד, HTTPS בלבד ----------

def test_local_settings_allow_dev_defaults():
    assert Settings(app_env="local", jwt_secret=DEV_JWT_SECRET).deployment_errors() == []


@pytest.mark.parametrize("env", ["staging", "production"])
def test_deployed_env_rejects_default_or_short_secret(env):
    for secret in (DEV_JWT_SECRET, "short", ""):
        errs = Settings(app_env=env, jwt_secret=secret, frontend_url="https://a", cors_origins="https://a").deployment_errors()
        assert any("JWT_SECRET" in e for e in errs)


@pytest.mark.parametrize("env", ["staging", "production"])
def test_deployed_env_requires_https_urls(env):
    errs = Settings(app_env=env, jwt_secret=GOOD_SECRET, frontend_url="http://a.org",
                    cors_origins="https://a.org,http://b.org").deployment_errors()
    assert len([e for e in errs if "https" in e]) == 2


def test_deployed_env_valid_and_render_hosts_without_scheme_accepted():
    # Render מעביר שם מארח בלי סכמה; config.with_scheme משלים https (החלטות 22, 940)
    s = Settings(app_env="production", jwt_secret=GOOD_SECRET, frontend_url="exam-web.onrender.com",
                 cors_origins="exam-web.onrender.com")
    assert s.deployment_errors() == []
    assert s.is_deployed
    assert s.frontend_base == "https://exam-web.onrender.com"


def test_url_scheme_helper_shared_by_cors_and_links():
    # FIX20 (#252, החלטה 940): פונקציה אחת ל-CORS ולקישורים
    assert with_scheme("exam-web.onrender.com/") == "https://exam-web.onrender.com"
    assert with_scheme("http://localhost:5173/") == "http://localhost:5173"
    assert with_scheme("https://a.org") == "https://a.org"
    assert url_list("a.org, http://localhost:5173/ ,,") == ["https://a.org", "http://localhost:5173"]
    assert Settings(frontend_url="http://localhost:5173").frontend_base == "http://localhost:5173"


def test_render_email_settings_not_overridden_by_blueprint_sync():
    # FIX20 (#252, החלטה 941): EMAIL_BACKEND ו-SMTP_* ממלאים בלוח הבקרה, וסנכרון Blueprint לא דורס אותם
    for name, env in _render_envs().items():
        env_vars = _env_vars(_svc(env, f"exam-api-{name}"))
        for key in ("EMAIL_BACKEND", "SMTP_HOST", "SMTP_USER", "SMTP_PASSWORD", "SMTP_FROM"):
            assert env_vars[key] == {"key": key, "sync": False}, key


def test_unknown_env_and_smtp_without_password():
    assert Settings(app_env="prod").deployment_errors()
    errs = Settings(app_env="staging", jwt_secret=GOOD_SECRET, frontend_url="https://a", cors_origins="https://a",
                    email_backend="smtp", smtp_password=None).deployment_errors()
    assert any("SMTP_PASSWORD" in e for e in errs)


def test_backup_policy_defaults_from_spec():
    assert settings.backup_retention_days == 30
    assert settings.restore_check_months == 3


# ---------- HTTPS ----------

def _https_app():
    a = FastAPI()
    a.add_middleware(HTTPSOnlyMiddleware)

    @a.get("/api/x")
    def x():
        return {"ok": True}

    @a.get("/health")
    def h():
        return {"status": "ok"}
    return TestClient(a, base_url="http://exam.example.org")


def test_http_redirects_to_https_and_hsts_on_https():
    c = _https_app()
    r = c.get("/api/x?a=1", follow_redirects=False)
    assert r.status_code == 308
    assert r.headers["location"] == "https://exam.example.org/api/x?a=1"
    r = c.get("/api/x", headers={"X-Forwarded-Proto": "https"})
    assert r.status_code == 200
    assert "max-age=31536000" in r.headers["strict-transport-security"]


def test_health_check_exempt_from_redirect():
    # בדיקת החיים של ספק הענן פונה ישירות בתוך הרשת, בלי https
    assert _https_app().get("/health", follow_redirects=False).status_code == 200


def test_health_reports_env_commit_and_db(client):
    r = client.get("/health")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "ok" and body["env"] == "local" and "commit" in body


# ---------- ניטור שגיאות ----------

class _Capture(Transport):
    """במקום לשלוח ל-Sentry – שומר את האירועים בזיכרון."""
    events: list = []

    def capture_envelope(self, envelope):
        ev = envelope.get_event()
        if ev:
            _Capture.events.append(ev)


def test_sentry_disabled_without_dsn():
    assert init_sentry(Settings(sentry_dsn=None)) is False


def test_server_errors_reach_monitoring_without_personal_data():
    import sentry_sdk

    _Capture.events = []
    cfg = Settings(app_env="staging", sentry_dsn="https://key@o0.ingest.sentry.io/1", release="abc123")
    try:
        assert init_sentry(cfg, transport=_Capture) is True
        a = FastAPI()

        @a.post("/boom")
        def boom():
            raise RuntimeError("קריסה לבדיקה")

        c = TestClient(a, raise_server_exceptions=False)
        r = c.post("/boom?national_id=123456782", json={"national_id": "123456782"},
                   headers={"Authorization": "Bearer secret-token", "Cookie": "s=1"})
        assert r.status_code == 500
        sentry_sdk.flush()
        assert _Capture.events, "השגיאה לא הגיעה לכלי הניטור"
        ev = _Capture.events[-1]
        assert ev["environment"] == "staging" and ev["release"] == "abc123"
        assert ev["exception"]["values"][-1]["type"] == "RuntimeError"
        # שורות הקוד עצמן (context) כן נשלחות; מה שאסור הוא נתוני הבקשה ומשתנים מקומיים
        text = str({k: v for k, v in ev.items() if k != "exception"})
        assert "123456782" not in text and "secret-token" not in text
        frames = ev["exception"]["values"][-1]["stacktrace"]["frames"]
        assert not any(f.get("vars") for f in frames)
    finally:
        sentry_sdk.init(dsn=None)


def test_scrub_event_keeps_only_user_id():
    ev = scrub_event({"user": {"id": 7, "email": "a@b.c", "ip_address": "1.2.3.4"},
                      "request": {"data": "x", "cookies": "c", "query_string": "q",
                                  "headers": {"Authorization": "t", "User-Agent": "ua"}}})
    assert ev["user"] == {"id": 7}
    assert ev["request"] == {"headers": {"User-Agent": "ua"}}


def test_client_monitoring_configured():
    src = (ROOT / "frontend" / "src" / "monitoring.ts").read_text(encoding="utf-8")
    assert "VITE_SENTRY_DSN" in src and "userInfo: false" in src
    assert "import './monitoring'" in (ROOT / "frontend" / "src" / "main.tsx").read_text(encoding="utf-8")


# ---------- render.yaml: שתי סביבות ----------

def test_render_has_staging_and_production():
    envs = _render_envs()
    assert set(envs) == {"staging", "production"}
    for name, env in envs.items():
        api = _svc(env, f"exam-api-{name}")
        _svc(env, f"exam-web-{name}")
        assert env["databases"][0]["name"] == f"exam-db-{name}"
        assert _env_vars(api)["APP_ENV"]["value"] == name
        assert api["healthCheckPath"] == "/health"
        # פריסה רק מ-GitHub Actions אחרי CI, לא אוטומטית מ-Render
        for svc in env["services"]:
            assert svc["autoDeployTrigger"] == "off"


def test_render_secrets_never_inline():
    secret_keys = {"JWT_SECRET", "SEED_PASSWORD", "SENTRY_DSN", "VITE_SENTRY_DSN", "SMTP_PASSWORD", "DATABASE_URL"}
    for env in _render_envs().values():
        for svc in env["services"]:
            for key, v in _env_vars(svc).items():
                if key in secret_keys:
                    assert "value" not in v, f"{key} כתוב בקובץ"


def test_production_runs_migrations_before_deploy_and_no_demo_data():
    prod = _render_envs()["production"]
    api = _svc(prod, "exam-api-production")
    assert api["preDeployCommand"] == "alembic upgrade head"
    assert "seed" not in api["startCommand"] and "seed" not in api["buildCommand"]
    assert "SEED_PASSWORD" not in _env_vars(api)
    assert prod["permissions"]["protection"] == "enabled"


def test_static_sites_send_hsts():
    for env in _render_envs().values():
        for svc in env["services"]:
            if svc.get("runtime") == "static":
                assert any(h["name"] == "Strict-Transport-Security" for h in svc["headers"])


# ---------- GitHub Actions ----------

def test_merge_to_main_deploys_staging_after_ci():
    ci = _yaml(WF / "ci.yml")
    wf = _yaml(WF / "deploy-staging.yml")
    run = wf["on"]["workflow_run"]
    assert run["workflows"] == [ci["name"]] and run["branches"] == ["main"] and run["types"] == ["completed"]
    job = wf["jobs"]["deploy"]
    assert "conclusion == 'success'" in job["if"] and "event == 'push'" in job["if"]
    assert job["environment"]["name"] == "staging"
    script = str(job["steps"])
    assert "app.infra.deploy" in script and "workflow_run.head_sha" in script


def test_production_is_manual_with_backup_before_deploy():
    wf = _yaml(WF / "deploy-production.yml")
    assert set(wf["on"]) == {"workflow_dispatch"}
    jobs = wf["jobs"]
    assert "merge-base --is-ancestor" in str(jobs["verify"]["steps"])
    assert "--status success" in str(jobs["verify"]["steps"])
    assert jobs["backup"]["uses"] == "./.github/workflows/backup.yml"
    assert jobs["backup"]["with"]["required"] is True
    assert set(jobs["deploy"]["needs"]) == {"verify", "backup"}
    assert jobs["deploy"]["environment"]["name"] == "production"


def test_daily_backup_kept_for_retention_days_and_encrypted():
    wf = _yaml(WF / "backup.yml")
    cron = wf["on"]["schedule"][0]["cron"].split()
    assert cron[2:] == ["*", "*", "*"], "הגיבוי חייב לרוץ כל יום"
    steps = wf["jobs"]["backup"]["steps"]
    upload = next(s for s in steps if str(s.get("uses", "")).startswith("actions/upload-artifact"))
    assert upload["with"]["retention-days"] == settings.backup_retention_days
    assert upload["with"]["path"].endswith(".gpg")
    assert "--symmetric" in str(steps) and 'rm -f "$file"' in str(steps)


def test_restore_check_runs_quarterly():
    wf = _yaml(WF / "restore-check.yml")
    months = wf["on"]["schedule"][0]["cron"].split()[3].split(",")
    assert len(months) == 12 // settings.restore_check_months
    assert "app.infra.backup verify" in str(wf["jobs"]["restore"]["steps"])


def test_workflows_do_not_inline_untrusted_input_in_scripts():
    # ערכים חיצוניים עוברים דרך env, לא ישירות לתוך run (הגנה מהזרקת פקודות)
    for f in WF.glob("*.yml"):
        for job in _yaml(f)["jobs"].values():
            for step in job.get("steps", []):
                assert "${{" not in step.get("run", ""), f"{f.name}: {step.get('name')}"


# ---------- פריסה ----------

def test_hook_url_with_ref():
    url = deploy.hook_url_with_ref("https://api.render.com/deploy/srv-1?key=abc", "deadbeef")
    assert url == "https://api.render.com/deploy/srv-1?key=abc&ref=deadbeef"
    assert deploy.hook_url_with_ref("https://h/d?key=k&ref=old", "new").endswith("key=k&ref=new")
    with pytest.raises(deploy.DeployError):
        deploy.hook_url_with_ref("http://insecure/d?key=k", "x")


def test_trigger_posts_every_hook_and_fails_on_error():
    calls = []
    deploy.trigger(["https://h/a?key=1", "https://h/b?key=2"], "s1", post=lambda u: calls.append(u) or 202)
    assert calls == ["https://h/a?key=1&ref=s1", "https://h/b?key=2&ref=s1"]
    with pytest.raises(deploy.DeployError):
        deploy.trigger(["https://h/a?key=1"], "s1", post=lambda u: 404)


def test_wait_for_health_until_new_commit():
    answers = iter([{"status": "ok", "commit": "old"}, ValueError("502"), {"status": "ok", "commit": "abc123def"}])

    def get(url):
        a = next(answers)
        if isinstance(a, Exception):
            raise a
        return a
    body = deploy.wait_for_health("https://x/health", "abc123def", get_json=get, sleep=lambda s: None)
    assert body["commit"] == "abc123def"


def test_wait_for_health_times_out():
    with pytest.raises(deploy.DeployError):
        deploy.wait_for_health("https://x/health", "new", timeout_s=30, interval_s=15,
                               get_json=lambda u: {"status": "ok", "commit": "old"}, sleep=lambda s: None)


def test_deploy_cli_requires_secrets(monkeypatch):
    monkeypatch.delenv("NO_SUCH_HOOK", raising=False)
    assert deploy.main(["--sha", "x", "--hook-env", "NO_SUCH_HOOK"]) == 1


# ---------- גיבוי ושחזור ----------

def test_backup_filename_sorted_utc():
    t = dt.datetime(2026, 12, 16, 2, 0, tzinfo=dt.timezone(dt.timedelta(hours=2)))
    assert backup.backup_filename(t) == "exam-20261216T000000Z.dump"
    assert backup.libpq_url("postgresql+psycopg://u:p@h/db") == "postgresql://u:p@h/db"
    assert backup.libpq_url("postgres://u:p@h/db") == "postgresql://u:p@h/db"


def test_restore_missing_file_fails(tmp_path):
    with pytest.raises(backup.BackupError):
        backup.restore("postgresql://x/y", tmp_path / "none.dump")


@pytest.mark.skipif(not (shutil.which("pg_dump") and shutil.which("pg_restore") and shutil.which("psql")),
                    reason="postgresql-client לא מותקן")
def test_backup_restore_roundtrip(tmp_path):
    """נוהל השחזור עצמו: גיבוי, אובדן נתונים, שחזור ובדיקה שהמסד שמיש וזהה."""
    from sqlalchemy import text

    from app.db import SessionLocal, engine

    url = os.environ["DATABASE_URL"]
    with SessionLocal() as s:
        users_before = s.execute(text("SELECT count(*) FROM users")).scalar()
        history_before = s.execute(text("SELECT count(*) FROM audit_log")).scalar()
    file = backup.dump(url, tmp_path)
    assert file.stat().st_size > 0

    engine.dispose()  # חיבורים פתוחים לא יחסמו את מחיקת הטבלאות בשחזור
    with SessionLocal() as s:
        s.execute(text("DELETE FROM audit_log"))
        s.commit()
    engine.dispose()

    backup.restore(url, file)
    info = backup.verify(url)
    assert info["users"] == users_before
    assert info["alembic"] == sorted(backup.alembic_heads())
    with SessionLocal() as s:
        assert s.execute(text("SELECT count(*) FROM audit_log")).scalar() == history_before


# ---------- עלייה של השרת בסביבה פרוסה ----------

def _import_main(**env):
    import subprocess
    import sys

    base = {k: v for k, v in os.environ.items() if k not in ("JWT_SECRET", "SENTRY_DSN")}
    base.update(env)
    # הפלט כולל הודעות בעברית. בחלונות ברירת המחדל היא קידוד המערכת (cp1255), ולכן
    # מכריחים UTF-8 גם בתהליך המשנה וגם בקריאת הפלט (FIX1, החלטה 575).
    base["PYTHONUTF8"] = "1"
    return subprocess.run([sys.executable, "-c", "import app.main"], cwd=ROOT / "backend", env=base,
                          capture_output=True, text=True, encoding="utf-8")


def test_production_server_refuses_to_start_without_secrets():
    r = _import_main(APP_ENV="production", FRONTEND_URL="https://a.org", CORS_ORIGINS="https://a.org")
    assert r.returncode != 0 and "JWT_SECRET" in r.stderr


def test_production_server_starts_with_env_secrets():
    r = _import_main(APP_ENV="production", JWT_SECRET=GOOD_SECRET, FRONTEND_URL="exam-web.onrender.com",
                     CORS_ORIGINS="exam-web.onrender.com")
    assert r.returncode == 0, r.stderr


def test_deployed_env_rejects_empty_frontend_url():
    # FRONTEND_URL ריק ב-Render: בלי זה הקישורים במיילים יוצאים יחסיים (החלטה 943)
    for empty in ("", "  ", "/"):
        errs = Settings(app_env="production", jwt_secret="x" * 40, frontend_url=empty,
                        cors_origins="https://a.org").deployment_errors()
        assert any("FRONTEND_URL" in e for e in errs)


def test_url_scheme_case_insensitive():
    # HTTPS:// באותיות גדולות לא מקבל סכמה כפולה, ו-HTTP:// נחסם בסביבה פרוסה (החלטה 943)
    assert with_scheme("HTTPS://exams.org/") == "HTTPS://exams.org"
    errs = Settings(app_env="production", jwt_secret="x" * 40, frontend_url="HTTP://a.org",
                    cors_origins="https://a.org").deployment_errors()
    assert any("https" in e for e in errs)


def test_placeholder_smtp_from_rejected_in_any_case():
    s = Settings(app_env="production", jwt_secret="x" * 40, frontend_url="https://a.org", cors_origins="https://a.org",
                 email_backend="smtp", smtp_host="smtp.a.org", smtp_password="p", smtp_from="Exams@Example.org")
    assert any("SMTP_FROM" in e for e in s.deployment_errors())
