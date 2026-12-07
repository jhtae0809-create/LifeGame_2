"""A message listing several tasks: one open question per new task, one 'already on your calendar' line,
and every question's buttons keep working (no 'expired'). Run: .venv/bin/python -m tests.test_agent_asks
Everything that would touch Telegram, the vault, or the API is replaced with fakes."""
import asyncio
from datetime import datetime
from types import SimpleNamespace

from bot import telegram_logger as tl

NOW = datetime(2026, 12, 6, 6, 14)
CAL = {"e1": {"uid": "x", "title": "DS 330 Hw6", "all_day": True, "start": datetime(2026, 12, 6), "end": datetime(2026, 12, 7)}}
ITEMS = ["Work on DS 330 final project presentation", "DS 330 hw6", "DS 402 Final Project",
         "DS 402 Presentation Preparation"]

store, sent, added = {}, [], []


class Msg:
    def __init__(self, reply_to=None):
        self.reply_to_message = reply_to

    async def reply_text(self, text, **kw):
        sent.append((text, kw.get("reply_markup")))
        return SimpleNamespace(message_id=len(sent))


async def fake_add(ev):
    added.append(ev)
    return f"added {ev['title']} {ev.get('time')}"


async def fake_events():
    return CAL


def run():
    tl._settings = lambda: store
    tl._save_settings = lambda p: None
    tl.append_entry = tl.append_bot_entry = lambda *a, **k: None
    tl.TYPING["enabled"] = False
    tl.prefs.clock = lambda: NOW
    tl._agent_events = fake_events
    tl._add_event = fake_add
    tl.todo.load = lambda f: {"items": [], "cal_done": []}
    tl._recent_chat = lambda raw="": "(none)"

    async def no_log(*a, **k):                                   # never reach the classifier or XP
        raise AssertionError("logged instead of asking")
    tl._log_message = no_log

    def no_api(*a, **k):
        raise AssertionError("real API call")
    for n in dir(tl.claude_client):
        if not n.startswith("_") and callable(getattr(tl.claude_client, n)) and n != "agent_route":
            setattr(tl.claude_client, n, no_api)
    tl.claude_client.agent_route = lambda raw, ctx, model: [("add_event", {"title": t, "date": "2026-12-06"})
                                                            for t in ITEMS]
    upd = SimpleNamespace(message=Msg(), effective_chat=None)
    asyncio.run(tl._agent(upd, None, "Today I have to work on ..."))

    texts = [t for t, _ in sent]
    assert sum("Already on your calendar: DS 330 Hw6" in t for t in texts) == 1, texts
    asks = [(t, kb) for t, kb in sent if kb]
    assert len(asks) == 3 and len(store["agent_asks"]) == 3, texts

    # all three buttons still work, in any order
    for t, kb in reversed(asks):
        data = kb.inline_keyboard[0][0].callback_data             # "All day"
        edits = []

        async def answer():
            pass

        async def edit(text, **kw):
            edits.append(text)
        q = SimpleNamespace(data=data, answer=answer, edit_message_text=edit)
        asyncio.run(tl.on_agent_button(SimpleNamespace(callback_query=q, effective_chat=None), None))
        assert edits and "expired" not in edits[0], edits
    assert [e["title"] for e in added] == list(reversed([ITEMS[0], ITEMS[2], ITEMS[3]])), added
    assert store["agent_asks"] == {}

    # a bare time with several questions open asks which one; a Telegram reply picks it
    sent.clear(); added.clear()
    asyncio.run(tl._agent(upd, None, "Today I have to work on ..."))
    asyncio.run(tl._agent(SimpleNamespace(message=Msg()), None, "4pm"))
    assert sent[-1][0].startswith("Which one?") and not added
    asyncio.run(tl._agent(SimpleNamespace(message=Msg(SimpleNamespace(message_id=3))), None, "4pm"))
    assert added == [{"title": ITEMS[2], "date": "2026-12-06", "time": "16:00", "minutes": None}], added
    assert len(store["agent_asks"]) == 2
    print("agent asks test ok")


if __name__ == "__main__":
    tl._authorized = lambda u: True
    run()
