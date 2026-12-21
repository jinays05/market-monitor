#!/usr/bin/env python3
"""Decide which market/phase (if any) should run now. DST-safe: cron fires at both UTC offsets, this
script only lets the run through when the *local* exchange time is inside the target window.
Prints `market=XX` and `phase=yy` (or empty) for $GITHUB_OUTPUT.  Test: gate.py --now 2026-12-18T21:50:00Z"""
import argparse, datetime as dt, os
from zoneinfo import ZoneInfo
# (market, tz, phase, HH:MM target). Window = target .. target+75min (GitHub cron can be delayed).
SLOTS = [("US", "America/New_York", "pre", "08:30"), ("US", "America/New_York", "mid", "12:30"),
         ("US", "America/New_York", "close", "16:45"),
         ("IN", "Asia/Kolkata", "pre", "08:30"), ("IN", "Asia/Kolkata", "mid", "12:30"),
         ("IN", "Asia/Kolkata", "close", "16:15")]
WINDOW = 180   # minutes after the slot time during which a (late or retried) run is still accepted
ap = argparse.ArgumentParser(); ap.add_argument("--now"); a = ap.parse_args()
now = dt.datetime.fromisoformat(a.now.replace("Z", "+00:00")) if a.now else dt.datetime.now(dt.timezone.utc)
import json
ORDER = {"pre": 0, "mid": 1, "close": 2}
def already_done(m, ph, tz, local_now):
    """True if data/<M>.json already holds this phase (or a later one) for today's local date."""
    try:
        d = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "data", f"{m}.json")))
        when = dt.datetime.fromisoformat(d["asof_utc"].replace("Z", "+00:00")).astimezone(ZoneInfo(tz))
        return when.date() == local_now.date() and ORDER[d["phase"]] >= ORDER[ph]
    except Exception:
        return False
hit = None
for m, tz, ph, t in SLOTS:
    l = now.astimezone(ZoneInfo(tz))
    if l.weekday() > 4: continue
    h, mi = map(int, t.split(":"))
    mins = l.hour * 60 + l.minute - (h * 60 + mi)
    if 0 <= mins < WINDOW and not already_done(m, ph, tz, l) and hit is None: hit = (m, ph)   # first unfinished slot wins (US before India)
out = f"market={hit[0] if hit else ''}\nphase={hit[1] if hit else ''}\n"
print(out, end="")
if os.environ.get("GITHUB_OUTPUT"):
    open(os.environ["GITHUB_OUTPUT"], "a").write(out)
