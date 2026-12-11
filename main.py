"""One analysis round. server.py calls this every 5 minutes (GitHub Actions can still run it by hand)."""
import json
import os
import time
import traceback
from datetime import datetime, timezone

import requests

import data as D
from analyze import analyze, kh_time
from strategies import NAMES, ORDER, DEFAULT
from backtest import compare, HIST_DAYS
from core import KH_OFFSET_H, HOUR, utc
from news import fetch_news, upcoming
from tracker import new_trade, update, stats, CLOSED
import messages as M
from chart import render
from tg_client import Telegram

DEFAULT_STATE = {"owner": None, "offset_id": 0, "trades": [], "seen": [], "last_daily": None,
                 "balance": 1000.0, "risk_pct": 1.0, "price_offset": 0.0, "fail_count": 0,
                 "hourly": True, "last_hourly": None, "menu_url": None,
                 "strategy": DEFAULT, "cmd_ver": 1}
CMD_VER = 3          # bump when the Telegram command menu changes
DEFAULT_REPO = "chounssf-xausd/XAUSD-Live"


def pages_url(store=None):
    """Address of the Gold Live page: the server's own address if known, else GitHub Pages."""
    own = os.environ.get("PUBLIC_URL") or os.environ.get("RAILWAY_PUBLIC_DOMAIN")
    if not own and store:
        try:
            with open(os.path.join(store, "public_url.txt"), encoding="utf-8") as fh:
                own = fh.read().strip()
        except OSError:
            own = None
    if own:
        return (own if own.startswith("http") else "https://" + own).rstrip("/") + "/"
    repo = os.environ.get("GITHUB_REPOSITORY") or DEFAULT_REPO
    owner, name = repo.split("/")
    owner = owner.lower()
    if name.lower() == f"{owner}.github.io":
        return f"https://{owner}.github.io/"
    return f"https://{owner}.github.io/{name}/"


def load(path, default):
    try:
        with open(path, encoding="utf-8") as fh:
            return {**default, **json.load(fh)} if isinstance(default, dict) else json.load(fh)
    except (FileNotFoundError, json.JSONDecodeError):
        return json.loads(json.dumps(default))


def save(path, obj):
    tmp = path + ".tmp"                       # write to a spare file first, so a restart can't leave half a file
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(obj, fh, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


def handle_updates(tg, state, url, timeout=0):
    """Reads new chat messages. Returns set of owner requests like {'status'}."""
    wants = set()
    for u in tg.updates(state["offset_id"] + 1 if state["offset_id"] else 0, timeout):
        state["offset_id"] = u["update_id"]
        msg = u.get("message") or {}
        chat = (msg.get("chat") or {}).get("id")
        text = (msg.get("text") or "").strip()
        if not chat or not text.startswith("/"):
            continue
        cmd, *args = text.split()
        cmd = cmd.split("@")[0].lower()
        if state["owner"] is None and cmd == "/start":
            state["owner"] = chat
            tg.commands()
            try:
                tg.menu_button(chat, url)
            except Exception:  # noqa: BLE001
                pass
            tg.send(chat, M.WELCOME, button_url=url)
            wants.add("status")
            continue
        if chat != state["owner"]:
            tg.send(chat, M.PRIVATE)
            continue
        if cmd in ("/start", "/help"):
            tg.send(chat, M.HELP, button_url=url)
        elif cmd == "/status":
            wants.add("status")
        elif cmd in ("/balance", "/risk"):
            key = "balance" if cmd == "/balance" else "risk_pct"
            try:
                val = float(args[0].replace("$", "").replace("%", "").replace(",", ""))
                limit = 10_000_000 if key == "balance" else 10
                if not 0 < val <= limit:
                    raise ValueError
                state[key] = val
                tg.send(chat, f"✅ បានកំណត់ {'ទុន $' if key == 'balance' else 'ហានិភ័យ '}"
                              f"{val:g}{'%' if key == 'risk_pct' else ''}")
            except (IndexError, ValueError):
                tg.send(chat, "សូមវាយដូចនេះ៖ /balance 1000 ឬ /risk 1")
        elif cmd == "/backtest":
            wants.add("backtest")
            tg.send(chat, "⏳ កំពុងសាកល្បងយុទ្ធសាស្ត្រទាំងអស់លើទិន្នន័យ 60 ថ្ងៃមុន… (ប្រហែល 2–3 នាទី)")
        elif cmd == "/strategy":
            pick = args[0].lower() if args else ""
            if pick.isdigit() and 1 <= int(pick) <= len(ORDER):
                pick = ORDER[int(pick) - 1]
            if pick in NAMES:
                state["strategy"] = pick
                tg.send(chat, f"✅ បានប្តូរទៅ៖ <b>{M.escape(NAMES[pick])}</b>")
                wants.add("status")
            else:
                tg.send(chat, M.strategy_menu(state.get("strategy", DEFAULT), state.get("bt_last")))
        elif cmd == "/hourly":
            arg = args[0].lower() if args else ""
            if arg in ("on", "off"):
                state["hourly"] = arg == "on"
                tg.send(chat, "✅ សាររៀងរាល់ម៉ោង៖ បើក" if state["hourly"] else "✅ សាររៀងរាល់ម៉ោង៖ បិទ")
            else:
                tg.send(chat, "សូមវាយដូចនេះ៖ /hourly on ឬ /hourly off")
    return wants


def run(store, token, now_ms=None, session=None, tg=None, fetch=None, wants=None):
    """wants=None: read Telegram commands here (GitHub mode). Otherwise the caller already read them."""
    now_ms = now_ms or int(time.time() * 1000)
    session = session or requests.Session()
    os.makedirs(store, exist_ok=True)
    state = load(os.path.join(store, "state.json"), DEFAULT_STATE)
    url = pages_url(store)
    tg = tg or (Telegram(token, session) if token else None)

    instant = wants is not None
    if tg and state["owner"] and state.get("cmd_ver") != CMD_VER:   # show the new commands in the menu
        try:
            tg.commands()
            state["cmd_ver"] = CMD_VER
        except Exception:  # noqa: BLE001
            traceback.print_exc()
    if tg and not instant:
        try:
            wants = handle_updates(tg, state, url)
        except Exception:  # noqa: BLE001
            traceback.print_exc()
    wants = wants or set()

    fetch = fetch or {
        "c5": lambda: D.fetch_candles(session, "5m", 600),
        "c1h": lambda: D.fetch_candles(session, "1h", 300),
        "spot": lambda: D.fetch_spot(session),
        "paxg_now": lambda: D.fetch_paxg_price(session),
        "news": lambda: fetch_news(session),
    }
    generated = datetime.fromtimestamp(now_ms / 1000, tz=timezone.utc).isoformat()
    try:
        c5, source = fetch["c5"]()
        c1h, _ = fetch["c1h"]()
    except Exception as e:  # noqa: BLE001
        state["fail_count"] += 1
        save(os.path.join(store, "latest.json"),
             {"error": f"មិនអាចយកទិន្នន័យតម្លៃបាន៖ {e}", "generated": generated,
              "generated_ms": now_ms})
        if tg and state["owner"] and state["fail_count"] == 3:
            tg.send(state["owner"], "⚠️ មិនអាចយកតម្លៃមាសបាន 3 ដងជាប់គ្នា។ Bot នឹងព្យាយាមម្តងទៀត។")
        save(os.path.join(store, "state.json"), state)
        return None
    state["fail_count"] = 0

    spot = fetch["spot"]()
    paxg_now = fetch.get("paxg_now", lambda: None)() if spot is not None else None
    # compare spot with PAXG at the same moment (the last closed candle can be ~5 minutes old)
    offset, offset_ok = D.spot_offset(spot, paxg_now or c5[-1].c, state["price_offset"])
    state["price_offset"] = offset
    raw5 = c5
    c5, c1h = D.shift(c5, offset), D.shift(c1h, offset)
    try:
        news = fetch["news"]()
    except Exception:  # noqa: BLE001
        news = []

    result = analyze(c5, c1h, now_ms, news, state.get("strategy", DEFAULT))

    # follow open trades
    msgs = []
    for t in state["trades"]:
        if t["status"] not in CLOSED:
            # judge each trade with the price shift it was created with, so offset changes
            # between rounds can't fake an SL or TP touch
            t_c5 = D.shift(raw5, t["offset"]) if "offset" in t else c5
            for ev in update(t, t_c5):
                msgs.append(M.event(t, ev, result["price"]))

    # new signal (once per setup)
    chart_path = os.path.join(store, "chart.png")
    s = result.get("setup")
    new_signal = False
    if s:
        tid = f"{s['side']}-{s['fvg_t']}"
        busy = any(t["side"] == s["side"] and t["status"] in ("pending", "open", "tp1")
                   for t in state["trades"])          # one trade per side at a time
        if tid not in state["seen"] and not busy:
            state["seen"] = (state["seen"] + [tid])[-200:]
            trade = new_trade(s)
            trade["strategy"] = s.get("strategy", "smc")
            trade["mode"] = state.get("strategy", DEFAULT)      # the option chosen with /strategy
            trade["offset"] = offset
            update(trade, [x for x in c5 if x.t > trade["created_t"]])
            if trade["status"] in ("pending", "open"):
                state["trades"].append(trade)
                new_signal = True
    state["trades"] = state["trades"][-100:]
    st = stats(state["trades"])
    mode = state.get("strategy", DEFAULT)
    st["current"] = stats([t for t in state["trades"]
                           if (t.get("mode") or t.get("strategy") or "smc") == mode])
    st["current_name"] = NAMES.get(mode, "")

    try:
        render(c5, result, chart_path)
    except Exception:  # noqa: BLE001
        traceback.print_exc()

    if tg and state["owner"] and "backtest" in wants:
        try:
            h5 = fetch.get("hist5", lambda: D.fetch_history(session, "5m", HIST_DAYS))()
            h1 = fetch.get("hist1h", lambda: D.fetch_history(session, "1h", HIST_DAYS + 15))()
            h5, h1 = D.shift(h5, offset), D.shift(h1, offset)
            rows = compare(h5, h1)
            state["bt_last"] = {k: st for k, _, st in rows}
            tg.send(state["owner"], M.backtest(rows, state.get("strategy", DEFAULT)))
        except Exception as e:  # noqa: BLE001
            traceback.print_exc()
            tg.send(state["owner"], f"⚠️ Backtest មិនដំណើរការ៖ {M.escape(str(e))[:200]}")

    if tg and state["owner"]:
        owner, bal, risk = state["owner"], state["balance"], state["risk_pct"]
        if state.get("menu_url") != url:          # the page moved (e.g. to the new server): update the button
            try:
                tg.menu_button(owner, url)
                state["menu_url"] = url
            except Exception:  # noqa: BLE001
                traceback.print_exc()
        try:
            if new_signal:
                tg.photo(owner, chart_path, f"⚡ {M.SIDE[s['side']]} XAUUSD", button_url=url)
                tg.send(owner, M.signal(result, bal, risk))
            for m in msgs:
                tg.send(owner, m)
            kh = utc(now_ms + KH_OFFSET_H * HOUR)
            today = kh.strftime("%Y-%m-%d")
            hour_key = kh.strftime("%Y-%m-%d %H")
            told = new_signal                      # already sent a full picture this round?
            if kh.hour >= 7 and state["last_daily"] != today and result["status"] != "CLOSED":
                told = True
                state["last_daily"] = today
                tg.photo(owner, chart_path, "☀️ សង្ខេបមាសថ្ងៃនេះ", button_url=url)
                tg.send(owner, M.daily(result, upcoming(news, now_ms), st, bal, risk, offset_ok))
            elif "status" in wants:
                told = True
                tg.photo(owner, chart_path, f"{M.STATUS[result['status']]} XAUUSD", button_url=url)
                tg.send(owner, M.status(result, st, bal, risk, offset_ok)
                        + ("" if instant else "\n\n" + M.LATE))
            if state["last_hourly"] != hour_key:   # a new clock hour has started
                state["last_hourly"] = hour_key
                if state["hourly"] and not told and result["status"] != "CLOSED":
                    tg.photo(owner, chart_path,
                             f"🕐 {kh.strftime('%H')}:00 — {M.STATUS[result['status']]} XAUUSD", button_url=url)
                    tg.send(owner, M.hourly(result, st, bal, risk, offset_ok, kh.strftime("%H")))
        except Exception:  # noqa: BLE001
            traceback.print_exc()

    latest = {**result, "generated": generated, "generated_ms": now_ms,
              "updated_kh": kh_time(now_ms), "source": source, "offset": round(offset, 2),
              "offset_ok": offset_ok, "news": upcoming(news, now_ms, 48),
              "candles": [[x.t, x.o, x.h, x.l, x.c] for x in c5[-120:]],
              "balance": state["balance"], "risk_pct": state["risk_pct"]}
    save(os.path.join(store, "latest.json"), latest)
    save(os.path.join(store, "history.json"),
         {"stats": st, "trades": list(reversed(state["trades"][-40:]))})
    save(os.path.join(store, "state.json"), state)
    return latest


if __name__ == "__main__":
    run(os.environ.get("STORE_DIR", "store"), os.environ.get("TELEGRAM_BOT_TOKEN"))
