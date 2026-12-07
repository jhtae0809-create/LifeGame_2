"""Tapping Got it on the very last step says the walkthrough is over (it used to end silently),
and a middle Got it moves on to the next step. Run: .venv/bin/python -m tests.test_tutorial_end
Telegram and settings.json are replaced with fakes."""
import asyncio

from bot import telegram_logger as tl
from processor import tutorial

said = []


async def fake_say(bot, text, buttons=None, **kw):
    said.append(text)


def run():
    store = {}
    tl._settings = lambda: store
    tl._save_settings = lambda p: None
    tl._say = fake_say
    tl._player_level = lambda: 10

    store["tut"] = {"queue": [10], "step": 1}          # Lv.10 "Money", the last step of the last chapter
    assert tutorial.matches(tutorial.current(store["tut"]), "ack")
    asyncio.run(tl._tut_next(None, store))
    assert store["tut"] is None
    assert said and said[-1].startswith("✅ Walkthrough done. You're Lv.10."), said

    said.clear()
    store["tut"] = {"queue": [5], "step": 0}           # Lv.5 step 1 of 2: next step is shown, no "done"
    asyncio.run(tl._tut_next(None, store))
    assert store["tut"] == {"queue": [5], "step": 1}
    assert said[-1].startswith("Step 2/2 · Calorie gauge") and not any("Walkthrough done" in s for s in said)
    print("ok")


if __name__ == "__main__":
    run()
