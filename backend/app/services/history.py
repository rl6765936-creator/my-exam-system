"""היסטוריית שינויים משותפת (משימה 006).

שימוש: record(db, "event", event.id, "יצירה", actor=user, typed_by=secretary, old={...}, new={...}, reason=..., approver=...)
"""
from sqlalchemy.orm import Session

from ..models import History, User


def _jsonable(v):
    if v is None:
        return None
    if isinstance(v, dict):
        return {k: _jsonable(x) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [_jsonable(x) for x in v]
    if hasattr(v, "isoformat"):
        return v.isoformat()
    if hasattr(v, "value"):
        return v.value
    return v


def record(db: Session, entity_type: str, entity_id: int, action: str, *, actor: User | None = None,
           typed_by: User | None = None, old=None, new=None, reason: str | None = None,
           approver: User | None = None) -> History:
    h = History(
        entity_type=entity_type, entity_id=entity_id, action=action,
        actor_id=actor.id if actor else None,
        typed_by_id=(typed_by or actor).id if (typed_by or actor) else None,
        approver_id=approver.id if approver else None,
        old_value=_jsonable(old), new_value=_jsonable(new), reason=reason,
    )
    db.add(h)
    return h
