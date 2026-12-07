"""Hands-on tutorial: one feature per message, learn by doing, skippable at any step.

Each chapter belongs to the level that unlocks its features. /tutorial runs every chapter up to the
current level, /tutorial current only the current level's chapter, and a level-up offers the new one.

A step waits for one thing (`expect`):
  "log"        any normal message (it is logged for real, with real XP)
  "todo_text"  the next plain message is added as a to-do
  "cmd:<name>" that command was used (e.g. cmd:status, cmd:todo_add, cmd:main_add)
  "ack"        the [Got it] button
  None         last step of a chapter: shown, then the chapter ends
State lives in settings.json under "tut": {"queue": [levels...], "step": n}. Pure logic, no Telegram here.
"""

# level -> (chapter title, steps). {name}, {lv}, {next} are filled in when shown.
CHAPTERS: dict[int, tuple[str, list[dict]]] = {
    1: ("Basics", [
        {"expect": "log",
         "text": "Logging\nTell me what you're doing right now. Just type it like a text to a friend.",
         "done": "That's it. Whatever you send me gets logged and turned into XP."},
        {"expect": "cmd:status",
         "text": "Status window\nTap /status to see the XP you just earned.",
         "done": "Every stat levels up on its own. Your player level grows with your total XP."},
        {"expect": "ack",
         "text": "Fixing mistakes\nLogged something wrong? /undo takes back your last entry."},
        {"expect": "todo_text",
         "text": "To-do\nAnything you need to do? Just type it, like \"buy groceries tomorrow\" or \"finish assignment today\".",
         "done": "Later, add more with /plan buy groceries tomorrow."},
        {"expect": "cmd:plan",
         "text": "Your day\nTap /plan. It shows today's schedule, how it went compared with what you actually "
                 "did, your to-dos, and the next 7 days. I also remind you 60 and 30 min before events."},
        {"expect": "cmd:interest_add",
         "text": "Morning briefing\nEvery morning at 9 I send your day plus news on topics you follow, with an "
                 "English audio version. Follow one now: /interest add ai agents",
         "done": "Tap /brief anytime to get it right away."},
        {"expect": "cmd:diary",
         "text": "Your diary\nEvery night I turn today's logs into a diary in Obsidian. Try it now: tap /diary.\n"
                 "(Say \"going to bed\" before 01:00 to finish the bedtime quest.)",
         "done": "Tap /listen to hear your diary read aloud."},
        {"expect": None,
         "text": "You're set, {name}\nYou're Lv.{lv}. Next unlock: {next}.\n"
                 "/help lists everything. /tutorial replays this anytime."},
    ]),
    4: ("Wake-up quest", [
        {"expect": "ack",
         "text": "Wake-up quest\nFrom tomorrow, your first message after 09:00 counts as waking up.\n"
                 "The sooner, the more XP: within 30 min +15, 60 min +10, 90 min +5. After that it fails."},
    ]),
    5: ("Food log", [
        {"expect": "cmd:eat",
         "text": "Food log\nTell me something you ate today with /eat. Example: /eat chicken bowl",
         "done": "I estimate the calories for you. Add a number to set it yourself: /eat bagel 450"},
        {"expect": "ack",
         "text": "Calorie gauge\n/kcal shows today's total. Hit 2,200 kcal by midnight for 💪 Fitness +20 XP.\n"
                 "Wrong number? /fix 600 replaces the last one."},
    ]),
    6: ("Penalties", [
        {"expect": "ack",
         "text": "Penalties\nFrom now on, failed quests cost XP, and you can level down.\n"
                 "Taking a break? /pause 3d turns on vacation mode. Nothing fails while it's on."},
    ]),
    7: ("Daily quests", [
        {"expect": "cmd:daily",
         "text": "Daily quests\nDaily quests are today's missions, worth more than normal logs. Open /daily.",
         "done": "Say \"done\" with the quest name when you finish one. Unfinished ones fail at night."},
    ]),
    8: ("Sudden quests", [
        {"expect": "cmd:pool",
         "text": "Sudden quests\nDuring the day I'll sometimes offer 3 surprise quests. Accept one within 15 min "
                 "for 2x XP, then send a photo as proof.\nOpen /pool to see what can pop up.",
         "done": "Add your own with /quest water the plants (Easy) cooldown 48 hours"},
    ]),
    9: ("Gold and shop", [
        {"expect": "cmd:shop",
         "text": "Gold and shop\nEvery level-up pays gold. Open /shop to see what it buys.",
         "done": "/buy Game (30m) buys a reward. /wallet shows your gold, /titles your titles.\n"
                 "A Daily Quest Pass (/pass) excuses one daily quest."},
    ]),
    10: ("Big goals and money", [
        {"expect": "cmd:main_add",
         "text": "Main quests\nMain quests are your big goals. Add one now:\n/main add Finish the final project",
         "done": "Finishing one gives +200 XP. /weekly sets this week's quests."},
        {"expect": "ack",
         "text": "Money\n/spend 12000 lunch and /income 500k part-time log money. /money shows your week."},
    ]),
}


def levels_upto(lv: int) -> list[int]:
    return [k for k in sorted(CHAPTERS) if k <= lv]


def next_unlock(lv: int) -> str:
    nxt = [k for k in sorted(CHAPTERS) if k > lv]
    return f"Lv.{nxt[0]} {CHAPTERS[nxt[0]][0]}" if nxt else "nothing, you've unlocked it all"


def start(levels: list[int]) -> dict | None:
    return {"queue": list(levels), "step": 0} if levels else None


def current(tut: dict | None) -> dict | None:
    """The step being shown, with its position. None when finished."""
    if not tut or not tut["queue"]:
        return None
    lv = tut["queue"][0]
    title, steps = CHAPTERS[lv]
    return {**steps[tut["step"]], "level": lv, "chapter": title, "n": tut["step"] + 1, "of": len(steps)}


def advance(tut: dict) -> dict | None:
    """Move to the next step (or chapter). Returns the new state, None when everything is done."""
    _, steps = CHAPTERS[tut["queue"][0]]
    if tut["step"] + 1 < len(steps):
        return {"queue": tut["queue"], "step": tut["step"] + 1}
    rest = tut["queue"][1:]
    return {"queue": rest, "step": 0} if rest else None


def skip_chapter(tut: dict) -> dict | None:
    rest = tut["queue"][1:]
    return {"queue": rest, "step": 0} if rest else None


def render(step: dict, name: str, lv: int) -> str:
    head, _, body = step["text"].partition("\n")
    head = head.format(name=name or "adventurer")
    body = body.format(name=name or "adventurer", lv=lv, next=next_unlock(lv))
    tag = f"Step {step['n']}/{step['of']} · " if step["of"] > 1 else "🔓 "
    return f"{tag}{head}\n{body}"


def matches(step: dict | None, event: str) -> bool:
    return bool(step) and step["expect"] == event


if __name__ == "__main__":  # self-test: python -m processor.tutorial
    assert levels_upto(1) == [1] and levels_upto(6) == [1, 4, 5, 6] and levels_upto(3) == [1]
    assert next_unlock(1) == "Lv.4 Wake-up quest" and "unlocked it all" in next_unlock(10)
    t = start([1, 5])
    s = current(t)
    assert (s["n"], s["of"], s["expect"]) == (1, 8, "log")
    assert render(s, "Tae", 1).startswith("Step 1/8 · Logging\nTell me")
    assert matches(s, "log") and not matches(s, "cmd:status")
    for _ in range(7):
        t = advance(t)
    s = current(t)
    assert s["expect"] is None and "You're set, Tae" in render(s, "Tae", 1) and "Lv.4" in render(s, "Tae", 1)
    t = advance(t)
    assert current(t)["chapter"] == "Food log"                      # next chapter in the queue
    assert skip_chapter(t) is None and advance(advance(t)) is None  # end of the queue
    one = current(start([6]))
    assert render(one, "", 6).startswith("🔓 Penalties")             # single-step chapters have no step counter
    for lv, (_, steps) in CHAPTERS.items():                          # every step is well formed
        for st in steps:
            assert st["expect"] in (None, "log", "todo_text", "ack") or st["expect"].startswith("cmd:"), st
            assert "\n" in st["text"]
    print("tutorial self-test OK")
