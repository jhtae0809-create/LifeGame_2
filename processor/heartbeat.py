#!/usr/bin/env python3
"""Once-a-day survival check: is the bot alive, did last night's diary run, can the iCloud inbox be read?

The bot stamps heartbeat.json every minute and nightly stamps it after the diary run. This script runs in
its own launchd job (com.jhtae.lifegame2.heartbeat), not in the bot, so it still reports when the bot is down.
Only when something is wrong does it send one Telegram message (with sound) straight through the Bot API.
"""
import json
import logging
import os
import sys
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

BOT_STALE = timedelta(minutes=5)        # the bot stamps every minute
NIGHTLY_STALE = timedelta(hours=26)     # nightly runs once a day at 03:55

log = logging.getLogger("lifegame.heartbeat")


def default_path() -> Path:
    import yaml
    cfg = yaml.safe_load((ROOT / "config.yaml").read_text(encoding="utf-8"))
    return Path(cfg["heartbeat_file"]).expanduser()


def beat(path: Path, who: str, **extra) -> None:
    """Record that `who` (bot / nightly) is alive now. Written to a temp file first so a reader never sees half."""
    p = Path(path)
    try:
        state = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        state = {}
    state[who] = datetime.now().isoformat(timespec="seconds")
    state.update(extra)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, indent=1), encoding="utf-8")
    tmp.replace(p)


def _age(state: dict, who: str, now: datetime) -> timedelta | None:
    try:
        return now - datetime.fromisoformat(state[who])
    except (KeyError, ValueError):
        return None


def _ago(d: timedelta) -> str:
    m = int(d.total_seconds() // 60)
    return f"{m}m ago" if m < 120 else f"{m // 60}h ago"


def report(state: dict, now: datetime) -> tuple[bool, str]:
    """(all ok, message). Pure function: everything is decided here from the stamps."""
    bot_age, night_age = _age(state, "bot", now), _age(state, "nightly", now)
    bot_ok = bot_age is not None and bot_age < BOT_STALE
    night_ok = night_age is not None and night_age < NIGHTLY_STALE
    inbox_ok = bool(state.get("inbox_ok"))
    lines = [
        f"{'✅' if bot_ok else '❌'} Bot " + (f"(last beat {_ago(bot_age)})" if bot_age else "(never seen)"),
        f"{'✅' if night_ok else '❌'} Nightly diary " + (f"(ran {_ago(night_age)})" if night_age else "(never ran)"),
        f"{'✅' if inbox_ok else '⚠️'} iCloud inbox " + ("readable" if inbox_ok else "folder missing or not readable"),
    ]
    ok = bot_ok and night_ok and inbox_ok
    head = "💓 LifeGame daily check — all good" if ok else "🚨 LifeGame daily check — something is down"
    tail = [] if bot_ok else ["", "Bot down: launchctl kickstart -k gui/$(id -u)/com.jhtae.lifegame2.bot"]
    return ok, "\n".join([head, ""] + lines + tail)


def main() -> None:
    from dotenv import load_dotenv
    import httpx
    logging.basicConfig(format="%(asctime)s %(levelname)s %(message)s", level=logging.INFO)
    logging.getLogger("httpx").setLevel(logging.WARNING)   # request URLs contain the bot token
    load_dotenv(ROOT / ".env")
    try:
        state = json.loads(default_path().read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        state = {}
    ok, text = report(state, datetime.now())
    if ok:                                              # silent when all is well; only problems reach Telegram
        log.info("heartbeat ok, nothing sent")
        return
    token, chat = os.getenv("TELEGRAM_BOT_TOKEN"), os.getenv("ALLOWED_CHAT_ID")
    if not token or not chat:
        raise SystemExit("TELEGRAM_BOT_TOKEN / ALLOWED_CHAT_ID missing from .env")
    r = httpx.post(f"https://api.telegram.org/bot{token}/sendMessage",
                   json={"chat_id": chat, "text": text}, timeout=30)
    r.raise_for_status()
    log.info("heartbeat sent (ok=%s)", ok)


if __name__ == "__main__":
    if sys.argv[1:] == ["--self-test"]:
        import tempfile
        now = datetime(2026, 12, 5, 12, 0)
        good = {"bot": "2026-12-05T11:59:00", "nightly": "2026-12-05T03:56:00", "inbox_ok": True}
        ok, msg = report(good, now)
        assert ok and "all good" in msg and "last beat 1m ago" in msg and "ran 8h ago" in msg, msg
        ok, msg = report({**good, "bot": "2026-12-05T09:00:00"}, now)
        assert not ok and "❌ Bot (last beat 3h ago)" in msg and "kickstart" in msg, msg
        ok, msg = report({"bot": "2026-12-05T11:59:00"}, now)
        assert not ok and "never ran" in msg and "⚠️ iCloud inbox" in msg, msg
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "hb.json"
            beat(p, "bot", inbox_ok=True)
            beat(p, "nightly")
            s = json.loads(p.read_text())
            assert set(s) == {"bot", "nightly", "inbox_ok"} and s["inbox_ok"] is True, s
        print("heartbeat self-test OK")
    else:
        main()
