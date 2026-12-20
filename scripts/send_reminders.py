"""Send event reminders through OneSignal.

Runs from GitHub Actions every 15 minutes. Reads events.json (written by update_events.py),
and for each upcoming event sends:
  - a morning alert at 08:00 London time on the day, if the event starts after 09:00
  - an alert 1 hour before the start
Recipients are OneSignal users tagged ev_<event> = 1, or m_<masjid> = 1 (set by the page's Remind me buttons).
Sent alerts are recorded in reminders_sent.json so nothing is sent twice.
"""
import datetime as dt
import json
import os
import re
import sys
import urllib.error
import urllib.request
from zoneinfo import ZoneInfo

APP_ID = "16316e3d-6740-44ed-a56a-5bf1369b3779"
SITE_URL = "https://huraira-dev.github.io/West-Yorkshire-Masjid-Events/"
LONDON = ZoneInfo("Europe/London")
MORNING_HOUR = 8
MORNING_MIN_START = dt.time(9, 0)
LEAD = dt.timedelta(hours=1)
SENT_FILE = "reminders_sent.json"


def tag_safe(s):
    # Must match tagSafe() in index.html
    return re.sub(r"[^a-z0-9]+", "_", str(s).lower()).strip("_")


def event_tag(e):
    return "ev_" + tag_safe(f"{e['masjid']}_{e['date']}_{e['start']}")


def masjid_tag(e):
    return "m_" + tag_safe(e.get("key") or e["masjid"])


def send(rest_key, e, heading, body, tags):
    filters = []
    for i, t in enumerate(tags):
        if i:
            filters.append({"operator": "OR"})
        filters.append({"field": "tag", "key": t, "relation": "=", "value": "1"})
    payload = {
        "app_id": APP_ID,
        "filters": filters,
        "headings": {"en": heading},
        "contents": {"en": body},
        "url": SITE_URL,
        "target_channel": "push",
    }
    req = urllib.request.Request(
        "https://api.onesignal.com/notifications",
        data=json.dumps(payload).encode(),
        headers={"Authorization": f"Key {rest_key}", "Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            result = json.loads(r.read().decode())
            print("sent", e["title"], "->", result.get("id"), "recipients:", result.get("recipients"))
            return True
    except urllib.error.HTTPError as err:
        print("OneSignal error", err.code, err.read().decode()[:300], file=sys.stderr)
        return False


def main():
    rest_key = os.environ.get("ONESIGNAL_REST_KEY", "").strip()
    if not rest_key:
        print("ONESIGNAL_REST_KEY is not set; nothing sent.", file=sys.stderr)
        return 1

    with open("events.json", encoding="utf-8") as f:
        events = json.load(f)["events"]
    try:
        with open(SENT_FILE, encoding="utf-8") as f:
            sent = json.load(f)
    except FileNotFoundError:
        sent = {}

    now = dt.datetime.now(LONDON)
    today = now.date()
    changed = False

    for e in events:
        start = dt.datetime.fromisoformat(f"{e['date']}T{e['start']}").replace(tzinfo=LONDON)
        if start <= now:
            continue
        tags = [event_tag(e)]
        mt = masjid_tag(e)
        tags.append(mt)
        ekey = event_tag(e)

        # 1 hour before
        k1 = "1h|" + ekey
        if k1 not in sent and now >= start - LEAD:
            if send(rest_key, e, "Starts in 1 hour", f"{e['title']} at {e['start']}, {e['masjid']}", tags):
                sent[k1] = now.isoformat()
                changed = True

        # Morning of the event
        ka = "am|" + ekey
        morning = dt.datetime.combine(start.date(), dt.time(MORNING_HOUR, 0), tzinfo=LONDON)
        if (
            ka not in sent
            and start.date() == today
            and start.time() >= MORNING_MIN_START
            and now >= morning
            and now < start
        ):
            if send(rest_key, e, "Today", f"{e['title']} at {e['start']}, {e['masjid']}", tags):
                sent[ka] = now.isoformat()
                changed = True

    # Drop records for events that have already passed, so the file stays small
    cutoff = (now - dt.timedelta(days=2)).isoformat()
    before = len(sent)
    sent = {k: v for k, v in sent.items() if v >= cutoff}
    changed = changed or len(sent) != before

    if changed:
        with open(SENT_FILE, "w", encoding="utf-8") as f:
            json.dump(sent, f, indent=2, sort_keys=True)
        print("updated", SENT_FILE)
    else:
        print("nothing due")
    return 0


if __name__ == "__main__":
    sys.exit(main())
