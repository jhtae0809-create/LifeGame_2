"""LifeGame daily routine quests: deadline-based reward and penalty (deterministic).

RPG references:
- daily quests with a time limit (MMO)
- early-clear bonus (speedrun)
- late penalty = stat XP loss, can level down (soulslike)
- a nag after the deadline

Settlement rules (all in code, no LLM):
- compare the completion time with the nearest deadline (yesterday/today/tomorrow),
  so routines past midnight (bedtime 01:00) just work.
- early: +reward_xp + min(early_bonus_cap, early_bonus_per_hour × hours)
- late: -min(penalty_cap, penalty_per_hour × hours)
- quest-day key = deadline date. Settled once per day (idempotent).
"""

import json
from datetime import datetime, timedelta
from processor import prefs
from pathlib import Path
from typing import Optional


def load_state(path: str) -> dict:
    p = Path(path)
    if p.exists():
        return json.loads(p.read_text(encoding="utf-8"))
    return {}


def save_state(path: str, state: dict) -> None:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")


def nearest_deadline(deadline_hhmm: str, now: datetime) -> datetime:
    """The deadline (yesterday/today/tomorrow) closest to now."""
    h, m = map(int, deadline_hhmm.split(":"))
    today = now.replace(hour=h, minute=m, second=0, microsecond=0)
    candidates = [today - timedelta(days=1), today, today + timedelta(days=1)]
    return min(candidates, key=lambda d: abs((now - d).total_seconds()))


def _tier_ref(name: str, cfg: dict, state: dict, now: datetime) -> datetime:
    """Reference time for tiers: the actual assign message time if it was late (Mac asleep, etc.).

    Extensions (extend_assign) also push `assigned`, so they are covered here too.
    """
    ref = nearest_deadline(cfg["assign"], now)
    day = f"{nearest_deadline(cfg['deadline'], now):%Y-%m-%d}"
    assigned = state.get(day, {}).get(name, {}).get("assigned")
    if assigned:
        ts = datetime.fromisoformat(assigned)
        if ts > ref:
            ref = ts
    return ref


def extend_assign(name: str, cfg: dict, state: dict, minutes: int,
                  now: Optional[datetime] = None) -> Optional[datetime]:
    """Extend a tier quest: push its reference time back by `minutes`.

    None if already settled or already extended (once a day). Returns the new fail time.
    """
    if not cfg.get("tiers"):
        return None
    now = now or prefs.clock()
    if is_done(name, cfg, state, now):
        return None
    day = f"{nearest_deadline(cfg['deadline'], now):%Y-%m-%d}"
    entry = state.setdefault(day, {}).setdefault(name, {})
    if entry.get("extended"):
        return None
    new_ref = _tier_ref(name, cfg, state, now) + timedelta(minutes=minutes)
    entry["assigned"] = new_ref.isoformat(timespec="seconds")
    entry["extended"] = True
    entry.pop("warned", None)  # restart the countdown from the new reference
    return new_ref + timedelta(minutes=cfg["tiers"][-1]["within"])


def tier_xp(cfg: dict, delay_min: int) -> tuple[int, bool]:
    """Minutes since assign -> (XP, failed?). Completion before assign gets the top tier."""
    delay = max(0, delay_min)
    for t in cfg["tiers"]:
        if delay <= t["within"]:
            return t["xp"], False
    return cfg.get("fail_xp", -15), True


def update_streak(state: dict, name: str, day: str, success: bool) -> int:
    """Update the routine streak. state['_streaks'][name] = {count, last_day}.

    Success: +1 if it continues from yesterday, else 1. Fail: reset to 0.
    A repeat settlement on the same day keeps the value. Returns the current streak.
    """
    streaks = state.setdefault("_streaks", {})
    s = streaks.get(name, {"count": 0, "last_day": ""})
    if s.get("last_day") == day:
        return s["count"]
    if not success:
        streaks[name] = {"count": 0, "last_day": day}
        return 0
    prev = f"{datetime.strptime(day, '%Y-%m-%d') - timedelta(days=1):%Y-%m-%d}"
    count = s["count"] + 1 if s.get("last_day") == prev and s["count"] > 0 else 1
    streaks[name] = {"count": count, "last_day": day}
    return count


def _run_before(state: dict, name: str, day: str) -> int:
    """Success days running back from the day before `day` (restores the streak of a cancelled fail)."""
    d, n = datetime.strptime(day, "%Y-%m-%d"), 0
    while True:
        d -= timedelta(days=1)
        e = state.get(f"{d:%Y-%m-%d}", {}).get(name, {})
        if not e or e.get("failed") or e.get("xp_delta", 0) <= 0:
            return n
        n += 1


def failed_after(name: str, cfg: dict, state: dict, now: Optional[datetime] = None) -> bool:
    """True if this round was auto-failed after `now`: a message delayed by Mac sleep can still settle it."""
    now = now or prefs.clock()
    e = state.get(f"{nearest_deadline(cfg['deadline'], now):%Y-%m-%d}", {}).get(name, {})
    return bool(e.get("failed")) and "done_at" in e and now < datetime.fromisoformat(e["done_at"])


def settle(name: str, cfg: dict, state: dict,
           now: Optional[datetime] = None,
           streak_cfg: Optional[dict] = None,
           penalties_on: bool = True) -> Optional[dict]:
    """Settle a quest completion. None if this round is already settled (done/failed).

    Tier quests: tier XP from the assign time, fail XP past the last tier.
    Quests without tiers (Bedtime): early bonus / late penalty from the deadline.
    With streak_cfg, the streak bonus applies (bonus_at days or more -> +bonus_percent%).
    Returns: {day, late_min, xp_delta, on_time, failed, streak, streak_bonus}.
    """
    now = now or prefs.clock()
    dl = nearest_deadline(cfg["deadline"], now)
    day = f"{dl:%Y-%m-%d}"
    day_state = state.setdefault(day, {})
    refund = 0
    prev = day_state.get(name, {})
    if "done_at" in prev:
        # a message delayed by Mac sleep: sent before the auto-fail time -> cancel the fail and settle again
        if not failed_after(name, cfg, state, now):
            return None  # this round is already settled
        refund = -prev["xp_delta"]
        run = _run_before(state, name, day)
        prev_day = f"{datetime.strptime(day, '%Y-%m-%d') - timedelta(days=1):%Y-%m-%d}"
        state.setdefault("_streaks", {})[name] = {"count": run, "last_day": prev_day if run else ""}

    failed = False
    if cfg.get("tiers"):
        ref = _tier_ref(name, cfg, state, now)  # from the actual assign (message) time
        late_min = round((now - ref).total_seconds() / 60)
        xp_delta, failed = tier_xp(cfg, late_min)
        on_time = not failed
    else:
        late_min = round((now - dl).total_seconds() / 60)
        if late_min <= 0:
            early_h = -late_min / 60.0
            bonus = min(cfg.get("early_bonus_cap", 0),
                        round(cfg.get("early_bonus_per_hour", 0) * early_h))
            xp_delta = cfg["reward_xp"] + bonus
        else:
            late_h = late_min / 60.0
            xp_delta = -min(cfg.get("penalty_cap", 9999),
                            round(cfg.get("penalty_per_hour", 0) * late_h))
        on_time = late_min <= 0

    xp_delta = xp_delta if penalties_on else max(0, xp_delta)
    streak = update_streak(state, name, day, xp_delta > 0)
    streak_bonus = 0
    if (streak_cfg and xp_delta > 0
            and streak >= streak_cfg.get("bonus_at", 3)):
        streak_bonus = round(xp_delta * streak_cfg.get("bonus_percent", 50) / 100)
        xp_delta += streak_bonus
    xp_delta += refund  # give back the cancelled auto-fail penalty

    day_state[name] = {
        "done_at": now.isoformat(timespec="seconds"),
        "deadline": dl.isoformat(timespec="seconds"),
        "late_min": late_min,
        "xp_delta": xp_delta,
        "failed": failed,
        "streak": streak,
    }
    return {"day": day, "late_min": late_min, "xp_delta": xp_delta,
            "on_time": on_time, "failed": failed,
            "streak": streak, "streak_bonus": streak_bonus}


def should_expire(name: str, cfg: dict, state: dict,
                  now: Optional[datetime] = None) -> bool:
    """Should a deadline-type round be closed? (stops nags from running into the next day)

    Not an automatic 'fail' but a quiet 'close': mark_failed(penalties_on=False)
    ends it at 0 XP so no more nags or warnings go out.
    """
    if cfg.get("tiers") or not cfg.get("expire_after_hours"):
        return False
    now = now or prefs.clock()
    dl = nearest_deadline(cfg["deadline"], now)
    if now <= dl + timedelta(hours=cfg["expire_after_hours"]):
        return False
    return not is_done(name, cfg, state, now)


def should_fail(name: str, cfg: dict, state: dict,
                now: Optional[datetime] = None) -> bool:
    """True if a tier quest passed its last tier and is unsettled (auto-fail)."""
    now = now or prefs.clock()
    if not cfg.get("tiers"):
        # deadline-type (Bedtime) never auto-fails; should_expire closes it without a penalty.
        return False
    ref = _tier_ref(name, cfg, state, now)
    limit = ref + timedelta(minutes=cfg["tiers"][-1]["within"])
    if now <= limit:
        return False
    return not is_done(name, cfg, state, now)


def mark_failed(name: str, cfg: dict, state: dict,
                now: Optional[datetime] = None,
                penalties_on: bool = True) -> dict:
    """Record an auto-fail. Returns the same shape as settle."""
    now = now or prefs.clock()
    dl = nearest_deadline(cfg["deadline"], now)
    day = f"{dl:%Y-%m-%d}"
    xp_delta = cfg.get("fail_xp", -15) if penalties_on else 0
    update_streak(state, name, day, False)  # fail -> streak reset
    state.setdefault(day, {})[name] = {
        "done_at": now.isoformat(timespec="seconds"),
        "deadline": dl.isoformat(timespec="seconds"),
        "late_min": round((now - nearest_deadline(cfg.get("assign", cfg["deadline"]), now)).total_seconds() / 60),
        "xp_delta": xp_delta,
        "failed": True,
        "streak": 0,
    }
    return {"day": day, "late_min": 0, "xp_delta": xp_delta,
            "on_time": False, "failed": True, "streak": 0, "streak_bonus": 0}


def is_done(name: str, cfg: dict, state: dict,
            now: Optional[datetime] = None) -> bool:
    """Is this quest's current round settled? (for the reminder)"""
    now = now or prefs.clock()
    dl = nearest_deadline(cfg["deadline"], now)
    day = f"{dl:%Y-%m-%d}"
    return "done_at" in state.get(day, {}).get(name, {})


def should_nag(name: str, cfg: dict, state: dict,
               now: Optional[datetime] = None) -> bool:
    """True if past the deadline, not done, and within the nag cooldown (60 min) and count (nag_max).

    Tier quests auto-fail instead of nagging, so they are excluded.
    """
    if cfg.get("tiers"):
        return False
    now = now or prefs.clock()
    dl = nearest_deadline(cfg["deadline"], now)
    if now <= dl:
        return False
    if is_done(name, cfg, state, now):
        return False
    day = f"{dl:%Y-%m-%d}"
    nag = state.setdefault(day, {}).setdefault(name, {})
    if nag.get("nag_count", 0) >= cfg.get("nag_max", 3):
        return False
    last = nag.get("last_nag")
    if last and (now - datetime.fromisoformat(last)) < timedelta(minutes=60):
        return False
    return True


def should_assign(name: str, cfg: dict, state: dict,
                  now: Optional[datetime] = None) -> bool:
    """True if this round's assign time has passed and it is not assigned or done yet.

    Even if the Mac slept through the time, it is assigned late while still before the fail limit
    (fair, because tiers count from the actual assign time).
    """
    assign = cfg.get("assign")
    if not assign:
        return False
    now = now or prefs.clock()
    ref = nearest_deadline(assign, now)
    window = cfg["tiers"][-1]["within"] if cfg.get("tiers") else 60
    if not (ref <= now <= ref + timedelta(minutes=window)):
        return False
    if is_done(name, cfg, state, now):
        return False
    dl = nearest_deadline(cfg["deadline"], now)
    day = f"{dl:%Y-%m-%d}"
    return not state.get(day, {}).get(name, {}).get("assigned")


def record_assign(name: str, cfg: dict, state: dict,
                  now: Optional[datetime] = None) -> None:
    now = now or prefs.clock()
    dl = nearest_deadline(cfg["deadline"], now)
    day = f"{dl:%Y-%m-%d}"
    state.setdefault(day, {}).setdefault(name, {})["assigned"] = \
        now.isoformat(timespec="seconds")


def assign_message(name: str, cfg: dict, lang: str = "ko") -> str:
    """Message for a newly assigned quest."""
    name = name
    emoji = cfg.get("emoji", "🗡")
    en = lang == "en"
    if cfg.get("tiers"):
        tiers = cfg["tiers"]
        tier_txt = " / ".join(f"+{t['xp']} within {t['within']}m" for t in tiers)
        return (f"⚡ A daily quest has appeared.\n"
                f"[{emoji} {name}]\n"
                f"🎁 Reward: {tier_txt}\n"
                f"⏳ Fails after {tiers[-1]['within']}m ({cfg.get('fail_xp', -15)}XP).")
    bonus = cfg.get("early_bonus_cap", 0)
    bonus_txt = f" (up to +{cfg['reward_xp'] + bonus} if early)" if bonus else ""
    return (f"⚡ A daily quest has appeared.\n"
            f"[{emoji} {name}] — deadline {cfg['deadline']}\n"
            f"🎁 Reward: +{cfg['reward_xp']}XP{bonus_txt}\n"
            f"Penalty accrues past the deadline (cap -{cfg.get('penalty_cap', 0)}XP).")


def _boundaries(name: str, cfg: dict, state: dict, now: datetime) -> list[dict]:
    """Upcoming 'value drop' events. [{id, at, kind, detail}]

    tier type: each tier boundary (reward drops) + the last one (fail).
    deadline type: the deadline (penalty starts).
    """
    out = []
    if cfg.get("tiers"):
        ref = _tier_ref(name, cfg, state, now)
        tiers = cfg["tiers"]
        for i, t in enumerate(tiers):
            at = ref + timedelta(minutes=t["within"])
            if i + 1 < len(tiers):
                out.append({"id": f"t{i}", "at": at, "kind": "tier",
                            "from_xp": t["xp"], "to_xp": tiers[i + 1]["xp"]})
            else:
                out.append({"id": "fail", "at": at, "kind": "fail",
                            "fail_xp": cfg.get("fail_xp", -15)})
    else:
        out.append({"id": "dl", "at": nearest_deadline(cfg["deadline"], now),
                    "kind": "deadline"})
    return out


def pending_warnings(name: str, cfg: dict, state: dict, warn_cfg: dict,
                     now: Optional[datetime] = None) -> list[dict]:
    """Early warnings to send now. Sent thresholds are stored in state (no repeats).

    Returns: [{kind, minutes_left, ...boundary}]. The caller builds and sends the message.
    """
    now = now or prefs.clock()
    if is_done(name, cfg, state, now):
        return []
    dl = nearest_deadline(cfg["deadline"], now)
    day = f"{dl:%Y-%m-%d}"
    entry = state.setdefault(day, {}).setdefault(name, {})
    warned = entry.setdefault("warned", {})
    out = []
    for b in _boundaries(name, cfg, state, now):
        left = (b["at"] - now).total_seconds() / 60
        if left <= 0:
            continue
        thresholds = sorted(warn_cfg.get(
            {"tier": "tier", "fail": "fail", "deadline": "deadline"}[b["kind"]],
            [15, 5]))
        # of the unsent thresholds at or below the time left, send only one and mark the rest used
        firable = [t for t in thresholds if left <= t]
        if not firable:
            continue
        unsent = [t for t in firable if f"{b['id']}-{t}" not in warned]
        if not unsent:
            continue
        for t in firable:
            warned[f"{b['id']}-{t}"] = now.isoformat(timespec="seconds")
        out.append({**b, "minutes_left": max(1, round(left))})
    return out


def warning_message(name: str, cfg: dict, w: dict, lang: str = "ko") -> str:
    """Early warning message."""
    name = name
    emoji = cfg.get("emoji", "🗡")
    m = w["minutes_left"]
    if w["kind"] == "tier":
        return (f"⏳ Quest [{emoji} {name}] — reward drops in {m} min.\n"
                f"Current +{w['from_xp']}XP → after: +{w['to_xp']}XP. Hurry up.")
    if w["kind"] == "fail":
        return (f"⚠️ Quest [{emoji} {name}] fails in {m} min.\n"
                f"Failure penalty: {w['fail_xp']}XP.")
    return (f"⏳ Quest [{emoji} {name}] deadline in {m} min "
            f"({cfg['deadline']}). Penalty accrues afterwards.")


def record_nag(name: str, cfg: dict, state: dict,
               now: Optional[datetime] = None) -> None:
    now = now or prefs.clock()
    dl = nearest_deadline(cfg["deadline"], now)
    day = f"{dl:%Y-%m-%d}"
    nag = state.setdefault(day, {}).setdefault(name, {})
    nag["nag_count"] = nag.get("nag_count", 0) + 1
    nag["last_nag"] = now.isoformat(timespec="seconds")


def fmt_delta(minutes: int, lang: str = "ko") -> str:
    """Minutes -> '2h 13m'."""
    minutes = abs(minutes)
    h, m = divmod(minutes, 60)
    if h and m:
        return f"{h}h {m}m"
    if h:
        return f"{h}h"
    return f"{m}m"


def settle_message(name: str, cfg: dict, result: dict, stats_cfg: dict,
                   lang: str = "ko") -> str:
    """Settlement message in system-window style."""
    name = name
    emoji = cfg.get("emoji", "🗡")
    stat_emoji = stats_cfg.get(cfg["stat"], {}).get("emoji", "")
    stat = cfg["stat"]
    en = lang == "en"
    streak_tail = ""
    if result.get("streak", 0) >= 2:
        bonus = result.get("streak_bonus", 0)
        streak_tail = f"\n🔥 {result['streak']}-day streak!"
        if bonus:
            streak_tail += f" (incl. +{bonus}XP streak bonus)"
    if result.get("failed"):
        return (f"Daily quest [{emoji} {name}] marked as FAILED.\n"
                f"⏰ Time limit exceeded.\n"
                f"⚠️ Penalty: {stat_emoji} {stat} {result['xp_delta']}XP")
    if cfg.get("tiers"):
        delay = max(0, result["late_min"])
        return (f"Daily quest [{emoji} {name}] cleared.\n"
                f"⏱ {fmt_delta(delay, lang)} after assignment — tier reward applied\n"
                f"🎁 Reward: {stat_emoji} {stat} +{result['xp_delta']}XP"
                + streak_tail)
    if result["on_time"]:
        return (f"Daily quest [{emoji} {name}] cleared.\n"
                f"⏰ {fmt_delta(result['late_min'], lang)} before the {cfg['deadline']} deadline\n"
                f"🎁 Reward: {stat_emoji} {stat} +{result['xp_delta']}XP"
                + streak_tail)
    return (f"Daily quest [{emoji} {name}] cleared LATE.\n"
            f"⏰ {fmt_delta(result['late_min'], lang)} past the {cfg['deadline']} deadline\n"
            f"⚠️ Penalty: {stat_emoji} {stat} {result['xp_delta']}XP")


def nag_message(name: str, cfg: dict, now: Optional[datetime] = None,
                lang: str = "ko") -> str:
    name = name
    now = now or prefs.clock()
    dl = nearest_deadline(cfg["deadline"], now)
    late = round((now - dl).total_seconds() / 60)
    late_h = late / 60.0
    accrued = min(cfg.get("penalty_cap", 9999),
                  round(cfg.get("penalty_per_hour", 0) * late_h))
    emoji = cfg.get("emoji", "🗡")
    return (f"⏰ Reminder: Quest [{emoji} {name}] is past its deadline.\n"
            f"It's currently {fmt_delta(late, lang)} overdue.\n"
            f"Accrued penalty so far: -{accrued}XP (cap -{cfg.get('penalty_cap', 0)})\n"
            f"Please log your completion whenever you're ready!")


if __name__ == "__main__":  # self-test: python -m processor.quests
    w = {"assign": "09:00", "deadline": "10:30", "reward_xp": 15, "fail_xp": -15,
         "tiers": [{"within": 30, "xp": 15}, {"within": 60, "xp": 10}, {"within": 90, "xp": 5}]}
    st = {"2026-12-03": {"Wake-up": {"done_at": "2026-12-03T09:10:00", "xp_delta": 15, "failed": False}}}
    mark_failed("Wake-up", w, st, now=datetime(2026, 12, 4, 10, 45))          # Mac woke up late, reminder failed it
    assert failed_after("Wake-up", w, st, datetime(2026, 12, 4, 9, 44))
    r = settle("Wake-up", w, st, now=datetime(2026, 12, 4, 9, 44))          # the 09:44 message arrives
    assert r and r["xp_delta"] == 10 + 15 and r["streak"] == 2, r          # tier 10 + refunded penalty, streak restored
    assert settle("Wake-up", w, st, now=datetime(2026, 12, 4, 9, 50)) is None  # settled once only
    st2 = {}
    mark_failed("Wake-up", w, st2, now=datetime(2026, 12, 4, 10, 45))
    assert settle("Wake-up", w, st2, now=datetime(2026, 12, 4, 10, 50)) is None  # sent after the fail: stays failed
    print("quests self-test OK")
