"""הפקת PDF בעברית מימין לשמאל (109 / TECH-20). שירות אחד שמשמש את ערכת ההשלמה, דוח החוסרים ודוח החובות.

הספרייה: reportlab, שכבר נמצאת במאגר (ראו DECISIONS.md, החלטה 59). WeasyPrint היא המלצה 💬 שעוד לא אושרה,
ולפי CLAUDE.md לא מחליפים ספרייה קיימת בהמלצה. הממשק כאן לא תלוי בספרייה, כך שאפשר להחליף אותה בלי לגעת בקוראות.

כיווניות: reportlab מצייר טקסט משמאל לימין, ולכן כל מחרוזת עוברת אלגוריתם bidi (python-bidi) עם כיוון בסיס RTL,
ומיושרת לימין. העמודות נפרשות מימין לשמאל: העמודה הראשונה ברשימה היא הימנית.
"""
import io
import os
from dataclasses import dataclass
from typing import Any, Sequence

from bidi.algorithm import get_display
from pypdf import PdfReader, PdfWriter
from reportlab.lib.pagesizes import A4
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas

FONT_PATH = os.path.join(os.path.dirname(os.path.dirname(__file__)), "assets", "DejaVuSans.ttf")
FONT_NAME = "Heb"
_registered = False

PAGE_W, PAGE_H = A4
MARGIN = 40
TITLE_SIZE = 16
TEXT_SIZE = 11
SMALL_SIZE = 8
ROW_H = 26


def _font() -> None:
    global _registered
    if not _registered:
        pdfmetrics.registerFont(TTFont(FONT_NAME, FONT_PATH))
        _registered = True


def rtl(text: Any) -> str:
    """מחרוזת בסדר לוגי ← סדר תצוגה לציור משמאל לימין, עם כיוון בסיס מימין לשמאל."""
    s = "" if text is None else str(text)
    return get_display(s, base_dir="R") if s else ""


def _fit(text: Any, width: float, size: int) -> str:
    """קיצור טקסט שלא נכנס בתא (עם "…"), כדי שלא יעלה על העמודה הסמוכה."""
    s = "" if text is None else str(text)
    if width <= 0 or pdfmetrics.stringWidth(s, FONT_NAME, size) <= width:
        return s
    while s and pdfmetrics.stringWidth(s + "…", FONT_NAME, size) > width:
        s = s[:-1]
    return s + "…"


@dataclass
class TableSection:
    """עמוד (או כמה עמודים) עם כותרת, כותרת משנה וטבלה. העמודה הראשונה היא הימנית."""
    title: str
    headers: Sequence[str]
    rows: Sequence[Sequence[Any]]
    subtitle: str = ""
    widths: Sequence[float] | None = None
    empty_text: str = "אין נתונים להצגה"
    subtitle_small: str = ""  # מצויר משמאל לכותרת המשנה בגופן קטן, למשל התאריך הלועזי (FIX80)
    org: str = ""  # שם הסמינר, בגופן קטן בראש כל עמוד (U16, החלטה 1671). ריק = בלי

    def column_widths(self) -> list[float]:
        usable = PAGE_W - 2 * MARGIN
        if not self.widths:
            n = max(len(self.headers), 1)
            return [usable / n] * n
        total = sum(self.widths)
        return [w * usable / total for w in self.widths]


def _draw_section(c: canvas.Canvas, sec: TableSection) -> None:
    widths = sec.column_widths()
    right = PAGE_W - MARGIN

    def heading(first: bool) -> float:
        y = PAGE_H - 60
        if sec.org:
            c.setFont(FONT_NAME, SMALL_SIZE)
            c.setFillGray(0.4)
            c.drawRightString(right, PAGE_H - 34, rtl(sec.org))
            c.setFillGray(0)
        if first:
            c.setFont(FONT_NAME, TITLE_SIZE)
            c.drawRightString(right, y, rtl(sec.title))
            y -= 22
            if sec.subtitle:
                c.setFont(FONT_NAME, TEXT_SIZE)
                c.drawRightString(right, y, rtl(sec.subtitle))
                if sec.subtitle_small:
                    width = pdfmetrics.stringWidth(rtl(sec.subtitle), FONT_NAME, TEXT_SIZE)
                    c.setFont(FONT_NAME, SMALL_SIZE)
                    c.setFillGray(0.4)
                    c.drawRightString(right - width - 6, y, rtl(sec.subtitle_small))
                    c.setFillGray(0)
                    c.setFont(FONT_NAME, TEXT_SIZE)
                y -= 8
            y -= 22
        c.setFont(FONT_NAME, TEXT_SIZE)
        if not sec.headers:
            return y
        x = right
        for text, w in zip(sec.headers, widths):
            c.drawRightString(x - 4, y, rtl(_fit(text, w - 8, TEXT_SIZE)))
            x -= w
        c.setLineWidth(1.5)
        c.line(MARGIN, y - 6, right, y - 6)
        c.setLineWidth(0.5)
        return y - 24

    y = heading(True)
    if not sec.rows and sec.empty_text:
        c.drawRightString(right, y, rtl(sec.empty_text))
    for r in sec.rows:
        if y < 60:
            c.showPage()
            y = heading(False)
        x = right
        for text, w in zip(r, widths):
            c.drawRightString(x - 4, y, rtl(_fit(text, w - 8, TEXT_SIZE)))
            x -= w
        c.line(MARGIN, y - 8, right, y - 8)
        y -= ROW_H
    c.showPage()


def table_pdf(sections: TableSection | Sequence[TableSection]) -> bytes:
    """מסמך PDF בגודל A4 מסעיף אחד או יותר. כל סעיף מתחיל בעמוד חדש."""
    if isinstance(sections, TableSection):
        sections = [sections]
    _font()
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    if not sections:
        c.showPage()
    for sec in sections:
        _draw_section(c, sec)
    c.save()
    return buf.getvalue()


def merge_pdfs(parts: Sequence[bytes], skip_invalid: bool = True) -> bytes:
    """איחוד כמה קובצי PDF לקובץ אחד, לפי הסדר. קובץ פגום מדולג (או זורק שגיאה, אם skip_invalid=False)."""
    writer = PdfWriter()
    for data in parts:
        try:
            pages = PdfReader(io.BytesIO(data)).pages
            for p in pages:
                writer.add_page(p)
        except Exception:
            if not skip_invalid:
                raise
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()
