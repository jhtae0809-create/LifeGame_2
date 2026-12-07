"""Claude Code work time: pulls only timestamps and project folders from session logs.

Conversation text is never parsed (regex on the timestamp and cwd fields only). 0 LLM tokens, all math here.
"""
import os
import re
from collections import defaultdict
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path.home() / ".claude" / "projects"
IDLE_MIN = 10  # gaps longer than this are not counted as work

_TS = re.compile(r'"timestamp":\s*"(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)(?:\.\d+)?Z"')
_CWD = re.compile(r'"cwd":\s*"([^"]+)"')


def _local(ts: str) -> datetime:
    """UTC 'YYYY-MM-DDTHH:MM:SS' -> local naive datetime."""
    utc = datetime.fromisoformat(ts + "+00:00")
    return utc.astimezone().replace(tzinfo=None)


def active_minutes(times: list[datetime], idle_min: int = IDLE_MIN) -> float:
    """Adds up only the gaps between sorted times that are idle_min or shorter."""
    times = sorted(times)
    lim = timedelta(minutes=idle_min)
    return sum(((b - a) for a, b in zip(times, times[1:]) if b - a <= lim), timedelta()).total_seconds() / 60


def scan(start: datetime, end: datetime, root: Path = ROOT) -> dict[str, float]:
    """Work minutes per project (folder name) in [start, end)."""
    per = defaultdict(list)
    for f in root.glob("*/*.jsonl"):
        if datetime.fromtimestamp(f.stat().st_mtime) < start:
            continue  # sessions that ended before the range are not even opened
        project = None
        times = []
        with f.open(encoding="utf-8", errors="ignore") as fh:
            for line in fh:
                m = _TS.search(line)
                if not m:
                    continue
                t = _local(m.group(1))
                if start <= t < end:
                    times.append(t)
                if project is None and (c := _CWD.search(line)):
                    project = os.path.basename(c.group(1).rstrip("/")) or c.group(1)
        if times:
            per[project or f.parent.name].extend(times)
    out = {p: round(active_minutes(ts)) for p, ts in per.items()}
    return {p: m for p, m in sorted(out.items(), key=lambda x: -x[1]) if m > 0}


def day_range(day: datetime) -> tuple[datetime, datetime]:
    s = day.replace(hour=0, minute=0, second=0, microsecond=0)
    return s, s + timedelta(days=1)


def fmt(mins: float) -> str:
    h, m = divmod(int(round(mins)), 60)
    return f"{h}h {m:02d}m" if h else f"{m}m"


if __name__ == "__main__":  # self-test
    import json, tempfile
    t0 = datetime(2026, 12, 2, 10, 0)
    # 0, 5, 9 min -> 9 min of work / the next 40 min gap is skipped / 49, 52 min -> 3 min -> 12 min total
    assert active_minutes([t0 + timedelta(minutes=x) for x in (0, 5, 9, 49, 52)]) == 12
    with tempfile.TemporaryDirectory() as d:
        p = Path(d) / "-Users-x-proj"
        p.mkdir()
        lines = []
        for x in (0, 5, 9):
            u = (t0 + timedelta(minutes=x)).astimezone().astimezone(__import__("datetime").timezone.utc)
            lines.append(json.dumps({"type": "user", "timestamp": u.strftime("%Y-%m-%dT%H:%M:%S.000Z"),
                                     "cwd": "/Users/x/MyProj", "message": {"content": "SECRET"}}))
        (p / "s.jsonl").write_text("\n".join(lines) + "\nnot json\n")
        got = scan(*day_range(t0), root=Path(d))
        assert got == {"MyProj": 9}, got
    print("ai_usage self-test OK")
    print({p: fmt(m) for p, m in scan(*day_range(datetime.now())).items()})
