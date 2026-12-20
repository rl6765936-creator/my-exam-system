"""ערכת PDF למועד השלמה (037): רשימת חתימות, הטפסים, ורשימת נבחנות לכל מורה. עברית RTL.
ההפקה עצמה דרך השירות המשותף services/pdf (109)."""
from .files import read_file
from .pdf import TableSection, merge_pdfs, table_pdf
from .util import fmt_date_heb, fmt_time, greg_date


def build_kit(slot, examinees, forms: dict) -> bytes:
    """examinees: list of MakeupRequest (שובצו). forms: event_id -> MakeupForm."""
    # עברי, ולידו הלועזי בגופן קטן (FIX80)
    sub = f"מועד השלמה {fmt_date_heb(slot.date)} בשעה {fmt_time(slot.time)}"
    small = greg_date(slot.date)
    rows = [[i + 1, mr.debt.student.full_name, mr.debt.student.national_id, mr.debt.event.title, ""]
            for i, mr in enumerate(sorted(examinees, key=lambda m: m.debt.student.last_name))]
    sections = [TableSection("רשימת חתימות", ["#", "שם", "ת\"ז", "מבחן", "חתימה"], rows, sub, [30, 150, 100, 150, 85], subtitle_small=small)]
    by_teacher: dict[str, list] = {}
    for mr in examinees:
        by_teacher.setdefault(mr.debt.teacher_name or mr.debt.event.teacher_name or "ללא מורה", []).append(mr)
    for teacher, mrs in sorted(by_teacher.items()):
        rows = [[mr.debt.student.full_name, mr.debt.student.national_id, mr.debt.event.title] for mr in mrs]
        sections.append(TableSection(f"רשימת נבחנות – {teacher}", ["שם", "ת\"ז", "מבחן"], rows, sub, [180, 120, 215],
                                     subtitle_small=small))
    if not forms:
        sections.append(TableSection("לא הועלו טפסים למבחנים במועד הזה", [], [], empty_text=""))
    parts = [table_pdf(sections)]
    # הטפסים של כל המבחנים (קבצי PDF מצורפים כמות שהם; קובץ פגום מדולג)
    for form in forms.values():
        if form.file.mime == "application/pdf" or form.file.name.lower().endswith(".pdf"):
            try:
                parts.append(read_file(form.file))
            except OSError:
                pass
    return merge_pdfs(parts)
