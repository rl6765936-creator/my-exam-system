"""בקשות דחייה מקצה לקצה (P1, #161)

- postpone_requests.urgent: בקשה שהוגשה פחות מ-postponement.urgent_days לפני המבחן (ממצא F2).
- אינדקס ייחודי חלקי uq_postpone_requests_active: בקשה פעילה (ממתינה או אושרה) אחת לכל מבחן ותלמידה (טכנולוגי §4.5).
  לפני יצירתו, בקשה פעילה כפולה (אם יש) מסומנת "בוטלה", כך שנשארת רק הראשונה.
- הגדרה חדשה postponement.urgent_days = 3. הסטטוס החדש expired ("לא טופלה") לא דורש שינוי סכמה (עמודת טקסט בלי CHECK).
אחורה: האינדקס והעמודה נמחקים, ובקשות "לא טופלה" חוזרות ל"ממתינה"; ההגדרה יורדת.

Revision ID: f1a9d2c7b3e5
Revises: 5f7070069dc8
Create Date: 2026-12-20 18:00:00

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = 'f1a9d2c7b3e5'
down_revision: Union[str, Sequence[str], None] = '5f7070069dc8'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

NEW_SETTINGS = {"postponement.urgent_days": 3}

settings_table = sa.table('settings', sa.column('key', sa.String), sa.column('value', sa.JSON))


def upgrade() -> None:
    op.add_column('postpone_requests', sa.Column('urgent', sa.Boolean(), server_default=sa.false(), nullable=False))
    op.execute("""
        UPDATE postpone_requests p SET status = 'cancelled'
        WHERE p.status IN ('pending', 'approved') AND EXISTS (
            SELECT 1 FROM postpone_requests o
            WHERE o.event_id = p.event_id AND o.student_id = p.student_id
              AND o.status IN ('pending', 'approved') AND o.id < p.id)
    """)
    op.create_index('uq_postpone_requests_active', 'postpone_requests', ['event_id', 'student_id'], unique=True,
                    postgresql_where=sa.text("status IN ('pending', 'approved')"))
    op.bulk_insert(settings_table, [{"key": k, "value": v} for k, v in NEW_SETTINGS.items()])


def downgrade() -> None:
    op.execute(settings_table.delete().where(settings_table.c.key.in_(list(NEW_SETTINGS))))
    op.execute("UPDATE postpone_requests SET status = 'pending' WHERE status = 'expired'")
    op.drop_index('uq_postpone_requests_active', table_name='postpone_requests')
    op.drop_column('postpone_requests', 'urgent')
