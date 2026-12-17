"""חובות ובקשות השלמה: ישויות וכללי מעבר (משימה 022; טכנולוגי §4.6)

- שמות טבלאות: debts ← makeup_duties, makeup_slots ← makeup_sessions, slot_events ← makeup_session_exams,
  slot_subjects ← makeup_session_subjects. שמות עמודות לפי §4.6 (original_event_id, duty_id, session_id,
  opened_by_user_id, eligibility_by, placement_approved_by, no_show_reason, voice_timing, start_time, change_reason).
- עמודות חדשות: makeup_duties.closed_by; makeup_requests.batch_id, eligibility_at, placement_approved_at, result.
- ערכי סטטוס לפי §4.6 (וגם awaiting_exception מ-UML §10.5), בשורות ובהיסטוריה (audit_log.old/new).
- אילוצי CHECK על הסטטוסים, העילה, התוצאה ו-voice_timing; ייחודיות (student, original_event) לחובה לא מבוטלת,
  וייחודיות (duty, attempt_no).

אחורה: הכול חוזר, כולל הערכים הישנים בשורות ובהיסטוריה. awaiting_exception חוזר ל-pending_assignment (כמו באב
הטיפוס: ממתינה לשיבוץ עם חריגה פתוחה), ו"לא הגיעה" שחזרה לבחירת מועד נשארת eligible.

Revision ID: d2a8f022c1e5
Revises: c7e1a017b4d2
Create Date: 2026-12-17 15:00:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'd2a8f022c1e5'
down_revision: Union[str, Sequence[str], None] = 'c7e1a017b4d2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

DUTY_STATUSES = ('open', 'in_progress', 'closed_passed', 'closed_manual', 'cancelled')
DUTY_REASONS = ('absent', 'failed', 'postponement_approved')
REQUEST_STATUSES = ('awaiting_eligibility', 'eligibility_rejected', 'awaiting_session_choice', 'awaiting_exception',
                    'awaiting_placement', 'placed', 'passed', 'failed', 'no_show', 'cancelled')
RESULTS = ('passed', 'failed', 'no_show')
VOICE_TIMINGS = ('2_days', '1_day', 'morning', 'none')
SESSION_STATUSES = ('published', 'changed', 'cancelled', 'held', 'completed')

# ערך ישן ← ערך חדש
REQUEST_MAP = {'pending_eligibility': 'awaiting_eligibility', 'rejected': 'eligibility_rejected',
               'eligible': 'awaiting_session_choice', 'pending_assignment': 'awaiting_placement',
               'assigned': 'placed'}
REASON_MAP = {'postponed': 'postponement_approved'}
SESSION_MAP = {'done': 'completed'}
VOICE_MAP = {'two_days': '2_days', 'one_day': '1_day'}

# (טבלה, ישן, חדש)
TABLES = [('debts', 'makeup_duties'), ('makeup_slots', 'makeup_sessions'), ('slot_events', 'makeup_session_exams'),
          ('slot_subjects', 'makeup_session_subjects')]
COLUMNS = [
    ('makeup_duties', 'event_id', 'original_event_id'),
    ('makeup_requests', 'debt_id', 'duty_id'),
    ('makeup_requests', 'opened_by_id', 'opened_by_user_id'),
    ('makeup_requests', 'eligibility_by_id', 'eligibility_by'),
    ('makeup_requests', 'slot_id', 'session_id'),
    ('makeup_requests', 'assignment_approved_by_id', 'placement_approved_by'),
    ('makeup_requests', 'result_note', 'no_show_reason'),
    ('makeup_requests', 'call_pref', 'voice_timing'),
    ('makeup_sessions', 'time', 'start_time'),
    ('makeup_sessions', 'reason', 'change_reason'),
    ('makeup_session_exams', 'slot_id', 'session_id'),
    ('makeup_session_exams', 'event_id', 'original_event_id'),
    ('makeup_session_subjects', 'slot_id', 'session_id'),
]
INDEXES = [('ix_debts_student_id', 'ix_makeup_duties_student_id'),
           ('ix_makeup_requests_debt_id', 'ix_makeup_requests_duty_id'),
           ('ix_makeup_slots_date', 'ix_makeup_sessions_date')]
CHECKS = [
    ('ck_makeup_duties_status', 'makeup_duties', 'status', DUTY_STATUSES),
    ('ck_makeup_duties_reason', 'makeup_duties', 'reason', DUTY_REASONS),
    ('ck_makeup_requests_status', 'makeup_requests', 'status', REQUEST_STATUSES),
    ('ck_makeup_requests_voice_timing', 'makeup_requests', 'voice_timing', VOICE_TIMINGS),
    ('ck_makeup_sessions_status', 'makeup_sessions', 'status', SESSION_STATUSES),
]


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


def _remap(table: str, column: str, mapping: dict[str, str]) -> None:
    for old, new in mapping.items():
        op.execute(sa.text(f"UPDATE {table} SET {column} = :new WHERE {column} = :old").bindparams(old=old, new=new))


def _remap_history(entity: str, key: str, mapping: dict[str, str]) -> None:
    for old, new in mapping.items():
        for col in ('old', 'new'):
            op.execute(sa.text(
                f"UPDATE audit_log SET {col} = jsonb_set({col}::jsonb, '{{{key}}}', to_jsonb(CAST(:new AS text)))::json "
                f"WHERE entity = :entity AND {col} IS NOT NULL AND json_typeof({col}) = 'object' "
                f"AND {col}->>'{key}' = :old"
            ).bindparams(old=old, new=new, entity=entity))


def _inverse(mapping: dict[str, str]) -> dict[str, str]:
    return {v: k for k, v in mapping.items()}


def upgrade() -> None:
    for old, new in TABLES:
        op.rename_table(old, new)
    for table, old, new in COLUMNS:
        op.alter_column(table, old, new_column_name=new)
    for old, new in INDEXES:
        op.execute(f'ALTER INDEX {old} RENAME TO {new}')

    op.add_column('makeup_duties', sa.Column('closed_by', sa.Integer(), sa.ForeignKey('users.id'), nullable=True))
    op.add_column('makeup_requests', sa.Column('batch_id', sa.String(length=36), nullable=True))
    op.add_column('makeup_requests', sa.Column('eligibility_at', sa.DateTime(), nullable=True))
    op.add_column('makeup_requests', sa.Column('placement_approved_at', sa.DateTime(), nullable=True))
    op.add_column('makeup_requests', sa.Column('result', sa.String(length=40), nullable=True))
    op.create_index('ix_makeup_requests_batch_id', 'makeup_requests', ['batch_id'])

    _remap('makeup_requests', 'status', REQUEST_MAP)
    _remap('makeup_requests', 'voice_timing', VOICE_MAP)
    _remap('makeup_duties', 'reason', REASON_MAP)
    _remap('makeup_sessions', 'status', SESSION_MAP)
    # תוצאה: מהסטטוס הסופי של הניסיון
    op.execute("UPDATE makeup_requests SET result = status WHERE status IN ('passed', 'failed', 'no_show')")
    _remap_history('makeup_request', 'status', REQUEST_MAP)
    _remap_history('slot', 'status', SESSION_MAP)
    _remap_history('debt', 'reason', REASON_MAP)

    for name, table, column, values in CHECKS:
        op.create_check_constraint(name, table, _in(column, values))
    op.create_check_constraint('ck_makeup_requests_result', 'makeup_requests',
                               f"result IS NULL OR {_in('result', RESULTS)}")
    op.create_unique_constraint('uq_makeup_requests_duty_attempt', 'makeup_requests', ['duty_id', 'attempt_no'])
    op.create_index('uq_makeup_duties_student_event_active', 'makeup_duties', ['student_id', 'original_event_id'],
                    unique=True, postgresql_where=sa.text("status <> 'cancelled'"))


def downgrade() -> None:
    op.drop_index('uq_makeup_duties_student_event_active', table_name='makeup_duties')
    op.drop_constraint('uq_makeup_requests_duty_attempt', 'makeup_requests', type_='unique')
    op.drop_constraint('ck_makeup_requests_result', 'makeup_requests', type_='check')
    for name, table, _column, _values in reversed(CHECKS):
        op.drop_constraint(name, table, type_='check')

    _remap_history('debt', 'reason', _inverse(REASON_MAP))
    _remap_history('slot', 'status', _inverse(SESSION_MAP))
    _remap_history('makeup_request', 'status', {**_inverse(REQUEST_MAP), 'awaiting_exception': 'pending_assignment'})
    _remap('makeup_sessions', 'status', _inverse(SESSION_MAP))
    _remap('makeup_duties', 'reason', _inverse(REASON_MAP))
    _remap('makeup_requests', 'voice_timing', _inverse(VOICE_MAP))
    _remap('makeup_requests', 'status', {**_inverse(REQUEST_MAP), 'awaiting_exception': 'pending_assignment'})

    op.drop_index('ix_makeup_requests_batch_id', table_name='makeup_requests')
    op.drop_column('makeup_requests', 'result')
    op.drop_column('makeup_requests', 'placement_approved_at')
    op.drop_column('makeup_requests', 'eligibility_at')
    op.drop_column('makeup_requests', 'batch_id')
    op.drop_column('makeup_duties', 'closed_by')

    for old, new in reversed(INDEXES):
        op.execute(f'ALTER INDEX {new} RENAME TO {old}')
    for table, old, new in reversed(COLUMNS):
        op.alter_column(table, new, new_column_name=old)
    for old, new in reversed(TABLES):
        op.rename_table(new, old)
