"""מועדי השלמה וטופסי מבחן (M2, #147; טכנולוגי §4.6)

makeup_forms לפי §4.6: המפתח הראשי הוא original_event_id (טופס אחד לכל מבחן מקורי), והעמודות
uploaded_by ו-uploaded_at. העמודה id והאילוץ הייחודי על event_id הוסרו (המפתח הראשי מחליף אותם).
אחורה: הכול חוזר, כולל id (SERIAL) כמפתח ראשי והייחודיות על event_id.

Revision ID: e7b2c4a91f30
Revises: d5f9a059e3c1
Create Date: 2026-12-17 20:00:00

"""
from typing import Sequence, Union

from alembic import op


revision: str = 'e7b2c4a91f30'
down_revision: Union[str, Sequence[str], None] = 'd5f9a059e3c1'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.drop_constraint('makeup_forms_pkey', 'makeup_forms', type_='primary')
    op.drop_constraint('makeup_forms_event_id_key', 'makeup_forms', type_='unique')
    op.drop_column('makeup_forms', 'id')
    op.alter_column('makeup_forms', 'event_id', new_column_name='original_event_id')
    op.alter_column('makeup_forms', 'uploaded_by_id', new_column_name='uploaded_by')
    op.alter_column('makeup_forms', 'created_at', new_column_name='uploaded_at')
    op.create_primary_key('makeup_forms_pkey', 'makeup_forms', ['original_event_id'])


def downgrade() -> None:
    op.drop_constraint('makeup_forms_pkey', 'makeup_forms', type_='primary')
    op.alter_column('makeup_forms', 'uploaded_at', new_column_name='created_at')
    op.alter_column('makeup_forms', 'uploaded_by', new_column_name='uploaded_by_id')
    op.alter_column('makeup_forms', 'original_event_id', new_column_name='event_id')
    op.execute("ALTER TABLE makeup_forms ADD COLUMN id SERIAL")
    op.create_primary_key('makeup_forms_pkey', 'makeup_forms', ['id'])
    op.create_unique_constraint('makeup_forms_event_id_key', 'makeup_forms', ['event_id'])
