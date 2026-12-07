"""Google Calendar API: read and write the primary calendar.

One-time sign-in:  .venv/bin/python -m processor.gcal auth
Files (both git-ignored): google_oauth.json (OAuth client from Google Cloud), google_token.json (saved sign-in).
Scope is calendar.events only: read and write events, nothing else in the account.
"""
import logging
import os
import sys
from datetime import date, datetime, time, timedelta
from pathlib import Path

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build

logging.getLogger("googleapiclient.discovery_cache").setLevel(logging.ERROR)

ROOT = Path(__file__).resolve().parent.parent
CLIENT = ROOT / "google_oauth.json"
TOKEN = ROOT / "google_token.json"
SCOPES = ["https://www.googleapis.com/auth/calendar.events"]
MAX_TITLE = 80
TASK_MARK = "Added by LifeGame /todo"  # in the description: marks events that are LifeGame tasks


def ready() -> bool:
    return TOKEN.exists()


def _save(creds: Credentials) -> None:
    TOKEN.write_text(creds.to_json(), encoding="utf-8")
    os.chmod(TOKEN, 0o600)


def _creds() -> Credentials:
    creds = Credentials.from_authorized_user_file(str(TOKEN), SCOPES)
    if not creds.valid and creds.refresh_token:
        creds.refresh(Request())
        _save(creds)
    return creds


def auth() -> None:
    """Opens the browser for Google sign-in and saves the token."""
    flow = InstalledAppFlow.from_client_secrets_file(str(CLIENT), SCOPES)
    _save(flow.run_local_server(port=0, open_browser=True))


def _svc():
    return build("calendar", "v3", credentials=_creds(), cache_discovery=False)


def _clean(s: str) -> str:
    s = " ".join(str(s).split())
    return (s[:MAX_TITLE] + "…") if len(s) > MAX_TITLE else (s or "(no title)")


def _event(e: dict) -> dict:
    """API event → same shape as calendar_feed.parse (local naive times)."""
    s, en = e["start"], e.get("end", e["start"])
    if "date" in s:
        st = datetime.combine(date.fromisoformat(s["date"]), time())
        end = datetime.combine(date.fromisoformat(en["date"]), time())
        all_day = True
    else:
        st = datetime.fromisoformat(s["dateTime"]).astimezone().replace(tzinfo=None)
        end = datetime.fromisoformat(en["dateTime"]).astimezone().replace(tzinfo=None)
        all_day = False
    return {"uid": e.get("iCalUID", e["id"]), "id": e["id"], "start": st, "end": end,
            "all_day": all_day, "title": _clean(e.get("summary", "")),
            "lg_task": TASK_MARK in (e.get("description") or "")}


def list_events(start: datetime, end: datetime) -> list[dict]:
    out, token = [], None
    while True:
        r = _svc().events().list(
            calendarId="primary", singleEvents=True, orderBy="startTime", pageToken=token,
            timeMin=start.astimezone().isoformat(), timeMax=end.astimezone().isoformat()).execute()
        out += [_event(e) for e in r.get("items", []) if e.get("status") != "cancelled"]
        token = r.get("nextPageToken")
        if not token:
            return out


def add_event(title: str, start: datetime, minutes: int = 60) -> dict:
    """Timed event in local time."""
    body = {"summary": _clean(title),
            "start": {"dateTime": start.astimezone().isoformat()},
            "end": {"dateTime": (start + timedelta(minutes=minutes)).astimezone().isoformat()}}
    return _event(_svc().events().insert(calendarId="primary", body=body).execute())


def add_all_day(title: str, day: date) -> dict:
    """All-day event = a task for that day."""
    body = {"summary": _clean(title), "description": TASK_MARK, "start": {"date": day.isoformat()},
            "end": {"date": (day + timedelta(days=1)).isoformat()}}
    return _event(_svc().events().insert(calendarId="primary", body=body).execute())


if __name__ == "__main__":
    if sys.argv[1:] == ["auth"]:
        if not CLIENT.exists():
            raise SystemExit(f"Missing {CLIENT}. Download the OAuth client JSON first.")
        auth()
        print("Signed in. Token saved to", TOKEN)
    elif sys.argv[1:] == ["check"]:
        now = datetime.now()
        print(len(list_events(now, now + timedelta(days=7))), "events in the next 7 days")
    else:
        print("usage: python -m processor.gcal auth|check")
