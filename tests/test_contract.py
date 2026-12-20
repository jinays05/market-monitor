"""Smoke tests: data files must contain every field the template reads, and docs must be built."""
import json, os, unittest
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
J = lambda *p: json.load(open(os.path.join(ROOT, *p)))

TOP = ["name", "cur", "phase", "status", "asof_utc", "asof_local", "session", "universe", "regime", "breadth",
       "indexes", "groups", "sip", "ep", "watch", "archive"]
SERIES = ["nhnl", "up4", "dn4", "p50", "p200", "adv", "udv", "ew"]
SPARK = ["c", "e10", "e20", "d0", "d1"]


class Contract(unittest.TestCase):
    def test_market_files(self):
        for m in ("US", "IN"):
            d = J("data", f"{m}.json")
            for k in TOP:
                self.assertIn(k, d, f"{m}: missing {k}")
            self.assertFalse(d.get("demo"), f"{m}: demo data committed")
            self.assertIn(d["regime"]["label"], ("PRESS", "SELECTIVE", "DEFEND"))
            for k in SERIES:
                self.assertGreaterEqual(len(d["breadth"]["series"][k]), 5, f"{m}: breadth {k}")
            self.assertGreaterEqual(len(d["breadth"]["dates"]), 5)
            for r in d["watch"]:
                for k in SPARK:
                    self.assertIn(k, r["spark"], f"{m} {r['sym']}: spark.{k}")
                self.assertIn(r["status"], ("sip", "confirmed", "watchlist"))

    def test_history_index_counts_confirmed_only(self):
        for m in ("US", "IN"):
            for x in J("data", "history", f"index_{m}.json"):
                day = J("data", "history", f"{x['d']}_{m}.json")
                self.assertEqual(x["ep"], sum(1 for r in day["ep"] if r["status"] == "confirmed"))

    def test_docs_built(self):
        t = open(os.path.join(ROOT, "template.html"), encoding="utf-8").read()
        self.assertEqual(t.count("__SEED__"), 1)
        html = open(os.path.join(ROOT, "docs", "index.html"), encoding="utf-8").read()
        self.assertNotIn("__SEED__", html)
        for m in ("US", "IN"):
            self.assertEqual(J("data", f"{m}.json")["asof_utc"], J("docs", "data", f"{m}.json")["asof_utc"],
                             f"{m}: docs/ is stale, run python build.py")


if __name__ == "__main__":
    unittest.main()
