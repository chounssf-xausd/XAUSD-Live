"""Walk-forward backtest: replays past candles one 5-minute step at a time, asks a strategy
what it would have signalled, and follows each signal with the same tracker the bot uses.
No look-ahead: at each step the strategy only sees candles that had already closed."""
import os
from bisect import bisect_right

from core import atr, ema, liquidity_pools, market_open, MIN
from strategy import MIN_SCORE
from strategies import run_strategy, NAMES
from tracker import new_trade, update, stats

SPREAD = float(os.environ.get("SPREAD_USD", "0.35"))   # broker cost per trade in $ (spread + slippage)
HIST_DAYS = 60        # days of history used by /backtest
COMPARE = ["ema_breakout", "ema", "breakout", "ema2", "breakout2", "trend_v2"]
WINDOW = 400          # 5m candles the strategy sees at each step (~33 hours)


def backtest(c5, c1h, strategy, news_events=None, step=1, min_score=MIN_SCORE, spread=None):
    spread = SPREAD if spread is None else spread
    from news import news_block
    news_events = news_events or []
    c5 = [x for x in c5 if market_open(x.t)]
    c1h = [x for x in c1h if market_open(x.t)]
    h_times = [x.t for x in c1h]
    trades, seen = [], set()
    for i in range(WINDOW, len(c5), step):
        win = c5[i - WINDOW:i + 1]
        now = win[-1].t + 5 * MIN                        # the moment this candle closed
        if not market_open(now):
            continue
        h = c1h[:bisect_right(h_times, now - 60 * MIN)]  # only finished 1H candles
        if len(h) < 60:
            continue
        a = atr(win[-60:], 14)
        closes = [x.c for x in h[-200:]]
        e = ema(closes, 50)
        bias = "bull" if closes[-1] > e[-1] else "bear"
        slope_ok = len(e) > 4 and ((e[-1] > e[-4]) == (bias == "bull"))
        block = news_block(news_events, now)
        pools = liquidity_pools(win, h, now, a)
        ctx = {"c5": win, "c1h": h, "now_ms": now, "pools": pools, "atr": a, "bias": bias,
               "slope_ok": slope_ok, "news": block is not None}
        s, _ = run_strategy(strategy, ctx)
        if not s or s["score"] < min_score or block:
            continue
        tid = f"{s['side']}-{s['fvg_t']}"
        if tid in seen:
            continue
        seen.add(tid)
        # same rule as the live bot: one trade per side at a time
        if any(t["side"] == s["side"] and t["_end"] > now for t in trades):
            continue
        t = new_trade(s)
        t["strategy"] = s.get("strategy", strategy)
        update(t, [x for x in c5[i - 30:i + 1] if x.t > t["created_t"]])
        if t["status"] not in ("pending", "open"):
            continue                                       # already over before we could act
        update(t, c5[i + 1:])
        if t["result_r"] is not None and t["fill"] is not None and abs(t["sl"] - t["fill"]) > 0:
            t["result_r"] = round(t["result_r"] - spread / abs(t["sl"] - t["fill"]), 2)
        t["_end"] = t["last_t"] if t["status"] in ("sl", "tp2", "be", "expired") else 10 ** 15
        trades.append(t)
    days = max(1, (c5[-1].t - c5[WINDOW].t) / (24 * 60 * MIN)) if len(c5) > WINDOW else 1
    st = stats(trades)
    # same result in the first and second half of the period = more trustworthy
    if trades:
        mid_t = (c5[WINDOW].t + c5[-1].t) / 2
        st["half1_r"] = stats([t for t in trades if t["created_t"] < mid_t])["total_r"]
        st["half2_r"] = stats([t for t in trades if t["created_t"] >= mid_t])["total_r"]
    st["signals"] = len(trades)
    st["per_day"] = round(len(trades) / days * 5 / 7, 1)     # per trading day
    st["days"] = round(days)
    return st, trades


def compare(c5, c1h, news_events=None, names=None):
    """Runs every strategy; returns list of (key, name, stats)."""
    out = []
    for key in names or COMPARE:
        st, _ = backtest(c5, c1h, key, news_events)
        out.append((key, NAMES[key], st))
    return out
