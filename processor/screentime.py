"""Screen Time from macOS Biome (App.InFocus): per-app open/close events, to the second.

- local/          this Mac
- remote/<dev>/   iPhone (synced through iCloud "Share Across Devices", a few hours behind)
Reading ~/Library/Biome needs Full Disk Access for the process (the launchd python).
Files are SEGB v2: 32-byte header, records from offset 32, and a trailer of 16-byte entries
(end offset, state, timestamp) at the end of the file, newest first. Each record is a protobuf:
  3 = starting (1 open / 0 close), 4 = time (double, seconds since 2001-01-01 UTC), 6 = bundle id.
Output events have the same shape as the Shortcuts app events in inbox.py, plus "device".
"""
from __future__ import annotations

import struct
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path.home() / "Library/Biome/streams/restricted/App.InFocus"
EPOCH = datetime(2001, 1, 1, tzinfo=timezone.utc)

NAMES = {
    "ph.telegra.Telegraph": "Telegram", "com.iwilab.KakaoTalk": "KakaoTalk", "com.google.chrome.ios": "Chrome",
    "com.google.Chrome": "Chrome", "com.withopal.opal": "Opal", "com.vivarepublica.cash": "Toss",
    "com.nhncorp.NaverWebtoon": "Naver Webtoon", "com.duolingo.DuolingoMobile": "Duolingo",
    "com.instructure.icanvas": "Canvas", "com.google.Gmail": "Gmail", "com.burbn.instagram": "Instagram",
    "com.google.ios.youtube": "YouTube", "com.apple.mobilesafari": "Safari", "com.apple.MobileSMS": "Messages",
    "com.microsoft.VSCode": "VS Code", "com.anthropic.claudefordesktop": "Claude",
    "com.apple.mobileslideshow": "Photos", "com.apple.camera": "Camera",
}
# System screens, not apps someone chose to use.
SKIP = ("springboard", "UIService", "control-center", "AuthenticationUI", "loginwindow", "ScreenSaver",
        "UserNotificationCenter", "com.apple.dock", "SecurityAgent", "CoreServices", "InCallService",
        "lockscreen", "SpringBoard", "ScreenTimeUnlock")
GENERIC = {"ios", "iphone", "mobile", "app", "mac", "macos", "desktop"}


def name(bundle: str) -> str:
    if bundle in NAMES:
        return NAMES[bundle]
    parts = [p for p in bundle.split(".") if p.lower() not in GENERIC]
    n = parts[-1] if parts else bundle
    return n[:1].upper() + n[1:]


def hidden(bundle: str) -> bool:
    """System screens and helpers (…UI, …Service, …Agent), not apps someone chose to use."""
    return any(s in bundle for s in SKIP) or bundle.rsplit(".", 1)[-1].endswith(("UI", "Service", "Agent", "Reporter"))


def _pb(buf: bytes) -> dict[int, object]:
    """Minimal protobuf reader: {field: value} for varint, 64-bit, length-delimited and 32-bit fields."""
    out, i = {}, 0
    while i < len(buf):
        key = shift = 0
        while True:
            c = buf[i]; i += 1
            key |= (c & 0x7F) << shift; shift += 7
            if c < 0x80:
                break
        f, w = key >> 3, key & 7
        if w == 0:
            v = shift = 0
            while True:
                c = buf[i]; i += 1
                v |= (c & 0x7F) << shift; shift += 7
                if c < 0x80:
                    break
        elif w == 1:
            v = struct.unpack("<d", buf[i:i + 8])[0]; i += 8
        elif w == 2:
            n = shift = 0
            while True:
                c = buf[i]; i += 1
                n |= (c & 0x7F) << shift; shift += 7
                if c < 0x80:
                    break
            v = buf[i:i + n]; i += n
        elif w == 5:
            v = buf[i:i + 4]; i += 4
        else:
            break  # groups / unknown: stop, keep what we have
        out[f] = v
    return out


def read_segb(b: bytes) -> list[tuple[float, bool, str]]:
    """(seconds since 2001, is_open, bundle) for every valid record in one SEGB v2 file."""
    if b[:4] != b"SEGB" or len(b) < 32:
        return []
    n = struct.unpack("<i", b[4:8])[0]
    out, start = [], 32
    for i in range(n):
        end, state, _ = struct.unpack("<iid", b[len(b) - 16 * (i + 1):len(b) - 16 * i])
        if state == 1:
            try:
                d = _pb(b[start + 8:32 + end])
                if 4 in d and 6 in d:
                    out.append((d[4], d.get(3) == 1, d[6].decode(errors="replace")))
            except (IndexError, struct.error):
                pass  # one bad record never hides the rest
        start = 32 + end
        start += (-start) % 4
    return out


def _dirs() -> list[tuple[str, Path]]:
    out = [("Mac", ROOT / "local")]
    remote = ROOT / "remote"
    if remote.is_dir():
        out += [("iPhone", d) for d in sorted(remote.iterdir()) if d.is_dir()]
    return out


def events(since: datetime) -> list[dict]:
    """App open/close events since `since` (naive local time), both devices. Raises PermissionError without FDA."""
    cutoff = (since.astimezone(timezone.utc) - EPOCH).total_seconds()
    out = []
    for device, d in _dirs():
        if not d.is_dir():
            continue
        for f in sorted(d.iterdir()):
            if not f.name.isdigit():
                continue  # no mtime skip: Biome appends without touching mtime (a whole read is ~0.1 s)
            for ts, is_open, bundle in read_segb(f.read_bytes()):
                if ts < cutoff or hidden(bundle):
                    continue
                at = (EPOCH + timedelta(seconds=ts)).astimezone().replace(tzinfo=None)
                out.append({"kind": "app", "app": name(bundle), "device": device,
                            "event": "open" if is_open else "close", "at": at.isoformat(timespec="seconds")})
    return sorted(out, key=lambda e: e["at"])


MAX_SESSION_MIN = 180  # a lost close event never turns into a day-long session


LIVE = {"Mac"}   # devices whose stream is current; others stop at their last synced event


def per_app(events: list[dict], start: datetime, end: datetime, now: datetime | None = None) -> dict[str, dict[str, float]]:
    """{device: {app: minutes in front}} inside [start, end). Open..close pairs, clipped to the range.

    Pass events from since_for(start) so a session already open at `start` is kept. A session with no
    close yet counts up to `now` on a live device, and up to the device's last synced event elsewhere.
    """
    out: dict[str, dict[str, float]] = {}
    opened: dict[tuple[str, str], datetime] = {}
    last: dict[str, datetime] = {}

    def add(dev: str, app: str, s: datetime, f: datetime) -> None:
        f, s = min(f, end, s + timedelta(minutes=MAX_SESSION_MIN)), max(s, start)
        if f > s:
            d = out.setdefault(dev, {})
            d[app] = d.get(app, 0) + (f - s).total_seconds() / 60

    for e in sorted(events, key=lambda e: e["at"]):
        k, t = (e.get("device", ""), e["app"]), datetime.fromisoformat(e["at"])
        last[k[0]] = t
        if e["event"] == "open":
            opened.setdefault(k, t)
        elif k in opened:
            add(*k, opened.pop(k), t)
    for (dev, app), s in opened.items():
        add(dev, app, s, (now or datetime.now()) if dev in LIVE else last[dev])
    return {dev: dict(sorted(a.items(), key=lambda x: -x[1])) for dev, a in out.items()}


def focus_minutes(events: list[dict], app: str, start: datetime, end: datetime,
                  now: datetime | None = None) -> dict[str, float]:
    """Minutes one app was in front, per device."""
    return {dev: apps[app] for dev, apps in per_app(events, start, end, now).items() if app in apps}


def since_for(start: datetime) -> datetime:
    """Where to start reading events so sessions already open at `start` are not lost."""
    return start - timedelta(minutes=MAX_SESSION_MIN)


if __name__ == "__main__":  # self-test on a hand-built SEGB file
    def rec(ts: float, start: int, bundle: str) -> bytes:
        b = bundle.encode()
        return b"\x10\x01" + bytes([0x18, start]) + b"\x21" + struct.pack("<d", ts) + b"\x32" + bytes([len(b)]) + b

    recs = [rec(800000000.0, 1, "ph.telegra.Telegraph"), rec(800000090.5, 0, "ph.telegra.Telegraph"),
            rec(800000100.0, 1, "com.apple.springboard")]
    body, trailer, off = b"", [], 0
    for r in recs:
        body += b"\0" * 8 + r
        trailer.append(struct.pack("<iid", len(body), 1, 0.0))
        body += b"\0" * ((-(32 + len(body))) % 4)
    blob = b"SEGB" + struct.pack("<i", len(recs)) + b"\0" * 24 + body + b"".join(reversed(trailer))
    got = read_segb(blob)
    assert [(t, o, x) for t, o, x in got] == [(800000000.0, True, "ph.telegra.Telegraph"),
                                              (800000090.5, False, "ph.telegra.Telegraph"),
                                              (800000100.0, True, "com.apple.springboard")], got
    assert read_segb(b"junk") == []
    assert name("ph.telegra.Telegraph") == "Telegram" and name("com.foo.bar.ios") == "Bar"
    assert hidden("com.apple.ContinuityCaptureShieldUI") and hidden("com.apple.springboard") and not hidden("com.burbn.instagram")
    ev = lambda at, o, dev="Mac", app="Claude": {"kind": "app", "app": app, "device": dev, "at": at,
                                                 "event": "open" if o else "close"}
    S, E = datetime(2026, 12, 5, 4), datetime(2026, 12, 6, 4)
    evs = [ev("2026-12-05T03:50:00", 1), ev("2026-12-05T04:10:00", 0),          # clipped to 04:00 -> 10m
           ev("2026-12-05T10:00:00", 1, "iPhone"), ev("2026-12-05T10:05:30", 0, "iPhone"),
           ev("2026-12-05T11:00:00", 1), ev("2026-12-05T11:00:00", 1, app="Chrome"),
           ev("2026-12-05T11:30:00", 0), ev("2026-12-06T03:00:00", 1), ev("2026-12-06T09:00:00", 0)]
    got = focus_minutes(evs, "Claude", S, E)
    assert got == {"Mac": 10 + 30 + 60, "iPhone": 5.5}, got
    live = focus_minutes([ev("2026-12-06T05:00:00", 1)], "Claude", datetime(2026, 12, 6, 4), datetime(2026, 12, 7, 4),
                         now=datetime(2026, 12, 6, 5, 20))
    assert live == {"Mac": 20}, live   # still open: counts up to now
    lag = focus_minutes([ev("2026-12-05T23:00:00", 1, "iPhone"), ev("2026-12-05T23:30:00", 1, "iPhone", "X")],
                        "Claude", S, E, now=datetime(2026, 12, 6, 3))
    assert lag == {"iPhone": 30}, lag   # not synced past 23:30: never counted up to now
    pa = per_app(evs, S, E, now=datetime(2026, 12, 5, 12))
    assert pa == {"Mac": {"Claude": 100, "Chrome": 60}, "iPhone": {"Claude": 5.5}}, pa   # Chrome still open at noon
    print("screentime self-test ok")
