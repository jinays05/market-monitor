"""Offline: scan-only theme stocks must not change breadth, regime or 5-day groups; themes may overlap."""
import datetime as dt, json, os, sys, unittest
import numpy as np, pandas as pd
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [ROOT, os.path.join(ROOT, "scripts")]
import pipeline as P, leading_groups as L


class Themes(unittest.TestCase):
    def test_list(self):
        t = json.load(open(os.path.join(ROOT, "data", "themes_US.json"), encoding="utf-8"))
        for name, syms in t["themes"].items():
            self.assertGreaterEqual(len(syms), 6, name)
            self.assertEqual(len(syms), len(set(syms)), name)

    def test_scan_only_stays_out_of_breadth(self):
        u, px = P.demo_data("US")[:2]
        n, dates = 6, px["Close"].index
        add = {}
        for i in range(n):   # calm stocks that gap up 20% on heavy volume in the last session: new SIPs
            c = 50 * np.cumprod(1 + np.random.default_rng(i).normal(0, .004, len(dates))); o = c.copy(); v = np.full(len(dates), 2e6)
            o[-1] = c[-2] * 1.2; c[-1] = c[-2] * 1.24; v[-1] = 2e7
            add[f"ZZ{i}"] = dict(Open=o, Close=c, High=np.maximum(o, c) * 1.005, Low=np.minimum(o, c) * .995, Volume=v)
        more = {k: pd.concat([px[k], pd.DataFrame({s: a[k] for s, a in add.items()}, index=dates)], axis=1) for k in px}
        u2 = pd.concat([u.assign(scan_only=False), pd.DataFrame([dict(symbol=s, name=s, group="Theme", scan_only=True) for s in add])], ignore_index=True)
        now = dt.datetime.now(dt.timezone.utc)
        a = P.analyze("US", "close", u, {k: v.copy() for k, v in px.items()}, True, now)
        b = P.analyze("US", "close", u2, more, True, now)
        for k in ("breadth", "regime", "universe"):
            self.assertEqual(P.clean(a[k]), P.clean(b[k]), k)
        self.assertEqual([g["group"] for g in a["groups"]], [g["group"] for g in b["groups"]])
        self.assertEqual(b["scan_only"], n)
        self.assertTrue(set(add) <= {r["sym"] for r in b["sip"]["new"]})

    def test_overlap(self):
        ix = pd.bdate_range("2026-01-02", periods=250)
        px = {f"A{i}": pd.Series(100 * (1 + .0002 * i) ** np.arange(250), ix) for i in range(40)}
        m = {f"A{i}": [f"T{i // 4}"] + (["T0"] if i == 39 else []) for i in range(40)}
        r = L.analyse(m, px, {})
        self.assertEqual(r["stocks_used"], 40)
        self.assertEqual({g["name"]: g["n"] for g in r["all"]}["T0"], 5)
        self.assertEqual(r["leaders"][0]["name"], "T9")


if __name__ == "__main__":
    unittest.main()
