"""LifeGame user settings (name, mode, vacation, tutorial). settings.json, applied without restart."""

import json
from datetime import datetime, timedelta
from pathlib import Path
from typing import Optional

DEFAULTS = {"lang": "ko"}

# The day changes at 4 AM: reporting "what I did yesterday" after midnight still goes into that day's log and diary.
# nightly (launchd 03:55) runs just before this boundary. Change the plist too if you change this.
DAY_START_HOUR = 4

# The bot handles messages by the time they were sent (even if the Mac slept). Set per update by the bot, None elsewhere.
CLOCK: "datetime | None" = None


def clock() -> datetime:
    return CLOCK or datetime.now()


def day_of(dt: "datetime | str | None" = None) -> str:
    """Logical date 'YYYY-MM-DD' (before DAY_START_HOUR it is still the previous day). Also takes ts strings."""
    dt = datetime.fromisoformat(dt) if isinstance(dt, str) else (dt or clock())
    return f"{dt - timedelta(hours=DAY_START_HOUR):%Y-%m-%d}"


def load(path: str) -> dict:
    p = Path(path)
    if p.exists():
        data = json.loads(p.read_text(encoding="utf-8"))
        return {**DEFAULTS, **data}
    return dict(DEFAULTS)


def save(path: str, prefs: dict) -> None:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(prefs, ensure_ascii=False, indent=2), encoding="utf-8")


def lang(path: str) -> str:
    return "en"  # v2 is English only


def set_pause(path: str, until_iso: Optional[str]) -> None:
    """Turn vacation mode on/off (until_iso=None turns it off)."""
    p = load(path)
    if until_iso:
        p["paused_until"] = until_iso
    else:
        p.pop("paused_until", None)
    save(path, p)


def paused_until(path: str) -> Optional[datetime]:
    until = load(path).get("paused_until")
    return datetime.fromisoformat(until) if until else None


def is_paused(path: str, now: Optional[datetime] = None) -> bool:
    """Is vacation mode on? Routine settlement, nags, warnings, and sudden quests all pause."""
    until = paused_until(path)
    return bool(until and (now or clock()) < until)


if __name__ == "__main__":  # self-test: python -m processor.prefs
    assert day_of("2026-10-15T00:15:00") == "2026-10-14"   # reported after midnight -> that day
    assert day_of("2026-10-15T03:59:59") == "2026-10-14"
    assert day_of("2026-10-15T04:00:00") == "2026-10-15"   # the day changes at 4 AM
    print("ok")
