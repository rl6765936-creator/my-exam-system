"""תאריך עברי באותיות בכל המערכת, ולידו הלועזי (FIX80, #370, החלטה 1520).

ההמרה נבדקת מול תאריכים ידועים: ראש השנה, שנה מעוברת עם אדר א׳ ואדר ב׳,
חשוון וכסלו חסרים ומלאים, ומעבר בין שנים.
"""
from datetime import date, datetime

import pytest

from app.services.excel import table_xlsx
from app.services.util import (
    fmt_date, fmt_date_heb, fmt_datetime, gematria, greg_date, heb_date, hebrew_ymd,
)


@pytest.mark.parametrize("d, expected", [
    (date(2026, 9, 12), "א׳ תשרי תשפ״ז"),     # ראש השנה תשפ"ז
    (date(2025, 9, 23), "א׳ תשרי תשפ״ו"),     # ראש השנה תשפ"ו
    (date(2025, 9, 22), "כ״ט אלול תשפ״ה"),    # ערב ראש השנה: מעבר בין שנים
    (date(2026, 12, 20), "י׳ טבת תשפ״ז"),
    (date(2000, 1, 1), "כ״ג טבת תש״ס"),
    (date(2026, 3, 3), "י״ד אדר תשפ״ו"),       # שנה פשוטה: "אדר" בלי א׳/ב׳
    # שנה מעוברת (תשפ"ז): אדר א׳ ואדר ב׳
    (date(2027, 3, 8), "כ״ט אדר א׳ תשפ״ז"),
    (date(2027, 3, 9), "ל׳ אדר א׳ תשפ״ז"),
    (date(2027, 4, 7), "כ״ט אדר ב׳ תשפ״ז"),
    (date(2024, 3, 11), "א׳ אדר ב׳ תשפ״ד"),
    (date(2024, 4, 9), "א׳ ניסן תשפ״ד"),
    # תשפ"ז שלמה: חשוון וכסלו מלאים (ל׳)
    (date(2026, 11, 10), "ל׳ חשוון תשפ״ז"),
    (date(2026, 11, 11), "א׳ כסלו תשפ״ז"),
    (date(2026, 12, 10), "ל׳ כסלו תשפ״ז"),
    # תשפ"ד חסרה: חשוון וכסלו חסרים (כ״ט ואז א׳ בחודש הבא)
    (date(2023, 11, 14), "א׳ כסלו תשפ״ד"),
    (date(2023, 12, 12), "כ״ט כסלו תשפ״ד"),
    (date(2023, 12, 13), "א׳ טבת תשפ״ד"),
    (date(2027, 2, 7), "ל׳ שבט תשפ״ז"),
])
def test_known_dates(d, expected):
    assert heb_date(d) == expected


def test_without_year():
    assert heb_date(date(2026, 12, 20), with_year=False) == "י׳ טבת"


def test_hebrew_ymd_round_numbers():
    # תשפ"ז מעוברת: 13 חודשים, אדר א׳ הוא החודש השישי מתשרי
    assert hebrew_ymd(date(2026, 9, 12)) == (5787, "תשרי", 1)
    assert hebrew_ymd(date(2027, 3, 9)) == (5787, "אדר א׳", 30)


def test_every_day_advances_by_one():
    """יום אחרי יום, על פני כמה שנים: היום בחודש עולה ב-1, או מתחיל מחדש ב-א׳ אחרי כ״ט או ל׳."""
    prev = hebrew_ymd(date(2020, 1, 1))
    d = date(2020, 1, 2)
    while d.year < 2031:
        cur = hebrew_ymd(d)
        if cur[2] != prev[2] + 1:
            assert cur[2] == 1 and prev[2] in (29, 30), (d, prev, cur)
            assert cur[1] != prev[1]
            if cur[1] == "תשרי":
                assert cur[0] == prev[0] + 1
        d = date.fromordinal(d.toordinal() + 1)
        prev = cur


@pytest.mark.parametrize("n, expected", [
    (1, "א׳"), (10, "י׳"), (11, "י״א"), (15, "ט״ו"), (16, "ט״ז"), (20, "כ׳"), (29, "כ״ט"), (30, "ל׳"),
    (787, "תשפ״ז"), (760, "תש״ס"), (5787, "תשפ״ז"), (800, "ת״ת"), (715, "תשט״ו"),
])
def test_gematria(n, expected):
    assert gematria(n) == expected


def test_text_formats():
    d = date(2026, 12, 20)
    assert greg_date(d) == "20.12.26"
    # בטקסט מהשרת: עברי, ואחריו הלועזי בסוגריים
    assert fmt_date(d) == "יום ראשון, י׳ טבת תשפ״ז (20.12.26)"
    # בשיחה הקולית: עברי בלבד
    assert fmt_date_heb(d) == "יום ראשון, י׳ טבת תשפ״ז"
    assert fmt_datetime(datetime(2026, 12, 20, 14, 5)) == "י׳ טבת תשפ״ז 14:05 (20.12.26)"
    assert fmt_date(None) == "" and fmt_date_heb(None) == "" and fmt_datetime(None) == ""


def test_excel_date_column_split_in_two():
    """ייצוא לאקסל: עמודת תאריך הופכת לשתיים, עברי ולועזי. הלועזי נשאר תאריך אמיתי (למיון ולסינון)."""
    import io

    from openpyxl import load_workbook
    data = table_xlsx(["שם", "תאריך", "נוצרה"], [["רחל", date(2026, 12, 20), date(2026, 9, 12)], ["לאה", None, None]])
    ws = load_workbook(io.BytesIO(data)).active
    assert [c.value for c in ws[1]] == ["שם", "תאריך עברי", "תאריך לועזי", "נוצרה (עברי)", "נוצרה (לועזי)"]
    row = [c.value for c in ws[2]]
    assert row[0] == "רחל" and row[1] == "י׳ טבת תשפ״ז" and row[3] == "א׳ תשרי תשפ״ז"
    assert isinstance(row[2], datetime) and row[2].date() == date(2026, 12, 20)
    assert ws.cell(2, 3).number_format == "dd.mm.yyyy"
    assert [c.value for c in ws[3]][1:3] == [None, None]


def test_excel_without_dates_unchanged():
    import io

    from openpyxl import load_workbook
    data = table_xlsx(["שם", "ת\"ז"], [["רחל", "123"]])
    ws = load_workbook(io.BytesIO(data)).active
    assert [c.value for c in ws[1]] == ["שם", "ת\"ז"]


def test_voice_call_text_hebrew_only():
    """בשיחה הקולית (צינתוק) מוקרא רק התאריך העברי, בלי לועזי."""
    from datetime import time
    from types import SimpleNamespace as NS

    from app.services import voice_calls
    slot = NS(date=date(2026, 12, 20), time=time(9, 0))
    item = NS(cancelled=False, request=NS(debt=NS(event=NS(title="מתמטיקה")), slot=slot))
    text = voice_calls.call_text(NS(kind=None, items=[item]))
    assert "מתמטיקה ב-יום ראשון, י׳ טבת תשפ״ז בשעה 09:00" in text
    assert "20.12" not in text and "(" not in text


def test_kit_subtitle_hebrew_with_small_gregorian(monkeypatch):
    """ערכת ההדפסה: העברי בכותרת המשנה, והלועזי בנפרד (מצויר בגופן קטן)."""
    from datetime import time
    from types import SimpleNamespace as NS

    from app.services import kit
    seen = []
    monkeypatch.setattr(kit, "table_pdf", lambda sections: seen.extend(sections) or b"%PDF")
    monkeypatch.setattr(kit, "merge_pdfs", lambda parts: parts[0])
    kit.build_kit(NS(date=date(2026, 12, 20), time=time(9, 0)), [], {})
    assert seen[0].subtitle == "מועד השלמה יום ראשון, י׳ טבת תשפ״ז בשעה 09:00"
    assert seen[0].subtitle_small == "20.12.26"


def test_pdf_draws_small_gregorian():
    from app.services.pdf import TableSection, table_pdf
    data = table_pdf([TableSection("כותרת", ["א"], [["1"]], "מועד השלמה", subtitle_small="20.12.26")])
    assert data.startswith(b"%PDF")


@pytest.mark.parametrize("d", [date(2026, 12, 20), date(2027, 3, 8), date(2027, 4, 7), date(2026, 3, 3)])
def test_student_updates_recognizes_new_format(d):
    """איחוד הודעות לתלמידה מזהה את התאריך בטקסט ומסיר אותו בשינוי מועד, גם באדר א׳ ובאדר ב׳."""
    from app.services.student_updates import _WHEN
    assert _WHEN.fullmatch(f"{fmt_date(d)} בשעה 09:00")
    assert _WHEN.fullmatch(fmt_date(d))
    # הודעה שנשמרה לפני FIX80 ועוד לא נקראה
    assert _WHEN.fullmatch(f"יום שני, {d.day}.{d.month}.{d.year} בשעה 09:00")
