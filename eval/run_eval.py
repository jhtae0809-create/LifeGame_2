#!/usr/bin/env python3
"""Accuracy check on real chat messages: does the AI pick the right action, stat, and routine quest?

eval/messages.csv holds 50 messages sampled from the real Telegram logs with the expected answers.
Blank cell = not scored, "-" = should be empty (no quest). Scoring is plain Python string matching.

Run from the v2 folder:
  .venv/bin/python eval/run_eval.py            ask the AI (~90 Haiku calls, a few cents), save eval/results.json, write the report
  .venv/bin/python eval/run_eval.py --report   rebuild eval/report.md from results.json only (no API; use after fixing labels)
"""
import csv
import json
import sys
from collections import Counter
from pathlib import Path

import yaml
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
load_dotenv(ROOT / ".env")

EVAL = ROOT / "eval"
FIELDS = ("route", "is_activity", "stat", "quest")
NAMES = {"route": "Action", "is_activity": "Is it an activity", "stat": "Stat", "quest": "Routine quest"}
MEANING = {
    "route": "Which tool the agent picks first. `log_activity` = log it for XP, `add_event` = put it on the calendar, "
             "`show` = open a screen (status, plan, apps...), `answer_help` = explain LifeGame, `reply` = just talk. "
             "Counted right if the expected tool is among the tools it called.",
    "is_activity": "Only for messages routed to log_activity: is this a real activity that earns XP (`true`) "
                   "or just a note/feeling (`false`)?",
    "stat": "Only for real activities: which of the 6 stats gets the XP "
            "(Intelligence, Diligence, Fitness, Mental, Social, Self-Care). `-` = none.",
    "quest": "Does the message check off a routine quest: `Wake-up`, `Bedtime`, or `-` (none).",
}


def score(rows: list[dict], got: list[dict]) -> dict[str, tuple[int, int]]:
    """field -> (correct, scored). Pure, so it can be tested without the API."""
    out = {}
    for field in FIELDS:
        pairs = [(r[field], g.get(field)) for r, g in zip(rows, got) if r[field] != "" and field in g]
        ok = sum(_match(field, want, have) for want, have in pairs)
        out[field] = (ok, len(pairs))
    return out


def _match(field: str, want: str, have) -> bool:
    if field == "route":
        return want in have                      # the router may call more than one tool
    if field == "is_activity":
        return want == str(bool(have)).lower()
    return (have or "-") == want


def _shown(field: str, have) -> str:
    """How an answer is printed in the report."""
    if field == "route":
        return " + ".join(have) or "-"
    if field == "is_activity":
        return str(bool(have)).lower()
    return have or "-"


def _pct(ok: int, n: int) -> str:
    return f"{ok}/{n} ({ok / n:.0%})" if n else "-"


def render(rows: list[dict], got: list[dict], model: str, first: list[dict] | None = None) -> str:
    """The whole report as markdown. Pure: everything is counted here in Python.
    `first` = the classifier's answers before the second check, shown as a comparison column."""
    s_all = score(rows, got)
    out = ["# LifeGame accuracy eval", "",
           f"{len(rows)} real messages from the Telegram logs (Korean ones translated to English), model `{model}`.",
           "", "Labels were drafted by Claude and need a human check, so treat the numbers as a first pass.", "",
           "## Summary", ""]
    if first:
        s_first = score(rows, first)
        n_checked = sum(a != b for a, b in zip(first, got))
        out += [f"The second check (`check_model`) changed the answer on {n_checked} message(s).", "",
                "| Field | First model only | With second check |", "|---|---|---|"]
        out += [f"| {NAMES[f]} | {_pct(*s_first[f])} | {_pct(*s_all[f])} |" for f in FIELDS]
    else:
        out += ["| Field | Score |", "|---|---|"] + [f"| {NAMES[f]} | {_pct(*s_all[f])} |" for f in FIELDS]

    out += ["", "## Fields and their categories", ""]
    for f in FIELDS:
        pairs = [(r[f], _shown(f, g[f])) for r, g in zip(rows, got) if r[f] != "" and f in g]
        want_c = Counter(w for w, _ in pairs)
        out += [f"### {NAMES[f]} (`{f}`)", "", MEANING[f], "",
                "Expected categories: " + ", ".join(f"`{k}` {v}" for k, v in want_c.most_common()), ""]
        # confusion table: rows = expected, columns = what the AI answered
        cols = sorted({h for _, h in pairs}, key=lambda h: (-sum(1 for _, x in pairs if x == h), h))
        out += ["| Expected \\ Got | " + " | ".join(f"`{c}`" for c in cols) + " |",
                "|---|" + "---|" * len(cols)]
        for w, _ in want_c.most_common():
            cells = [sum(1 for ww, h in pairs if ww == w and h == c) for c in cols]
            out.append(f"| `{w}` | " + " | ".join(str(n) if n else "" for n in cells) + " |")
        out.append("")

    out += ["## Miss types", "", "Every wrong answer, grouped by what was expected and what came back.", ""]
    groups: dict[tuple, list[str]] = {}
    for r, g in zip(rows, got):
        for f in FIELDS:
            if r[f] != "" and f in g and not _match(f, r[f], g[f]):
                groups.setdefault((f, r[f], _shown(f, g[f])), []).append(f"{r['time']} {r['text'][:70]}")
    if not groups:
        out.append("No misses.")
    for (f, w, h), msgs in sorted(groups.items(), key=lambda x: (FIELDS.index(x[0][0]), -len(x[1]))):
        out += [f"**{NAMES[f]}: expected `{w}`, got `{h}`** ({len(msgs)})", ""] + [f"- {m}" for m in msgs] + [""]

    out += ["## All messages", "", "✗ marks a wrong field. Blank = not scored.", "",
            "| # | Sent | Message | Action | Activity | Stat | Quest |", "|---|---|---|---|---|---|---|"]
    for i, (r, g) in enumerate(zip(rows, got), 1):
        cells = []
        for f in FIELDS:
            if r[f] == "" or f not in g:
                cells.append("")
            else:
                h = _shown(f, g[f])
                cells.append(h if _match(f, r[f], g[f]) else f"✗ {h} (want {r[f]})")
        text = r["text"][:60].replace("|", "/")
        out.append(f"| {i} | {r['date'][5:]} {r['time']} | {text} | " + " | ".join(cells) + " |")
    return "\n".join(out) + "\n"


def ask(rows: list[dict], cfg: dict) -> list[dict]:
    from processor import claude_client
    """-> (final answers, first-model answers). The second check runs only where the bot would run it."""
    model, check, stats, routines = cfg["classify"]["model"], cfg["classify"].get("check_model"), \
        list(cfg["stats"]), cfg["routines"]
    got, first = [], []
    fields = lambda c: {"is_activity": c.is_activity, "stat": c.stat if c.is_activity else None, "quest": c.quest}
    for i, r in enumerate(rows, 1):
        ctx = f"Now: {r['date']} {r['time']}."
        g = {"route": [n for n, _ in claude_client.agent_route(r["text"], ctx, model)]}
        g1 = dict(g)
        if r["route"] == "log_activity":
            kw = dict(routines=routines, now_hhmm=r["time"], lang="en")
            c = claude_client.classify(r["text"], stats, model, **kw)
            if c:
                g1.update(fields(c))
            if check and claude_client.needs_check(c):
                c = claude_client.classify(r["text"], stats, check, **kw) or c
            if c:
                g.update(fields(c))
        got.append(g)
        first.append(g1)
        print(f"{i}/{len(rows)}", end="\r", flush=True)
    return got, first


def main(rebuild: bool) -> None:
    cfg = yaml.safe_load((ROOT / "config.yaml").read_text(encoding="utf-8"))
    rows = list(csv.DictReader((EVAL / "messages.csv").open(encoding="utf-8")))
    res = EVAL / "results.json"
    if rebuild:
        saved = json.loads(res.read_text(encoding="utf-8"))
        by_text = {s["text"]: s for s in saved["rows"]}
        rows = [r for r in rows if r["text"] in by_text]          # messages added later need a full run
        got, model = [by_text[r["text"]]["got"] for r in rows], saved["model"]
        first = [by_text[r["text"]].get("first") for r in rows]
        first = None if None in first else first
    else:
        (got, first), c = ask(rows, cfg), cfg["classify"]
        model = c["model"] + (f" + second check {c['check_model']}" if c.get("check_model") else "")
        res.write_text(json.dumps({"model": model, "rows": [{"text": r["text"], "got": g, "first": f}
                                                            for r, g, f in zip(rows, got, first)]},
                                  ensure_ascii=False, indent=1), encoding="utf-8")
    report = render(rows, got, model, first)
    (EVAL / "report.md").write_text(report, encoding="utf-8")
    print("\n" + report.split("## Fields")[0])


if __name__ == "__main__":
    if sys.argv[1:] == ["--self-test"]:
        rows = [{"date": "2026-12-04", "time": "10:00", "text": "gym", "route": "log_activity",
                 "is_activity": "true", "stat": "Fitness", "quest": "-"},
                {"date": "2026-12-04", "time": "11:00", "text": "hi", "route": "reply",
                 "is_activity": "", "stat": "", "quest": ""}]
        got = [{"route": ["log_activity", "add_event"], "is_activity": True, "stat": "Fitness", "quest": "Wake-up"},
               {"route": ["show"]}]
        assert score(rows, got) == {"route": (1, 2), "is_activity": (1, 1), "stat": (1, 1), "quest": (0, 1)}
        md = render(rows, got, "m")
        assert "| Action | 1/2 (50%) |" in md, md
        first = [dict(got[0], stat="-"), got[1]]
        md2 = render(rows, got, "m", first)
        assert "| Stat | 0/1 (0%) | 1/1 (100%) |" in md2 and "changed the answer on 1 message" in md2, md2
        assert "**Action: expected `reply`, got `show`** (1)" in md and "✗ Wake-up (want -)" in md, md
        print("eval self-test OK")
    else:
        main(rebuild=sys.argv[1:] == ["--report"])
