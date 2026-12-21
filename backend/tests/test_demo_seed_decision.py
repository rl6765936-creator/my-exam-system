"""החלטת טעינת נתוני הדמו (scripts/demo_seed.py): הפעלה מחדש לעולם לא מאפסת נתונים."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
from demo_seed import decide  # noqa: E402


def test_empty_db_seeds_without_reset():
    assert decide(False, None, None, 0) == "seed"


def test_marker_means_skip_even_with_data():
    assert decide(True, "", None, 500) == "skip"
    assert decide(True, "a", "a", 500) == "skip"


def test_interrupted_seed_resets():
    assert decide(False, None, None, 12) == "reset"


def test_changed_token_resets_only_when_set():
    assert decide(True, "a", "b", 500) == "reset"
    assert decide(True, "a", None, 500) == "skip"
