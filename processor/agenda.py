"""Agenda = to-do + calendar in one view.

- Timed calendar events are the schedule (judged by plan_actual, reminded before they start).
- Tasks (the to-do list): local todo.json items, events added by /todo (marked in the description),
  and other one-day all-day events from today on. Past calendar events are not "overdue" unless
  LifeGame added them; multi-day all-day events (trips, hotel stays) are never tasks.
- Done marks for calendar tasks are kept locally (todo.json "cal_done"), so the calendar itself is never edited.
No AI here.
"""
import hashlib
import re
from datetime import date, datetime, timedelta


def ckey(e: dict) -> str:
    return f"{e['uid']}|{e['start']:%Y-%m-%dT%H:%M}"   # each occurrence of a recurring event has its own key


def short(key: str) -> str:
    """Short id for Telegram button data (64-byte limit)."""
    return hashlib.sha1(key.encode()).hexdigest()[:10]


def tasks(events: list[dict], data: dict, today: date) -> list[dict]:
    """Open tasks: local to-dos + all-day calendar events from today on, plus overdue ones.

    Returns [{id, title, due, src}] where id is "l<n>" (local) or "c<hash>" (calendar), sorted by due.
    Overdue calendar tasks are only those within the fetched range (the caller decides how far back).
    """
    done = set(data.get("cal_done", []))
    out = [{"id": f"l{i['id']}", "title": i["title"], "due": i["due"], "src": "local"}
           for i in data["items"] if not i["done"]]
    t = today.isoformat()
    for e in events:
        if not e["all_day"] or ckey(e) in done:
            continue
        one_day = (e["end"] - e["start"]) <= timedelta(days=1)
        if not (e.get("lg_task") or (one_day and e["start"].date().isoformat() >= t)):
            continue
        out.append({"id": "c" + short(ckey(e)), "title": e["title"],
                    "due": e["start"].date().isoformat(), "src": "cal"})
    return sorted(out, key=lambda t: t["due"])


def mark_cal_done(data: dict, events: list[dict], sid: str) -> str | None:
    """Mark the calendar task with short id `sid` done. Returns its title (None if not found)."""
    for e in events:
        if e["all_day"] and short(ckey(e)) == sid:
            data.setdefault("cal_done", [])
            if ckey(e) not in data["cal_done"]:
                data["cal_done"].append(ckey(e))
            return e["title"]
    return None


def view(day: date, events: list[dict], task_list: list[dict], pva_text: str) -> str:
    """One screen: today's schedule (plan vs actual), today's to-do, overdue, the next 7 days."""
    t, end = day.isoformat(), (day + timedelta(days=7)).isoformat()
    over = [x for x in task_list if x["due"] < t]
    now_ = [x for x in task_list if x["due"] == t]
    later_tasks = [x for x in task_list if t < x["due"] <= end]
    later_events = [e for e in events if not e["all_day"] and day < e["start"].date() <= day + timedelta(days=7)]
    out = [f"🗓 TODAY · {day:%a %m/%d}", "━━━━━━━━━━━━━━━━━━", "⏱ Schedule", pva_text, "", "☑ To-do"]
    out += [f"  ▫ {x['title']}" for x in now_] or ["  Nothing for today. Add one: /plan buy groceries"]
    if over:
        out += ["", "🔴 Overdue"] + [f"  ▫ {x['title']}  ({x['due'][5:]})" for x in over]
    if later_tasks or later_events:
        out += ["", "📅 Next 7 days"]
        rows = [(e["start"], f"{e['start']:%a %m/%d %H:%M} {e['title']}") for e in later_events]
        rows += [(datetime.fromisoformat(x["due"]), f"{datetime.fromisoformat(x['due']):%a %m/%d} ▫ {x['title']}")
                 for x in later_tasks]
        out += [f"  {r}" for _, r in sorted(rows, key=lambda r: r[0])]
    return "\n".join(out)


def due_reminders(events: list[dict], now: datetime, before: list[int], sent: set[str]) -> list[tuple[str, int, dict]]:
    """Reminders to send now: (dedupe key, minutes before, event). A reminder is due once its time has come,
    until the event starts, and only the closest one (60 min is skipped if we are already inside 30)."""
    out = []
    for e in events:
        if e["all_day"] or e["start"] <= now:
            continue
        left = (e["start"] - now).total_seconds() / 60
        hit = [m for m in sorted(before) if left <= m]
        if not hit:
            continue
        m = hit[0]
        k = f"{ckey(e)}|{m}"
        if k not in sent:
            out.append((k, m, e))
    return out


def due_checkins(events: list[dict], now: datetime, skip: set[str], skip_words: list[str],
                 within_min: int = 180) -> list[dict]:
    """Timed events that just ended (within `within_min`) and were not reported or asked about yet:
    the bot asks "How did it go?". `skip` holds keys already done or asked; skip_words drops sleep-type events."""
    out = []
    for e in events:
        if e["all_day"] or not (e["end"] <= now <= e["end"] + timedelta(minutes=within_min)):
            continue
        t = e["title"].lower()
        if ckey(e) not in skip and not any(w.lower() in t for w in skip_words):
            out.append(e)
    return out


def already_ended(ev: dict, now: datetime) -> bool:
    """An add_event proposal that is already over (e.g. '3:20-5:30 talk' sent at 17:40): it was done, not planned.
    Untimed events only count when the whole day is past."""
    d = date.fromisoformat(ev["date"])
    if not ev.get("time"):
        return d < now.date()
    h, m = map(int, ev["time"].split(":"))
    end = datetime(d.year, d.month, d.day, h, m) + timedelta(minutes=int(ev.get("minutes") or 60))
    return end <= now


_RANGE = re.compile(r"(\d{1,2})(?::(\d{2}))?\s*(am|pm)?\s*[-~–]\s*(\d{1,2})(?::(\d{2}))?\s*(am|pm)?", re.I)
_ONE = re.compile(r"\b(\d{1,2})(?::(\d{2}))?\s*(am|pm)\b|\b(1[3-9]|2[0-3]):(\d{2})\b", re.I)
_DAYWORD = re.compile(r"\b(tomorrow|tmrw?|next|mon|tues?|wed|thur?s?|fri|sat|sun)(day|nesday|urday)?\b|"
                      r"내일|모레|다음|[월화수목금토일]요일|"
                      r"\d{1,2}/\d{1,2}|\d{1,2}월|\d{1,2}일", re.I)


def _hm(h: str, m: str | None, ap: str | None, guess_pm: bool) -> tuple[int, int]:
    h, m, ap = int(h), int(m or 0), (ap or "").lower()
    if (ap == "pm" or (not ap and guess_pm and 1 <= h <= 7)) and h < 12:
        h += 12
    return (0 if ap == "am" and h == 12 else h), m


def bare_time(text: str, now: datetime) -> dict | None:
    """A time with no day word that is still ahead today, e.g. '3:20-5:30 talk' at 14:00.
    Returns {"title", "time", "minutes"} so the bot can ask "plan or done?"; None when there is nothing to ask.
    shortcut: single times need am/pm or 13:00+ ('7:30 woke up' is too ambiguous); ranges guess 1-7 as pm."""
    if _DAYWORD.search(text):
        return None                                    # the router puts dated plans on the right day
    m = _RANGE.search(text)
    if m:
        ap2 = m.group(6)
        sh, sm = _hm(m.group(1), m.group(2), m.group(3) or ap2, True)
        eh, em = _hm(m.group(4), m.group(5), ap2, True)
        if sh > 23 or eh > 23 or sm > 59 or em > 59:
            return None
        minutes = (eh * 60 + em) - (sh * 60 + sm)
        if minutes <= 0:
            return None
    else:
        m = _ONE.search(text)
        if not m:
            return None
        sh, sm = _hm(m.group(1), m.group(2), m.group(3), False) if m.group(1) else (int(m.group(4)), int(m.group(5)))
        if sh > 23 or sm > 59:
            return None
        minutes = 60
    if sh * 60 + sm <= now.hour * 60 + now.minute:
        return None                                    # already started or over: a log is the right read
    title = " ".join((text[:m.start()] + text[m.end():]).split()).strip(" -,.")[:80] or "Event"
    return {"title": title, "time": f"{sh:02d}:{sm:02d}", "minutes": minutes}


_WORD = re.compile(r"[a-z0-9]{3,}|[가-힣]{2,}")
_STOP = {"the", "and", "for", "with", "just", "done", "did", "finished", "class", "meeting", "work", "working"}


def _words(s: str) -> set[str]:
    """Words that say what it is: 3+ letters or letters+digits ('hw6'), not bare numbers or filler."""
    return {w for w in _WORD.findall(s.lower()) if not w.isdigit()} - _STOP


def alike(a: str, b: str) -> bool:
    """Two titles name the same thing: a shared word, and no clashing numbers ('DS 330 …' is not 'DS 402 …',
    'hw6' is not 'hw7'; a title with no number never clashes)."""
    na, nb = set(re.findall(r"\d+", a)), set(re.findall(r"\d+", b))
    return bool(_words(a) & _words(b)) and (na <= nb or nb <= na)


def match_event(text: str, events: list[dict], now: datetime) -> dict | None:
    """A timed calendar event today that an unclear log line probably means, so the bot can ask "Is this it?".
    Time must fit: the time range in the message overlaps the event, or (no time given) now is between
    30 min before it starts and 90 min after it ends. And the message must share a title word or name a time.
    Returns the closest such event, None when nothing fits."""
    span = None
    m = _RANGE.search(text)
    if m and not _DAYWORD.search(text):
        sh, sm = _hm(m.group(1), m.group(2), m.group(3) or m.group(6), True)
        eh, em = _hm(m.group(4), m.group(5), m.group(6), True)
        if sh <= 23 and eh <= 23 and sm <= 59 and em <= 59 and (eh, em) > (sh, sm):
            day = datetime(now.year, now.month, now.day)
            span = (day + timedelta(hours=sh, minutes=sm), day + timedelta(hours=eh, minutes=em))
    said = _words(text)
    best = None
    for e in events:
        if e["all_day"] or e["start"].date() != now.date():
            continue
        if span:
            fits = span[0] < e["end"] + timedelta(minutes=30) and e["start"] - timedelta(minutes=30) < span[1]
        else:
            fits = e["start"] - timedelta(minutes=30) <= now <= e["end"] + timedelta(minutes=90)
        if fits and (span or said & _words(e["title"])):
            gap = abs((e["start"] - (span[0] if span else now)).total_seconds())
            if best is None or gap < best[0]:
                best = (gap, e)
    return best[1] if best else None


def time_fits(text: str, e: dict) -> bool:
    """False when the message states a clock time that doesn't fit event e (a range must overlap it, a single
    time must be within 30 min of it). No time -> True.
    Clock times only (any day), so '15:00-16:00 meeting' still fits yesterday's 15:00 meeting."""
    if e["all_day"]:
        return True
    m = _RANGE.search(text)
    if m:
        sh, sm = _hm(m.group(1), m.group(2), m.group(3) or m.group(6), True)
        eh, em = _hm(m.group(4), m.group(5), m.group(6), True)
        span = (sh * 60 + sm, eh * 60 + em)
    else:
        m = _ONE.search(text)
        if not m:
            return True
        sh, sm = _hm(m.group(1), m.group(2), m.group(3), False) if m.group(1) else (int(m.group(4)), int(m.group(5)))
        span = (sh * 60 + sm, sh * 60 + sm)
    es = e["start"].hour * 60 + e["start"].minute
    ee = es + max(0, round((e["end"] - e["start"]).total_seconds() / 60))
    if span[0] < span[1]:
        return span[0] < ee and es < span[1]           # a stated range must really overlap
    return es - 30 <= span[0] <= ee + 30


def same_event(ev: dict, events: list[dict]) -> dict | None:
    """A calendar event that a proposed add_event {title, date, time?} duplicates: same day, start within
    30 min (or either has no time), and a shared title word. None if it is new."""
    for e in events:
        if e["start"].strftime("%Y-%m-%d") != ev["date"] or not alike(ev["title"], e["title"]):
            continue
        if not ev.get("time") or e["all_day"]:
            return e
        h, m = map(int, ev["time"].split(":"))
        if abs((e["start"].hour * 60 + e["start"].minute) - (h * 60 + m)) <= 30:
            return e
    return None


if __name__ == "__main__":  # self-test: python -m processor.agenda
    _n = datetime(2026, 12, 4, 17, 40)
    assert already_ended({"date": "2026-12-04", "time": "15:20", "minutes": 130}, _n)        # ended 17:30
    assert not already_ended({"date": "2026-12-04", "time": "15:20", "minutes": 150}, _n)    # ends 17:50
    assert not already_ended({"date": "2026-12-05", "time": "15:20", "minutes": 130}, _n)    # tomorrow = a plan
    assert already_ended({"date": "2026-12-03"}, _n) and not already_ended({"date": "2026-12-04"}, _n)
    _two = datetime(2026, 12, 4, 14, 0)
    assert bare_time("3:20-5:30 심포지엄 발표", _two) == {"title": "심포지엄 발표", "time": "15:20", "minutes": 130}
    assert bare_time("3:20-5:30 심포지엄 발표", _n) is None                      # 17:40: already over
    assert bare_time("내일 3:20-5:30 심포지엄 발표", _two) is None               # has a day word
    assert bare_time("7:30에 일어남", _two) is None                              # ambiguous single time
    assert bare_time("dinner with Sam 7pm", _two)["time"] == "19:00"
    assert bare_time("gym 10-11am", _two) is None                                # 10:00 already past
    assert bare_time("8시간 잤다", _two) is None
    assert bare_time("money talk 4-5pm", _two)["time"] == "16:00"                 # 'mon' inside a word is not Monday
    assert bare_time("meeting friday 4-5pm", _two) is None
    D = date(2026, 12, 3)
    at = lambda d, h=0, m=0: datetime(2026, 12, d, h, m)
    ev = [
        {"uid": "a", "start": at(3, 16), "end": at(3, 17), "all_day": False, "title": "Meeting with professor"},
        {"uid": "b", "start": at(3), "end": at(4), "all_day": True, "title": "Buy protein"},
        {"uid": "c", "start": at(1), "end": at(2), "all_day": True, "title": "HW2", "lg_task": True},
        {"uid": "f", "start": at(1), "end": at(2), "all_day": True, "title": "Old holiday"},
        {"uid": "g", "start": at(2), "end": at(5), "all_day": True, "title": "Hotel stay"},
        {"uid": "d", "start": at(5), "end": at(6), "all_day": True, "title": "HW3"},
        {"uid": "e", "start": at(6, 19), "end": at(6, 20), "all_day": False, "title": "Gym"},
    ]
    data = {"items": [{"id": 1, "title": "groceries", "due": "2026-12-03", "done": False},
                      {"id": 2, "title": "old", "due": "2026-11-01", "done": True}]}
    ts = tasks(ev, data, D)
    assert [x["title"] for x in ts] == ["HW2", "groceries", "Buy protein", "HW3"], ts
    assert all(len(x["id"]) <= 11 for x in ts)
    txt = view(D, ev, ts, "  14:00 ...")
    assert "▫ groceries" in txt and "🔴 Overdue" in txt and "HW2  (12-01)" in txt
    assert "Sun 12/06 19:00 Gym" in txt and "Sat 12/05 ▫ HW3" in txt
    sid = next(x["id"] for x in ts if x["title"] == "HW2")[1:]
    assert mark_cal_done(data, ev, sid) == "HW2"
    assert mark_cal_done(data, ev, sid) == "HW2" and len(data["cal_done"]) == 1   # twice is fine
    assert "HW2" not in [x["title"] for x in tasks(ev, data, D)]
    assert mark_cal_done(data, ev, "nope") is None
    # reminders: 70 min before -> none, 50 min before -> the 60 one, 20 min before -> the 30 one
    assert due_reminders(ev, at(3, 14, 50), [60, 30], set()) == []
    r = due_reminders(ev, at(3, 15, 10), [60, 30], set())
    assert [(m, e["title"]) for _, m, e in r] == [(60, "Meeting with professor")]
    sent = {r[0][0]}
    assert due_reminders(ev, at(3, 15, 20), [60, 30], sent) == []                 # already sent
    r = due_reminders(ev, at(3, 15, 40), [60, 30], sent)
    assert [m for _, m, _ in r] == [30]
    assert due_reminders(ev, at(3, 16, 1), [60, 30], set()) == []                  # already started
    # check-ins after an event ends: not before the end, not twice, not hours later, never for sleep
    assert due_checkins(ev, at(3, 16, 59), set(), ["sleep"]) == []
    assert [e["uid"] for e in due_checkins(ev, at(3, 17, 1), set(), ["sleep"])] == ["a"]
    assert due_checkins(ev, at(3, 17, 1), {ckey(ev[0])}, ["sleep"]) == []
    assert due_checkins(ev, at(3, 21, 0), set(), ["sleep"]) == []
    assert due_checkins(ev, at(3, 17, 1), set(), ["professor"]) == []
    # calendar match: event "Meeting with professor" 16:00-17:00 on 12/3
    assert match_event("professor was brutal today", ev, at(3, 17, 20))["uid"] == "a"   # shares a word, in window
    assert match_event("professor was brutal today", ev, at(3, 19, 0)) is None          # too long after
    assert match_event("ugh tired", ev, at(3, 16, 30)) is None                          # no word, no time
    assert match_event("4-5 went ok", ev, at(3, 21, 0))["uid"] == "a"                   # stated range overlaps
    assert match_event("8-9 went ok", ev, at(3, 21, 0)) is None
    assert match_event("gym", ev, at(3, 16, 30)) is None                                # all-day / other days skipped
    print("agenda self-test OK")
    _cal = [{"title": "Meeting with teammate", "all_day": False,
             "start": datetime(2026, 12, 5, 15, 0), "end": datetime(2026, 12, 5, 16, 0)}]
    assert same_event({"title": "Meeting with my teammate", "date": "2026-12-05", "time": "15:00"}, _cal)
    assert same_event({"title": "Meeting with my teammate", "date": "2026-12-06", "time": "15:00"}, _cal) is None
    assert same_event({"title": "Dentist", "date": "2026-12-05", "time": "15:00"}, _cal) is None
    assert same_event({"title": "teammate sync", "date": "2026-12-05", "time": "18:00"}, _cal) is None
    _dec6 = [{"title": t, "all_day": True, "start": datetime(2026, 12, 6), "end": datetime(2026, 12, 7)}
             for t in ("DS 402 Presentation Preparation", "DS 330 Hw6")]
    _sd = lambda t: (same_event({"title": t, "date": "2026-12-06"}, _dec6) or {}).get("title")
    assert _sd("DS 330 hw6") == "DS 330 Hw6"                                   # 'hw6' is a word now
    assert _sd("Work on DS 330 final project presentation") is None            # 330 vs 402: other course
    assert _sd("DS 402 Final Project") is None and _sd("DS 330 hw7") is None
    assert _sd("DS 402 Presentation Preparation") == "DS 402 Presentation Preparation"
    assert alike("hw6", "DS 330 Hw6") and not alike("DS 330 hw6", "DS 402 hw6")
    assert time_fits("15:00-16:00 meeting with my teammate", _cal[0])
    assert not time_fits("4-5pm 회의", _cal[0]) and time_fits("3-4 meeting", _cal[0])
    assert time_fits("had the meeting, went well", _cal[0]) and not time_fits("meeting at 9pm", _cal[0])
