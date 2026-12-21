"""ערכת PDF למועד השלמה (037): רשימת חתימות, הטפסים, ורשימת נבחנות לכל מורה. עברית RTL.
ההפקה עצמה דרך השירות המשותף services/pdf (109).

הדפסה ליום ההשלמה (U8, #447): רשימת נוכחות לכל כיתה, שלט לדלת לכל כיתה ודף מדבקות שמות, בקובץ אחד.
באפיון אין חדרים למועד השלמה (עסקי §7.1.1: "אין הגבלת מקומות ואין חדרים"), ולכן הקבוצה היא כיתת האם של
התלמידה (החלטה 1647)."""
import io

from pypdf import PdfReader

from . import institution
from .files import read_file
from .pdf import SignPage, TableSection, labels_pdf, merge_pdfs, signs_pdf, table_pdf
from .util import fmt_date_heb, fmt_time, greg_date, heb_date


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


# ---------------- הדפסה ליום ההשלמה (U8, #447) ----------------

DAY_PRINT_PARTS = ("attendance", "signs", "labels")
NO_CLASS = "ללא כיתה"
PRESENCE_BOX = "☐ נכחה  ☐ לא נכחה"


def class_of(mr) -> str:
    hc = mr.debt.student.home_class
    return hc.name if hc is not None else NO_CLASS


def exam_label(mr) -> str:
    """שם המבחן, ולפניו המקצוע כשהוא לא כבר חלק מהשם."""
    title, subject = mr.debt.event.title or "", _subject(mr)
    return f"{subject} – {title}" if subject and subject not in title else title


def by_class(examinees) -> list[tuple[str, list]]:
    """הנבחנות לפי כיתה: הכיתות לפי השם ו"ללא כיתה" בסוף; בכל כיתה לפי שם המשפחה והפרטי."""
    groups: dict[str, list] = {}
    for mr in examinees:
        groups.setdefault(class_of(mr), []).append(mr)
    for mrs in groups.values():
        mrs.sort(key=lambda m: (m.debt.student.last_name, m.debt.student.first_name))
    return sorted(groups.items(), key=lambda kv: (kv[0] == NO_CLASS, kv[0]))


def attendance_sections(slot, examinees, org: str) -> list[TableSection]:
    """רשימת נוכחות לכל כיתה: שם, ת"ז, המבחן, משבצת לחתימה ומשבצת נכחה / לא נכחה."""
    sub = f"מועד השלמה {fmt_date_heb(slot.date)} בשעה {fmt_time(slot.time)}"
    out = []
    for name, mrs in by_class(examinees):
        rows = [[i + 1, mr.debt.student.full_name, mr.debt.student.national_id, exam_label(mr), "", PRESENCE_BOX]
                for i, mr in enumerate(mrs)]
        out.append(TableSection(f"רשימת נוכחות – {name}", ["#", "שם", "ת\"ז", "מבחן", "חתימה", "נכחה / לא נכחה"],
                                rows, sub, [22, 95, 78, 122, 68, 130], subtitle_small=greg_date(slot.date),
                                org=org))
    if not out:
        out.append(TableSection("רשימת נוכחות", [], [], sub, empty_text="אין נבחנות משובצות במועד הזה",
                                subtitle_small=greg_date(slot.date), org=org))
    return out


def door_signs(slot, examinees, org: str) -> list[SignPage]:
    """שלט לדלת לכל כיתה: שם הכיתה, המבחנים שנבחנים בה והשעה, עם התאריך העברי והלועזי."""
    when = f"בשעה {fmt_time(slot.time)}"
    day = f"{fmt_date_heb(slot.date)} · {greg_date(slot.date)}"
    signs = []
    for name, mrs in by_class(examinees):
        exams = sorted({exam_label(m) for m in mrs})
        signs.append(SignPage(f"מבחני השלמה – {name}", exams, when, header=org, footer_small=day))
    return signs


def label_lines(mr) -> list[str]:
    return [mr.debt.student.full_name, f"ת\"ז {mr.debt.student.national_id}", exam_label(mr), class_of(mr)]


def build_day_print(slot, examinees, parts=DAY_PRINT_PARTS, org: str = "") -> bytes:
    """קובץ PDF אחד עם החלקים שנבחרו, בסדר הקבוע: נוכחות, שלטים, מדבקות. מדבקה לכל נבחנת, לפי הכיתות."""
    docs = []
    if "attendance" in parts:
        docs.append(table_pdf(attendance_sections(slot, examinees, org)))
    if "signs" in parts and examinees:
        docs.append(signs_pdf(door_signs(slot, examinees, org)))
    if "labels" in parts and examinees:
        docs.append(labels_pdf([label_lines(m) for _, mrs in by_class(examinees) for m in mrs]))
    if not docs:  # שלטים או מדבקות בלי נבחנות: עמוד שאומר זאת, ולא קובץ ריק
        docs.append(table_pdf(TableSection(f"מועד השלמה {heb_date(slot.date)}", [], [],
                                           empty_text="אין נבחנות משובצות במועד הזה", org=org)))
    return merge_pdfs(docs, skip_invalid=False)
