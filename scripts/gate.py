#!/usr/bin/env python3
import argparse, datetime as dt, os
from zoneinfo import ZoneInfo
SLOTS = [("US", "America/New_York", "pre", "09:00"), ("US", "America/New_York", "mid", "12:30"),
         ("US", "America/New_York", "close", "16:45"),
         ("IN", "Asia/Kolkata", "pre", "09:20"), ("IN", "Asia/Kolkata", "mid", "12:30"),
         ("IN", "Asia/Kolkata", "close", "16:15")]
WINDOW = 75
ap = argparse.ArgumentParser(); ap.add_argument("--now"); a = ap.parse_args()
now = dt.datetime.fromisoformat(a.now.replace("Z", "+00:00")) if a.now else dt.datetime.now(dt.timezone.utc)
hit = None
for m, tz, ph, t in SLOTS:
    l = now.astimezone(ZoneInfo(tz))
    if l.weekday() > 4: continue
    h, mi = map(int, t.split(":"))
    mins = l.hour * 60 + l.minute - (h * 60 + mi)
    if 0 <= mins < WINDOW: hit = (m, ph); break
out = f"market={hit[0] if hit else ''}\nphase={hit[1] if hit else ''}\n"
print(out, end="")
if os.environ.get("GITHUB_OUTPUT"):
    open(os.environ["GITHUB_OUTPUT"], "a").write(out)
