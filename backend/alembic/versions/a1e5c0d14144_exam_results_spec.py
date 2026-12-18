"""נוכחות ותוצאות לפי אפיון טכנולוגי §4.5 (Issue #144, משימות 019–021, 056)

- attendance_results -> exam_results. העמודה status (שש האפשרויות של עסקי פרק 10) מתפרקת ל-attendance
  (present / absent), result (pass / fail) ו-status (not_entered / entered / postponed_approved), כמו §4.5.
  grade -> score. נוספו import_row_id, created_at, created_by_id, updated_by_id. החלטה 200.
- result_list_approvals (event_id, approved_by_id, approved_at, absent_count, failed_count): אישור הרשימה.
  העמודות events.list_approved_at / list_approved_by_id עוברות אליה ונמחקות. החלטה 201.

אחורה: הכול חוזר, כולל הנתונים (המצב המשולב משוחזר משלוש העמודות, והאישורים חוזרים לעמודות של events).
created_by_id, updated_by_id, import_row_id ו-absent_count / failed_count לא משוחזרים (לא היו קודם).

Revision ID: a1e5c0d14144
Revises: e2c1a5d7f146
Create Date: 2026-12-17 18:00:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'a1e5c0d14144'
down_revision: Union[str, Sequence[str], None] = 'e2c1a5d7f146'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

ENUM = dict(native_enum=False, length=40)


def upgrade() -> None:
    # ---------- exam_results ----------
    op.rename_table('attendance_results', 'exam_results')
    op.execute('ALTER INDEX ix_attendance_results_event_id RENAME TO ix_exam_results_event_id')
    op.execute('ALTER INDEX ix_attendance_results_student_id RENAME TO ix_exam_results_student_id')
    op.execute('ALTER TABLE exam_results RENAME CONSTRAINT attendance_results_event_id_student_id_key '
               'TO uq_exam_results_event_student')
    op.execute('ALTER TABLE exam_results RENAME CONSTRAINT attendance_results_pkey TO exam_results_pkey')
    op.execute('ALTER SEQUENCE IF EXISTS attendance_results_id_seq RENAME TO exam_results_id_seq')
    op.alter_column('exam_results', 'status', new_column_name='old_status', existing_type=sa.String(length=40))
    op.alter_column('exam_results', 'grade', new_column_name='score', existing_type=sa.Double())
    op.add_column('exam_results', sa.Column('attendance', sa.Enum('present', 'absent', name='attendance', **ENUM),
                                            nullable=True))
    op.add_column('exam_results', sa.Column('result', sa.Enum('pass', 'fail', name='examoutcome', **ENUM),
                                            nullable=True))
    op.add_column('exam_results', sa.Column(
        'status', sa.Enum('not_entered', 'entered', 'postponed_approved', name='resultstatus', **ENUM),
        nullable=False, server_default='not_entered'))
    op.add_column('exam_results', sa.Column('import_row_id', sa.Integer(), nullable=True))
    op.add_column('exam_results', sa.Column('created_at', sa.DateTime(), nullable=True))
    op.add_column('exam_results', sa.Column('created_by_id', sa.Integer(), nullable=True))
    op.add_column('exam_results', sa.Column('updated_by_id', sa.Integer(), nullable=True))
    op.execute("""
        UPDATE exam_results SET
          status = CASE old_status WHEN 'not_entered' THEN 'not_entered' WHEN 'postponed' THEN 'postponed_approved'
                                   ELSE 'entered' END,
          attendance = CASE old_status WHEN 'absent' THEN 'absent'
                                       WHEN 'present' THEN 'present' WHEN 'passed' THEN 'present'
                                       WHEN 'failed' THEN 'present' END,
          result = CASE old_status WHEN 'passed' THEN 'pass' WHEN 'failed' THEN 'fail' END,
          score = CASE WHEN old_status IN ('passed', 'failed') THEN score END,
          created_at = updated_at
    """)
    op.alter_column('exam_results', 'status', server_default=None, existing_type=sa.String(length=40))
    op.alter_column('exam_results', 'created_at', nullable=False, existing_type=sa.DateTime())
    op.drop_column('exam_results', 'old_status')
    op.create_foreign_key('exam_results_import_row_id_fkey', 'exam_results', 'import_rows', ['import_row_id'], ['id'],
                          ondelete='SET NULL')
    op.create_foreign_key('exam_results_created_by_id_fkey', 'exam_results', 'users', ['created_by_id'], ['id'])
    op.create_foreign_key('exam_results_updated_by_id_fkey', 'exam_results', 'users', ['updated_by_id'], ['id'])
    op.create_check_constraint('ck_exam_results_status', 'exam_results',
                               "status IN ('not_entered', 'entered', 'postponed_approved')")
    op.create_check_constraint('ck_exam_results_attendance', 'exam_results',
                               "attendance IS NULL OR attendance IN ('present', 'absent')")
    op.create_check_constraint('ck_exam_results_result', 'exam_results', "result IS NULL OR result IN ('pass', 'fail')")
    op.create_check_constraint('ck_exam_results_result_needs_presence', 'exam_results',
                               "result IS NULL OR attendance = 'present'")
    op.create_check_constraint('ck_exam_results_entered_has_attendance', 'exam_results',
                               "(status = 'entered') = (attendance IS NOT NULL)")

    # ---------- result_list_approvals ----------
    op.create_table(
        'result_list_approvals',
        sa.Column('event_id', sa.Integer(), nullable=False),
        sa.Column('approved_by_id', sa.Integer(), nullable=False),
        sa.Column('approved_at', sa.DateTime(), nullable=False),
        sa.Column('absent_count', sa.Integer(), nullable=False),
        sa.Column('failed_count', sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(['event_id'], ['events.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['approved_by_id'], ['users.id']),
        sa.PrimaryKeyConstraint('event_id'),
    )
    op.execute("""
        INSERT INTO result_list_approvals (event_id, approved_by_id, approved_at, absent_count, failed_count)
        SELECT e.id, COALESCE(e.list_approved_by_id, e.owner_id), COALESCE(e.list_approved_at, now() AT TIME ZONE 'UTC'),
               (SELECT count(*) FROM exam_results r WHERE r.event_id = e.id AND r.attendance = 'absent'),
               (SELECT count(*) FROM exam_results r WHERE r.event_id = e.id AND r.result = 'fail')
        FROM events e WHERE e.list_status = 'approved'
    """)
    op.drop_column('events', 'list_approved_at')
    op.drop_column('events', 'list_approved_by_id')


def downgrade() -> None:
    op.add_column('events', sa.Column('list_approved_by_id', sa.Integer(), nullable=True))
    op.add_column('events', sa.Column('list_approved_at', sa.DateTime(), nullable=True))
    op.create_foreign_key('events_list_approved_by_id_fkey', 'events', 'users', ['list_approved_by_id'], ['id'])
    op.execute("""
        UPDATE events e SET list_approved_by_id = a.approved_by_id, list_approved_at = a.approved_at
        FROM result_list_approvals a WHERE a.event_id = e.id
    """)
    op.drop_table('result_list_approvals')

    for ck in ('ck_exam_results_entered_has_attendance', 'ck_exam_results_result_needs_presence',
               'ck_exam_results_result', 'ck_exam_results_attendance', 'ck_exam_results_status'):
        op.drop_constraint(ck, 'exam_results', type_='check')
    for fk in ('exam_results_updated_by_id_fkey', 'exam_results_created_by_id_fkey', 'exam_results_import_row_id_fkey'):
        op.drop_constraint(fk, 'exam_results', type_='foreignkey')
    op.add_column('exam_results', sa.Column(
        'old_status', sa.Enum('not_entered', 'present', 'absent', 'passed', 'failed', 'postponed', name='attstatus',
                              **ENUM), nullable=False, server_default='not_entered'))
    op.execute("""
        UPDATE exam_results SET old_status = CASE
          WHEN status = 'postponed_approved' THEN 'postponed'
          WHEN status = 'not_entered' THEN 'not_entered'
          WHEN attendance = 'absent' THEN 'absent'
          WHEN result = 'pass' THEN 'passed'
          WHEN result = 'fail' THEN 'failed'
          ELSE 'present' END
    """)
    op.alter_column('exam_results', 'old_status', server_default=None, existing_type=sa.String(length=40))
    for col in ('updated_by_id', 'created_by_id', 'created_at', 'import_row_id', 'status', 'result', 'attendance'):
        op.drop_column('exam_results', col)
    op.alter_column('exam_results', 'score', new_column_name='grade', existing_type=sa.Double())
    op.alter_column('exam_results', 'old_status', new_column_name='status', existing_type=sa.String(length=40))
    op.execute('ALTER SEQUENCE IF EXISTS exam_results_id_seq RENAME TO attendance_results_id_seq')
    op.execute('ALTER TABLE exam_results RENAME CONSTRAINT exam_results_pkey TO attendance_results_pkey')
    op.execute('ALTER TABLE exam_results RENAME CONSTRAINT uq_exam_results_event_student '
               'TO attendance_results_event_id_student_id_key')
    op.execute('ALTER INDEX ix_exam_results_student_id RENAME TO ix_attendance_results_student_id')
    op.execute('ALTER INDEX ix_exam_results_event_id RENAME TO ix_attendance_results_event_id')
    op.rename_table('exam_results', 'attendance_results')
