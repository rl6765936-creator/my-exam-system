"""ROUTE_ROLES בלקוח (frontend/src/access.tsx) מול ההרשאות בשרת.

לכל מסך: הקריאה הראשית שהמסך עושה כשהוא נפתח. כל תפקיד שהלקוח מכניס למסך חייב לקבל 200,
כדי שלא תראה מסך ואז 403. כשהקריאה הראשית ייחודית למסך (exact), גם ההפך נבדק:
תפקיד שהלקוח לא מכניס מקבל 403 מהשרת.

הטבלה נקראת ישירות מ-access.tsx, כך שכל שינוי שם בלי שינוי בשרת (או להפך) מפיל את הבדיקה.
מסך חדש ב-ROUTE_ROLES חייב להיכנס ל-MAIN_CALL.
"""
import re
from pathlib import Path

import pytest

from app.models import ApprovalRequest, Event, MakeupSlot

ACCESS_TSX = Path(__file__).resolve().parents[2] / "frontend" / "src" / "access.tsx"

USERS = {
    "student": "talmida",
    "coordinator": "miriam",
    "secretary": "sara",
    "secretary_super": "rivka",
    "super_role": "leah",
}


def _client_roles(role_list: list[str]) -> set[str]:
    """secretary_super = רבקה: מזכירה שיש לה גם תפקיד-על."""
    out = set(role_list)
    if out & {"secretary", "super_role"}:
        out.add("secretary_super")
    return out


def parse_route_roles() -> dict[str, set[str]]:
    src = ACCESS_TSX.read_text(encoding="utf-8")
    consts = {name: re.findall(r"'(\w+)'", body)
              for name, body in re.findall(r"const (\w+): Role\[\] = \[([^\]]*)\]", src)}
    table = re.search(r"ROUTE_ROLES[^=]*=\s*\{(.*?)\n\}", src, re.S)
    assert table, "ROUTE_ROLES לא נמצאה ב-access.tsx"
    routes = {}
    for path, const in re.findall(r"'(/[^']*)':\s*(\w+)", table.group(1)):
        assert const in consts, f"קבוצת תפקידים לא מוכרת: {const}"
        routes[path] = _client_roles(consts[const])
    return routes


# מסך ← (הקריאה הראשית בפתיחה, האם היא ייחודית למסך)
MAIN_CALL: dict[str, tuple[str, bool]] = {
    "/me": ("/api/me/events", True),
    "/me/makeups": ("/api/me/duties", True),  # M3: הכרטיסים מ-/me/duties
    "/me/requests": ("/api/me/requests", True),
    "/me/results": ("/api/me/results", True),
    "/board": ("/api/calendar/central?start=2026-01-01&end=2026-01-31", True),  # E5: הלוח קורא ל-/calendar/central
    "/events/:id": ("/api/events/{event}", True),
    "/slots/:id": ("/api/makeup-sessions/{slot}", True),
    "/debts": ("/api/debts?status=open", True),
    "/reports/old-debts": ("/api/reports/old-debts", True),
    "/settings": ("/api/basedata", False),
    "/demo": ("/api/demo/outbox", True),
    "/events/new": ("/api/basedata", False),
    "/events/:id/edit": ("/api/events/{event}", False),
    "/home": ("/api/home/coordinator", True),
    "/coordinator/events": ("/api/events?scope=mine", False),
    "/coordinator/debts": ("/api/debts?status=open", False),
    "/coordinator/calls": ("/api/voice-calls", False),
    "/coordinator/eligibility": ("/api/makeup-requests/eligibility", True),  # M3
    "/coordinator/makeup-lookup": ("/api/makeup-requests/eligibility", True),  # M4: אותו תחום כמו התור
    "/coordinator/settings": ("/api/me/coordinator-settings", True),  # U2: ההגדרות שלי
    "/postpone": ("/api/postpone", False),
    "/secretary/today": ("/api/home/secretary", True),
    "/makeup-sessions": ("/api/makeup-sessions", True),
    "/secretary/queue": ("/api/imports/queue", True),
    "/secretary/imports": ("/api/imports", True),
    "/secretary/graduates": ("/api/graduates", True),
    "/secretary/calls": ("/api/voice-calls", False),
    "/secretary/calendar": ("/api/calendar", False),
    "/secretary/students": ("/api/students", False),
    "/secretary/student-passwords": ("/api/student-passwords/classes", True),  # U13 (#454)
    "/secretary/on-behalf": ("/api/makeup-requests/on-behalf", True),  # R2 (#241)
    "/quiz-records": ("/api/quiz-records", True),
    "/admin": ("/api/admin/users", True),
    "/admin/settings": ("/api/settings", False),  # FIX36: מזכירה מקבלת רשימה מסוננת (צינתוק סוף השנה)
    "/admin/staff-import": ("/api/admin/staff-import/template.xlsx", True),  # U14 (#455): ייבוא צוות
    "/import-clashes": ("/api/import-clashes", True),  # E8 (#157): התנגשויות מהלוח המיובא (F12)
    "/super/requests": ("/api/super/requests", True),  # R1 (#201)
    "/approvals": ("/api/approvals/mine", True),  # E4
    "/approvals/:id": ("/api/approvals/{approval}", True),
    "/messages": ("/api/class-messages", True),  # U10 (#449): ההודעות ששלחתי
    "/messages/:id": ("/api/class-messages/options", False),  # הודעה אחת צריכה הודעה קיימת: test_class_messages.py
    "/home-classes": ("/api/home-classes", True),  # U11 (#452): ניהול כיתות אם
}

ROUTES = parse_route_roles()


def test_every_route_has_a_main_call():
    assert set(ROUTES) == set(MAIN_CALL), set(ROUTES) ^ set(MAIN_CALL)


@pytest.fixture()
def ids(db):
    return {"event": db.query(Event.id).order_by(Event.id).first()[0],
            "slot": db.query(MakeupSlot.id).order_by(MakeupSlot.id).first()[0],
            "approval": db.query(ApprovalRequest.id).order_by(ApprovalRequest.id).first()[0]}  # מהדמו: מרים מאשרת


@pytest.mark.parametrize("route", sorted(MAIN_CALL))
@pytest.mark.parametrize("role", list(USERS))
def test_route_roles_match_server(client, as_, ids, route, role):
    path, exact = MAIN_CALL[route]
    r = client.get(path.format(**ids), headers=as_(USERS[role]))
    if role in ROUTES[route]:
        assert r.status_code == 200, f"{role} נכנסת ל-{route} בלקוח, אבל השרת מחזיר {r.status_code} על {path}"
    elif exact:
        assert r.status_code == 403, f"{role} חסומה ב-{route} בלקוח, אבל השרת מחזיר {r.status_code} על {path}"
