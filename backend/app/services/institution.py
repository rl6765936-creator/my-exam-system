"""פרטי המוסד: שם הסמינר וטלפון המזכירות (U16, #457, החלטה 1670).

המקור היחיד לשני הערכים. הם נשמרים בטבלת settings (`institution.name`, `institution.secretary_phone`)
ובעלת תפקיד-על משנה אותם במסך "הגדרות מערכת". הגדרה ריקה:
- טלפון המזכירות ← הערך מהגדרות השרת (`SECRETARY_PHONE` ב-config), כמו לפני המשימה.
- שם הסמינר ← ריק: המסכים מציגים את שם המערכת בלבד, וההודעות בלי שם מוסד, כמו לפני המשימה.
"""
from __future__ import annotations

from sqlalchemy.orm import Session

from ..config import settings
from . import app_settings


def name(db: Session | None = None) -> str:
    """שם הסמינר, או "" כשלא הוגדר."""
    return str(app_settings.get(app_settings.INSTITUTION_NAME_KEY, db) or "").strip()


def secretary_phone(db: Session | None = None) -> str:
    """טלפון המזכירות מההגדרות, ואם ריק – מהגדרות השרת."""
    value = str(app_settings.get(app_settings.SECRETARY_PHONE_KEY, db) or "").strip()
    return value or settings.secretary_phone


def signature(db: Session | None = None) -> str:
    """החתימה בתחתית מייל ושם השולחת: שם המערכת, ועם שם הסמינר כשהוגדר."""
    n = name(db)
    return f"{settings.email_from_name} · {n}" if n else settings.email_from_name


def public_info(db: Session | None = None) -> dict[str, str]:
    """מה שמוצג גם בלי התחברות (מסך הכניסה): רק השם. הטלפון רק למחוברות (/me)."""
    return {"name": name(db)}
