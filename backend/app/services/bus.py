"""אירועים פנימיים (pub/sub בתוך התהליך).

שמות: "membership_changed", "calendar_changed", "list_approved", "attendance_corrected", "debt_closed".
"""
from collections import defaultdict
from typing import Callable

_subs: dict[str, list[Callable]] = defaultdict(list)


def subscribe(name: str):
    def deco(fn):
        _subs[name].append(fn)
        return fn
    return deco


def publish(db, name: str, **payload) -> None:
    for fn in list(_subs[name]):
        fn(db, **payload)


def listeners(name: str) -> list[Callable]:
    return list(_subs[name])
