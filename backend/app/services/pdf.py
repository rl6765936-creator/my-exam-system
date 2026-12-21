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
    header: str = ""  # שורה קטנה מעל הכותרת, למשל שם המוסד מההגדרות (U8, #447)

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
        if first and sec.header:
            c.setFont(FONT_NAME, SMALL_SIZE + 1)
            c.setFillGray(0.4)
            c.drawRightString(right, PAGE_H - 36, rtl(sec.header))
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


@dataclass
class SignPage:
    """שלט לדלת: דף A4 אחד באותיות גדולות (U8, #447). השורות ב-lines מצוירות זו מתחת לזו, במרכז הדף."""
    title: str
    lines: Sequence[str]
    footer: str = ""
    header: str = ""
    footer_small: str = ""


SIGN_TITLE_SIZE = 54
SIGN_LINE_SIZE = 22
SIGN_FOOTER_SIZE = 30
SIGN_MAX_LINES = 14


def _draw_sign(c: canvas.Canvas, sign: SignPage) -> None:
    width = PAGE_W - 2 * MARGIN
    mid = PAGE_W / 2
    if sign.header:
        c.setFont(FONT_NAME, TEXT_SIZE + 3)
        c.setFillGray(0.35)
        c.drawCentredString(mid, PAGE_H - 70, rtl(_fit(sign.header, width, TEXT_SIZE + 3)))
        c.setFillGray(0)
    # מסגרת דיו עבה סביב הדף, כמו בשאר המערכת
    c.setLineWidth(4)
    c.rect(MARGIN / 2, MARGIN / 2, PAGE_W - MARGIN, PAGE_H - MARGIN)
    c.setLineWidth(0.5)
    size = SIGN_TITLE_SIZE
    while size > 24 and pdfmetrics.stringWidth(sign.title, FONT_NAME, size) > width:
        size -= 2
    c.setFont(FONT_NAME, size)
    y = PAGE_H - 180
    c.drawCentredString(mid, y, rtl(_fit(sign.title, width, size)))
    y -= 40
    c.setLineWidth(2)
    c.line(MARGIN * 2, y, PAGE_W - MARGIN * 2, y)
    c.setLineWidth(0.5)
    y -= 50
    lines = list(sign.lines)
    if len(lines) > SIGN_MAX_LINES:  # שלט עמוס לא נקרא מהמסדרון: השאר בשורה אחת "ועוד"
        rest = len(lines) - SIGN_MAX_LINES + 1
        lines = lines[:SIGN_MAX_LINES - 1] + [f"ועוד {rest} מבחנים"]
    c.setFont(FONT_NAME, SIGN_LINE_SIZE)
    for line in lines:
        c.drawCentredString(mid, y, rtl(_fit(line, width, SIGN_LINE_SIZE)))
        y -= SIGN_LINE_SIZE + 12
    if sign.footer:
        c.setFont(FONT_NAME, SIGN_FOOTER_SIZE)
        c.drawCentredString(mid, 130, rtl(_fit(sign.footer, width, SIGN_FOOTER_SIZE)))
    if sign.footer_small:
        c.setFont(FONT_NAME, TEXT_SIZE + 3)
        c.setFillGray(0.35)
        c.drawCentredString(mid, 100, rtl(sign.footer_small))
        c.setFillGray(0)
    c.showPage()


def signs_pdf(signs: Sequence[SignPage]) -> bytes:
    """שלט לכל חדר, דף לכל שלט."""
    _font()
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    for sign in signs:
        _draw_sign(c, sign)
    if not signs:
        c.showPage()
    c.save()
    return buf.getvalue()


# דף מדבקות נפוץ: 3 עמודות על 8 שורות ב-A4, מדבקה 70×37 מ"מ (U8, #447)
MM = 72 / 25.4
LABEL_COLS, LABEL_ROWS = 3, 8
LABEL_W, LABEL_H = PAGE_W / LABEL_COLS, 37 * MM
LABEL_TOP = (PAGE_H - LABEL_ROWS * LABEL_H) / 2
LABEL_PAD = 10
LABEL_SIZES = (12, 10, 9, 9)  # גודל הגופן של כל שורה במדבקה: הראשונה (השם) הגדולה


def labels_pdf(labels: Sequence[Sequence[str]]) -> bytes:
    """דפי מדבקות: כל מדבקה היא רשימת שורות. המדבקה הראשונה בפינה הימנית העליונה, ומשם מימין לשמאל.
    בלי מסגרות, כי המדבקות כבר חתוכות בדף."""
    _font()
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    per_page = LABEL_COLS * LABEL_ROWS
    for i, label in enumerate(labels):
        if i and i % per_page == 0:
            c.showPage()
        pos = i % per_page
        row, col = divmod(pos, LABEL_COLS)
        right = PAGE_W - col * LABEL_W - LABEL_PAD
        top = PAGE_H - LABEL_TOP - row * LABEL_H
        y = top - LABEL_PAD - LABEL_SIZES[0]
        for j, line in enumerate(label[:len(LABEL_SIZES)]):
            size = LABEL_SIZES[j]
            c.setFont(FONT_NAME, size)
            c.drawRightString(right, y, rtl(_fit(line, LABEL_W - 2 * LABEL_PAD, size)))
            y -= size + 4
    c.showPage()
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
