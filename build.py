#!/usr/bin/env python3
"""Embed data/*.json into template.html -> docs/index.html (+ copy JSON for in-page refresh)."""
import json, os, shutil
here = os.path.dirname(os.path.abspath(__file__))
seed = {}
for m in ("US", "IN"):
    p = os.path.join(here, "data", f"{m}.json")
    if os.path.exists(p):
        seed[m] = json.load(open(p))
os.makedirs(os.path.join(here, "docs", "data"), exist_ok=True)
for m in seed:
    shutil.copy(os.path.join(here, "data", f"{m}.json"), os.path.join(here, "docs", "data", f"{m}.json"))
json.dump({m: seed[m].get("asof_utc") for m in seed}, open(os.path.join(here, "docs", "data", "meta.json"), "w"), separators=(",", ":"))
hs, hd = os.path.join(here, "data", "history"), os.path.join(here, "docs", "data", "history")
if os.path.isdir(hs):
    shutil.copytree(hs, hd, dirs_exist_ok=True)
for src, dst in (("leading-groups.js", "leading-groups.js"), ("data/leading_groups.json", "data/leading_groups.json")):
    if os.path.exists(os.path.join(here, src)):   # the page loads both from docs/
        shutil.copy(os.path.join(here, src), os.path.join(here, "docs", dst))
html = open(os.path.join(here, "template.html"), encoding="utf-8").read()
payload = json.dumps(seed, separators=(",", ":")).replace("</", "<\\/")
open(os.path.join(here, "docs", "index.html"), "w", encoding="utf-8").write(html.replace("__SEED__", payload))
print("built docs/index.html with", list(seed))
