"""נתוני הדמו העשירים (`python -m app.seed --reset --demo-rich`): רצים עד הסוף על מסד נפרד, והכמויות בטווח.

ההרצה בתהליך נפרד ועל מסד זמני (exam_test_rich), כדי לא לגעת במסד הבדיקות המשותף. התאריך מקובע (SEED_TODAY),
כדי שהכמויות לא יהיו תלויות ביום שבו הבדיקה רצה. הבדיקה איטית יחסית (כשתי דקות), והיא רצה פעם אחת לכל הריצה.
"""
import os
import subprocess
import sys
from pathlib import Path

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

BACKEND = Path(__file__).resolve().parent.parent
RICH_DB = "exam_test_rich"
EMAIL_BASE = "demo.inbox@example.com"


def _run_seed(url: str, *args: str) -> subprocess.CompletedProcess:
    env = {**os.environ, "DATABASE_URL": url, "SEED_TODAY": "2026-12-21", "DEMO_EMAIL_BASE": EMAIL_BASE, "DEMO_PEOPLE_JSON": "{}",
           "PYTHONIOENCODING": "utf-8", "EMAIL_BACKEND": "console", "ENABLE_SCHEDULER": "0"}
    return subprocess.run([sys.executable, "-m", "app.seed", *args], cwd=BACKEND, env=env, capture_output=True,
                          text=True, encoding="utf-8", timeout=900)


@pytest.fixture(scope="module")
def rich_db():
    base = make_url(os.environ["DATABASE_URL"])
    admin = create_engine(base.set(database="postgres"), isolation_level="AUTOCOMMIT")
    with admin.connect() as c:
        c.execute(text(f"DROP DATABASE IF EXISTS {RICH_DB} WITH (FORCE)"))
        c.execute(text(f"CREATE DATABASE {RICH_DB}"))
    url = base.set(database=RICH_DB).render_as_string(hide_password=False)
    proc = _run_seed(url, "--reset", "--demo-rich")
    assert proc.returncode == 0, proc.stdout[-2000:] + proc.stderr[-3000:]
    eng = create_engine(url)
    yield eng, url, proc
    eng.dispose()
    with admin.connect() as c:
        c.execute(text(f"DROP DATABASE IF EXISTS {RICH_DB} WITH (FORCE)"))
    admin.dispose()


def _n(eng, sql: str, **p) -> int:
    with eng.connect() as c:
        return c.execute(text(sql), p).scalar_one()


def test_rich_seed_counts_are_in_range(rich_db):
    eng, _url, _proc = rich_db
    assert 450 <= _n(eng, "select count(*) from students where status = 'active'") <= 600
    assert _n(eng, "select count(*) from students where status = 'graduate'") >= 20
    assert _n(eng, "select count(*) from home_classes where graduation_year >= 2027") >= 12
    assert _n(eng, "select count(*) from specializations") == 10
    assert 35 <= _n(eng, "select count(*) from subjects") <= 50
    assert 25 <= _n(eng, "select count(*) from users where roles::jsonb ? 'coordinator'") <= 35
    assert 5 <= _n(eng, "select count(*) from users where roles::jsonb ? 'secretary'") <= 7
    assert 1 <= _n(eng, "select count(*) from users where roles::jsonb ? 'super_role'") <= 2
    assert 150 <= _n(eng, "select count(*) from events") <= 260
    assert _n(eng, "select count(*) from events where date < '2026-12-21' and status = 'published'") >= 40
    assert _n(eng, "select count(*) from events where date between '2026-12-22' and '2027-01-11' "
                   "and status = 'published'") >= 60


def test_rich_seed_fills_every_workflow(rich_db):
    eng, _url, _proc = rich_db
    for status in ("awaiting_eligibility", "approved_unpaid", "placed", "passed", "failed", "eligibility_rejected",
                   "cancelled"):
        assert _n(eng, "select count(*) from makeup_requests where status = :s", s=status) >= 1, status
    assert _n(eng, "select count(*) from makeup_requests where status = 'approved_unpaid' and payment_due_at is not null") >= 3
    assert _n(eng, "select count(*) from makeup_requests where paid_at is not null") >= 1
    assert _n(eng, "select count(*) from approval_requests where status = 'pending'") >= 5
    assert _n(eng, "select count(*) from approval_requests where status = 'pending' and urgent") >= 1
    for status in ("pending", "approved", "rejected"):
        assert _n(eng, "select count(*) from postpone_requests where status = :s", s=status) >= 3, status
    assert _n(eng, "select count(*) from makeup_sessions where date > '2026-12-21'") >= 5
    assert _n(eng, "select count(*) from makeup_sessions where status in ('held', 'completed')") >= 3
    assert _n(eng, "select count(*) from makeup_duties where status in ('open', 'in_progress')") >= 40
    assert _n(eng, "select count(*) from makeup_duties where created_at < '2026-09-21'") >= 10
    assert _n(eng, "select count(*) from events where status = 'draft'") >= 5
    assert _n(eng, "select count(*) from events where status = 'cancelled'") >= 3
    assert _n(eng, "select count(*) from events where status = 'pending_approval'") >= 3
    assert _n(eng, "select count(*) from imports") >= 5
    assert _n(eng, "select count(*) from clashes") >= 1
    assert _n(eng, "select count(*) from voice_calls where status = 'planned'") >= 5
    assert _n(eng, "select count(*) from voice_calls where status = 'sent'") >= 10
    assert _n(eng, "select count(*) from call_log where status = 'scheduled'") >= 5
    assert _n(eng, "select count(*) from email_outbox") >= 50
    assert _n(eng, "select count(*) from audit_log") >= 1000
    # בכל תפקיד יש התראות טריות שלא נקראו
    for username in ("miriam", "sara", "rivka", "leah", "talmida"):
        assert _n(eng, "select count(*) from notifications n join users u on u.id = n.user_id "
                       "where u.username = :u and not n.read", u=username) >= 3, username


def test_rich_seed_keeps_demo_users_and_fake_contacts(rich_db):
    eng, _url, _proc = rich_db
    for username in ("miriam", "sara", "rivka", "chana", "leah", "talmida", "esther", "dvora", "bracha", "pessi"):
        assert _n(eng, "select count(*) from users where username = :u", u=username) == 1, username
    local, domain = EMAIL_BASE.split("@")
    assert _n(eng, "select count(*) from users where username = 'miriam' and email = :e",
              e=f"{local}+miriam@{domain}") == 1
    assert _n(eng, "select count(*) from users where roles::jsonb ? 'coordinator' and email not like :p",
              p=f"{local}+%@{domain}") == 0
    assert _n(eng, "select count(*) from students where email is not null and email not like '%@example.org'") == 0
    assert _n(eng, "select count(*) from students where phone is not null and phone !~ '^05[0-9]-[0-9]{3}-[0-9]{4}$' "
                   "and phone !~ '^05[0-9]-[0-9]{7}$'") == 0
    assert _n(eng, "select count(*) from users where phone like '050-555-%'") >= 20


def test_rich_seed_is_idempotent_without_reset(rich_db):
    eng, url, _proc = rich_db
    before = _n(eng, "select count(*) from events")
    proc = _run_seed(url, "--demo-rich")
    assert proc.returncode == 0, proc.stderr[-2000:]
    assert _n(eng, "select count(*) from events") == before


def test_only_two_exams_carry_the_new_badge(rich_db):
    """בכניסה ראשונה לא רואים רשימה ארוכה של "חדש": לכל היותר שני מבחנים פנימיים מפורסמים לא נקראו."""
    eng, _, _ = rich_db
    with eng.connect() as c:
        n = c.execute(text(
            "SELECT count(DISTINCT p.event_id) FROM event_participants p JOIN events e ON e.id = p.event_id "
            "WHERE p.seen_at IS NULL AND e.status = 'published'")).scalar()
    assert n <= 2
