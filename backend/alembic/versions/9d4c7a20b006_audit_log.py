"""היסטוריית שינויים: history ← audit_log לפי אפיון טכנולוגי §4.7 (משימה 006)

שינוי שמות בלבד – אף רשומה לא נמחקת:
- הטבלה history ← audit_log, וגם המפתח הראשי, הרצף (sequence) והמפתחות הזרים.
- עמודות: entity_type ← entity, actor_id ← actor_user_id, typed_by_id ← typed_by_user_id,
  old_value ← old, new_value ← new, created_at ← at.
- שני אינדקסים נפרדים הוחלפו באינדקס משולב (entity, entity_id), לשאילתת ההיסטוריה של ישות.
- הגדרה חדשה history.secretary_view (⏳ שאלה 9), ברירת מחדל "all".

Revision ID: 9d4c7a20b006
Revises: 5b8e2f41a106
Create Date: 2026-12-16 23:40:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = '9d4c7a20b006'
down_revision: Union[str, Sequence[str], None] = '5b8e2f41a106'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

COLUMNS = [  # (שם ישן, שם חדש)
    ('entity_type', 'entity'),
    ('actor_id', 'actor_user_id'),
    ('typed_by_id', 'typed_by_user_id'),
    ('old_value', 'old'),
    ('new_value', 'new'),
    ('created_at', 'at'),
]
# הגדרות חדשות שהמשימה מוסיפה לטבלת settings
NEW_SETTINGS = {"history.secretary_view": "all"}

FKEYS = [  # (שם ישן, שם חדש)
    ('history_actor_id_fkey', 'audit_log_actor_user_id_fkey'),
    ('history_typed_by_id_fkey', 'audit_log_typed_by_user_id_fkey'),
    ('history_approver_id_fkey', 'audit_log_approver_id_fkey'),
]


def upgrade() -> None:
    op.drop_index('ix_history_entity_id', table_name='history')
    op.drop_index('ix_history_entity_type', table_name='history')
    op.rename_table('history', 'audit_log')
    op.execute('ALTER SEQUENCE history_id_seq RENAME TO audit_log_id_seq')
    op.execute('ALTER TABLE audit_log RENAME CONSTRAINT history_pkey TO audit_log_pkey')
    for old, new in FKEYS:
        op.execute(f'ALTER TABLE audit_log RENAME CONSTRAINT {old} TO {new}')
    for old, new in COLUMNS:
        op.alter_column('audit_log', old, new_column_name=new)
    op.create_index('ix_audit_log_entity_entity_id', 'audit_log', ['entity', 'entity_id'])
    settings = sa.table('settings', sa.column('key', sa.String), sa.column('value', sa.JSON))
    op.bulk_insert(settings, [{"key": k, "value": v} for k, v in NEW_SETTINGS.items()])


def downgrade() -> None:
    for k in NEW_SETTINGS:
        op.execute(sa.text("DELETE FROM settings WHERE key = :k").bindparams(k=k))
    op.drop_index('ix_audit_log_entity_entity_id', table_name='audit_log')
    for old, new in COLUMNS:
        op.alter_column('audit_log', new, new_column_name=old)
    for old, new in FKEYS:
        op.execute(f'ALTER TABLE audit_log RENAME CONSTRAINT {new} TO {old}')
    op.execute('ALTER TABLE audit_log RENAME CONSTRAINT audit_log_pkey TO history_pkey')
    op.execute('ALTER SEQUENCE audit_log_id_seq RENAME TO history_id_seq')
    op.rename_table('audit_log', 'history')
    op.create_index('ix_history_entity_type', 'history', ['entity_type'])
    op.create_index('ix_history_entity_id', 'history', ['entity_id'])
