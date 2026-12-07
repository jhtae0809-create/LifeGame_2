#!/usr/bin/env python3
"""LifeGame nightly diary batch.

Today's log + XP ledger -> Claude (Sonnet) writes the diary -> upsert the Dailynotes marker block
-> push the diary to Telegram.

Run: python processor/nightly.py [YYYY-MM-DD]   (default: today)
launchd (com.jhtae.lifegame.nightly) runs it every night.
Idempotent: rerunning the same day only replaces the marker block.
"""

import logging
import os
import sys
from datetime import datetime, timedelta
from pathlib import Path

import httpx
import yaml
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")
sys.path.insert(0, str(ROOT))

from processor import (  # noqa: E402
    ai_usage, board, calendar_feed, claude_client, nutrition, plan_actual, prefs, quests, screentime, stats_engine,
    titles,
)

logging.basicConfig(format="%(asctime)s %(levelname)s %(message)s", level=logging.INFO)
# stop httpx from logging request URLs (which contain the bot token) at INFO
logging.getLogger("httpx").setLevel(logging.WARNING)
log = logging.getLogger("lifegame.nightly")

MARK_START = "<!-- lifegame:diary:start -->"
MARK_END = "<!-- lifegame:diary:end -->"


def load_config() -> dict:
    with open(ROOT / "config.yaml", encoding="utf-8") as f:
        return yaml.safe_load(f)


def _entries(raw: str) -> list[str]:
    """List of '- HH:MM content' entries. Indented next lines are joined to the same entry.

    (fixes multi-line day reports being cut to their first line)
    """
    out: list[str] = []
    for line in raw.splitlines():
        if line.startswith("- "):
            out.append(line)
        elif line.strip() and not line.startswith("#") and out:
            # an indented line or an unindented continuation both belong to the previous entry
            out[-1] += " / " + line.strip()
    return out


def read_log(log_dir: Path, date: str) -> str:
    """Log entries for a date (user and bot, sorted by time). Empty string if none."""
    lines = []
    
    user_p = log_dir / f"{date}.md"
    if user_p.exists():
        lines.extend(_entries(user_p.read_text(encoding="utf-8")))
        
    bot_p = log_dir / f"{date}_bot.md"
    if bot_p.exists():
        bot_lines = _entries(bot_p.read_text(encoding="utf-8"))
        # We need to insert [Bot] right after the time: '- HH:MM content' -> '- HH:MM [Bot] content'
        bot_lines = [l[:8] + "[Bot] " + l[8:] if len(l) >= 8 else l for l in bot_lines]
        lines.extend(bot_lines)
        
    if not lines:
        return ""
        
    # "- HH:MM content" in logical-day order: entries before 04:00 (written after midnight) go last
    lines.sort(key=lambda x: (x[2:4] < f"{prefs.DAY_START_HOUR:02d}", x[2:7]))
    return "\n".join(lines)


def xp_summary_text(gains: dict, stats_cfg: dict, lang: str = "ko") -> str:
    gains = {k: v for k, v in gains.items() if v and k in stats_cfg}   # 0-XP logs leave no line
    if not gains:
        return ""
    parts = [f"{stats_cfg[k]['emoji']} {k} +{v}XP" for k, v in gains.items()]
    return " · ".join(parts) + f"  ({sum(gains.values())} XP total)"


def ai_line(date: str, scan=None, app_events=None) -> str:
    """AI time for a logical day (04:00 to 04:00): Claude Code per project + the Claude app on screen per device.

    e.g. 'Claude Code 3h 10m (LifeGame_v2 2h 40m, …) · Claude app 1h 05m (Mac 50m, iPhone 15m)'
    The Mac Claude app also holds the Code tab, so the two can overlap.
    """
    d0 = datetime.fromisoformat(date) + timedelta(hours=prefs.DAY_START_HOUR)
    d1 = d0 + timedelta(days=1)
    per = (scan or ai_usage.scan)(d0, d1)
    per = {k: v for k, v in sorted(per.items(), key=lambda x: -x[1]) if v >= 1}
    parts = []
    if per:
        parts.append(f"Claude Code {ai_usage.fmt(sum(per.values()))} ("
                     + ", ".join(f"{k} {ai_usage.fmt(v)}" for k, v in per.items()) + ")")
    if app_events is None:
        try:
            app_events = screentime.events(screentime.since_for(d0))
        except OSError:   # no Full Disk Access yet: the diary still gets the Claude Code part
            app_events = []
    dev = {k: v for k, v in screentime.focus_minutes(app_events, "Claude", d0, d1).items() if v >= 1}
    if dev:
        parts.append(f"Claude app {ai_usage.fmt(sum(dev.values()))} ("
                     + ", ".join(f"{k} {ai_usage.fmt(v)}" for k, v in sorted(dev.items(), key=lambda x: -x[1])) + ")")
    return " · ".join(parts)


def screen_line(date: str, app_events=None) -> str:
    """Screen time of a logical day, top 3 apps per device: 'Screen time: iPhone 3h 10m (…) · Mac 5h 02m (…)'."""
    d0 = datetime.fromisoformat(date) + timedelta(hours=prefs.DAY_START_HOUR)
    d1 = d0 + timedelta(days=1)
    if app_events is None:
        try:
            app_events = screentime.events(screentime.since_for(d0))
        except OSError:   # no Full Disk Access: the diary just has no screen time line
            return ""
    pa = screentime.per_app(app_events, d0, d1)
    parts = []
    for dev in ("iPhone", "Mac"):
        apps = {a: m for a, m in pa.get(dev, {}).items() if m >= 1}
        if not apps:
            continue
        top = ", ".join(f"{a} {ai_usage.fmt(m)}" for a, m in list(apps.items())[:3])
        last = max(e["at"] for e in app_events if e.get("device") == dev)
        sync = f"; synced up to {last[11:16]}" if dev not in screentime.LIVE and last < d1.isoformat() else ""
        parts.append(f"{dev} {ai_usage.fmt(sum(apps.values()))} ({top}{sync})")
    return "Screen time: " + " · ".join(parts) if parts else ""


def build_block(date: str, diary: str, xp_line: str, lang: str = "ko", ai: str = "", screen: str = "") -> str:
    body = [MARK_START, "## 🎮 LifeGame Diary", ""]
    if xp_line:
        body += [f"> 📈 {xp_line}", ""]
    if ai:
        body += [f"> 🤖 {ai}", ""]
    if screen:
        body += [f"> 📱 {screen}", ""]
    body += [diary, MARK_END]
    return "\n".join(body)


def write_day(date: str, cfg: dict, stats_cfg: dict, lang: str = "ko") -> tuple[str, str]:
    """Write one logical day's diary into Dailynotes (idempotent). Returns (diary, plan-vs-actual table).

    Shared by the nightly batch and /diary, so both produce the same block. Raises ValueError with no log.
    """
    paths = cfg["paths"]
    log_text = read_log(Path(paths["log_dir"]).expanduser(), date)
    if not log_text:
        raise ValueError(f"There are no entries for {date}.")
    ledger = str(Path(paths["ledger_file"]).expanduser())
    gains = stats_engine.day_gains(ledger, date)
    xp_line = xp_summary_text(gains, stats_cfg, lang)
    q, side = stats_engine.day_gains_split(ledger, date)
    if xp_line and (q or side):
        xp_line += f" — quests {q:+} / side {side:+}"

    # plan vs actual: the table (with event titles) goes only to the note and Telegram, the AI gets one line of numbers
    pva_rows = []
    if calendar_feed.urls():
        try:
            events = calendar_feed.week(datetime.fromisoformat(date).date(), 2)
            pva_rows = plan_actual.for_day(date, events, cfg, datetime.now(), lang)
        except Exception:
            log.exception("plan vs actual failed; diary continues")
    pva_table = plan_actual.render(pva_rows, lang) if pva_rows else ""
    pva_num = plan_actual.numbers(pva_rows, lang)

    ai = ai_line(date)
    screen = screen_line(date)
    diary = claude_client.write_diary(date, log_text, "\n".join(filter(None, [xp_line, pva_num, ai, screen])),
                                      cfg["diary"]["model"])
    pva_md = ("### 🗓 Plan vs actual" + f"\n```\n{pva_table}\n```"
              if pva_table else "")
    block = build_block(date, diary + (f"\n\n{pva_md}" if pva_md else ""), xp_line, lang, ai, screen)
    path = upsert_dailynote(Path(paths["dailynotes"]).expanduser(), date, block)
    log.info("diary saved: %s", path)
    return diary, pva_table


def upsert_dailynote(dailynotes: Path, date: str, block: str) -> Path:
    """Upsert the diary block in the daily note. Never touches anything outside the markers."""
    path = dailynotes / f"{date}.md"
    if path.exists():
        content = path.read_text(encoding="utf-8")
        if MARK_START in content and MARK_END in content:
            pre = content.split(MARK_START)[0].rstrip("\n")
            post = content.split(MARK_END, 1)[1].lstrip("\n")
            content = pre + "\n\n" + block + ("\n\n" + post if post.strip() else "\n")
        else:
            content = content.rstrip("\n") + "\n\n" + block + "\n"
    else:
        template = dailynotes / "DailyTemplate.md"
        if template.exists():
            content = template.read_text(encoding="utf-8").replace("{{date}}", date)
            content = content.rstrip("\n") + "\n\n" + block + "\n"
        else:
            content = f"---\ndate: {date}\n---\n\n{block}\n"
    path.write_text(content, encoding="utf-8")
    return path


def read_diary(dailynotes: Path, date: str) -> str:
    """The saved diary block for a date (without the markers), or '' if there is none."""
    path = dailynotes / f"{date}.md"
    if not path.exists():
        return ""
    content = path.read_text(encoding="utf-8")
    if MARK_START not in content or MARK_END not in content:
        return ""
    return content.split(MARK_START, 1)[1].split(MARK_END, 1)[0].strip()


def parse_date(arg: str, today: str) -> "str | None":
    """'2026/12/5', '2026-12-05', '12/5', 'yesterday', 'today' -> 'YYYY-MM-DD'. None if it is not a date."""
    import re
    t = datetime.fromisoformat(today).date()
    a = arg.strip().lower()
    if a in ("today", "오늘"):
        return today
    if a in ("yesterday", "어제"):
        return f"{t - timedelta(days=1):%Y-%m-%d}"
    m = re.fullmatch(r"(?:(\d{4})[/.-])?(\d{1,2})[/.-](\d{1,2})", a)
    if not m:
        return None
    y, mo, d = int(m[1] or t.year), int(m[2]), int(m[3])
    try:
        got = datetime(y, mo, d).date()
    except ValueError:
        return None
    if not m[1] and got > t:   # "12/30" typed in January means last December
        got = got.replace(year=y - 1)
    return f"{got:%Y-%m-%d}"


def push_telegram(text: str) -> None:
    token = os.getenv("TELEGRAM_BOT_TOKEN")
    chat_id = os.getenv("ALLOWED_CHAT_ID")
    if not token or not chat_id:
        log.warning("no Telegram token/chat_id: push skipped")
        return
    r = httpx.post(
        f"https://api.telegram.org/bot{token}/sendMessage",
        json={"chat_id": chat_id, "text": text,
              "disable_notification": True},   # sent at 03:55: don't wake anyone up
        timeout=30,
    )
    r.raise_for_status()


def settle_calories(cfg: dict, date: str, lang: str = "ko") -> str:
    """Bulking calorie settlement (once a day, idempotent via quests.json). Returns the message or ''."""
    ncfg = cfg.get("nutrition")
    if not ncfg:
        return ""
    cal_file = str(Path(cfg["calorie_file"]).expanduser())
    items = nutrition.day_items(cal_file, date)
    if not items:
        return ""  # no food logged at all -> no settlement (no penalty for a missing log)

    state_file = str(Path(cfg["quest_state_file"]).expanduser())
    state = quests.load_state(state_file)
    day_state = state.setdefault(date, {})
    if "calorie_settlement" in day_state:
        return ""  # already settled

    total = sum(e.get("kcal", 0) for e in items)
    result = nutrition.settle_day(total, ncfg)
    # before penalties unlock (zero-pressure zone) a shortfall costs nothing, same rule as routine quests
    if stats_engine.player_level_of(cfg, real=True) < cfg.get("progression", {}).get("penalties_from", 1):
        result["xp_delta"] = max(0, result["xp_delta"])
    day_state["calorie_settlement"] = {"total": total, **result,
                            "done_at": datetime.now().isoformat(timespec="seconds")}
    quests.save_state(state_file, state)

    stats_cfg = cfg["stats"]
    sf = str(Path(cfg["paths"]["stats_file"]).expanduser())
    data = stats_engine.load_stats(sf, stats_cfg)
    stats_engine.apply_xp(data, ncfg["stat"], result["xp_delta"], cfg["level_curve"])
    stats_engine.save_stats(sf, data)
    stats_engine.log_ledger(str(Path(cfg["paths"]["ledger_file"]).expanduser()),
                            ncfg["stat"], result["xp_delta"],
                            f"[Calorie settlement] {total}kcal")
    stats_engine.render_status(data, stats_cfg, cfg["level_curve"],
                               str(Path(cfg["paths"]["status_file"]).expanduser()),
                               lang)
    return nutrition.settle_message(total, result, ncfg, stats_cfg, lang)


def title_ceremony(cfg: dict, stats_cfg: dict, date: str, lang: str = "ko") -> str:
    """Nightly title ceremony: name milestones + judge pattern titles. Returns push text or ''."""
    titles_file = str(Path(cfg["titles_file"]).expanduser())
    dyn_file = str(Path(cfg["dynamic_stats_file"]).expanduser())
    sf = str(Path(cfg["paths"]["stats_file"]).expanduser())
    data = stats_engine.load_stats(sf, stats_cfg)
    pending = titles.pending_milestones(data, cfg["stats"], dyn_file, titles_file)

    gains = stats_engine.day_gains(
        str(Path(cfg["paths"]["ledger_file"]).expanduser()), date)
    summary = " · ".join(f"{k} +{v}XP" for k, v in gains.items()) or "(no activity)"  # LLM input
    if not pending and not gains:
        return ""

    existing = [t["name"] for t in titles.load_titles(titles_file)]
    try:
        ceremony = claude_client.name_titles(
            pending, summary, existing, cfg["classify"]["model"])
    except Exception as e:  # noqa: BLE001
        log.warning("title ceremony failed: %s", e)
        return ""

    msgs = []
    for t in ceremony.milestone_titles:
        if titles.award(titles_file, t.title, f"{t.stat} Lv.{t.level} reached"):
            msgs.append(titles.banner(t.title, [
                f"Title earned: ⟨{t.title}⟩",
                f"For reaching {t.stat} Lv.{t.level}",
            ]))
    # pattern titles at most once a week, so similar titles don't pile up daily (milestone reasons end in 'reached')
    last_pattern = max((t["ts"] for t in titles.load_titles(titles_file)
                        if not t["reason"].endswith("reached")), default="")
    pattern_ok = last_pattern[:10] <= f"{datetime.fromisoformat(date) - timedelta(days=7):%Y-%m-%d}"
    if ceremony.pattern_title and pattern_ok:
        if titles.award(titles_file, ceremony.pattern_title,
                        ceremony.pattern_reason or f"{date} behavior pattern"):
            msgs.append(titles.banner(ceremony.pattern_title, [
                f"Title earned: ⟨{ceremony.pattern_title}⟩",
                ceremony.pattern_reason or "For today's behaviour pattern",
            ]))
    if not msgs:
        return ""
    return "🏆 Title ceremony" \
        + "\n" + "\n\n".join(msgs)


def settle_weekly(cfg: dict, stats_cfg: dict, date: str, lang: str = "ko") -> str:
    """Sunday-night weekly quest settlement. Open required quests = penalty (half the reward)."""
    day = datetime.fromisoformat(date)
    if day.weekday() != 6:
        return ""
    bf = str(Path(cfg["board_file"]).expanduser())
    brd = board.load_board(bf)
    week = board.week_key(day)
    qs = board.weekly_list(brd, week)
    if not qs:
        return ""
    failed_req, skipped = board.settle_week(brd, week)
    board.save_board(bf, brd)

    penalty_total = 0
    sf = str(Path(cfg["paths"]["stats_file"]).expanduser())
    data = stats_engine.load_stats(sf, stats_cfg)
    for q in failed_req:
        pen = -round(q["xp"] / 2)
        stats_engine.apply_xp(data, q["stat"], pen, cfg["level_curve"])
        stats_engine.log_ledger(
            str(Path(cfg["paths"]["ledger_file"]).expanduser()),
            q["stat"], pen, f"[Quest:weekly fail] {q['title']}")
        penalty_total += pen
    if failed_req:
        stats_engine.save_stats(sf, data)
        stats_engine.render_status(data, stats_cfg, cfg["level_curve"],
                                   str(Path(cfg["paths"]["status_file"]).expanduser()),
                                   lang)
    done = [q for q in qs if q["status"] == "done"]
    lines = [f"🗓 Weekly quest settlement ({week}) — {len(done)}/{len(qs)} done"]
    if failed_req:
        names = ", ".join(q["title"] for q in failed_req)
        lines.append(f"⚠️ Required failed: {names} (penalty {penalty_total}XP)")
    if skipped:
        names = ", ".join(q["title"] for q in skipped)
        lines.append(f"－ Optional skipped: {names}")
    lines.append("Register next week's quests — /weekly item(required); item")
    return "\n".join(lines)


def main() -> None:
    # if the Mac slept through 03:55 and wakes up (e.g. 04:02), it still closes the day that just ended.
    # shortcut: waking after 16:00 picks that day; if that ever happens, store the last closed day in state.
    date = sys.argv[1] if len(sys.argv) > 1 else prefs.day_of(datetime.now() - timedelta(hours=12))
    cfg = load_config()
    paths = cfg["paths"]
    stats_cfg = titles.merged_stats(
        cfg["stats"], str(Path(cfg["dynamic_stats_file"]).expanduser()))
    lang = prefs.lang(str(Path(cfg["settings_file"]).expanduser()))

    log_text = read_log(Path(paths["log_dir"]).expanduser(), date)
    if not log_text:
        log.info("%s no log: diary skipped", date)
        return

    # bulking calorie settlement (before the diary, so its XP is in today's summary)
    # vacation mode: calorie settlement and daily quest fails pause (diary and views keep working)
    paused = prefs.is_paused(str(Path(cfg["settings_file"]).expanduser()))
    if paused:
        log.info("vacation mode: penalty settlements skipped")

    cal_msg = None if paused else settle_calories(cfg, date, lang)
    if cal_msg:
        log.info("calorie settlement done")

    # close daily quests: open -> failed
    daily_msg = ""
    brd = board.load_board(str(Path(cfg["board_file"]).expanduser()))
    day_quests = board.daily_list(brd, date)
    if day_quests and not paused:
        failed = board.fail_expired(brd, date)
        board.save_board(str(Path(cfg["board_file"]).expanduser()), brd)
        done = [q for q in day_quests if q["status"] == "done"]
        parts = [f"{len(done)}/{len(day_quests)} done"]
        if failed:
            names = ", ".join(q["title"] for q in failed)
            parts.append(f"failed: {names}")
        daily_msg = "📌 Daily quest settlement — " + " · ".join(parts)
        log.info("daily quests closed: %s", parts)

    diary, pva_table = write_day(date, cfg, stats_cfg, lang)

    push = f"🌙 Diary for {date} has been recorded." + f"\n\n{diary}"
    if pva_table:
        push += "\n\n🗓 Plan vs actual\n" + pva_table
    if daily_msg:
        push = f"{daily_msg}\n\n{push}"
    if cal_msg:
        push = f"{cal_msg}\n\n{push}"

    # title ceremony + weekly settlement (Sunday)
    ceremony_msg = title_ceremony(cfg, stats_cfg, date, lang)
    if ceremony_msg:
        push += f"\n\n{ceremony_msg}"
    weekly_msg = settle_weekly(cfg, stats_cfg, date, lang)
    if weekly_msg:
        push += f"\n\n{weekly_msg}"

    # remind open main quests
    brd2 = board.load_board(str(Path(cfg["board_file"]).expanduser()))
    mains = [q["title"] for q in board.main_list(brd2) if q["status"] == "open"]
    if mains:
        names = " · ".join(m for m in mains)
        push += (f"\n\n⭐ Main quests in progress: {names}"
            "\nConsider registering tomorrow's steps with /plan.")

    # wallet (gold, items)
    wallet = board.load_wallet(str(Path(cfg["wallet_file"]).expanduser()))
    items = wallet.get("items", {})
    item_txt = (" · ".join(f"{k}×{v}" for k, v in items.items())
                if items else "none")
    push += f"\n\n💰 Gold {wallet.get('gold', 0):,}G · items: {item_txt}"


    # tomorrow's routines + ask for to-dos
    level = stats_engine.player_level_of(cfg)
    routines = {n: q for n, q in cfg.get("routines", {}).items()
                if q.get("unlock_level", 1) <= level}
    if routines:
        qline = " · ".join(
            f"{q.get('emoji', '')}{n} {q['deadline']}"
            for n, q in routines.items()
        )
        push += (f"\n\n📋 Tomorrow's routines: {qline}\n"
            "Anything for tomorrow? — /plan groceries tomorrow")
    push_telegram(push)
    log.info("Telegram push done")


if __name__ == "__main__":
    main()
    from processor import heartbeat
    heartbeat.beat(heartbeat.default_path(), "nightly")   # only after a clean run, so a crash shows up in the daily check
