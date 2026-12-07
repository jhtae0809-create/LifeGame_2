"""LifeGame titles + dynamic stats.

titles.json (kept until /reset_game): [{name, ts, reason}]
dynamic_stats.json: {"pending": {stat name: count}, "stats": {stat name: {emoji, base, novice, unlocks}}}

Dynamic stat guard (no stat sprawl):
- even if the classifier suggests new_stat, it only bumps a pending count
- opens after threshold hits (default 2) · at most max_stats dynamic stats (default 4)
Titles (milestones, patterns) are given in one batch at the nightly settlement: the 'title ceremony'.
"""

import json
from pathlib import Path

from processor import prefs

MILESTONES = [5, 10, 20]  # base stat levels that earn a title


# ---------- titles ----------

def load_titles(path: str) -> list[dict]:
    p = Path(path)
    if p.exists():
        return json.loads(p.read_text(encoding="utf-8"))
    return []


def save_titles(path: str, titles: list[dict]) -> None:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(titles, ensure_ascii=False, indent=2), encoding="utf-8")


def has_title(titles: list[dict], name: str) -> bool:
    return any(t["name"] == name for t in titles)


def award(path: str, name: str, reason: str) -> bool:
    """Grant a title. False if already owned."""
    titles = load_titles(path)
    if has_title(titles, name):
        return False
    titles.append({"name": name, "reason": reason,
                   "ts": prefs.clock().isoformat(timespec="seconds")})
    save_titles(path, titles)
    return True


def banner(title: str, bullets: list[str]) -> str:
    """Text effect for title / new stat events."""
    inner = f"✦ ⟨ {title} ⟩ ✦"
    bar = "━" * 18
    lines = [bar, f"  {inner}", bar]
    for b in bullets:
        lines.append(f" ◆ {b}")
    lines.append(bar)
    return "\n".join(lines)


def titles_text(path: str, lang: str = "ko") -> str:
    titles = load_titles(path)
    lines = ["🏆 TITLES", "━━━━━━━━━━━━━━━━━━"]
    if not titles:
        lines.append("No titles earned yet.")
    for t in titles:
        lines.append(f"⟨{t['name']}⟩ — {t['reason']} ({t['ts'][:10]})")
    return "\n".join(lines)


# ---------- dynamic stats ----------

def load_dyn(path: str) -> dict:
    p = Path(path)
    if p.exists():
        return json.loads(p.read_text(encoding="utf-8"))
    return {"pending": {}, "stats": {}}


def save_dyn(path: str, dyn: dict) -> None:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(dyn, ensure_ascii=False, indent=2), encoding="utf-8")


def dynamic_stats_cfg(path: str) -> dict:
    """Active dynamic stats -> stats_cfg shape {name: {emoji, base}}."""
    dyn = load_dyn(path)
    return {name: {"emoji": s["emoji"], "base": s.get("base", 10)}
            for name, s in dyn.get("stats", {}).items()}


def merged_stats(base_cfg: dict, dyn_path: str) -> dict:
    merged = dict(base_cfg)
    merged.update(dynamic_stats_cfg(dyn_path))
    return merged


def note_pending(path: str, name: str) -> int:
    """Count a new_stat suggestion. Returns the current count."""
    dyn = load_dyn(path)
    dyn.setdefault("pending", {})
    dyn["pending"][name] = dyn["pending"].get(name, 0) + 1
    save_dyn(path, dyn)
    return dyn["pending"][name]


def activate_stat(path: str, name: str, emoji: str,
                  novice: str, unlocks: dict) -> None:
    """Open a dynamic stat."""
    dyn = load_dyn(path)
    dyn.setdefault("stats", {})[name] = {
        "emoji": emoji, "base": 10, "novice": novice, "unlocks": unlocks,
        "created": prefs.clock().isoformat(timespec="seconds"),
    }
    dyn.get("pending", {}).pop(name, None)
    save_dyn(path, dyn)


def active_count(path: str) -> int:
    return len(load_dyn(path).get("stats", {}))


def pending_milestones(stats_data: dict, base_cfg: dict, dyn_path: str,
                       titles_path: str) -> list[dict]:
    """Milestones due a title (level reached, no title yet).

    Dynamic stats use the name from their unlock tree, base stats have no name yet (None):
    the LLM names them at the nightly ceremony.
    """
    titles = load_titles(titles_path)
    dyn = load_dyn(dyn_path).get("stats", {})
    out = []
    for stat, s in stats_data.items():
        level = s.get("level", 1)
        if stat in dyn:
            for lv_str, tname in dyn[stat].get("unlocks", {}).items():
                if level >= int(lv_str) and not has_title(titles, tname):
                    out.append({"stat": stat, "level": int(lv_str), "title": tname})
        elif stat in base_cfg:
            for m in MILESTONES:
                if level >= m:
                    marker = f"{stat} Lv.{m}"
                    if not any(t.get("reason", "").startswith(marker) for t in titles):
                        out.append({"stat": stat, "level": m, "title": None})
    return out
