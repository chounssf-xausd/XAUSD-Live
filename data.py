"""Price data. PAXG (gold token) candles, shifted to spot XAUUSD level."""
import time
from core import Candle

BINANCE = ["https://data-api.binance.vision/api/v3/klines",   # public mirror, works from US servers
           "https://api.binance.com/api/v3/klines"]
OKX = "https://www.okx.com/api/v5/market/candles"
SWISSQUOTE = "https://forex-data-feed.swissquote.com/public-quotes/bboquotes/instrument/XAU/USD"
UA = {"User-Agent": "Mozilla/5.0 GoldLive"}


def _binance(session, interval, limit):
    last = None
    for url in BINANCE:
        try:
            r = session.get(url, params={"symbol": "PAXGUSDT", "interval": interval, "limit": limit},
                            timeout=15, headers=UA)
            r.raise_for_status()
            now = time.time() * 1000
            return [Candle(int(k[0]), float(k[1]), float(k[2]), float(k[3]), float(k[4]), float(k[5]))
                    for k in r.json() if int(k[6]) < now]           # closed candles only
        except Exception as e:  # noqa: BLE001
            last = e
    raise last


def _okx(session, interval, limit):
    bar = {"5m": "5m", "1h": "1H"}[interval]
    r = session.get(OKX, params={"instId": "PAXG-USDT", "bar": bar, "limit": min(limit, 300)},
                    timeout=15, headers=UA)
    r.raise_for_status()
    rows = r.json().get("data", [])
    return [Candle(int(k[0]), float(k[1]), float(k[2]), float(k[3]), float(k[4]), float(k[5]))
            for k in reversed(rows) if len(k) < 9 or k[8] == "1"]


def fetch_candles(session, interval, limit):
    """Returns (candles, source_name). Raises if every source fails."""
    errors = []
    for name, fn in (("Binance PAXG", _binance), ("OKX PAXG", _okx)):
        try:
            c = fn(session, interval, limit)
            if len(c) >= 50:
                return c, name
            errors.append(f"{name}: too few candles")
        except Exception as e:  # noqa: BLE001
            errors.append(f"{name}: {e}")
    raise RuntimeError("; ".join(errors))


def fetch_paxg_price(session):
    """PAXG price right now (not the last closed candle), so it can be compared with spot."""
    for url in [u.replace("/klines", "/ticker/price") for u in BINANCE]:
        try:
            r = session.get(url, params={"symbol": "PAXGUSDT"}, timeout=10, headers=UA)
            r.raise_for_status()
            return float(r.json()["price"])
        except Exception:  # noqa: BLE001
            pass
    try:
        r = session.get("https://www.okx.com/api/v5/market/ticker", params={"instId": "PAXG-USDT"},
                        timeout=10, headers=UA)
        r.raise_for_status()
        return float(r.json()["data"][0]["last"])
    except Exception:  # noqa: BLE001
        return None


def fetch_spot(session):
    """Spot XAU/USD mid price from Swissquote, or None."""
    try:
        r = session.get(SWISSQUOTE, timeout=10, headers=UA)
        r.raise_for_status()
        p = r.json()[0]["spreadProfilePrices"][0]
        return (float(p["bid"]) + float(p["ask"])) / 2
    except Exception:  # noqa: BLE001
        return None


def shift(candles, offset):
    return [Candle(x.t, x.o + offset, x.h + offset, x.l + offset, x.c + offset, x.v) for x in candles]


def spot_offset(spot, paxg_last, previous=0.0):
    """Difference spot - PAXG. Ignore crazy values; smooth with the previous offset."""
    if spot is None:
        return previous, False
    off = spot - paxg_last
    if abs(off) > 0.02 * paxg_last:
        return previous, False
    # move slowly: a jumpy offset shifts every candle and fakes SL/TP touches
    return (off if previous == 0 else 0.2 * off + 0.8 * previous), True


def fetch_history(session, interval, days):
    """Up to `days` of closed PAXG candles from Binance, paging back 1000 at a time."""
    step = {"5m": 5, "1h": 60}[interval] * 60_000
    need = int(days * 24 * 60 * 60_000 / step)
    out, end = [], None
    while len(out) < need:
        last = None
        for url in BINANCE:
            try:
                params = {"symbol": "PAXGUSDT", "interval": interval, "limit": 1000}
                if end:
                    params["endTime"] = end
                r = session.get(url, params=params, timeout=20, headers=UA)
                r.raise_for_status()
                rows = r.json()
                break
            except Exception as e:  # noqa: BLE001
                last, rows = e, None
        if rows is None:
            raise last
        if not rows:
            break
        now = time.time() * 1000
        batch = [Candle(int(k[0]), float(k[1]), float(k[2]), float(k[3]), float(k[4]), float(k[5]))
                 for k in rows if int(k[6]) < now]
        out = batch + out
        end = int(rows[0][0]) - 1
        if len(rows) < 1000:
            break
    seen, uniq = set(), []
    for x in out:
        if x.t not in seen:
            seen.add(x.t)
            uniq.append(x)
    return sorted(uniq, key=lambda x: x.t)[-need:]
