"""LifeGame calorie tracking (bulking mode).

Food log (kcal estimated by the LLM) -> daily total -> nightly settlement:
- goal (daily_target_kcal) met -> Fitness +reward_xp
- short -> -min(penalty_cap, penalty_per_100kcal × shortfall/100)  (capped)
Just for fun: estimated weight change = (intake - goal) / 7700 kcal/kg.
"""

import json
from pathlib import Path

from processor import prefs

from processor.stats_engine import _safe_json
from typing import Optional

KCAL_PER_KG = 7700


def log_food(path: str, food: str, kcal: int, text: str) -> None:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    entry = {
        "ts": prefs.clock().isoformat(timespec="seconds"),
        "food": food,
        "kcal": kcal,
        "text": text,
    }
    with p.open("a", encoding="utf-8") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")


def fix_last(path: str, kcal: int) -> Optional[dict]:
    """Replaces (not adds to) the calories of today's last food entry. Returns the changed entry."""
    p = Path(path)
    if not p.exists():
        return None
    lines = [l for l in p.read_text(encoding="utf-8").splitlines() if l.strip()]
    if not lines:
        return None
    try:
        last = json.loads(lines[-1])
    except json.JSONDecodeError:
        return None
    last["kcal"] = kcal
    last["fixed"] = True
    lines[-1] = json.dumps(last, ensure_ascii=False)
    p.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return last


def day_items(path: str, date: str) -> list[dict]:
    p = Path(path)
    if not p.exists():
        return []
    items = []
    for line in p.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            e = _safe_json(line)
            if e is None:
                continue
        except json.JSONDecodeError:
            continue
        if e.get("ts") and prefs.day_of(e["ts"]) == date:
            items.append(e)
    return items


def day_total(path: str, date: str) -> int:
    return sum(e.get("kcal", 0) for e in day_items(path, date))


def settle_day(total: int, cfg: dict) -> dict:
    """Daily calorie settlement (deterministic). Returns {xp_delta, met, diff, weight_delta}."""
    target = cfg["daily_target_kcal"]
    diff = total - target
    if diff >= 0:
        xp_delta = cfg["reward_xp"]
    else:
        xp_delta = -min(cfg["penalty_cap"],
                        round(cfg["penalty_per_100kcal"] * (-diff) / 100))
    return {
        "xp_delta": xp_delta,
        "met": diff >= 0,
        "diff": diff,
        "weight_delta": round(diff / KCAL_PER_KG, 3),
    }


def progress_text(path: str, date: str, cfg: dict, lang: str = "ko") -> str:
    """For /kcal: what you ate today + a progress bar."""
    items = day_items(path, date)
    total = sum(e.get("kcal", 0) for e in items)
    target = cfg["daily_target_kcal"]
    filled = min(10, int(10 * total / target)) if target else 0
    bar = "█" * filled + "░" * (10 - filled)
    lines = ["🍚 BULKING GAUGE", "━━━━━━━━━━━━━━━━━━",
             f"{bar} {total:,}/{target:,} kcal"]
    if items:
        lines.append("")
        for e in items:
            hhmm = e["ts"][11:16]
            lines.append(f"· {hhmm} {e['food']} ~{e['kcal']}kcal")
    remain = target - total
    lines.append("")
    if remain > 0:
        lines.append(f"⚔️ {remain:,} kcal to go. Keep eating.")
    else:
        lines.append(f"✅ Target reached (+{-remain:,} kcal)")
    return "\n".join(lines)


def settle_message(total: int, result: dict, cfg: dict, stats_cfg: dict,
                   lang: str = "ko") -> str:
    """Nightly settlement message (system-window style)."""
    stat = cfg["stat"]
    emoji = stats_cfg.get(stat, {}).get("emoji", "")
    st = stat
    target = cfg["daily_target_kcal"]
    wd = result["weight_delta"]
    sign = "+" if wd >= 0 else ""
    if result["met"]:
        return (f"🍚 Bulking quest cleared.\n"
            f"Intake {total:,} / target {target:,} kcal\n"
            f"🎁 Reward: {emoji} {st} +{result['xp_delta']}XP\n"
            f"📈 Est. weight {sign}{wd}kg")
    return (f"🍚 Bulking quest failed.\n"
        f"Intake {total:,} / target {target:,} kcal ({result['diff']:,})\n"
        f"💀 Penalty: {emoji} {st} {result['xp_delta']}XP\n"
        f"📉 Est. weight {wd}kg")
