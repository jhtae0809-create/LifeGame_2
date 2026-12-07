"""LifeGame deterministic stat engine.

Activity classification -> XP formula (deterministic) -> level/XP update -> stats.json + render.
The LLM never takes part here (consistency). Input is {stat, intensity, minutes} from the classifier.
"""

import json
from datetime import datetime
from math import sqrt
from pathlib import Path
from typing import Optional

from processor import prefs

def _safe_json(line: str):
    """Parse one JSONL line. Lines broken by concurrent appends are skipped (no total failure)."""
    try:
        return json.loads(line)
    except ValueError:
        return None



def load_stats(path: str, stats_cfg: dict) -> dict:
    """Load stats.json. If missing, every stat starts at Lv.1 / 0 XP."""
    p = Path(path)
    if p.exists():
        data = json.loads(p.read_text(encoding="utf-8"))
    else:
        data = {}
    # stats in config are always present
    for name in stats_cfg:
        data.setdefault(name, {"xp": 0, "level": 1})
    return data


def save_stats(path: str, data: dict) -> None:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def xp_to_next(level: int, curve: dict) -> int:
    """XP needed from the current level to the next (deterministic curve)."""
    return round(curve["base"] * (level ** curve["exponent"]))


def compute_xp(stat: str, intensity: int, minutes: int,
               stats_cfg: dict, xp_cfg: dict) -> int:
    """XP = base[stat] × intensity × time factor. Deterministic.

    time factor = sqrt(1 + hours × k): the first stretch weighs most, long sessions have diminishing returns.
    With a linear factor, one 5.5h assignment was worth 6.5x and batch reports made levels explode.
    sqrt instead of log: faster, and safe at minutes=0 (factor 1).
    """
    base = stats_cfg[stat]["base"]
    time_factor = sqrt(1 + (minutes / 60.0) * xp_cfg.get("time_factor_per_hour", 1.0))
    return max(1, round(base * intensity * time_factor))


def apply_xp(data: dict, stat: str, amount: int, curve: dict) -> tuple[dict, int]:
    """Add XP and handle level up/down. Returns (that stat's state, levels gained ±).

    xp is stored as progress within the current level -> on level up, subtract the requirement and level +1.
    Negative XP (penalty) can level you down. The floor is Lv.1 / 0 XP.
    """
    s = data.setdefault(stat, {"xp": 0, "level": 1})
    s["xp"] += amount
    leveled = 0
    while s["xp"] >= xp_to_next(s["level"], curve):
        s["xp"] -= xp_to_next(s["level"], curve)
        s["level"] += 1
        leveled += 1
    while s["xp"] < 0:
        if s["level"] <= 1:
            s["xp"] = 0  # floor
            break
        s["level"] -= 1
        s["xp"] += xp_to_next(s["level"], curve)
        leveled -= 1
    return s, leveled


def log_ledger(path: str, stat: str, xp: int, text: str) -> None:
    """Append an XP gain to the ledger (JSONL). Source data for daily summaries and titles."""
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    entry = {
        "ts": prefs.clock().isoformat(timespec="seconds"),
        "stat": stat,
        "xp": xp,
        "text": text,
    }
    with p.open("a", encoding="utf-8") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")


def day_gains(path: str, date: str) -> dict:
    """XP per stat earned on a date (YYYY-MM-DD)."""
    p = Path(path)
    gains: dict = {}
    if not p.exists():
        return gains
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
            gains[e["stat"]] = gains.get(e["stat"], 0) + e["xp"]
    return gains


def day_gains_split(path: str, date: str) -> tuple[int, int]:
    """Split a date's XP into (quests, side activities).

    Ledger text starting with '[Quest:' or '[Calorie settlement]' counts as quest XP.
    """
    p = Path(path)
    quest = side = 0
    if not p.exists():
        return quest, side
    for line in p.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            e = _safe_json(line)
            if e is None:
                continue
        except json.JSONDecodeError:
            continue
        if not (e.get("ts") and prefs.day_of(e["ts"]) == date):
            continue
        t = e.get("text", "")
        if t.startswith("[Quest:") or t.startswith("[Calorie settlement]"):
            quest += e["xp"]
        else:
            side += e["xp"]
    return quest, side


def cumulative_xp(s: dict, curve: dict) -> int:
    """Total XP of a stat (sum of past level requirements + current progress)."""
    total = s.get("xp", 0)
    for lv in range(1, s.get("level", 1)):
        total += xp_to_next(lv, curve)
    return total


def player_level(data: dict, curve: dict, player_curve: dict, bonus: int = 0) -> tuple[int, int, int]:
    """Total XP of all stats (+ demo bonus) -> (player level, progress XP, XP needed for next)."""
    total = sum(cumulative_xp(s, curve) for s in data.values()) + bonus
    level, rest = 1, total
    while True:
        need = round(player_curve["base"] * (level ** player_curve["exponent"]))
        if rest < need:
            return level, rest, need
        rest -= need
        level += 1


def top_unlock_level(cfg: dict) -> int:
    """The highest level any feature, routine, or progression step needs."""
    return max([*cfg.get("unlocks", {}).get("features", {}).values(),
                *(q.get("unlock_level", 1) for q in cfg.get("routines", {}).values()),
                *cfg.get("progression", {}).values()], default=1)


def demo_file(cfg: dict) -> Path:
    return Path(cfg["paths"]["stats_file"]).expanduser().parent / "demo_xp.json"


def demo_xp(cfg: dict) -> tuple[int, str | None]:
    """Special demo XP granted by `python -m processor.demo_xp`: (xp, until ISO) while it lasts, else (0, None).
    It only adds to the player level; stats, the ledger and penalties never see it."""
    try:
        d = json.loads(demo_file(cfg).read_text())
        if prefs.clock() < datetime.fromisoformat(d["until"]):
            return int(d["xp"]), d["until"]
    except (OSError, ValueError, KeyError):
        pass
    return 0, None


def player_level_of(cfg: dict, real: bool = False) -> int:
    """Current player level from config alone, shared by the bot and the reminder (feature gating).
    Includes demo XP; real=True leaves it out (penalties follow the real level, so a demo never costs XP)."""
    lv = 1
    if cfg.get("player_curve"):
        data = load_stats(str(Path(cfg["paths"]["stats_file"]).expanduser()), {})
        lv = player_level(data, cfg["level_curve"], cfg["player_curve"], 0 if real else demo_xp(cfg)[0])[0]
    return lv


def render_status_text(data: dict, stats_cfg: dict, curve: dict,
                       gains: Optional[dict] = None,
                       player_curve: Optional[dict] = None,
                       lang: str = "ko",
                       only: Optional[list] = None,
                       title: Optional[str] = None,
                       demo: tuple = (0, None)) -> str:
    """System-window text for Telegram replies (assumes a monospace <pre>).

    With `only`, prints just those stats (short form for log replies, avoids information overload).
    """
    lines = ["⚔️ S T A T U S", "━━━━━━━━━━━━━━━━━━"]
    if player_curve:
        lv, prog, need = player_level(
            {k: v for k, v in data.items() if k in stats_cfg}, curve, player_curve, demo[0])
        filled = min(10, int(10 * prog / need)) if need else 0
        bar = "█" * filled + "░" * (10 - filled)
        lines.append(f"🧍 PLAYER Lv.{lv:<2} {bar} {prog}/{need}")
        if demo[0]:
            lines.append(f"🎬 Special XP for demo +{demo[0]} (until {demo[1][5:10].replace('-', '/')})")
        if title:
            lines.append(f"🏷 ⟨{title}⟩")
        if only is None:
            lines.append("━━━━━━━━━━━━━━━━━━")
    names = only if only is not None else list(stats_cfg)
    width = max((len(n) for n in names), default=0)
    for name in names:
        cfg = stats_cfg.get(name)
        if cfg is None:
            continue
        s = data.get(name, {"xp": 0, "level": 1})
        if only is None and s["level"] <= 1 and s["xp"] <= 0:
            continue
        need = xp_to_next(s["level"], curve)
        filled = min(10, int(10 * s["xp"] / need)) if need else 0
        bar = "█" * filled + "░" * (10 - filled)
        t_name = name
        pad = t_name.ljust(width)  # pad to align the bars
        lines.append(f"{cfg['emoji']}{pad} Lv.{s['level']:<2} {bar} {s['xp']}/{need}")
    if only is None and lines[-1].startswith("━"):   # new player: no stat has XP yet
        lines.append("No XP yet. Log something you did and a stat appears.")
    if gains:
        lines.append("━━━━━━━━━━━━━━━━━━")
        parts = [f"{stats_cfg[k]['emoji']}+{v}" for k, v in gains.items() if k in stats_cfg]
        lines.append(f"📈 {'Today'} +{sum(gains.values())} XP  {' '.join(parts)}")
    return "\n".join(lines)


def render_status(data: dict, stats_cfg: dict, curve: dict, path: str,
                  lang: str = "ko") -> None:
    """Render the human-readable Status.md in system-window format."""
    stamp = f"_as of {prefs.clock():%Y-%m-%d %H:%M}_"
    lines = ["# ⚔️ STATUS", "", stamp, "", "```"]
    for name, cfg in stats_cfg.items():
        s = data.get(name, {"xp": 0, "level": 1})
        if s["level"] <= 1 and s["xp"] <= 0:
            continue
        need = xp_to_next(s["level"], curve)
        filled = int(10 * s["xp"] / need) if need else 0
        bar = "█" * filled + "░" * (10 - filled)
        lines.append(
            f"{cfg['emoji']} {name:<12} Lv.{s['level']:<2} {bar} {s['xp']}/{need}"
        )
    lines.append("```")
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text("\n".join(lines) + "\n", encoding="utf-8")



if __name__ == "__main__":  # self-test: python -m processor.stats_engine
    _cfg = {"Intelligence": {"base": 10}}
    _xp = {"time_factor_per_hour": 1.0}
    _f = lambda m: compute_xp("Intelligence", 1, m, _cfg, _xp)  # noqa: E731
    assert _f(0) == 10                      # 0 minutes -> base as is
    assert _f(30) < _f(60) < _f(330)        # increases
    assert _f(60) - _f(30) > _f(330) - _f(300)   # diminishing returns
    assert _f(330) < 3 * _f(60)             # 5.5 hours is less than 3x one hour
    _curve = {"type": "power", "base": 100, "exponent": 1.5}
    _d = {}
    apply_xp(_d, "Intelligence", 250, _curve)
    assert _d["Intelligence"]["level"] == 2 and _d["Intelligence"]["xp"] == 150
    apply_xp(_d, "Intelligence", -200, _curve)
    assert _d["Intelligence"] == {"xp": 50, "level": 1}   # back down a level
    print("ok")
