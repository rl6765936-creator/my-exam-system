"""ייצוא טבלה לאקסל (109 / TECH-20): כותרות בעברית, גיליון מימין לשמאל, שורת כותרות מודגשת וקבועה.
משמש את ערכת ההשלמה, דוח החוסרים, דוח החובות ותבניות הייבוא."""
import io
import re
from typing import Any, Sequence

from openpyxl import Workbook
from openpyxl.styles import Font

XLSX_MIME = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"

MIN_WIDTH = 10
MAX_WIDTH = 50


def _sheet_title(title: str) -> str:
    """אקסל מגביל שם גיליון ל-31 תווים בלי : \\ / ? * [ ]."""
    clean = re.sub(r"[:\\/?*\[\]]", " ", title or "").strip()
    return clean[:31] or "גיליון1"


def table_xlsx(headers: Sequence[str], rows: Sequence[Sequence[Any]], sheet_title: str = "גיליון1") -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = _sheet_title(sheet_title)
    ws.sheet_view.rightToLeft = True
    ws.append(list(headers))
    for cell in ws[1]:
        cell.font = Font(bold=True)
    for r in rows:
        ws.append(list(r))
    ws.freeze_panes = "A2"
    for col in ws.columns:
        longest = max((len(str(c.value)) for c in col if c.value is not None), default=0)
        ws.column_dimensions[col[0].column_letter].width = min(max(longest + 2, MIN_WIDTH), MAX_WIDTH)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
