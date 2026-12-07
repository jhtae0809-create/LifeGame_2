"""Recent chat for the agent: my last 4 messages + bot replies after them, across days and midnight,
status window folded, current message dropped. Run: .venv/bin/python -m tests.test_recent_chat (temp files only)"""
import tempfile
from pathlib import Path

from bot import telegram_logger as tl

d = Path(tempfile.mkdtemp())
tl.LOG_DIR = d
w = lambda name, text: (d / name).write_text(text, encoding="utf-8")
w("2026-12-05.md", "- 09:00 old one\n- 22:00 gym\n")                       # yesterday's log
w("2026-12-05_bot.md", "- 22:01 +10 STR\n")
w("2026-12-06.md", "- 15:00 studied\n- 23:50 Having lunch right now\n- 00:05 ?\n")   # 00:05 still in 12/06's log
w("2026-12-06_bot.md", "- 15:01 +12 INT\n- 23:51 Logged lunch +24\n  ~600 kcal\n- 23:52 <pre>Lv.10\nSTR 3</pre>\n")
tl.prefs.day_of = lambda *a: "2026-12-06"

got = tl._recent_chat("?").splitlines()
assert got == ["12/05 09:00 Me: old one", "12/05 22:00 Me: gym", "12/05 22:01 Bot: +10 STR",
               "12/06 15:00 Me: studied", "12/06 15:01 Bot: +12 INT", "12/06 23:50 Me: Having lunch right now",
               "12/06 23:51 Bot: Logged lunch +24 ~600 kcal", "12/06 23:52 Bot: [status window]"], got
got = tl._recent_chat("something else").splitlines()
assert got[0] == "12/05 22:00 Me: gym" and got[-1] == "12/07 00:05 Me: ?", got   # after midnight sorts last
for f in d.iterdir():
    f.unlink()
assert tl._recent_chat() == "(none)"
print("recent chat test ok")
