"""שיוך מזכירות למרכזות (U5, #412; החלטות 1560–1566).

למרכזת יכולות להיות מזכירה אחת או כמה, ומזכירה יכולה לשרת כמה מרכזות. יכולות להיות גם מרכזות בלי מזכירה:
אז המרכזת עושה את העבודה בעצמה.

- מזכירה רואה את כל המוסד, כמו היום. פעולה "בשם מרכזת" (אירוע, רשימות ותוצאות, אישור בשמה) מותרת לה רק
  על המרכזות ששויכו אליה – הבדיקה ב-`security.can_act_for` / `security.secretary_serves`.
- עבודות כלל-מוסדיות (תלמידות ושיוכים, בוגרות, ייבוא קבצים, לוח המוסד, מועדי השלמה, תור הייבוא) – כל המזכירות.
- מי משייכת: המרכזת עצמה ("ההגדרות שלי"), או תפקיד-על (ניהול משתמשות).

כאן רק הקריאה והכתיבה של השיוך. בלי commit: הקוראת עושה commit.
"""
from __future__ import annotations

from sqlalchemy.orm import Session

from ..models import Role, SecretaryCoordinator, User
from ..security import bad, served_coordinator_ids
from .history import record
from .notify import notify, users_with


def secretary_ids_of(db: Session, coordinator_id: int) -> list[int]:
    """המזכירות ששויכו למרכזת."""
    return sorted(sid for (sid,) in db.query(SecretaryCoordinator.secretary_id)
                  .filter(SecretaryCoordinator.coordinator_id == coordinator_id).all())


def coordinator_ids_of(db: Session, secretary: User) -> list[int]:
    """המרכזות ששויכו למזכירה."""
    return sorted(served_coordinator_ids(db, secretary))


def assignment_map(db: Session) -> tuple[dict[int, list[int]], dict[int, list[int]]]:
    """כל השיוכים בשאילתה אחת: (מרכזת ← מזכירות, מזכירה ← מרכזות). למסך ניהול המשתמשות."""
    by_coord: dict[int, list[int]] = {}
    by_sec: dict[int, list[int]] = {}
    for row in db.query(SecretaryCoordinator).order_by(SecretaryCoordinator.secretary_id,
                                                       SecretaryCoordinator.coordinator_id).all():
        by_coord.setdefault(row.coordinator_id, []).append(row.secretary_id)
        by_sec.setdefault(row.secretary_id, []).append(row.coordinator_id)
    return by_coord, by_sec


def secretary_options(db: Session, coordinator: User) -> list[User]:
    """מי אפשר לבחור: כל משתמשת פעילה עם תפקיד מזכירה, חוץ מהמרכזת עצמה."""
    return sorted((u for u in users_with(db, Role.secretary) if u.id != coordinator.id), key=lambda u: u.full_name)


def view(db: Session, coordinator: User) -> dict:
    """למסך: המזכירות שנבחרו, והאפשרויות."""
    return {"secretary_ids": secretary_ids_of(db, coordinator.id),
            "options": [{"id": u.id, "full_name": u.full_name} for u in secretary_options(db, coordinator)]}


def set_secretaries(db: Session, coordinator: User, secretary_ids: list[int], actor: User) -> bool:
    """קובעת את המזכירות של המרכזת (רשימה ריקה = בלי מזכירה). רושמת בהיסטוריה של המרכזת ומודיעה
    למזכירות שנוספו או הוסרו. מחזירה האם משהו השתנה. בלי commit."""
    if not coordinator.has(Role.coordinator):
        bad("אפשר לשייך מזכירות רק למרכזת")
    wanted = set(dict.fromkeys(secretary_ids))
    if coordinator.id in wanted:
        bad("מרכזת לא משויכת לעצמה כמזכירה")
    users = {u.id: u for u in db.query(User).filter(User.id.in_(wanted)).all()} if wanted else {}
    for sid in wanted:
        u = users.get(sid)
        if u is None or not u.active or not u.has(Role.secretary):
            bad("אפשר לבחור רק מזכירה פעילה")
    current = set(secretary_ids_of(db, coordinator.id))
    added, removed = wanted - current, current - wanted
    if not added and not removed:
        return False
    if removed:
        db.query(SecretaryCoordinator).filter(SecretaryCoordinator.coordinator_id == coordinator.id,
                                              SecretaryCoordinator.secretary_id.in_(removed)).delete(
            synchronize_session=False)
    for sid in sorted(added):
        db.add(SecretaryCoordinator(secretary_id=sid, coordinator_id=coordinator.id))
    db.flush()
    names = {u.id: u.full_name for u in db.query(User).filter(User.id.in_(current | wanted)).all()}
    record(db, "user", coordinator.id, "שיוך מזכירות", actor=actor,
           old={"secretaries": sorted(names[i] for i in current)},
           new={"secretaries": sorted(names[i] for i in wanted)})
    for sid in sorted(added):
        notify(db, db.get(User, sid), "secretary_assignment", f"שויכת כמזכירה של {coordinator.full_name}",
               body="מעכשיו אפשר לפעול בשמה: אירועים, רשימות ותוצאות, ואישור בשמה")
    for sid in sorted(removed):
        notify(db, db.get(User, sid), "secretary_assignment", f"השיוך שלך כמזכירה של {coordinator.full_name} הוסר")
    return True
