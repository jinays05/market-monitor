#!/usr/bin/env python3
"""Market dashboard pipeline: prices -> breadth, regime, groups, SIP/EP -> data/<MKT>.json

Usage:
  python pipeline.py --market US --phase close        # live data via yfinance
  python pipeline.py --market IN --phase mid
  python pipeline.py --market US --phase pre --demo   # synthetic data (offline testing)
"""
import argparse, json, math, os, sys, datetime as dt
from zoneinfo import ZoneInfo
import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(HERE, "data")

CFG = {
    "US": dict(name="United States", tz="America/New_York", open=(9, 30), close=(16, 0), cur="$",
               idx={"^GSPC": "S&P 500", "^IXIC": "Nasdaq Composite", "^RUT": "Russell 2000", "^DJI": "Dow Jones"},
               fut={"ES=F": "S&P futures", "NQ=F": "Nasdaq futures", "RTY=F": "Russell futures"},
               min_px=5.0, min_dv=5e6, gap=0.08, news=True),
    "IN": dict(name="India", tz="Asia/Kolkata", open=(9, 15), close=(15, 30), cur="₹",
               idx={"^NSEI": "Nifty 50", "^NSMIDCP": "Nifty Next 50", "^NSEBANK": "Bank Nifty"},
               fut={}, min_px=30.0, min_dv=2e7, gap=0.06, news=False),
}
UA = {"User-Agent": "Mozilla/5.0 (market-dashboard)"}


# ----------------------------------------------------------------------------- universe
def load_universe(mkt, demo):
    """Returns DataFrame[symbol, name, group] (symbol is the Yahoo ticker)."""
    cache = os.path.join(DATA, f"universe_{mkt}.csv")
    if demo:
        return None
    try:
        import requests
        if mkt == "US":
            parts = []
            for url in ("https://en.wikipedia.org/wiki/List_of_S%26P_500_companies",
                        "https://en.wikipedia.org/wiki/List_of_S%26P_400_companies",
                        "https://en.wikipedia.org/wiki/List_of_S%26P_600_companies"):
                html = requests.get(url, headers=UA, timeout=30).text
                t = pd.read_html(__import__("io").StringIO(html))[0]
                sym = "Symbol" if "Symbol" in t else "Ticker symbol"
                nm = "Security" if "Security" in t else "Company"
                sub = "GICS Sub-Industry"
                parts.append(pd.DataFrame({"symbol": t[sym].astype(str).str.replace(".", "-", regex=False),
                                           "name": t[nm], "group": t[sub]}))
            u = pd.concat(parts).drop_duplicates("symbol")
        else:
            r = requests.get("https://nsearchives.nseindia.com/content/indices/ind_nifty500list.csv",
                             headers=UA, timeout=30)
            t = pd.read_csv(__import__("io").StringIO(r.text))
            u = pd.DataFrame({"symbol": t["Symbol"].astype(str) + ".NS", "name": t["Company Name"],
                              "group": t["Industry"]})
        os.makedirs(DATA, exist_ok=True)
        u.to_csv(cache, index=False)
        return u
    except Exception as e:
        print(f"[warn] universe fetch failed ({e}); using cache", file=sys.stderr)
        if os.path.exists(cache):
            return pd.read_csv(cache)
        raise


def add_theme_stocks(mkt, u):
    """Add theme stocks outside the index lists as scan-only: SIP/EP, tracker and movers see them, breadth does not."""
    u = u.assign(scan_only=False)
    try:
        with open(os.path.join(DATA, f"themes_{mkt}.json"), encoding="utf-8") as f:
            t = json.load(f)
    except (OSError, ValueError) as e:
        if mkt == "US": print(f"[warn] theme list unavailable ({e})", file=sys.stderr)
        return u
    have, rows = set(u.symbol), []
    for theme, syms in t["themes"].items():
        for s in syms:
            if s not in have:
                have.add(s); rows.append(dict(symbol=s, name=t["names"].get(s, s), group=theme, scan_only=True))
    return pd.concat([u, pd.DataFrame(rows)], ignore_index=True) if rows else u


def load_prices(tickers, period="15mo"):
    """Download daily bars in small chunks, then retry whatever Yahoo dropped (rate limits are common from CI IPs)."""
    import yfinance as yf, time
    cols = ("Open", "High", "Low", "Close", "Volume")
    store = {k: {} for k in cols}

    def grab(chunk, threads):
        try:
            d = yf.download(chunk if len(chunk) > 1 else chunk + ["SPY"], period=period, interval="1d",
                            auto_adjust=True, group_by="column", threads=threads, progress=False)
        except Exception as e:
            print(f"[warn] download error: {e}", file=sys.stderr); return
        if d is None or not len(d):
            return
        for sym in chunk:
            try:
                if d["Close"][sym].dropna().empty: continue
                for k in cols: store[k][sym] = d[k][sym]
            except Exception:
                continue

    for i in range(0, len(tickers), 100):
        grab(tickers[i:i + 100], 4)
        time.sleep(1.0)
    for attempt in range(3):
        missing = [t for t in tickers if t not in store["Close"]]
        if not missing or len(missing) > 600:
            break
        print(f"[info] retry round {attempt + 1}: {len(missing)} tickers missing", file=sys.stderr)
        time.sleep(5 + 10 * attempt)
        for i in range(0, len(missing), 50):
            grab(missing[i:i + 50], False)
            time.sleep(1.5)
    print(f"[info] downloaded {len(store['Close'])} of {len(tickers)} tickers", file=sys.stderr)
    res = {k: pd.DataFrame(store[k]) for k in cols}
    for k in res:
        res[k].index = pd.to_datetime(res[k].index).tz_localize(None).normalize()
    return res


# ----------------------------------------------------------------------------- demo data
def demo_data(mkt, seed=7):
    rng = np.random.default_rng(seed + (0 if mkt == "US" else 1))
    end = pd.Timestamp.today().normalize()
    while end.weekday() > 4:
        end -= pd.Timedelta(days=1)
    dates = pd.bdate_range(end=end, periods=320)
    n = len(dates)
    groups = ["Semiconductors", "Software", "Computer Hardware", "Biotech", "Banks", "Insurance", "Oil & Gas E&P",
              "Utilities", "Aerospace & Defense", "Retail", "Restaurants", "Machinery", "Solar", "Medical Devices",
              "Steel", "Airlines", "REITs", "Media", "Auto Parts", "Chemicals"]
    N = 420
    mk = rng.normal(0.0006, 0.009, n)
    gf = rng.normal(0, 0.006, (n, len(groups)))
    gf[-6:, 2] += 0.012  # hot group recently
    gf[-6:, 8] += 0.008
    tick, gmap, names = [], {}, {}
    sfx = "" if mkt == "US" else ".NS"
    C = np.zeros((n, N)); O = np.zeros_like(C); H = np.zeros_like(C); L = np.zeros_like(C); V = np.zeros_like(C)
    for j in range(N):
        g = j % len(groups)
        s = "".join(rng.choice(list("ABCDEFGHIJKLMNOPRSTUVW"), 3)) + f"{j:03d}" + sfx
        tick.append(s); gmap[s] = groups[g]; names[s] = f"{groups[g]} Co {j}"
        vol = rng.uniform(0.012, 0.035)
        r = 0.9 * mk + gf[:, g] + rng.normal(0, vol, n)
        gaps = rng.normal(0, 0.004, n)
        px0 = rng.uniform(15, 400) if mkt == "US" else rng.uniform(150, 4000)
        v0 = rng.uniform(4e5, 8e6)
        vv = v0 * np.exp(rng.normal(0, 0.35, n))
        # inject EP events
        if j % 23 == 0:
            d = n - int(rng.integers(1, 38)); r[d] = rng.uniform(0.09, 0.22); gaps[d] = r[d] * 0.8; vv[d] *= rng.uniform(4, 9)
            r[d + 1:d + 40] += rng.normal(0.002, 0.004, len(r[d + 1:d + 40]))
        c = px0 * np.exp(np.cumsum(r))
        o = np.roll(c, 1) * (1 + gaps); o[0] = c[0]
        hi = np.maximum(c, o) * (1 + np.abs(rng.normal(0, vol / 2, n)))
        lo = np.minimum(c, o) * (1 - np.abs(rng.normal(0, vol / 2, n)))
        C[:, j], O[:, j], H[:, j], L[:, j], V[:, j] = c, o, hi, lo, vv
    mk_ = lambda a: pd.DataFrame(a, index=dates, columns=tick)
    px = {"Close": mk_(C), "Open": mk_(O), "High": mk_(H), "Low": mk_(L), "Volume": mk_(V)}
    for i, (sym, lab) in enumerate(CFG[mkt]["idx"].items()):
        lvl = (7000 if mkt == "US" else 25000) * np.exp(np.cumsum(mk * (1 + 0.1 * i) + rng.normal(0, 0.002, n)))
        for k in px:
            px[k][sym] = lvl * (1 if k != "Volume" else 0 + 1)
    u = pd.DataFrame({"symbol": tick, "name": [names[t] for t in tick], "group": [gmap[t] for t in tick]})
    return u, px


# ----------------------------------------------------------------------------- math helpers
def ema(df, n):
    return df.ewm(span=n, adjust=False).mean()


def trend_series(c):
    e20, s50 = ema(c, 20), c.rolling(50).mean()
    t = pd.Series("Choppy", index=c.index)
    t[(c > e20) & (e20 > s50)] = "Up"
    t[(c < e20) & (e20 < s50)] = "Down"
    return t


def score_regime(trends, p50, nhnl, up4, dn4):
    s, why = 0, []
    main = trends[:2]
    if all(t == "Up" for t in main):
        s += 1; why.append("Both main indexes in an Up trend (+1)")
    elif any(t == "Down" for t in main):
        s -= 1; why.append("At least one main index in a Down trend (-1)")
    else:
        why.append("Index trends mixed (0)")
    if p50 is not None:
        if p50 >= 55: s += 1; why.append(f"{p50:.0f}% of stocks above 50DMA (+1)")
        elif p50 <= 40: s -= 1; why.append(f"Only {p50:.0f}% above 50DMA (-1)")
        else: why.append(f"{p50:.0f}% above 50DMA (0)")
    if nhnl > 0: s += 1; why.append(f"Net new 52w highs-lows +{int(nhnl)} (+1)")
    elif nhnl < 0: s -= 1; why.append(f"Net new 52w highs-lows {int(nhnl)} (-1)")
    tot = up4 + dn4
    if tot:
        ratio = up4 / tot
        if ratio >= 0.6: s += 1; why.append(f"4% movers skew up {int(up4)}/{int(dn4)} (+1)")
        elif ratio <= 0.4: s -= 1; why.append(f"4% movers skew down {int(up4)}/{int(dn4)} (-1)")
        else: why.append(f"4% movers balanced {int(up4)}/{int(dn4)} (0)")
    label = "AGGRESSIVE" if s >= 3 else "SELECTIVE" if s >= 1 else "DEFENSIVE"
    return label, s, why


def clean(o):
    if isinstance(o, dict): return {k: clean(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)): return [clean(v) for v in o]
    if isinstance(o, (np.floating, float)):
        return None if (math.isnan(o) or math.isinf(o)) else round(float(o), 4)
    if isinstance(o, (np.integer,)): return int(o)
    if isinstance(o, (np.bool_,)): return bool(o)
    if isinstance(o, (pd.Timestamp, dt.date)): return o.strftime("%Y-%m-%d")
    return o


# ----------------------------------------------------------------------------- analysis
def analyze(mkt, phase, u, px, demo, now_utc):
    cfg = CFG[mkt]
    tz = ZoneInfo(cfg["tz"])
    now_l = now_utc.astimezone(tz)
    idx_syms = [s for s in cfg["idx"] if s in px["Close"].columns]
    warnings = []

    # drop partial trailing rows that are all-NaN
    _idx = px["Close"].dropna(how="all").index           # one common set of dates for every price table
    for k in px: px[k] = px[k].reindex(_idx)
    dates = px["Close"].index
    last = dates[-1]
    o, c_ = cfg["open"], cfg["close"]
    mins = (now_l.hour * 60 + now_l.minute) - (o[0] * 60 + o[1])
    span = (c_[0] * 60 + c_[1]) - (o[0] * 60 + o[1])
    live = (not demo) and last.date() == now_l.date() and mins < span + 5 and mins >= 0 and phase != "close"
    frac = float(np.clip(mins / span, 0.15, 1.0)) if live else 1.0

    # pre-market: today's bar must not exist yet
    if phase == "pre" and not demo and last.date() == now_l.date():
        for k in px: px[k] = px[k].iloc[:-1]
        dates = px["Close"].index; last = dates[-1]; live = False

    extra = set(u.symbol[u["scan_only"].astype(bool)]) if "scan_only" in u else set()
    stock_cols = [t for t in u.symbol if t in px["Close"].columns]
    got = sum(t not in extra for t in stock_cols) / max(len(u) - len(extra), 1)
    if got < 0.7:       # refuse to publish a dashboard built on a failed download
        raise RuntimeError(f"only {len(stock_cols)} of {len(u)} tickers downloaded ({got:.0%}); keeping previous data")
    if len(px["Close"]) > 1 and px["Close"][stock_cols].iloc[-1].notna().mean() < 0.5:
        print("[warn] latest bar is mostly empty (day not fully posted); using the previous session", file=sys.stderr)
        for k in px: px[k] = px[k].iloc[:-1]
        dates = px["Close"].index; last = dates[-1]; live = False; frac = 1.0
    C, O, H, L, V = (px[k][stock_cols] for k in ("Close", "Open", "High", "Low", "Volume"))
    V = V.astype(float)
    Vadj = V.copy()
    if live: Vadj.iloc[-1] = Vadj.iloc[-1] / frac
    dv20 = (C * V).iloc[-21:-1].mean()
    keep = [t for t in stock_cols if C[t].iloc[-1] >= cfg["min_px"] and dv20.get(t, 0) >= cfg["min_dv"]
            and C[t].notna().sum() >= 60]
    if len(keep) < 0.35 * len(stock_cols):      # a normal run keeps ~90%; explain exactly why it didn't
        lastc = C.iloc[-1]
        why = dict(no_last_close=int(lastc.isna().sum()), price_below_min=int((lastc < cfg["min_px"]).sum()),
                   low_dollar_volume=int((dv20 < cfg["min_dv"]).sum()), short_history=int((C.notna().sum() < 60).sum()),
                   last_bar=str(C.index[-1].date()), rows=len(C))
        raise RuntimeError(f"only {len(keep)} of {len(stock_cols)} downloaded stocks passed the liquidity filter {why}; keeping previous data")
    C, O, H, L, V, Vadj = (x[keep] for x in (C, O, H, L, V, Vadj))
    uni = u.set_index("symbol").loc[keep]
    core = [t for t in keep if t not in extra]           # breadth, regime and 5-day groups use only these
    N = len(core)

    # ---- breadth series
    R_all, C_all, V_all, Vadj_all = C / C.shift(1) - 1, C, V, Vadj
    R, C, V, Vadj = R_all[core], C[core], V[core], Vadj[core]
    hi52 = C.rolling(252, min_periods=200).max(); lo52 = C.rolling(252, min_periods=200).min()
    nh = ((C >= hi52) & hi52.notna()).sum(axis=1); nl = ((C <= lo52) & lo52.notna()).sum(axis=1)
    volok = (Vadj >= 100000) & (Vadj > Vadj.shift(1))
    up4 = ((R >= 0.04) & volok).sum(axis=1); dn4 = ((R <= -0.04) & volok).sum(axis=1)
    m50, m200 = C.rolling(50).mean(), C.rolling(200).mean()
    p50 = (C > m50).sum(axis=1) / m50.notna().sum(axis=1).replace(0, np.nan) * 100
    p200 = (C > m200).sum(axis=1) / m200.notna().sum(axis=1).replace(0, np.nan) * 100
    adv, dec = (R > 0).sum(axis=1), (R < 0).sum(axis=1)
    advp = adv / (adv + dec).replace(0, np.nan) * 100
    upv, dnv = V.where(R > 0).sum(axis=1), V.where(R < 0).sum(axis=1)
    udv = upv / (upv + dnv).replace(0, np.nan) * 100
    bench = px["Close"][idx_syms[0]]
    ew5 = (C / C.shift(5) - 1).median(axis=1) * 100
    gap5 = ew5 - (bench / bench.shift(5) - 1).reindex(ew5.index) * 100

    R, C, V, Vadj = R_all, C_all, V_all, Vadj_all        # from here on: every scanned stock
    NS = 20
    sl = slice(-NS, None)
    breadth = {
        "dates": [d.strftime("%m-%d") for d in dates[sl]],
        "series": {
            "nhnl": (nh - nl)[sl].tolist(), "up4": up4[sl].tolist(), "dn4": (-dn4)[sl].tolist(),
            "p50": p50[sl].round(1).tolist(), "p200": p200[sl].round(1).tolist(),
            "adv": advp[sl].round(1).tolist(), "udv": udv[sl].round(1).tolist(), "ew": gap5[sl].round(2).tolist(),
        },
        "today": {"new_hi": int(nh.iloc[-1]), "new_lo": int(nl.iloc[-1]), "adv": int(adv.iloc[-1]),
                  "dec": int(dec.iloc[-1]), "p50": float(p50.iloc[-1]), "p200": float(p200.iloc[-1]),
                  "up4": int(up4.iloc[-1]), "dn4": int(dn4.iloc[-1])},
    }

    # ---- indexes + regime
    ic = px["Close"][idx_syms]
    itr = {s: trend_series(ic[s].dropna()) for s in idx_syms}
    indexes = []
    for s in idx_syms:
        sr = ic[s].dropna()
        indexes.append({"sym": s, "name": cfg["idx"][s], "last": sr.iloc[-1], "d1": (sr.iloc[-1] / sr.iloc[-2] - 1) * 100,
                        "d5": (sr.iloc[-1] / sr.iloc[-6] - 1) * 100, "trend": itr[s].iloc[-1],
                        "spark": sr.iloc[-40:].round(2).tolist()})
    reg_hist = []
    for k in range(-30, 0):
        try:
            d = dates[k]
            trs = [itr[s].reindex(dates).ffill().iloc[k] for s in idx_syms[:2]]
            lab, sc, _ = score_regime(trs, p50.iloc[k], nh.iloc[k] - nl.iloc[k], up4.iloc[k], dn4.iloc[k])
            reg_hist.append({"d": d, "label": lab, "score": sc})
        except Exception:
            pass
    label, score, why = score_regime([itr[s].iloc[-1] for s in idx_syms[:2]], float(p50.iloc[-1]),
                                     float(nh.iloc[-1] - nl.iloc[-1]), float(up4.iloc[-1]), float(dn4.iloc[-1]))
    regime = {"label": label, "score": score, "why": why, "history": reg_hist}

    # ---- per-stock table
    adr = ((H / L - 1).rolling(20).mean() * 100).iloc[-1]
    r5 = ((C / C.shift(5) - 1) * 100).iloc[-1]
    d1 = (R * 100).iloc[-1]
    tab = pd.DataFrame({"px": C.iloc[-1], "d1": d1, "r5": r5, "adr": adr, "group": uni["group"], "name": uni["name"]})
    tab["adv"] = tab.d1 > 0

    groups = []
    for g, df in tab.loc[core].groupby("group"):
        if len(df) < 5: continue
        groups.append({"group": g, "r5": float(df.r5.clip(-50, 50).mean()), "n": len(df), "adv": int(df.adv.sum()),
                       "leaders": [{"sym": i.replace(".NS", ""), "yf": i, "r5": r.r5, "adr": r.adr, "d1": r.d1}
                                   for i, r in (df[df.adr >= 4].nlargest(4, "r5") if (df.adr >= 4).sum() >= 2
                                                else df.nlargest(4, "r5")).iterrows()]})
    groups = sorted(groups, key=lambda x: -x["r5"])[:8]

    # ---- SIP / EP engine
    prev = C.shift(1)
    gapv = O / prev - 1
    volx = Vadj / Vadj.rolling(20).mean().shift(1)
    runup = prev / C.shift(21) - 1
    hold = (C - L) / (H - L).replace(0, np.nan)
    trig = ((gapv >= cfg["gap"]) & (volx >= 3) & ((C * Vadj) >= cfg["min_dv"] * 2) & (runup >= -0.2) & (runup <= 0.3)
            & (hold >= 0.4) & (C >= cfg["min_px"]))
    E10, E20 = ema(C, 10), ema(C, 20)
    # candlestick data for each group leader (last 45 sessions)
    for g in groups:
        for l in g["leaders"]:
            sy = l.pop("yf"); a0 = max(0, len(C) - 45)
            l["px"] = float(C[sy].iloc[-1])
            l["spark"] = dict(o=O[sy].iloc[a0:].round(2).tolist(), h=H[sy].iloc[a0:].round(2).tolist(),
                              l=L[sy].iloc[a0:].round(2).tolist(), c=C[sy].iloc[a0:].round(2).tolist(),
                              e10=E10[sy].iloc[a0:].round(2).tolist(), e20=E20[sy].iloc[a0:].round(2).tolist(),
                              t=None, d0=dates[a0].strftime("%Y-%m-%d"), d1=dates[-1].strftime("%Y-%m-%d"))
    LOOK = 60
    tv = trig.iloc[-LOOK:].values
    base = len(C) - LOOK
    sips, eps = [], []
    for j, sym in enumerate(C.columns):
        col = np.where(tv[:, j])[0]
        if not len(col): continue
        pos = base + int(col[-1])
        k = len(C) - 1 - pos
        closes = C[sym].values; lows = L[sym].values
        if np.any(closes[pos + 1:] < lows[pos]): continue          # failed: closed below trigger-day low
        e20 = E20[sym].values
        row = dict(sym=sym.replace(".NS", ""), yf=sym, name=uni.loc[sym, "name"], group=uni.loc[sym, "group"],
                   px=closes[-1], d1=d1[sym], trig_date=dates[pos], trig_px=closes[pos], precat=prev[sym].values[pos],
                   adr=adr[sym], gap=gapv[sym].values[pos] * 100, volx=volx[sym].values[pos], day=k)
        # quality score 0-100
        gcomp = min((row["gap"] / max(row["adr"], 1)) / 4, 1) * 30
        vcomp = min(row["volx"] / 10, 1) * 25
        rng_ = max(H[sym].values[pos] - lows[pos], 1e-9)
        hq = np.nanmean([(closes[i] - lows[pos]) / rng_ for i in range(pos + 1, len(C))]) if k else hold[sym].values[pos]
        hcomp = float(np.clip(np.nan_to_num(hq, nan=0.5), 0, 1.2)) / 1.2 * 25
        ext = np.nan_to_num((closes[-1] / e20[-1] - 1) * 100, nan=0.0)
        rcomp = float(np.clip(1 - max(ext - 15, 0) / 25, 0, 1)) * 20
        gcomp, vcomp = np.nan_to_num(gcomp), np.nan_to_num(vcomp)
        if not np.isfinite(closes[-1]): continue                   # no usable latest close for this stock
        score = int(round(gcomp + vcomp + hcomp + rcomp))
        row["grade"] = ("A" if score >= 80 else "B" if score >= 65 else "C") + str(score)
        row["ema20"] = e20[-1]; row["ext"] = ext
        a = max(0, len(C) - 45)
        row["spark"] = dict(o=O[sym].iloc[a:].round(2).tolist(), h=H[sym].iloc[a:].round(2).tolist(),
                            l=L[sym].iloc[a:].round(2).tolist(),
                            c=C[sym].iloc[a:].round(2).tolist(), e10=E10[sym].iloc[a:].round(2).tolist(),
                            e20=E20[sym].iloc[a:].round(2).tolist(), t=pos - a,
                            d0=dates[a].strftime("%Y-%m-%d"), d1=dates[-1].strftime("%Y-%m-%d"))
        if k < 5:
            row["status"] = "sip"; sips.append(row)
        else:
            brk = np.where(closes[pos + 5:] < e20[pos + 5:])[0]
            row["confirmed"] = dates[pos + 5]
            if len(brk):
                bi = pos + 5 + int(brk[0])
                if len(C) - 1 - bi < 5:
                    row["status"] = "broke"; row["broke"] = dates[bi]; eps.append(row)
            else:
                row["status"] = "confirmed"; eps.append(row)

    attach_news(mkt, sips + eps, demo)

    new_sip = sorted([r for r in sips if r["day"] == 0], key=lambda r: -r["gap"])
    active_sip = sorted([r for r in sips if r["day"] > 0], key=lambda r: r["day"])
    eps = sorted(eps, key=lambda r: (r["status"] != "confirmed", -int(r["grade"][1:])))

    # ---- watchlist (specials)
    seen, watch = set(), []
    for r in new_sip + active_sip + [e for e in eps if e["status"] == "confirmed"][:6]:
        if r["sym"] not in seen: seen.add(r["sym"]); watch.append(r)
    movers = tab[(tab.d1 >= 8) & (~tab.index.map(lambda s: s.replace(".NS", "")).isin(seen))].nlargest(3, "d1")
    for sym, r in movers.iterrows():
        a = max(0, len(C) - 45)
        watch.append(dict(sym=sym.replace(".NS", ""), name=r["name"], group=r["group"], px=r.px, d1=r.d1, adr=r.adr,
                          status="mover", day=None, trig_date=None, trig_px=None, precat=None,
                          spark=dict(o=O[sym].iloc[a:].round(2).tolist(), h=H[sym].iloc[a:].round(2).tolist(),
                                     l=L[sym].iloc[a:].round(2).tolist(),
                                     c=C[sym].iloc[a:].round(2).tolist(), e10=E10[sym].iloc[a:].round(2).tolist(),
                                     e20=E20[sym].iloc[a:].round(2).tolist(), t=None,
                                     d0=dates[a].strftime("%Y-%m-%d"), d1=dates[-1].strftime("%Y-%m-%d"))))

    tracker = build_tracker(mkt, dates, C, H, L, trig, gapv, volx, E20, uni, live, demo)

    # ---- extras per phase
    extras = {}
    if phase == "pre" and cfg["fut"] and not demo:
        extras["futures"], extras["premarket"] = premarket(cfg, tab, sips, eps)
    elif phase == "pre" and demo:
        extras["futures"] = [{"name": "S&P futures", "pct": 0.32}, {"name": "Nasdaq futures", "pct": 0.51},
                             {"name": "Russell futures", "pct": -0.12}]
        extras["premarket"] = [{"sym": r["sym"], "pct": round(float(np.random.default_rng(i).normal(0, 3)), 2),
                                "px": r["px"], "tag": r["status"]} for i, r in enumerate(watch[:8])]

    status = "final" if (not live and phase != "pre") else ("live" if live else "pre-open")
    out = dict(
        market=mkt, name=cfg["name"], cur=cfg["cur"], phase=phase, status=status, demo=demo,
        asof_utc=now_utc.strftime("%Y-%m-%dT%H:%M:%SZ"), asof_local=now_l.strftime("%Y-%m-%d %H:%M %Z"),
        session=last, live=live, universe=N, scan_only=len(keep) - len(core), warnings=warnings,
        regime=regime, breadth=breadth, indexes=indexes, groups=groups, tracker=tracker,
        sip=dict(new=new_sip, active=active_sip), ep=eps, watch=watch, extras=extras,
        movers=dict(
            up=[dict(sym=i.replace(".NS", ""), d1=r.d1, px=r.px, group=r.group) for i, r in tab.nlargest(8, "d1").iterrows()],
            dn=[dict(sym=i.replace(".NS", ""), d1=r.d1, px=r.px, group=r.group) for i, r in tab.nsmallest(8, "d1").iterrows()]),
    )
    return out


# ----------------------------------------------------------------------------- 20-session outcome tracker
TRACK_DAYS = 20


def build_tracker(mkt, dates, C, H, L, trig, gapv, volx, E20, uni, live, demo, look=60):
    """One outcome record per trigger. Closed records (failed / broke / completed) are persisted and never
    recomputed; open ones are recomputed each run. Nothing is persisted from demo or intraday (partial-bar) runs."""
    path = os.path.join(DATA, f"tracker_{mkt}.json")
    old = {}
    if not demo:
        try: old = {r["key"]: r for r in json.load(open(path))}
        except Exception: old = {}
    try: ncache = json.load(open(os.path.join(DATA, "news_cache.json")))
    except Exception: ncache = {}
    n = len(C); look = min(look, n); base = n - look
    Cv, Hv, Lv, Ev = C.values, H.values, L.values, E20.values
    adrf = ((H / L - 1).rolling(20).mean() * 100).values
    tv = trig.iloc[-look:].values
    recs = {}
    for j, sym in enumerate(C.columns):
        for r_ in np.where(tv[:, j])[0]:
            pos = base + int(r_)
            td = dates[pos].strftime("%Y-%m-%d"); key = f"{mkt}|{sym.replace('.NS', '')}|{td}"
            if key in old and old[key]["status"] in ("failed", "broke", "completed"):
                continue                                           # closed: frozen
            tpx, tlow = Cv[pos, j], Lv[pos, j]
            last_idx = min(pos + TRACK_DAYS, n - 1)
            end = status = reason = None
            for jj in range(pos + 1, last_idx + 1):
                if Cv[jj, j] < tlow:
                    end, status, reason = jj, "failed", "Closed below trigger-day low"; break
                if jj - pos >= 5 and Cv[jj, j] < Ev[jj, j]:
                    end, status, reason = jj, "broke", "Closed below 20-day EMA"; break
            k = n - 1 - pos
            if end is None:
                if k >= TRACK_DAYS: end, status, reason = pos + TRACK_DAYS, "completed", f"Held {TRACK_DAYS} sessions above EMA20"
                else: end, status = n - 1, ("sip" if k < 5 else "confirmed")
            seg = slice(pos + 1, end + 1)
            mg = (Hv[seg, j].max() / tpx - 1) * 100 if end > pos else 0.0
            md = (Lv[seg, j].min() / tpx - 1) * 100 if end > pos else 0.0
            rets = {f"ret{d}": ((Cv[pos + d, j] / tpx - 1) * 100 if pos + d <= n - 1 else None) for d in (5, 10, 20)}
            # grade using only information up to day 5 (no look-ahead)
            e5 = min(pos + 5, n - 1); adr_ = adrf[pos, j] if not np.isnan(adrf[pos, j]) else 4.0
            g = gapv.values[pos, j] * 100; vx = volx.values[pos, j]
            rng_ = max(Hv[pos, j] - tlow, 1e-9)
            hq = np.mean([(Cv[i, j] - tlow) / rng_ for i in range(pos + 1, e5 + 1)]) if e5 > pos else 0.6
            ext = (Cv[e5, j] / Ev[e5, j] - 1) * 100
            score = int(round(min((g / max(adr_, 1)) / 4, 1) * 30 + min(vx / 10, 1) * 25
                              + float(np.clip(hq, 0, 1.2)) / 1.2 * 25 + float(np.clip(1 - max(ext - 15, 0) / 25, 0, 1)) * 20))
            nw = ncache.get(f"{mkt}|{sym}|{td}") or ncache.get(f"{mkt}|{sym.replace('.NS', '')}|{td}")
            recs[key] = dict(key=key, sym=sym.replace(".NS", ""), name=uni.loc[sym, "name"], group=uni.loc[sym, "group"],
                             trig_date=td, trig_px=tpx, gap=g, volx=vx, grade=("A" if score >= 80 else "B" if score >= 65 else "C") + str(score),
                             status=status, day=k, end_day=end - pos, end_date=dates[end].strftime("%Y-%m-%d") if status in ("failed", "broke", "completed") else None,
                             reason=reason, px=Cv[-1, j], ret_now=(Cv[-1, j] / tpx - 1) * 100,
                             ret_end=(Cv[end, j] / tpx - 1) * 100, max_gain=mg, max_dd=md, news=nw, **rets)
    allr = dict(old); allr.update(recs)
    cutoff = (pd.Timestamp(dates[-1]) - pd.Timedelta(days=365)).strftime("%Y-%m-%d")
    allr = {k: v for k, v in allr.items() if v["trig_date"] >= cutoff}
    if not demo and not live:
        try:
            os.makedirs(DATA, exist_ok=True)
            json.dump(clean(sorted(allr.values(), key=lambda r: r["trig_date"])), open(path, "w"), separators=(",", ":"))
        except Exception as e:
            print(f"[warn] tracker save: {e}", file=sys.stderr)
    rows = sorted(allr.values(), key=lambda r: r["trig_date"], reverse=True)
    active = [r for r in rows if r["status"] in ("sip", "confirmed")]
    closed = [r for r in rows if r["status"] not in ("sip", "confirmed")]
    stats = {}
    for lab, f in (("A", lambda r: r["grade"][0] == "A"), ("B", lambda r: r["grade"][0] == "B"),
                   ("C", lambda r: r["grade"][0] == "C"), ("All", lambda r: True)):
        c = [r for r in closed if f(r)]
        if not c:
            stats[lab] = dict(n=0); continue
        m = lambda k: float(np.mean([r[k] for r in c]))
        stats[lab] = dict(n=len(c), completed=sum(r["status"] == "completed" for r in c),
                          failed=sum(r["status"] == "failed" for r in c), broke=sum(r["status"] == "broke" for r in c),
                          hit=100 * sum(r["status"] == "completed" for r in c) / len(c),
                          ret_end=m("ret_end"), max_gain=m("max_gain"), max_dd=m("max_dd"),
                          active=sum(1 for r in active if f(r)))
    return dict(active=active, closed=closed[:60], stats=stats, days=TRACK_DAYS)


# ----------------------------------------------------------------------------- catalyst news
KW = ("earnings", "results", "revenue", "guidance", "raises", "outlook", "beats", "profit", "quarter", "q1", "q2",
      "q3", "q4", "fda", "approval", "approves", "acquire", "acquisition", "merger", "contract", "order", "wins",
      "upgrade", "upgraded", "partnership", "deal", "launch", "record", "surge", "soars", "jumps", "target")
SUFFIX = (" Inc.", " Inc", " Corporation", " Corp.", " Corp", " Ltd.", " Ltd", " Limited", " Holdings", " Company",
          " Co.", " plc", " PLC", " Class A", " Class B", " Class C", " Group", " N.V.", " S.A.")


def short_name(n):
    n = str(n)
    for sfx in SUFFIX:
        n = n.replace(sfx, "")
    return n.strip(" ,.")


# ----------------------------------------------------------------------------- SEC EDGAR filings (US catalysts)
SEC_ITEMS = {"2.02": "Earnings results", "1.01": "Material agreement", "2.01": "Acquisition/disposition completed",
             "1.02": "Agreement terminated", "2.03": "New debt obligation", "2.05": "Restructuring costs",
             "2.06": "Impairment", "3.01": "Listing notice", "3.02": "Unregistered equity sale",
             "4.02": "Financials non-reliance", "5.01": "Change of control", "5.02": "Executive/director change",
             "1.05": "Cybersecurity incident", "7.01": "Reg FD disclosure", "8.01": "Other events"}
SEC_RANK = ["2.02", "1.01", "2.01", "2.05", "1.02", "2.03", "5.01", "3.02", "5.02", "2.06", "4.02", "1.05", "8.01", "7.01"]
SEC_STRONG = {"2.02", "1.01", "2.01", "1.02", "2.03", "2.05", "5.01"}
_SEC = {"map": None, "subs": {}}


def sec_headers():
    """SEC requires a User-Agent that identifies you (project + contact email). Set SEC_USER_AGENT in the environment."""
    ua = os.environ.get("SEC_USER_AGENT", "").strip()
    return {"User-Agent": ua, "Accept-Encoding": "gzip, deflate"} if ua else None


def sec_get(url):
    import requests, time
    time.sleep(0.15)                                   # stay well under SEC's 10 requests/second
    r = requests.get(url, headers=sec_headers(), timeout=20)
    r.raise_for_status()
    return r.json()


def sec_filing(sym, trig_date):
    """Best SEC filing filed within +-1 day of the trigger date, or None. Needs SEC_USER_AGENT."""
    if not sec_headers():
        return None
    if _SEC["map"] is None:
        raw = sec_get("https://www.sec.gov/files/company_tickers.json")
        _SEC["map"] = {v["ticker"].upper(): int(v["cik_str"]) for v in raw.values()}
    cik = _SEC["map"].get(sym.upper().replace(".", "-"))
    if cik is None:
        return None
    if cik not in _SEC["subs"]:
        _SEC["subs"][cik] = sec_get(f"https://data.sec.gov/submissions/CIK{cik:010d}.json")["filings"]["recent"]
    rec = _SEC["subs"][cik]
    td = pd.Timestamp(trig_date).normalize()
    best, best_key = None, None
    for i, form in enumerate(rec["form"]):
        fd = pd.Timestamp(rec["filingDate"][i])
        if abs((fd - td).days) > 1:
            continue
        items = [x.strip() for x in (rec.get("items", [""] * len(rec["form"]))[i] or "").split(",") if x.strip()]
        if form.startswith("8-K"):
            rk = min([SEC_RANK.index(x) for x in items if x in SEC_RANK] or [len(SEC_RANK)])
            names = [SEC_ITEMS[x] for x in items if x in SEC_ITEMS] or ["Current report"]
            label = f"{form}: {', '.join(names[:2])}" + (f" (Item {', '.join(x for x in items if x in SEC_ITEMS)})" if items else "")
            strong = any(x in SEC_STRONG for x in items)
        elif form in ("10-Q", "10-K"):
            rk, label, strong = 1, f"{form}: {'Quarterly' if form == '10-Q' else 'Annual'} report", True
        elif form == "6-K":
            rk, label, strong = 20, "6-K: Foreign issuer report", False
        else:
            continue
        key = (rk, abs((fd - td).days))
        if best_key is None or key < best_key:
            acc = rec["accessionNumber"][i].replace("-", "")
            best_key = key
            best = dict(title=label, url=f"https://www.sec.gov/Archives/edgar/data/{cik}/{acc}/{rec['primaryDocument'][i]}",
                        source="SEC EDGAR", date=fd.strftime("%Y-%m-%d"), kind="filing", strong=strong)
    return best



def fetch_catalyst(mkt, r):
    """Google News RSS search restricted to the trigger window. Returns dict or None."""
    import requests, urllib.parse, xml.etree.ElementTree as ET
    from email.utils import parsedate_to_datetime
    td = pd.Timestamp(r["trig_date"])
    a, b = (td - pd.Timedelta(days=1)).strftime("%Y-%m-%d"), (td + pd.Timedelta(days=2)).strftime("%Y-%m-%d")
    nm = short_name(r["name"])
    q = f'{nm} stock' if mkt == "US" else f'{nm} share price'
    loc = "hl=en-US&gl=US&ceid=US:en" if mkt == "US" else "hl=en-IN&gl=IN&ceid=IN:en"
    url = f"https://news.google.com/rss/search?q={urllib.parse.quote(q + f' after:{a} before:{b}')}&{loc}"
    xml = requests.get(url, headers=UA, timeout=12).text
    items = ET.fromstring(xml).findall(".//item")
    best, best_sc = None, -1
    first = nm.split()[0].lower()
    for it in items[:15]:
        title = (it.findtext("title") or "").strip()
        if first not in title.lower() and r["sym"].lower() not in title.lower():
            continue                                   # headline must mention the company
        try: pub = parsedate_to_datetime(it.findtext("pubDate")).date()
        except Exception: pub = None
        sc = sum(k in title.lower() for k in KW) * 2
        if pub is not None:
            sc += 3 - min(abs((pd.Timestamp(pub) - td).days), 3)
        if sc > best_sc:
            src = it.findtext("source") or ""
            best_sc, best = sc, dict(title=title, url=it.findtext("link"), source=src,
                                     date=pub.strftime("%Y-%m-%d") if pub else None)
    return best


def attach_news(mkt, rows, demo):
    """Adds r['news'] (primary catalyst) and r['news2'] (secondary). US: SEC filing first, Google News second.
    India: Google News. Cached in data/news_cache.json (secondary stored under key + '#2')."""
    if demo:
        for n, r in enumerate(rows):
            td = r["trig_date"].strftime("%Y-%m-%d")
            if mkt == "US":
                r["news"] = dict(title="(demo) 8-K: Earnings results (Item 2.02)", url=None, source="SEC EDGAR", date=td, kind="filing")
                r["news2"] = dict(title=f"(demo) {short_name(r['name'])} raises outlook after strong quarter", url=None, source="Demo news", date=td) if n % 2 == 0 else None
            else:
                r["news"] = dict(title=f"(demo) {short_name(r['name'])} reports results, raises outlook", url=None, source="Demo", date=td)
                r["news2"] = None
        return
    import time
    path = os.path.join(DATA, "news_cache.json")
    try: cache = json.load(open(path))
    except Exception: cache = {}
    if mkt == "US" and not sec_headers():
        print("[warn] SEC_USER_AGENT not set: skipping SEC filings (set it as a GitHub secret)", file=sys.stderr)
    fetched = 0
    for r in rows:
        key = f"{mkt}|{r['sym']}|{r['trig_date']:%Y-%m-%d}"
        if key in cache and (cache[key] or r["day"] >= 3):
            r["news"], r["news2"] = cache[key], cache.get(key + "#2"); continue
        fil = gn = None
        if mkt == "US":
            try: fil = sec_filing(r["sym"], r["trig_date"])
            except Exception as e: print(f"[warn] sec {r['sym']}: {e}", file=sys.stderr)
        if not (fil and fil["strong"]) and fetched < 45:      # filing explains it -> skip the news search
            try:
                gn = fetch_catalyst(mkt, r); fetched += 1; time.sleep(0.4)
            except Exception as e:
                print(f"[warn] news {r['sym']}: {e}", file=sys.stderr)
        if fil and (fil["strong"] or not gn): prim, sec2 = fil, gn
        else: prim, sec2 = gn, fil
        r["news"], r["news2"] = prim, sec2
        if prim or r["day"] >= 3:
            cache[key] = prim
            if sec2: cache[key + "#2"] = sec2
    try:
        cut = (pd.Timestamp.today() - pd.Timedelta(days=120)).strftime("%Y-%m-%d")
        keep = {k: v for k, v in cache.items() if k.split("|")[2].split("#")[0] >= cut}
        json.dump(keep, open(path, "w"))
    except Exception: pass


def premarket(cfg, tab, sips, eps):
    import yfinance as yf
    fut = []
    try:
        d = yf.download(list(cfg["fut"]), period="5d", interval="1d", progress=False, auto_adjust=True)["Close"]
        for s, n in cfg["fut"].items():
            if s in d and d[s].dropna().shape[0] >= 2:
                x = d[s].dropna(); fut.append({"name": n, "pct": float((x.iloc[-1] / x.iloc[-2] - 1) * 100)})
    except Exception as e:
        print(f"[warn] futures: {e}", file=sys.stderr)
    pm = []
    try:
        names = [r["yf"] for r in sips + eps][:40] + list(tab.reindex(tab.d1.abs().sort_values(ascending=False).index).index[:40])
        names = list(dict.fromkeys(names))
        d = yf.download(names, period="2d", interval="5m", prepost=True, progress=False, auto_adjust=True)["Close"]
        for s in names:
            if s in d and d[s].dropna().shape[0]:
                last = float(d[s].dropna().iloc[-1]); ref = float(tab.loc[s, "px"])
                pm.append({"sym": s, "px": last, "pct": (last / ref - 1) * 100,
                           "tag": "EP/SIP" if s in {r["yf"] for r in sips + eps} else "mover"})
        pm = sorted(pm, key=lambda x: -abs(x["pct"]))[:14]
    except Exception as e:
        print(f"[warn] premarket: {e}", file=sys.stderr)
    return fut, pm


# ----------------------------------------------------------------------------- daily archive
def archive(res):
    """After-close runs only: save a compact record of the session to data/history/ (no chart series)."""
    d = pd.Timestamp(res["session"]).strftime("%Y-%m-%d")
    hdir = os.path.join(DATA, "history"); os.makedirs(hdir, exist_ok=True)
    keep = lambda r, ks: {k: r.get(k) for k in ks}
    rec = dict(
        market=res["market"], name=res["name"], cur=res["cur"], session=d, asof_utc=res["asof_utc"],
        regime=dict(label=res["regime"]["label"], score=res["regime"]["score"], why=res["regime"]["why"]),
        breadth=res["breadth"]["today"],
        indexes=[keep(i, ("name", "last", "d1", "d5", "trend")) for i in res["indexes"]],
        groups=[dict(group=g["group"], r5=g["r5"], adv=g["adv"], n=g["n"], leaders=[l["sym"] for l in g["leaders"]])
                for g in res["groups"]],
        sip=[keep(r, ("sym", "name", "group", "px", "d1", "gap", "volx", "adr", "day", "grade", "trig_date", "news", "news2"))
             for r in res["sip"]["new"] + res["sip"]["active"]],
        ep=[keep(r, ("sym", "name", "group", "px", "day", "confirmed", "grade", "status", "trig_date", "news", "news2", "ext"))
            for r in res["ep"]],
        movers=res["movers"])
    with open(os.path.join(hdir, f"{d}_{res['market']}.json"), "w") as f:
        json.dump(clean(rec), f, separators=(",", ":"))
    ip = os.path.join(hdir, f"index_{res['market']}.json")
    try: idx = json.load(open(ip))
    except Exception: idx = []
    idx = [x for x in idx if x["d"] != d]
    idx.append(dict(d=d, regime=rec["regime"]["label"], score=rec["regime"]["score"],
                    sip=len(rec["sip"]), ep=len(rec["ep"])))
    idx.sort(key=lambda x: x["d"], reverse=True)
    json.dump(idx, open(ip, "w"), separators=(",", ":"))


# ----------------------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--market", choices=["US", "IN", "ALL"], default="ALL")
    ap.add_argument("--phase", choices=["pre", "mid", "close"], default="close")
    ap.add_argument("--demo", action="store_true")
    a = ap.parse_args()
    os.makedirs(DATA, exist_ok=True)
    now = dt.datetime.now(dt.timezone.utc)
    for mkt in (["US", "IN"] if a.market == "ALL" else [a.market]):
        try:
            if a.demo:
                u, px = demo_data(mkt)
            else:
                u = add_theme_stocks(mkt, load_universe(mkt, False))
                idx = list(CFG[mkt]["idx"])
                px = load_prices(list(u.symbol) + idx)
            res = analyze(mkt, a.phase, u, px, a.demo, now)
            with open(os.path.join(DATA, f"{mkt}.json"), "w") as f:
                json.dump(clean(res), f, separators=(",", ":"))
            if a.phase == "close" and res["status"] == "final":
                archive(res)
            print(f"[ok] {mkt} {a.phase}: universe={res['universe']} regime={res['regime']['label']} "
                  f"sip={len(res['sip']['new']) + len(res['sip']['active'])} ep={len(res['ep'])}")
        except Exception as e:
            import traceback; traceback.print_exc()
            print(f"[fail] {mkt}: {e}  (keeping previous data/{mkt}.json)", file=sys.stderr)
            if a.market != "ALL": sys.exit(1)


if __name__ == "__main__":
    main()
