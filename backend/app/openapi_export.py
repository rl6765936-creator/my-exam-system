"""ייצוא ה-OpenAPI של השרת לקובץ, בלי להריץ את השרת ובלי מסד נתונים.

    python -m app.openapi_export ../frontend/openapi.json

הלקוח מייצר ממנו טיפוסים: `cd frontend && npm run gen:api` (אפיון טכנולוגי §10.1).
"""
import json
import os
import sys
from typing import Any

os.environ.setdefault("ENABLE_SCHEDULER", "0")


def openapi_text() -> str:
    from .main import app

    spec: dict[str, Any] = app.openapi()
    return json.dumps(spec, ensure_ascii=False, indent=2, sort_keys=True) + "\n"


def main(argv: list[str]) -> None:
    text = openapi_text()
    if len(argv) > 1:
        with open(argv[1], "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
    else:
        sys.stdout.write(text)


if __name__ == "__main__":
    main(sys.argv)
