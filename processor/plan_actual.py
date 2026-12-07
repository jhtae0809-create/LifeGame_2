"""Plan vs actual: Python compares the calendar (plan) with real data. No AI.

Event type comes only from keywords in the title (config plan_actual):
- sleep: compared with the bed time in sleep records (events.jsonl sleep) -> N min late/early
- workout: is there a Fitness XP entry (ledger) around it -> done / missed
- work (study, assignment, coding, ...): Claude Code minutes in that window -> ± minutes vs plan
- anything else (flights, meetups, ...): no data to compare, so no verdict
"""
import json
from datetime import datetime, timedelta
from pathlib import Path
from typing import Callable

from processor import agenda, prefs


def _has(title: str, words: list[str]) -> bool:
    t = title.lower()
    return any(w.lower() in t for w in words)


def _fmt(m: float) -> str:
    h, mm = divmod(int(round(abs(m))), 60)
    return f"{h}h {mm:02d}m" if h else f"{mm}m"


def _jsonl(path: str) -> list[dict]:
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


def compare(events: list[dict], sleeps: list[datetime], ledger: list[dict],
            work_min: Callable[[datetime, datetime], float], now: datetime, cfg: dict,
            lang: str = "en", done: set[str] = frozenset()) -> list[dict]:
    """One row per timed event. Returns [{when, plan, actual, gap, status}]

    sleeps: bed times · ledger: [{ts, stat}] · work_min(s, e): work minutes in between
    done: calendar keys the user confirmed in Telegram ("Is this <event>?" -> Yes)
    gap: minutes (+ late/more, − less), None if there is no verdict
    status: upcoming | ok | late | short | done | missed | nodata | other
    """
    L = lambda ko, en: en
    rows = []
    for e in events:
        if e["all_day"]:
            continue
        s, en = e["start"], e["end"]
        row = {"when": f"{s:%H:%M}" + (f"–{en:%H:%M}" if en > s else ""), "plan": e["title"],
               "actual": "", "gap": None, "status": "upcoming"}
        rows.append(row)
        if s > now:
            row["actual"] = "Upcoming"
            continue
        if _has(e["title"], cfg["sleep_words"]):
            near = [b for b in sleeps if s - timedelta(hours=3) <= b <= s + timedelta(hours=5)]
            if not near:
                row.update(actual="No sleep data", status="nodata")
                continue
            bed = min(near, key=lambda b: abs(b - s))
            gap = (bed - s).total_seconds() / 60
            row.update(actual=f"Fell asleep {bed:%H:%M}", gap=round(gap),
                       status="late" if gap > cfg["sleep_grace_min"] else "ok")
        elif _has(e["title"], cfg["workout_words"]):
            if en > now:
                row["actual"] = "In progress"
                continue
            hit = [x for x in ledger if x.get("stat") == cfg["workout_stat"]
                   and s - timedelta(hours=1) <= datetime.fromisoformat(x["ts"]) <= en + timedelta(hours=3)]
            row.update(actual=f"Workout logged {datetime.fromisoformat(hit[0]['ts']):%H:%M}" if hit
                       else "No workout logged",
                       status="done" if hit else "missed")
        elif not _has(e["title"], cfg["work_words"]):
            row.update(actual="Done (you confirmed)", status="done") if "uid" in e and agenda.ckey(e) in done \
                else row.update(actual="Nothing to compare", status="other")
        else:
            end = min(en, now)
            planned = (end - s).total_seconds() / 60
            if planned <= 0:
                row["actual"] = "—"
                continue
            got = work_min(s, end)
            gap = got - planned
            row.update(actual=f"Claude Code {_fmt(got)}", gap=round(gap),
                       status="ok" if got >= planned * cfg["work_ok_ratio"] else "short")
            if en > now:
                row["actual"] += " (so far)"
    return rows


def _sleep_row(r: dict) -> bool:
    return "asleep" in r["actual"]


def render(rows: list[dict], lang: str = "ko") -> str:
    if not rows:
        return "No timed events on today's calendar."
    icon = {"ok": "✅", "done": "✅", "late": "⏰", "short": "📉", "missed": "❌",
            "nodata": "·", "other": "·", "upcoming": "🕒"}
    out = []
    for r in rows:
        g, gap = r["gap"], ""
        if g:
            if _sleep_row(r):
                gap = f"  ({_fmt(g)} {'late' if g > 0 else 'early'})"
            else:
                gap = f"  ({'+' if g > 0 else '−'}{_fmt(g)})"
        out.append(f"{icon[r['status']]} {r['when']} {r['plan']}\n    → {r['actual']}{gap}")
    return "\n".join(out)


def numbers(rows: list[dict], lang: str = "ko") -> str:
    """One line for the diary AI: numbers only, no event titles."""
    past = [r for r in rows if r["status"] not in ("upcoming", "other")]
    if not past:
        return ""
    kept = sum(r["status"] in ("ok", "done") for r in past)
    work_gap = sum(r["gap"] for r in past if r["gap"] is not None and r["status"] in ("ok", "short")
                   and "Claude" in r["actual"])
    return f"Plan vs actual: kept {kept} of {len(past)} events, work time gap {work_gap:+} min"


def for_day(day: str, events: list[dict], cfg: dict, now: datetime, lang: str = "ko") -> list[dict]:
    """Compare the events of a logical day (day starts at 4 AM) with the real data files."""
    from processor import ai_usage
    d0 = datetime.fromisoformat(day) + timedelta(hours=prefs.DAY_START_HOUR)
    todays = [e for e in events if d0 <= e["start"] < d0 + timedelta(days=1)]
    sleeps = [datetime.fromisoformat(x["bed"]) for x in _jsonl(str(Path(cfg["events_file"]).expanduser()))
              if x.get("kind") == "sleep" and x.get("bed")]
    ledger = _jsonl(str(Path(cfg["paths"]["ledger_file"]).expanduser()))
    work = lambda s, e: sum(ai_usage.scan(s, e).values())
    try:
        done = set(json.loads(Path(cfg["todo_file"]).expanduser().read_text(encoding="utf-8")).get("cal_done", []))
    except (OSError, json.JSONDecodeError):
        done = set()
    return compare(todays, sleeps, ledger, work, now, cfg["plan_actual"], lang, done)


if __name__ == "__main__":  # self-test: python -m processor.plan_actual
    by_status = lambda rows, t: next(r["status"] for r in rows if r["plan"] == t)
    D = datetime(2026, 12, 3)
    ev = lambda h, m, h2, m2, t, day=0: {"start": D + timedelta(days=day, hours=h, minutes=m),
                                         "end": D + timedelta(days=day, hours=h2, minutes=m2),
                                         "all_day": False, "title": t}
    events = [ev(14, 0, 17, 0, "Assignment"), ev(19, 0, 20, 0, "Gym"), ev(1, 0, 1, 0, "Sleep", day=1),
              {"start": D, "end": D + timedelta(days=1), "all_day": True, "title": "Holiday"}]
    cfg = {"sleep_words": ["sleep"], "workout_words": ["gym"], "workout_stat": "Fitness",
           "sleep_grace_min": 5, "work_ok_ratio": 0.8, "work_words": ["assignment", "coding", "read"]}
    sleeps = [D + timedelta(days=1, hours=1, minutes=10)]
    ledger = [{"ts": "2026-12-03T19:40:00", "stat": "Fitness"}]
    work = lambda s, e: 70 if s.hour == 14 else 0
    now = D + timedelta(days=1, hours=2)
    events.append(ev(9, 0, 13, 0, "Flight to PHL"))
    rows = compare(events, sleeps, ledger, work, now, cfg)
    assert by_status(rows, "Flight to PHL") == "other"                     # not work -> no verdict
    flight = {**events[-1], "uid": "f1"}
    assert compare([flight], sleeps, ledger, work, now, cfg, done={agenda.ckey(flight)})[0]["status"] == "done"
    by = {r["plan"]: r for r in rows}
    assert "Holiday" not in by                                       # all-day events are not compared
    assert by["Assignment"]["gap"] == -110 and by["Assignment"]["status"] == "short", by["Assignment"]
    assert by["Gym"]["status"] == "done"
    assert by["Sleep"]["gap"] == 10 and by["Sleep"]["status"] == "late"
    # no workout logged -> missed, a future event -> upcoming
    rows2 = compare([ev(19, 0, 20, 0, "Gym"), ev(23, 0, 23, 30, "Read")], [], [], work, D + timedelta(hours=21), cfg)
    assert [r["status"] for r in rows2] == ["missed", "upcoming"]
    # an assignment in progress: only the time so far counts as planned
    r3 = compare([ev(14, 0, 17, 0, "Assignment")], [], [], lambda s, e: 50, D + timedelta(hours=15), cfg)[0]
    assert r3["gap"] == -10 and r3["status"] == "ok" and "so far" in r3["actual"]
    txt = render(rows, "en")
    assert "−1h 50m" in txt and "10m late" in txt and "❌" not in txt, txt
    n = numbers(rows, "en")
    assert n == "Plan vs actual: kept 1 of 3 events, work time gap -110 min", n   # numbers only, no titles
    assert "Assignment" not in n and "Gym" not in n
    print("plan_actual self-test OK")
