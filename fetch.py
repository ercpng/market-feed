"""Near-live US market data feed for scheduled agents.

Runs in GitHub Actions (which has open internet), writes JSON/CSV into ./out,
and the workflow force-pushes ./out to the `data` branch. Agents read it from
https://raw.githubusercontent.com/<owner>/<repo>/data/<file>.

Sources (both free, both unofficial, either can break):
  - TradingView scanner endpoint (screens, relative volume, EMAs, earnings dates)
  - yfinance (daily OHLCV history for EMA maths, index/futures/VIX quotes)
Every file records when it was fetched; meta.json records per-source status.
"""
import csv
import datetime as dt
import json
import os
import re
import time

import requests

OUT = "out"
os.makedirs(f"{OUT}/history", exist_ok=True)
NOW = dt.datetime.now(dt.timezone.utc)
META = {"fetched_at_utc": NOW.isoformat(timespec="seconds"), "sources": {}}

TV_URL = "https://scanner.tradingview.com/america/scan"
HEADERS = {"User-Agent": "Mozilla/5.0", "Content-Type": "application/json"}

BENCHMARKS = ["SPY", "QQQ", "IWM", "DIA", "XLK", "SMH", "XLE", "XLI", "XLB", "GDX",
              "COPX", "XLV", "XBI", "XLF", "XLY", "XLP", "XLC", "XLU", "XLRE"]
MACRO = {"^GSPC": "S&P 500", "^IXIC": "Nasdaq Comp", "^NDX": "Nasdaq-100",
         "ES=F": "S&P futures", "NQ=F": "Nasdaq-100 futures", "^VIX": "VIX",
         "^TNX": "10y yield x10", "DX-Y.NYB": "Dollar index", "AUDUSD=X": "AUD/USD"}

COLS = ["name", "description", "exchange", "sector", "industry", "close", "change",
        "change_abs", "gap", "volume", "average_volume_10d_calc", "average_volume_30d_calc",
        "relative_volume_10d_calc", "market_cap_basic", "price_earnings_ttm",
        "EMA20", "EMA50", "SMA50", "SMA200", "ATR", "RSI",
        "price_52_week_high", "price_52_week_low", "Perf.W", "Perf.1M", "Perf.YTD",
        "premarket_close", "premarket_change", "premarket_volume", "premarket_gap",
        "postmarket_close", "postmarket_change", "postmarket_volume",
        "earnings_release_next_date", "earnings_per_share_forecast_next_fq",
        "revenue_forecast_next_fq", "float_shares_outstanding"]


def tv_scan(filters, sort_by, order="desc", limit=100, tickers=None):
    """Query the scanner; drop any column the endpoint rejects and retry."""
    cols = list(COLS)
    for _ in range(len(COLS)):
        body = {"filter": filters, "columns": cols, "options": {"lang": "en"},
                "markets": ["america"], "symbols": {"query": {"types": []}, "tickers": tickers or []},
                "sort": {"sortBy": sort_by, "sortOrder": order}, "range": [0, limit]}
        r = requests.post(TV_URL, headers=HEADERS, data=json.dumps(body), timeout=30)
        if r.status_code == 200 and "data" in r.json():
            rows = []
            for item in r.json()["data"]:
                row = {"symbol": item["s"]}
                row.update(dict(zip(cols, item["d"])))
                for k in ("earnings_release_next_date",):
                    if isinstance(row.get(k), (int, float)):
                        row[k] = dt.datetime.fromtimestamp(row[k], dt.timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
                rows.append(row)
            return rows
        m = re.search(r"[Uu]nknown (?:field|column)[^\"']*[\"']?([A-Za-z0-9_.|]+)", r.text)
        bad = m.group(1) if m else None
        if bad in cols and bad not in ("name", "close"):
            cols.remove(bad)
            continue
        raise RuntimeError(f"scanner HTTP {r.status_code}: {r.text[:300]}")
    raise RuntimeError("scanner rejected all columns")


def f(left, op, right):
    return {"left": left, "operation": op, "right": right}


STOCKS = [f("type", "equal", "stock"), f("is_primary", "equal", True),
          f("exchange", "in_range", ["NASDAQ", "NYSE", "AMEX"])]

SCREENS = {
    # The user's main screen: liquid names ranked by relative volume.
    "relvol_top": dict(filters=STOCKS + [f("market_cap_basic", "greater", 3e8),
                                         f("close", "greater", 5),
                                         f("average_volume_30d_calc", "greater", 5e5)],
                       sort_by="relative_volume_10d_calc", limit=100),
    # Momentum / Sterling universe: uptrending liquid stocks near highs.
    "momentum_universe": dict(filters=STOCKS + [f("close", "greater", 3),
                                                f("average_volume_30d_calc", "greater", 5e5),
                                                f("close", "greater", "SMA50"),
                                                f("close", "greater", "SMA200"),
                                                f("market_cap_basic", "greater", 3e8)],
                              sort_by="Perf.1M", limit=300),
    # Expont: $2-20 small caps, ranked by pre-market volume.
    "smallcap_premarket": dict(filters=STOCKS + [f("close", "in_range", [2, 20]),
                                                 f("premarket_volume", "greater", 1e5)],
                               sort_by="premarket_volume", limit=100),
    # Expont fallback during regular hours: $2-20 gappers by rel vol.
    "smallcap_relvol": dict(filters=STOCKS + [f("close", "in_range", [2, 20]),
                                              f("average_volume_30d_calc", "greater", 3e5)],
                            sort_by="relative_volume_10d_calc", limit=100),
    # Mantis: liquid names reporting in the next ~5 sessions.
    "earnings_upcoming": dict(filters=STOCKS + [
        f("market_cap_basic", "greater", 3e8), f("close", "greater", 2),
        f("average_volume_30d_calc", "greater", 5e5),
        f("earnings_release_next_date", "in_range",
          [int(NOW.timestamp()), int((NOW + dt.timedelta(days=8)).timestamp())])],
        sort_by="earnings_release_next_date", order="asc", limit=300),
    # Harbor: large caps for value / deep-value / trim checks.
    "large_caps": dict(filters=STOCKS + [f("market_cap_basic", "greater", 2e10)],
                       sort_by="market_cap_basic", limit=300),
}


def write(name, rows):
    with open(f"{OUT}/{name}.json", "w") as fh:
        json.dump({"fetched_at_utc": META["fetched_at_utc"], "count": len(rows), "rows": rows}, fh, indent=1)
    if rows:
        keys = list(dict.fromkeys(k for r in rows for k in r))
        with open(f"{OUT}/{name}.csv", "w", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=keys)
            w.writeheader()
            w.writerows(rows)


# 1. Screens
history_tickers = set(BENCHMARKS)
for name, spec in SCREENS.items():
    try:
        rows = tv_scan(**spec)
        write(name, rows)
        META["sources"][name] = {"ok": True, "rows": len(rows)}
        if name in ("relvol_top", "momentum_universe", "earnings_upcoming"):
            history_tickers.update(r["name"] for r in rows[:150])
    except Exception as e:  # keep going; record the failure
        META["sources"][name] = {"ok": False, "error": str(e)[:300]}
    time.sleep(1)

# 2. Benchmark ETF snapshot (same fields as screens)
try:
    rows = tv_scan(filters=[], sort_by="name", order="asc", limit=len(BENCHMARKS),
                   tickers=[f"AMEX:{t}" if t not in ("QQQ", "SMH") else f"NASDAQ:{t}" for t in BENCHMARKS])
    write("benchmarks", rows)
    META["sources"]["benchmarks"] = {"ok": True, "rows": len(rows)}
except Exception as e:
    META["sources"]["benchmarks"] = {"ok": False, "error": str(e)[:300]}

# 3. Daily history (1y) + macro quotes via yfinance
try:
    import yfinance as yf
    tick = sorted(t.replace(".", "-") for t in history_tickers)
    hist = yf.download(tick, period="1y", interval="1d", auto_adjust=False,
                       group_by="ticker", threads=True, progress=False)
    n = 0
    for t in tick:
        try:
            df = hist[t].dropna(how="all")
            if len(df):
                df.round(4).to_csv(f"{OUT}/history/{t}.csv")
                n += 1
        except KeyError:
            pass
    META["sources"]["history"] = {"ok": True, "tickers": n}

    macro = []
    mh = yf.download(list(MACRO), period="10d", interval="1d", group_by="ticker", progress=False)
    for sym, label in MACRO.items():
        try:
            c = mh[sym]["Close"].dropna()
            macro.append({"symbol": sym, "label": label, "date": str(c.index[-1].date()),
                          "close": round(float(c.iloc[-1]), 4),
                          "change_pct": round(float(c.iloc[-1] / c.iloc[-2] - 1) * 100, 2)})
        except Exception:
            pass
    # Intraday last price for futures / VIX (near-live)
    for row in macro:
        try:
            fi = yf.Ticker(row["symbol"]).fast_info
            row["last"] = round(float(fi["last_price"]), 4)
            row["prev_close"] = round(float(fi["previous_close"]), 4)
            row["last_vs_prev_pct"] = round((row["last"] / row["prev_close"] - 1) * 100, 2)
        except Exception:
            pass
    write("macro", macro)
    META["sources"]["macro"] = {"ok": True, "rows": len(macro)}
except Exception as e:
    META["sources"]["history"] = {"ok": False, "error": str(e)[:300]}

with open(f"{OUT}/meta.json", "w") as fh:
    json.dump(META, fh, indent=1)
print(json.dumps(META, indent=1))
