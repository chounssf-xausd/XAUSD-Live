"""Khmer Telegram messages (HTML)."""
from html import escape
from analyze import kh_time
from strategy import lot_size

SIDE = {"sell": "🔴 លក់ (SELL)", "buy": "🟢 ទិញ (BUY)"}
STATUS = {"SELL": "🔴 លក់", "BUY": "🟢 ទិញ", "WAIT": "🟡 រង់ចាំ", "CLOSED": "⚪ ផ្សារបិទ"}


def f(x):
    return f"{x:,.2f}"


def _levels(s, balance, risk_pct):
    mid = (s["entry_top"] + s["entry_bottom"]) / 2
    lot, risk = lot_size(balance, risk_pct, abs(s["sl"] - mid))
    dist = abs(s["sl"] - mid)
    lot_txt = (f"{lot:.2f} lot" if lot >= 0.01 else
               f"តិចជាង 0.01 lot — បើប្រើ 0.01 lot នឹងប្រថុយ ${dist:,.2f}")
    return (f"📍 ចូល៖ <b>{f(s['entry_bottom'])} – {f(s['entry_top'])}</b>\n"
            f"🛑 SL៖ <b>{f(s['sl'])}</b> (ចម្ងាយ {abs(s['sl'] - mid):.2f})\n"
            f"🎯 TP1៖ <b>{f(s['tp1'])}</b> R:R 1:{s['rr1']:.1f} ({escape(s['tp1_name'])})\n"
            f"🎯 TP2៖ <b>{f(s['tp2'])}</b> R:R 1:{s['rr2']:.1f} ({escape(s['tp2_name'])})\n"
            f"💰 ហានិភ័យ ${risk:,.2f} → <b>{lot_txt}</b>")


def signal(result, balance, risk_pct):
    s = result["setup"]
    why = "\n".join(f"• {escape(r)}" for r in s.get("why") or s["reasons"])
    return (f"<b>⚡ សញ្ញាថ្មី៖ {SIDE[s['side']]} XAUUSD</b>\n"
            f"🧠 {escape(s.get('strategy_name', 'SMC'))}\n"
            f"ពិន្ទុ {s['score']}/100 — តម្លៃឥឡូវ {f(result['price'])}\n\n"
            f"{_levels(s, balance, risk_pct)}\n\n"
            f"<b>មូលហេតុ</b>\n{why}\n\n"
            "⏳ ដាក់ Limit order ក្នុងតំបន់ចូល។ បើតម្លៃមិនមកក្នុង 2 ម៉ោង សញ្ញានឹងផុតកំណត់។")


STRAT_HELP = {
    "combo": "រត់ទាំង 4 ខាងក្រោម ហើយរើសសញ្ញាពិន្ទុខ្ពស់បំផុត។ បើ 2 យុទ្ធសាស្ត្រព្រមគ្នា ពិន្ទុកើន។ សញ្ញាច្រើនបំផុត",
    "ema": "ដើរតាមនិន្នាការ 1H៖ រង់ចាំតម្លៃថយមក EMA21 ហើយមានទៀនបញ្ជាក់ + RSI។ មិនជួញដូរម៉ោងអាស៊ី 07:00–14:00 (ខាតក្នុង backtest)។ ✅ ល្អបំផុតលើទិន្នន័យ MT5 ពិត",
    "breakout": "រង់ចាំតម្លៃបំបែក Asian Range (07–13) ពេល London/NY ហើយចូលពេល retest។ ប្រហែល 0–1 សញ្ញា/ថ្ងៃ។ ⚠️ ស្ទើរគ្មានចំណេញលើទិន្នន័យ MT5 ពិត",
    "smc_lite": "ដូច SMC ដើម តែមិនទាមទារ FVG ហើយចូលនៅ pullback 50–70%។ សញ្ញាច្រើនជាង SMC ដើម",
    "smc": "យុទ្ធសាស្ត្រដើម៖ Sweep + MSS + FVG។ តឹងរ៉ឹង សញ្ញាតិច",
    "ema_breakout": "រត់តែ EMA Pullback និង Breakout (ដក SMC ចេញ) ហើយរើសពិន្ទុល្អបំផុត",
    "ema2": "សាកល្បង៖ EMA Pullback តឹងជាងមុន — តែពេលនិន្នាការ 1H ច្បាស់ និងម៉ោង London/NY, SL ធំជាងមុន, TP1 = 1R ដូច្នេះប៉ះ TP ញឹកជាង",
    "breakout2": "ថ្មី៖ Breakout ស្របនិន្នាការ ចូលតែក្រោយ retest + ទៀនបញ្ជាក់, TP1 = 1R។ សញ្ញាតិច",
    "trend_v2": "ថ្មី៖ រួម EMA v2 + Breakout v2 ហើយរើសពិន្ទុល្អបំផុត",
}


def _bt_line(st):
    if not st or not st.get("signals"):
        return "គ្មានសញ្ញា"
    wr = f"{st['win_rate']}%" if st["win_rate"] is not None else "–"
    line = (f"{st['signals']} សញ្ញា (~{st['per_day']}/ថ្ងៃ) • ប៉ះ TP1 {wr} • "
            f"សរុប {st['total_r']:+.1f}R")
    if st.get("avg_r") is not None:
        line += f" • {st['avg_r']:+.2f}R/ការជួញដូរ"
    if "half1_r" in st:
        steady = (st["half1_r"] > 0) == (st["half2_r"] > 0)
        line += (f"\n   ពាក់កណ្តាលទី1 {st['half1_r']:+.1f}R • ទី2 {st['half2_r']:+.1f}R "
                 + ("✅ ស្ថិរភាព" if steady and st["half1_r"] > 0 else "⚠️ មិនស្ថិរភាព"))
    return line


def strategy_menu(current, bt=None):
    from strategies import NAMES, ORDER
    lines = ["<b>🧠 ជ្រើសយុទ្ធសាស្ត្រ</b>", f"ឥឡូវ៖ <b>{escape(NAMES[current])}</b>", ""]
    for i, k in enumerate(ORDER, 1):
        mark = "👉 " if k == current else ""
        lines.append(f"{mark}<b>{i}. {escape(NAMES[k])}</b>\n{escape(STRAT_HELP[k])}")
        if bt and k in bt:
            lines.append(f"📊 Backtest៖ {_bt_line(bt[k])}")
        lines.append("")
    lines.append("វាយ <b>/strategy 2</b> (លេខ) ដើម្បីប្តូរ។\nវាយ <b>/backtest</b> ដើម្បីសាកល្បងលើ 60 ថ្ងៃមុន។")
    return "\n".join(lines)


def backtest(rows, current):
    best = max((r for r in rows if r[2].get("signals", 0) >= 20 and r[2].get("half1_r", 0) > 0
                and r[2].get("half2_r", 0) > 0), key=lambda r: r[2]["avg_r"] or 0, default=None)
    from backtest import HIST_DAYS
    lines = [f"<b>📊 លទ្ធផល Backtest ({HIST_DAYS} ថ្ងៃមុន)</b>", ""]
    for k, name, st in rows:
        mark = "👉 " if k == current else ""
        lines += [f"{mark}<b>{escape(name)}</b>", _bt_line(st), ""]
    if best:
        from strategies import ORDER
        lines.append(f"🏆 ល្អបំផុត (ចំណេញ R/ការជួញដូរ ហើយវិជ្ជមានទាំង 2 ពាក់កណ្តាល)៖ "
                     f"<b>{escape(best[1])}</b> — វាយ /strategy {ORDER.index(best[0]) + 1} ដើម្បីប្រើ")
    else:
        lines.append("⚠️ គ្មានយុទ្ធសាស្ត្រណាចំណេញស្ថិរភាព (≥20 សញ្ញា វិជ្ជមានទាំង 2 ពាក់កណ្តាល) — "
                     "ប្រើ lot តូច ឬរង់ចាំ")
    from backtest import SPREAD
    lines.append(f"\n💸 គិតថ្លៃ spread ${SPREAD:.2f} ក្នុងមួយការជួញដូររួចហើយ។")
    lines.append("ℹ️ ប៉ះ TP1 % ខ្ពស់ មិនមែនមានន័យថាចំណេញទេ — សូមមើល R/ការជួញដូរ "
                 "(វិជ្ជមាន = ចំណេញ)។\n"
                 "ឈ្នះ = ប៉ះ TP1 យ៉ាងហោចណាស់។ R = ចំណេញ/ខាតគិតជាចំនួនហានិភ័យ "
                 "(1R = ចំនួនដែលអ្នកប្រថុយក្នុង 1 ការជួញដូរ)។ សរុប R វិជ្ជមាន = ចំណេញ។\n"
                 "⚠️ លទ្ធផលអតីតកាល មិនធានាអនាគតទេ។")
    return "\n".join(lines)


EVENT_TEXT = {
    "filled": "✅ តម្លៃចូលដល់តំបន់ចូលហើយ — ការជួញដូរបានបើក",
    "tp1": "🎯 ប៉ះ TP1 ហើយ! បិទពាក់កណ្តាល ហើយផ្លាស់ SL ទៅចំណុចចូល",
    "tp2": "🏆 ប៉ះ TP2 ហើយ! ការជួញដូរបញ្ចប់ដោយចំណេញ",
    "be": "↩️ តម្លៃត្រឡប់មកចំណុចចូលវិញ — បិទនៅចំណុចចូល (មិនខាត)",
    "sl": "🛑 ប៉ះ SL — ខាត 1R។ កុំតាមសងសឹកផ្សារ រង់ចាំ setup បន្ទាប់",
    "expired": "⌛ សញ្ញាផុតកំណត់ — តម្លៃមិនបានមកតំបន់ចូល។ លុប Limit order ចោល",
}


def event(trade, ev, price):
    return (f"<b>{SIDE[trade['side']]}</b> ({f(trade['entry_bottom'])} – {f(trade['entry_top'])})\n"
            f"{EVENT_TEXT[ev]}\nតម្លៃឥឡូវ {f(price)}")


def _wl(st):
    return f"ឈ្នះ {st['wins']} ចាញ់ {st['losses']} ({st['win_rate']}%) សរុប {st['total_r']:+.1f}R"


def _stats_lines(stats):
    if not stats:
        return []
    cur = stats.get("current")
    if cur is None:
        return ["", f"📈 លទ្ធផលសញ្ញា៖ {_wl(stats)}"] if stats["wins"] + stats["losses"] else []
    name = escape(stats.get("current_name", "").split(" (")[0])
    out = ["", f"📈 លទ្ធផល {name}៖ " + (_wl(cur) if cur["wins"] + cur["losses"] else "មិនទាន់មានសញ្ញាបញ្ចប់")]
    if stats["wins"] + stats["losses"] > cur["wins"] + cur["losses"]:
        out.append(f"📊 គ្រប់យុទ្ធសាស្ត្រ៖ {_wl(stats)}")
    return out


def status(result, stats, balance, risk_pct, offset_ok):
    lines = [f"<b>{STATUS[result['status']]} — XAUUSD {f(result['price']) if result['price'] else ''}</b>",
             escape(result["headline"]), escape(result["summary"])]
    if result.get("strategy_name"):
        lines.insert(1, f"🧠 យុទ្ធសាស្ត្រ៖ {escape(result['strategy_name'])}")
    if result.get("session"):
        lines.append(f"🌍 វគ្គផ្សារឥឡូវ៖ {escape(result['session'])}")
    lines.append("")
    for item in result.get("checklist", []):
        lines.append(("✅ " if item["ok"] else "▫️ ") + escape(item["text"]))
    if result.get("setup"):
        lines += ["", _levels(result["setup"], balance, risk_pct)]
    else:
        for side, p in (result.get("plans") or {}).items():
            if p:
                cond = p.get("cond") or f"បើតម្លៃបោស {p['level']} ({f(p['level_price'])})"
                lines += ["", f"<b>ផែនការរង់ចាំ {SIDE[side]}</b> {escape(cond)}",
                          f"ចូល {f(p['entry_bottom'])} – {f(p['entry_top'])} • SL {f(p['sl'])} "
                          f"• TP1 {f(p['tp1'])} • TP2 {f(p['tp2'])}"]
    lines += _stats_lines(stats)
    if not offset_ok:
        lines.append("\n⚠️ មិនអាចយកតម្លៃ spot បាន — តម្លៃអាចខុសពី OANDA ពីរបីដុល្លារ")
    return "\n".join(lines)


def daily(result, upcoming, stats, balance, risk_pct, offset_ok):
    news = "\n".join(
        f"• {kh_time(e['time_ms'])} {'🔴' if e['impact'] == 'High' else '🟠'} {escape(e['title'])}"
        for e in upcoming[:8]) or "• គ្មានព័ត៌មាន USD សំខាន់ទេ"
    return ("<b>☀️ អរុណសួស្តី! សង្ខេបមាសថ្ងៃនេះ</b>\n\n"
            + status(result, stats, balance, risk_pct, offset_ok)
            + f"\n\n<b>📰 ព័ត៌មាន USD ក្នុង 24 ម៉ោង (ម៉ោងកម្ពុជា)</b>\n{news}")


def hourly(result, stats, balance, risk_pct, offset_ok, hour):
    return f"<b>🕐 របាយការណ៍ម៉ោង {hour}:00</b>\n\n" + status(result, stats, balance, risk_pct, offset_ok)


WELCOME = ("<b>សួស្តី! ខ្ញុំជា Gold Live Bot 🟡</b>\n\n"
           "ខ្ញុំវិភាគមាស XAUUSD រៀងរាល់ 5 នាទី ហើយផ្ញើសារមកអ្នកពេល៖\n"
           "• មានសញ្ញាទិញ/លក់ថ្មី\n• តម្លៃចូលតំបន់ចូល ឬប៉ះ TP / SL\n"
           "• សង្ខេបរៀងរាល់ព្រឹក ម៉ោង 7\n• របាយការណ៍ខ្លីរៀងរាល់ 1 ម៉ោង\n\n"
           "ពាក្យបញ្ជា៖\n/status — ស្ថានភាពឥឡូវ\n/balance 1000 — កំណត់ទុន ($)\n"
           "/risk 1 — កំណត់ហានិភ័យ (%)\n/hourly off — បិទសាររៀងរាល់ម៉ោង (/hourly on បើកវិញ)\n"
           "/strategy — ជ្រើសយុទ្ធសាស្ត្រ\n/backtest — សាកល្បងយុទ្ធសាស្ត្រលើ 60 ថ្ងៃមុន\n\n"
           "ចុចប៊ូតុងខាងក្រោមដើម្បីបើកទំព័រ Gold Live។\n\n"
           "⚠️ នេះគ្រាន់តែជាជំនួយវិភាគ មិនមែនការធានាថាឈ្នះទេ។")

HELP = WELCOME
PRIVATE = "សូមទោស Bot នេះជាកម្មសិទ្ធិផ្ទាល់ខ្លួន។"
LATE = "ℹ️ Bot ឆ្លើយតាមរង្វង់វិភាគ (~5–20 នាទីម្តង) ដូច្នេះចម្លើយអាចយឺតបន្តិច។"
