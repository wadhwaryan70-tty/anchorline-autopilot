"""Time helpers. All run ids use America/New_York dates."""
from __future__ import annotations
from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo
from . import config

ET = ZoneInfo("America/New_York")
IST = ZoneInfo("Asia/Kolkata")


def now_et() -> datetime:
    return datetime.now(timezone.utc).astimezone(ET)


def today_et(now: datetime | None = None) -> str:
    return (now or now_et()).astimezone(ET).date().isoformat()


def run_id(job: str, now: datetime | None = None) -> str:
    return f"{today_et(now)}-{job}"


def trading_days() -> list[str]:
    return config.pilot()["pilot"]["trading_days"]


def trading_days_between(entry_day: str, day: str) -> int:
    """Trading days elapsed since entry (entry day = 0). Uses weekdays (no US holidays 14-18 Dec 2026)."""
    d0, d1 = date.fromisoformat(entry_day), date.fromisoformat(day)
    if d1 <= d0:
        return 0
    n, d = 0, d0
    from datetime import timedelta
    while d < d1:
        d += timedelta(days=1)
        if d.weekday() < 5:
            n += 1
    return n


def sessions_left(day: str) -> int:
    """Trading sessions remaining including today if today is a trading day."""
    return sum(1 for d in trading_days() if d >= day)


def entry_sessions_left(day: str) -> int:
    noent = set(config.pilot()["pilot"]["no_entry_days"])
    return sum(1 for d in trading_days() if d >= day and d not in noent)


def stamp(now: datetime | None = None) -> str:
    n = now or datetime.now(timezone.utc)
    return f"{n.astimezone(ET):%d %b %H:%M} ET / {n.astimezone(IST):%d %b %H:%M} IST"
