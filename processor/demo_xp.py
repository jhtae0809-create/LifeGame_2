"""Special XP for demo: run before recording a demo so every feature is unlocked.

    python -m processor.demo_xp                # enough XP to reach the top unlock level, for 7 days
    python -m processor.demo_xp --xp 10000 --days 3
    python -m processor.demo_xp --off          # remove it now
    python -m processor.demo_xp --show

It only raises the player level (shown as "🎬 Special XP for demo" in /status). Stats, the XP ledger,
gold you already have, and penalties are untouched, and it disappears by itself when it expires.
"""
import argparse
import json
from datetime import timedelta
from pathlib import Path

import yaml

from processor import prefs, stats_engine

ROOT = Path(__file__).resolve().parent.parent


def needed_for(level: int, real_total: int, player_curve: dict) -> int:
    """Bonus XP that lifts a player with real_total XP to `level`."""
    need = sum(round(player_curve["base"] * (lv ** player_curve["exponent"])) for lv in range(1, level))
    return max(0, need - real_total)


def main() -> None:
    ap = argparse.ArgumentParser(description="Grant time-limited special XP for a demo.")
    ap.add_argument("--xp", type=int, help="bonus XP (default: enough for the top unlock level)")
    ap.add_argument("--days", type=float, default=7)
    ap.add_argument("--off", action="store_true")
    ap.add_argument("--show", action="store_true")
    a = ap.parse_args()
    cfg = yaml.safe_load((ROOT / "config.yaml").read_text(encoding="utf-8"))
    f = stats_engine.demo_file(cfg)
    if a.off:
        f.unlink(missing_ok=True)
    elif not a.show:
        data = stats_engine.load_stats(str(Path(cfg["paths"]["stats_file"]).expanduser()), {})
        real = sum(stats_engine.cumulative_xp(s, cfg["level_curve"]) for s in data.values())
        top = stats_engine.top_unlock_level(cfg)
        xp = a.xp if a.xp is not None else needed_for(top, real, cfg["player_curve"])
        until = (prefs.clock() + timedelta(days=a.days)).replace(microsecond=0)
        f.write_text(json.dumps({"xp": xp, "until": until.isoformat()}))
    xp, until = stats_engine.demo_xp(cfg)
    print(f"Special XP for demo: +{xp} until {until}. Player Lv.{stats_engine.player_level_of(cfg, real=True)} "
          f"-> Lv.{stats_engine.player_level_of(cfg)}" if xp else "No demo XP active.")


if __name__ == "__main__":
    main()
