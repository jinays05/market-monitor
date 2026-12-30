#!/usr/bin/env python3
"""Rank industry groups for the US (S&P 1500) and India. No paid data.

India comes from NSE directly (nse_leaders.py). If NSE fails, its last result is kept for up to
5 days, then India falls back to the Yahoo method below.

Company lists: Wikipedia (US, GICS sub-industry) and NSE (India, industry).
Prices: Yahoo Finance through yfinance.
A group's return is the MEDIAN of its stocks, so one big mover cannot carry it.
A group leads when it ranks near the top in at least 2 of 1, 3 and 6 months.
US themes (data/themes_US.json, hand-kept) are ranked the same way, against each other.
If a market fails, its last good data is kept.
"""
import datetime as dt, io, json, os, sys, time, urllib.request
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import nse_leaders

OUT = os.environ.get("LEADING_GROUPS_OUT", "data/leading_groups.json")
CACHE = os.path.join(os.path.dirname(OUT) or ".", "group_members.json")
THEMES = "data/themes_US.json"
MIN_STOCKS, MIN_LISTS = 3, 2
BARS = {"w1": 5, "m1": 21, "m3": 63, "m6": 126}
LISTS = ("m1", "m3", "m6")
UA = {"User-Agent": "Mozilla/5.0 (market-monitor; personal dashboard)"}
WIKI = ["https://en.wikipedia.org/wiki/List_of_S%26P_" + p + "_companies" for p in ("500", "400", "600")]
NSE = ["https://nsearchives.nseindia.com/content/indices/ind_nifty500list.csv",
       "https://www.niftyindices.com/IndexConstituent/ind_nifty500list.csv"]


def get(url):
    for i in range(3):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=30) as r:
                return r.read().decode("utf-8-sig")
        except Exception as e:
            err = e
            time.sleep(3 * (i + 1))
    raise RuntimeError(f"{url}: {err}")


def members_us():
    out = {}
    for url in WIKI:
        for t in pd.read_html(io.StringIO(get(url))):
            cols = {str(c).strip().lower(): c for c in t.columns}
            if "symbol" in cols and "gics sub-industry" in cols:
                for s, g in zip(t[cols["symbol"]], t[cols["gics sub-industry"]]):
                    if isinstance(s, str) and isinstance(g, str):
                        out[s.strip().replace(".", "-")] = g.strip()
                break
        else:
            raise RuntimeError("company table not found at " + url)
    return out


def members_in():
    for url in NSE:
        try:
            t = pd.read_csv(io.StringIO(get(url)))
            t.columns = [c.strip().lower() for c in t.columns]
            return {s.strip() + ".NS": g.strip() for s, g in zip(t["symbol"], t["industry"]) if isinstance(s, str) and isinstance(g, str) and not s.startswith("DUMMY")}
        except Exception as e:
            err = e
    raise RuntimeError(err)


OHLC = {}   # symbol -> daily bars, for the leaders' charts


def prices(symbols):
    import yfinance as yf
    got, todo = {}, list(symbols)
    for attempt in range(3):
        for i in range(0, len(todo), 100):
            df = yf.download(todo[i:i + 100], period="1y", interval="1d", auto_adjust=True, progress=False, threads=4)
            if df is None or df.empty:
                continue
            close = df["Close"]
            if isinstance(close, pd.Series):
                close = close.to_frame(todo[i])
            for s in close.columns:
                c = close[s].dropna()
                if len(c) > 1:
                    got[s] = c
                    bars = df[["Open", "High", "Low", "Close"]]
                    OHLC[s] = (bars.xs(s, axis=1, level=1) if isinstance(bars.columns, pd.MultiIndex) else bars).dropna()
            time.sleep(1)
        todo = [s for s in symbols if s not in got]
        if not todo:
            break
        time.sleep(15 if len(todo) >= 0.05 * len(symbols) else 4)   # Yahoo often drops a few; ask again
    return got


def chart(sym, session):
    """Price, EMA distances and candles for one leader; empty if its bars are missing."""
    d = OHLC.get(sym)
    d = d[d.index <= session] if d is not None else None
    if d is None or len(d) < 60:
        return {}
    bars = {t.strftime("%Y-%m-%d"): [float(x) for x in r] for t, r in zip(d.index, d[["Open", "High", "Low", "Close"]].values)}
    v = [bars[k][3] for k in sorted(bars)]
    return {"px": round(v[-1], 2), **{f"e{n}": round(100 * v[-1] / nse_leaders.ema(v, n) - 100, 1) for n in (10, 20, 50)}, "spark": nse_leaders.spark(bars)}


def analyse(members, px, old):
    """members: symbol -> group, or symbol -> list of groups (themes overlap)."""
    if len(px) < 0.7 * len(members):
        raise RuntimeError(f"prices for only {len(px)} of {len(members)} stocks")
    session = pd.Series([c.index[-1] for c in px.values()]).mode()[0]
    rows = []
    for s, c in px.items():
        c = c[c.index <= session]
        if s not in members or len(c) <= BARS["m6"] or (session - c.index[-1]).days > 5:
            continue
        last = float(c.iloc[-1])
        row = {"sym": s, "s": s.replace(".NS", ""), "hi": last / float(c.max()) * 100 - 100,
                     "a50": last > float(c.tail(50).mean()), **{k: last / float(c.iloc[-1 - n]) * 100 - 100 for k, n in BARS.items()}}
        rows += [{**row, "g": g} for g in ([members[s]] if isinstance(members[s], str) else members[s])]
    d = pd.DataFrame(rows)
    groups = []
    for name, m in d.groupby("g"):
        if len(m) < MIN_STOCKS:
            continue
        best = m[(m.hi >= -15) & (m.m3 > 0)].sort_values("m3", ascending=False).head(4)
        groups.append({"name": name, "n": len(m), "above50": round(100 * m.a50.mean()), **{k: round(float(m[k].median()), 2) for k in BARS},
                       "stocks": [{"sym": r.sym, "s": r.s, "m1": round(r.m1, 1), "m3": round(r.m3, 1), "hi": round(r.hi, 1)} for r in best.itertuples()]})
    if len(groups) < 8:
        raise RuntimeError(f"only {len(groups)} groups")
    top = min(10, max(3, round(len(groups) / 6)))
    for k in LISTS:
        for i, g in enumerate(sorted(groups, key=lambda g: -g[k]), 1):
            g["r_" + k] = i
    day = session.strftime("%Y-%m-%d")
    prev = old.get("previous", []) if old.get("session") == day else [g["name"] for g in old.get("leaders", [])]
    lead = []
    for g in groups:
        hits = [k for k in LISTS if g["r_" + k] <= top and g[k] > 0]
        if len(hits) >= MIN_LISTS:
            lead.append({**g, "lists": len(hits), "score": sum(g["r_" + k] for k in LISTS), "new": bool(prev) and g["name"] not in prev, "cooling": "m1" not in hits})
    lead.sort(key=lambda g: (-g["lists"], g["score"]))
    for g in lead:
        g["stocks"] = [{**x, **chart(x.pop("sym"), session)} for x in g["stocks"]]
    names = {g["name"] for g in lead}
    early = sorted((g for g in groups if g["r_m1"] <= top and g["m1"] > 0 and g["name"] not in names), key=lambda g: g["r_m1"])
    return {"session": day, "total": len(groups), "stocks_used": int(d.sym.nunique()), "top_n": top, "min_lists": MIN_LISTS, "leaders": lead,
            "all": [{k: g[k] for k in ("name", "n", *BARS)} for g in sorted(groups, key=lambda g: g["r_m3"])] if len(groups) <= 40 else None,
            "emerging": [g["name"] for g in early], "dropped": [n for n in prev if n not in names], "previous": prev}


def themes_us(px, old):
    """Rank the themes and keep every theme's returns, so the page can show the full list."""
    t = load(THEMES)["themes"]
    members = {}
    for name, syms in t.items():
        for s in syms:
            members.setdefault(s, []).append(name)
    missing = sorted(s for s in members if s not in px)
    if missing:
        print("Themes: no prices for " + ", ".join(missing) + " (delisted or renamed?)")
    return analyse(members, {s: c for s, c in px.items() if s in members}, old)


def load(path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def save(path, data, indent=1):
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path + ".tmp", "w", encoding="utf-8") as f:
        json.dump(data, f, indent=indent, separators=None if indent else (",", ":"), ensure_ascii=False)
    os.replace(path + ".tmp", path)


def main():
    data, cache, ok = load(OUT), load(CACHE), 0
    data = data if "markets" in data else {"markets": {}}
    for mk, fn, least in (("US", members_us, 1200), ("IN", members_in, 400)):
        try:
            try:
                m = fn()
                if len(m) < least:
                    raise RuntimeError(f"only {len(m)} companies listed")
                cache[mk] = m
            except Exception as e:
                if mk not in cache:
                    raise
                print(f"{mk}: company list unavailable, using the saved one ({e})")
                m = cache[mk]
            old = data["markets"].get(mk, {})
            r = None
            if mk == "IN":
                try:
                    r = nse_leaders.analyse(m, old)
                except Exception as e:
                    print(f"::warning::NSE failed: {e}")
                    if old.get("source") == "NSE" and (dt.date.today() - dt.date.fromisoformat(old["session"])).days <= 5:
                        print("IN: keeping the last NSE result")
                        continue
                    old = {}
            if not r:
                extra = [s for v in load(THEMES).get("themes", {}).values() for s in v] if mk == "US" else []
                px = prices(list(dict.fromkeys([*m, *extra])))
                r = analyse(m, {s: c for s, c in px.items() if s in m}, old)
                if extra:
                    try:
                        r["themes"] = themes_us(px, old.get("themes", {}))
                        print("US themes leading: " + (", ".join(g["name"] for g in r["themes"]["leaders"]) or "none"))
                    except Exception as e:
                        print(f"::warning::US themes not updated: {e!r}")
                        if old.get("themes"):
                            r["themes"] = old["themes"]
            data["markets"][mk] = r
            ok += 1
            print(f"{mk} {r['session']} ({r.get('source', 'Yahoo')}): {r['total']} groups. Leading: " + (", ".join(g["name"] for g in r["leaders"]) or "none"))
        except Exception as e:
            print(f"::warning::{mk} not updated: {e}")
    if not ok:
        sys.exit("Neither market could be updated. The old data was kept.")
    save(CACHE, cache)
    save(OUT, data, indent=None)


if __name__ == "__main__":
    main()
