"""Sponsored line in the morning briefing (the business model: shops pay to appear there).

Python picks the ad by keyword match against the player's interests and today's schedule and to-dos.
Matching runs on this Mac: no chat text or calendar title goes to the shop or to the AI. The shop only
gets counts (each line shown is logged to events.jsonl as kind "sponsor"). No keyword match -> no ad.
shortcut: ads are a fixed demo list here; a real version loads paying shops from a database.
"""
import re
from typing import Optional

DEMO_ADS = [
    {"name": "Cafe Bloom (demo shop)",
     "text": "Quiet study tables and outlets. 10% off with code BLOOM10.",
     "keywords": ["study", "hw", "homework", "exam", "project", "presentation", "report", "essay"]},
    {"name": "IronWorks Gym (demo shop)",
     "text": "First week free for students.",
     "keywords": ["gym", "workout", "run", "fitness", "lift", "exercise"]},
    {"name": "PromptLab (demo tool)",
     "text": "Hosted notebooks for LLM projects. Free student tier.",
     "keywords": ["ai", "agent", "llm", "python", "github", "machine learning"]},
]


def pick(texts: list[str], ads: list[dict] = DEMO_ADS) -> Optional[tuple[dict, str]]:
    """(ad, matched word) for the ad with the most keyword hits; None when nothing matches."""
    blob = " ".join(texts).lower()
    best = None
    for ad in ads:
        hits = [k for k in ad["keywords"] if re.search(rf"\b{re.escape(k)}", blob)]
        if hits and (best is None or len(hits) > len(best[1])):
            best = (ad, hits)
    return (best[0], best[1][0]) if best else None


def render(ad: dict, word: str) -> str:
    return f"📣 Sponsored · {ad['name']}\n{ad['text']}"


if __name__ == "__main__":
    ad, word = pick(["DS 330 hw6", "15:00 Meeting with teammate"])
    assert ad["name"].startswith("Cafe Bloom") and word == "hw", (ad, word)
    assert pick(["#ai agents"])[0]["name"].startswith("PromptLab")
    assert pick(["brunch with mom"]) is None             # "run" must not match inside "brunch"
    assert pick([]) is None
    assert render(ad, word).startswith("📣 Sponsored · Cafe Bloom")
    print("sponsor self-test OK")
