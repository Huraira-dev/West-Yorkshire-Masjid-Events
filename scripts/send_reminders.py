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


def event_id(e):
    return tag_safe(f"{e['masjid']}_{e['date']}_{e['start']}")


def masjid_id(e):
    return tag_safe(e.get("key") or e["masjid"])


def send(rest_key, e, heading, body, tags, send_at=None):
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
    if send_at:
        # OneSignal holds the alert and sends it at this time
        payload["send_after"] = send_at.astimezone(dt.timezone.utc).strftime("%Y-%m-%d %H:%M:%S GMT+0000")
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
        if start <= now or start > now + dt.timedelta(days=7):
            continue
        eid = event_id(e)
        mid = masjid_id(e)
        ekey = eid

        # Alerts are scheduled in OneSignal for their exact time, so they don't depend on this job running then.
        # OneSignal checks the tags when it sends, so a reminder turned off before then is not sent.
        # 1 hour before
        k1 = "1h|" + ekey
        when1 = start - LEAD
        if k1 not in sent and now < start:
            send_at = when1 if when1 > now else None  # None = send now
            tags = [f"ev_1h_{eid}", f"m_1h_{mid}"]
            if send(rest_key, e, "Starts in 1 hour", f"{e['title']} at {e['start']}, {e['masjid']}", tags, send_at):
                sent[k1] = (send_at or now).isoformat()
                changed = True

        # Morning of the event (only for events starting after 9am)
        ka = "am|" + ekey
        morning = dt.datetime.combine(start.date(), dt.time(MORNING_HOUR, 0), tzinfo=LONDON)
        if ka not in sent and start.time() >= MORNING_MIN_START and now < start:
            send_at = morning if morning > now else None
            tags = [f"ev_am_{eid}", f"m_am_{mid}"]
            if send(rest_key, e, "Today", f"{e['title']} at {e['start']}, {e['masjid']}", tags, send_at):
                sent[ka] = (send_at or now).isoformat()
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
