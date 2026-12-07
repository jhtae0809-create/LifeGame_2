"""LifeGame quest board: daily quests / sessions / wallet (gold).

board.json:  {"daily": {date: [quests...]}, "sessions": [open sessions...]}
wallet.json: {"gold": N, "items": {item: count}, "history": [...]}

Daily quests: added the night before (after 20:00 /todo means tomorrow), due within that day.
Difficulty -> base XP is deterministic (Hard 40 / Normal 25 / Easy 15). The LLM only classifies.
Sessions: "start X" -> a little XP, "done X" -> XP by elapsed time.
"""

import json
from datetime import datetime, timedelta
from pathlib import Path
from typing import Optional

from processor import prefs

DIFF_XP = {"Hard": 40, "Normal": 25, "Easy": 15}
WEEKLY_XP = {"Hard": 100, "Normal": 60, "Easy": 35}
SESSION_START_XP = 5


def week_key(dt: Optional[datetime] = None) -> str:
    dt = dt or prefs.clock() - timedelta(hours=prefs.DAY_START_HOUR)
    iso = dt.isocalendar()
    return f"{iso.year}-W{iso.week:02}"


# ---------- board ----------

def load_board(path: str) -> dict:
    p = Path(path)
    if p.exists():
        return json.loads(p.read_text(encoding="utf-8"))
    return {"daily": {}, "sessions": []}


def save_board(path: str, board: dict) -> None:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(board, ensure_ascii=False, indent=2), encoding="utf-8")


# ---------- daily quests ----------

def add_daily(board: dict, date: str, title: str, stat: str, difficulty: str,
              xp: Optional[int] = None, qtype: str = "daily") -> dict:
    q = {
        "title": title,
        "stat": stat,
        "difficulty": difficulty,
        "xp": xp if xp is not None else DIFF_XP.get(difficulty, DIFF_XP["Normal"]),
        "status": "open",
        "type": qtype,  # daily | sudden
    }
    board.setdefault("daily", {}).setdefault(date, []).append(q)
    return q


def daily_list(board: dict, date: str) -> list[dict]:
    return board.get("daily", {}).get(date, [])


def open_daily_titles(board: dict, date: str) -> list[str]:
    return [q["title"] for q in daily_list(board, date) if q["status"] == "open"]


def complete_daily(board: dict, date: str, title: str) -> Optional[dict]:
    """Complete the open quest with a matching title. Returns the quest (None if none)."""
    for q in daily_list(board, date):
        if q["status"] == "open" and q["title"] == title:
            q["status"] = "done"
            q["done_at"] = prefs.clock().isoformat(timespec="seconds")
            return q
    return None


def fail_expired(board: dict, date: str) -> list[dict]:
    """Fail the day's open daily quests (midnight settlement). Returns the failed list."""
    failed = []
    for q in daily_list(board, date):
        if q["status"] == "open":
            q["status"] = "failed"
            failed.append(q)
    return failed


def use_pass(board: dict, date: str) -> Optional[dict]:
    """Pass: mark one open quest as 'excused' (no fail)."""
    for q in daily_list(board, date):
        if q["status"] == "open":
            q["status"] = "passed"
            return q
    return None


# ---------- weekly quests ----------

def add_weekly(board: dict, week: str, title: str, stat: str,
               difficulty: str, required: bool) -> dict:
    q = {
        "title": title, "stat": stat, "difficulty": difficulty,
        "xp": WEEKLY_XP.get(difficulty, WEEKLY_XP["Normal"]),
        "required": required, "status": "open",
    }
    board.setdefault("weekly", {}).setdefault(week, []).append(q)
    return q


def weekly_list(board: dict, week: str) -> list[dict]:
    return board.get("weekly", {}).get(week, [])


def open_weekly_titles(board: dict, week: str) -> list[str]:
    return [q["title"] for q in weekly_list(board, week) if q["status"] == "open"]


def complete_weekly(board: dict, week: str, title: str) -> Optional[dict]:
    for q in weekly_list(board, week):
        if q["status"] == "open" and q["title"] == title:
            q["status"] = "done"
            q["done_at"] = prefs.clock().isoformat(timespec="seconds")
            return q
    return None


def settle_week(board: dict, week: str) -> tuple[list[dict], list[dict]]:
    """Weekly close (Sunday night). Open required ones -> failed (penalty = half the xp).

    Returns: (failed required list, open optional list).
    """
    failed_req, skipped_opt = [], []
    for q in weekly_list(board, week):
        if q["status"] != "open":
            continue
        if q.get("required"):
            q["status"] = "failed"
            failed_req.append(q)
        else:
            q["status"] = "skipped"
            skipped_opt.append(q)
    return failed_req, skipped_opt


# ---------- main quests (long-term goals) ----------

def add_main(board: dict, title: str) -> dict:
    q = {"title": title, "status": "open",
         "added": prefs.clock().isoformat(timespec="seconds")}
    board.setdefault("main", []).append(q)
    return q


def main_list(board: dict) -> list[dict]:
    return board.get("main", [])


def complete_main(board: dict, idx: int) -> Optional[dict]:
    mains = main_list(board)
    if 0 <= idx < len(mains) and mains[idx]["status"] == "open":
        mains[idx]["status"] = "done"
        mains[idx]["done_at"] = prefs.clock().isoformat(timespec="seconds")
        return mains[idx]
    return None


def remove_main(board: dict, idx: int) -> Optional[dict]:
    mains = main_list(board)
    if 0 <= idx < len(mains):
        return mains.pop(idx)
    return None


# ---------- sessions (start/end XP) ----------

def start_session(board: dict, name: str, stat: str,
                  minutes_ago: int = 0) -> Optional[dict]:
    """Start a session. None if a session with the same name is open.

    minutes_ago: for a late report like 'started around 2', the start time moves back that much.
    """
    _drop_stale(board)
    for s in board.setdefault("sessions", []):
        if s["name"] == name:
            return None
    from datetime import timedelta
    started = prefs.clock() - timedelta(minutes=max(0, minutes_ago))
    s = {"name": name, "stat": stat,
         "started_at": started.isoformat(timespec="seconds"),
         "reported_at": prefs.clock().isoformat(timespec="seconds")}
    board["sessions"].append(s)
    return s


SESSION_MAX_MIN = 12 * 60  # no news for this long after it was reported: forgotten, dropped without XP


def _drop_stale(board: dict) -> None:
    """Sessions with no news for 12 hours were forgotten: drop them so they don't pay days of XP.
    Counted from when the user reported the start, so 'started at 1PM' told at 4AM still counts."""
    now = prefs.clock()
    board["sessions"] = [
        s for s in board.get("sessions", [])
        if (now - datetime.fromisoformat(s.get("reported_at", s["started_at"]))).total_seconds() / 60
        <= SESSION_MAX_MIN]


def end_session(board: dict, name: Optional[str] = None) -> Optional[dict]:
    """End a session. Without a name, the most recent one; with a name, only that one.

    Returns: {name, stat, minutes} (None if no session is open).
    """
    _drop_stale(board)
    sessions = board.get("sessions", [])
    if not sessions:
        return None
    idx = len(sessions) - 1
    if name:  # a different name is the 'end' of something else (fixes 'chess then bed' closing a class session)
        idx = next((i for i, s in enumerate(sessions) if s["name"] == name), None)
        if idx is None:
            return None
    s = sessions.pop(idx)
    started = datetime.fromisoformat(s["started_at"])
    minutes = max(1, round((prefs.clock() - started).total_seconds() / 60))
    return {"name": s["name"], "stat": s["stat"], "minutes": minutes}


def open_sessions(board: dict) -> list[dict]:
    return board.get("sessions", [])


# ---------- wallet (gold) ----------

def load_wallet(path: str) -> dict:
    p = Path(path)
    if p.exists():
        return json.loads(p.read_text(encoding="utf-8"))
    return {"gold": 0, "items": {}, "history": []}


def save_wallet(path: str, wallet: dict) -> None:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(wallet, ensure_ascii=False, indent=2), encoding="utf-8")


def add_gold(wallet: dict, amount: int, reason: str) -> None:
    wallet["gold"] = wallet.get("gold", 0) + amount
    wallet.setdefault("history", []).append({
        "ts": prefs.clock().isoformat(timespec="seconds"),
        "gold": amount, "reason": reason,
    })


def buy(wallet: dict, item: str, price: int) -> bool:
    """Buy. False if not enough gold."""
    if wallet.get("gold", 0) < price:
        return False
    wallet["gold"] -= price
    wallet.setdefault("items", {})[item] = wallet.get("items", {}).get(item, 0) + 1
    wallet.setdefault("history", []).append({
        "ts": prefs.clock().isoformat(timespec="seconds"),
        "gold": -price, "reason": f"Bought: {item}",
    })
    return True
