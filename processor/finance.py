"""LifeGame money tracking: a 'wealth' screen tied to your real assets.

Design: 0 LLM tokens. Input is Telegram commands, all math is Python.
finance.jsonl (append-only): {ts, type: income|spend|asset_set, amount, memo}
Total assets = last asset_set amount + (income - spending) after it.
"""

import json
from datetime import datetime, timedelta
from pathlib import Path

from processor import prefs


def log_tx(path: str, tx_type: str, amount: int, memo: str) -> None:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    entry = {
        "ts": prefs.clock().isoformat(timespec="seconds"),
        "type": tx_type,
        "amount": amount,
        "memo": memo,
    }
    with p.open("a", encoding="utf-8") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")


def _load(path: str) -> list[dict]:
    p = Path(path)
    if not p.exists():
        return []
    out = []
    for line in p.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            out.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return out


def total_asset(path: str) -> tuple[int, bool]:
    """(total assets, whether a base was set). Last asset_set + income-spending after it (file order)."""
    entries = _load(path)
    base, base_idx, has_base = 0, -1, False
    for i, e in enumerate(entries):
        if e["type"] == "asset_set":
            base, base_idx, has_base = e["amount"], i, True
    total = base
    for e in entries[base_idx + 1:]:
        if e["type"] == "income":
            total += e["amount"]
        elif e["type"] == "spend":
            total -= e["amount"]
    return total, has_base


def week_flows(path: str, now: datetime | None = None) -> tuple[int, int]:
    """This week's (income, spending), from Monday 00:00."""
    now = now or prefs.clock()
    monday = (now - timedelta(days=now.weekday())).replace(
        hour=0, minute=0, second=0, microsecond=0)
    income = spend = 0
    for e in _load(path):
        ts = datetime.fromisoformat(e["ts"])
        if ts < monday:
            continue
        if e["type"] == "income":
            income += e["amount"]
        elif e["type"] == "spend":
            spend += e["amount"]
    return income, spend


def recent(path: str, n: int = 5) -> list[dict]:
    return [e for e in _load(path) if e["type"] in ("income", "spend")][-n:]


def money_text(path: str) -> str:
    """/money summary (system-window format)."""
    total, has_base = total_asset(path)
    income, spend = week_flows(path)
    lines = ["💰 WEALTH", "━━━━━━━━━━━━━━━━━━"]
    if has_base:
        lines.append(f"Total assets  {total:,}")
    else:
        lines.append("Total assets  not set (set with /asset amount)")
    lines.append(f"This week +{income:,} / -{spend:,}")
    net = income - spend
    sign = "+" if net >= 0 else ""
    lines.append(f"Weekly net {sign}{net:,}")
    rec = recent(path)
    if rec:
        lines.append("━━━━━━━━━━━━━━━━━━")
        for e in rec:
            mark = "＋" if e["type"] == "income" else "－"
            memo = f" {e['memo']}" if e.get("memo") else ""
            lines.append(f"{mark}{e['amount']:,}{memo}  ({e['ts'][5:10]})")
    return "\n".join(lines)


def parse_amount(s: str) -> int | None:
    """Turns '12000', '12,000', '12k', '1.5m' into an integer amount."""
    s = s.strip().replace(",", "").lower()
    try:
        if s.endswith("m"):
            return int(float(s[:-1]) * 1_000_000)
        if s.endswith("k"):
            return int(float(s[:-1]) * 1_000)
        return int(float(s))
    except ValueError:
        return None
