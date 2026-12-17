"""בחנים ונוכחות בצפייה (משימה 052, אפיון טכנולוגי §4.5)

- quiz_records.item -> item_name (השם באפיון)
- אילוץ ייחודי לכל (kind, student_id, subject_id, item_name, date): אותה שורה מקובץ אחר מזוהה ככפולה
  (החלטה 191). לפני האילוץ נמחקות כפילויות קיימות, אם יש (נשארת הרשומה הראשונה)
- CHECK על kind (quiz / viewing), ואינדקסים על student_id, subject_id ו-import_id (דוח החוסרים, משימה 053)

Revision ID: a52e0c9b4d11
Revises: d2a8f022c1e5
Create Date: 2026-12-17 20:00:00

"""
from typing import Sequence, Union

from alembic import op


revision: str = 'a52e0c9b4d11'
down_revision: Union[str, Sequence[str], None] = 'd2a8f022c1e5'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.alter_column('quiz_records', 'item', new_column_name='item_name')
    op.execute("""
        DELETE FROM quiz_records a USING quiz_records b
        WHERE a.id > b.id AND a.kind = b.kind AND a.student_id = b.student_id
          AND a.subject_id = b.subject_id AND a.item_name = b.item_name AND a.date = b.date
    """)
    op.create_unique_constraint('uq_quiz_records_fact', 'quiz_records',
                                ['kind', 'student_id', 'subject_id', 'item_name', 'date'])
    op.create_check_constraint('ck_quiz_records_kind', 'quiz_records', "kind IN ('quiz', 'viewing')")
    op.create_index(op.f('ix_quiz_records_student_id'), 'quiz_records', ['student_id'], unique=False)
    op.create_index(op.f('ix_quiz_records_subject_id'), 'quiz_records', ['subject_id'], unique=False)
    op.create_index(op.f('ix_quiz_records_import_id'), 'quiz_records', ['import_id'], unique=False)


def downgrade() -> None:
    # כפילויות שנמחקו ב-upgrade לא חוזרות
    op.drop_index(op.f('ix_quiz_records_import_id'), table_name='quiz_records')
    op.drop_index(op.f('ix_quiz_records_subject_id'), table_name='quiz_records')
    op.drop_index(op.f('ix_quiz_records_student_id'), table_name='quiz_records')
    op.drop_constraint('ck_quiz_records_kind', 'quiz_records', type_='check')
    op.drop_constraint('uq_quiz_records_fact', 'quiz_records', type_='unique')
    op.alter_column('quiz_records', 'item_name', new_column_name='item')
