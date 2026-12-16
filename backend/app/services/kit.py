"""ערכת PDF למועד השלמה (037): רשימת חתימות, הטפסים, ורשימת נבחנות לכל מורה. עברית RTL."""
import io
import os

from bidi.algorithm import get_display
from pypdf import PdfReader, PdfWriter
from reportlab.lib.pagesizes import A4
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas

from .files import read_file
from .util import fmt_date, fmt_time

FONT = os.path.join(os.path.dirname(os.path.dirname(__file__)), "assets", "DejaVuSans.ttf")
_registered = False


def _font():
    global _registered
    if not _registered:
        pdfmetrics.registerFont(TTFont("Heb", FONT))
        _registered = True


def h(text: str) -> str:
    return get_display(text or "")


def _table_page(c: canvas.Canvas, title: str, subtitle: str, headers: list[str], rows: list[list[str]], widths: list[int]):
    W, H = A4
    y = H - 60
    c.setFont("Heb", 16)
    c.drawRightString(W - 40, y, h(title))
    y -= 22
    c.setFont("Heb", 11)
    c.drawRightString(W - 40, y, h(subtitle))
    y -= 30

    def header(y):
        x = W - 40
        c.setFont("Heb", 11)
        for text, w in zip(headers, widths):
            c.drawRightString(x - 4, y, h(text))
            x -= w
        c.line(40, y - 6, W - 40, y - 6)
        return y - 24

    y = header(y)
    c.setFont("Heb", 11)
    for r in rows:
        if y < 60:
            c.showPage()
            c.setFont("Heb", 11)
            y = header(H - 60)
        x = W - 40
        for text, w in zip(r, widths):
            c.drawRightString(x - 4, y, h(str(text)))
            x -= w
        c.line(40, y - 8, W - 40, y - 8)
        y -= 26
    c.showPage()


def build_kit(slot, examinees, forms: dict) -> bytes:
    """examinees: list of MakeupRequest (שובצו). forms: event_id -> MakeupForm."""
    _font()
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    sub = f"מועד השלמה {fmt_date(slot.date)} בשעה {fmt_time(slot.time)}"
    rows = [[i + 1, mr.debt.student.full_name, mr.debt.student.national_id, mr.debt.event.title, ""]
            for i, mr in enumerate(sorted(examinees, key=lambda m: m.debt.student.last_name))]
    _table_page(c, "רשימת חתימות", sub, ["#", "שם", "ת\"ז", "מבחן", "חתימה"], rows, [30, 150, 100, 150, 85])
    by_teacher: dict[str, list] = {}
    for mr in examinees:
        by_teacher.setdefault(mr.debt.teacher_name or mr.debt.event.teacher_name or "ללא מורה", []).append(mr)
    for teacher, mrs in sorted(by_teacher.items()):
        rows = [[mr.debt.student.full_name, mr.debt.student.national_id, mr.debt.event.title] for mr in mrs]
        _table_page(c, f"רשימת נבחנות – {teacher}", sub, ["שם", "ת\"ז", "מבחן"], rows, [180, 120, 215])
    if not forms:
        c.setFont("Heb", 14)
        c.drawRightString(A4[0] - 40, A4[1] - 60, h("לא הועלו טפסים למבחנים במועד הזה"))
        c.showPage()
    c.save()
    writer = PdfWriter()
    for p in PdfReader(io.BytesIO(buf.getvalue())).pages:
        writer.add_page(p)
    # הטפסים של כל המבחנים (קבצי PDF מצורפים כמות שהם)
    for eid, form in forms.items():
        if form.file.mime == "application/pdf" or form.file.name.lower().endswith(".pdf"):
            try:
                for p in PdfReader(io.BytesIO(read_file(form.file))).pages:
                    writer.add_page(p)
            except Exception:
                pass
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()
