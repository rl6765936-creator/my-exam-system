"""ייצוא טבלה לאקסל (109 / TECH-20): כותרות בעברית, גיליון מימין לשמאל, שורת כותרות מודגשת וקבועה.
משמש את ערכת ההשלמה, דוח החוסרים, דוח החובות ותבניות הייבוא."""
import io
import re
from datetime import date, datetime
from typing import Any, Sequence

from openpyxl import Workbook
from openpyxl.styles import Font

from .util import heb_date

XLSX_MIME = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"

MIN_WIDTH = 10
MAX_WIDTH = 50


def _sheet_title(title: str) -> str:
    """אקסל מגביל שם גיליון ל-31 תווים בלי : \\ / ? * [ ]."""
    clean = re.sub(r"[:\\/?*\[\]]", " ", title or "").strip()
    return clean[:31] or "גיליון1"


# תווים שבהם אקסל (או גיליון אחר) עלול לפרש טקסט כנוסחה (FIX32, החלטה 1027)
FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


def _as_text(cell) -> None:
    """טקסט שנראה כמו נוסחה נשמר כטקסט: תא מסוג s (openpyxl הופך כל = לנוסחה), ועם ' בתחילתו (quotePrefix),
    כך שגם עריכת התא באקסל לא תפעיל אותו. הערך עצמו לא משתנה, כדי שייבוא חוזר של התבנית יקרא אותו כמו שהוא."""
    if isinstance(cell.value, str) and cell.value.startswith(FORMULA_PREFIXES):
        cell.data_type = "s"
        cell.quotePrefix = True


DATE_FORMAT = "dd.mm.yyyy"


def _is_day(v: Any) -> bool:
    return isinstance(v, date) and not isinstance(v, datetime)


def _split_dates(headers: Sequence[str], rows: Sequence[Sequence[Any]]) -> tuple[list[str], list[list[Any]], set[int]]:
    """עמודה שיש בה תאריך (date) הופכת לשתיים: תאריך עברי (טקסט) ותאריך לועזי (תאריך אמיתי, למיון ולסינון).
    FIX80, החלטה 1520. מחזירה גם את מספרי העמודות הלועזיות (מ-1), לעיצוב התאריך."""
    date_cols = {i for i in range(len(headers)) if any(i < len(r) and _is_day(r[i]) for r in rows)}
    if not date_cols:
        return list(headers), [list(r) for r in rows], set()
    out_headers: list[str] = []
    greg_cols: set[int] = set()
    for i, h in enumerate(headers):
        if i in date_cols:
            out_headers += ["תאריך עברי", "תאריך לועזי"] if h == "תאריך" else [f"{h} (עברי)", f"{h} (לועזי)"]
            greg_cols.add(len(out_headers))
        else:
            out_headers.append(h)
    out_rows = []
    for r in rows:
        row: list[Any] = []
        for i, v in enumerate(r):
            if i in date_cols:
                row += [heb_date(v), v] if _is_day(v) else [v, v]
            else:
                row.append(v)
        out_rows.append(row)
    return out_headers, out_rows, greg_cols


def table_xlsx(headers: Sequence[str], rows: Sequence[Sequence[Any]], sheet_title: str = "גיליון1") -> bytes:
    headers, rows, greg_cols = _split_dates(headers, rows)
    wb = Workbook()
    ws = wb.active
    ws.title = _sheet_title(sheet_title)
    ws.sheet_view.rightToLeft = True
    ws.append(list(headers))
    for cell in ws[1]:
        cell.font = Font(bold=True)
    for r in rows:
        ws.append(list(r))
    for row in ws.iter_rows():
        for cell in row:
            _as_text(cell)
            if cell.column in greg_cols and cell.row > 1:
                cell.number_format = DATE_FORMAT
    ws.freeze_panes = "A2"
    for col in ws.columns:
        longest = max((len(str(c.value)) for c in col if c.value is not None), default=0)
        ws.column_dimensions[col[0].column_letter].width = min(max(longest + 2, MIN_WIDTH), MAX_WIDTH)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
