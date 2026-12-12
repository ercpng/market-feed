# market-feed

A near-live US market data feed that any agent can read with no API key and no connector.
Once a day on US weekdays at 21:07 UTC (8:07am Sydney in summer), just after the US close, a GitHub workflow pulls fresh data and publishes it to the `data` branch. It can also be run by hand at any time (Actions → market-feed → Run workflow).

## How an agent reads it

Base URL: `https://raw.githubusercontent.com/OWNER/REPO/data/`

```bash
BASE=https://raw.githubusercontent.com/OWNER/REPO/data
curl -s $BASE/meta.json                 # when it was fetched + which sources worked
curl -s $BASE/relvol_top.csv            # main screen
curl -s $BASE/history/SPY.csv           # 1y daily OHLCV for EMA maths
```

Always check `meta.json` first. If `fetched_at_utc` is from before the most recent US close, or a source shows `"ok": false`, treat that file as stale and fall back to web search, saying so in your report.

## Files

| File | What it is | Used by |
|---|---|---|
| `meta.json` | Fetch time (UTC) and per-source status | everyone |
| `relvol_top` | Market cap > $300M, price > $5, 30-day avg volume > 500K, sorted by relative volume (top 100) | main daily screen |
| `momentum_universe` | Price > $3, avg vol > 500K, cap > $300M, above 50 and 200-day SMA, sorted by 1-month performance (300) | Sterling, momentum |
| `smallcap_premarket` | $2–$20, pre-market volume > 100K, sorted by pre-market volume | Expont |
| `smallcap_relvol` | $2–$20, avg vol > 300K, sorted by relative volume | Expont (regular hours) |
| `earnings_upcoming` | Cap > $300M, price > $2, avg vol > 500K, reporting in the next 8 days, with EPS and revenue estimates | Mantis |
| `large_caps` | Market cap > $20B (300 names) with P/E, 52-week range and trend fields | Harbor |
| `benchmarks` | SPY, QQQ, IWM, DIA and sector ETFs (XLK, SMH, XLE, XLI, XLB, GDX, COPX, XLV, XBI, XLF, XLY, XLP, XLC, XLU, XLRE) | regime checks |
| `macro` | S&P 500, Nasdaq, Nasdaq-100 and S&P futures, VIX, 10y yield, dollar index, AUD/USD (last price and change) | market context |
| `history/TICKER.csv` | 1 year of daily OHLCV for the benchmarks and the top names from the screens | computing EMAs and levels |

Each screen comes as `.json` and `.csv`. Columns include close, change %, gap, volume, 10/30-day average volume, relative volume, market cap, P/E, EMA20, EMA50, SMA50, SMA200, ATR, RSI, 52-week high and low, weekly, monthly and YTD performance, pre-market and post-market price, change and volume, next earnings date with estimates, and float. A column is left out if the source stops providing it.

## Caveats

- Data comes from TradingView's public scanner and Yahoo Finance (via yfinance). Both are free, unofficial and can change or break without notice. Check `meta.json`.
- Quotes can be delayed (Yahoo and TradingView are usually real time to 15 minutes behind), and GitHub can start scheduled runs 5–15 minutes late, so the data is a snapshot from shortly after the close, unless someone has run it by hand since.
- This is research data, not financial advice. Check live prices before acting.

To refresh now: Actions tab → market-feed → Run workflow.
