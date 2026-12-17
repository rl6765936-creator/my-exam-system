"""יוצרת מחדש את קובצי האקסל הקטנים לבדיקות הייבוא (משימה 010).

הרצה: cd backend && python tests/fixtures/make_fixtures.py
ת"ז 300000007 ו-300079191 הן שתי התלמידות הראשונות בנתוני הדמו (seed.py). 999999998 לא קיימת.
"""
import os

from openpyxl import Workbook

HERE = os.path.dirname(os.path.abspath(__file__))

FILES = {
    # 2 תקינות, 1 לא זוהתה, 2 כפולות (אחת מהן עם אפס מוביל), 1 בלי ת"ז, ושורה ריקה שמדלגים עליה
    "students_mixed.xlsx": [
        ["ת\"ז", "שם"],
        ["300000007", "תלמידה ראשונה"],
        [300079191, "תלמידה שנייה"],
        ["999999998", "לא קיימת"],
        ["300000007", "אותה תלמידה שוב"],
        ["0300079191", "אותה ת\"ז עם אפס מוביל"],
        [None, None],
        ["", "בלי ת\"ז"],
    ],
    "students_ok.xlsx": [
        ["ת\"ז", "שם"],
        ["300000007", "תלמידה ראשונה"],
        ["300079191", "תלמידה שנייה"],
    ],
    "students_missing_column.xlsx": [
        ["שם"],
        ["תלמידה ראשונה"],
    ],
}


def main():
    for name, rows in FILES.items():
        wb = Workbook()
        ws = wb.active
        for r in rows:
            ws.append(r)
        wb.save(os.path.join(HERE, name))


if __name__ == "__main__":
    main()
