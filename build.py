#!/usr/bin/env python3
"""Build a single-file static schedule page for ILAS 2026.

Pulls the Indico timetable JSON, normalizes it, and writes a single
self-contained HTML file with the data embedded.
"""
import json
import re
import urllib.request
from pathlib import Path

TIMETABLE_URL = "https://indico.math.vt.edu/export/timetable/2.json?detail=contributions"
HERE = Path(__file__).parent
RAW_CACHE = HERE / "timetable.raw.json"
OUT_HTML = HERE / "index.html"
TEMPLATE = HERE / "template.html"


def fetch_timetable() -> dict:
    if RAW_CACHE.exists():
        return json.loads(RAW_CACHE.read_text())
    req = urllib.request.Request(TIMETABLE_URL, headers={"User-Agent": "ilas-schedule-builder"})
    with urllib.request.urlopen(req, timeout=30) as r:
        body = r.read().decode("utf-8")
    RAW_CACHE.write_text(body)
    return json.loads(body)


def clean_html(text: str | None) -> str:
    """Strip Indico's HTML tags but keep paragraph breaks as newlines."""
    if not text:
        return ""
    # Replace block tags with newlines so plain-text reads ok.
    text = re.sub(r"<\s*br\s*/?\s*>", "\n", text, flags=re.I)
    text = re.sub(r"</\s*p\s*>", "\n\n", text, flags=re.I)
    text = re.sub(r"<[^>]+>", "", text)
    # Decode a few common entities.
    text = (
        text.replace("&nbsp;", " ")
        .replace("&amp;", "&")
        .replace("&lt;", "<")
        .replace("&gt;", ">")
        .replace("&#39;", "'")
        .replace("&quot;", '"')
    )
    return text.strip()


def person_str(p: dict) -> dict:
    # Prefer firstName+familyName over `name` because the latter includes academic
    # titles like "Dr"/"Prof." which we don't want in the display.
    composed = " ".join(filter(None, [p.get("firstName"), p.get("familyName")])).strip()
    name = composed or p.get("name") or ""
    return {"name": name, "affiliation": p.get("affiliation") or ""}


FLATTEN_SESSION_CODES = {"PS"}  # Render each inner talk as its own slot row.


def normalize(data: dict) -> dict:
    days_in = data["results"][next(iter(data["results"]))]
    days_out = []
    for day_key, day in sorted(days_in.items()):
        date_iso = f"{day_key[:4]}-{day_key[4:6]}-{day_key[6:]}"
        slots = []
        for entry in day.values():
            start = entry["startDate"]["time"][:5]
            end = entry["endDate"]["time"][:5]
            etype = entry.get("entryType")
            base = {
                "start": start,
                "end": end,
                "type": etype,
                "title": entry.get("title") or "",
                "room": entry.get("room") or "",
                "url": entry.get("url") or "",
            }
            if etype == "Session":
                # A session containing inner contributions. Usually a mini-symposium
                # (MS) but can also be "Plenary Talks" (PS) or "Contributed Talks" (CT).
                inner = []
                for c in (entry.get("entries") or {}).values():
                    if c.get("entryType") != "Contribution":
                        continue
                    presenters = [person_str(p) for p in (c.get("presenters") or [])]
                    authors = [person_str(p) for p in (c.get("authors") or [])]
                    pset = {p["name"] for p in presenters}
                    coauthors = [a for a in authors if a["name"] not in pset]
                    inner.append({
                        "start": c["startDate"]["time"][:5],
                        "end": c["endDate"]["time"][:5],
                        "title": c.get("title") or "",
                        "presenters": presenters,
                        "coauthors": coauthors,
                        "abstract": clean_html(c.get("description")),
                        "url": c.get("url") or "",
                        "room": c.get("room") or entry.get("room") or "",
                    })
                inner.sort(key=lambda x: x["start"])

                code = entry.get("sessionCode") or ""
                if code in FLATTEN_SESSION_CODES:
                    # Promote each inner talk to a top-level slot so the speaker
                    # and title are visible directly on the schedule.
                    for c in inner:
                        slots.append({
                            "start": c["start"],
                            "end": c["end"],
                            "type": "Talk",
                            "title": c["title"],
                            "room": c["room"],
                            "url": c.get("url") or "",
                            "presenters": c["presenters"],
                            "coauthors": c["coauthors"],
                            "abstract": c["abstract"],
                            "kind": "Plenary",
                        })
                    continue
                base.update({
                    "type": "MS",
                    "code": code,
                    "slotLabel": entry.get("slotTitle") or "",
                    "talks": inner,
                })
            elif etype == "Contribution":
                # Top-level talk (plenary / remarks).
                presenters = [person_str(p) for p in (entry.get("presenters") or [])]
                authors = [person_str(p) for p in (entry.get("authors") or [])]
                pset = {p["name"] for p in presenters}
                coauthors = [a for a in authors if a["name"] not in pset]
                base.update({
                    "type": "Talk",
                    "presenters": presenters,
                    "coauthors": coauthors,
                    "abstract": clean_html(entry.get("description")),
                })
            elif etype == "Break":
                base["type"] = "Break"
            slots.append(base)
        slots.sort(key=lambda s: (s["start"], s["end"]))
        days_out.append({"date": date_iso, "slots": slots})
    return {
        "title": "ILAS 2026 — 27th International Linear Algebra Society Conference",
        "subtitle": "Virginia Tech · May 18–22, 2026",
        "source": "https://indico.math.vt.edu/event/2/timetable/",
        "days": days_out,
    }


def main():
    raw = fetch_timetable()
    schedule = normalize(raw)
    template = TEMPLATE.read_text()
    payload = json.dumps(schedule, ensure_ascii=False)
    # Embed the JSON inside a <script type="application/json"> tag so we
    # never have to worry about JS escaping. The JSON cannot contain the
    # literal "</script>" so it's safe; we still guard against "</" just in case.
    payload = payload.replace("</", "<\\/")
    html = template.replace("__DATA__", payload)
    OUT_HTML.write_text(html)
    print(f"wrote {OUT_HTML} ({OUT_HTML.stat().st_size:,} bytes)")
    print(f"  {len(schedule['days'])} days, "
          f"{sum(len(d['slots']) for d in schedule['days'])} slots, "
          f"{sum(len(s.get('talks', [])) for d in schedule['days'] for s in d['slots'])} MS talks")


if __name__ == "__main__":
    main()
