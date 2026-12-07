"""Self-test for /diary <date>: date parsing and reading a saved diary block. Run: .venv/bin/python tests/test_diary_dates.py"""
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from processor import nightly as n  # noqa: E402

T = "2026-12-06"
assert n.parse_date("2026/12/5", T) == "2026-12-05"
assert n.parse_date("2026-12-05", T) == "2026-12-05"
assert n.parse_date("12/5", T) == "2026-12-05"
assert n.parse_date("12.5", T) == "2026-12-05"
assert n.parse_date("yesterday", T) == "2026-12-05" and n.parse_date("어제", T) == "2026-12-05"
assert n.parse_date("today", T) == T
assert n.parse_date("12/30", "2027-01-02") == "2026-12-30"   # no year, would be future -> last year
assert n.parse_date("2/30", T) is None and n.parse_date("hello", T) is None and n.parse_date("13/1", T) is None

with tempfile.TemporaryDirectory() as d:
    d = Path(d)
    assert n.read_diary(d, T) == ""
    n.upsert_dailynote(d, T, n.build_block(T, "Good day.", "Self-Care +5", "en", "Claude Code 1h"))
    got = n.read_diary(d, T)
    assert "Good day." in got and "Self-Care +5" in got and "Claude Code 1h" in got and "lifegame:diary" not in got
    (d / "2026-12-04.md").write_text("no block here")
    assert n.read_diary(d, "2026-12-04") == ""

with tempfile.TemporaryDirectory() as d:                     # the vault's Dailynotes: template + the user's own text
    d = Path(d)
    (d / "DailyTemplate.md").write_text("---\n날짜: {{date}}\n---\n## 🪵 Inbox\n - \n")
    n.upsert_dailynote(d, T, n.build_block(T, "First.", "x", "en"))
    first = (d / f"{T}.md").read_text()
    assert first.startswith(f"---\n날짜: {T}\n---\n## 🪵 Inbox") and "First." in first
    (d / f"{T}.md").write_text(first.replace(" - \n", " - wrote this myself\n") + "\nmy closing note\n")
    n.upsert_dailynote(d, T, n.build_block(T, "Second.", "x", "en"))   # redo: only the block changes
    again = (d / f"{T}.md").read_text()
    assert "wrote this myself" in again and "my closing note" in again and "Second." in again and "First." not in again
print("diary dates self-test ok")
