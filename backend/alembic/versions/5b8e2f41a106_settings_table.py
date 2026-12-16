"""טבלת הגדרות מערכת (משימה 106; אפיון טכנולוגי §4.7 ו-§14)

יוצרת את settings, ומכניסה שורה לכל מפתח עם ברירת המחדל מפרק 14.
הערכים כאן הם צילום מצב בזמן כתיבת המיגרציה (מיגרציה לא משתנה אחרי שנכנסה);
הרישום החי של המפתחות נמצא ב-app/services/app_settings.py.

Revision ID: 5b8e2f41a106
Revises: e4d0e309436b
Create Date: 2026-12-16 22:30:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = '5b8e2f41a106'
down_revision: Union[str, Sequence[str], None] = 'e4d0e309436b'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

DEFAULTS = {
    "approval.response_hours.normal": 48,
    "approval.response_hours.urgent": 12,
    "approval.urgent_if_days_before": 3,
    "alternatives.count": 3,
    "alternatives.window_school_days": 20,
    "chain.max_swaps": 2,
    "attendance.list_reminder_school_days": 3,
    "absences.enabled": False,
    "summons.enabled": False,
    "results.store_score": False,
    "postponement.secretary_review": False,
    "postponement.reasons": ["מחלה", "אירוע משפחתי", "התנגשות עם מבחן אחר", "אחר"],
    "makeups.max_per_day": 2,
    "makeups.eligibility_reminder_days": 5,
    "makeups.old_duty_months": 3,
    "makeups.max_attempts": None,
    "makeups.missing_form_school_days": 3,
    "payments.enabled": False,
    "voice.enabled_by_default": True,
    "voice.default_timing": "1_day",
    "digest.send_time": "07:00",
    "graduates.reminder_dates": [[1, 9], [1, 3]],
}


def upgrade() -> None:
    table = op.create_table(
        'settings',
        sa.Column('key', sa.String(length=100), nullable=False),
        sa.Column('value', sa.JSON(none_as_null=False), nullable=True),
        sa.Column('updated_by_id', sa.Integer(), nullable=True),
        sa.Column('updated_at', sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(['updated_by_id'], ['users.id'], name='settings_updated_by_id_fkey',
                                ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('key', name='settings_pkey'),
    )
    op.bulk_insert(table, [{"key": k, "value": v} for k, v in DEFAULTS.items()])


def downgrade() -> None:
    op.drop_table('settings')
