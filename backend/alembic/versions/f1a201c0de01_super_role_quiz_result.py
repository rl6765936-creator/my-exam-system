"""תפקיד-על במקום מזכירת-על והנהלה, ותוצאת בוחן בלי ציון (R1 #201, החלטות 800, 804, 806)

- users.roles: super_secretary -> super_role + secretary (מי שהייתה מזכירת-על שומרת גם את עבודת המזכירות).
  management יורד. מי שהיה לה רק management נשארת בלי תפקיד, עד שבעלת תפקיד-על נותנת לה תפקיד.
- quiz_records.result: pass / fail, או ריק (נוכחות בצפייה ורשומות ישנות).
downgrade: super_role -> super_secretary. מי שהיה לה management לא משוחזרת.

Revision ID: f1a201c0de01
Revises: 5f7070069dc8
"""
import json

import sqlalchemy as sa
from alembic import op

revision = "f1a201c0de01"
down_revision = "5f7070069dc8"
branch_labels = None
depends_on = None


def _map_roles(change) -> None:
    conn = op.get_bind()
    for uid, roles in conn.execute(sa.text("SELECT id, roles FROM users")).all():
        old = json.loads(roles) if isinstance(roles, str) else list(roles or [])
        new = list(dict.fromkeys(change(old)))
        if new != old:
            conn.execute(sa.text("UPDATE users SET roles = CAST(:r AS json) WHERE id = :i"),
                         {"r": json.dumps(new), "i": uid})


def upgrade() -> None:
    _map_roles(lambda rs: [n for r in rs for n in (
        ("super_role", "secretary") if r == "super_secretary" else () if r == "management" else (r,))])
    op.add_column("quiz_records", sa.Column("result", sa.String(length=40), nullable=True))
    op.create_check_constraint("ck_quiz_records_result", "quiz_records", "result IS NULL OR result IN ('pass', 'fail')")


def downgrade() -> None:
    op.drop_constraint("ck_quiz_records_result", "quiz_records", type_="check")
    op.drop_column("quiz_records", "result")
    _map_roles(lambda rs: ["super_secretary" if r == "super_role" else r for r in rs])
