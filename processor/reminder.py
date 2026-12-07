#!/usr/bin/env python3
"""LifeGame quest nags: a nag message after a deadline passes.

launchd (com.jhtae.lifegame.reminder) runs it every 15 minutes.
For each routine: past the deadline & not done & (60 min cooldown, within nag_max) -> Telegram push.
"""

import logging
import os
import random
import sys
from datetime import datetime, timedelta
from pathlib import Path

import httpx
import yaml
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")
sys.path.insert(0, str(ROOT))

from processor import board, claude_client, nudge, prefs, quests, stats_engine, sudden, titles  # noqa: E402

logging.basicConfig(format="%(asctime)s %(levelname)s %(message)s", level=logging.INFO)
# stop httpx from logging request URLs (which contain the bot token) at INFO
logging.getLogger("httpx").setLevel(logging.WARNING)
log = logging.getLogger("lifegame.reminder")


def _quiet_hours(routines: dict, state: dict, now: datetime) -> bool:
    """True from a bedtime declaration until wake-up (assign time or done): all alerts stop."""
    if "Bedtime" not in routines:
        return False
    latest = None
    for delta in (-1, 0, 1):
        day = f"{now + timedelta(days=delta):%Y-%m-%d}"
        done = state.get(day, {}).get("Bedtime", {}).get("done_at")
        if done:
            ts = datetime.fromisoformat(done)
            if latest is None or ts > latest:
                latest = ts
    if latest is None or now - latest > timedelta(hours=10):
        return False
    wake = routines.get("Wake-up", {})
    if wake:
        h, m = map(int, wake.get("assign", "09:00").split(":"))
        # the wake-up time *after* the bedtime declaration: with today's 09:00, an 11 PM declaration could not start quiet hours
        wake_at = latest.replace(hour=h, minute=m, second=0, microsecond=0)
        if wake_at <= latest:
            wake_at += timedelta(days=1)
        if now >= wake_at:
            return False
        wake_day = f"{quests.nearest_deadline(wake['deadline'], now):%Y-%m-%d}"
        if "done_at" in state.get(wake_day, {}).get("Wake-up", {}):
            return False
    return True


def _nudge_due(cfg: dict, routines: dict, state: dict, now: datetime,
               sent_brief: bool) -> bool:
    """Send this hour's check-in? Once an hour, active hours only, skipped while asleep or right after a log."""
    ncfg = cfg.get("nudge")
    hour_key = f"{now:%Y-%m-%dT%H}"
    if not ncfg or state.get("_nudged") == hour_key:
        return False
    state["_nudged"] = hour_key          # this hour is used up even if skipped: no retry in the same hour
    h0, h1 = ncfg.get("hours", [9, 24])
    if not (h0 <= now.hour < h1) or sent_brief or _quiet_hours(routines, state, now):
        return False
    log_file = Path(cfg["paths"]["log_dir"]).expanduser() / f"{prefs.day_of(now)}.md"
    recent = ncfg.get("skip_if_logged_within_min", 45) * 60
    return not (log_file.exists() and now.timestamp() - log_file.stat().st_mtime < recent)


def main() -> None:
    with open(ROOT / "config.yaml", encoding="utf-8") as f:
        cfg = yaml.safe_load(f)
    routines = cfg.get("routines", {})
    if not routines:
        return
    now = datetime.now()
    # vacation mode: settlement, nags, warnings, and sudden quests all pause
    if prefs.is_paused(str(Path(cfg["settings_file"]).expanduser()), now):
        log.info("vacation mode: reminder paused")
        return
    state_file = str(Path(cfg["quest_state_file"]).expanduser())
    state = quests.load_state(state_file)
    lang = prefs.lang(str(Path(cfg["settings_file"]).expanduser()))
    token = os.getenv("TELEGRAM_BOT_TOKEN")
    chat_id = os.getenv("ALLOWED_CHAT_ID")
    if not token or not chat_id:
        log.warning("no Telegram token/chat_id: exiting")
        return
    prog = cfg.get("progression", {})
    level = stats_engine.player_level_of(cfg)
    penalties_on = stats_engine.player_level_of(cfg, real=True) >= prog.get("penalties_from", 1)  # demo XP never costs XP

    def drop_msg(remember_key: str) -> None:
        """Delete a remembered message (stale countdowns, unread check-ins)."""
        old = state.get("_msgs", {}).pop(remember_key, None)
        if old:
            try:
                httpx.post(f"https://api.telegram.org/bot{token}/deleteMessage",
                           json={"chat_id": chat_id, "message_id": old}, timeout=30)
            except Exception:  # noqa: BLE001  deletes fail after 48h etc.; ignore
                pass

    def send(msg: str, remember_key: str = "") -> None:
        """Send. With remember_key, delete the previous message with the same key
        so only the latest alert stays in the chat (it still notifies every time)."""
        r = httpx.post(f"https://api.telegram.org/bot{token}/sendMessage",
                       json={"chat_id": chat_id, "text": msg}, timeout=30)
        r.raise_for_status()
        if remember_key:
            drop_msg(remember_key)
            state.setdefault("_msgs", {})[remember_key] = r.json()["result"]["message_id"]

    # hourly check-in: not a quest, so before the level gate (the morning briefing is sent by the bot)
    if _nudge_due(cfg, routines, state, now, sent_brief=False):
        send(nudge.pick(now.hour, lang), "nudge")
        log.info("hourly check-in sent")
    quests.save_state(state_file, state)

    if level < prog.get("quests_from", 1):
        # Lv.1-3 zero-pressure zone: no quest assign, settle, nag, or sudden quest
        log.info("Lv.%d: quests not active yet, reminder skipped", level)
        return
    # routines not unlocked yet are left out entirely
    routines = {n: q for n, q in routines.items()
                if q.get("unlock_level", 1) <= level}
    if not routines:
        return
    # quiet after bedtime: nothing is sent until wake-up
    if _quiet_hours(routines, state, now):
        log.info("quiet hours after bedtime: reminder paused")
        return

    stats_cfg = titles.merged_stats(
        cfg["stats"], str(Path(cfg["dynamic_stats_file"]).expanduser()))
    warn_cfg = cfg.get("warnings", {})
    sent = 0
    for name, qcfg in routines.items():
        # 0) early warnings: countdown before reward drop / fail / deadline
        for w in quests.pending_warnings(name, qcfg, state, warn_cfg):
            send(quests.warning_message(name, qcfg, w, lang), f"warn:{name}")
            sent += 1
            log.info("warning: %s %s (%d min left)", name, w["kind"], w["minutes_left"])
        # 1) assign time reached -> push the new quest
        if quests.should_assign(name, qcfg, state):
            send(quests.assign_message(name, qcfg, lang))
            quests.record_assign(name, qcfg, state)
            sent += 1
            log.info("quest assigned: %s", name)
        # 2) tier quest past its limit -> record the auto-fail + penalty
        if quests.should_fail(name, qcfg, state):
            result = quests.mark_failed(name, qcfg, state, penalties_on=penalties_on)
            # save first: if sending dies on a network error, a rerun must not deduct twice
            quests.save_state(state_file, state)
            sf = str(Path(cfg["paths"]["stats_file"]).expanduser())
            data = stats_engine.load_stats(sf, stats_cfg)
            stats_engine.apply_xp(data, qcfg["stat"], result["xp_delta"],
                                  cfg["level_curve"])
            stats_engine.save_stats(sf, data)
            stats_engine.log_ledger(
                str(Path(cfg["paths"]["ledger_file"]).expanduser()),
                qcfg["stat"], result["xp_delta"], f"[Quest:{name}] auto-fail")
            stats_engine.render_status(
                data, stats_cfg, cfg["level_curve"],
                str(Path(cfg["paths"]["status_file"]).expanduser()), lang)
            send(quests.settle_message(name, qcfg, result, stats_cfg, lang))
            drop_msg(f"warn:{name}")
            sent += 1
            log.info("auto-fail: %s", name)
        # 2-b) close a deadline-type round quietly: 0 penalty, no message.
        #      (fixes nags running into the next day after the deadline)
        if quests.should_expire(name, qcfg, state):
            quests.mark_failed(name, qcfg, state, penalties_on=False)
            quests.save_state(state_file, state)
            drop_msg(f"warn:{name}")
            drop_msg(f"nag:{name}")
            sent += 1
            log.info("round closed quietly (no penalty): %s", name)
            continue
        # 3) past the deadline & not done -> nag (non-tier quests only)
        if quests.should_nag(name, qcfg, state):
            send(quests.nag_message(name, qcfg, lang=lang), f"nag:{name}")
            quests.record_nag(name, qcfg, state)
            sent += 1
            log.info("nag sent: %s", name)
    if sent:
        quests.save_state(state_file, state)

    # 4) sudden quests: random offers during active hours (daily cap + minimum gap + only after wake-up)
    scfg = cfg.get("sudden")
    if scfg:
        now = datetime.now()
        date = f"{now:%Y-%m-%d}"
        h0, h1 = scfg.get("active_hours", [9, 22])
        pool_file = str(Path(scfg["pool_file"]).expanduser())
        pool = sudden.load_pool(pool_file)
        window = scfg.get("accept_window_min", 15)
        # clean up offers past the accept window: if nothing was accepted, delete the message from the chat
        board_file = str(Path(cfg["board_file"]).expanduser())
        brd = board.load_board(board_file)
        offers = brd.get("sudden_offers", {})
        for oid, o in list(offers.items()):
            if not isinstance(o, dict) or now - datetime.fromisoformat(o["ts"]) <= timedelta(minutes=window):
                continue
            if o.get("mid") and not any(x.get("accepted") for x in o["items"]):
                httpx.post(f"https://api.telegram.org/bot{token}/deleteMessage",
                           json={"chat_id": chat_id, "message_id": o["mid"]}, timeout=30)
            del offers[oid]
        board.save_board(board_file, brd)
        # with a wake-up routine, no sudden quests before today's wake-up is done
        awake = True
        if "Wake-up" in routines:
            wake_day = f"{quests.nearest_deadline(routines['Wake-up']['deadline'], now):%Y-%m-%d}"
            awake = "done_at" in state.get(wake_day, {}).get("Wake-up", {})
        if (h0 <= now.hour < h1 and awake
                and sudden.offers_today(pool, date) < scfg.get("max_per_day", 3)
                and sudden.gap_ok(pool, now, scfg.get("min_gap_hours", 2))
                and random.random() < scfg.get("offer_probability", 0.08)):
            items = sudden.make_offer(pool, now)
            if items:
                sudden.save_pool(pool_file, pool)
                oid = f"{now:%H%M%S}"
                mult = scfg.get("xp_multiplier", 2)
                msg = sudden.offer_message(items, mult, board.DIFF_XP, window, lang=lang)
                buttons = [[{
                    "text": f"{'Accept'} · {x['title']} ({x['difficulty']})",
                    "callback_data": f"sq|{oid}|{i}",
                }] for i, x in enumerate(items)]
                r = httpx.post(
                    f"https://api.telegram.org/bot{token}/sendMessage",
                    json={"chat_id": chat_id, "text": msg,
                          "reply_markup": {"inline_keyboard": buttons}},
                    timeout=30,
                )
                r.raise_for_status()
                # store the offer on the board (time, message id) -> the bot callback checks acceptance; expired ones are deleted above
                brd = board.load_board(board_file)
                brd.setdefault("sudden_offers", {})[oid] = {
                    "items": items, "ts": now.isoformat(timespec="seconds"),
                    "mid": r.json()["result"]["message_id"]}
                board.save_board(board_file, brd)
                log.info("sudden quest offered: %s", [x["title"] for x in items])


if __name__ == "__main__":
    main()
