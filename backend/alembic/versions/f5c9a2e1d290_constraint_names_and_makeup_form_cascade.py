"""שמות אילוצים ורצפים כמו ב-create_all, ו-ON DELETE CASCADE לטופס השלמה (FIX59, #328; החלטה 1290)

- שינויי שם של טבלאות ועמודות (e4a1b2c3d154, a1e5c0d14144, d2a8f022c1e5, c3f8a1d27011 ועוד) השאירו את
  השמות הישנים של ה-PK, ה-FK, ה-UNIQUE והרצפים. מסד הבדיקות נבנה ב-create_all ושם השמות חדשים, ולכן
  מיגרציה שנכתבת מול מסד הבדיקות לא מוצאת את האילוץ ב-production. כאן משנים את השמות לשמות של create_all.
  השינוי רק אם השם הישן קיים (מסד שנבנה ב-create_all ואחר כך stamp כבר עם השמות החדשים).
- makeup_forms.original_event_id: ON DELETE CASCADE, כמו שאר הטבלאות שתלויות ב-events. בלי זה מחיקת
  טיוטה שהועלה לה טופס השלמה נכשלה בשגיאת 500.

אחורה: המפתח הזר חוזר בלי ON DELETE, והשמות חוזרים לשמות הישנים (שה-downgrade של המיגרציות הקודמות מכיר).

Revision ID: f5c9a2e1d290
Revises: c2b7d4e19a30
Create Date: 2026-12-20 22:00:00

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "f5c9a2e1d290"
down_revision: Union[str, None] = "c2b7d4e19a30"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# (טבלה, שם ישן, שם חדש). שינוי שם של PK או UNIQUE משנה גם את שם האינדקס שלו
CONSTRAINTS = [
    ("approval_votes", "approval_decisions_pkey", "approval_votes_pkey"),
    ("approval_votes", "approval_decisions_acting_id_fkey", "approval_votes_acting_id_fkey"),
    ("approval_votes", "approval_decisions_approver_id_fkey", "approval_votes_approver_id_fkey"),
    ("approval_votes", "approval_decisions_recorded_by_id_fkey", "approval_votes_recorded_by_id_fkey"),
    ("approval_votes", "approval_decisions_request_id_fkey", "approval_votes_request_id_fkey"),
    ("coordinator_availability", "availability_pkey", "coordinator_availability_pkey"),
    ("coordinator_availability", "availability_user_id_key", "coordinator_availability_user_id_key"),
    ("coordinator_availability", "availability_user_id_fkey", "coordinator_availability_user_id_fkey"),
    ("coordinator_availability", "availability_substitute_id_fkey",
     "coordinator_availability_substitute_user_id_fkey"),
    ("exam_results", "attendance_results_event_id_fkey", "exam_results_event_id_fkey"),
    ("exam_results", "attendance_results_student_id_fkey", "exam_results_student_id_fkey"),
    ("import_rows", "import_rows_handled_by_id_fkey", "import_rows_resolved_by_id_fkey"),
    ("makeup_duties", "debts_pkey", "makeup_duties_pkey"),
    ("makeup_duties", "debts_event_id_fkey", "makeup_duties_original_event_id_fkey"),
    ("makeup_duties", "debts_specialization_id_fkey", "makeup_duties_specialization_id_fkey"),
    ("makeup_duties", "debts_student_id_fkey", "makeup_duties_student_id_fkey"),
    ("makeup_duties", "debts_subject_id_fkey", "makeup_duties_subject_id_fkey"),
    ("makeup_forms", "makeup_forms_event_id_fkey", "makeup_forms_original_event_id_fkey"),
    ("makeup_forms", "makeup_forms_uploaded_by_id_fkey", "makeup_forms_uploaded_by_fkey"),
    ("makeup_requests", "makeup_requests_assignment_approved_by_id_fkey",
     "makeup_requests_placement_approved_by_fkey"),
    ("makeup_requests", "makeup_requests_debt_id_fkey", "makeup_requests_duty_id_fkey"),
    ("makeup_requests", "makeup_requests_eligibility_by_id_fkey", "makeup_requests_eligibility_by_fkey"),
    ("makeup_requests", "makeup_requests_opened_by_id_fkey", "makeup_requests_opened_by_user_id_fkey"),
    ("makeup_requests", "makeup_requests_slot_id_fkey", "makeup_requests_session_id_fkey"),
    ("makeup_session_exams", "slot_events_pkey", "makeup_session_exams_pkey"),
    ("makeup_session_exams", "slot_events_event_id_fkey", "makeup_session_exams_original_event_id_fkey"),
    ("makeup_session_exams", "slot_events_slot_id_fkey", "makeup_session_exams_session_id_fkey"),
    ("makeup_session_subjects", "slot_subjects_pkey", "makeup_session_subjects_pkey"),
    ("makeup_session_subjects", "slot_subjects_slot_id_fkey", "makeup_session_subjects_session_id_fkey"),
    ("makeup_session_subjects", "slot_subjects_subject_id_fkey", "makeup_session_subjects_subject_id_fkey"),
    ("makeup_sessions", "makeup_slots_pkey", "makeup_sessions_pkey"),
    ("makeup_sessions", "makeup_slots_created_by_id_fkey", "makeup_sessions_created_by_id_fkey"),
]

SEQUENCES = [
    ("approval_decisions_id_seq", "approval_votes_id_seq"),
    ("availability_id_seq", "coordinator_availability_id_seq"),
    ("debts_id_seq", "makeup_duties_id_seq"),
    ("makeup_slots_id_seq", "makeup_sessions_id_seq"),
]

FORM_FK = "makeup_forms_original_event_id_fkey"


def _has_constraint(bind, table: str, name: str) -> bool:
    return bind.execute(sa.text(
        "SELECT 1 FROM pg_constraint WHERE conrelid = to_regclass(:t) AND conname = :n"),
        {"t": table, "n": name}).first() is not None


def _has_sequence(bind, name: str) -> bool:
    return bind.execute(sa.text("SELECT to_regclass(:n)"), {"n": name}).scalar() is not None


def _rename(pairs_c, pairs_s) -> None:
    bind = op.get_bind()
    for table, old, new in pairs_c:
        if _has_constraint(bind, table, old) and not _has_constraint(bind, table, new):
            op.execute(f'ALTER TABLE {table} RENAME CONSTRAINT "{old}" TO "{new}"')
    for old, new in pairs_s:
        if _has_sequence(bind, old) and not _has_sequence(bind, new):
            op.execute(f'ALTER SEQUENCE "{old}" RENAME TO "{new}"')


def upgrade() -> None:
    _rename(CONSTRAINTS, SEQUENCES)
    op.drop_constraint(FORM_FK, "makeup_forms", type_="foreignkey")
    op.create_foreign_key(FORM_FK, "makeup_forms", "events", ["original_event_id"], ["id"], ondelete="CASCADE")


def downgrade() -> None:
    op.drop_constraint(FORM_FK, "makeup_forms", type_="foreignkey")
    op.create_foreign_key(FORM_FK, "makeup_forms", "events", ["original_event_id"], ["id"])
    _rename([(t, new, old) for t, old, new in CONSTRAINTS], [(new, old) for old, new in SEQUENCES])
