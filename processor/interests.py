"""Interest briefing: new GitHub repos + Hacker News stories for each saved interest.

Both APIs are public and need no key. Everything fetched is untrusted text: it is cleaned and capped
here, Haiku only writes one-line notes about it (no tools), and links always come from the API, never
from the model. Calendar titles never go to the AI: the spoken schedule is built here in Python.
"""
import re
from datetime import date, datetime, timedelta

import httpx

UA = {"User-Agent": "LifeGame-briefing", "Accept": "application/vnd.github+json"}
MAX_TOPICS = 5
_CTRL = re.compile(r"[\x00-\x1f\x7f]+")


def clean(s, cap: int = 160) -> str:
    s = " ".join(_CTRL.sub(" ", str(s or "")).split())
    return s[:cap - 1] + "…" if len(s) > cap else s


def norm_topic(s: str) -> str:
    return clean(s, 40).lower()


def github(topic: str, now: datetime, n: int = 2) -> list[dict]:
    """Most-starred repos created in the last 7 days that match the topic."""
    since = (now - timedelta(days=7)).date().isoformat()
    r = httpx.get("https://api.github.com/search/repositories", headers=UA, timeout=15,
                  params={"q": f"{topic} created:>{since}", "sort": "stars", "order": "desc", "per_page": n})
    r.raise_for_status()
    return [{"src": "GitHub", "title": clean(i["full_name"], 80), "url": i["html_url"],
             "desc": clean(i.get("description")), "score": f"★{i['stargazers_count']}"}
            for i in r.json().get("items", [])[:n]]


def hackernews(topic: str, now: datetime, n: int = 2) -> list[dict]:
    """Hacker News stories from the last 3 days with 10+ points (Algolia HN search API)."""
    ts = int((now - timedelta(days=3)).timestamp())
    r = httpx.get("https://hn.algolia.com/api/v1/search", timeout=15,
                  params={"query": topic, "tags": "story", "hitsPerPage": n,
                          "numericFilters": f"created_at_i>{ts},points>10"})
    r.raise_for_status()
    return [{"src": "HN", "title": clean(h.get("title"), 120),
             "url": h.get("url") or f"https://news.ycombinator.com/item?id={h['objectID']}",
             "desc": "", "score": f"▲{h.get('points', 0)}"}
            for h in r.json().get("hits", [])[:n] if h.get("title")]


def fetch(topics: list[str], now: datetime) -> dict[str, list[dict]]:
    """topic -> items. A source that fails is skipped (the briefing still goes out)."""
    out = {}
    for t in topics[:MAX_TOPICS]:
        items = []
        for src in (github, hackernews):
            try:
                items += src(t, now)
            except Exception:  # noqa: BLE001  network / rate limit: skip this source
                pass
        out[t] = items
    return out


def numbered(found: dict[str, list[dict]]) -> list[dict]:
    """Flat list in display order, the order Haiku's notes refer to."""
    return [i for items in found.values() for i in items]


def render(day: date, schedule: list[str], tasks: list[str], found: dict[str, list[dict]],
           notes: list[str]) -> list[str]:
    """The briefing as separate chat messages: schedule, to-do (if any), then one per interest."""
    msgs = ["\n".join([f"☀️ Briefing · {day:%a %m/%d}", "", "⏱ Today"]
                      + ([f"  {s}" for s in schedule] or ["  No timed events."]))]
    if tasks:
        msgs.append("\n".join(["☑ To-do"] + [f"  ▫ {t}" for t in tasks]))
    if not found:
        return msgs + ["🔭 No interests yet. Add one: /interest add ai agents"]
    notes = [re.sub(r"^\s*\d+[.)]\s*", "", n or "") for n in notes]   # the model sometimes numbers them
    k = 0
    for topic, items in found.items():
        lines = [f"🔭 #{topic}" + ("" if items else "  (nothing new)")]
        for i in items:
            note = notes[k] if k < len(notes) and notes[k] else i["desc"]
            k += 1
            lines += ["", f"• {i['title']} {i['score']}" + (f"\n  {note}" if note else ""), f"  {i['url']}"]
        msgs.append("\n".join(lines))
    return msgs


def _say_time(t: datetime) -> str:
    h = t.hour % 12 or 12
    return f"{h}{'' if t.minute == 0 else f':{t.minute:02d}'} {'AM' if t.hour < 12 else 'PM'}"


def spoken(name: str, day: date, timed: list[dict], tasks: list[str], interest_talk: str) -> str:
    """The audio script. Schedule and to-dos are read out here (they never go to the AI)."""
    parts = [f"Good morning{', ' + name if name else ''}. It's {day:%A, %B} {day.day}."]
    if timed:
        parts.append(f"You have {len(timed)} event{'s' if len(timed) > 1 else ''} today. "
                     + " ".join(f"{e['title']} at {_say_time(e['start'])}." for e in timed[:5]))
    else:
        parts.append("Nothing is scheduled at a set time today.")
    if tasks:
        parts.append(f"On your to-do list: {', '.join(tasks[:5])}.")
    if interest_talk:
        parts.append(interest_talk)
    parts.append("That's your briefing. Have a good one.")
    return " ".join(parts)


if __name__ == "__main__":  # self-test: python -m processor.interests (no network)
    assert clean("a\x00b\n  c" + "x" * 300, 10) == "a b cxxxx…" and norm_topic("  AI   Agents ") == "ai agents"
    found = {"ai agents": [{"src": "GitHub", "title": "o/r", "url": "https://github.com/o/r", "desc": "d",
                            "score": "★5"},
                           {"src": "HN", "title": "Story", "url": "https://x.y", "desc": "", "score": "▲50"}],
             "rust": []}
    msgs = render(date(2026, 12, 4), ["15:00 Meeting"], ["buy protein"], found, ["1. note one"])
    assert len(msgs) == 4 and "15:00 Meeting" in msgs[0] and "▫ buy protein" in msgs[1], msgs
    assert "• o/r ★5\n  note one\n  https://github.com/o/r" in msgs[2] and "• Story ▲50\n  https://x.y" in msgs[2]
    assert msgs[3] == "🔭 #rust  (nothing new)"
    assert "No interests yet" in render(date(2026, 12, 4), [], [], {}, [])[-1]
    ev = [{"title": "Meeting", "start": datetime(2026, 12, 4, 15, 30)}]
    s = spoken("Tae", date(2026, 12, 4), ev, ["buy protein"], "AI news.")
    assert "Good morning, Tae. It's Friday, December 4." in s and "Meeting at 3:30 PM." in s and "1 event today" in s
    assert _say_time(datetime(2026, 1, 1, 0, 5)) == "12:05 AM" and _say_time(datetime(2026, 1, 1, 12, 0)) == "12 PM"
    print("interests self-test OK")
