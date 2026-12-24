"""India leading groups and stocks from NSE's official MCP server (free, no key).

Sector returns: NSE sector indices. Stock returns: NSE closes, adjusted for splits and bonuses.
NSE's terms: for information and learning, not for commercial products.
Everything raises on failure; leading_groups.py decides what to fall back to.
"""
import json, os, time, urllib.request

URL = "https://mcp.nseindia.in/bhavcopy/cm/mcp"
BENCH = "Nifty 500"
PERIODS = {"w1": "1W", "m1": "1M", "m3": "3M", "m6": "6M"}
LISTS = ("m1", "m3", "m6")
TOP, MIN_LISTS, PER_GROUP = 5, 2, 4
WEEK_GROUPS, BARS = 8, 45   # 1-week section: sectors shown, candles per stock

# NSE index -> an industry in the Nifty 500 list (refreshed automatically) or a hand-kept list of members.
# The server does not publish index members. Review the hand-kept lists when NSE rebalances (March, September).
SECTORS = {
    "Nifty Auto": "Automobile and Auto Components", "Nifty IT": "Information Technology",
    "Nifty FMCG": "Fast Moving Consumer Goods", "Nifty Metal": "Metals & Mining",
    "Nifty Realty": "Realty", "Nifty Media": "Media Entertainment & Publication",
    "Nifty Oil & Gas": "Oil Gas & Consumable Fuels", "Nifty Power": "Power",
    "Nifty Chemicals": "Chemicals", "Nifty Cement": "Construction Materials",
    "Nifty Consumer Durables": "Consumer Durables", "Nifty Consumer Services": "Consumer Services",
    "Nifty Capital Goods": "Capital Goods", "Nifty Construction": "Construction",
    "Nifty Telecommunications": "Telecommunication",
    "Nifty Pharma": "SUNPHARMA DIVISLAB CIPLA DRREDDY LUPIN TORNTPHARM ZYDUSLIFE MANKIND AUROPHARMA ALKEM GLENMARK BIOCON LAURUSLABS IPCALAB AJANTPHARM ABBOTINDIA GLAND WOCKPHARMA PPLPHARMA NATCOPHARM".split(),
    "Nifty Hospitals": "APOLLOHOSP MAXHEALTH FORTIS NH MEDANTA ASTERDM KIMS RAINBOW".split(),
    "Nifty India Defence": "HAL BEL SOLARINDS BDL MAZDOCK COCHINSHIP GRSE DATAPATTNS ZENTEC MTARTECH BEML".split(),
    "Nifty Capital Markets": "BSE MCX HDFCAMC CDSL CAMS ANGELONE 360ONE NAM-INDIA KFINTECH NUVAMA MOTILALOFS ANANDRATHI IEX UTIAMC ABSLAMC".split(),
    "Nifty Private Bank": "HDFCBANK ICICIBANK AXISBANK KOTAKBANK INDUSINDBK FEDERALBNK IDFCFIRSTB YESBANK RBLBANK BANDHANBNK".split(),
    "Nifty PSU Bank": "SBIN BANKBARODA PNB CANBK UNIONBANK INDIANB BANKINDIA MAHABANK IOB CENTRALBK UCOBANK".split(),
    "Nifty Insurance": "SBILIFE HDFCLIFE ICICIGI ICICIPRULI LICI MFSL STARHEALTH GICRE NIACL POLICYBZR".split(),
    "Nifty NBFC": "BAJFINANCE BAJAJFINSV SHRIRAMFIN CHOLAFIN MUTHOOTFIN JIOFIN LTF M&MFIN SUNDARMFIN MANAPPURAM POONAWALLA".split(),
    "Nifty Housing Finance": "LICHSGFIN PNBHOUSING BAJAJHFL AAVAS HOMEFIRST CANFINHOME APTUS AADHARHFC".split(),
}


class Mcp:
    """Smallest useful MCP client: streamable HTTP, JSON or SSE replies."""

    def __init__(self, url=URL):
        self.url, self.sid, self.n = url, None, 0
        self._send("initialize", {"protocolVersion": "2025-03-26", "capabilities": {}, "clientInfo": {"name": "market-monitor", "version": "1"}})
        self._send("notifications/initialized", None, notify=True)

    def _send(self, method, params, notify=False):
        msg = {"jsonrpc": "2.0", "method": method}
        if params is not None:
            msg["params"] = params
        if not notify:
            self.n += 1
            msg["id"] = self.n
        head = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream", "User-Agent": "market-monitor (personal dashboard)"}
        if self.sid:
            head["Mcp-Session-Id"] = self.sid
        with urllib.request.urlopen(urllib.request.Request(self.url, json.dumps(msg).encode(), head), timeout=30) as r:
            self.sid = r.headers.get("Mcp-Session-Id") or self.sid
            body = r.read().decode("utf-8")
        if notify:
            return None
        if body.lstrip().startswith("{"):
            replies = [json.loads(body)]
        else:
            replies = []
            for event in body.replace("\r\n", "\n").split("\n\n"):
                text = "\n".join(line[5:].lstrip() for line in event.split("\n") if line.startswith("data:"))
                if text.strip().startswith("{"):
                    replies.append(json.loads(text))
        for m in replies:
            if m.get("id") == msg["id"]:
                if "error" in m:
                    raise RuntimeError(f"NSE: {m['error']}")
                return m["result"]
        raise RuntimeError("NSE: no reply to " + method)

    def call(self, tool, **args):
        for i in range(3):
            try:
                res = self._send("tools/call", {"name": tool, "arguments": args})
                break
            except OSError as e:   # network trouble only; bad data is not retried
                if i == 2:
                    raise RuntimeError(f"NSE {tool}: {e}")
                time.sleep(2 * (i + 1))
        text = "".join(c.get("text", "") for c in res.get("content", []))
        if res.get("isError"):
            raise RuntimeError(f"NSE {tool}: {text[:200]}")
        d = json.loads(text)
        if isinstance(d, dict) and d.get("error"):
            raise RuntimeError(f"NSE {tool}: {d['error']}")
        return d


def ema_list(v, n):
    k, out = 2 / (n + 1), [v[0]]
    for x in v[1:]:
        out.append(out[-1] + k * (x - out[-1]))
    return out


def ema(v, n):
    return ema_list(v, n)[-1]


def spark(bars):
    """Candles and EMAs for the page. bars = {date: [open, high, low, close]}; EMAs use all bars, the chart shows the last few."""
    ds = sorted(bars)
    o, h, l, c = ([bars[d][i] for d in ds] for i in range(4))
    cut = lambda v: [round(x, 2) for x in v[-BARS:]]
    return {"o": cut(o), "h": cut(h), "l": cut(l), "c": cut(c), "e10": cut(ema_list(c, 10)), "e20": cut(ema_list(c, 20)),
            "t": None, "d0": ds[-BARS:][0], "d1": ds[-1]}


def adjust(mcp, s, bars, day):
    """Put bars {date: [o, h, l, c]} on today's share basis using NSE's split and bonus factors."""
    acts = mcp.call("get_corporate_actions", symbol=s, fromDate=min(bars), toDate=day)
    if acts.get("warning"):
        raise RuntimeError(acts["warning"])
    for x in acts["actions"]:
        f = x.get("adjustmentFactor") or 1
        bars = {d: [v * f for v in b] if d < x["exDate"] else b for d, b in bars.items()}
    return bars


def sector_rows(mcp):
    rows, day = [], None
    b = mcp.call("get_index_performance", indexName=BENCH, date="today")
    day, bench = b["date"], {k: b["returns"][p]["return_pct"] for k, p in PERIODS.items()}
    for name in SECTORS:
        try:
            d = mcp.call("get_index_performance", indexName=name, date="today")
            if d["date"] != day:
                raise RuntimeError(f"dated {d['date']}, expected {day}")
            rows.append({"name": name, "w1_base": d["returns"]["1W"]["base_date"], **{k: d["returns"][p]["return_pct"] for k, p in PERIODS.items()}})
        except (RuntimeError, KeyError, ValueError) as e:
            print(f"IN: {name} skipped ({e!r})")
    if len(rows) < 0.8 * len(SECTORS):
        raise RuntimeError(f"NSE returned only {len(rows)} of {len(SECTORS)} sectors")
    return day, bench, rows


def members_of(name, industry):
    m = SECTORS[name]
    return m if isinstance(m, list) else sorted(s.replace(".NS", "") for s, g in industry.items() if g == m)


def stock_row(mcp, s, day):
    """Exact figures for one stock: adjusted returns, distance from EMAs and from the 6-month closing high."""
    r = {k: mcp.call("get_stock_vs_index", symbol=s, indexName=BENCH, months=n, date=day) for k, n in (("m1", 1), ("m3", 3))}
    if any(x["date"] != day for x in r.values()):
        raise RuntimeError("no price for " + day)
    a = mcp.call("get_stock_history", symbol=s, months=3, endDate=day)
    b = mcp.call("get_stock_history", symbol=s, months=3, endDate=a["next_end_date"])
    bars = adjust(mcp, s, {**bars_of(b), **bars_of(a)}, day)
    v = [bars[d][3] for d in sorted(bars)]
    if len(v) < 100:
        raise RuntimeError("under 100 sessions of history")
    last = v[-1]
    off = lambda x: round(100 * last / x - 100, 1)
    return {"s": s, "m1": round(r["m1"]["stock"]["return_pct"], 1), "m3": round(r["m3"]["stock"]["return_pct"], 1),
            "hi": off(max(v)), "e10": off(ema(v, 10)), "e20": off(ema(v, 20)), "e50": off(ema(v, 50)), "px": round(last, 2), "spark": spark(bars)}


def leaders_in(mcp, members, day):
    """Rough rank on raw prices, then exact figures for the best ones and for any possible split."""
    raw = {}
    for i in range(0, len(members), 10):
        part = members[i:i + 10]
        part = part if len(part) > 1 else members[-2:]
        for x in mcp.call("compare_stocks", symbols=part, months=3)["stocks"]:
            raw[x["symbol"]] = x["return_pct"]
    rank = sorted(raw, key=raw.get, reverse=True)
    out = []
    for s in rank[:PER_GROUP + 3] + [s for s in rank[PER_GROUP + 3:] if raw[s] < -30]:
        try:
            out.append(stock_row(mcp, s, day))
        except (RuntimeError, KeyError, ValueError) as e:
            print(f"IN: {s} skipped ({e!r})")
    good = [r for r in out if r["m3"] > 0 and r["hi"] >= -15]
    return sorted(good, key=lambda r: -r["m3"])[:PER_GROUP]


def bars_of(d):
    return {x["date"]: [x["open"], x["high"], x["low"], x["close"]] for x in d["data"] if min(x["open"], x["high"], x["low"], x["close"]) > 0}


def week_groups(mcp, rows, industry, day):
    """Best sectors over 1 week, each with its strongest stocks and their candles (same fields as pipeline.py groups)."""
    seen = {}

    def stock(s, base):
        if s not in seen:
            seen[s] = None
            try:
                d = mcp.call("get_stock_history", symbol=s, months=3, endDate=day)
                bars = bars_of(d)
                ds = sorted(bars)
                if len(ds) >= 25 and ds[-1] == day:
                    if any(bars[y][3] < 0.8 * bars[x][3] for x, y in zip(ds, ds[1:])):   # possible split
                        bars = adjust(mcp, s, bars, day)
                    seen[s] = {"bars": bars, "older": d["next_end_date"]}
            except (RuntimeError, KeyError, ValueError) as e:
                print(f"IN: {s} skipped ({e!r})")
        if not seen[s]:
            return None
        bars = seen[s]["bars"]
        ds = sorted(bars)
        before = [d for d in ds if d <= base]
        if not before:
            return None
        c = lambda d: bars[d][3]
        return {"sym": s, "r5": 100 * c(day) / c(before[-1]) - 100, "d1": 100 * c(day) / c(ds[-2]) - 100,
                "adr": sum(100 * (bars[d][1] / bars[d][2] - 1) for d in ds[-20:]) / 20, "px": c(day)}

    out = []
    for g in sorted(rows, key=lambda g: -g["w1"])[:WEEK_GROUPS]:
        st = [r for r in (stock(s, g["w1_base"]) for s in members_of(g["name"], industry)) if r]
        if len(st) < 3:
            continue
        rose = [r for r in st if r["r5"] > 0]   # a stock that fell is never a leader
        lively = [r for r in rose if r["adr"] >= 4]
        lead = []
        for r in sorted(lively if len(lively) >= 2 else rose, key=lambda r: -r["r5"])[:PER_GROUP]:
            try:   # older bars make the EMAs accurate from the first candle shown
                bars = {**bars_of(mcp.call("get_stock_history", symbol=r["sym"], months=3, endDate=seen[r["sym"]]["older"]))}
                bars = adjust(mcp, r["sym"], {**bars, **bars_of(mcp.call("get_stock_history", symbol=r["sym"], months=3, endDate=day))}, day)
            except (RuntimeError, KeyError, ValueError) as e:
                print(f"IN: {r['sym']} candles skipped ({e!r})")
                continue
            lead.append({**{k: v if k == "sym" else round(v, 4) for k, v in r.items()}, "spark": spark(bars)})
        out.append({"group": g["name"], "r5": g["w1"], "n": len(st), "adv": sum(r["d1"] > 0 for r in st), "leaders": lead})
    if len(out) < 3:
        raise RuntimeError("too few 1-week groups")
    return out


def tracked(path):
    """Jinay's SIP / confirmed EP / watchlist names from the India dashboard file."""
    try:
        with open(path, encoding="utf-8") as f:
            return {r["sym"].replace(".NS", ""): r["status"] for r in json.load(f)["watch"]}
    except (OSError, ValueError, KeyError, TypeError):
        return {}


def analyse(industry, old, dash="data/IN.json", mcp=None):
    mcp = mcp or Mcp()
    day, bench, rows = sector_rows(mcp)
    for k in LISTS:
        for i, g in enumerate(sorted(rows, key=lambda g: -g[k]), 1):
            g["r_" + k] = i
    old = old if old.get("source") == "NSE" else {}   # group names differ from the Yahoo version
    prev = old.get("previous", []) if old.get("session") == day else [g["name"] for g in old.get("leaders", [])]
    mine, lead = tracked(dash), []
    for g in rows:
        hits = [k for k in LISTS if g["r_" + k] <= TOP and g[k] > 0]
        if len(hits) < MIN_LISTS:
            continue
        m = members_of(g["name"], industry)
        lead.append({**g, "n": len(m), "lists": len(hits), "score": sum(g["r_" + k] for k in LISTS),
                     "new": bool(prev) and g["name"] not in prev, "cooling": "m1" not in hits,
                     "stocks": leaders_in(mcp, m, day), "mine": [{"s": s, "status": mine[s]} for s in m if s in mine]})
    lead.sort(key=lambda g: (-g["lists"], g["score"]))
    if lead and not any(g["stocks"] for g in lead):
        raise RuntimeError("NSE returned no usable stock data")
    try:
        week = week_groups(mcp, rows, industry, day)
    except Exception as e:   # the page then shows the Yahoo version of this section
        print(f"::warning::NSE 1-week groups failed: {e!r}")
        week = None
    names = {g["name"] for g in lead}
    early = sorted((g for g in rows if g["r_m1"] <= TOP and g["m1"] > 0 and g["name"] not in names), key=lambda g: g["r_m1"])
    return {"source": "NSE", "session": day, "total": len(rows), "top_n": TOP, "min_lists": MIN_LISTS, "bench": {"name": BENCH, **bench}, "week": week,
            "leaders": lead, "emerging": [g["name"] for g in early], "dropped": [n for n in prev if n not in names], "previous": prev}
