"""ערכת PDF למועד השלמה (037): רשימת חתימות, הטפסים, ורשימת נבחנות לכל מורה. עברית RTL.
ההפקה עצמה דרך השירות המשותף services/pdf (109)."""
import io

from pypdf import PdfReader

from . import institution
from .files import read_file
from .pdf import TableSection, merge_pdfs, table_pdf
from .util import fmt_date_heb, fmt_time, greg_date


NO_TEACHER = "ללא מורה"


def _teacher(mr) -> str:
    return mr.debt.teacher_name or mr.debt.event.teacher_name or NO_TEACHER


def _subject(mr) -> str:
    return mr.debt.subject.name if mr.debt.subject else ""


def signature_rows(examinees) -> list[list]:
    """רשימת החתימות: כל נבחנת, באיזה מקצוע ושל איזו מורה, כדי שהמזכירה תכין לכל אחת את המבחן שלה
    (הערת המרכזות 20.12; FIX54, החלטה 1240)."""
    return [[i + 1, mr.debt.student.full_name, mr.debt.student.national_id, _subject(mr), mr.debt.event.title,
             _teacher(mr), ""]
            for i, mr in enumerate(sorted(examinees, key=lambda m: m.debt.student.last_name))]


def build_kit(slot, examinees, forms: dict) -> bytes:
    """examinees: list of MakeupRequest (שובצו). forms: event_id -> MakeupForm."""
    # עברי, ולידו הלועזי בגופן קטן (FIX80)
    sub = f"מועד השלמה {fmt_date_heb(slot.date)} בשעה {fmt_time(slot.time)}"
    small = greg_date(slot.date)
    sections = [TableSection("רשימת חתימות", ["#", "שם", "ת\"ז", "מקצוע", "מבחן", "מורה", "חתימה"],
                             signature_rows(examinees), sub, [22, 95, 70, 75, 105, 80, 68], subtitle_small=small)]
    by_teacher: dict[str, list] = {}
    for mr in examinees:
        by_teacher.setdefault(_teacher(mr), []).append(mr)
    for teacher, mrs in sorted(by_teacher.items()):
        rows = [[mr.debt.student.full_name, mr.debt.student.national_id, _subject(mr), mr.debt.event.title]
                for mr in mrs]
        sections.append(TableSection(f"רשימת נבחנות – {teacher}", ["שם", "ת\"ז", "מקצוע", "מבחן"], rows, sub,
                                     [150, 100, 110, 155], subtitle_small=small))
    if not forms:
        sections.append(TableSection("לא הועלו טפסים למבחנים במועד הזה", [], [], empty_text=""))
    # הטפסים של כל המבחנים: קבצי PDF מצורפים כמות שהם. טופס שאי אפשר לצרף (Word, קובץ שלא נמצא באחסון או PDF
    # פגום) לא נעלם בשקט: הוא מופיע בעמוד "טפסים שלא צורפו" עם הסיבה (FIX61, החלטה 1313)
    titles = {mr.debt.event_id: mr.debt.event.title for mr in examinees}
    attached, missing = [], []
    for eid, form in forms.items():
        data, reason = _form_pdf(form.file)
        if data is not None:
            attached.append(data)
        else:
            title = titles.get(eid) or getattr(getattr(form, "event", None), "title", None) or ""
            missing.append([title, form.file.name, reason])
    if missing:
        sections.append(TableSection("טפסים שלא צורפו לערכה", ["מבחן", "קובץ", "סיבה"], missing,
                                     "יש להדפיס את הטפסים האלה בנפרד", [170, 170, 175]))
    org = institution.name()  # U16: שם הסמינר בראש כל עמוד בערכה
    for s in sections:
        s.org = org
    return merge_pdfs([table_pdf(sections), *attached])


def _form_pdf(f) -> tuple[bytes | None, str]:
    """התוכן של טופס שאפשר לצרף לערכה, או (None, הסיבה שאי אפשר)."""
    if not (f.mime == "application/pdf" or f.name.lower().endswith(".pdf")):
        return None, "טופס Word – יש להדפיס בנפרד"
    try:
        data = read_file(f)
    except OSError:
        return None, "הקובץ לא נמצא באחסון – יש להעלות אותו מחדש"
    try:
        if not PdfReader(io.BytesIO(data)).pages:
            return None, "קובץ ה-PDF ריק"
    except Exception:
        return None, "קובץ ה-PDF פגום – יש להעלות אותו מחדש"
    return data, ""
