import math
import os
import random
import tempfile
import unittest
from datetime import datetime, timezone

from core import Candle, rsi, atr, liquidity_pools, HOUR, MIN
from strategies import run_strategy, NAMES, ORDER
from backtest import backtest, compare

MON = int(datetime(2026, 11, 23, tzinfo=timezone.utc).timestamp() * 1000)


def to_1h(c5):
    out = []
    for j in range(0, len(c5) - 11, 12):
        g = c5[j:j + 12]
        out.append(Candle(g[0].t, g[0].o, max(x.h for x in g), min(x.l for x in g), g[-1].c))
    return out


def trend(days=4, drift=0.25, seed=3):
    """Rising market with regular pullbacks (Mon 00:00 UTC onwards)."""
    random.seed(seed)
    c, p = [], 3600.0
    for i in range(days * 288):
        o = p
        cl = o + drift + 3.0 * math.sin(i / 7) - 3.0 * math.sin((i - 1) / 7) + random.gauss(0, 0.6)
        c.append(Candle(MON + i * 5 * MIN, o, max(o, cl) + 0.6, min(o, cl) - 0.6, cl))
        p = cl
    return c


def ctx_for(c5, c1h, now):
    a = atr(c5[-60:], 14)
    return {"c5": c5, "c1h": c1h, "now_ms": now, "pools": liquidity_pools(c5, c1h, now, a),
            "atr": a, "bias": "bull" if c1h[-1].c > c1h[0].c else "bear", "slope_ok": True,
            "news": False}


def check_levels(t, s):
    mid = (s["entry_top"] + s["entry_bottom"]) / 2
    if s["side"] == "buy":
        t.assertTrue(s["sl"] < s["entry_bottom"] <= s["entry_top"] < s["tp1"] < s["tp2"], s)
    else:
        t.assertTrue(s["sl"] > s["entry_top"] >= s["entry_bottom"] > s["tp1"] > s["tp2"], s)
    t.assertGreater(abs(s["tp1"] - mid), abs(s["sl"] - mid))     # TP1 at least 1R
    for k in ("strategy", "strategy_name", "why", "fvg_t", "score"):
        t.assertIn(k, s)


class Indicators(unittest.TestCase):
    def test_rsi_range(self):
        r = rsi([1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16])
        self.assertEqual(r[-1], 100.0)
        r = rsi([10 + math.sin(i) for i in range(100)])
        self.assertTrue(all(0 <= x <= 100 for x in r))


class EmaPullback(unittest.TestCase):
    def test_uptrend_gives_only_buys_with_valid_levels(self):
        c5 = trend()
        st, trades = backtest(c5, to_1h(c5), "ema")
        self.assertGreater(len(trades), 0)
        self.assertTrue(all(t["side"] == "buy" for t in trades))

    def test_signal_fields(self):
        c5 = trend()
        h = to_1h(c5)
        found = 0
        for i in range(400, len(c5)):
            win = c5[i - 400:i + 1]
            s, chk = run_strategy("ema", ctx_for(win, [x for x in h if x.t + HOUR <= win[-1].t], win[-1].t + 5 * MIN))
            self.assertEqual(len(chk), 4)
            if s:
                found += 1
                check_levels(self, s)
        self.assertGreater(found, 0)


class Breakout(unittest.TestCase):
    def test_asian_range_break_up(self):
        day = MON + 2 * 24 * HOUR                      # Wednesday
        c5 = trend(days=2)
        p = c5[-1].c
        t = day
        while t < day + 6 * HOUR:                      # quiet Asian range p-3 .. p+3
            k = (t - day) // (5 * MIN)
            m = p + 3 * math.sin(k / 5)
            c5.append(Candle(t, m, m + 0.5, m - 0.5, m))
            t += 5 * MIN
        hi = max(x.h for x in c5 if x.t >= day)
        c5.append(Candle(t, hi - 1, hi + 4, hi - 1.5, hi + 3.5))     # strong breakout close
        now = t + 5 * MIN
        s, chk = run_strategy("breakout", ctx_for(c5, to_1h(c5), now))
        self.assertIsNotNone(s)
        self.assertEqual(s["side"], "buy")
        self.assertAlmostEqual(s["entry_bottom"], hi, places=6)
        check_levels(self, s)


class ComboAndBacktest(unittest.TestCase):
    def test_every_strategy_runs_and_menu_is_complete(self):
        self.assertEqual(set(ORDER), set(NAMES))
        c5 = trend()
        rows = compare(c5, to_1h(c5))
        self.assertEqual(len(rows), 6)
        for _, _, st in rows:
            self.assertIn("per_day", st)

    def test_backtest_has_no_look_ahead(self):
        """Signals found on the full history must be identical when the future is cut off."""
        c5 = trend(days=4)
        h = to_1h(c5)
        _, full = backtest(c5, h, "ema")
        cut = len(c5) - 200
        _, part = backtest(c5[:cut], [x for x in h if x.t < c5[cut].t], "ema")
        ids_full = [t["id"] for t in full if t["created_t"] < c5[cut - 1].t]
        self.assertEqual(ids_full, [t["id"] for t in part])


class PlansStatsSpread(unittest.TestCase):
    def test_ema_plan_follows_trend_and_says_ema21(self):
        from strategies import watch_plans
        c5 = trend()
        h = to_1h(c5)
        ctx = ctx_for(c5, h, c5[-1].t + 5 * MIN)
        plans = watch_plans("ema", ctx, c5[-1].c)
        self.assertEqual(list(plans), ["buy"])
        self.assertIn("EMA21", plans["buy"]["cond"])
        check_levels(self, plans["buy"])
        smc = watch_plans("smc", ctx, c5[-1].c)
        self.assertTrue(all("បោស" in p["cond"] for p in smc.values()))

    def test_v2_levels_are_exact_r(self):
        from strategies import _fixed_setup
        s = _fixed_setup("ema2", "buy", 3600.0, 3596.0, 1, 70, ["x"])
        self.assertAlmostEqual(s["tp1"], 3604.0)
        self.assertAlmostEqual(s["tp2"], 3608.0)
        self.assertTrue(s["entry_bottom"] < 3600 < s["entry_top"])
        s = _fixed_setup("ema2", "sell", 3600.0, 3605.0, 1, 70, ["x"])
        self.assertAlmostEqual(s["tp1"], 3595.0)
        self.assertAlmostEqual(s["tp2"], 3590.0)

    def test_v2_only_with_clear_trend_and_in_hours(self):
        c5 = trend(days=4)
        c1h = to_1h(c5)
        seen = []
        for k in range(300, len(c5), 3):
            now = c5[k].t + 5 * MIN
            ctx = ctx_for(c5[:k + 1], [x for x in c1h if x.t + HOUR <= now], now)
            s, chk = run_strategy("ema2", ctx)
            self.assertTrue(chk)
            if s:
                seen.append(s)
                self.assertEqual(s["side"], "buy")
                self.assertTrue(7 <= datetime.fromtimestamp(s["fvg_t"] / 1000, tz=timezone.utc).hour < 17)
                self.assertTrue(s["sl"] < s["entry_bottom"] < s["tp1"] < s["tp2"])
                self.assertGreaterEqual(s["entry_top"] - s["sl"], 1.2 * ctx["atr"] * 0.99)
        self.assertTrue(seen, "ema2 should find at least one pullback in a steady uptrend")

    def test_spread_lowers_result(self):
        c5 = trend()
        h = to_1h(c5)
        a, _ = backtest(c5, h, "ema", spread=0.0)
        b, _ = backtest(c5, h, "ema", spread=1.0)
        self.assertEqual(a["signals"], b["signals"])
        self.assertLess(b["total_r"], a["total_r"])

    def test_stats_line_per_strategy(self):
        import messages as M
        old = {"wins": 1, "losses": 3, "win_rate": 25, "total_r": -0.7, "expired": 0,
               "current": {"wins": 0, "losses": 0, "win_rate": None, "total_r": 0, "expired": 0},
               "current_name": "EMA Trend Pullback (EMA 9/21/50 + RSI)"}
        txt = "\n".join(M._stats_lines(old))
        self.assertIn("លទ្ធផល EMA Trend Pullback៖ មិនទាន់មានសញ្ញាបញ្ចប់", txt)
        self.assertIn("គ្រប់យុទ្ធសាស្ត្រ៖ ឈ្នះ 1 ចាញ់ 3", txt)


class Commands(unittest.TestCase):
    def test_strategy_and_backtest_commands(self):
        import main
        from test_all import FakeTG, msg, build_c5, build_c1h, NOW
        d = tempfile.mkdtemp()
        fetch = {"c5": lambda: (build_c5(), "t"), "c1h": lambda: (build_c1h(), "t"),
                 "spot": lambda: None, "news": lambda: [],
                 "hist5": lambda: trend(), "hist1h": lambda: to_1h(trend())}
        tg = FakeTG([msg(1, 7, "/start"), msg(2, 7, "/strategy"), msg(3, 7, "/strategy 2"),
                     msg(4, 7, "/backtest")])
        main.run(d, "x", now_ms=NOW, tg=tg, fetch=fetch)
        state = main.load(os.path.join(d, "state.json"), main.DEFAULT_STATE)
        self.assertEqual(state["strategy"], "ema")
        texts = [t for _, t in tg.sent]
        self.assertTrue(any("ជ្រើសយុទ្ធសាស្ត្រ" in t for t in texts))
        self.assertTrue(any("លទ្ធផល Backtest" in t for t in texts))
        self.assertIn("trend_v2", state["bt_last"])


if __name__ == "__main__":
    unittest.main()
