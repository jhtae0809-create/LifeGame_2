"""To-do list: fully separate from quests. No XP, penalties, or nags. Just a list.

todo.json: {"items": [{"id": 1, "title": ..., "due": "YYYY-MM-DD", "done": bool}]}
Dates are parsed by rules (0 LLM tokens). No date word means today.
"""

import json
import re
from datetime import date, timedelta
from pathlib import Path

from processor import prefs

_REL = {"today": 0, "tonight": 0, "tomorrow": 1, "tmr": 1}
# weekday -> the nearest such day from today (today if it is that weekday)
_WD = {w: i for i, ws in enumerate([
    ("monday", "mon"), ("tuesday", "tue"),
    ("wednesday", "wed"), ("thursday", "thu"),
    ("friday", "fri"), ("saturday", "sat"),
    ("sunday", "sun")]) for w in ws}
_PAT = (r"(today|tonight|tomorrow|tmr|\d{4}-\d{1,2}-\d{1,2}"
        r"|\d{1,2}[/-]\d{1,2}|\d{1,2}(?:st|nd|rd|th)|" + "|".join(sorted(_WD, key=len, reverse=True)) + r")\b")
# linking words around the date must not stay in the title ('DS320 HW1 until 9/16' -> 'DS320 HW1')
_CONN = r"\s*\b(?:until|by|due(?:\s+on)?|till)\s*$|\s*~\s*$"
_SUF = r""
_KEEP_DONE_DAYS = 7
# words that narrow /todo <bucket> -> bucket emoji (keys of buckets)
FILTERS = {"today": "📍", "tomorrow": "📅",
           "later": "🗓",
           "overdue": "🔴"}


def _to_date(tok: str, today: date) -> str:
    t = tok.lower()
    if t in _REL:
        return (today + timedelta(days=_REL[t])).isoformat()
    if t in _WD:
        return (today + timedelta(days=(_WD[t] - today.weekday()) % 7)).isoformat()
    parts = re.split(r"[/-]", t)
    if len(parts) == 3:
        return date(*map(int, parts)).isoformat()
    if t[-2:] in ("st", "nd", "rd", "th"):   # '20th': this month, or next month if it has passed
        d = int(t[:-2])
        y, m = today.year, today.month
        if d < today.day:
            y, m = (y + 1, 1) if m == 12 else (y, m + 1)
        return date(y, m, d).isoformat()
    m, d = map(int, parts)        # '9/20'
    y = today.year + (1 if (m, d) < (today.month, today.day) else 0)
    return date(y, m, d).isoformat()


def split_due(text: str, today: date | None = None) -> tuple[str, str]:
    """'tomorrow dentist' / 'dentist 9/20' -> ('dentist', 'YYYY-MM-DD'). No date word means today."""
    today = today or date.today()
    s = text.strip()
    for pat in (rf"^{_PAT}{_SUF}\s+", rf"\s+{_PAT}{_SUF}$"):
        m = re.search(pat, s, re.I)
        if m:
            try:
                due = _to_date(m.group(1), today)
            except ValueError:    # like Feb 30: not a date, stays in the title
                break
            title = re.sub(pat, "", s, flags=re.I).strip()
            return re.sub(_CONN, "", title, flags=re.I).strip(), due
    return s, today.isoformat()


# ---------- storage ----------

def load(path: str) -> dict:
    p = Path(path)
    data = json.loads(p.read_text(encoding="utf-8")) if p.exists() else {"items": []}
    cut = (date.today() - timedelta(days=_KEEP_DONE_DAYS)).isoformat()
    data["items"] = [i for i in data["items"]
                     if not (i.get("done") and i.get("done_at", "")[:10] < cut)]
    return data


def save(path: str, data: dict) -> None:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def add(data: dict, text: str, today: date | None = None) -> list[dict]:
    """Add several items split by ';' or newlines. Returns the new items."""
    new = []
    for chunk in re.split(r"[;\n]", text):
        if not chunk.strip():
            continue
        title, due = split_due(chunk, today)
        if not title:
            continue
        item = {"id": max((i["id"] for i in data["items"]), default=0) + 1,
                "title": title, "due": due, "done": False}
        data["items"].append(item)
        new.append(item)
    return new


def mark_done(data: dict, tid: int) -> dict | None:
    for i in data["items"]:
        if i["id"] == tid and not i["done"]:
            i["done"] = True
            i["done_at"] = prefs.clock().isoformat(timespec="seconds")
            return i
    return None


def pending(data: dict) -> list[dict]:
    return sorted((i for i in data["items"] if not i["done"]), key=lambda i: i["due"])


# ---------- display ----------

def buckets(data: dict, lang: str = "ko", today: date | None = None,
            only: str | None = None) -> list[tuple[str, str, list[dict]]]:
    """(emoji, label, items) buckets: the list and the buttons use the same buckets.

    only: a bucket emoji limits it to that bucket (see FILTERS).
    """
    today = today or date.today()
    t, tm = today.isoformat(), (today + timedelta(days=1)).isoformat()
    spec = [("🔴", "Overdue", lambda d: d < t),
            ("📍", "Today", lambda d: d == t),
            ("📅", "Tomorrow", lambda d: d == tm),
            ("🗓", "Later", lambda d: d > tm)]
    items = pending(data)
    return [(e, label, got) for e, label, match in spec
            if (only is None or e == only)
            and (got := [i for i in items if match(i["due"])])]


def report(data: dict, lang: str = "ko", today: date | None = None,
           only: str | None = None) -> str:
    """Overdue / today / tomorrow / later: shared by the briefing and /todo."""
    groups = buckets(data, lang, today, only)
    if not groups:
        if only:
            return "Nothing in this bucket."
        return "Nothing on the list. Add with: /plan groceries; hospital tomorrow"
    lines = []
    for emoji, label, got in groups:
        lines.append(f"{emoji} {label}")
        for i in got:
            when = "" if label == "Today" else f"  ({i['due'][5:]})"
            lines.append(f"  ▫ {i['title']}{when}")
    return "\n".join(lines)


if __name__ == "__main__":  # self-test: python -m processor.todo
    ref = date(2026, 9, 15)
    assert split_due("dentist", ref) == ("dentist", "2026-09-15")
    assert split_due("tomorrow dentist", ref) == ("dentist", "2026-09-16")
    assert split_due("slides 9/20", ref) == ("slides", "2026-09-20")
    assert split_due("talk 9/10", ref)[1] == "2027-09-10"     # past date -> next year
    assert split_due("rent 20th", ref)[1] == "2026-09-20"
    assert split_due("DS 402 Presentation Sunday", ref) == ("DS 402 Presentation", "2026-09-20")  # ref = Tue 9/15
    assert split_due("report by friday", ref) == ("report", "2026-09-18")
    assert split_due("tuesday meeting", ref)[1] == "2026-09-15"
    assert split_due("rent 3rd", ref)[1] == "2026-10-03"      # past day of month -> next month
    assert split_due("2026-12-01 taxes", ref) == ("taxes", "2026-12-01")
    assert split_due("fill set 2/30", ref)[0] == "fill set 2/30"  # impossible date stays in the title
    # linking words do not stay in the title
    assert split_due("DS320 HW1 until 9/16", ref) == ("DS320 HW1", "2026-09-16")
    assert split_due("DS320 HW1 by 9/16", ref) == ("DS320 HW1", "2026-09-16")
    assert split_due("report until tomorrow", ref) == ("report", "2026-09-16")
    assert split_due("report due 9/16", ref) == ("report", "2026-09-16")
    assert split_due("9/16 report", ref) == ("report", "2026-09-16")
    assert split_due("by tomorrow", ref)[0] == ""            # no title -> nothing added
    assert split_due("standby meeting", ref)[0] == "standby meeting"  # 'by' inside a word is ignored
    d = {"items": []}
    assert [i["title"] for i in add(d, "groceries; tomorrow dentist\nworkout", ref)] == ["groceries", "dentist", "workout"]
    assert [i["id"] for i in d["items"]] == [1, 2, 3]
    assert mark_done(d, 2)["title"] == "dentist" and mark_done(d, 2) is None
    assert [i["title"] for i in pending(d)] == ["groceries", "workout"]
    assert "📍" in report(d, "en", ref) and "📅" not in report(d, "en", ref)
    add(d, "tomorrow meeting; 9/20 talk", ref)
    assert [(e, len(g)) for e, _, g in buckets(d, "en", ref)] == [("📍", 2), ("📅", 1), ("🗓", 1)]
    assert [e for e, _, _ in buckets(d, "en", ref, FILTERS["tomorrow"])] == ["📅"]
    assert buckets(d, "en", ref, FILTERS["overdue"]) == []
    assert "Nothing" in report(d, "en", ref, FILTERS["overdue"])
    print("ok")
