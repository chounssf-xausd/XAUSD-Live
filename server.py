"""Gold Live, always on. Runs on a small server (Railway) instead of GitHub's slow clock.

- analyzes gold right after every 5-minute candle closes
- answers Telegram commands within seconds
- serves the Gold Live page and its data
"""
import json
import os
import threading
import time
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import requests

import data as D
import main as G
from news import fetch_news
from tg_client import Telegram

HERE = os.path.dirname(os.path.abspath(__file__))
INTERVAL = max(60, int(os.environ.get("INTERVAL_SEC", "300")))   # 300 s = one 5-minute candle
DELAY = 8            # seconds after the candle closes, so the price feed has it
NEWS_EVERY = 900     # the calendar changes slowly: ask for it every 15 minutes only
PUBLIC = {"latest.json": "application/json; charset=utf-8",
          "history.json": "application/json; charset=utf-8",
          "chart.png": "image/png"}


def store_dir():
    explicit = os.environ.get("STORE_DIR") or os.environ.get("RAILWAY_VOLUME_MOUNT_PATH")
    if explicit:
        return explicit
    return "/data" if os.path.isdir("/data") and os.access("/data", os.W_OK) else "store"


STORE = store_dir()


def log(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


def bring_old_memory(session):
    """First start only: copy the bot's memory (owner, trades, settings) from the old GitHub home."""
    path = os.path.join(STORE, "state.json")
    if os.path.exists(path):
        return
    repo = os.environ.get("GITHUB_REPOSITORY") or G.DEFAULT_REPO
    try:
        r = session.get(f"https://raw.githubusercontent.com/{repo}/data/state.json", timeout=15)
        if r.status_code == 200 and isinstance(r.json(), dict):
            G.save(path, r.json())
            log("copied old memory from GitHub")
    except Exception as e:  # noqa: BLE001
        log("no old memory copied:", e)


class Page(BaseHTTPRequestHandler):
    def _send(self, code, ctype, body):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _remember_address(self):
        host = (self.headers.get("X-Forwarded-Host") or self.headers.get("Host") or "").split(",")[0].strip()
        name = host.split(":")[0]
        if not name.endswith(".up.railway.app"):
            return
        path = os.path.join(STORE, "public_url.txt")
        try:
            if not os.path.exists(path):
                with open(path, "w", encoding="utf-8") as fh:
                    fh.write(name)
        except OSError:
            pass

    def do_GET(self):
        path = self.path.split("?")[0]
        try:
            if path in ("/", "/index.html"):
                self._remember_address()
                with open(os.path.join(HERE, "index.html"), "rb") as fh:
                    return self._send(200, "text/html; charset=utf-8", fh.read())
            if path == "/health":
                return self._send(200, "text/plain", b"ok")
            name = path[len("/data/"):] if path.startswith("/data/") else None
            if name in PUBLIC:
                with open(os.path.join(STORE, name), "rb") as fh:
                    return self._send(200, PUBLIC[name], fh.read())
        except OSError:
            pass
        self._send(404, "text/plain", b"not found")

    do_HEAD = do_GET

    def log_message(self, *a):   # keep the log quiet
        pass


def start_web():
    port = int(os.environ.get("PORT", "8080"))
    srv = ThreadingHTTPServer(("0.0.0.0", port), Page)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    log("page on port", port)


def next_tick(now):
    return (int(now - DELAY) // INTERVAL + 1) * INTERVAL + DELAY


def main():
    os.makedirs(STORE, exist_ok=True)
    token = os.environ.get("TELEGRAM_BOT_TOKEN")
    session = requests.Session()
    tg = Telegram(token, session) if token else None
    if not token:
        log("TELEGRAM_BOT_TOKEN is missing: analyzing without Telegram")
    bring_old_memory(session)
    start_web()

    cache = {"at": 0.0, "news": []}

    def news():
        if time.time() - cache["at"] > NEWS_EVERY:
            cache["news"] = fetch_news(session)
            cache["at"] = time.time()
        return cache["news"]

    fetch = {"c5": lambda: D.fetch_candles(session, "5m", 600),
             "c1h": lambda: D.fetch_candles(session, "1h", 300),
             "spot": lambda: D.fetch_spot(session),
             "news": news}
    state_path = os.path.join(STORE, "state.json")
    due = 0.0                                   # analyze once right away
    log(f"Gold Live started: every {INTERVAL}s, memory in {STORE}")
    while True:
        wants = set()
        wait = max(0.0, due - time.time())
        if 0 < wait < 1:
            time.sleep(wait)
            wait = 0.0
        if tg:
            try:
                state = G.load(state_path, G.DEFAULT_STATE)
                before = json.dumps(state, sort_keys=True)
                wants = G.handle_updates(tg, state, G.pages_url(STORE), timeout=int(min(25, wait)))
                if json.dumps(state, sort_keys=True) != before:
                    G.save(state_path, state)
            except Exception as e:  # noqa: BLE001
                log("telegram:", e)
                time.sleep(min(5, max(1, wait)))
        else:
            time.sleep(min(25, wait))
        on_time = time.time() >= due
        if not (on_time or wants):
            continue
        try:
            ok = G.run(STORE, token, session=session, tg=tg, fetch=fetch, wants=wants)
            log("analyzed:", ok["status"] if ok else "no price data")
        except Exception:  # noqa: BLE001
            ok = None
            traceback.print_exc()
        if on_time:
            due = next_tick(time.time()) if ok else time.time() + 30   # price feed down: try again soon


if __name__ == "__main__":
    main()
