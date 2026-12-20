import os, sys, unittest
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import numpy as np
from pipeline import base_stats, behavior_internal, confirmation_index, score_regime, CFG

class Rules(unittest.TestCase):
    def test_thresholds(self):
        self.assertEqual(CFG["US"]["gap"], 0.10); self.assertEqual(CFG["US"]["min_px"], 5.0)
        self.assertEqual(CFG["IN"]["gap"], 0.05); self.assertEqual(CFG["IN"]["min_px"], 50.0)
        self.assertFalse(CFG["IN"]["vol_check"])
        self.assertEqual(CFG["US"]["adr_driver"], 5.0); self.assertEqual(CFG["IN"]["adr_driver"], 2.0)

    def test_base_strict(self):
        flat = np.full(140, 100.0); flat[-1] = 115
        self.assertIsNotNone(base_stats(flat, 139))
        up = np.linspace(50, 120, 140)  # established uptrend: rejected
        self.assertIsNone(base_stats(up, 139))
        self.assertIsNone(base_stats(flat[:100], 99))  # insufficient history

    def test_behavior_extending_meaningful_only(self):
        closes = np.array([100, 110, 117, 124, 132, 133], float)  # 3 days >=0.5*ADR(10)=5%
        opens = closes.copy(); vols = np.full(6, 1e6)
        self.assertEqual(behavior_internal(closes, opens, vols, 1, 10), "Extending")
        small = np.array([100, 110, 111, 112, 113, 114], float)  # 1% days = consolidation
        self.assertNotEqual(behavior_internal(small, small.copy(), vols, 1, 10), "Extending")

    def test_confirmation_five_good(self):
        closes = np.array([100, 115, 116, 117, 118, 119, 120], float)
        opens = closes.copy(); vols = np.full(7, 1e6)
        e10 = np.full(7, 110.0); e20 = np.full(7, 105.0)
        idx, good = confirmation_index(closes, opens, vols, e10, e20, 1, 100)
        self.assertEqual((idx, good), (6, 5))
        closes[3] = 99  # below pre-catalyst: failed, never confirms
        idx, _ = confirmation_index(closes, opens, vols, e10, e20, 1, 100)
        self.assertIsNone(idx)

    def test_regime_labels(self):
        self.assertEqual(score_regime(["Up", "Up"], 60, 10, 100, 10)[0], "PRESS")
        self.assertEqual(score_regime(["Down", "Choppy"], 30, -10, 10, 100)[0], "DEFEND")

if __name__ == "__main__":
    unittest.main()
