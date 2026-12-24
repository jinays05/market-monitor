"""Offline test: a local server that answers like NSE's MCP server (SSE replies, session header)."""
import datetime as dt, json, os, sys, threading, unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts"))
import nse_leaders as nl

DAY = "2026-12-24"
DAYS = [d.isoformat() for d in (dt.date(2026, 6, 25) + dt.timedelta(i) for i in range(183)) if d.weekday() < 5]
SPLIT, FAIL = "HAL", {"on": False}


def ret(sym):   # 3-month return, stable per symbol
    return 60.0 if sym == SPLIT else sum(map(ord, sym)) % 50 - 10


def closes(sym):
    n = len(DAYS)
    out = {d: 100 * (1 + ret(sym) / 100 * i / n) for i, d in enumerate(DAYS)}
    return {d: c * (5 if sym == SPLIT and d < "2026-11-10" else 1) for d, c in out.items()}


def tool(name, a):
    if name == "get_index_performance":
        i = 0 if a["indexName"] == nl.BENCH else 25 - list(nl.SECTORS).index(a["indexName"])
        return {"date": DAY, "returns": {p: {"return_pct": i / 2, "base_date": "2026-12-17"} for p in ("1W", "1M", "3M", "6M")}}
    if name == "compare_stocks":
        assert 2 <= len(a["symbols"]) <= 10
        return {"stocks": [{"symbol": s, "return_pct": -68.0 if s == SPLIT else ret(s)} for s in a["symbols"]]}
    if name == "get_stock_vs_index":
        return {"date": DAY, "stock": {"return_pct": ret(a["symbol"]) / (3 if a["months"] == 1 else 1)}}
    if name == "get_stock_history":
        ds = [d for d in DAYS if d <= a["endDate"]][-62:]
        c = closes(a["symbol"])
        return {"data": [{"date": d, "open": c[d], "high": c[d] * 1.05, "low": c[d], "close": c[d]} for d in ds], "next_end_date": (dt.date.fromisoformat(ds[0]) - dt.timedelta(1)).isoformat()}
    if name == "get_corporate_actions":
        return {"actions": [{"exDate": "2026-11-10", "actionType": "SPLIT", "adjustmentFactor": 0.2}] if a["symbol"] == SPLIT else []}


class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass

    def do_POST(self):
        m = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        assert "text/event-stream" in self.headers["Accept"]
        if m["method"] != "initialize" and self.headers.get("Mcp-Session-Id") != "s1":
            return self.send_error(400)
        if "id" not in m:
            self.send_response(202); self.end_headers(); return
        if m["method"] == "initialize":
            r = {"protocolVersion": "2025-03-26"}
        elif FAIL["on"]:
            r = {"isError": True, "content": [{"type": "text", "text": "down"}]}
        else:
            r = {"content": [{"type": "text", "text": json.dumps(tool(m["params"]["name"], m["params"]["arguments"]))}]}
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream"); self.send_header("Mcp-Session-Id", "s1"); self.end_headers()
        self.wfile.write(("event:message\ndata:" + json.dumps({"jsonrpc": "2.0", "id": m["id"], "result": r}) + "\n\n").encode())


class Nse(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv = HTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        cls.url = f"http://127.0.0.1:{cls.srv.server_port}"
        cls.ind = {f"{g.split()[0].upper()}{i}.NS": g for g in nl.SECTORS.values() if isinstance(g, str) for i in range(11)}

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown(); cls.srv.server_close()

    def setUp(self):
        FAIL["on"] = False

    def test_result(self):
        r = nl.analyse(self.ind, {}, dash="missing.json", mcp=nl.Mcp(self.url))
        self.assertEqual((r["source"], r["session"], r["total"]), ("NSE", DAY, len(nl.SECTORS)))
        self.assertEqual([g["name"] for g in r["leaders"]], list(nl.SECTORS)[:nl.TOP])
        for g in r["leaders"]:
            self.assertLessEqual(len(g["stocks"]), nl.PER_GROUP)
            self.assertEqual([s["m3"] for s in g["stocks"]], sorted((s["m3"] for s in g["stocks"]), reverse=True))

    def test_split_stock_is_found_and_adjusted(self):
        out = nl.leaders_in(nl.Mcp(self.url), nl.SECTORS["Nifty India Defence"], DAY)
        self.assertEqual(out[0]["s"], SPLIT)
        self.assertEqual(out[0]["hi"], 0)
        self.assertEqual(len(out[0]["spark"]["c"]), nl.BARS)
        self.assertEqual(out[0]["spark"]["c"][-1], out[0]["px"])
        self.assertTrue(0 < out[0]["e10"] < out[0]["e20"] < out[0]["e50"] < 30)

    def test_week(self):
        w = nl.analyse(self.ind, {}, dash="missing.json", mcp=nl.Mcp(self.url))["week"]
        self.assertEqual([g["group"] for g in w], list(nl.SECTORS)[:nl.WEEK_GROUPS])
        rows = [{"name": "Nifty India Defence", "w1": 1, "w1_base": "2026-12-17"}] + [{"name": n, "w1": 0, "w1_base": "2026-12-17"} for n in ("Nifty Pharma", "Nifty Hospitals")]
        top = nl.week_groups(nl.Mcp(self.url), rows, {}, DAY)[0]["leaders"][0]
        self.assertEqual(top["sym"], SPLIT)
        self.assertLess(max(top["spark"]["c"]), 200)   # split removed from the candles
        self.assertEqual({len(top["spark"][k]) for k in ("o", "h", "l", "c", "e10", "e20")}, {nl.BARS})
        self.assertAlmostEqual(top["adr"], 5, 3)

    def test_failure_raises(self):
        FAIL["on"] = True
        with self.assertRaises(RuntimeError):
            nl.analyse(self.ind, {}, mcp=nl.Mcp(self.url))


if __name__ == "__main__":
    unittest.main()
