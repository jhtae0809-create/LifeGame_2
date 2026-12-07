"""LifeGame sudden quests: random offers from a pool, pick 1 of 3, double reward.

sudden_pool.json:
  {"pool": [{title, stat, difficulty, cooldown_hours, last_offered}],
   "offers": {date: number of offers}}

Offers: the reminder (every 15 min) offers at random during active hours (daily cap in config).
The 3 offers come from items off cooldown, with different difficulties first.
Only an accepted offer goes on the board (2x reward). Ignored offers expire. Doing it without accepting
still gives normal activity XP (1x, as a side activity).
"""

import json
import random
from datetime import datetime, timedelta
from processor import prefs
from pathlib import Path
from typing import Optional

DEFAULT_POOL = [
    {"title": "Work out", "stat": "Fitness", "difficulty": "Hard", "cooldown_hours": 12},
    {"title": "Tidy the room", "stat": "Self-Care", "difficulty": "Normal", "cooldown_hours": 24},
    {"title": "Take out the trash", "stat": "Self-Care", "difficulty": "Easy", "cooldown_hours": 12},
    {"title": "Make the bed", "stat": "Self-Care", "difficulty": "Easy", "cooldown_hours": 20},
    {"title": "Tidy the desk", "stat": "Self-Care", "difficulty": "Easy", "cooldown_hours": 24},
    {"title": "Drink protein", "stat": "Fitness", "difficulty": "Easy", "cooldown_hours": 6},
    {"title": "Eat a bulking snack", "stat": "Fitness", "difficulty": "Easy", "cooldown_hours": 4},
    {"title": "Tell the mirror today will go well", "stat": "Mental", "difficulty": "Easy", "cooldown_hours": 20},
]


def load_pool(path: str) -> dict:
    p = Path(path)
    if p.exists():
        return json.loads(p.read_text(encoding="utf-8"))
    return {"pool": [dict(x) for x in DEFAULT_POOL], "offers": {}}


def save_pool(path: str, state: dict) -> None:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")


def add_item(state: dict, title: str, stat: str, difficulty: str,
             cooldown_hours: int) -> Optional[dict]:
    """Add an item to the pool. None if the title already exists."""
    if any(x["title"] == title for x in state["pool"]):
        return None
    item = {"title": title, "stat": stat, "difficulty": difficulty,
            "cooldown_hours": cooldown_hours}
    state["pool"].append(item)
    return item


def _off_cooldown(item: dict, now: datetime) -> bool:
    last = item.get("last_offered")
    if not last:
        return True
    return now - datetime.fromisoformat(last) >= timedelta(hours=item["cooldown_hours"])


def offers_today(state: dict, date: str) -> int:
    return state.get("offers", {}).get(date, 0)


def gap_ok(state: dict, now: datetime, min_gap_hours: float) -> bool:
    """Has the minimum gap since the last offer passed? (keeps 3 offers from bunching up)"""
    last = state.get("last_offer_ts")
    if not last:
        return True
    return now - datetime.fromisoformat(last) >= timedelta(hours=min_gap_hours)


def make_offer(state: dict, now: Optional[datetime] = None, k: int = 3) -> list[dict]:
    """Offer up to k items off cooldown (varied difficulty first). Offered items start their cooldown."""
    now = now or prefs.clock()
    avail = [x for x in state["pool"] if _off_cooldown(x, now)]
    if not avail:
        return []
    random.shuffle(avail)
    picked: list[dict] = []
    for want in ("Hard", "Normal", "Easy"):  # one per difficulty first
        for x in avail:
            if x["difficulty"] == want and x not in picked:
                picked.append(x)
                break
    for x in avail:  # fill up with anything if short
        if len(picked) >= k:
            break
        if x not in picked:
            picked.append(x)
    picked = picked[:k]
    date = f"{now:%Y-%m-%d}"
    for x in picked:
        x["last_offered"] = now.isoformat(timespec="seconds")
    state.setdefault("offers", {})[date] = offers_today(state, date) + 1
    state["last_offer_ts"] = now.isoformat(timespec="seconds")
    return picked


def offer_message(items: list[dict], multiplier: int, diff_xp: dict,
                  accept_window_min: int = 15, lang: str = "ko") -> str:
    lines = ["⚡ A sudden quest has appeared!",
             f"Rewards are {multiplier}x upon acceptance. You may ignore it."]
    for x in items:
        xp = diff_xp.get(x["difficulty"], 25) * multiplier
        title = x['title']
        diff = x['difficulty']
        lines.append(f"· [{title}] ({diff}) +{xp}XP")
    lines.append(f"⏳ This offer expires in {accept_window_min} min.")
    return "\n".join(lines)


def pool_text(state: dict, diff_xp: dict, now: Optional[datetime] = None,
              lang: str = "ko") -> str:
    """/pool view: the whole pool and cooldown status."""
    now = now or prefs.clock()
    lines = ["⚡ Sudden Quest Pool",
             "━━━━━━━━━━━━━━━━━━"]
    for x in state["pool"]:
        xp = diff_xp.get(x["difficulty"], 25)
        if _off_cooldown(x, now):
            cd = "ready"
        else:
            last = datetime.fromisoformat(x["last_offered"])
            left = last + timedelta(hours=x["cooldown_hours"]) - now
            h, m = divmod(round(left.total_seconds() / 60), 60)
            cd = f"cooldown {h}h {m}m" if h else f"cooldown {m}m"
        lines.append(f"· {x['title']} "
                     f"({x['difficulty']}·+{xp}) — {cd}")
    lines.append("━━━━━━━━━━━━━━━━━━")
    lines.append("Add: /quest <title> (difficulty) cooldown N hours")
    return "\n".join(lines)
