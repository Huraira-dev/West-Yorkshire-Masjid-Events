# Reads the public Google calendars and writes events.json for the website.
import datetime, json, re, urllib.parse, urllib.request
from zoneinfo import ZoneInfo

import icalendar
import recurring_ical_events

LON = ZoneInfo("Europe/London")
FEEDS = [
    ("West Yorkshire", "5db8d444fa7a6ddc12d39d2930b8aad110ef1692312cb30cb7d7a80616e5aab9@group.calendar.google.com"),
    ("Leicester", "5ojcr1mks5c4q1li0j3litopfs@group.calendar.google.com"),
]
# West Yorkshire calendar names -> (page key, display name, colour)
WY_MAP = {
    "JMAH": ("jmah", "JMAH Halifax", "#1d7a6e"),
    "Quraish": ("quraish", "Quraish (Leeds)", "#2c5597"),
    "IslamDewsbury": ("dewsbury", "IslamDewsbury", "#8a4b12"),
    "Bab Ul Islam": ("babul", "Bab Ul Islam (Wakefield)", "#a3253b"),
    "Ibrahim": ("ibrahim", "Ibrahim (Huddersfield)", "#7b2d8e"),
    "Al-Rahmah": ("rahmah", "Al-Rahmah (Leeds)", "#2e7d32"),
    "IB Centre": ("ibc", "IB Centre (Bradford)", "#c2410c"),
    "BD5": ("bd5", "BD5 Masjid (Bradford)", "#4a5568"),
    "Muhammadi": ("muhammadi", "Muhammadi (Bradford)", "#9d174d"),
    "Online": ("online", "Online", "#0e7490"),
    "GLM": ("glm", "GLM conference", "#0f5132"),
    "GLM Arabic": ("glm_ar", "GLM arabic only", "#7a4b0f"),
}
# Titles containing these words are left off the page
EXCLUDE = ["conference", "fajr", "winter challenge", "samā", "sama'", "intensive", "dawrah", "journey to the hereafter"]
PALETTE = ["#1d7a6e", "#2c5597", "#8a4b12", "#a3253b", "#7b2d8e", "#2e7d32", "#c2410c", "#4a5568",
           "#9d174d", "#0e7490", "#6d28d9", "#b45309"]


def fetch(cal_id):
    url = "https://calendar.google.com/calendar/ical/" + urllib.parse.quote(cal_id) + "/public/basic.ics"
    with urllib.request.urlopen(url, timeout=60) as r:
        return r.read()


def main():
    today = datetime.datetime.now(LON).date()
    start = datetime.datetime.combine(today - datetime.timedelta(days=7), datetime.time(0), LON)
    end = datetime.datetime.combine(today + datetime.timedelta(days=90), datetime.time(0), LON)
    colors, out, seen = {}, [], set()

    for region, cal_id in FEEDS:
        cal = icalendar.Calendar.from_ical(fetch(cal_id))
        for comp in recurring_ical_events.of(cal).between(start, end):
            summary = str(comp.get("SUMMARY", "")).strip()
            if "🕌" not in summary or any(x in summary.lower() for x in EXCLUDE):
                continue
            ds = comp.decoded("DTSTART")
            if not isinstance(ds, datetime.datetime):
                continue
            de = comp.decoded("DTEND", None)
            s_l = ds.astimezone(LON)
            e_l = (de if isinstance(de, datetime.datetime) else ds + datetime.timedelta(minutes=45)).astimezone(LON)

            topic, rest = (summary.split("🕌", 1) + [""])[:2]
            masjid = re.split(r"⏰|📍|👤", rest)[0].strip()
            speaker = rest.split("👤", 1)[1].strip() if "👤" in rest else ""
            # Arabic-only GLM sessions have Arabic titles, so they get their own tick box
            if masjid == "GLM" and re.search(r"[\u0600-\u06FF]", topic):
                masjid = "GLM Arabic"

            if region == "West Yorkshire":
                if masjid not in WY_MAP:
                    continue
                # Conference events drop off the page once the last session has ended
                if WY_MAP[masjid][0].startswith("glm") and e_l < datetime.datetime.now(LON):
                    continue
                key, name, color = WY_MAP[masjid]
            else:
                slug = re.sub(r"[^a-z0-9]+", "-", masjid.lower()).strip("-")
                key = region + "/" + slug
                name = masjid
                if key not in colors:
                    colors[key] = PALETTE[len(colors) % len(PALETTE)]
                color = colors[key]

            desc = str(comp.get("DESCRIPTION", ""))
            pdf_m = re.search(r"📄\s*PDF:\s*(https?://\S+)", desc)
            pdf = pdf_m.group(1) if pdf_m else ""
            body = re.sub(r"📄[^\n]*\n?", "", desc)
            body = re.sub(r"Source:[^\n]*\n?", "", body)
            body = re.sub(r"https?://\S+", "", body)
            body = re.sub(r"\s+", " ", body).strip()[:400]

            date = s_l.date().isoformat()
            ident = (key, date, s_l.strftime("%H:%M"), topic.strip())
            if ident in seen:
                continue
            seen.add(ident)
            out.append({
                "key": key, "region": region, "masjid": name, "color": color,
                "date": date, "start": s_l.strftime("%H:%M"), "end": e_l.strftime("%H:%M"),
                "title": topic.strip(), "speaker": speaker,
                "location": str(comp.get("LOCATION", "") or ""), "desc": body, "pdf": pdf,
            })

    out.sort(key=lambda e: (e["date"], e["start"]))
    try:
        with open("events.json", encoding="utf-8") as f:
            previous = json.load(f).get("events")
    except (OSError, ValueError, AttributeError):
        previous = None
    if previous == out:
        print("no event changes; events.json left as is")
        return
    with open("events.json", "w", encoding="utf-8") as f:
        json.dump({"updated": datetime.datetime.now(LON).isoformat(timespec="minutes"), "events": out},
                  f, ensure_ascii=False, indent=0)
    print("events written:", len(out))


if __name__ == "__main__":
    main()
