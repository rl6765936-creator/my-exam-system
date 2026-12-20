"""super role instead of super secretary and management; quizzes record only failures (#201)

- users.roles: super_secretary -> secretary + super_role; management is removed, and a user who had only
  management is deactivated (her records stay). Decisions 20.12.2026, ט7, ט32.
- quiz_records: present nullable, new passed and grade columns (ט6: no grades, only students who did not pass).

Revision ID: b201c0de5e01
Revises: a600b5ab7e01
Create Date: 2026-12-20

"""
import json

import sqlalchemy as sa
from alembic import op

revision = 'b201c0de5e01'
down_revision = 'a600b5ab7e01'
branch_labels = None
depends_on = None


def _convert(mapping, deactivate_empty: bool = False) -> None:
    conn = op.get_bind()
    for uid, roles in conn.execute(sa.text("SELECT id, roles FROM users")).fetchall():
        old = json.loads(roles) if isinstance(roles, str) else list(roles or [])
        new = mapping(old)
        if new != old:
            conn.execute(sa.text("UPDATE users SET roles = CAST(:r AS json) WHERE id = :id"),
                         {"r": json.dumps(new), "id": uid})
            if deactivate_empty and not new:
                conn.execute(sa.text("UPDATE users SET active = false WHERE id = :id"), {"id": uid})


def _up(roles: list) -> list:
    out: list = []
    for r in roles:
        if r == "super_secretary":
            out += ["secretary", "super_role"]
        elif r != "management":
            out.append(r)
    return list(dict.fromkeys(out))


def _down(roles: list) -> list:
    """הדרך חזרה: תפקיד-על + מזכירה -> מזכירת-על. תפקיד-על בלי מזכירה נשאר כמו שהוא (הקוד הישן מתעלם ממנו),
    כדי שמעבר אחורה וקדימה לא ימחק אותו. חשבון הנהלה שהושבת נשאר מושבת."""
    if "super_role" not in roles or "secretary" not in roles:
        return roles
    rest = [r for r in roles if r != "super_role"]
    return [("super_secretary" if r == "secretary" else r) for r in rest]


def upgrade() -> None:
    _convert(_up, deactivate_empty=True)
    op.alter_column('quiz_records', 'present', existing_type=sa.Boolean(), nullable=True)
    op.add_column('quiz_records', sa.Column('passed', sa.Boolean(), nullable=True))
    op.add_column('quiz_records', sa.Column('grade', sa.Float(), nullable=True))


def downgrade() -> None:
    op.drop_column('quiz_records', 'grade')
    op.drop_column('quiz_records', 'passed')
    op.execute("UPDATE quiz_records SET present = false WHERE present IS NULL")
    op.alter_column('quiz_records', 'present', existing_type=sa.Boolean(), nullable=False)
    _convert(_down)
