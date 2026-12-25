"""Send event reminders through OneSignal.

Runs from GitHub Actions every 15 minutes. Reads events.json (written by update_events.py) and
schedules, for each upcoming event, every alert that OneSignal sends at its exact time:
  - morning alerts am8 ... am12: at that hour on the day, only if it is before the start
  - alerts b5 ... b60: that many minutes before the start
Each alert goes to OneSignal users tagged ev_<type>_<event> = 1 or m_<type>_<masjid> = 1. The page's
settings set those tags, so each person only gets the alerts they chose.
Scheduled alerts are recorded in reminders_sent.json so nothing is scheduled twice.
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
# Day-of times as HHMM: on the hour 8am-6pm, plus 8:30am and 9:30am. Must match DAY_TIMES in index.html
DAY_TIMES = sorted([h * 100 for h in range(8, 19)] + [830, 930])
# Minutes before the start. Must match BEFORE_OPTIONS in index.html
BEFORE_MINUTES = [5, 10, 15, 30, 45, 60, 120, 180, 360, 720, 1440, 2880, 10080]
MAX_AHEAD = dt.timedelta(days=30)   # OneSignal allows scheduling up to 30 days ahead
SENT_FILE = "reminders_sent.json"


def alert_name(hhmm):
    # On-the-hour times keep the old "am<hour>" name so existing subscribers still match
    hh, mm = divmod(hhmm, 100)
    return f"am{hh}" if mm == 0 else f"am{hhmm}"


def before_heading(m):
    if m < 60:
        return f"Starts in {m} minutes"
    if m < 1440:
        n = m // 60
        return f"Starts in {n} hour" + ("" if n == 1 else "s")
    n = m // 1440
    return f"Starts in {n} day" + ("" if n == 1 else "s")


def tag_safe(s):
    # Must match tagSafe() in index.html
    return re.sub(r"[^a-z0-9]+", "_", str(s).lower()).strip("_")


def event_id(e):
    # Must match eventId() in index.html, which uses the masjid key, not the display name
    return tag_safe(f"{e.get('key') or e['masjid']}_{e['date']}_{e['start']}")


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
            if not result.get("id"):
                # OneSignal returns no id when no subscriber matches; report it so the alert is retried
                print("no recipients:", heading, e["title"], result.get("errors"), file=sys.stderr)
                return False
            print("scheduled", heading, e["title"], "->", result.get("id"), "recipients:", result.get("recipients"))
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
    changed = False

    for e in events:
        start = dt.datetime.fromisoformat(f"{e['date']}T{e['start']}").replace(tzinfo=LONDON)
        if start <= now or start > now + dt.timedelta(days=31):
            continue
        eid = event_id(e)
        mid = masjid_id(e)
        title = f"{e['title']} at {e['start']}, {e['masjid']}"

        # Day-of alerts at a fixed time
        for hhmm in DAY_TIMES:
            alert = alert_name(hhmm)
            key = f"{alert}|{eid}"
            hh, mm = divmod(hhmm, 100)
            when = dt.datetime.combine(start.date(), dt.time(hh, mm), tzinfo=LONDON)
            if key in sent or when <= now or when >= start or when > now + MAX_AHEAD:
                continue
            if hhmm == 800 and f"am|{eid}" in sent:   # first version sent its morning alert at 8am
                continue
            if send(rest_key, e, "Today", title, [f"ev_{alert}_{eid}", f"m_{alert}_{mid}"], when):
                sent[key] = when.isoformat()
                changed = True

        # Alerts before the start
        for m in BEFORE_MINUTES:
            alert = f"b{m}"
            key = f"{alert}|{eid}"
            when = start - dt.timedelta(minutes=m)
            if key in sent or when <= now or when > now + MAX_AHEAD:
                continue
            if m == 60 and f"1h|{eid}" in sent:  # first version's 1-hour alert
                continue
            if send(rest_key, e, before_heading(m), title, [f"ev_{alert}_{eid}", f"m_{alert}_{mid}"], when):
                sent[key] = when.isoformat()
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
