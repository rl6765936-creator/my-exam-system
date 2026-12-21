"""הודעה לכל הכיתה (U10, #449)

- class_messages: הודעה אחת (שולחת, כותרת, גוף, טקסט לצינתוק, מייל, הקבוצות שנבחרו).
- class_message_recipients: שורה לכל תלמידה, עם ההתראה בפעמון ("ראתה" = נקראה) ומצב המייל והצינתוק.
- settings: `messages.call_max_chars` = 200 (אורך מרבי לטקסט הצינתוק).

אחורה: הטבלאות וההגדרה יורדות.

Revision ID: c7d2e4a1b449
Revises: b5e7c1a9d302
Create Date: 2026-12-21 15:46:21

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'c7d2e4a1b449'
down_revision: Union[str, Sequence[str], None] = 'b5e7c1a9d302'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

NEW_SETTINGS = {"messages.call_max_chars": 200}
settings_table = sa.table('settings', sa.column('key', sa.String), sa.column('value', sa.JSON))


def upgrade() -> None:
    op.create_table('class_messages',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('sender_id', sa.Integer(), nullable=False),
    sa.Column('title', sa.String(length=120), nullable=False),
    sa.Column('body', sa.Text(), nullable=True),
    sa.Column('call_text', sa.String(length=500), nullable=True),
    sa.Column('send_email', sa.Boolean(), nullable=False),
    sa.Column('targets', sa.JSON(), nullable=False),
    sa.Column('picked_count', sa.Integer(), nullable=False),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.ForeignKeyConstraint(['sender_id'], ['users.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_class_messages_sender_id'), 'class_messages', ['sender_id'], unique=False)
    op.create_table('class_message_recipients',
    sa.Column('message_id', sa.Integer(), nullable=False),
    sa.Column('student_id', sa.Integer(), nullable=False),
    sa.Column('notification_id', sa.Integer(), nullable=True),
    sa.Column('email_status', sa.String(length=20), nullable=True),
    sa.Column('call_status', sa.String(length=20), nullable=True),
    sa.Column('call_sent_at', sa.DateTime(), nullable=True),
    sa.ForeignKeyConstraint(['message_id'], ['class_messages.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['notification_id'], ['notifications.id'], ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['student_id'], ['students.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('message_id', 'student_id')
    )
    op.create_index(op.f('ix_class_message_recipients_call_status'), 'class_message_recipients', ['call_status'], unique=False)
    op.bulk_insert(settings_table, [{"key": k, "value": v} for k, v in NEW_SETTINGS.items()])


def downgrade() -> None:
    op.execute(settings_table.delete().where(settings_table.c.key.in_(list(NEW_SETTINGS))))
    op.drop_index(op.f('ix_class_message_recipients_call_status'), table_name='class_message_recipients')
    op.drop_table('class_message_recipients')
    op.drop_index(op.f('ix_class_messages_sender_id'), table_name='class_messages')
    op.drop_table('class_messages')
