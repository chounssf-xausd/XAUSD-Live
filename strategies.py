"""Strategy options. Each one looks at the same market and returns (setup or None, checklist).

  smc       — Liquidity Sweep + MSS + FVG (the original, strict, few signals)
  smc_lite  — Sweep + MSS, enter on the 50–70% pullback (no FVG needed)
  ema       — Trend pullback: 1H trend + 5m EMA 9/21/50 + RSI (the most popular, most signals)
  breakout  — Asian range breakout + retest during London / New York
  combo     — runs all of them and keeps the best score (extra points when two agree)

Every setup dict has the same keys so the tracker, Telegram messages and the page work
for all strategies.
"""
from core import ema, rsi, swings, killzone, asian_range, day_start, utc, ASIA_UTC, HOUR
from strategy import find_setup, watch_plan, _mirror_candles, _mirror_pools, targets

NAMES = {
    "smc": "SMC ដើម (Sweep + MSS + FVG)",
    "smc_lite": "SMC Lite (Sweep + MSS + Pullback)",
    "ema": "EMA Trend Pullback (EMA 9/21/50 + RSI)",
    "breakout": "Asian Range Breakout (London/NY)",
    "combo": "Combo — ទាំងអស់ រើសពិន្ទុល្អបំផុត",
    "ema_breakout": "EMA + Breakout (តែ 2 យុទ្ធសាស្ត្រដែលចំណេញ)",
}
ORDER = ["combo", "ema", "breakout", "smc_lite", "smc", "ema_breakout"]
COMBOS = {"combo": ["ema", "breakout", "smc_lite", "smc"], "ema_breakout": ["ema", "breakout"]}
WAIT_HINT = {
    "ema": "រង់ចាំតម្លៃថយមកប៉ះ EMA21 តាមទិសនិន្នាការ 1H ហើយមានទៀនបញ្ជាក់។",
    "breakout": "រង់ចាំតម្លៃបំបែក Asian Range ពេល London/New York ហើយ retest។",
    "smc_lite": "រង់ចាំតម្លៃបោស liquidity ហើយមាន MSS រួច pullback 50–70%។",
    "smc": "រង់ចាំតម្លៃបោស liquidity (PDH/PDL/Asian/Equal) ហើយមាន MSS និង FVG។",
    "combo": "រង់ចាំយុទ្ធសាស្ត្រណាមួយក្នុងចំណោម 4 មានលក្ខខណ្ឌគ្រប់។",
    "ema_breakout": "រង់ចាំ EMA pullback ឬ Asian Range breakout។",
}
DEFAULT = "combo"

FRESH_BARS = 3            # a new-style signal is only sent within 15 minutes of its candle


def _setup(strategy, side, top, bot, sl, pools, a, t, score, why, extra=None, tp_r=(1.5, 2.5)):
    """Builds a setup dict. Works in real prices for both sides."""
    mid = (top + bot) / 2
    risk = abs(sl - mid)
    if risk <= 0:
        return None
    if side == "sell":
        tp1, tp2, n1, n2 = targets(mid, sl, bot, pools, a)
    else:
        mp = _mirror_pools(pools)
        tp1, tp2, n1, n2 = targets(-mid, -sl, -top, mp, a)
        tp1, tp2 = -tp1, -tp2
    # keep targets realistic for the faster strategies
    rr = lambda x: abs(mid - x) / risk
    sign = -1 if side == "sell" else 1
    if strategy != "smc_lite":
        if rr(tp1) > tp_r[0] + 0.5:
            tp1, n1 = mid + sign * tp_r[0] * risk, f"គោលដៅ {tp_r[0]:g}R"
        if rr(tp2) > tp_r[1] + 1.0 or rr(tp2) <= rr(tp1):
            tp2, n2 = mid + sign * tp_r[1] * risk, f"គោលដៅ {tp_r[1]:g}R"
    s = {
        "strategy": strategy, "strategy_name": NAMES[strategy],
        "side": side, "entry_top": top, "entry_bottom": bot, "sl": sl,
        "tp1": tp1, "tp2": tp2, "tp1_name": n1, "tp2_name": n2,
        "rr1": rr(tp1), "rr2": rr(tp2),
        "fvg_t": t, "mss_t": t, "score": max(0, min(100, int(score))),
        "why": why, "reasons": [],
    }
    s.update(extra or {})
    return s


def _played_out(s, after):
    """True if price already hit SL or TP1 after the signal candle."""
    sell = s["side"] == "sell"
    for x in after:
        if (x.h >= s["sl"] or x.l <= s["tp1"]) if sell else (x.l <= s["sl"] or x.h >= s["tp1"]):
            return True
    return False


# ---------------------------------------------------------------- 1. original SMC
def smc(ctx):
    s = find_setup(ctx["c5"], ctx["pools"], ctx["atr"], ctx["bias"], False)   # news handled in run_strategy
    if s:
        s = dict(s, strategy="smc", strategy_name=NAMES["smc"],
                 why=[f"បោស liquidity {s['swept']} ({s['swept_price']:.2f})",
                      f"MSS បំបែក {s['mss_ref']:.2f}", "មាន FVG សម្រាប់ចូល"] + s["reasons"])
    return s, [
        {"ok": bool(s), "text": f"Liquidity Sweep នៃ {s['swept']}" if s else "មិនទាន់មាន Liquidity Sweep"},
        {"ok": bool(s), "text": "MSS (បំបែករចនាសម្ព័ន្ធ)" if s else "មិនទាន់មាន MSS"},
        {"ok": bool(s), "text": "មាន FVG សម្រាប់ចូល" if s else "មិនទាន់មាន FVG"},
    ]


# ---------------------------------------------------------------- 2. SMC Lite
def _lite_sell(c, pools, a, bias, sign=1):
    """Sweep of a high + close back below + break of the last swing low (within 2 h).
    Entry = 50–70% pullback of the drop. No FVG needed, any session."""
    n = len(c)
    if n < 40 or a <= 0:
        return None
    sw = swings(c)
    best = None
    for idx in range(max(30, n - 36), n):
        for p in (p for p in pools if p.kind == "high"):
            if not (c[idx].h > p.price and c[idx].c < p.price + 0.1 * a):
                continue
            prior = c[max(0, idx - 12):idx]
            if prior and max(x.h for x in prior) >= p.price:
                continue
            lows = [s for s in sw if s.kind == "L" and s.i < idx]
            if not lows:
                continue
            ref = lows[-1].price
            mss = next((j for j in range(idx, min(n, idx + 25)) if c[j].c < ref), None)
            if mss is None or n - 1 - mss > 24:
                continue
            hi = max(x.h for x in c[idx:mss + 1])
            lo = min(x.l for x in c[idx:mss + 1])
            leg = hi - lo
            if leg < 1.0 * a:
                continue
            top, bot = lo + 0.70 * leg, lo + 0.50 * leg
            sl = hi + 0.25 * a
            score = 45 + (20 if bias == "bear" else 0) + (10 if p.major else 0)
            score += 10 if killzone(c[mss].t) else 0
            why = [f"បោស liquidity {p.name} ({sign * p.price:.2f})", f"MSS បំបែក {sign * ref:.2f}",
                   "ចូលនៅតំបន់ pullback 50–70%"]
            why.append("ស្របនិន្នាការ 1H" if bias == "bear" else "ប្រឆាំងនិន្នាការ 1H (ប្រុងប្រយ័ត្ន)")
            s = _setup("smc_lite", "sell", top, bot, sl, pools, a, c[mss].t, score, why,
                       {"swept": p.name, "swept_price": p.price, "mss_ref": ref})
            if not s or _played_out(s, c[mss + 1:]):
                continue
            if best is None or (s["mss_t"], s["score"]) > (best["mss_t"], best["score"]):
                best = s
    return best


def _flip(s):
    s = dict(s)
    s["side"] = "buy"
    s["entry_top"], s["entry_bottom"] = -s["entry_bottom"], -s["entry_top"]
    for k in ("sl", "tp1", "tp2", "swept_price", "mss_ref"):
        if k in s:
            s[k] = -s[k]
    return s


def smc_lite(ctx):
    c, pools, a, bias = ctx["c5"], ctx["pools"], ctx["atr"], ctx["bias"]
    sell = _lite_sell(c, pools, a, bias)
    buy = _lite_sell(_mirror_candles(c), _mirror_pools(pools), a, "bear" if bias == "bull" else "x", -1)
    buy = _flip(buy) if buy else None
    found = [s for s in (sell, buy) if s]
    s = max(found, key=lambda s: (s["mss_t"], s["score"])) if found else None
    return s, [
        {"ok": bool(s), "text": f"បោស liquidity {s['swept']}" if s else "មិនទាន់មានការបោស liquidity"},
        {"ok": bool(s), "text": "MSS (បំបែករចនាសម្ព័ន្ធ)" if s else "មិនទាន់មាន MSS"},
        {"ok": bool(s), "text": "រង់ចាំ pullback 50–70% ដើម្បីចូល" if s else "មិនទាន់មានតំបន់ pullback"},
    ]


# ---------------------------------------------------------------- 3. EMA trend pullback
def ema_pullback(ctx):
    c, a, bias = ctx["c5"], ctx["atr"], ctx["bias"]
    n = len(c)
    if n < 80 or a <= 0:
        return None, [{"ok": False, "text": "ទិន្នន័យមិនគ្រប់"}]
    closes = [x.c for x in c]
    e9, e21, e50 = ema(closes, 9), ema(closes, 21), ema(closes, 50)
    r = rsi(closes, 14)
    best, state = None, {"stack": False, "pull": False, "trigger": False}
    for i in range(n - FRESH_BARS, n):
        for side in ("buy", "sell"):
            up = side == "buy"
            if (bias == "bull") != up:
                continue                                  # only trade with the 1H trend
            stack = (e9[i] > e21[i] > e50[i]) if up else (e9[i] < e21[i] < e50[i])
            slope = (e50[i] > e50[i - 6]) if up else (e50[i] < e50[i - 6])
            if not (stack and slope):
                continue
            state["stack"] = True
            look = range(i - 4, i + 1)
            # pullback: a recent candle touched the EMA21 zone but did not close through EMA50
            pull = any((c[j].l <= e21[j] + 0.1 * a and c[j].c > e50[j]) if up else
                       (c[j].h >= e21[j] - 0.1 * a and c[j].c < e50[j]) for j in look)
            if not pull:
                continue
            state["pull"] = True
            x = c[i]
            body = abs(x.c - x.o)
            trig = ((x.c > x.o and x.c > e9[i] and r[i] > r[i - 1] and 45 <= r[i] <= 72) if up else
                    (x.c < x.o and x.c < e9[i] and r[i] < r[i - 1] and 28 <= r[i] <= 55))
            if not trig or body < 0.25 * a:
                continue
            state["trigger"] = True
            ext = min(c[j].l for j in range(i - 6, i + 1)) if up else max(c[j].h for j in range(i - 6, i + 1))
            sl = ext - 0.2 * a if up else ext + 0.2 * a
            dist = abs(x.c - sl)
            if dist < 0.8 * a:
                sl = x.c - 0.8 * a if up else x.c + 0.8 * a
            elif dist > 2.5 * a:
                continue                                  # stop too wide, skip
            top, bot = x.c + 0.1 * a, x.c - 0.15 * a
            if not up:
                top, bot = x.c + 0.15 * a, x.c - 0.1 * a
            score = 55
            why = [f"និន្នាការ 1H {'ឡើង' if up else 'ចុះ'} ហើយ EMA 9/21/50 តម្រៀបស្រប",
                   "តម្លៃ pullback មកប៉ះ EMA21", f"ទៀនបញ្ជាក់ + RSI {r[i]:.0f} {'ឡើង' if up else 'ចុះ'}"]
            kz = killzone(x.t)
            if kz:
                score += 10
                why.append(f"ក្នុង {kz} Killzone")
            if (50 <= r[i] <= 65) if up else (35 <= r[i] <= 50):
                score += 5
            if ctx.get("slope_ok"):
                score += 5
            s = _setup("ema", side, top, bot, sl, ctx["pools"], a, x.t, score, why)
            if s and not _played_out(s, c[i + 1:]) and (best is None or s["fvg_t"] >= best["fvg_t"]):
                best = s
    return best, [
        {"ok": state["stack"], "text": "EMA 9/21/50 តម្រៀបស្រប 1H" if state["stack"] else "EMA 5m មិនទាន់តម្រៀបស្របនិន្នាការ 1H"},
        {"ok": state["pull"], "text": "មាន pullback មក EMA21" if state["pull"] else "មិនទាន់មាន pullback មក EMA21"},
        {"ok": bool(best), "text": "ទៀនបញ្ជាក់ + RSI" if best else "រង់ចាំទៀនបញ្ជាក់ + RSI"},
    ]


# ---------------------------------------------------------------- 4. Asian range breakout
def breakout(ctx):
    c, a, bias, now = ctx["c5"], ctx["atr"], ctx["bias"], ctx["now_ms"]
    ar = asian_range(c, now)
    h = utc(now).hour
    if not ar or a <= 0:
        return None, [{"ok": False, "text": "មិនទាន់មាន Asian Range (07:00–13:00)"}]
    hi, lo = ar
    rng = hi - lo
    start = day_start(now) + ASIA_UTC[1] * HOUR
    window = ASIA_UTC[1] <= h < 16                         # 13:00–23:00 Cambodia
    good_range = 1.5 * a <= rng <= 14 * a
    bars = [i for i, x in enumerate(c) if x.t >= start]
    best = None
    if window and good_range and bars:
        for side in ("buy", "sell"):
            up = side == "buy"
            edge = hi if up else lo
            brk = next((i for i in bars if ((c[i].c > hi + 0.1 * a) if up else (c[i].c < lo - 0.1 * a))), None)
            if brk is None:
                continue
            # first breakout of the day only; the other side must not have broken first
            other = next((i for i in bars if ((c[i].c < lo - 0.1 * a) if up else (c[i].c > hi + 0.1 * a))), None)
            if other is not None and other < brk:
                continue
            if len(c) - 1 - brk > 24:
                continue                                   # older than 2 h
            top, bot = (edge + 0.35 * a, edge) if up else (edge, edge - 0.35 * a)
            sl = edge - max(1.0 * a, 0.25 * rng) if up else edge + max(1.0 * a, 0.25 * rng)
            score = 50
            why = [f"បំបែក Asian {'High' if up else 'Low'} ({edge:.2f}) ដោយទៀនបិទ",
                   "រង់ចាំ retest មកគែម range វិញ"]
            if (bias == "bull") == up:
                score += 15
                why.append("ស្របនិន្នាការ 1H")
            kz = killzone(c[brk].t)
            if kz:
                score += 10
                why.append(f"បំបែកក្នុង {kz} Killzone")
            body = abs(c[brk].c - c[brk].o)
            if body >= 0.6 * a:
                score += 5
            s = _setup("breakout", side, top, bot, sl, ctx["pools"], a, c[brk].t, score, why,
                       {"swept": f"Asian {'High' if up else 'Low'}", "swept_price": edge}, tp_r=(1.5, 3.0))
            if s and not _played_out(s, c[brk + 1:]) and (best is None or s["score"] > best["score"]):
                best = s
    return best, [
        {"ok": good_range, "text": f"Asian Range {lo:.2f} – {hi:.2f} ({rng:.1f}$)"
            + ("" if good_range else " — តូច/ធំពេក")},
        {"ok": window, "text": "ក្នុងម៉ោង breakout (13:00–23:00)" if window else "ក្រៅម៉ោង breakout (13:00–23:00)"},
        {"ok": bool(best), "text": f"បំបែក Asian {'High' if best and best['side'] == 'buy' else 'Low'}"
            if best else "មិនទាន់មានការបំបែក range"},
    ]


FUNCS = {"smc": smc, "smc_lite": smc_lite, "ema": ema_pullback, "breakout": breakout}


def run_strategy(name, ctx):
    """Returns (setup, checklist) for one strategy name (or a combo)."""
    if name in FUNCS:
        s, chk = FUNCS[name](ctx)
        if s and ctx["news"]:
            s = dict(s, score=max(0, s["score"] - 25))
        return s, chk
    found, chk = [], []
    for key in COMBOS.get(name, COMBOS["combo"]):
        s, _ = FUNCS[key](ctx)
        ok = bool(s)
        chk.append({"ok": ok, "text": f"{NAMES[key].split(' (')[0]}៖ " +
                    (f"{'ទិញ' if s['side'] == 'buy' else 'លក់'} ({s['score']})" if ok else "គ្មាន")})
        if s:
            found.append(s)
    if not found:
        return None, chk
    sides = {s["side"] for s in found}
    best = max(found, key=lambda s: (s["score"], s["fvg_t"]))
    agree = [s for s in found if s["side"] == best["side"]]
    if len(agree) >= 2 and len(sides) == 1:
        best = dict(best, score=min(100, best["score"] + 10),
                    why=best["why"] + [f"យុទ្ធសាស្ត្រ {len(agree)} ព្រមគ្នា"])
    elif len(sides) == 2:
        best = dict(best, score=max(0, best["score"] - 15), why=best["why"] + ["⚠️ មានសញ្ញាផ្ទុយគ្នា"])
    if ctx["news"]:
        best = dict(best, score=max(0, best["score"] - 25))
    return best, chk


# ---------------------------------------------------------------- waiting plans (not signals)
def _plan(strategy, side, top, bot, sl, ctx, cond, level, level_price, tp_r=(1.5, 2.5)):
    s = _setup(strategy, side, top, bot, sl, ctx["pools"], ctx["atr"], 0, 0, [], tp_r=tp_r)
    if not s:
        return None
    return dict(s, cond=cond, level=level, level_price=level_price)


def _ema_plans(ctx):
    c, a, bias = ctx["c5"], ctx["atr"], ctx["bias"]
    if len(c) < 80 or a <= 0:
        return {}
    closes = [x.c for x in c]
    e21, e50 = ema(closes, 21)[-1], ema(closes, 50)[-1]
    up = bias == "bull"
    if (up and e21 < e50) or (not up and e21 > e50):
        return {}                                   # EMAs not lined up with the trend yet
    if up:
        top, bot, sl = e21 + 0.15 * a, e21 - 0.15 * a, e21 - 1.2 * a
    else:
        top, bot, sl = e21 + 0.15 * a, e21 - 0.15 * a, e21 + 1.2 * a
    side = "buy" if up else "sell"
    cond = (f"បើតម្លៃថយមកប៉ះ EMA21 ({e21:.2f}) ហើយមានទៀន{'បៃតង' if up else 'ក្រហម'}បញ្ជាក់")
    p = _plan("ema", side, top, bot, sl, ctx, cond, "EMA21", e21)
    return {side: p} if p else {}


def _breakout_plans(ctx):
    c, a, now = ctx["c5"], ctx["atr"], ctx["now_ms"]
    ar = asian_range(c, now)
    if not ar or a <= 0 or utc(now).hour >= 16:
        return {}
    hi, lo = ar
    rng = hi - lo
    if not 1.5 * a <= rng <= 14 * a:
        return {}
    start = day_start(now) + ASIA_UTC[1] * HOUR
    after = [x for x in c if x.t >= start]
    out = {}
    if not any(x.c > hi + 0.1 * a for x in after) and not any(x.c < lo - 0.1 * a for x in after):
        sl = max(1.0 * a, 0.25 * rng)
        out["buy"] = _plan("breakout", "buy", hi + 0.35 * a, hi, hi - sl, ctx,
                           f"បើទៀន 5m បិទលើ Asian High ({hi:.2f}) រួចត្រឡប់មក retest",
                           "Asian High", hi, (1.5, 3.0))
        out["sell"] = _plan("breakout", "sell", lo, lo - 0.35 * a, lo + sl, ctx,
                            f"បើទៀន 5m បិទក្រោម Asian Low ({lo:.2f}) រួចត្រឡប់មក retest",
                            "Asian Low", lo, (1.5, 3.0))
    return {k: v for k, v in out.items() if v}


def _smc_plans(ctx, price):
    out = {}
    for side in ("sell", "buy"):
        p = watch_plan(side, price, ctx["pools"], ctx["atr"])
        if p:
            p = dict(p, cond=f"បើតម្លៃបោស {p['level']} ({p['level_price']:.2f}) ហើយមាន MSS")
            out[side] = p
    return out


def watch_plans(name, ctx, price):
    """Where the chosen strategy would trade next (shown while waiting)."""
    parts = COMBOS.get(name, [name])
    out = {}
    for key in parts:                       # first strategy in the list wins each side
        if key == "ema":
            got = _ema_plans(ctx)
        elif key == "breakout":
            got = _breakout_plans(ctx)
        else:
            got = _smc_plans(ctx, price) if not out else {}
        for side, p in got.items():
            out.setdefault(side, p)
    return out
