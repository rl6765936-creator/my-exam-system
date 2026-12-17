"""ייבוא אקסל, שלב 2 (משימה 011): שורה לכל שורה בקובץ, קובץ שמור וסטטוסים לפי אפיון טכנולוגי §4.7

imports: נוספו file_id (הקובץ שנשמר), committed_at, error (פענוח ברקע שנכשל). הסטטוס saved נקרא committed,
ונוסף cancelled. העמודה preview (JSON של התצוגה המקדימה) הוסרה: השורות נשמרות ב-import_rows.
import_rows: מעכשיו כל שורה בקובץ, לא רק התור. content -> raw, reason -> error, handled_by_id -> resolved_by_id,
ונוספו row_no, parsed, resolution, resolved_at. status הוא סיווג השורה (valid / unmatched / duplicate / error),
והטיפול הידני נשמר ב-resolution (assigned / rejected). שורה בתור = unmatched, בייבוא committed, בלי resolution.

Revision ID: c3f8a1d27011
Revises: b7e1c0d5a012
Create Date: 2026-12-17 18:00:00

"""
import json
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'c3f8a1d27011'
down_revision: Union[str, Sequence[str], None] = 'b7e1c0d5a012'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# קבוצה בתצוגה המקדימה הישנה -> סטטוס שורה
GROUPS = {"ok": "valid", "unknown": "unmatched", "duplicates": "duplicate", "errors": "error"}


def _json(v):
    if v is None or isinstance(v, (dict, list)):
        return v
    return json.loads(v)


def upgrade() -> None:
    op.add_column('imports', sa.Column('file_id', sa.Integer(), nullable=True))
    op.add_column('imports', sa.Column('error', sa.String(length=500), nullable=True))
    op.add_column('imports', sa.Column('committed_at', sa.DateTime(), nullable=True))
    op.create_foreign_key('imports_file_id_fkey', 'imports', 'files', ['file_id'], ['id'])
    op.execute("UPDATE imports SET status='committed', committed_at=created_at WHERE status='saved'")

    op.alter_column('import_rows', 'content', new_column_name='raw')
    op.alter_column('import_rows', 'reason', new_column_name='error', nullable=True)
    op.alter_column('import_rows', 'handled_by_id', new_column_name='resolved_by_id')
    op.add_column('import_rows', sa.Column('row_no', sa.Integer(), nullable=True))
    op.add_column('import_rows', sa.Column('parsed', sa.JSON(), nullable=True))
    op.add_column('import_rows', sa.Column('resolution', sa.String(length=20), nullable=True))
    op.add_column('import_rows', sa.Column('resolved_at', sa.DateTime(), nullable=True))
    op.create_index(op.f('ix_import_rows_import_id'), 'import_rows', ['import_id'], unique=False)
    # השורות הקיימות הן שורות התור: "לא זוהו", והטיפול בהן עובר ל-resolution
    op.execute("""UPDATE import_rows SET
        resolution = CASE status WHEN 'resolved' THEN 'assigned' WHEN 'rejected' THEN 'rejected' END,
        resolved_at = CASE WHEN status <> 'pending' THEN created_at END,
        status = 'unmatched'""")

    # התצוגה המקדימה (JSON) -> שורה לכל שורה בקובץ. בייבוא שנשמר, "לא זוהו" כבר נמצאות בטבלה (התור)
    conn = op.get_bind()
    rows_t = sa.table('import_rows', sa.column('import_id', sa.Integer), sa.column('row_no', sa.Integer),
                      sa.column('raw', sa.JSON), sa.column('parsed', sa.JSON), sa.column('status', sa.String),
                      sa.column('error', sa.String), sa.column('student_id', sa.Integer),
                      sa.column('created_at', sa.DateTime))
    for iid, status, preview, counts, created in conn.execute(sa.text(
            "SELECT id, status, preview, counts, created_at FROM imports WHERE preview IS NOT NULL")).all():
        preview, counts = _json(preview) or {}, _json(counts) or {}
        new, tally = [], {"total": 0, "valid": 0, "unmatched": 0, "duplicate": 0, "error": 0}
        for group, st in GROUPS.items():
            for item in preview.get(group) or []:
                tally[st] += 1
                tally["total"] += 1
                if st == "unmatched" and status == "committed":
                    continue
                data = item.get("data")
                new.append({"import_id": iid, "row_no": item.get("line"), "raw": item.get("row") or {},
                            "parsed": data, "status": st, "error": item.get("reason"),
                            "student_id": data.get("student_id") if isinstance(data, dict) else None,
                            "created_at": created})
        if new:
            op.bulk_insert(rows_t, new)
        conn.execute(sa.text("UPDATE imports SET counts = CAST(:c AS json) WHERE id = :i"),
                     {"c": json.dumps({**tally, **counts}), "i": iid})
    op.drop_column('imports', 'preview')


def downgrade() -> None:
    conn = op.get_bind()
    op.add_column('imports', sa.Column('preview', sa.JSON(), nullable=True))
    # התצוגה המקדימה חוזרת ל-JSON מתוך השורות
    back = {v: k for k, v in GROUPS.items()}
    previews: dict[int, dict] = {}
    for iid, row_no, raw, parsed, st, err in conn.execute(sa.text(
            "SELECT import_id, row_no, raw, parsed, status, error FROM import_rows ORDER BY import_id, row_no, id")).all():
        p = previews.setdefault(iid, {k: [] for k in GROUPS})
        item = {"line": row_no, "row": _json(raw)}
        if st == "valid":
            item["data"] = _json(parsed)
        else:
            item["reason"] = err
        p[back.get(st, "errors")].append(item)
    for iid, p in previews.items():
        conn.execute(sa.text("UPDATE imports SET preview = CAST(:p AS json) WHERE id = :i"),
                     {"p": json.dumps(p, ensure_ascii=False), "i": iid})

    # לפני 011 הטבלה החזיקה רק את התור: "לא זוהו" בייבוא שנשמר. ייבוא שבוטל לא היה קיים
    op.execute("DELETE FROM imports WHERE status = 'cancelled'")
    op.execute("""DELETE FROM import_rows WHERE status <> 'unmatched'
        OR import_id NOT IN (SELECT id FROM imports WHERE status = 'committed')""")
    op.execute("""UPDATE import_rows SET
        status = CASE resolution WHEN 'assigned' THEN 'resolved' WHEN 'rejected' THEN 'rejected' ELSE 'pending' END,
        error = COALESCE(error, '')""")
    op.drop_index(op.f('ix_import_rows_import_id'), table_name='import_rows')
    op.drop_column('import_rows', 'resolved_at')
    op.drop_column('import_rows', 'resolution')
    op.drop_column('import_rows', 'parsed')
    op.drop_column('import_rows', 'row_no')
    op.alter_column('import_rows', 'resolved_by_id', new_column_name='handled_by_id')
    op.alter_column('import_rows', 'error', new_column_name='reason', nullable=False)
    op.alter_column('import_rows', 'raw', new_column_name='content')

    op.execute("UPDATE imports SET status='saved' WHERE status='committed'")
    op.drop_constraint('imports_file_id_fkey', 'imports', type_='foreignkey')
    op.drop_column('imports', 'committed_at')
    op.drop_column('imports', 'error')
    op.drop_column('imports', 'file_id')
