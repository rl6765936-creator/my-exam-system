"""פריסה ל-Render דרך Deploy Hooks, והמתנה עד שהגרסה החדשה עונה ב-/health.

שימוש (ב-GitHub Actions, ראו .github/workflows/deploy-*.yml ו-docs/operations.md):
    python -m app.infra.deploy --sha <commit> --health https://exam-api-staging.onrender.com/health \
        --hook-env RENDER_HOOK_API --hook-env RENDER_HOOK_WEB

כתובות ה-hook הן סודות (הן מאפשרות פריסה), ולכן מגיעות רק ממשתני סביבה ולא מודפסות ללוג.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Callable


class DeployError(RuntimeError):
    pass


def hook_url_with_ref(hook: str, sha: str) -> str:
    """מוסיף ref=<sha> ל-Deploy Hook, כדי לפרוס בדיוק את ה-commit שעבר CI (ולא את קצה הענף)."""
    if not hook.startswith("https://"):
        raise DeployError("כתובת Deploy Hook חייבת להיות https")
    parts = urllib.parse.urlsplit(hook)
    query = [(k, v) for k, v in urllib.parse.parse_qsl(parts.query) if k != "ref"] + [("ref", sha)]
    return urllib.parse.urlunsplit(parts._replace(query=urllib.parse.urlencode(query)))


def _post(url: str) -> int:
    req = urllib.request.Request(url, method="POST", data=b"")
    with urllib.request.urlopen(req, timeout=30) as r:  # noqa: S310 (https בלבד, נבדק למעלה)
        return r.status


def _get_json(url: str) -> dict:
    with urllib.request.urlopen(url, timeout=15) as r:  # noqa: S310
        return json.loads(r.read().decode())


def trigger(hooks: list[str], sha: str, post: Callable[[str], int] = _post) -> None:
    for i, hook in enumerate(hooks, 1):
        try:
            status = post(hook_url_with_ref(hook, sha))
        except urllib.error.URLError as e:
            raise DeployError(f"Deploy Hook #{i} נכשל: {e}") from None
        if status >= 300:
            raise DeployError(f"Deploy Hook #{i} החזיר {status}")
        print(f"Deploy Hook #{i}: הפריסה התחילה")


def commit_matches(reported: str | None, sha: str) -> bool:
    if not reported:
        return False
    return reported.startswith(sha) or sha.startswith(reported)


def wait_for_health(url: str, sha: str, timeout_s: int = 900, interval_s: int = 15,
                    get_json: Callable[[str], dict] = _get_json, sleep: Callable[[float], None] = time.sleep) -> dict:
    """מחכה עד ש-/health מחזיר status=ok וה-commit שנפרס. אחרת נכשל אחרי timeout_s."""
    waited = 0
    last: object = None
    while True:
        try:
            body = get_json(url)
            last = body
            if body.get("status") == "ok" and commit_matches(body.get("commit"), sha):
                print(f"הגרסה {sha[:7]} עלתה ({body.get('env')})")
                return body
        except (urllib.error.URLError, ValueError, OSError) as e:
            last = str(e)
        if waited >= timeout_s:
            raise DeployError(f"הגרסה {sha[:7]} לא עלתה תוך {timeout_s} שניות. תשובה אחרונה: {last}")
        sleep(interval_s)
        waited += interval_s


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="python -m app.infra.deploy")
    p.add_argument("--sha", required=True)
    p.add_argument("--hook-env", action="append", default=[], help="שם משתנה סביבה שמכיל Deploy Hook")
    p.add_argument("--health", help="כתובת /health של השרת בסביבה")
    p.add_argument("--timeout", type=int, default=900)
    a = p.parse_args(argv)
    hooks = [os.environ.get(n, "") for n in a.hook_env]
    missing = [n for n, h in zip(a.hook_env, hooks) if not h]
    try:
        if missing:
            raise DeployError(f"חסרים סודות: {', '.join(missing)}")
        trigger(hooks, a.sha)
        if a.health:
            wait_for_health(a.health, a.sha, timeout_s=a.timeout)
    except DeployError as e:
        print(f"שגיאה: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
