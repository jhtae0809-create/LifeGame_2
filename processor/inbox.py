"""Logs outside data events (iPhone Shortcuts, /test_ demo commands).

Math happens here (deterministic). Applying it to the game (quests, XP) is the bot's job.
Outside text such as shop names is never sent to the LLM, so there is no prompt-injection path at all.
"""
import json
import re
from datetime import datetime, timedelta
from pathlib import Path

from processor import prefs

_HHMM = re.compile(r"^([01]?\d|2[0-3]):([0-5]\d)$")


def parse_hhmm(s: str) -> tuple[int, int]:
    m = _HHMM.match(s.strip())
    if not m:
        raise ValueError(f"Time must be HH:MM: {s!r}")
    return int(m.group(1)), int(m.group(2))


def sleep_times(bed: str, wake: str, now: datetime) -> tuple[datetime, datetime, int]:
    """Bed and wake HH:MM -> (bed time, wake time, minutes asleep). Wake is the latest such time before now."""
    wh, wm = parse_hhmm(wake)
    bh, bm = parse_hhmm(bed)
    w = now.replace(hour=wh, minute=wm, second=0, microsecond=0)
    if w > now:
        w -= timedelta(days=1)
    b = w.replace(hour=bh, minute=bm)
    if b >= w:
        b -= timedelta(days=1)
    return b, w, int((w - b).total_seconds() // 60)


def seen(path: str, kind: str, key: str) -> bool:
    """Was this event (kind+key) already logged? A Shortcut firing twice counts once."""
    p = Path(path)
    if not p.exists():
        return False
    for line in p.read_text(encoding="utf-8").splitlines():
        try:
            e = json.loads(line)
        except json.JSONDecodeError:
            continue
        if e.get("kind") == kind and e.get("key") == key:
            return True
    return False


def log_event(path: str, kind: str, key: str, data: dict, source: str) -> dict:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    entry = {"ts": prefs.clock().isoformat(timespec="seconds"), "kind": kind,
             "key": key, "source": source, **data}
    with p.open("a", encoding="utf-8") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")
    return entry


def read_events(path: str) -> list[dict]:
    p = Path(path)
    if not p.exists():
        return []
    out = []
    for line in p.read_text(encoding="utf-8").splitlines():
        try:
            out.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return out


def pay_key(shop: str, amount: int, at: datetime) -> str:
    # shortcut: Apple Pay has no transaction id, so dedupe by shop+amount+minute. Two identical payments in one minute count once
    return f"{shop}|{amount}|{at:%Y-%m-%d %H:%M}"


# ---- iCloud inbox: files that iPhone Shortcuts drop into iCloud Drive/LifeGame/inbox ----
MAX_DROP_BYTES = 2000
_SAFE = re.compile(r"[^\w .&'()+\-]", re.UNICODE)


def _name(s, cap: int) -> str:
    """Outside text (app or shop name): printable, capped. It is only ever stored and shown, never sent to the AI."""
    s = " ".join(_SAFE.sub(" ", str(s or "")).split())[:cap]
    if not s:
        raise ValueError("empty name")
    return s


def _when(v, fallback: datetime) -> datetime:
    """'2026-12-04T16:30:00+09:00' (Shortcuts ISO 8601), '2026-12-04 16:30', or 'HH:MM' today -> local naive time."""
    if not v:
        return fallback
    v = str(v).strip()
    if _HHMM.match(v):
        h, m = parse_hhmm(v)
        return fallback.replace(hour=h, minute=m, second=0, microsecond=0)
    t = datetime.fromisoformat(v)
    return t.astimezone().replace(tzinfo=None) if t.tzinfo else t


def parse_drop(raw: bytes, file_time: datetime) -> dict:
    """One inbox file -> a validated event. Raises ValueError for anything malformed (the file goes to bad/).

    {"kind": "sleep", "bed": "01:10", "wake": "07:42"}
    {"kind": "app", "app": "Instagram", "event": "open"|"close", "at": optional time}
    {"kind": "pay", "amount": "₩5,500" or 5500, "shop": "Starbucks"}
    """
    if len(raw) > MAX_DROP_BYTES:
        raise ValueError("file too big")
    try:
        d = json.loads(raw.decode("utf-8-sig"))
    except (UnicodeDecodeError, json.JSONDecodeError) as e:
        raise ValueError(f"not JSON: {e}") from None
    if not isinstance(d, dict):
        raise ValueError("not a JSON object")
    kind = d.get("kind")
    if kind == "sleep":
        parse_hhmm(str(d.get("bed", ""))), parse_hhmm(str(d.get("wake", "")))
        return {"kind": "sleep", "bed": str(d["bed"]).strip(), "wake": str(d["wake"]).strip(), "at": file_time}
    if kind == "app":
        ev = str(d.get("event", "")).lower()
        if ev not in ("open", "close"):
            raise ValueError("event must be open or close")
        return {"kind": "app", "app": _name(d.get("app"), 30), "event": ev, "at": _when(d.get("at"), file_time)}
    if kind == "pay":
        raw_amount = str(d.get("amount", ""))
        digits = re.sub(r"[^\d.]", "", raw_amount)
        amount = int(float(digits)) if digits.replace(".", "", 1).isdigit() and "-" not in raw_amount else 0
        if not 0 < amount <= 10_000_000:
            raise ValueError("amount out of range")
        return {"kind": "pay", "amount": amount, "shop": _name(d.get("shop"), 40), "at": _when(d.get("at"), file_time)}
    raise ValueError(f"unknown kind: {kind!r}")


MAX_SESSION_MIN = 180  # shortcut: an open with no close counts at most 3h (a missed close trigger), raise if real sessions run longer


def app_minutes(events: list[dict], day: str) -> dict[str, int]:
    """Minutes per app on `day` (YYYY-MM-DD), by pairing each open with the next close of the same app."""
    secs: dict[str, float] = {}
    opened: dict[str, datetime] = {}
    for e in sorted((e for e in events if e.get("kind") == "app"), key=lambda e: e["at"]):
        t = datetime.fromisoformat(e["at"])
        if e["event"] == "open":
            opened.setdefault(e["app"], t)       # a second open before a close keeps the first
        elif e["app"] in opened:
            start = opened.pop(e["app"])
            if f"{start:%Y-%m-%d}" == day:       # seconds are summed first, so many short checks still add up
                secs[e["app"]] = secs.get(e["app"], 0) + min((t - start).total_seconds(), MAX_SESSION_MIN * 60)
    out = {a: int(s // 60) for a, s in secs.items() if s >= 60}
    return dict(sorted(out.items(), key=lambda kv: -kv[1]))


def last_sleep(events: list[dict]) -> dict | None:
    s = [e for e in events if e.get("kind") == "sleep"]
    return max(s, key=lambda e: e["key"]) if s else None


if __name__ == "__main__":  # self-test
    now = datetime(2026, 11, 10, 9, 0)
    b, w, mins = sleep_times("01:10", "07:42", now)
    assert (b, w, mins) == (datetime(2026, 11, 10, 1, 10), datetime(2026, 11, 10, 7, 42), 392)
    b, w, mins = sleep_times("23:30", "07:00", now)
    assert b == datetime(2026, 11, 9, 23, 30) and mins == 450
    _, w, _ = sleep_times("01:00", "10:00", now)  # wake time not reached yet -> yesterday
    assert w == datetime(2026, 11, 9, 10, 0)
    for bad in ("7:7", "24:00", "abc"):
        try:
            parse_hhmm(bad)
            raise AssertionError(bad)
        except ValueError:
            pass
    import tempfile, os
    with tempfile.TemporaryDirectory() as d:
        fp = os.path.join(d, "e.jsonl")
        k = pay_key("Starbucks", 5500, now)
        assert not seen(fp, "pay", k)
        log_event(fp, "pay", k, {"amount": 5500}, "test")
        assert seen(fp, "pay", k) and not seen(fp, "sleep", k)
    t0 = datetime(2026, 12, 4, 16, 0)
    assert parse_drop(b'{"kind":"sleep","bed":"01:10","wake":"07:42"}', t0)["wake"] == "07:42"
    a = parse_drop('{"kind":"app","app":"Instagram<script>","event":"OPEN","at":"2026-12-04T16:30:00+09:00"}'.encode(), t0)
    assert a["app"] == "Instagram script" and a["event"] == "open" and a["at"] == datetime.fromisoformat("2026-12-04T16:30:00+09:00").astimezone().replace(tzinfo=None), a
    assert parse_drop('{"kind":"pay","amount":"₩5,500","shop":"Starbucks"}'.encode(), t0)["amount"] == 5500
    for bad in (b"nope", b"[]", b'{"kind":"x"}', b'{"kind":"pay","amount":"-3","shop":"a"}',
                b'{"kind":"app","app":"","event":"open"}', b'{"kind":"sleep","bed":"25:00","wake":"07:00"}',
                b'{"kind":"app","app":"X","event":"open","at":"garbage"}', b"x" * 3000):
        try:
            parse_drop(bad, t0)
            raise AssertionError(bad)
        except ValueError:
            pass
    ap = lambda app, evn, at: {"kind": "app", "app": app, "event": evn, "at": at}
    evs = [ap("Instagram", "open", "2026-12-04T10:00:00"), ap("Instagram", "open", "2026-12-04T10:05:00"),
           ap("Instagram", "close", "2026-12-04T10:20:00"), ap("YouTube", "open", "2026-12-04T11:00:00"),
           ap("Instagram", "close", "2026-12-04T12:00:00"),   # stray close: ignored
           ap("YouTube", "close", "2026-12-04T19:00:00"),     # 8h: capped at 3h
           ap("Instagram", "open", "2026-12-04T23:00:00")]    # still open: not counted
    assert app_minutes(evs, "2026-12-04") == {"YouTube": 180, "Instagram": 20}, app_minutes(evs, "2026-12-04")
    assert app_minutes(evs, "2026-12-03") == {}
    quick = [ap("Telegram", ev, f"2026-12-04T09:{m:02d}:{sec:02d}") for m in range(4) for ev, sec in (("open", 0), ("close", 30))]
    assert app_minutes(quick, "2026-12-04") == {"Telegram": 2}   # four 30-second checks = 2 min, not 0
    print("inbox self-test OK")
