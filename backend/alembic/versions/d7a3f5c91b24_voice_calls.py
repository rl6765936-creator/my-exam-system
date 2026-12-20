"""צינתוק לפני מבחן השלמה: voice_calls (Issue #159, M6; אפיון טכנולוגי §4.6, §5.7)

- הטבלאות `calls` ו-`call_items` של אב הטיפוס מוחלפות ב-`voice_calls` ו-`voice_call_items` (§4.6):
  `send_date` ← `call_date`, סטטוס `scheduled` ← `planned`, ושדות חדשים: kind (תזכורת או סוף שנה),
  cancelled_by / cancelled_at, provider_ref, sent_at, error, created_at ו-coordinator_notified_at (במקום דגל).
  לפריט נוספו duty_id (צינתוק סוף שנה מזכיר חובות, לא בקשות), cancelled_at ו-cancel_reason.
  אינדקס ייחודי חלקי: שיחה מתוכננת אחת ביום לתלמידה מכל סוג.
- הגדרות חדשות (טבלת settings): voice.plan_time, voice.send_time, voice.morning_send_time,
  voice.alert_lead_minutes, voice.daily_limit, voice.year_end_enabled, voice.year_end_school_days_before.
- נתונים: שורות קיימות מועתקות עם המרת הסטטוס. אחורה: מועתקות חזרה (planned ← scheduled);
  צינתוקי סוף שנה (בלי בקשה) לא חוזרים.

Revision ID: d7a3f5c91b24
Revises: a600b5ab7e01
Create Date: 2026-12-20 14:00:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'd7a3f5c91b24'
down_revision: Union[str, Sequence[str], None] = "a600b5ab7e01"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

NEW_SETTINGS = {
    "voice.plan_time": "12:00",
    "voice.send_time": "17:00",
    "voice.morning_send_time": "07:30",
    "voice.window_start": "07:00",
    "voice.window_end": "21:00",
    "voice.alert_lead_minutes": 60,
    "voice.daily_limit": None,
    "voice.year_end_enabled": True,
    "voice.year_end_school_days_before": 3,
}
settings_table = sa.table('settings', sa.column('key', sa.String), sa.column('value', sa.JSON(none_as_null=False)))


def _reset_sequence(table: str) -> None:
    op.execute(f"SELECT setval(pg_get_serial_sequence('{table}', 'id'), "
               f"COALESCE((SELECT max(id) FROM {table}), 0) + 1, false)")


def upgrade() -> None:
    op.create_table(
        'voice_calls',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('student_id', sa.Integer(), nullable=False),
        sa.Column('call_date', sa.Date(), nullable=False),
        sa.Column('send_morning', sa.Boolean(), nullable=False),
        sa.Column('kind', sa.String(length=40), server_default='reminder', nullable=False),
        sa.Column('status', sa.String(length=40), server_default='planned', nullable=False),
        sa.Column('cancelled_by', sa.Integer(), nullable=True),
        sa.Column('cancelled_at', sa.DateTime(), nullable=True),
        sa.Column('coordinator_notified_at', sa.DateTime(), nullable=True),
        sa.Column('sent_at', sa.DateTime(), nullable=True),
        sa.Column('provider_ref', sa.String(length=100), nullable=True),
        sa.Column('error', sa.Text(), nullable=True),
        sa.Column('created_at', sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(['student_id'], ['students.id']),
        sa.ForeignKeyConstraint(['cancelled_by'], ['users.id']),
        sa.PrimaryKeyConstraint('id'),
        sa.CheckConstraint("status IN ('planned', 'cancelled', 'sent', 'failed')", name='ck_voice_calls_status'),
        sa.CheckConstraint("kind IN ('reminder', 'year_end')", name='ck_voice_calls_kind'),
    )
    op.create_index('ix_voice_calls_student_id', 'voice_calls', ['student_id'])
    op.create_index('ix_voice_calls_call_date', 'voice_calls', ['call_date'])
    op.create_index('uq_voice_calls_student_day_planned', 'voice_calls', ['student_id', 'call_date', 'kind'],
                    unique=True, postgresql_where=sa.text("status = 'planned'"))
    op.create_table(
        'voice_call_items',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('call_id', sa.Integer(), nullable=False),
        sa.Column('request_id', sa.Integer(), nullable=True),
        sa.Column('duty_id', sa.Integer(), nullable=True),
        sa.Column('cancelled', sa.Boolean(), nullable=False),
        sa.Column('cancelled_by', sa.Integer(), nullable=True),
        sa.Column('cancelled_at', sa.DateTime(), nullable=True),
        sa.Column('cancel_reason', sa.String(length=200), nullable=True),
        sa.ForeignKeyConstraint(['call_id'], ['voice_calls.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['request_id'], ['makeup_requests.id']),
        sa.ForeignKeyConstraint(['duty_id'], ['makeup_duties.id']),
        sa.ForeignKeyConstraint(['cancelled_by'], ['users.id']),
        sa.PrimaryKeyConstraint('id'),
        sa.CheckConstraint('request_id IS NOT NULL OR duty_id IS NOT NULL', name='ck_voice_call_items_ref'),
    )
    op.create_index('ix_voice_call_items_call_id', 'voice_call_items', ['call_id'])
    op.create_index('ix_voice_call_items_request_id', 'voice_call_items', ['request_id'])
    # האינדקס הייחודי מרשה שיחה מתוכננת אחת ביום לתלמידה: באב הטיפוס היו שתיים (בוקר ואחר הצהריים). ממזגים
    # את הפריטים לשיחה בעלת המזהה הנמוך ומוחקים את השאר
    op.execute("""
        UPDATE call_items ci SET call_id = k.keep
        FROM (SELECT id, min(id) OVER (PARTITION BY student_id, send_date) AS keep
              FROM calls WHERE status = 'scheduled') k
        WHERE ci.call_id = k.id AND k.id <> k.keep""")
    op.execute("""
        DELETE FROM calls WHERE id IN (
            SELECT id FROM (SELECT id, min(id) OVER (PARTITION BY student_id, send_date) AS keep
                            FROM calls WHERE status = 'scheduled') k WHERE id <> keep)""")
    op.execute("""
        INSERT INTO voice_calls (id, student_id, call_date, send_morning, kind, status, coordinator_notified_at)
        SELECT id, student_id, send_date, send_morning, 'reminder',
               CASE status WHEN 'scheduled' THEN 'planned' ELSE status END,
               CASE WHEN coordinator_notified THEN now() END
        FROM calls""")
    op.execute("""
        INSERT INTO voice_call_items (id, call_id, request_id, cancelled, cancelled_by)
        SELECT id, call_id, request_id, cancelled, cancelled_by_id FROM call_items""")
    _reset_sequence('voice_calls')
    _reset_sequence('voice_call_items')
    op.drop_table('call_items')
    op.drop_index('ix_calls_send_date', table_name='calls')
    op.drop_table('calls')
    op.bulk_insert(settings_table, [{"key": k, "value": v} for k, v in NEW_SETTINGS.items()])


def downgrade() -> None:
    op.execute(settings_table.delete().where(settings_table.c.key.in_(list(NEW_SETTINGS))))
    op.create_table(
        'calls',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('student_id', sa.Integer(), nullable=False),
        sa.Column('send_date', sa.Date(), nullable=False),
        sa.Column('send_morning', sa.Boolean(), nullable=False),
        sa.Column('status', sa.String(length=20), nullable=False),
        sa.Column('coordinator_notified', sa.Boolean(), nullable=False),
        sa.ForeignKeyConstraint(['student_id'], ['students.id']),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_calls_send_date', 'calls', ['send_date'])
    op.create_table(
        'call_items',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('call_id', sa.Integer(), nullable=False),
        sa.Column('request_id', sa.Integer(), nullable=False),
        sa.Column('cancelled', sa.Boolean(), nullable=False),
        sa.Column('cancelled_by_id', sa.Integer(), nullable=True),
        sa.ForeignKeyConstraint(['call_id'], ['calls.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['cancelled_by_id'], ['users.id']),
        sa.ForeignKeyConstraint(['request_id'], ['makeup_requests.id']),
        sa.PrimaryKeyConstraint('id'),
    )
    op.execute("""
        INSERT INTO calls (id, student_id, send_date, send_morning, status, coordinator_notified)
        SELECT id, student_id, call_date, send_morning,
               CASE status WHEN 'planned' THEN 'scheduled' ELSE status END, coordinator_notified_at IS NOT NULL
        FROM voice_calls WHERE kind = 'reminder'""")
    op.execute("""
        INSERT INTO call_items (id, call_id, request_id, cancelled, cancelled_by_id)
        SELECT i.id, i.call_id, i.request_id, i.cancelled, i.cancelled_by
        FROM voice_call_items i JOIN voice_calls c ON c.id = i.call_id
        WHERE c.kind = 'reminder' AND i.request_id IS NOT NULL""")
    _reset_sequence('calls')
    _reset_sequence('call_items')
    op.drop_table('voice_call_items')
    op.drop_index('uq_voice_calls_student_day_planned', table_name='voice_calls')
    op.drop_table('voice_calls')
