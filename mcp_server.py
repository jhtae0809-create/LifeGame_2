#!/usr/bin/env python3
"""Read-only MCP server: lets Claude Desktop / Claude Code ask about LifeGame data.

Every tool only reads files under the LifeGame_v2 vault folder; nothing here writes, so the
Obsidian notes can never be changed through it. Registered in .mcp.json (stdio).

Run by hand to check it starts:  .venv/bin/python mcp_server.py --self-test
"""
import json
import re
import sys
from datetime import datetime
from pathlib import Path

import yaml
from mcp.server.mcpserver import MCPServer

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
from processor import ai_usage, inbox  # noqa: E402

CFG = yaml.safe_load((ROOT / "config.yaml").read_text(encoding="utf-8"))
P = {k: Path(v).expanduser() for k, v in CFG["paths"].items()}
_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")

mcp = MCPServer("lifegame")


def _day(date: str) -> str:
    """Today if blank; otherwise must be YYYY-MM-DD (also keeps the path inside the log folders)."""
    if not date:
        return f"{datetime.now():%Y-%m-%d}"
    if not _DATE.fullmatch(date):
        raise ValueError("date must look like 2026-12-04")
    return date


def _read(p: Path, missing: str) -> str:
    return p.read_text(encoding="utf-8") if p.exists() else missing


@mcp.tool()
def status() -> str:
    """Current stat levels, XP, and titles (the rendered status window)."""
    return _read(P["status_file"], "No status file yet.")


@mcp.tool()
def day_log(date: str = "") -> str:
    """Raw Telegram log for a day (what was sent to the bot, and its replies). date: YYYY-MM-DD, blank = today."""
    d = _day(date)
    me = _read(P["log_dir"] / f"{d}.md", f"No log for {d}.")
    bot = P["log_dir"] / f"{d}_bot.md"
    return me + ("\n\n## Bot replies\n\n" + bot.read_text(encoding="utf-8") if bot.exists() else "")


@mcp.tool()
def diary(date: str = "") -> str:
    """The nightly diary note for a day. date: YYYY-MM-DD, blank = today (written at 03:55 the next morning)."""
    d = _day(date)
    return _read(P["dailynotes"] / f"{d}.md", f"No diary for {d}.")


@mcp.tool()
def todo() -> str:
    """Open to-do items with due dates."""
    items = json.loads(_read(Path(CFG["todo_file"]).expanduser(), '{"items": []}'))["items"]
    open_ = sorted((i for i in items if not i.get("done")), key=lambda i: i.get("due") or "9999")
    return "\n".join(f"- {i['title']} (due {i.get('due') or 'none'})" for i in open_) or "Nothing open."


@mcp.tool()
def screen_time(date: str = "") -> str:
    """Minutes per app from the iPhone open/close Shortcuts, plus the last sleep record. date: YYYY-MM-DD."""
    d = _day(date)
    evs = inbox.read_events(str(Path(CFG["events_file"]).expanduser()))
    mins = inbox.app_minutes(evs, d)
    lines = [f"Screen time {d}:"] + ([f"- {a}: {m} min" for a, m in mins.items()] or ["- no app records"])
    s = inbox.last_sleep(evs)
    if s:
        lines.append(f"Last sleep: {s['bed']} -> {s['wake']} ({s['minutes']} min)")
    return "\n".join(lines)


@mcp.tool()
def ai_hours(date: str = "") -> str:
    """Hours of Claude Code work per project on a day (from local session logs). date: YYYY-MM-DD."""
    d = _day(date)
    per = ai_usage.scan(*ai_usage.day_range(datetime.strptime(d, "%Y-%m-%d")))
    return "\n".join([f"AI work {d}:"] + ([f"- {p}: {ai_usage.fmt(m)}" for p, m in per.items()] or ["- none"]))


if __name__ == "__main__":
    if sys.argv[1:] == ["--self-test"]:
        for bad in ("../../etc/passwd", "2026-1-1", "today"):
            try:
                _day(bad)
                raise AssertionError(bad)
            except ValueError:
                pass
        assert _day("") == f"{datetime.now():%Y-%m-%d}"
        for f in (status, todo, day_log, diary, screen_time):
            assert isinstance(f(), str)
        print("mcp self-test OK")
    else:
        mcp.run()
