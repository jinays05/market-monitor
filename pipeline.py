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
    # Jinay rules: US SIP gap >=10%, price >$5, premarket $volume >=$1M.
    # India SIP move/gap >=5%, price >Rs50, no volume check. Both: strict
    # 6+ month down/sideways base + identifiable catalyst (see base_ok()).
    "US": dict(name="United States", tz="America/New_York", open=(9, 30), close=(16, 0), cur="$",
               idx={"^GSPC": "S&P 500", "^IXIC": "Nasdaq Composite", "^RUT": "Russell 2000", "^DJI": "Dow Jones"},
               fut={"ES=F": "S&P futures", "NQ=F": "Nasdaq futures", "RTY=F": "Russell futures"},
               min_px=5.0, min_dv=1e6, gap=0.10, news=True, adr_driver=5.0, vol_check=True),
    "IN": dict(name="India", tz="Asia/Kolkata", open=(9, 15), close=(15, 30), cur="₹",
               idx={"^NSEI": "Nifty 50", "^NSMIDCP": "Nifty Next 50", "^NSEBANK": "Bank Nifty"},
               fut={}, min_px=50.0, min_dv=0.0, gap=0.05, news=True, adr_driver=2.0, vol_check=False),
}
# India fundamentals/price-volume watchlist (exempt from SIP/EP lifecycle).
IN_WATCHLIST = ["AJANTPHARM", "IPCALAB", "MOTILALOFS", "FEDERALBNK",
                "KALYANKJIL", "APARINDS", "LTTS", "NAVINFLUOR"]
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
        if mkt == "IN":  # watchlist names are tracked even if index lists change
            have = set(u.symbol)
            extra = [{"symbol": s + ".NS", "name": s, "group": "Watchlist"}
                     for s in IN_WATCHLIST if s + ".NS" not in have]
            if extra:
                u = pd.concat([u, pd.DataFrame(extra)], ignore_index=True)
        os.makedirs(DATA, exist_ok=True)
        u.to_csv(cache, index=False)
        return u
    except Exception as e:
        print(f"[warn] universe fetch failed ({e}); using cache", file=sys.stderr)
        if os.path.exists(cache):
            return pd.read_csv(cache)
        raise


def load_prices(tickers, period="2y"):  # 6m base + confirmed-EP lookback need >15mo
    import yfinance as yf
    out = {k: [] for k in ("Open", "High", "Low", "Close", "Volume")}
    for i in range(0, len(tickers), 200):
        chunk = tickers[i:i + 200]
        d = None
        for _ in range(2):
            try:
                d = yf.download(chunk + ([] if len(chunk) > 1 else ["SPY"]), period=period, interval="1d",
                                auto_adjust=True, group_by="column", threads=True, progress=False)
                if d is not None and len(d):
                    break
            except Exception as e:
                print(f"[warn] download retry: {e}", file=sys.stderr)
        if d is None or not len(d):
            continue
        for k in out:
            out[k].append(d[k])
    res = {k: pd.concat(v, axis=1) for k, v in out.items() if v}
    for k in res:
        res[k] = res[k].loc[:, ~res[k].columns.duplicated()]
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
            d = n - int(rng.integers(1, 38)); r[d] = rng.uniform(0.12, 0.22); gaps[d] = r[d] * 0.8; vv[d] *= rng.uniform(4, 9)
            r[max(0, d - 130):d] = rng.normal(-0.0004, 0.006, d - max(0, d - 130))  # flat/down 6m base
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
    label = "PRESS" if s >= 3 else "SELECTIVE" if s >= 1 else "DEFEND"
    return label, s, why


def base_stats(closes, pos):
    """Strict 6+ month down/sideways base before trigger at pos.

    Requires >=120 prior sessions, 126-session return <= +10% (down or
    sideways, not an established uptrend) and the pre-catalyst close no
    more than 15% above its 126-session median (not extended into the gap).
    Returns dict or None when history is insufficient / base fails.
    """
    if pos < 126:
        return None
    prior = np.asarray(closes[pos - 126:pos], dtype=float)
    prior = prior[np.isfinite(prior)]
    if len(prior) < 120 or prior[0] <= 0:
        return None
    precat = float(closes[pos - 1])
    ret6 = precat / float(prior[0]) - 1
    med = float(np.median(prior))
    stats = {"base_months": 6, "base_ret_6m": ret6 * 100,
             "base_vs_median": (precat / med - 1) * 100 if med else None,
             "base_high_6m": float(np.max(prior))}
    if ret6 > 0.10 or (med and precat > 1.15 * med):
        return None
    return stats


def behavior_internal(closes, opens, vols, pos, adr_pct):
    """Extending/Holding/Fading — internal lifecycle input only, never
    rendered as per-stock commentary. Extending: 3 meaningful up days
    (close up >=0.5x ADR20) within 5 sessions after trigger. Fading: sold
    off on trigger day and no price/volume pickup after 3 days. Holding:
    did not lose trigger-day open, consolidating/absorbing supply."""
    n = len(closes)
    post = list(range(pos + 1, min(n, pos + 6)))
    meaningful = sum(1 for i in post
                     if closes[i - 1] > 0 and (closes[i] / closes[i - 1] - 1) * 100 >= 0.5 * (adr_pct or 0))
    if meaningful >= 3:
        return "Extending"
    if n - 1 - pos >= 3 and closes[pos] < opens[pos]:
        pickup_px = max(closes[pos + 1:pos + 4]) > closes[pos]
        pickup_vol = vols[pos] > 0 and max(vols[pos + 1:pos + 4]) >= 0.5 * vols[pos]
        if not pickup_px and not pickup_vol:
            return "Fading"
    if all(closes[i] >= opens[pos] for i in post) or not post:
        return "Holding"
    return "Pending"


def confirmation_index(closes, opens, vols, e10, e20, pos, precat):
    """First index where SIP earns Confirmed EP, or None.

    Needs 5 good sessions within the first 10 after trigger. A good
    session closes at/above the 20-day EMA (following the 10/20 MAs),
    never below pre-catalyst, with supporting volume (>=80% of the
    pre-trigger 20-session average volume; trigger-day volume itself is
    abnormally large and is not the baseline).
    Confirmation also requires resuming/consolidating constructively:
    the 5th good close is at/above the 10-day EMA or above the trigger
    close. Returns (index, good_count)."""
    good = 0
    base_vol = float(np.median(vols[max(0, pos - 20):pos])) if pos else 0
    for i in range(pos + 1, min(len(closes), pos + 11)):
        if closes[i] < precat:
            return None, good
        if closes[i] >= e20[i] and vols[i] >= 0.8 * base_vol:
            good += 1
            if good >= 5 and (closes[i] >= e10[i] or closes[i] >= closes[pos]):
                return i, good
    return None, good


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
    for k in px: px[k] = px[k].dropna(how="all")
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

    stock_cols = [t for t in u.symbol if t in px["Close"].columns]
    C, O, H, L, V = (px[k][stock_cols] for k in ("Close", "Open", "High", "Low", "Volume"))
    Vadj = V.copy()
    if live: Vadj.iloc[-1] = Vadj.iloc[-1] / frac
    dv20 = (C * V).iloc[-21:-1].mean()
    forced = {s + ".NS" for s in IN_WATCHLIST} if mkt == "IN" else set()
    keep = [t for t in stock_cols if t in forced or
            (C[t].iloc[-1] > cfg["min_px"] and dv20.get(t, 0) >= cfg["min_dv"]
             and C[t].notna().sum() >= 60)]
    C, O, H, L, V, Vadj = (x[keep] for x in (C, O, H, L, V, Vadj))
    uni = u.set_index("symbol").loc[keep]
    N = len(keep)

    # ---- breadth series
    R = C / C.shift(1) - 1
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
    # One factual bullet reading the last-5-session breadth bars.
    _nh = (nh - nl).iloc[-5:]
    _ratio = (up4.iloc[-1] / dn4.iloc[-1]) if dn4.iloc[-1] else float("inf")
    breadth["bullet"] = (
        f"Last 5 sessions: net new highs {int(_nh.iloc[-1]):+d} "
        f"({int((_nh > 0).sum())} of 5 positive), stocks up/down ≥4% "
        f"{int(up4.iloc[-1])}/{int(dn4.iloc[-1])} ({_ratio:.1f}×), "
        f"{float(p50.iloc[-1]):.1f}% above 50DMA, advance {float(advp.iloc[-1]):.1f}%, "
        f"up-volume share {float(udv.iloc[-1]):.1f}%."
    )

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
    tab = pd.DataFrame({"px": C.iloc[-1], "d1": d1, "r5": r5, "adr": adr, "group": uni["group"],
                        "name": uni["name"], "dv": dv20.reindex(C.columns)})
    tab["adv"] = tab.d1 > 0

    # Groups ranked by 5-day %; drivers ranked by contribution to the
    # group's 5-day move (dollar-volume weight as market-cap proxy x stock
    # 5-day %), positive contribution only, ADR filter per market.
    groups = []
    for g, df in tab.groupby("group"):
        if len(df) < 5: continue
        w = df.dv.fillna(0).clip(lower=0)
        w = w / w.sum() if w.sum() > 0 else pd.Series(1 / len(df), index=df.index)
        contrib = w * df.r5.clip(-50, 50)
        drv = df[(df.adr > cfg["adr_driver"]) & (contrib > 0)].copy()
        drv["contribution"] = contrib.loc[drv.index]
        groups.append({"group": g, "r5": float(contrib.sum()), "n": len(df), "adv": int(df.adv.sum()),
                       "leaders": [{"sym": i.replace(".NS", ""), "r5": r.r5, "adr": r.adr, "d1": r.d1,
                                    "contribution": r.contribution, "dv": r.dv}
                                   for i, r in drv.nlargest(4, "contribution").iterrows()]})
    groups = sorted(groups, key=lambda x: -x["r5"])[:5]

    # ---- SIP / EP engine (Jinay rules)
    # Trigger: gap >=10% US / >=5% India, price >$5 / >Rs50, US dollar
    # volume >=$1M (premarket scan uses premarket $volume; daily bars use
    # trigger-day $volume), India no volume check, strict 6m base, and an
    # identifiable catalyst (enforced after attach_news below). Nothing is
    # called EP on scan day: SIP first, Confirmed EP only after 5 good
    # sessions, then tracked until first close below the 20-day EMA.
    prev = C.shift(1)
    gapv = O / prev - 1
    movev = C / prev - 1
    volx = Vadj / Vadj.rolling(20).mean().shift(1)
    dvol = C * Vadj
    trig = ((gapv >= cfg["gap"]) & (C > cfg["min_px"]) & (O > cfg["min_px"]))
    if mkt == "IN":  # India: >=5% move qualifies even if gap itself is smaller
        trig = trig | ((movev >= cfg["gap"]) & (C > cfg["min_px"]))
    if cfg["vol_check"]:
        trig = trig & (dvol >= 1e6)
    E10, E20 = ema(C, 10), ema(C, 20)
    LOOK = 180
    tv = trig.iloc[-LOOK:].values
    base_i = len(C) - LOOK
    candidates, archive_rows = [], []

    def spark_for(sym, pos, conf_pos=None):
        a = max(0, len(C) - 40)  # screenshot-style: last 40 sessions
        return dict(o=O[sym].iloc[a:].round(2).tolist(), h=H[sym].iloc[a:].round(2).tolist(),
                    l=L[sym].iloc[a:].round(2).tolist(), c=C[sym].iloc[a:].round(2).tolist(),
                    v=V[sym].iloc[a:].round(0).tolist(),
                    e10=E10[sym].iloc[a:].round(2).tolist(), e20=E20[sym].iloc[a:].round(2).tolist(),
                    t=(pos - a) if pos is not None and pos >= a else None,
                    tc=(conf_pos - a) if conf_pos is not None and conf_pos >= a else None,
                    d0=dates[a].strftime("%Y-%m-%d"), d1=dates[-1].strftime("%Y-%m-%d"))

    for j, sym in enumerate(C.columns):
        col = np.where(tv[:, j])[0]
        if not len(col): continue
        # Most recent trigger per stock drives live state; earlier triggers
        # in the window still enter the archive via this same evaluation
        # when they are the latest one. (One live row per stock.)
        pos = base_i + int(col[-1])
        closes = C[sym].values.astype(float); opens = O[sym].values.astype(float)
        lows = L[sym].values.astype(float); highs = H[sym].values.astype(float)
        vols = Vadj[sym].values.astype(float)
        precat = float(prev[sym].values[pos])
        bs = base_stats(closes, pos)
        if bs is None:
            continue  # no strict 6+ month down/sideways base -> not SIP
        k = len(C) - 1 - pos
        adr_trig = float(((H[sym] / L[sym] - 1).rolling(20).mean()).values[pos] * 100)
        row = dict(sym=sym.replace(".NS", ""), yf=sym, name=uni.loc[sym, "name"],
                   group=uni.loc[sym, "group"], px=float(closes[-1]), d1=float(d1[sym]),
                   trig_date=dates[pos], trig_px=float(closes[pos]), trig_open=float(opens[pos]),
                   precat=precat, adr=float(adr[sym]), gap=float(gapv[sym].values[pos] * 100),
                   move=float(movev[sym].values[pos] * 100),
                   volx=float(volx[sym].values[pos]) if np.isfinite(volx[sym].values[pos]) else None,
                   trig_vol=float(vols[pos]), trig_dvol=float(closes[pos] * vols[pos]),
                   day=int(k), **bs)
        # Grade 0-100 (factual setup quality; no buy/sell meaning)
        gcomp = min((row["gap"] / max(adr_trig, 1)) / 4, 1) * 30
        vcomp = min((row["volx"] or 0) / 10, 1) * 25 if cfg["vol_check"] else 15
        holdq = (closes[pos] - lows[pos]) / max(highs[pos] - lows[pos], 1e-9)
        hcomp = float(np.clip(holdq, 0, 1)) * 25
        ext = (closes[-1] / E20[sym].values[-1] - 1) * 100
        rcomp = float(np.clip(1 - max(ext - 15, 0) / 25, 0, 1)) * 20
        score = int(round(gcomp + vcomp + hcomp + rcomp))
        row["grade"] = ("A" if score >= 80 else "B" if score >= 65 else "C") + str(score)
        row["ema10"] = float(E10[sym].values[-1]); row["ema20"] = float(E20[sym].values[-1])
        row["ext"] = float(ext)
        row["_behavior"] = behavior_internal(closes, opens, vols, pos, adr_trig)
        # Outcomes vs trigger close (+1/+5/+20), None until session exists
        for horizon in (1, 5, 20):
            row[f"out_{horizon}"] = (float((closes[pos + horizon] / closes[pos] - 1) * 100)
                                     if pos + horizon < len(closes) else None)
        conf_pos, good = confirmation_index(closes, opens, vols, E10[sym].values,
                                            E20[sym].values, pos, precat)
        row["good_sessions"] = int(good)
        failed = bool(np.any(closes[pos + 1:] < precat)) if k else False
        if failed:
            fi = pos + 1 + int(np.argmax(closes[pos + 1:] < precat))
            row["status"] = "failed"; row["failed_date"] = dates[fi]
        elif conf_pos is not None:
            row["confirmed"] = dates[conf_pos]
            brk = np.where(closes[conf_pos + 1:] < E20[sym].values[conf_pos + 1:])[0]
            if len(brk):
                bi = conf_pos + 1 + int(brk[0])
                row["status"] = "broke"; row["broke"] = dates[bi]
            else:
                row["status"] = "confirmed"
        elif k >= 10:
            row["status"] = "expired"  # unconfirmed SIP expires at day 10
        else:
            row["status"] = "sip"
        row["spark"] = spark_for(sym, pos, conf_pos)
        candidates.append(row)

    # Catalyst required: no identifiable headline in trigger window ->
    # screened out (kept in archive with factual reason, never called SIP).
    attach_news(mkt, candidates, demo)
    sips, eps, screened = [], [], []
    for r in candidates:
        if not (r.get("news") and r["news"].get("title")):
            r = dict(r); r["screen_reason"] = "No clear catalyst found"
            screened.append(r); continue
        archive_rows.append(r)
        if r["status"] == "sip":
            sips.append(r)
        elif r["status"] in ("confirmed", "broke"):
            eps.append(r)
    archive_rows.extend(screened)


    new_sip = sorted([r for r in sips if r["day"] == 0], key=lambda r: -r["gap"])
    active_sip = sorted([r for r in sips if r["day"] > 0], key=lambda r: r["day"])
    eps = sorted(eps, key=lambda r: (r["status"] != "confirmed", -int(r["grade"][1:])))

    # ---- watchlist: live SIPs + Confirmed EPs; India adds the 8 midcaps
    # (factual stats + chart only, exempt from SIP/EP lifecycle).
    seen, watch = set(), []
    for r in new_sip + active_sip + [e for e in eps if e["status"] == "confirmed"]:
        if r["sym"] not in seen: seen.add(r["sym"]); watch.append(r)
    if mkt == "IN":
        for name in IN_WATCHLIST:
            sym = name + ".NS"
            if name in seen or sym not in C.columns:
                continue
            seen.add(name)
            watch.append(dict(sym=name, yf=sym, name=uni.loc[sym, "name"] if sym in uni.index else name,
                              group=uni.loc[sym, "group"] if sym in uni.index else "Watchlist",
                              px=float(C[sym].iloc[-1]), d1=float(d1[sym]), r5=float(r5[sym]),
                              adr=float(adr[sym]), status="watchlist", day=None,
                              trig_date=None, trig_px=None, precat=None, news=None,
                              ema10=float(E10[sym].iloc[-1]), ema20=float(E20[sym].iloc[-1]),
                              ext=float((C[sym].iloc[-1] / E20[sym].iloc[-1] - 1) * 100),
                              spark=spark_for(sym, None)))

    # ---- archive scorecard (failures kept; +1/+5/+20 vs trigger close)
    def _score(rows, horizon):
        vals = [r[f"out_{horizon}"] for r in rows if r.get(f"out_{horizon}") is not None]
        return {"n": len(vals), "above": sum(1 for v in vals if v > 0)}
    archive_out = {
        "rows": sorted(archive_rows, key=lambda r: str(r["trig_date"]), reverse=True)[:60],
        "scorecard": {f"out_{h}": _score([r for r in archive_rows if not r.get("screen_reason")], h)
                      for h in (1, 5, 20)},
        "counts": {st: sum(1 for r in archive_rows
                           if r["status"] == st and not r.get("screen_reason"))
                   for st in ("sip", "confirmed", "broke", "failed", "expired")},
        "screened_no_catalyst": len(screened),
    }

    # ---- US premarket SIP scan (9:00am ET): gap >=10% vs prior close,
    # price >$5, premarket dollar volume >=$1M, strict base + catalyst.
    if phase == "pre" and mkt == "US" and not demo:
        try:
            import yfinance as yf
            pm_rows = []
            for i in range(0, len(keep), 200):
                chunk = keep[i:i + 200]
                d = yf.download(chunk, period="1d", interval="5m", prepost=True,
                                progress=False, auto_adjust=True, group_by="column", threads=True)
                if d is None or not len(d):
                    continue
                closes_pm, vols_pm = d["Close"], d["Volume"]
                for sym in chunk:
                    if sym not in closes_pm.columns:
                        continue
                    series = closes_pm[sym].dropna()
                    if not len(series):
                        continue
                    px_pm = float(series.iloc[-1]); prev_close = float(C[sym].iloc[-1])
                    pm_vol = float(vols_pm[sym].fillna(0).sum())
                    gap_pm = px_pm / prev_close - 1 if prev_close else 0
                    if px_pm <= 5 or gap_pm < 0.10 or px_pm * pm_vol < 1e6:
                        continue
                    closes = C[sym].values.astype(float)
                    bs = base_stats(np.append(closes, px_pm), len(closes))
                    if bs is None:
                        continue
                    pm_rows.append(dict(
                        sym=sym, yf=sym, name=uni.loc[sym, "name"], group=uni.loc[sym, "group"],
                        px=px_pm, d1=gap_pm * 100, trig_date=now_l.date(), trig_px=px_pm,
                        trig_open=px_pm, precat=prev_close, adr=float(adr[sym]),
                        gap=gap_pm * 100, move=gap_pm * 100, volx=None,
                        trig_vol=pm_vol, trig_dvol=px_pm * pm_vol, day=0,
                        good_sessions=0, status="sip", provisional=True,
                        ema10=float(E10[sym].iloc[-1]), ema20=float(E20[sym].iloc[-1]),
                        ext=float((px_pm / E20[sym].iloc[-1] - 1) * 100),
                        grade="B70", spark=spark_for(sym, None), **bs))
            attach_news(mkt, pm_rows, demo)
            pm_rows = [r for r in pm_rows if r.get("news") and r["news"].get("title")]
            if pm_rows:
                new_sip = sorted(pm_rows, key=lambda r: -r["gap"]) + new_sip
                watch = pm_rows + [w for w in watch if w["sym"] not in {r["sym"] for r in pm_rows}]
        except Exception as e:
            warnings.append(f"premarket SIP scan unavailable: {e}")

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
        session=last, live=live, universe=N, warnings=warnings,
        regime=regime, breadth=breadth, indexes=indexes, groups=groups,
        sip=dict(new=new_sip, active=active_sip), ep=eps, watch=watch, extras=extras,
        archive=archive_out,
        movers=dict(
            up=[dict(sym=i.replace(".NS", ""), d1=r.d1, px=r.px, group=r.group) for i, r in tab.nlargest(8, "d1").iterrows()],
            dn=[dict(sym=i.replace(".NS", ""), d1=r.d1, px=r.px, group=r.group) for i, r in tab.nsmallest(8, "d1").iterrows()]),
    )
    return out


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
    """Adds r['news'] = {title,url,source,date} to SIP/EP rows. Cached in data/news_cache.json."""
    if demo:
        for r in rows:
            r["news"] = dict(title=f"(demo) {short_name(r['name'])} reports results, raises outlook", url=None,
                             source="Demo", date=r["trig_date"].strftime("%Y-%m-%d"))
        return
    import time
    path = os.path.join(DATA, "news_cache.json")
    try: cache = json.load(open(path))
    except Exception: cache = {}
    fetched = 0
    rows = sorted(rows, key=lambda r: (r.get('day') if r.get('day') is not None else 999))
    for r in rows:
        key = f"{mkt}|{r['sym']}|{r['trig_date']:%Y-%m-%d}"
        if key in cache and (cache[key] or r["day"] >= 3):
            r["news"] = cache[key]; continue
        if fetched >= 90: continue
        try:
            r["news"] = fetch_catalyst(mkt, r); fetched += 1; time.sleep(0.4)
            if r["news"] or r["day"] >= 3: cache[key] = r["news"]
        except Exception as e:
            print(f"[warn] news {r['sym']}: {e}", file=sys.stderr)
    try:
        keep = {k: v for k, v in cache.items() if k.split("|")[2] >= (pd.Timestamp.today() - pd.Timedelta(days=120)).strftime("%Y-%m-%d")}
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
        sip=[keep(r, ("sym", "name", "group", "px", "d1", "gap", "volx", "adr", "day", "grade", "trig_date", "news"))
             for r in res["sip"]["new"] + res["sip"]["active"]],
        ep=[keep(r, ("sym", "name", "group", "px", "day", "confirmed", "grade", "status", "trig_date", "news", "ext"))
            for r in res["ep"]],
        archive=[keep(r, ("sym", "name", "group", "status", "trig_date", "trig_px", "precat", "gap",
                          "grade", "out_1", "out_5", "out_20", "news", "screen_reason"))
                 for r in res.get("archive", {}).get("rows", [])],
        scorecard=res.get("archive", {}).get("scorecard"),
        movers=res["movers"])
    with open(os.path.join(hdir, f"{d}_{res['market']}.json"), "w") as f:
        json.dump(clean(rec), f, separators=(",", ":"))
    ip = os.path.join(hdir, f"index_{res['market']}.json")
    try: idx = json.load(open(ip))
    except Exception: idx = []
    idx = [x for x in idx if x["d"] != d]
    idx.append(dict(d=d, regime=rec["regime"]["label"], score=rec["regime"]["score"],
                    sip=len(rec["sip"]), ep=sum(1 for r in rec["ep"] if r.get("status") == "confirmed")))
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
                u = load_universe(mkt, False)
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
