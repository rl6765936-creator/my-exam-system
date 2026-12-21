"""QA407 (#407): הודעות עם ספירה בעברית תקנית: אחד בלשון יחיד, אחרת מספר ורבים."""
from app.services import catalog


def test_block_reason_singular_and_plural():
    assert "מבחן עתידי אחד" in catalog._block_reason(1, 0, "המקצוע")
    assert "3 מבחנים עתידיים" in catalog._block_reason(3, 0, "המקצוע")
    assert "חוב השלמה פתוח אחד" in catalog._block_reason(0, 1, "המקצוע")
    assert "2 חובות השלמה פתוחים" in catalog._block_reason(0, 2, "המקצוע")
    assert "1 " not in catalog._block_reason(1, 1, "המקצוע")
