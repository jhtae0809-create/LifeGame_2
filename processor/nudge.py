"""Hourly check-in: one low-pressure line asking what you are up to (0 LLM tokens).

The reminder sends one per hour. Skipped if you just logged (do not break the flow).
Lines are random from a pool per time of day. The tone never demands an answer.
"""

import random

# (start hour, pool): uses the last bucket whose start hour <= now
_POOLS = [
    (6, ["Good morning. What's the plan for today?",
         "What kind of day are you heading into?",
         "Sleep well? What's first on the agenda?",
         "Had breakfast? What are you up to today?",
         "If you could get just one thing done today, what would it be?"]),
    (10, ["How's the morning going?",
          "What are you focused on right now?",
          "Coffee yet? What are you working on?",
          "What have you done so far this morning?"]),
    (12, ["Having a good lunch?",
          "What was for lunch?",
          "Did you eat? How was the morning?"]),
    (14, ["How's the afternoon treating you?",
          "What's in your hands right now?",
          "Sleepy afternoon. What are you up to?",
          "A short break is fine too. What have you done so far?",
          "Anything from today's plan done yet?"]),
    (18, ["Had dinner yet?",
          "What was the best moment of today?",
          "Done for the day? How did it go?",
          "What are you doing this evening?"]),
    (21, ["How was your day?",
          "Anything still left to do?",
          "Anything from today you haven't logged?",
          "Want to leave one line about today before you wrap up?",
          "How are you winding down?"]),
]


def pick(hour: int, lang: str = "en") -> str:
    _, pool = next(p for p in reversed(_POOLS) if hour >= p[0]) if hour >= 6 else _POOLS[-1]
    return random.choice(pool)


if __name__ == "__main__":  # self-test: python -m processor.nudge
    assert pick(9) in _POOLS[0][1]
    assert pick(12) in _POOLS[2][1]
    assert pick(23) in _POOLS[-1][1] and pick(1) in _POOLS[-1][1]   # after midnight is still night
    print("ok")
